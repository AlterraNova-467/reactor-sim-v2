use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::json;

use crate::jobs::events::{EventType, WorkerEvent};
use crate::resources::memory::{detect_system_memory, MemoryPolicy, MemorySnapshot};

pub trait MemorySampler: Send + Sync {
    fn sample(&self) -> Result<MemorySnapshot, String>;
}

#[derive(Debug, Default)]
pub struct SystemMemorySampler;

impl MemorySampler for SystemMemorySampler {
    fn sample(&self) -> Result<MemorySnapshot, String> {
        detect_system_memory()
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum WatchdogRunPhase {
    Running,
    Paused,
}

/// Actions produced by the memory watchdog.
/// By design, the watchdog NEVER cancels a healthy run: exceeding the cap
/// triggers Pause + Checkpoint, and sustained pressure while paused prompts the user.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "action", rename_all = "snake_case")]
pub enum WatchdogAction {
    Ok,
    Warn {
        used_bytes: u64,
        cap_bytes: u64,
        ratio: f64,
        message: String,
    },
    PauseAndCheckpoint {
        used_bytes: u64,
        cap_bytes: u64,
        message: String,
    },
    PromptUserRamAboveCap {
        used_bytes: u64,
        cap_bytes: u64,
        message: String,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MemoryWatchdog {
    pub policy: MemoryPolicy,
    pub warnings_emitted: u64,
    pub pauses_triggered: u64,
    pub user_prompt_pending: bool,
}

impl MemoryWatchdog {
    pub fn new(policy: MemoryPolicy) -> Self {
        Self {
            policy,
            warnings_emitted: 0,
            pauses_triggered: 0,
            user_prompt_pending: false,
        }
    }

    pub fn evaluate(
        &mut self,
        phase: WatchdogRunPhase,
        snapshot: &MemorySnapshot,
    ) -> WatchdogAction {
        let used = snapshot.used_bytes;
        let cap = self.policy.cap_bytes;
        let ratio = if cap > 0 {
            used as f64 / cap as f64
        } else {
            1.0
        };

        if self.policy.exceeds_cap(used) {
            match phase {
                WatchdogRunPhase::Running => {
                    self.pauses_triggered += 1;
                    self.warnings_emitted += 1;
                    WatchdogAction::PauseAndCheckpoint {
                        used_bytes: used,
                        cap_bytes: cap,
                        message: format!(
                            "System RAM usage ({} MiB) exceeded configured cap ({} MiB). Pausing run and writing checkpoint; run is not cancelled.",
                            used / (1024 * 1024),
                            cap / (1024 * 1024)
                        ),
                    }
                }
                WatchdogRunPhase::Paused => {
                    self.user_prompt_pending = true;
                    WatchdogAction::PromptUserRamAboveCap {
                        used_bytes: used,
                        cap_bytes: cap,
                        message: format!(
                            "System RAM usage ({} MiB) remains above cap ({} MiB) while run is paused. Free memory, raise the RAM cap, or cancel the run.",
                            used / (1024 * 1024),
                            cap / (1024 * 1024)
                        ),
                    }
                }
            }
        } else if self.policy.is_warning(used) {
            self.user_prompt_pending = false;
            self.warnings_emitted += 1;
            WatchdogAction::Warn {
                used_bytes: used,
                cap_bytes: cap,
                ratio,
                message: format!(
                    "System RAM usage ({} MiB) is approaching configured cap ({} MiB).",
                    used / (1024 * 1024),
                    cap / (1024 * 1024)
                ),
            }
        } else {
            self.user_prompt_pending = false;
            WatchdogAction::Ok
        }
    }

    pub fn poll_with_sampler(
        &mut self,
        phase: WatchdogRunPhase,
        sampler: &dyn MemorySampler,
    ) -> Result<WatchdogAction, String> {
        let snap = sampler.sample()?;
        Ok(self.evaluate(phase, &snap))
    }

    pub fn to_worker_event(&self, run_id: &str, action: &WatchdogAction) -> Option<WorkerEvent> {
        match action {
            WatchdogAction::Ok => None,
            WatchdogAction::Warn {
                used_bytes,
                cap_bytes,
                ratio,
                message,
            } => Some(WorkerEvent {
                ts_utc: Utc::now().to_rfc3339(),
                run_id: run_id.to_string(),
                event_type: EventType::Warning,
                stage: "memory_watchdog".to_string(),
                progress_pct: 0.0,
                payload: json!({
                    "kind": "ram_approaching_cap",
                    "used_bytes": used_bytes,
                    "cap_bytes": cap_bytes,
                    "ratio": ratio,
                    "message": message,
                }),
            }),
            WatchdogAction::PauseAndCheckpoint {
                used_bytes,
                cap_bytes,
                message,
            } => Some(WorkerEvent {
                ts_utc: Utc::now().to_rfc3339(),
                run_id: run_id.to_string(),
                event_type: EventType::Warning,
                stage: "memory_watchdog".to_string(),
                progress_pct: 0.0,
                payload: json!({
                    "kind": "ram_cap_exceeded_pause_checkpoint",
                    "used_bytes": used_bytes,
                    "cap_bytes": cap_bytes,
                    "action": "pause_and_checkpoint",
                    "message": message,
                }),
            }),
            WatchdogAction::PromptUserRamAboveCap {
                used_bytes,
                cap_bytes,
                message,
            } => Some(WorkerEvent {
                ts_utc: Utc::now().to_rfc3339(),
                run_id: run_id.to_string(),
                event_type: EventType::Warning,
                stage: "memory_watchdog".to_string(),
                progress_pct: 0.0,
                payload: json!({
                    "kind": "ram_above_cap_while_paused",
                    "used_bytes": used_bytes,
                    "cap_bytes": cap_bytes,
                    "user_action_required": true,
                    "message": message,
                }),
            }),
        }
    }
}
