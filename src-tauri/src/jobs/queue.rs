//! Serial job queue and multi-run orchestration (M3-T06).
//!
//! Enforces strict serial execution (max 1 active run in v2.0), immutable per-run
//! job folder IDs, deterministic FIFO ordering, parent multi-run grouping, three-state
//! Pause/Resume/Cancel lifecycle, and a cap of 2 worker restarts on crash.

use std::collections::{HashMap, VecDeque};

use serde::{Deserialize, Serialize};
use std::fmt;

pub const MAX_WORKER_RESTARTS: u32 = 2;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum QueueJobState {
    Queued,
    Running,
    Paused,
    Completed,
    Cancelled,
    Failed,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum MultiRunKind {
    Single,
    PairedRun,
    Sweep,
    Search,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct QueuedJob {
    pub run_id: String,
    pub parent_job_id: Option<String>,
    pub label: String,
    pub state: QueueJobState,
    pub attempts: u32,
    pub restarts_used: u32,
    pub failure_reason: Option<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MultiRunGroup {
    pub parent_job_id: String,
    pub job_kind: MultiRunKind,
    pub child_run_ids: Vec<String>,
    pub child_provenance_hashes: HashMap<String, String>,
}

#[derive(Debug, PartialEq, Eq)]
pub enum QueueError {
    InvalidRunId(String),
    DuplicateId(String),
    UnknownJob(String),
    ParallelExecutionForbidden(String),
    IllegalTransition {
        run_id: String,
        from: QueueJobState,
        action: &'static str,
    },
    EmptyMultiRun(String),
}

impl fmt::Display for QueueError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            QueueError::InvalidRunId(id) => {
                write!(f, "invalid run_id '{}': must be non-empty ASCII alphanumeric, '_' or '-'", id)
            }
            QueueError::DuplicateId(id) => write!(f, "duplicate job identifier '{}'", id),
            QueueError::UnknownJob(id) => write!(f, "unknown job identifier '{}'", id),
            QueueError::ParallelExecutionForbidden(id) => write!(
                f,
                "serial queue already has an active run '{}'; parallel execution is forbidden",
                id
            ),
            QueueError::IllegalTransition { run_id, from, action } => write!(
                f,
                "illegal transition for '{}' from {:?} via {}",
                run_id, from, action
            ),
            QueueError::EmptyMultiRun(id) => {
                write!(f, "multi-run group '{}' must contain at least one child run", id)
            }
        }
    }
}

impl std::error::Error for QueueError {}

fn is_valid_run_id(id: &str) -> bool {
    !id.is_empty()
        && id
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || b == b'_' || b == b'-')
}

#[derive(Debug, Default)]
pub struct SerialJobQueue {
    fifo: VecDeque<String>,
    jobs: HashMap<String, QueuedJob>,
    groups: HashMap<String, MultiRunGroup>,
    active_run_id: Option<String>,
    execution_order: Vec<String>,
}

impl SerialJobQueue {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn active_run_id(&self) -> Option<&str> {
        self.active_run_id.as_deref()
    }

    pub fn pending_run_ids(&self) -> Vec<String> {
        self.fifo.iter().cloned().collect()
    }

    pub fn execution_order(&self) -> &[String] {
        &self.execution_order
    }

    pub fn get_job(&self, run_id: &str) -> Option<&QueuedJob> {
        self.jobs.get(run_id)
    }

    pub fn get_group(&self, parent_job_id: &str) -> Option<&MultiRunGroup> {
        self.groups.get(parent_job_id)
    }

    pub fn enqueue(
        &mut self,
        run_id: impl Into<String>,
        label: impl Into<String>,
        parent_job_id: Option<String>,
    ) -> Result<&QueuedJob, QueueError> {
        let run_id = run_id.into();
        if !is_valid_run_id(&run_id) {
            return Err(QueueError::InvalidRunId(run_id));
        }
        if self.jobs.contains_key(&run_id) || self.groups.contains_key(&run_id) {
            return Err(QueueError::DuplicateId(run_id));
        }
        let job = QueuedJob {
            run_id: run_id.clone(),
            parent_job_id,
            label: label.into(),
            state: QueueJobState::Queued,
            attempts: 0,
            restarts_used: 0,
            failure_reason: None,
        };
        self.fifo.push_back(run_id.clone());
        self.jobs.insert(run_id.clone(), job);
        Ok(self.jobs.get(&run_id).expect("inserted"))
    }

    pub fn enqueue_multi_run(
        &mut self,
        parent_job_id: impl Into<String>,
        job_kind: MultiRunKind,
        children: Vec<(String, String)>,
    ) -> Result<&MultiRunGroup, QueueError> {
        let parent_job_id = parent_job_id.into();
        if !is_valid_run_id(&parent_job_id) {
            return Err(QueueError::InvalidRunId(parent_job_id));
        }
        if children.is_empty() {
            return Err(QueueError::EmptyMultiRun(parent_job_id));
        }
        if self.jobs.contains_key(&parent_job_id) || self.groups.contains_key(&parent_job_id) {
            return Err(QueueError::DuplicateId(parent_job_id));
        }

        // Validate all child IDs before mutating state
        let mut seen = std::collections::HashSet::new();
        for (cid, _) in &children {
            if !is_valid_run_id(cid) {
                return Err(QueueError::InvalidRunId(cid.clone()));
            }
            if cid == &parent_job_id
                || self.jobs.contains_key(cid)
                || self.groups.contains_key(cid)
                || !seen.insert(cid.clone())
            {
                return Err(QueueError::DuplicateId(cid.clone()));
            }
        }

        let mut child_ids = Vec::with_capacity(children.len());
        for (cid, label) in children {
            child_ids.push(cid.clone());
            self.enqueue(cid, label, Some(parent_job_id.clone()))?;
        }
        let group = MultiRunGroup {
            parent_job_id: parent_job_id.clone(),
            job_kind,
            child_run_ids: child_ids,
            child_provenance_hashes: HashMap::new(),
        };
        self.groups.insert(parent_job_id.clone(), group);
        Ok(self.groups.get(&parent_job_id).expect("inserted"))
    }

    pub fn start_next(&mut self) -> Result<Option<&QueuedJob>, QueueError> {
        if let Some(active) = &self.active_run_id {
            return Err(QueueError::ParallelExecutionForbidden(active.clone()));
        }
        let Some(run_id) = self.fifo.pop_front() else {
            return Ok(None);
        };
        let job = self
            .jobs
            .get_mut(&run_id)
            .ok_or_else(|| QueueError::UnknownJob(run_id.clone()))?;
        if job.state != QueueJobState::Queued {
            return Err(QueueError::IllegalTransition {
                run_id,
                from: job.state,
                action: "start_next",
            });
        }
        job.state = QueueJobState::Running;
        job.attempts += 1;
        self.active_run_id = Some(run_id.clone());
        self.execution_order.push(run_id.clone());
        Ok(self.jobs.get(&run_id))
    }

    pub fn pause_active(&mut self) -> Result<&QueuedJob, QueueError> {
        let Some(run_id) = self.active_run_id.take() else {
            return Err(QueueError::UnknownJob("no_active_run".to_string()));
        };
        let job = self
            .jobs
            .get_mut(&run_id)
            .ok_or_else(|| QueueError::UnknownJob(run_id.clone()))?;
        if job.state != QueueJobState::Running {
            return Err(QueueError::IllegalTransition {
                run_id,
                from: job.state,
                action: "pause_active",
            });
        }
        job.state = QueueJobState::Paused;
        Ok(self.jobs.get(&run_id).expect("exists"))
    }

    pub fn resume_paused(&mut self, run_id: &str) -> Result<&QueuedJob, QueueError> {
        let job = self
            .jobs
            .get_mut(run_id)
            .ok_or_else(|| QueueError::UnknownJob(run_id.to_string()))?;
        if job.state != QueueJobState::Paused {
            return Err(QueueError::IllegalTransition {
                run_id: run_id.to_string(),
                from: job.state,
                action: "resume_paused",
            });
        }
        job.state = QueueJobState::Queued;
        self.fifo.push_front(run_id.to_string());
        Ok(self.jobs.get(run_id).expect("exists"))
    }

    pub fn cancel(&mut self, run_id: &str) -> Result<&QueuedJob, QueueError> {
        let job = self
            .jobs
            .get_mut(run_id)
            .ok_or_else(|| QueueError::UnknownJob(run_id.to_string()))?;
        match job.state {
            QueueJobState::Completed | QueueJobState::Cancelled | QueueJobState::Failed => {
                return Err(QueueError::IllegalTransition {
                    run_id: run_id.to_string(),
                    from: job.state,
                    action: "cancel",
                });
            }
            QueueJobState::Queued | QueueJobState::Running | QueueJobState::Paused => {}
        }
        job.state = QueueJobState::Cancelled;
        self.fifo.retain(|id| id != run_id);
        if self.active_run_id.as_deref() == Some(run_id) {
            self.active_run_id = None;
        }
        Ok(self.jobs.get(run_id).expect("exists"))
    }

    pub fn complete_active(
        &mut self,
        provenance_sha256: Option<String>,
    ) -> Result<&QueuedJob, QueueError> {
        let Some(run_id) = self.active_run_id.take() else {
            return Err(QueueError::UnknownJob("no_active_run".to_string()));
        };
        let parent_id = {
            let job = self
                .jobs
                .get_mut(&run_id)
                .ok_or_else(|| QueueError::UnknownJob(run_id.clone()))?;
            if job.state != QueueJobState::Running {
                return Err(QueueError::IllegalTransition {
                    run_id,
                    from: job.state,
                    action: "complete_active",
                });
            }
            job.state = QueueJobState::Completed;
            job.parent_job_id.clone()
        };
        if let (Some(pid), Some(hash)) = (parent_id, provenance_sha256) {
            if let Some(group) = self.groups.get_mut(&pid) {
                group.child_provenance_hashes.insert(run_id.clone(), hash);
            }
        }
        Ok(self.jobs.get(&run_id).expect("exists"))
    }

    /// Record a worker crash for the active run. Returns true if the job is
    /// restarted (up to MAX_WORKER_RESTARTS = 2), or false if restarts are
    /// exhausted and the job transitions to Failed.
    pub fn record_active_crash(&mut self, reason: impl Into<String>) -> Result<bool, QueueError> {
        let Some(run_id) = self.active_run_id.clone() else {
            return Err(QueueError::UnknownJob("no_active_run".to_string()));
        };
        let job = self
            .jobs
            .get_mut(&run_id)
            .ok_or_else(|| QueueError::UnknownJob(run_id.clone()))?;
        if job.state != QueueJobState::Running {
            return Err(QueueError::IllegalTransition {
                run_id,
                from: job.state,
                action: "record_active_crash",
            });
        }
        let reason_str = reason.into();
        if job.restarts_used < MAX_WORKER_RESTARTS {
            job.restarts_used += 1;
            job.attempts += 1;
            return Ok(true);
        }
        job.state = QueueJobState::Failed;
        job.failure_reason = Some(reason_str);
        self.active_run_id = None;
        Ok(false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn enforces_strict_serial_execution_and_fifo_order() {
        let mut q = SerialJobQueue::new();
        q.enqueue("run_001", "first", None).unwrap();
        q.enqueue("run_002", "second", None).unwrap();

        let first = q.start_next().unwrap().unwrap();
        assert_eq!(first.run_id, "run_001");
        assert_eq!(first.state, QueueJobState::Running);

        // Cannot start second while first is active
        let err = q.start_next().unwrap_err();
        assert_eq!(
            err,
            QueueError::ParallelExecutionForbidden("run_001".to_string())
        );

        q.complete_active(None).unwrap();
        let second = q.start_next().unwrap().unwrap();
        assert_eq!(second.run_id, "run_002");
        q.complete_active(None).unwrap();
        assert_eq!(q.execution_order(), &["run_001", "run_002"]);
    }

    #[test]
    fn multi_run_groups_children_and_records_provenance() {
        let mut q = SerialJobQueue::new();
        q.enqueue_multi_run(
            "coeff_doppler_01",
            MultiRunKind::PairedRun,
            vec![
                ("coeff_base".to_string(), "base".to_string()),
                ("coeff_pert".to_string(), "perturbed".to_string()),
            ],
        )
        .unwrap();

        q.start_next().unwrap();
        q.complete_active(Some("sha256_base".to_string())).unwrap();
        q.start_next().unwrap();
        q.complete_active(Some("sha256_pert".to_string())).unwrap();

        let group = q.get_group("coeff_doppler_01").unwrap();
        assert_eq!(group.child_run_ids, vec!["coeff_base", "coeff_pert"]);
        assert_eq!(
            group.child_provenance_hashes.get("coeff_base").map(String::as_str),
            Some("sha256_base")
        );
        assert_eq!(
            group.child_provenance_hashes.get("coeff_pert").map(String::as_str),
            Some("sha256_pert")
        );
    }

    #[test]
    fn pause_resume_and_cancel_follow_three_state_lifecycle() {
        let mut q = SerialJobQueue::new();
        q.enqueue("run_a", "A", None).unwrap();
        q.enqueue("run_b", "B", None).unwrap();

        q.start_next().unwrap();
        let paused = q.pause_active().unwrap();
        assert_eq!(paused.state, QueueJobState::Paused);
        assert!(q.active_run_id().is_none());

        q.resume_paused("run_a").unwrap();
        assert_eq!(q.pending_run_ids(), vec!["run_a", "run_b"]);

        let cancelled = q.cancel("run_b").unwrap();
        assert_eq!(cancelled.state, QueueJobState::Cancelled);
        assert_eq!(q.pending_run_ids(), vec!["run_a"]);
    }

    #[test]
    fn worker_crash_restarts_at_most_two_times() {
        let mut q = SerialJobQueue::new();
        q.enqueue("run_crash", "crash test", None).unwrap();
        q.start_next().unwrap();

        assert!(q.record_active_crash("segfault 1").unwrap());
        assert!(q.record_active_crash("segfault 2").unwrap());
        assert!(!q.record_active_crash("segfault 3").unwrap());

        let job = q.get_job("run_crash").unwrap();
        assert_eq!(job.state, QueueJobState::Failed);
        assert_eq!(job.restarts_used, 2);
        assert_eq!(job.attempts, 3);
        assert_eq!(job.failure_reason.as_deref(), Some("segfault 3"));
    }
}
