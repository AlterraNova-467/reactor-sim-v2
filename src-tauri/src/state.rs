use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;
use tokio::sync::RwLock;
use uuid::Uuid;

use crate::jobs::checkpoint::{
    checkpoint_file_path, discard_partial_results, read_checkpoint, write_checkpoint,
    write_interrupted_result_summary, CheckpointRecord,
};
use crate::jobs::events::{append_event_jsonl, EventType, WorkerEvent};
use crate::jobs::folder::JobFolder;
use crate::lifecycle::{LifecycleEvent, RunLifecycleState, RunLifecycleStateMachine};
use crate::resources::{CpuPolicy, ResourcePolicy, WakeLockManager};
use crate::solver_runner::{default_runner, ProcessStatus, SolverRunner, WorkerSpec};
use crate::{APP_VERSION, SERVICE_NAME};

pub type RunState = RunLifecycleState;

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RunRecord {
    pub run_id: String,
    pub mode: String,
    pub status: RunState,
    pub interrupted: bool,
    pub failure_reason: Option<String>,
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

struct ActiveRunHandle {
    runner: Arc<Mutex<Box<dyn SolverRunner>>>,
    pause_requested: Arc<AtomicBool>,
    cancel_requested: Arc<AtomicBool>,
}

#[derive(Clone)]
pub struct AppState {
    pub api_bind: String,
    pub repo_root: PathBuf,
    pub jobs_root: PathBuf,
    pub runs: Arc<RwLock<HashMap<String, RunRecord>>>,
    active_runners: Arc<RwLock<HashMap<String, ActiveRunHandle>>>,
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
            active_runners: Arc::new(RwLock::new(HashMap::new())),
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

    pub async fn has_active_runs(&self) -> bool {
        let guard = self.runs.read().await;
        guard.values().any(|r| r.status.is_active())
    }

    pub async fn active_run_ids(&self) -> Vec<String> {
        let guard = self.runs.read().await;
        guard
            .values()
            .filter(|r| r.status.is_active())
            .map(|r| r.run_id.clone())
            .collect()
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
            interrupted: false,
            failure_reason: None,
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

        self.spawn_run_task(run_id, job.root, req.mode, None).await?;
        Ok(record)
    }

    async fn spawn_run_task(
        &self,
        run_id: String,
        job_dir: PathBuf,
        mode: String,
        resume_checkpoint: Option<PathBuf>,
    ) -> Result<(), String> {
        let cpu_policy = self.resource_policy.read().await.cpu.clone();
        let worker_script = self.repo_root.join("physics").join("worker").join("main.py");
        let mut runner = default_runner();
        let translated_job_dir = runner.translate_path(&job_dir)?;

        let mut args = vec![
            "--mode".to_string(),
            mode,
            "--run-id".to_string(),
            run_id.clone(),
            "--job-dir".to_string(),
            translated_job_dir,
        ];
        if let Some(ckpt_path) = resume_checkpoint {
            let translated_ckpt = runner.translate_path(&ckpt_path)?;
            args.push("--resume-checkpoint".to_string());
            args.push(translated_ckpt);
        }

        let spec = WorkerSpec::new(worker_script, job_dir.clone(), args)
            .with_cpu_policy(&cpu_policy);
        runner.spawn_worker(&spec)?;

        let runner_arc = Arc::new(Mutex::new(runner));
        let pause_flag = Arc::new(AtomicBool::new(false));
        let cancel_flag = Arc::new(AtomicBool::new(false));

        {
            let mut active = self.active_runners.write().await;
            active.insert(
                run_id.clone(),
                ActiveRunHandle {
                    runner: Arc::clone(&runner_arc),
                    pause_requested: Arc::clone(&pause_flag),
                    cancel_requested: Arc::clone(&cancel_flag),
                },
            );
        }

        let runs_map = Arc::clone(&self.runs);
        let active_map = Arc::clone(&self.active_runners);
        let wakelock = self.wakelock.clone();
        let events_path = job_dir.join("events.jsonl");

        tokio::spawn(async move {
            let _wake_guard = wakelock.acquire(&run_id).ok();
            let outcome = poll_runner_to_exit(&runner_arc).await;

            // Remove active handle once process has exited or been terminated.
            {
                let mut active = active_map.write().await;
                active.remove(&run_id);
            }

            if cancel_flag.load(Ordering::SeqCst) || pause_flag.load(Ordering::SeqCst) {
                return;
            }

            let mut guard = runs_map.write().await;
            if let Some(entry) = guard.get_mut(&run_id) {
                if !entry.status.is_active() {
                    return;
                }
                entry.updated_at_utc = Utc::now().to_rfc3339();
                match outcome {
                    Ok(code) if code == 0 => {
                        entry.status = RunState::Completed;
                        entry.exit_code = Some(code);
                    }
                    Ok(code) => {
                        let reason = format!("worker interrupted unexpectedly (exit code {})", code);
                        entry.status = RunState::Failed;
                        entry.interrupted = true;
                        entry.failure_reason = Some(reason.clone());
                        entry.exit_code = Some(code);
                        entry.error = Some(reason.clone());
                        let _ = write_interrupted_result_summary(&job_dir, &run_id, &reason);
                        let _ = append_event_jsonl(
                            &events_path,
                            &WorkerEvent {
                                ts_utc: Utc::now().to_rfc3339(),
                                run_id: run_id.clone(),
                                event_type: EventType::Error,
                                stage: "run_lifecycle".to_string(),
                                progress_pct: 100.0,
                                payload: json!({
                                    "interrupted": true,
                                    "failure_reason": reason,
                                    "exit_code": code,
                                }),
                            },
                        );
                    }
                    Err(err) => {
                        let reason = format!("worker interrupted: {}", err);
                        entry.status = RunState::Failed;
                        entry.interrupted = true;
                        entry.failure_reason = Some(reason.clone());
                        entry.error = Some(reason.clone());
                        let _ = write_interrupted_result_summary(&job_dir, &run_id, &reason);
                        let _ = append_event_jsonl(
                            &events_path,
                            &WorkerEvent {
                                ts_utc: Utc::now().to_rfc3339(),
                                run_id: run_id.clone(),
                                event_type: EventType::Error,
                                stage: "run_lifecycle".to_string(),
                                progress_pct: 100.0,
                                payload: json!({
                                    "interrupted": true,
                                    "failure_reason": reason,
                                }),
                            },
                        );
                    }
                }
            }
        });

        Ok(())
    }

    pub async fn pause_run(&self, run_id: &str) -> Result<RunRecord, String> {
        let (job_dir, events_path) = {
            let guard = self.runs.read().await;
            let rec = guard
                .get(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            let mut sm = RunLifecycleStateMachine::new(rec.status);
            sm.apply(LifecycleEvent::PauseRequested)?;
            (PathBuf::from(&rec.job_dir), PathBuf::from(&rec.events_path))
        };

        // Request cooperative pause via signal file and flag.
        let pause_signal = job_dir.join(".pause_request");
        let _ = std::fs::write(&pause_signal, Utc::now().to_rfc3339());

        let handle = {
            let mut active = self.active_runners.write().await;
            active.remove(run_id)
        };

        if let Some(h) = handle {
            h.pause_requested.store(true, Ordering::SeqCst);
            // Allow cooperative worker up to 1.5s to flush checkpoint and exit cleanly.
            let mut exited_cleanly = false;
            for _ in 0..30 {
                let status = h
                    .runner
                    .lock()
                    .map_err(|_| "runner lock poisoned".to_string())?
                    .status()?;
                if matches!(status, ProcessStatus::Exited { .. } | ProcessStatus::Terminated) {
                    exited_cleanly = true;
                    break;
                }
                tokio::time::sleep(Duration::from_millis(50)).await;
            }
            if !exited_cleanly {
                h.runner
                    .lock()
                    .map_err(|_| "runner lock poisoned".to_string())?
                    .terminate_process_tree()?;
            }
        }

        // Ensure checkpoints/checkpoint.json exists on disk so Resume can restore deterministically.
        if !checkpoint_file_path(&job_dir).exists() {
            let record = CheckpointRecord {
                schema_version: "1.0.0".to_string(),
                run_id: run_id.to_string(),
                created_utc: Utc::now().to_rfc3339(),
                stage: "paused_by_host".to_string(),
                completed_steps: 0,
                total_steps: 1,
                progress_pct: 0.0,
                state: json!({ "paused_by": "host" }),
            };
            write_checkpoint(&job_dir, &record)?;
            append_event_jsonl(
                &events_path,
                &WorkerEvent {
                    ts_utc: Utc::now().to_rfc3339(),
                    run_id: run_id.to_string(),
                    event_type: EventType::Checkpoint,
                    stage: "paused_by_host".to_string(),
                    progress_pct: 0.0,
                    payload: json!({
                        "checkpoint_file": "checkpoints/checkpoint.json",
                        "reason": "user_pause",
                    }),
                },
            )?;
        }

        let mut guard = self.runs.write().await;
        let rec = guard
            .get_mut(run_id)
            .ok_or_else(|| format!("run not found: {}", run_id))?;
        rec.status = RunState::Paused;
        rec.interrupted = false;
        rec.failure_reason = None;
        rec.error = None;
        rec.updated_at_utc = Utc::now().to_rfc3339();
        Ok(rec.clone())
    }

    pub async fn resume_run(&self, run_id: &str) -> Result<RunRecord, String> {
        let (job_dir, mode) = {
            let guard = self.runs.read().await;
            let rec = guard
                .get(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            let mut sm = RunLifecycleStateMachine::new(rec.status);
            sm.apply(LifecycleEvent::UserResumeRequested)?;
            (PathBuf::from(&rec.job_dir), rec.mode.clone())
        };

        // Verify checkpoint exists and is readable before resuming.
        let _ckpt = read_checkpoint(&job_dir)?;
        let ckpt_path = checkpoint_file_path(&job_dir);
        let pause_signal = job_dir.join(".pause_request");
        let _ = std::fs::remove_file(&pause_signal);

        let updated = {
            let mut guard = self.runs.write().await;
            let rec = guard
                .get_mut(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            rec.status = RunState::Running;
            rec.interrupted = false;
            rec.failure_reason = None;
            rec.error = None;
            rec.updated_at_utc = Utc::now().to_rfc3339();
            rec.clone()
        };

        self.spawn_run_task(run_id.to_string(), job_dir, mode, Some(ckpt_path))
            .await?;
        Ok(updated)
    }

    pub async fn cancel_run(&self, run_id: &str) -> Result<RunRecord, String> {
        let job_dir = {
            let guard = self.runs.read().await;
            let rec = guard
                .get(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            let mut sm = RunLifecycleStateMachine::new(rec.status);
            sm.apply(LifecycleEvent::CancelRequested)?;
            PathBuf::from(&rec.job_dir)
        };

        let handle = {
            let mut active = self.active_runners.write().await;
            active.remove(run_id)
        };

        if let Some(h) = handle {
            h.cancel_requested.store(true, Ordering::SeqCst);
            h.runner
                .lock()
                .map_err(|_| "runner lock poisoned".to_string())?
                .terminate_process_tree()?;
        }

        // Discard partial results while preserving immutable provenance and events.jsonl.
        discard_partial_results(&job_dir)?;

        let mut guard = self.runs.write().await;
        let rec = guard
            .get_mut(run_id)
            .ok_or_else(|| format!("run not found: {}", run_id))?;
        rec.status = RunState::Cancelled;
        rec.interrupted = false;
        rec.failure_reason = None;
        rec.error = None;
        rec.updated_at_utc = Utc::now().to_rfc3339();
        Ok(rec.clone())
    }

    pub async fn terminate_all_active_runs(&self) -> usize {
        let ids: Vec<String> = {
            let active = self.active_runners.read().await;
            active.keys().cloned().collect()
        };
        let count = ids.len();
        for run_id in ids {
            let _ = self.cancel_run(&run_id).await;
        }
        self.wakelock.force_release_all();
        count
    }

    pub async fn set_cpu_policy(&self, policy: CpuPolicy) {
        let mut guard = self.resource_policy.write().await;
        guard.cpu = policy;
    }
}

async fn poll_runner_to_exit(
    runner_arc: &Arc<Mutex<Box<dyn SolverRunner>>>,
) -> Result<i32, String> {
    loop {
        let status = {
            let mut guard = runner_arc
                .lock()
                .map_err(|_| "runner lock poisoned".to_string())?;
            guard.status()?
        };
        match status {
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
