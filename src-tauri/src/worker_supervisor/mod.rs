use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::io::Write;
use std::path::PathBuf;

use crate::jobs::checkpoint::write_interrupted_result_summary;
use crate::jobs::events::{append_event_jsonl, EventType, WorkerEvent};
use crate::lifecycle::{LifecycleEvent, RunLifecycleState, RunLifecycleStateMachine};

pub const MAX_WORKER_RESTARTS: u32 = 2;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum RestartDecision {
    Restart {
        attempt: u32,
        max_restarts: u32,
        reason: String,
    },
    FailInterrupted {
        total_crashes: u32,
        max_restarts: u32,
        primary_reason: String,
    },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CrashNoticePayload {
    pub run_id: String,
    pub primary_reason: String,
    pub restart_count: u32,
    pub max_restarts: u32,
    pub is_terminal: bool,
    pub diagnostic_log: String,
}

#[derive(Debug, Clone)]
pub struct SupervisedRunOutcome {
    pub final_state: RunLifecycleState,
    pub interrupted: bool,
    pub restarts_used: u32,
    pub total_attempts: u32,
    pub primary_failure_reason: Option<String>,
    pub notices: Vec<CrashNoticePayload>,
}

pub struct WorkerSupervisor {
    run_id: String,
    job_dir: PathBuf,
    max_restarts: u32,
    restarts_used: u32,
    total_crashes: u32,
}

impl WorkerSupervisor {
    pub fn new(run_id: impl Into<String>, job_dir: PathBuf) -> Self {
        Self::with_max_restarts(run_id, job_dir, MAX_WORKER_RESTARTS)
    }

    pub fn with_max_restarts(
        run_id: impl Into<String>,
        job_dir: PathBuf,
        max_restarts: u32,
    ) -> Self {
        Self {
            run_id: run_id.into(),
            job_dir,
            max_restarts,
            restarts_used: 0,
            total_crashes: 0,
        }
    }

    pub fn restarts_used(&self) -> u32 {
        self.restarts_used
    }

    pub fn total_crashes(&self) -> u32 {
        self.total_crashes
    }

    pub fn max_restarts(&self) -> u32 {
        self.max_restarts
    }

    fn append_worker_log(&self, line: &str) -> Result<(), String> {
        std::fs::create_dir_all(&self.job_dir)
            .map_err(|e| format!("failed to create job_dir for worker.log: {}", e))?;
        let log_path = self.job_dir.join("worker.log");
        let mut fh = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .open(&log_path)
            .map_err(|e| format!("failed to open worker.log: {}", e))?;
        writeln!(fh, "[{}] {}", Utc::now().to_rfc3339(), line)
            .map_err(|e| format!("failed to write worker.log: {}", e))?;
        fh.flush()
            .map_err(|e| format!("failed to flush worker.log: {}", e))?;
        Ok(())
    }

    pub fn record_crash(
        &mut self,
        crash_reason: &str,
        diagnostic_detail: &str,
    ) -> Result<(RestartDecision, CrashNoticePayload), String> {
        self.total_crashes += 1;
        let events_path = self.job_dir.join("events.jsonl");

        if self.restarts_used < self.max_restarts {
            self.restarts_used += 1;
            let attempt = self.restarts_used;
            self.append_worker_log(&format!(
                "Worker crash detected ({}). Scheduling automatic restart {}/{}. Detail: {}",
                crash_reason, attempt, self.max_restarts, diagnostic_detail
            ))?;

            append_event_jsonl(
                &events_path,
                &WorkerEvent {
                    ts_utc: Utc::now().to_rfc3339(),
                    run_id: self.run_id.clone(),
                    event_type: EventType::Warning,
                    stage: "worker_supervisor".to_string(),
                    progress_pct: 0.0,
                    payload: json!({
                        "kind": "worker_crash_restart",
                        "restart_count": attempt,
                        "max_restarts": self.max_restarts,
                        "primary_reason": crash_reason,
                        "diagnostic_detail": diagnostic_detail,
                    }),
                },
            )?;

            let notice = CrashNoticePayload {
                run_id: self.run_id.clone(),
                primary_reason: crash_reason.to_string(),
                restart_count: attempt,
                max_restarts: self.max_restarts,
                is_terminal: false,
                diagnostic_log: diagnostic_detail.to_string(),
            };
            Ok((
                RestartDecision::Restart {
                    attempt,
                    max_restarts: self.max_restarts,
                    reason: crash_reason.to_string(),
                },
                notice,
            ))
        } else {
            let primary_reason = format!(
                "Worker crashed {} times (exceeded {} automatic restarts): {}",
                self.total_crashes, self.max_restarts, crash_reason
            );
            self.append_worker_log(&format!(
                "Worker restart limit reached ({}/{}). Marking run Interrupted/failed: {}. Detail: {}",
                self.restarts_used, self.max_restarts, primary_reason, diagnostic_detail
            ))?;

            append_event_jsonl(
                &events_path,
                &WorkerEvent {
                    ts_utc: Utc::now().to_rfc3339(),
                    run_id: self.run_id.clone(),
                    event_type: EventType::Error,
                    stage: "worker_supervisor".to_string(),
                    progress_pct: 100.0,
                    payload: json!({
                        "kind": "worker_crash_limit_exceeded",
                        "interrupted": true,
                        "restart_count": self.restarts_used,
                        "max_restarts": self.max_restarts,
                        "total_crashes": self.total_crashes,
                        "primary_reason": primary_reason,
                        "diagnostic_detail": diagnostic_detail,
                    }),
                },
            )?;

            write_interrupted_result_summary(&self.job_dir, &self.run_id, &primary_reason)?;

            let notice = CrashNoticePayload {
                run_id: self.run_id.clone(),
                primary_reason: primary_reason.clone(),
                restart_count: self.restarts_used,
                max_restarts: self.max_restarts,
                is_terminal: true,
                diagnostic_log: diagnostic_detail.to_string(),
            };
            Ok((
                RestartDecision::FailInterrupted {
                    total_crashes: self.total_crashes,
                    max_restarts: self.max_restarts,
                    primary_reason,
                },
                notice,
            ))
        }
    }

    /// Execute a worker attempt closure under the 2-restart supervision policy.
    /// attempt_fn(attempt_index) returns Ok(()) on clean completion or
    /// Err((primary_reason, diagnostic_detail)) on worker crash.
    pub fn execute_supervised<F>(&mut self, mut attempt_fn: F) -> Result<SupervisedRunOutcome, String>
    where
        F: FnMut(u32) -> Result<(), (String, String)>,
    {
        let mut sm = RunLifecycleStateMachine::new(RunLifecycleState::Running);
        let mut notices = Vec::new();
        let mut attempts: u32 = 0;

        loop {
            attempts += 1;
            match attempt_fn(attempts) {
                Ok(()) => {
                    sm.apply(LifecycleEvent::Complete)?;
                    return Ok(SupervisedRunOutcome {
                        final_state: sm.state(),
                        interrupted: false,
                        restarts_used: self.restarts_used,
                        total_attempts: attempts,
                        primary_failure_reason: None,
                        notices,
                    });
                }
                Err((reason, detail)) => {
                    let (decision, notice) = self.record_crash(&reason, &detail)?;
                    notices.push(notice);
                    match decision {
                        RestartDecision::Restart { .. } => continue,
                        RestartDecision::FailInterrupted { primary_reason, .. } => {
                            sm.apply(LifecycleEvent::Interrupt {
                                reason: primary_reason.clone(),
                            })?;
                            return Ok(SupervisedRunOutcome {
                                final_state: sm.state(),
                                interrupted: sm.is_interrupted(),
                                restarts_used: self.restarts_used,
                                total_attempts: attempts,
                                primary_failure_reason: Some(primary_reason),
                                notices,
                            });
                        }
                    }
                }
            }
        }
    }
}
