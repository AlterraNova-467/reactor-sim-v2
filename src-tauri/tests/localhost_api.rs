use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use futures_util::StreamExt;
use http_body_util::BodyExt;
use reactor_sim_v2::{
    api::{bind_localhost, build_router},
    state::{AppState, RunRecord},
};
use std::path::PathBuf;
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

#[tokio::test]
async fn localhost_api_health_and_info_endpoints() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-api-health-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), temp_jobs.clone());
    let app = build_router(state);

    let health_resp = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/v1/health")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(health_resp.status(), StatusCode::OK);
    let body = health_resp.into_body().collect().await.unwrap().to_bytes();
    let json: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(json["status"], "ok");
    assert_eq!(json["service"], "reactor-sim-v2");
    assert_eq!(json["api_bind"], "127.0.0.1:18420");

    let info_resp = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/info")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(info_resp.status(), StatusCode::OK);
    let info_body = info_resp.into_body().collect().await.unwrap().to_bytes();
    let info_json: serde_json::Value = serde_json::from_slice(&info_body).unwrap();
    assert_eq!(info_json["service"], "reactor-sim-v2");

    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[tokio::test]
async fn localhost_api_run_creation_and_websocket_events_stream() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-api-ws-{}",
        uuid::Uuid::new_v4().simple()
    ));

    let (listener, local_addr) = bind_localhost(0).await.expect("bind ephemeral localhost port");
    assert!(local_addr.ip().is_loopback());

    let state = AppState::new(local_addr.to_string(), repo_root(), temp_jobs.clone());
    let router = build_router(state.clone());

    let server_handle = tokio::spawn(async move {
        let _ = axum::serve(listener, router).await;
    });

    // Create run via router POST /api/v1/runs
    let post_resp = build_router(state.clone())
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"mode":"probe","run_id":"api-ws-probe-01"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(post_resp.status(), StatusCode::CREATED);
    let created_bytes = post_resp.into_body().collect().await.unwrap().to_bytes();
    let created: RunRecord = serde_json::from_slice(&created_bytes).unwrap();
    assert_eq!(created.run_id, "api-ws-probe-01");

    // Connect real WebSocket client to WS /api/v1/runs/{run_id}/events
    let ws_url = format!("ws://{}/api/v1/runs/{}/events", local_addr, created.run_id);
    let (mut ws_stream, _) = tokio_tungstenite::connect_async(&ws_url)
        .await
        .expect("connect websocket");

    let mut received_types = Vec::new();
    while let Some(msg) = ws_stream.next().await {
        match msg {
            Ok(tokio_tungstenite::tungstenite::Message::Text(text)) => {
                let val: serde_json::Value =
                    serde_json::from_str(&text).expect("valid JSON event line");
                if let Some(ev) = val.get("event_type").and_then(|v| v.as_str()) {
                    received_types.push(ev.to_string());
                    if ev == "complete" || ev == "error" {
                        break;
                    }
                }
            }
            Ok(tokio_tungstenite::tungstenite::Message::Close(_)) => break,
            Ok(_) => {}
            Err(err) => panic!("websocket error: {}", err),
        }
    }

    assert!(
        received_types.iter().any(|t| t == "stage_start"),
        "expected stage_start event, got {:?}",
        received_types
    );
    assert!(
        received_types.iter().any(|t| t == "complete"),
        "expected complete event, got {:?}",
        received_types
    );

    // Verify GET /api/v1/runs/{run_id}
    let get_resp = build_router(state)
        .oneshot(
            Request::builder()
                .uri("/api/v1/runs/api-ws-probe-01")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(get_resp.status(), StatusCode::OK);

    server_handle.abort();
    let _ = std::fs::remove_dir_all(&temp_jobs);
}

#[tokio::test]
async fn localhost_api_rejects_invalid_run_id() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-api-invalid-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), temp_jobs.clone());
    let app = build_router(state);

    let get_resp = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/v1/runs/bad.id")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(get_resp.status(), StatusCode::BAD_REQUEST);
    let body = get_resp.into_body().collect().await.unwrap().to_bytes();
    let json: serde_json::Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(json["error_code"], "invalid_request");

    let post_resp = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"mode":"probe","run_id":"bad.id"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(post_resp.status(), StatusCode::BAD_REQUEST);

    let _ = std::fs::remove_dir_all(&temp_jobs);
}
