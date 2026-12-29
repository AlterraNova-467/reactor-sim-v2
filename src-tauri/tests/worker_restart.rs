use reactor_sim_v2::jobs::events::{read_events_jsonl, EventType};
use reactor_sim_v2::lifecycle::RunLifecycleState;
use reactor_sim_v2::worker_supervisor::{WorkerSupervisor, MAX_WORKER_RESTARTS};
use uuid::Uuid;

#[test]
fn worker_restart_caps_at_two_and_marks_third_crash_interrupted() {
    let job_dir =
        std::env::temp_dir().join(format!("rsv2-restart-cap-{}", Uuid::new_v4().simple()));
    std::fs::create_dir_all(&job_dir).expect("create temp job_dir");

    let mut supervisor = WorkerSupervisor::new("run-crash-3", job_dir.clone());
    assert_eq!(supervisor.max_restarts(), MAX_WORKER_RESTARTS);
    assert_eq!(MAX_WORKER_RESTARTS, 2);

    let outcome = supervisor
        .execute_supervised(|attempt| {
            Err((
                format!("worker exited with signal 11 on attempt {}", attempt),
                format!("stack trace for attempt {}", attempt),
            ))
        })
        .expect("supervised execution should complete with interrupted outcome");

    // 1 initial attempt + 2 automatic restarts = 3 total attempts; 3rd crash stops restarting
    assert_eq!(outcome.total_attempts, 3);
    assert_eq!(outcome.restarts_used, 2);
    assert_eq!(outcome.final_state, RunLifecycleState::Failed);
    assert!(outcome.interrupted);
    assert!(outcome
        .primary_failure_reason
        .as_deref()
        .unwrap_or("")
        .contains("exceeded 2 automatic restarts"));

    // Notices surfaced for Restart 1/2, Restart 2/2, and terminal failure
    assert_eq!(outcome.notices.len(), 3);
    assert!(!outcome.notices[0].is_terminal);
    assert_eq!(outcome.notices[0].restart_count, 1);
    assert!(!outcome.notices[1].is_terminal);
    assert_eq!(outcome.notices[1].restart_count, 2);
    assert!(outcome.notices[2].is_terminal);
    assert_eq!(outcome.notices[2].restart_count, 2);

    // Verify events.jsonl has 2 Warning restart events + 1 terminal Error event
    let events = read_events_jsonl(&job_dir.join("events.jsonl")).expect("read events");
    assert_eq!(events.len(), 3);
    assert_eq!(events[0].event_type, EventType::Warning);
    assert_eq!(events[0].payload["restart_count"], 1);
    assert_eq!(events[1].event_type, EventType::Warning);
    assert_eq!(events[1].payload["restart_count"], 2);
    assert_eq!(events[2].event_type, EventType::Error);
    assert_eq!(events[2].payload["interrupted"], true);

    // Verify worker.log recorded all crashes and restarts
    let worker_log = std::fs::read_to_string(job_dir.join("worker.log")).expect("read worker.log");
    assert!(worker_log.contains("restart 1/2"));
    assert!(worker_log.contains("restart 2/2"));
    assert!(worker_log.contains("Worker restart limit reached"));

    // Verify result_summary.json explicitly records failed/interrupted status
    let summary: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(job_dir.join("result_summary.json")).expect("read summary"),
    )
    .expect("parse summary");
    assert_eq!(summary["status"], "failed");
    assert_eq!(summary["verified"]["value"], false);
    assert!(summary["verified"]["reason"]
        .as_str()
        .unwrap_or("")
        .contains("exceeded 2 automatic restarts"));
    assert!(summary["failure_reason"]
        .as_str()
        .unwrap_or("")
        .contains("exceeded 2 automatic restarts"));
}

#[test]
fn worker_restart_succeeds_when_second_restart_recovers() {
    let job_dir =
        std::env::temp_dir().join(format!("rsv2-restart-ok-{}", Uuid::new_v4().simple()));
    std::fs::create_dir_all(&job_dir).expect("create temp job_dir");

    let mut supervisor = WorkerSupervisor::new("run-recover-2", job_dir.clone());
    let outcome = supervisor
        .execute_supervised(|attempt| {
            if attempt <= 2 {
                Err((
                    format!("transient crash on attempt {}", attempt),
                    format!("diagnostic trace {}", attempt),
                ))
            } else {
                Ok(())
            }
        })
        .expect("supervised run");

    assert_eq!(outcome.total_attempts, 3);
    assert_eq!(outcome.restarts_used, 2);
    assert_eq!(outcome.final_state, RunLifecycleState::Completed);
    assert!(!outcome.interrupted);
    assert!(outcome.primary_failure_reason.is_none());
    assert_eq!(outcome.notices.len(), 2);
}
