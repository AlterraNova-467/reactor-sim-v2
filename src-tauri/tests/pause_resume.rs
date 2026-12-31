use axum::body::Body;
use axum::http::{Request, StatusCode};
use http_body_util::BodyExt;
use reactor_sim_v2::api::build_router;
use reactor_sim_v2::jobs::checkpoint::{checkpoint_file_path, read_checkpoint};
use reactor_sim_v2::jobs::events::{read_events_jsonl, EventType};
use reactor_sim_v2::state::{AppState, CreateRunRequest, RunRecord, RunState};
use std::path::PathBuf;
use std::time::Duration;
use tower::ServiceExt;
use uuid::Uuid;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("repo root")
        .to_path_buf()
}

fn temp_jobs_root(tag: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!("rsv2-{}-{}", tag, Uuid::new_v4().simple()));
    std::fs::create_dir_all(&dir).expect("create temp jobs root");
    dir
}

#[tokio::test]
async fn pause_resume_writes_and_restores_checkpoint_over_api() {
    let jobs_root = temp_jobs_root("pause-resume");
    let state = AppState::new(
        "127.0.0.1:18420".to_string(),
        repo_root(),
        jobs_root.clone(),
    );
    let app = build_router(state.clone());

    let run = state
        .create_and_launch_run(CreateRunRequest {
            mode: "checkpoint_loop".to_string(),
            run_id: Some("run-pr-1".to_string()),
            input_design: None,
            quality: None,
            run_config: None,
        })
        .await
        .expect("launch checkpoint_loop run");
    assert_eq!(run.status, RunState::Running);

    // Give worker a moment to start emitting steps
    tokio::time::sleep(Duration::from_millis(450)).await;

    // Pause via REST endpoint
    let pause_resp = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/run-pr-1/pause")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(pause_resp.status(), StatusCode::OK);
    let pause_body = pause_resp.into_body().collect().await.unwrap().to_bytes();
    let paused_rec: RunRecord = serde_json::from_slice(&pause_body).unwrap();
    assert_eq!(paused_rec.status, RunState::Paused);
    assert!(!paused_rec.interrupted);

    // Verify checkpoints/checkpoint.json was written and is readable
    let job_dir = PathBuf::from(&paused_rec.job_dir);
    assert!(checkpoint_file_path(&job_dir).exists());
    let ckpt = read_checkpoint(&job_dir).expect("read checkpoint");
    assert_eq!(ckpt.run_id, "run-pr-1");

    let events_after_pause = read_events_jsonl(&PathBuf::from(&paused_rec.events_path)).unwrap();
    assert!(events_after_pause
        .iter()
        .any(|e| e.event_type == EventType::Checkpoint));

    // Resume via REST endpoint
    let resume_resp = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/run-pr-1/resume")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(resume_resp.status(), StatusCode::OK);
    let resume_body = resume_resp.into_body().collect().await.unwrap().to_bytes();
    let resumed_rec: RunRecord = serde_json::from_slice(&resume_body).unwrap();
    assert_eq!(resumed_rec.status, RunState::Running);

    // Wait for resumed run to complete
    let mut final_status = RunState::Running;
    for _ in 0..80 {
        if let Some(rec) = state.get_run("run-pr-1").await {
            final_status = rec.status;
            if final_status == RunState::Completed {
                break;
            }
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    assert_eq!(final_status, RunState::Completed);

    let result_summary: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(job_dir.join("result_summary.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(result_summary["status"], "completed");
    assert_eq!(result_summary["resumed"], true);
}

#[tokio::test]
async fn pause_resume_cancel_discards_partial_results() {
    let jobs_root = temp_jobs_root("cancel-discard");
    let state = AppState::new(
        "127.0.0.1:18420".to_string(),
        repo_root(),
        jobs_root.clone(),
    );
    let app = build_router(state.clone());

    let run = state
        .create_and_launch_run(CreateRunRequest {
            mode: "checkpoint_loop".to_string(),
            run_id: Some("run-cancel-1".to_string()),
            input_design: None,
            quality: None,
            run_config: None,
        })
        .await
        .expect("launch run");

    tokio::time::sleep(Duration::from_millis(450)).await;

    // Pause first so a checkpoint exists on disk
    let paused = state.pause_run("run-cancel-1").await.expect("pause");
    let job_dir = PathBuf::from(&paused.job_dir);
    assert!(checkpoint_file_path(&job_dir).exists());

    // Now cancel via REST API
    let cancel_resp = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/run-cancel-1/cancel")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(cancel_resp.status(), StatusCode::OK);
    let body = cancel_resp.into_body().collect().await.unwrap().to_bytes();
    let cancelled: RunRecord = serde_json::from_slice(&body).unwrap();
    assert_eq!(cancelled.status, RunState::Cancelled);

    // Partial results (checkpoints/, result_summary.json) must be discarded; immutable input_design.json remains
    assert!(!job_dir.join("checkpoints").exists());
    assert!(!job_dir.join("result_summary.json").exists());
    assert!(job_dir.join("input_design.json").exists());
    assert_eq!(run.run_id, "run-cancel-1");

    let provenance: serde_json::Value = serde_json::from_str(
        &std::fs::read_to_string(job_dir.join("provenance.json")).unwrap(),
    )
    .unwrap();
    assert_eq!(provenance["execution_state"], "cancelled");
    let events = std::fs::read_to_string(job_dir.join("events.jsonl")).unwrap();
    assert!(events.contains("cancelled_by_user"));
}
