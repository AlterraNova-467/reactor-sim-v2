use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{api::build_router, export, state::AppState};
use serde_json::{json, Value};
use std::fs;
use std::path::{Path, PathBuf};
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

fn temp_state() -> (AppState, PathBuf) {
    let root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-m5t03-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let jobs = root.join("jobs");
    fs::create_dir_all(&jobs).unwrap();
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs);
    (state, root)
}

async fn json_body(response: axum::response::Response) -> Value {
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    serde_json::from_slice(&bytes).unwrap()
}

fn write_json(path: &Path, value: &Value) {
    fs::write(path, serde_json::to_string_pretty(value).unwrap()).unwrap();
}

fn write_completed_job(jobs_root: &Path, run_id: &str) {
    let job = jobs_root.join(run_id);
    fs::create_dir_all(&job).unwrap();
    write_json(
        &job.join("input_design.json"),
        &json!({
            "schema_version": "1.0.0",
            "design_id": "core-a",
            "name": "core-a",
            "units": "nuclear-si"
        }),
    );
    write_json(
        &job.join("result_summary.json"),
        &json!({
            "schema_version": "1.0.0",
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": "screening",
            "verified": {"value": false, "reason": "screening tier"},
            "unvalidated_loop_solver": true,
            "not_usable_for_final_margins": true,
            "validity_flags": [{"flag": "out_of_validity_range", "variable": "Re"}]
        }),
    );
    write_json(
        &job.join("tally_summary.json"),
        &json!({"schema_version": "1.0.0", "run_id": run_id, "accuracy_tier": "screening"}),
    );
}

#[tokio::test]
async fn publish_completed_run_writes_bundle() {
    let (state, root) = temp_state();
    write_completed_job(&state.jobs_root, "runok");
    let output = root.join("bundle");
    let app = build_router(state);
    let payload = json!({
        "output_path": output.to_string_lossy(),
        "format": "both"
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/runok/publish")
                .header("content-type", "application/json")
                .body(Body::from(serde_json::to_vec(&payload).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["run_id"], "runok");
    assert_eq!(body["pdf_export"], "deferred_later");
    assert!(output.join("design.json").is_file());
    assert!(output.join("summary.json").is_file());
    assert!(output.join("manifest.json").is_file());
    assert!(output.join("accuracy_provenance_report.md").is_file());
    let report = fs::read_to_string(output.join("accuracy_provenance_report.json")).unwrap();
    assert!(report.contains("unvalidated_loop_solver"));
    assert!(report.contains("not_usable_for_final_margins"));
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn publish_cancelled_run_returns_409() {
    let (state, root) = temp_state();
    write_completed_job(&state.jobs_root, "runcancel");
    write_json(
        &state
            .jobs_root
            .join("runcancel")
            .join("result_summary.json"),
        &json!({
            "schema_version": "1.0.0",
            "run_id": "runcancel",
            "status": "cancelled",
            "accuracy_tier": "screening"
        }),
    );
    let app = build_router(state);
    let payload = json!({
        "output_path": root.join("bundle").to_string_lossy(),
        "format": "directory"
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/runcancel/publish")
                .header("content-type", "application/json")
                .body(Body::from(serde_json::to_vec(&payload).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);
    let body = json_body(response).await;
    assert_eq!(body["error_code"], "run_cancelled");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn export_publish_route_requires_run_id_and_rejects_traversal() {
    let (state, root) = temp_state();
    write_completed_job(&state.jobs_root, "runok");
    let app = build_router(state);
    let missing = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/export/publish")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&json!({
                        "output_path": root.join("bundle").to_string_lossy(),
                        "format": "directory"
                    }))
                    .unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(missing.status(), StatusCode::BAD_REQUEST);

    let traversal = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/export/publish")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&json!({
                        "run_id": "../escape",
                        "output_path": root.join("bundle").to_string_lossy(),
                        "format": "directory"
                    }))
                    .unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(traversal.status(), StatusCode::BAD_REQUEST);
    let body = json_body(traversal).await;
    assert_eq!(body["error_code"], "path_traversal");
    let _ = fs::remove_dir_all(root);
}

#[test]
fn publish_run_id_validation() {
    assert!(export::validate_run_id("runok").is_ok());
    assert!(export::validate_run_id("../escape").is_err());
}
