use serde::{Deserialize, Serialize};

use crate::state::AppState;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "decision", rename_all = "snake_case")]
pub enum CloseRequestDecision {
    AllowClose,
    PromptActiveRuns { active_run_ids: Vec<String> },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ShutdownReport {
    pub terminated_runs: usize,
    pub wakelock_engaged: bool,
}

pub struct ShutdownCoordinator;

impl ShutdownCoordinator {
    /// Evaluate whether the app can close immediately or must prompt the user
    /// because one or more simulation runs are active.
    pub async fn evaluate_close_request(state: &AppState) -> CloseRequestDecision {
        let active_run_ids = state.active_run_ids().await;
        if active_run_ids.is_empty() {
            CloseRequestDecision::AllowClose
        } else {
            CloseRequestDecision::PromptActiveRuns { active_run_ids }
        }
    }

    /// Terminate every active worker and WSL child process tree and release wake-lock.
    pub async fn confirm_shutdown_and_terminate(state: &AppState) -> ShutdownReport {
        let terminated_runs = state.terminate_all_active_runs().await;
        state.wakelock.force_release_all();
        ShutdownReport {
            terminated_runs,
            wakelock_engaged: state.wakelock.is_engaged(),
        }
    }
}
