use reactor_sim_v2::shutdown::{CloseRequestDecision, ShutdownCoordinator};
use reactor_sim_v2::state::{AppState, CreateRunRequest, RunState};
use std::path::PathBuf;
use std::time::Duration;
use uuid::Uuid;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("repo root")
        .to_path_buf()
}

#[tokio::test]
async fn shutdown_terminates_workers_and_releases_wakelock() {
    let jobs_root =
        std::env::temp_dir().join(format!("rsv2-shutdown-{}", Uuid::new_v4().simple()));
    std::fs::create_dir_all(&jobs_root).expect("create jobs root");

    let state = AppState::new(
        "127.0.0.1:18420".to_string(),
        repo_root(),
        jobs_root.clone(),
    );

    // Idle state allows immediate close
    assert_eq!(
        ShutdownCoordinator::evaluate_close_request(&state).await,
        CloseRequestDecision::AllowClose
    );

    let run = state
        .create_and_launch_run(CreateRunRequest {
            mode: "checkpoint_loop".to_string(),
            run_id: Some("run-shutdown-1".to_string()),
            input_design: None,
            quality: None,
            run_config: None,
        })
        .await
        .expect("launch active worker");

    tokio::time::sleep(Duration::from_millis(450)).await;

    // Active run must trigger close confirmation prompt
    let decision = ShutdownCoordinator::evaluate_close_request(&state).await;
    assert_eq!(
        decision,
        CloseRequestDecision::PromptActiveRuns {
            active_run_ids: vec!["run-shutdown-1".to_string()]
        }
    );

    // Capture Linux PID before shutdown (if running on Windows/WSL2)
    let pid_file = PathBuf::from(&run.job_dir).join(".worker_wsl.pid");
    #[cfg(target_os = "windows")]
    let captured_linux_pid = std::fs::read_to_string(&pid_file)
        .ok()
        .map(|s| s.trim().to_string())
        .filter(|s| !s.is_empty());
    #[cfg(not(target_os = "windows"))]
    let _ = pid_file;

    // Confirm shutdown and terminate every worker
    let report = ShutdownCoordinator::confirm_shutdown_and_terminate(&state).await;
    assert_eq!(report.terminated_runs, 1);
    assert!(!report.wakelock_engaged);
    assert!(!state.has_active_runs().await);

    let rec = state.get_run("run-shutdown-1").await.expect("run record");
    assert_eq!(rec.status, RunState::Cancelled);

    // Verify zero lingering WSL Linux process remains for that PID
    #[cfg(target_os = "windows")]
    if let Some(pid) = captured_linux_pid {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let check = std::process::Command::new("wsl.exe")
            .creation_flags(CREATE_NO_WINDOW)
            .args(["-e", "/bin/sh", "-c", &format!("kill -0 {} 2>/dev/null", pid)])
            .status()
            .expect("check WSL pid");
        assert!(
            !check.success(),
            "lingering WSL worker process {} still alive after shutdown",
            pid
        );
    }
}
