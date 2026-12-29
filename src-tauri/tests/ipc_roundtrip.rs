use reactor_sim_v2::{
    default_api_bind,
    ipc::{backend_info_inner, get_run_status_inner, health_check_inner, start_worker_probe_inner},
    state::{AppState, HealthResponse, RunState},
};
use std::path::PathBuf;
use std::time::Duration;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

#[test]
fn ipc_roundtrip_health_and_info_serialization() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-ipc-test-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let state = AppState::new(default_api_bind(), repo_root(), temp_jobs.clone());

    let health = health_check_inner(&state);
    let encoded = serde_json::to_string(&health).expect("serialize health");
    let decoded: HealthResponse = serde_json::from_str(&encoded).expect("deserialize health");

    assert_eq!(decoded.status, "ok");
    assert_eq!(decoded.service, "reactor-sim-v2");
    assert_eq!(decoded.api_bind, "127.0.0.1:18420");

    let info = backend_info_inner(&state);
    assert_eq!(info.service, "reactor-sim-v2");
    assert_eq!(info.api_bind, "127.0.0.1:18420");
    assert!(!info.worker_mode.is_empty());

    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[tokio::test]
async fn ipc_roundtrip_worker_probe_completes() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-ipc-probe-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let state = AppState::new(default_api_bind(), repo_root(), temp_jobs.clone());

    let created = start_worker_probe_inner(&state, Some("ipc-probe-01".to_string()))
        .await
        .expect("start worker probe");
    assert_eq!(created.run_id, "ipc-probe-01");
    assert_eq!(created.mode, "probe");

    let mut final_rec = created;
    for _ in 0..100 {
        final_rec = get_run_status_inner(&state, "ipc-probe-01")
            .await
            .expect("get run status");
        if matches!(final_rec.status, RunState::Completed | RunState::Failed) {
            break;
        }
        tokio::time::sleep(Duration::from_millis(200)).await;
    }

    assert_eq!(
        final_rec.status,
        RunState::Completed,
        "worker probe failed: {:?}",
        final_rec.error
    );
    assert_eq!(final_rec.exit_code, Some(0));

    let events_raw = std::fs::read_to_string(&final_rec.events_path).expect("read events.jsonl");
    assert!(events_raw.contains(r#""event_type": "complete""#) || events_raw.contains(r#""event_type":"complete""#));

    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[tokio::test]
async fn ipc_rejects_invalid_run_id() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-ipc-invalid-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let state = AppState::new(default_api_bind(), repo_root(), temp_jobs.clone());
    let err = get_run_status_inner(&state, "bad.id")
        .await
        .expect_err("invalid run_id must be rejected");
    assert!(err.contains("invalid run_id"));
    let _ = std::fs::remove_dir_all(&temp_jobs);
}
