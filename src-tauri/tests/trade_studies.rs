use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{api::build_router, state::AppState, trade_studies};
use serde_json::{json, Value};
use std::fs;
use std::path::PathBuf;
use std::time::Duration;
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

fn python_for_tests() {
    if std::env::var("REACTOR_SIM_V2_PYTHON").is_err() {
        let candidate = PathBuf::from("/tmp/reactor-sim-v2-py313/bin/python");
        if candidate.is_file() {
            std::env::set_var("REACTOR_SIM_V2_PYTHON", candidate);
        }
    }
}

fn temp_state() -> (AppState, PathBuf) {
    python_for_tests();
    let root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-m5t01-{}",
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

#[tokio::test]
async fn trade_study_presets_include_disabled_lifetime() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/trade-studies/presets")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["preset_count"], 7);
    let lifetime = body["presets"]
        .as_array()
        .unwrap()
        .iter()
        .find(|item| item["preset_id"] == "lifetime_vs_enrichment")
        .unwrap();
    assert_eq!(lifetime["enabled"], false);
    assert_eq!(lifetime["status"], "disabled");
    assert_eq!(lifetime["reason"], "Later - v2.1 Depletion");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn trade_study_pareto_endpoint_returns_frontier() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let payload = json!({
        "points": [
            {"point_index": 0, "status": "completed", "metrics": {"a": {"value": 1.0, "unit": "1"}, "b": {"value": 1.0, "unit": "1"}}},
            {"point_index": 1, "status": "completed", "metrics": {"a": {"value": 2.0, "unit": "1"}, "b": {"value": 2.0, "unit": "1"}}},
            {"point_index": 2, "status": "failed", "metrics": {}}
        ],
        "objectives": [
            {"metric": "a", "direction": "maximize"},
            {"metric": "b", "direction": "maximize"}
        ]
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/trade-studies/pareto")
                .header("content-type", "application/json")
                .body(Body::from(serde_json::to_vec(&payload).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["frontier_indices"], json!([1]));
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn disabled_lifetime_preset_is_refused() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let payload = json!({
        "preset_id": "lifetime_vs_enrichment",
        "design": {"design_id": "x"}
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/trade-studies/validate")
                .header("content-type", "application/json")
                .body(Body::from(serde_json::to_vec(&payload).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::CONFLICT);
    let body = json_body(response).await;
    assert_eq!(body["error_code"], "preset_disabled");
    assert_eq!(body["details"]["reason"], "Later - v2.1 Depletion");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn trade_study_run_records_failed_live_points_and_returns_result() {
    let (state, root) = temp_state();
    let jobs_root = state.jobs_root.clone();
    let app = build_router(state);
    let payload = json!({
        "study_id": "livefail1",
        "request": {
            "preset_id": "keff_vs_enrichment",
            "design": {
                "hierarchy": {
                    "sub_parts": [
                        {"material_id": "fuel.uo2", "enrichment_wt_pct": 3.0}
                    ]
                }
            },
            "axes": [{
                "name": "enrichment_wt_pct",
                "parameter": "enrichment_wt_pct",
                "unit": "wt%",
                "values": [2.0, 3.0],
                "lower_bound": 0.0,
                "upper_bound": 99.0
            }]
        }
    });
    let start = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/trade-studies/run")
                .header("content-type", "application/json")
                .body(Body::from(serde_json::to_vec(&payload).unwrap()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(start.status(), StatusCode::ACCEPTED);

    let mut result = None;
    let mut last_status = json!({"error": "status endpoint was not queried"});
    for _ in 0..300 {
        let status_response = app
            .clone()
            .oneshot(
                Request::builder()
                    .uri("/api/v1/trade-studies/livefail1")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        last_status = json_body(status_response).await;
        let response = app
            .clone()
            .oneshot(
                Request::builder()
                    .uri("/api/v1/trade-studies/livefail1/result")
                    .body(Body::empty())
                    .unwrap(),
            )
            .await
            .unwrap();
        if response.status() == StatusCode::OK {
            result = Some(json_body(response).await);
            break;
        }
        tokio::time::sleep(Duration::from_millis(100)).await;
    }
    let body = result.unwrap_or_else(|| {
        panic!("trade-study result was not ready within 30s; last status: {last_status}")
    });
    assert_eq!(body["study_id"], "livefail1");
    assert_eq!(body["failed_count"], 2);
    assert_eq!(body["points"][0]["status"], "failed");
    assert!(jobs_root
        .join("trade_studies")
        .join("livefail1")
        .join("trade_study_result.json")
        .is_file());
    let _ = fs::remove_dir_all(root);
}

#[test]
fn trade_study_id_validation() {
    assert!(trade_studies::is_valid_study_id("trade-abc_01"));
    assert!(!trade_studies::is_valid_study_id("../escape"));
}

#[test]
fn trade_study_runner_matches_solver_runner_backend() {
    let runner = reactor_sim_v2::solver_runner::default_runner();
    #[cfg(windows)]
    {
        assert_eq!(
            runner.backend_kind(),
            reactor_sim_v2::solver_runner::BackendKind::Wsl2
        );
        let translated = runner
            .translate_path(&repo_root())
            .expect("translate repo root for WSL");
        assert!(
            translated.starts_with("/mnt/"),
            "Windows trade-study paths must be translated for WSL, got {translated}"
        );
    }
    #[cfg(not(windows))]
    {
        assert_eq!(
            runner.backend_kind(),
            reactor_sim_v2::solver_runner::BackendKind::Native
        );
        let translated = runner
            .translate_path(&repo_root())
            .expect("native path passthrough");
        assert_eq!(translated, repo_root().to_string_lossy());
    }
}
