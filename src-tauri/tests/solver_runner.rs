use reactor_sim_v2::solver_runner::{
    default_runner, native::NativeSolverRunner, BackendKind, ProcessStatus, SolverRunner,
    WorkerSpec,
};
use std::path::PathBuf;
use std::time::{Duration, Instant};

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

#[test]
fn solver_runner_native_adapter_metadata_and_passthrough() {
    let runner = NativeSolverRunner::new("/usr/bin/python3");
    assert_eq!(runner.backend_kind(), BackendKind::Native);
    let sample = PathBuf::from("/tmp/reactor-sim-v2/job-1");
    assert_eq!(
        runner.translate_path(&sample).unwrap(),
        "/tmp/reactor-sim-v2/job-1"
    );
}

#[test]
fn solver_runner_spawns_probe_worker_and_exits_cleanly() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-runner-probe-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let job_dir = temp_jobs.join("runner-probe-01");
    let worker_script = repo_root().join("physics").join("worker").join("main.py");

    let mut runner = default_runner();
    if cfg!(target_os = "windows") {
        assert_eq!(runner.backend_kind(), BackendKind::Wsl2);
    } else {
        assert_eq!(runner.backend_kind(), BackendKind::Native);
    }

    let translated_job_dir = runner.translate_path(&job_dir).expect("translate job_dir");
    let spec = WorkerSpec::new(
        worker_script,
        job_dir.clone(),
        vec![
            "--mode".to_string(),
            "probe".to_string(),
            "--run-id".to_string(),
            "runner-probe-01".to_string(),
            "--job-dir".to_string(),
            translated_job_dir,
        ],
    );

    let pid = runner.spawn_worker(&spec).expect("spawn probe worker");
    assert!(pid > 0);

    let deadline = Instant::now() + Duration::from_secs(30);
    let mut final_status = ProcessStatus::Idle;
    while Instant::now() < deadline {
        final_status = runner.status().expect("poll worker status");
        if matches!(final_status, ProcessStatus::Exited { .. }) {
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }

    assert_eq!(final_status, ProcessStatus::Exited { code: Some(0) });
    assert!(job_dir.join("events.jsonl").is_file());
    assert!(job_dir.join("result_summary.json").is_file());

    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[test]
fn solver_runner_terminates_long_running_process_tree() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-runner-term-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let job_dir = temp_jobs.join("runner-term-01");
    std::fs::create_dir_all(&job_dir).expect("create temp job dir");

    // Write a short Python script that spawns a child sleep subprocess and waits.
    let marker = format!("rsv2_sleep_tree_{}", uuid::Uuid::new_v4().simple());
    let sleeper_script = job_dir.join("sleep_tree.py");
    std::fs::write(
        &sleeper_script,
        format!(
            "import subprocess, sys, time\n\
             child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)  # {}'])\n\
             time.sleep(60)\n",
            marker
        ),
    )
    .expect("write sleep_tree.py");

    let mut runner = default_runner();
    let spec = WorkerSpec::new(sleeper_script, job_dir.clone(), vec![]);
    let pid = runner.spawn_worker(&spec).expect("spawn sleeper tree");
    assert!(pid > 0);

    // Give WSL/Python a moment to start and write the Linux PID file.
    std::thread::sleep(Duration::from_millis(600));
    let mid_status = runner.status().expect("poll running status");
    assert!(
        matches!(mid_status, ProcessStatus::Running { .. }),
        "expected Running status, got {:?}",
        mid_status
    );

    runner
        .terminate_process_tree()
        .expect("terminate process tree");

    let after_status = runner.status().expect("status after terminate");
    assert_eq!(after_status, ProcessStatus::Terminated);

    // Descendant sleep processes must not remain after process-tree termination.
    std::thread::sleep(Duration::from_millis(200));
    let leftover = std::process::Command::new("pgrep")
        .args(["-f", &marker])
        .output();
    if let Ok(out) = leftover {
        let text = String::from_utf8_lossy(&out.stdout);
        assert!(
            text.trim().is_empty(),
            "orphaned descendant still running after terminate: {}",
            text
        );
    }

    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[test]
fn native_python_resolution_finds_an_existing_interpreter() {
    let resolved = reactor_sim_v2::solver_runner::resolve_native_python();
    assert!(
        reactor_sim_v2::solver_runner::interpreter_reports_version(&resolved),
        "resolved interpreter is not executable: {}",
        resolved
    );
}

#[test]
fn native_python_fallback_candidates_prefer_platform_interpreter() {
    let candidates = reactor_sim_v2::solver_runner::native_python_fallback_candidates();
    #[cfg(windows)]
    {
        assert_eq!(candidates.first().copied(), Some("python"));
        let python_pos = candidates.iter().position(|c| *c == "python").unwrap();
        let python3_pos = candidates.iter().position(|c| *c == "python3").unwrap();
        assert!(python_pos < python3_pos);
        assert!(candidates.contains(&"python.exe"));
    }
    #[cfg(not(windows))]
    {
        assert_eq!(candidates.first().copied(), Some("python3"));
    }
}
