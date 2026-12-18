use reactor_sim_v2::lifecycle::{
    LifecycleEvent, RunLifecycleState, RunLifecycleStateMachine,
};

#[test]
fn lifecycle_paused_is_not_failed_and_requires_explicit_user_resume() {
    let mut sm = RunLifecycleStateMachine::new(RunLifecycleState::Queued);
    let started = sm.apply(LifecycleEvent::Start).expect("start");
    assert_eq!(started.current, RunLifecycleState::Running);

    let paused = sm.apply(LifecycleEvent::PauseRequested).expect("pause");
    assert_eq!(paused.current, RunLifecycleState::Paused);
    assert!(!paused.interrupted);
    assert!(paused.write_checkpoint);
    assert!(paused.release_resources);
    assert!(!paused.discard_partial_results);

    // Cannot auto-start from Paused; must use explicit UserResumeRequested
    assert!(sm.apply(LifecycleEvent::Start).is_err());

    let resumed = sm.apply(LifecycleEvent::UserResumeRequested).expect("resume");
    assert_eq!(resumed.current, RunLifecycleState::Running);

    let done = sm.apply(LifecycleEvent::Complete).expect("complete");
    assert_eq!(done.current, RunLifecycleState::Completed);
}

#[test]
fn lifecycle_interrupted_marks_failed_with_explicit_reason() {
    let mut sm = RunLifecycleStateMachine::new(RunLifecycleState::Running);
    // Blank reason rejected
    assert!(sm
        .apply(LifecycleEvent::Interrupt {
            reason: "   ".to_string()
        })
        .is_err());

    let outcome = sm
        .apply(LifecycleEvent::Interrupt {
            reason: "WSL worker process terminated unexpectedly".to_string(),
        })
        .expect("interrupt");
    assert_eq!(outcome.current, RunLifecycleState::Failed);
    assert!(outcome.interrupted);
    assert_eq!(
        outcome.failure_reason.as_deref(),
        Some("WSL worker process terminated unexpectedly")
    );
    assert!(outcome.release_resources);
    assert!(sm.is_interrupted());
    assert!(sm.state().is_terminal());
}

#[test]
fn lifecycle_cancelled_discards_partial_results_from_running_or_paused() {
    let mut sm_running = RunLifecycleStateMachine::new(RunLifecycleState::Running);
    let c1 = sm_running
        .apply(LifecycleEvent::CancelRequested)
        .expect("cancel running");
    assert_eq!(c1.current, RunLifecycleState::Cancelled);
    assert!(c1.discard_partial_results);
    assert!(c1.release_resources);

    let mut sm_paused = RunLifecycleStateMachine::new(RunLifecycleState::Paused);
    let c2 = sm_paused
        .apply(LifecycleEvent::CancelRequested)
        .expect("cancel paused");
    assert_eq!(c2.current, RunLifecycleState::Cancelled);
    assert!(c2.discard_partial_results);
}
