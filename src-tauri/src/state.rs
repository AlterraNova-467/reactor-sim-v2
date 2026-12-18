use chrono::Utc;
use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;
use tokio::sync::RwLock;
use uuid::Uuid;

use crate::{APP_VERSION, SERVICE_NAME};

pub const WSL_PYTHON_EXECUTABLE: &str =
    "/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python";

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
    pub exit_code: Option<i32>,
    pub error: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CreateRunRequest {
    #[serde(default = "default_run_mode")]
    pub mode: String,
    #[serde(default)]
    pub run_id: Option<String>,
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
}

impl AppState {
    pub fn new(api_bind: String, repo_root: PathBuf, jobs_root: PathBuf) -> Self {
        Self {
            api_bind,
            repo_root,
            jobs_root,
            runs: Arc::new(RwLock::new(HashMap::new())),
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

        if !run_id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
        {
            return Err("run_id contains invalid characters".to_string());
        }

        let job_dir = self.jobs_root.join(&run_id);
        std::fs::create_dir_all(&job_dir)
            .map_err(|e| format!("failed to create job directory: {}", e))?;

        let events_path = job_dir.join("events.jsonl");
        let now = Utc::now().to_rfc3339();
        let record = RunRecord {
            run_id: run_id.clone(),
            mode: req.mode.clone(),
            status: RunState::Running,
            created_at_utc: now.clone(),
            updated_at_utc: now,
            job_dir: job_dir.to_string_lossy().to_string(),
            events_path: events_path.to_string_lossy().to_string(),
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
        let job_dir_task = job_dir.clone();

        tokio::spawn(async move {
            let outcome = spawn_python_worker(&repo_root, &job_dir_task, &run_id_task, &mode).await;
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

pub fn windows_path_to_wsl(path: &Path) -> String {
    let raw = path.to_string_lossy();
    let stripped = raw.strip_prefix(r"\\?\").unwrap_or(&raw);
    let bytes = stripped.as_bytes();
    if bytes.len() >= 2 && bytes[1] == b':' && bytes[0].is_ascii_alphabetic() {
        let drive = (bytes[0] as char).to_ascii_lowercase();
        let rest = stripped[2..].replace('\\', "/");
        if rest.is_empty() || rest == "/" {
            format!("/mnt/{}", drive)
        } else if rest.starts_with('/') {
            format!("/mnt/{}{}", drive, rest)
        } else {
            format!("/mnt/{}/{}", drive, rest)
        }
    } else {
        stripped.replace('\\', "/")
    }
}

async fn spawn_python_worker(
    repo_root: &Path,
    job_dir: &Path,
    run_id: &str,
    mode: &str,
) -> Result<i32, String> {
    let worker_script = repo_root.join("physics").join("worker").join("main.py");

    #[cfg(target_os = "windows")]
    let mut cmd = {
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;

        let wsl_script = windows_path_to_wsl(&worker_script);
        let wsl_job_dir = windows_path_to_wsl(job_dir);

        let mut c = tokio::process::Command::new("wsl.exe");
        c.creation_flags(CREATE_NO_WINDOW);
        c.arg("-e")
            .arg(WSL_PYTHON_EXECUTABLE)
            .arg(wsl_script)
            .arg("--mode")
            .arg(mode)
            .arg("--run-id")
            .arg(run_id)
            .arg("--job-dir")
            .arg(wsl_job_dir);
        c
    };

    #[cfg(not(target_os = "windows"))]
    let mut cmd = {
        let mut c = tokio::process::Command::new(WSL_PYTHON_EXECUTABLE);
        c.arg(&worker_script)
            .arg("--mode")
            .arg(mode)
            .arg("--run-id")
            .arg(run_id)
            .arg("--job-dir")
            .arg(job_dir);
        c
    };

    let output = cmd
        .output()
        .await
        .map_err(|e| format!("failed to launch physics worker: {}", e))?;

    Ok(output.status.code().unwrap_or(-1))
}
