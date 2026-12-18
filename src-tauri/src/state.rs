use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::RwLock;
use uuid::Uuid;

use crate::jobs::folder::JobFolder;
use crate::resources::{CpuPolicy, ResourcePolicy, WakeLockManager};
use crate::solver_runner::{default_runner, ProcessStatus, WorkerSpec};
use crate::{APP_VERSION, SERVICE_NAME};

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum RunState {
    Queued,
    Running,
    Completed,
    Failed,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RunRecord {
    pub run_id: String,
    pub mode: String,
    pub status: RunState,
    pub created_at_utc: String,
    pub updated_at_utc: String,
    pub job_dir: String,
    pub events_path: String,
    pub input_design_sha256: String,
    pub exit_code: Option<i32>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CreateRunRequest {
    #[serde(default = "default_run_mode")]
    pub mode: String,
    #[serde(default)]
    pub run_id: Option<String>,
    #[serde(default)]
    pub input_design: Option<Value>,
}

fn default_run_mode() -> String {
    "probe".to_string()
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct HealthResponse {
    pub status: String,
    pub service: String,
    pub version: String,
    pub api_bind: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct BackendInfoResponse {
    pub service: String,
    pub version: String,
    pub api_bind: String,
    pub jobs_root: String,
    pub repo_root: String,
    pub worker_mode: String,
    pub platform: String,
}

#[derive(Clone)]
pub struct AppState {
    pub api_bind: String,
    pub repo_root: PathBuf,
    pub jobs_root: PathBuf,
    pub runs: Arc<RwLock<HashMap<String, RunRecord>>>,
    pub resource_policy: Arc<RwLock<ResourcePolicy>>,
    pub wakelock: WakeLockManager,
}

impl AppState {
    pub fn new(api_bind: String, repo_root: PathBuf, jobs_root: PathBuf) -> Self {
        Self {
            api_bind,
            repo_root,
            jobs_root,
            runs: Arc::new(RwLock::new(HashMap::new())),
            resource_policy: Arc::new(RwLock::new(ResourcePolicy::default_from_system())),
            wakelock: WakeLockManager::new(),
        }
    }

    pub fn health(&self) -> HealthResponse {
        HealthResponse {
            status: "ok".to_string(),
            service: SERVICE_NAME.to_string(),
            version: APP_VERSION.to_string(),
            api_bind: self.api_bind.clone(),
        }
    }

    pub fn info(&self) -> BackendInfoResponse {
        let worker_mode = if cfg!(target_os = "windows") {
            "wsl2".to_string()
        } else {
            "native".to_string()
        };
        BackendInfoResponse {
            service: SERVICE_NAME.to_string(),
            version: APP_VERSION.to_string(),
            api_bind: self.api_bind.clone(),
            jobs_root: self.jobs_root.to_string_lossy().to_string(),
            repo_root: self.repo_root.to_string_lossy().to_string(),
            worker_mode,
            platform: std::env::consts::OS.to_string(),
        }
    }

    pub async fn get_run(&self, run_id: &str) -> Option<RunRecord> {
        let guard = self.runs.read().await;
        guard.get(run_id).cloned()
    }

    pub async fn create_and_launch_run(
        &self,
        req: CreateRunRequest,
    ) -> Result<RunRecord, String> {
        let run_id = req
            .run_id
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("run-{}", Uuid::new_v4().simple()));

        let design_payload = req.input_design.unwrap_or_else(|| {
            json!({
                "run_id": run_id,
                "mode": req.mode,
                "design": null
            })
        });

        let job = JobFolder::initialize(&self.jobs_root, &run_id, &design_payload)?;
        let now = Utc::now().to_rfc3339();
        let record = RunRecord {
            run_id: run_id.clone(),
            mode: req.mode.clone(),
            status: RunState::Running,
            created_at_utc: now.clone(),
            updated_at_utc: now,
            job_dir: job.root.to_string_lossy().to_string(),
            events_path: job.events_path.to_string_lossy().to_string(),
            input_design_sha256: job.input_design_sha256.clone(),
            exit_code: None,
            error: None,
        };

        {
            let mut guard = self.runs.write().await;
            guard.insert(run_id.clone(), record.clone());
        }

        let runs_map = Arc::clone(&self.runs);
        let repo_root = self.repo_root.clone();
        let mode = req.mode;
        let run_id_task = run_id.clone();
        let job_dir_task = job.root.clone();
        let cpu_policy = self.resource_policy.read().await.cpu.clone();
        let wakelock = self.wakelock.clone();

        tokio::spawn(async move {
            let _wake_guard = wakelock.acquire(&run_id_task).ok();
            let outcome = run_worker_supervised(
                &repo_root,
                &job_dir_task,
                &run_id_task,
                &mode,
                &cpu_policy,
            )
            .await;
            let mut guard = runs_map.write().await;
            if let Some(entry) = guard.get_mut(&run_id_task) {
                entry.updated_at_utc = Utc::now().to_rfc3339();
                match outcome {
                    Ok(code) if code == 0 => {
                        entry.status = RunState::Completed;
                        entry.exit_code = Some(code);
                    }
                    Ok(code) => {
                        entry.status = RunState::Failed;
                        entry.exit_code = Some(code);
                        entry.error = Some(format!("worker exited with status {}", code));
                    }
                    Err(err) => {
                        entry.status = RunState::Failed;
                        entry.error = Some(err);
                    }
                }
            }
        });

        Ok(record)
    }
}

async fn run_worker_supervised(
    repo_root: &Path,
    job_dir: &Path,
    run_id: &str,
    mode: &str,
    cpu_policy: &CpuPolicy,
) -> Result<i32, String> {
    let worker_script = repo_root.join("physics").join("worker").join("main.py");
    let mut runner = default_runner();
    let translated_job_dir = runner.translate_path(job_dir)?;

    let spec = WorkerSpec::new(
        worker_script,
        job_dir.to_path_buf(),
        vec![
            "--mode".to_string(),
            mode.to_string(),
            "--run-id".to_string(),
            run_id.to_string(),
            "--job-dir".to_string(),
            translated_job_dir,
        ],
    )
    .with_cpu_policy(cpu_policy);

    runner.spawn_worker(&spec)?;

    loop {
        match runner.status()? {
            ProcessStatus::Running { .. } => {
                tokio::time::sleep(Duration::from_millis(50)).await;
            }
            ProcessStatus::Exited { code } => {
                return Ok(code.unwrap_or(-1));
            }
            ProcessStatus::Terminated => {
                return Err("worker process tree terminated".to_string());
            }
            ProcessStatus::Idle => {
                return Err("worker entered unexpected idle state".to_string());
            }
        }
    }
}
