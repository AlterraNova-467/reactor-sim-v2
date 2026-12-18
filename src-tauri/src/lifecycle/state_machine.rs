use serde::{Deserialize, Serialize};

/// Canonical run lifecycle states (Spec Sections 0.8, 1.5, 3.3, AC-12).
/// Note: An Interrupted run transitions into Failed with an explicit failure reason
/// and interrupted = true so partial output is never presented as completed.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum RunLifecycleState {
    Queued,
    Running,
    Paused,
    Completed,
    Failed,
    Cancelled,
}

impl RunLifecycleState {
    pub fn is_active(&self) -> bool {
        matches!(self, Self::Queued | Self::Running)
    }

    pub fn is_terminal(&self) -> bool {
        matches!(self, Self::Completed | Self::Failed | Self::Cancelled)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum LifecycleEvent {
    Start,
    PauseRequested,
    UserResumeRequested,
    Complete,
    Interrupt { reason: String },
    CancelRequested,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TransitionOutcome {
    pub previous: RunLifecycleState,
    pub current: RunLifecycleState,
    pub interrupted: bool,
    pub failure_reason: Option<String>,
    pub discard_partial_results: bool,
    pub write_checkpoint: bool,
    pub release_resources: bool,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct RunLifecycleStateMachine {
    state: RunLifecycleState,
    interrupted: bool,
    failure_reason: Option<String>,
}

impl RunLifecycleStateMachine {
    pub fn new(initial: RunLifecycleState) -> Self {
        Self {
            state: initial,
            interrupted: false,
            failure_reason: None,
        }
    }

    pub fn state(&self) -> RunLifecycleState {
        self.state
    }

    pub fn is_interrupted(&self) -> bool {
        self.interrupted
    }

    pub fn failure_reason(&self) -> Option<&str> {
        self.failure_reason.as_deref()
    }

    pub fn apply(&mut self, event: LifecycleEvent) -> Result<TransitionOutcome, String> {
        let prev = self.state;
        match (prev, event) {
            (RunLifecycleState::Queued, LifecycleEvent::Start) => {
                self.state = RunLifecycleState::Running;
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: false,
                    failure_reason: None,
                    discard_partial_results: false,
                    write_checkpoint: false,
                    release_resources: false,
                })
            }
            (RunLifecycleState::Running, LifecycleEvent::PauseRequested) => {
                self.state = RunLifecycleState::Paused;
                self.interrupted = false;
                self.failure_reason = None;
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: false,
                    failure_reason: None,
                    discard_partial_results: false,
                    write_checkpoint: true,
                    release_resources: true,
                })
            }
            // Paused runs resume ONLY on explicit user Resume action.
            (RunLifecycleState::Paused, LifecycleEvent::UserResumeRequested) => {
                self.state = RunLifecycleState::Running;
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: false,
                    failure_reason: None,
                    discard_partial_results: false,
                    write_checkpoint: false,
                    release_resources: false,
                })
            }
            (RunLifecycleState::Running, LifecycleEvent::Complete) => {
                self.state = RunLifecycleState::Completed;
                self.interrupted = false;
                self.failure_reason = None;
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: false,
                    failure_reason: None,
                    discard_partial_results: false,
                    write_checkpoint: false,
                    release_resources: true,
                })
            }
            (RunLifecycleState::Queued | RunLifecycleState::Running, LifecycleEvent::Interrupt { reason }) => {
                if reason.trim().is_empty() {
                    return Err("interrupted run must record an explicit failure reason".to_string());
                }
                self.state = RunLifecycleState::Failed;
                self.interrupted = true;
                self.failure_reason = Some(reason.clone());
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: true,
                    failure_reason: Some(reason),
                    discard_partial_results: false,
                    write_checkpoint: false,
                    release_resources: true,
                })
            }
            (
                RunLifecycleState::Queued | RunLifecycleState::Running | RunLifecycleState::Paused,
                LifecycleEvent::CancelRequested,
            ) => {
                self.state = RunLifecycleState::Cancelled;
                self.interrupted = false;
                self.failure_reason = None;
                Ok(TransitionOutcome {
                    previous: prev,
                    current: self.state,
                    interrupted: false,
                    failure_reason: None,
                    discard_partial_results: true,
                    write_checkpoint: false,
                    release_resources: true,
                })
            }
            (current, ev) => Err(format!(
                "invalid run lifecycle transition from {:?} on {:?}",
                current, ev
            )),
        }
    }
}
