use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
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
use crate::jobs::folder::{update_provenance_execution_state, JobFolder};
use crate::library::{
    default_example_root, default_library_root, DesignLibrary, DiskSpaceCheckRequest,
    DiskSpaceProvider, SystemDiskSpaceProvider,
};
use crate::lifecycle::{LifecycleEvent, RunLifecycleState, RunLifecycleStateMachine};
use crate::resources::{CpuPolicy, ResourcePolicy, WakeLockManager};
use crate::solver_runner::{default_runner, ProcessStatus, SolverRunner, WorkerSpec};
use crate::watchdog::{
    MemorySampler, MemoryWatchdog, SystemMemorySampler, WatchdogAction, WatchdogRunPhase,
};
use crate::worker_supervisor::WorkerSupervisor;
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
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub quality: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub run_config: Option<RunConfigRequest>,
}

#[derive(Debug, Clone, Serialize, Deserialize, Default, PartialEq, Eq)]
pub struct RunConfigRequest {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub particles: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub inactive: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub batches: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seed: Option<u64>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CreateRunRequest {
    #[serde(default = "default_run_mode")]
    pub mode: String,
    #[serde(default)]
    pub run_id: Option<String>,
    #[serde(default)]
    pub input_design: Option<Value>,
    #[serde(default)]
    pub quality: Option<String>,
    #[serde(default)]
    pub run_config: Option<RunConfigRequest>,
}

fn default_run_mode() -> String {
    "probe".to_string()
}

const ALLOWED_RUN_MODES: [&str; 3] = ["probe", "checkpoint_loop", "eigenvalue"];
const ALLOWED_QUALITIES: [&str; 4] = ["quick", "standard", "high", "custom"];

pub fn validate_create_run_request(req: &CreateRunRequest) -> Result<(), String> {
    if !ALLOWED_RUN_MODES.contains(&req.mode.as_str()) {
        return Err(format!(
            "unsupported run mode '{}'; expected probe, checkpoint_loop, or eigenvalue",
            req.mode
        ));
    }
    if req.mode != "eigenvalue" {
        return Ok(());
    }
    if req.input_design.is_none() {
        return Err("eigenvalue mode requires input_design".to_string());
    }
    let quality = req
        .quality
        .as_deref()
        .map(str::trim)
        .filter(|s| !s.is_empty())
        .ok_or_else(|| "eigenvalue mode requires quality".to_string())?;
    if !ALLOWED_QUALITIES.contains(&quality) {
        return Err(format!(
            "unsupported quality '{}'; expected quick, standard, high, or custom",
            quality
        ));
    }
    if quality == "custom" {
        let cfg = req
            .run_config
            .as_ref()
            .ok_or_else(|| "custom quality requires run_config".to_string())?;
        let particles = cfg
            .particles
            .ok_or_else(|| "custom run_config.particles is required".to_string())?;
        let inactive = cfg
            .inactive
            .ok_or_else(|| "custom run_config.inactive is required".to_string())?;
        let batches = cfg
            .batches
            .ok_or_else(|| "custom run_config.batches is required".to_string())?;
        if particles < 1 {
            return Err("custom run_config.particles must be >= 1".to_string());
        }
        if batches <= inactive {
            return Err("custom run_config.batches must be greater than inactive".to_string());
        }
        if batches < 1 {
            return Err("custom run_config.batches must be >= 1".to_string());
        }
    }
    Ok(())
}

pub fn build_worker_args(
    mode: &str,
    run_id: &str,
    job_dir: &str,
    resume_checkpoint: Option<&str>,
    quality: Option<&str>,
    run_config: Option<&RunConfigRequest>,
) -> Vec<String> {
    let mut args = vec![
        "--mode".to_string(),
        mode.to_string(),
        "--run-id".to_string(),
        run_id.to_string(),
        "--job-dir".to_string(),
        job_dir.to_string(),
    ];
    if mode == "eigenvalue" {
        if let Some(q) = quality {
            args.push("--quality".to_string());
            args.push(q.to_string());
        }
        if let Some(cfg) = run_config {
            if let Some(v) = cfg.particles {
                args.push("--particles".to_string());
                args.push(v.to_string());
            }
            if let Some(v) = cfg.inactive {
                args.push("--inactive".to_string());
                args.push(v.to_string());
            }
            if let Some(v) = cfg.batches {
                args.push("--batches".to_string());
                args.push(v.to_string());
            }
            if let Some(v) = cfg.seed {
                args.push("--seed".to_string());
                args.push(v.to_string());
            }
        }
    }
    if let Some(ckpt_path) = resume_checkpoint {
        args.push("--resume-checkpoint".to_string());
        args.push(ckpt_path.to_string());
    }
    args
}

fn read_result_summary_status(job_dir: &Path) -> Option<String> {
    let path = job_dir.join("result_summary.json");
    let raw = std::fs::read_to_string(path).ok()?;
    let value: Value = serde_json::from_str(&raw).ok()?;
    value
        .get("status")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string())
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
    pub library_root: PathBuf,
    pub example_designs_root: PathBuf,
    pub disk_space: Arc<dyn DiskSpaceProvider>,
    pub runs: Arc<RwLock<HashMap<String, RunRecord>>>,
    active_runners: Arc<RwLock<HashMap<String, ActiveRunHandle>>>,
    pub resource_policy: Arc<RwLock<ResourcePolicy>>,
    pub wakelock: WakeLockManager,
    watchdog_started: Arc<AtomicBool>,
    pub memory_sampler: Arc<dyn MemorySampler>,
    watchdogs: Arc<Mutex<HashMap<String, MemoryWatchdog>>>,
    last_watchdog_action: Arc<Mutex<HashMap<String, u8>>>,
}

impl AppState {
    pub fn new(api_bind: String, repo_root: PathBuf, jobs_root: PathBuf) -> Self {
        Self {
            api_bind,
            repo_root: repo_root.clone(),
            jobs_root,
            library_root: default_library_root(),
            example_designs_root: default_example_root(&repo_root),
            disk_space: Arc::new(SystemDiskSpaceProvider),
            runs: Arc::new(RwLock::new(HashMap::new())),
            active_runners: Arc::new(RwLock::new(HashMap::new())),
            resource_policy: Arc::new(RwLock::new(ResourcePolicy::default_from_system())),
            wakelock: WakeLockManager::new(),
            watchdog_started: Arc::new(AtomicBool::new(false)),
            memory_sampler: Arc::new(SystemMemorySampler),
            watchdogs: Arc::new(Mutex::new(HashMap::new())),
            last_watchdog_action: Arc::new(Mutex::new(HashMap::new())),
        }
    }

    pub fn set_memory_sampler(&mut self, sampler: Arc<dyn MemorySampler>) {
        self.memory_sampler = sampler;
    }

    pub fn set_library_roots(&mut self, library_root: PathBuf, example_designs_root: PathBuf) {
        self.library_root = library_root;
        self.example_designs_root = example_designs_root;
    }

    pub fn set_disk_space_provider(&mut self, provider: Arc<dyn DiskSpaceProvider>) {
        self.disk_space = provider;
    }

    pub fn design_library(&self) -> DesignLibrary {
        DesignLibrary::new(
            self.library_root.clone(),
            self.example_designs_root.clone(),
            self.jobs_root.clone(),
        )
        .with_disk_provider(Arc::clone(&self.disk_space))
    }

    pub async fn poll_memory_watchdog(&self) -> Result<(), String> {
        self.watchdog_tick().await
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

    pub async fn create_and_launch_run(&self, req: CreateRunRequest) -> Result<RunRecord, String> {
        validate_create_run_request(&req)?;
        let run_id = req
            .run_id
            .filter(|s| !s.trim().is_empty())
            .unwrap_or_else(|| format!("run-{}", Uuid::new_v4().simple()));
        if !crate::jobs::feedback::is_valid_run_id(&run_id) {
            return Err(format!("invalid run_id: {}", run_id));
        }

        let disk_check = self
            .design_library()
            .pre_run_disk_check(&DiskSpaceCheckRequest {
                preset: req
                    .input_design
                    .as_ref()
                    .and_then(|d| d.get("run_settings"))
                    .and_then(|s| s.get("preset"))
                    .and_then(|p| p.as_str())
                    .map(|s| s.to_string()),
                required_bytes: None,
                warning_bytes: None,
                path: Some(self.jobs_root.to_string_lossy().to_string()),
            })
            .map_err(|e| e.to_ipc_string())?;
        if disk_check.blocked {
            return Err(serde_json::to_string(&disk_check).unwrap_or_else(|_| {
                format!(
                    "run blocked: free disk space {} bytes is below required {} bytes",
                    disk_check.free_bytes, disk_check.required_bytes
                )
            }));
        }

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
            quality: req.quality.clone(),
            run_config: req.run_config.clone(),
        };

        {
            let mut guard = self.runs.write().await;
            guard.insert(run_id.clone(), record.clone());
        }

        if let Err(err) = self
            .spawn_run_task(
                run_id.clone(),
                job.root,
                req.mode,
                req.quality,
                req.run_config,
                None,
            )
            .await
        {
            self.mark_run_failed(&run_id, &err).await;
            return Err(err);
        }
        self.ensure_watchdog_loop();
        Ok(record)
    }

    async fn mark_run_failed(&self, run_id: &str, reason: &str) {
        let mut guard = self.runs.write().await;
        if let Some(entry) = guard.get_mut(run_id) {
            entry.status = RunState::Failed;
            entry.interrupted = true;
            entry.failure_reason = Some(reason.to_string());
            entry.error = Some(reason.to_string());
            entry.updated_at_utc = Utc::now().to_rfc3339();
        }
    }

    async fn spawn_run_task(
        &self,
        run_id: String,
        job_dir: PathBuf,
        mode: String,
        quality: Option<String>,
        run_config: Option<RunConfigRequest>,
        resume_checkpoint: Option<PathBuf>,
    ) -> Result<(), String> {
        let runner_arc = spawn_worker_process(
            &self.repo_root,
            &self.resource_policy,
            &job_dir,
            &run_id,
            WorkerLaunchArgs {
                mode: &mode,
                quality: quality.as_deref(),
                run_config: run_config.as_ref(),
                resume_checkpoint: resume_checkpoint.clone(),
            },
        )
        .await?;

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
        let repo_root = self.repo_root.clone();
        let resource_policy = Arc::clone(&self.resource_policy);
        let quality_spawn = quality.clone();
        let run_config_spawn = run_config.clone();

        tokio::spawn(async move {
            let _wake_guard = wakelock.acquire(&run_id).ok();
            let mut supervisor = WorkerSupervisor::new(run_id.clone(), job_dir.clone());
            let mut current_runner = runner_arc;
            let mut resume_checkpoint = resume_checkpoint;

            loop {
                let outcome = poll_runner_to_exit(&current_runner).await;

                if cancel_flag.load(Ordering::SeqCst) || pause_flag.load(Ordering::SeqCst) {
                    let mut active = active_map.write().await;
                    active.remove(&run_id);
                    return;
                }

                match outcome {
                    Ok(0) => {
                        let mut active = active_map.write().await;
                        active.remove(&run_id);
                        drop(active);
                        let summary_status = read_result_summary_status(&job_dir);
                        let mut guard = runs_map.write().await;
                        if let Some(entry) = guard.get_mut(&run_id) {
                            if entry.status.is_active() {
                                if summary_status.as_deref() == Some("paused") {
                                    entry.status = RunState::Paused;
                                    entry.interrupted = false;
                                    entry.failure_reason = None;
                                    entry.error = None;
                                } else if summary_status.as_deref() == Some("failed") {
                                    entry.status = RunState::Failed;
                                    entry.interrupted = false;
                                    entry.failure_reason =
                                        Some("eigenvalue worker reported failed".to_string());
                                } else {
                                    entry.status = RunState::Completed;
                                }
                                entry.exit_code = Some(0);
                                entry.updated_at_utc = Utc::now().to_rfc3339();
                            }
                        }
                        return;
                    }
                    other => {
                        if let Some(status) = read_result_summary_status(&job_dir) {
                            if status == "failed" || status == "paused" {
                                let mut active = active_map.write().await;
                                active.remove(&run_id);
                                drop(active);
                                let mut guard = runs_map.write().await;
                                if let Some(entry) = guard.get_mut(&run_id) {
                                    if entry.status.is_active() {
                                        if status == "paused" {
                                            entry.status = RunState::Paused;
                                            entry.interrupted = false;
                                            entry.failure_reason = None;
                                            entry.error = None;
                                        } else {
                                            entry.status = RunState::Failed;
                                            entry.interrupted = false;
                                            let reason = std::fs::read_to_string(
                                                job_dir.join("result_summary.json"),
                                            )
                                            .ok()
                                            .and_then(|raw| {
                                                serde_json::from_str::<Value>(&raw).ok()
                                            })
                                            .and_then(|v| {
                                                v.get("failure_reason")
                                                    .and_then(|r| r.as_str())
                                                    .map(|s| s.to_string())
                                            })
                                            .unwrap_or_else(|| {
                                                "eigenvalue worker reported failed".to_string()
                                            });
                                            entry.failure_reason = Some(reason.clone());
                                            entry.error = Some(reason);
                                        }
                                        if let Ok(code) = other {
                                            entry.exit_code = Some(code);
                                        }
                                        entry.updated_at_utc = Utc::now().to_rfc3339();
                                    }
                                }
                                return;
                            }
                        }
                        let (reason, detail, exit_code) = match other {
                            Ok(code) => (
                                format!("worker interrupted unexpectedly (exit code {})", code),
                                format!("exit_code={}", code),
                                Some(code),
                            ),
                            Err(err) => (format!("worker interrupted: {}", err), err, None),
                        };
                        match supervisor.record_crash(&reason, &detail) {
                            Ok((crate::worker_supervisor::RestartDecision::Restart { .. }, _)) => {
                                match spawn_worker_process(
                                    &repo_root,
                                    &resource_policy,
                                    &job_dir,
                                    &run_id,
                                    WorkerLaunchArgs {
                                        mode: &mode,
                                        quality: quality_spawn.as_deref(),
                                        run_config: run_config_spawn.as_ref(),
                                        resume_checkpoint: resume_checkpoint.clone(),
                                    },
                                )
                                .await
                                {
                                    Ok(next_runner) => {
                                        current_runner = Arc::clone(&next_runner);
                                        let mut active = active_map.write().await;
                                        if let Some(handle) = active.get_mut(&run_id) {
                                            handle.runner = next_runner;
                                        } else {
                                            active.insert(
                                                run_id.clone(),
                                                ActiveRunHandle {
                                                    runner: next_runner,
                                                    pause_requested: Arc::clone(&pause_flag),
                                                    cancel_requested: Arc::clone(&cancel_flag),
                                                },
                                            );
                                        }
                                        if checkpoint_file_path(&job_dir).exists() {
                                            resume_checkpoint =
                                                Some(checkpoint_file_path(&job_dir));
                                        }
                                        continue;
                                    }
                                    Err(spawn_err) => {
                                        let fail_reason = format!(
                                            "worker restart failed after crash: {}",
                                            spawn_err
                                        );
                                        finish_failed_run(
                                            &runs_map,
                                            &active_map,
                                            &run_id,
                                            &job_dir,
                                            &events_path,
                                            &fail_reason,
                                            exit_code,
                                        )
                                        .await;
                                        return;
                                    }
                                }
                            }
                            Ok((
                                crate::worker_supervisor::RestartDecision::FailInterrupted {
                                    primary_reason,
                                    ..
                                },
                                _,
                            )) => {
                                finish_failed_run(
                                    &runs_map,
                                    &active_map,
                                    &run_id,
                                    &job_dir,
                                    &events_path,
                                    &primary_reason,
                                    exit_code,
                                )
                                .await;
                                return;
                            }
                            Err(supervise_err) => {
                                finish_failed_run(
                                    &runs_map,
                                    &active_map,
                                    &run_id,
                                    &job_dir,
                                    &events_path,
                                    &supervise_err,
                                    exit_code,
                                )
                                .await;
                                return;
                            }
                        }
                    }
                }
            }
        });

        Ok(())
    }

    pub async fn pause_run(&self, run_id: &str) -> Result<RunRecord, String> {
        let (job_dir, events_path, mode) = {
            let guard = self.runs.read().await;
            let rec = guard
                .get(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            let mut sm = RunLifecycleStateMachine::new(rec.status);
            sm.apply(LifecycleEvent::PauseRequested)?;
            (
                PathBuf::from(&rec.job_dir),
                PathBuf::from(&rec.events_path),
                rec.mode.clone(),
            )
        };

        // Set the pause flag before the signal file so the monitor task does not
        // treat a cooperative eigenvalue exit as an unexpected completion.
        let handle = {
            let mut active = self.active_runners.write().await;
            if let Some(h) = active.get(run_id) {
                h.pause_requested.store(true, Ordering::SeqCst);
            }
            active.remove(run_id)
        };
        let pause_signal = job_dir.join(".pause_request");
        let _ = std::fs::write(&pause_signal, Utc::now().to_rfc3339());

        if let Some(h) = handle {
            // checkpoint_loop workers finish a step quickly. Eigenvalue workers pause
            // after the current OpenMC batch, so wait until that cooperative exit.
            let mut exited_cleanly = false;
            if mode == "eigenvalue" {
                loop {
                    let status = h
                        .runner
                        .lock()
                        .map_err(|_| "runner lock poisoned".to_string())?
                        .status()?;
                    if matches!(
                        status,
                        ProcessStatus::Exited { .. } | ProcessStatus::Terminated
                    ) {
                        exited_cleanly = true;
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(50)).await;
                }
            } else {
                for _ in 0..30 {
                    let status = h
                        .runner
                        .lock()
                        .map_err(|_| "runner lock poisoned".to_string())?
                        .status()?;
                    if matches!(
                        status,
                        ProcessStatus::Exited { .. } | ProcessStatus::Terminated
                    ) {
                        exited_cleanly = true;
                        break;
                    }
                    tokio::time::sleep(Duration::from_millis(50)).await;
                }
            }
            if !exited_cleanly {
                h.runner
                    .lock()
                    .map_err(|_| "runner lock poisoned".to_string())?
                    .terminate_process_tree()?;
            }
        }

        let summary_status = read_result_summary_status(&job_dir);
        if mode == "eigenvalue" {
            if summary_status.as_deref() == Some("failed") {
                let reason = std::fs::read_to_string(job_dir.join("result_summary.json"))
                    .ok()
                    .and_then(|raw| serde_json::from_str::<Value>(&raw).ok())
                    .and_then(|v| {
                        v.get("failure_reason")
                            .and_then(|r| r.as_str())
                            .map(|s| s.to_string())
                    })
                    .unwrap_or_else(|| "eigenvalue worker reported failed".to_string());
                let mut guard = self.runs.write().await;
                let rec = guard
                    .get_mut(run_id)
                    .ok_or_else(|| format!("run not found: {}", run_id))?;
                rec.status = RunState::Failed;
                rec.interrupted = false;
                rec.failure_reason = Some(reason.clone());
                rec.error = Some(reason.clone());
                rec.updated_at_utc = Utc::now().to_rfc3339();
                return Err(reason);
            }
            if summary_status.as_deref() == Some("completed") {
                let mut guard = self.runs.write().await;
                let rec = guard
                    .get_mut(run_id)
                    .ok_or_else(|| format!("run not found: {}", run_id))?;
                rec.status = RunState::Completed;
                rec.interrupted = false;
                rec.failure_reason = None;
                rec.error = None;
                rec.updated_at_utc = Utc::now().to_rfc3339();
                return Ok(rec.clone());
            }
            if !checkpoint_file_path(&job_dir).exists() {
                return Err(
                    "eigenvalue pause finished without checkpoints/checkpoint.json".to_string(),
                );
            }
        } else if !checkpoint_file_path(&job_dir).exists() {
            // Ensure checkpoints/checkpoint.json exists on disk so Resume can restore deterministically.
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
        if rec.status == RunState::Paused {
            return Ok(rec.clone());
        }
        if rec.status != RunState::Running {
            return Err(format!(
                "invalid run lifecycle transition from {:?} on PauseRequested",
                rec.status
            ));
        }
        rec.status = RunState::Paused;
        rec.interrupted = false;
        rec.failure_reason = None;
        rec.error = None;
        rec.updated_at_utc = Utc::now().to_rfc3339();
        Ok(rec.clone())
    }

    pub async fn resume_run(&self, run_id: &str) -> Result<RunRecord, String> {
        let (job_dir, mode, quality, run_config) = {
            let guard = self.runs.read().await;
            let rec = guard
                .get(run_id)
                .ok_or_else(|| format!("run not found: {}", run_id))?;
            let mut sm = RunLifecycleStateMachine::new(rec.status);
            sm.apply(LifecycleEvent::UserResumeRequested)?;
            (
                PathBuf::from(&rec.job_dir),
                rec.mode.clone(),
                rec.quality.clone(),
                rec.run_config.clone(),
            )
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

        if let Err(err) = self
            .spawn_run_task(
                run_id.to_string(),
                job_dir,
                mode,
                quality,
                run_config,
                Some(ckpt_path),
            )
            .await
        {
            let mut guard = self.runs.write().await;
            if let Some(rec) = guard.get_mut(run_id) {
                rec.status = RunState::Paused;
                rec.error = Some(err.clone());
                rec.updated_at_utc = Utc::now().to_rfc3339();
            }
            return Err(err);
        }
        self.ensure_watchdog_loop();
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

        let cancel_signal = job_dir.join(".cancel_request");
        let _ = std::fs::write(&cancel_signal, Utc::now().to_rfc3339());

        let handle = {
            let mut active = self.active_runners.write().await;
            if let Some(h) = active.get(run_id) {
                h.cancel_requested.store(true, Ordering::SeqCst);
            }
            active.remove(run_id)
        };

        if let Some(h) = handle {
            h.runner
                .lock()
                .map_err(|_| "runner lock poisoned".to_string())?
                .terminate_process_tree()?;
        }

        // Discard partial results while preserving immutable provenance and events.jsonl.
        discard_partial_results(&job_dir)?;
        let events_path = job_dir.join("events.jsonl");
        append_event_jsonl(
            &events_path,
            &WorkerEvent {
                ts_utc: Utc::now().to_rfc3339(),
                run_id: run_id.to_string(),
                event_type: EventType::Warning,
                stage: "cancelled".to_string(),
                progress_pct: 0.0,
                payload: json!({
                    "reason": "cancelled_by_user",
                    "partial_outputs_discarded": true,
                }),
            },
        )?;
        update_provenance_execution_state(&job_dir, "cancelled")?;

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

    fn ensure_watchdog_loop(&self) {
        if self
            .watchdog_started
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_err()
        {
            return;
        }
        let state = self.clone();
        tokio::spawn(async move {
            loop {
                if let Err(err) = state.watchdog_tick().await {
                    eprintln!("memory watchdog tick failed: {}", err);
                }
                tokio::time::sleep(Duration::from_millis(500)).await;
            }
        });
    }

    async fn watchdog_tick(&self) -> Result<(), String> {
        let snapshot = self.memory_sampler.sample()?;
        let policy = self.resource_policy.read().await.memory.clone();
        let runs: Vec<(String, RunState, PathBuf)> = {
            let guard = self.runs.read().await;
            guard
                .values()
                .filter(|r| matches!(r.status, RunState::Running | RunState::Paused))
                .map(|r| (r.run_id.clone(), r.status, PathBuf::from(&r.events_path)))
                .collect()
        };

        for (run_id, status, events_path) in runs {
            let phase = if status == RunState::Paused {
                WatchdogRunPhase::Paused
            } else {
                WatchdogRunPhase::Running
            };
            let action = {
                let mut map = self
                    .watchdogs
                    .lock()
                    .map_err(|_| "watchdog mutex poisoned".to_string())?;
                let watchdog = map
                    .entry(run_id.clone())
                    .or_insert_with(|| MemoryWatchdog::new(policy.clone()));
                watchdog.policy = policy.clone();
                watchdog.evaluate(phase, &snapshot)
            };
            let event = {
                let map = self
                    .watchdogs
                    .lock()
                    .map_err(|_| "watchdog mutex poisoned".to_string())?;
                map.get(&run_id)
                    .and_then(|w| w.to_worker_event(&run_id, &action))
            };
            let kind = watchdog_action_kind(&action);
            let previous = {
                let mut last = self
                    .last_watchdog_action
                    .lock()
                    .map_err(|_| "watchdog action mutex poisoned".to_string())?;
                let previous = last.get(&run_id).copied();
                last.insert(run_id.clone(), kind);
                previous
            };
            let action_changed = previous != Some(kind);
            match action {
                WatchdogAction::Ok => {}
                WatchdogAction::Warn { .. } | WatchdogAction::PromptUserRamAboveCap { .. } => {
                    if action_changed {
                        if let Some(ev) = event {
                            let _ = append_event_jsonl(&events_path, &ev);
                        }
                    }
                }
                WatchdogAction::PauseAndCheckpoint { .. } => {
                    if action_changed {
                        if let Some(ev) = event {
                            let _ = append_event_jsonl(&events_path, &ev);
                        }
                    }
                    if status == RunState::Running {
                        let _ = self.pause_run(&run_id).await;
                    }
                }
            }
        }
        Ok(())
    }
}

fn watchdog_action_kind(action: &WatchdogAction) -> u8 {
    match action {
        WatchdogAction::Ok => 0,
        WatchdogAction::Warn { .. } => 1,
        WatchdogAction::PauseAndCheckpoint { .. } => 2,
        WatchdogAction::PromptUserRamAboveCap { .. } => 3,
    }
}

struct WorkerLaunchArgs<'a> {
    mode: &'a str,
    quality: Option<&'a str>,
    run_config: Option<&'a RunConfigRequest>,
    resume_checkpoint: Option<PathBuf>,
}

async fn spawn_worker_process(
    repo_root: &std::path::Path,
    resource_policy: &Arc<RwLock<ResourcePolicy>>,
    job_dir: &std::path::Path,
    run_id: &str,
    launch: WorkerLaunchArgs<'_>,
) -> Result<Arc<Mutex<Box<dyn SolverRunner>>>, String> {
    let cpu_policy = resource_policy.read().await.cpu.clone();
    let worker_script = repo_root.join("physics").join("worker").join("main.py");
    let mut runner = default_runner();
    let translated_job_dir = runner.translate_path(job_dir)?;
    let translated_ckpt = if let Some(ckpt_path) = launch.resume_checkpoint.as_ref() {
        Some(runner.translate_path(ckpt_path)?)
    } else {
        None
    };
    let args = build_worker_args(
        launch.mode,
        run_id,
        &translated_job_dir,
        translated_ckpt.as_deref(),
        launch.quality,
        launch.run_config,
    );

    let spec =
        WorkerSpec::new(worker_script, job_dir.to_path_buf(), args).with_cpu_policy(&cpu_policy);
    runner.spawn_worker(&spec)?;
    Ok(Arc::new(Mutex::new(runner)))
}

async fn finish_failed_run(
    runs_map: &Arc<RwLock<HashMap<String, RunRecord>>>,
    active_map: &Arc<RwLock<HashMap<String, ActiveRunHandle>>>,
    run_id: &str,
    job_dir: &std::path::Path,
    events_path: &std::path::Path,
    reason: &str,
    exit_code: Option<i32>,
) {
    {
        let mut active = active_map.write().await;
        active.remove(run_id);
    }
    let mut guard = runs_map.write().await;
    if let Some(entry) = guard.get_mut(run_id) {
        if !entry.status.is_active() {
            return;
        }
        entry.status = RunState::Failed;
        entry.interrupted = true;
        entry.failure_reason = Some(reason.to_string());
        entry.exit_code = exit_code;
        entry.error = Some(reason.to_string());
        entry.updated_at_utc = Utc::now().to_rfc3339();
        let _ = write_interrupted_result_summary(job_dir, run_id, reason);
        let _ = append_event_jsonl(
            events_path,
            &WorkerEvent {
                ts_utc: Utc::now().to_rfc3339(),
                run_id: run_id.to_string(),
                event_type: EventType::Error,
                stage: "run_lifecycle".to_string(),
                progress_pct: 100.0,
                payload: json!({
                    "interrupted": true,
                    "failure_reason": reason,
                    "exit_code": exit_code,
                }),
            },
        );
        let _ = update_provenance_execution_state(job_dir, "failed");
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
