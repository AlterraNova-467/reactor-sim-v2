use axum::{
    extract::{
        ws::{Message, WebSocket, WebSocketUpgrade},
        Path, State,
    },
    http::{header, HeaderValue, StatusCode},
    response::{IntoResponse, Response},
    routing::{get, post},
    Json, Router,
};
use futures_util::SinkExt;
use serde_json::json;
use std::net::SocketAddr;
use std::path::PathBuf;
use std::time::Duration;
use tokio::net::TcpListener;

use crate::jobs::events::parse_event_line;
use crate::state::{AppState, CreateRunRequest, RunState};

pub fn build_router(state: AppState) -> Router {
    Router::new()
        .route("/api/v1/health", get(get_health))
        .route("/api/v1/info", get(get_info))
        .route("/api/v1/runs", post(post_run))
        .route("/api/v1/runs/{run_id}", get(get_run))
        .route("/api/v1/runs/{run_id}/pause", post(post_pause_run))
        .route("/api/v1/runs/{run_id}/resume", post(post_resume_run))
        .route("/api/v1/runs/{run_id}/cancel", post(post_cancel_run))
        .route("/api/v1/runs/{run_id}/events", get(ws_run_events))
        .with_state(state)
}

pub async fn bind_localhost(port: u16) -> Result<(TcpListener, SocketAddr), std::io::Error> {
    let addr = SocketAddr::from(([127, 0, 0, 1], port));
    let listener = TcpListener::bind(addr).await?;
    let local_addr = listener.local_addr()?;
    Ok((listener, local_addr))
}

fn with_localhost_cors(mut response: Response) -> Response {
    response.headers_mut().insert(
        header::ACCESS_CONTROL_ALLOW_ORIGIN,
        HeaderValue::from_static("*"),
    );
    response
}

async fn get_health(State(state): State<AppState>) -> Response {
    with_localhost_cors(Json(state.health()).into_response())
}

async fn get_info(State(state): State<AppState>) -> Response {
    with_localhost_cors(Json(state.info()).into_response())
}

async fn post_run(
    State(state): State<AppState>,
    Json(payload): Json<CreateRunRequest>,
) -> Response {
    match state.create_and_launch_run(payload).await {
        Ok(record) => with_localhost_cors((StatusCode::CREATED, Json(record)).into_response()),
        Err(err) => with_localhost_cors(
            (StatusCode::BAD_REQUEST, Json(json!({ "error": err }))).into_response(),
        ),
    }
}

async fn get_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match state.get_run(&run_id).await {
        Some(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        None => with_localhost_cors(
            (
                StatusCode::NOT_FOUND,
                Json(json!({ "error": format!("run not found: {}", run_id) })),
            )
                .into_response(),
        ),
    }
}

fn lifecycle_err_response(err: String) -> Response {
    let status = if err.starts_with("run not found:") {
        StatusCode::NOT_FOUND
    } else {
        StatusCode::CONFLICT
    };
    with_localhost_cors((status, Json(json!({ "error": err }))).into_response())
}

async fn post_pause_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match state.pause_run(&run_id).await {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => lifecycle_err_response(err),
    }
}

async fn post_resume_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match state.resume_run(&run_id).await {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => lifecycle_err_response(err),
    }
}

async fn post_cancel_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match state.cancel_run(&run_id).await {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => lifecycle_err_response(err),
    }
}

async fn ws_run_events(
    ws: WebSocketUpgrade,
    State(state): State<AppState>,
    Path(run_id): Path<String>,
) -> Response {
    let record = match state.get_run(&run_id).await {
        Some(r) => r,
        None => {
            return with_localhost_cors(
                (
                    StatusCode::NOT_FOUND,
                    Json(json!({ "error": format!("run not found: {}", run_id) })),
                )
                    .into_response(),
            );
        }
    };

    let events_path = PathBuf::from(record.events_path);
    ws.on_upgrade(move |socket| stream_events_jsonl(socket, state, run_id, events_path))
}

async fn stream_events_jsonl(
    mut socket: WebSocket,
    state: AppState,
    run_id: String,
    events_path: PathBuf,
) {
    let mut sent_lines: usize = 0;
    let mut idle_ticks: u32 = 0;

    loop {
        if let Ok(content) = tokio::fs::read_to_string(&events_path).await {
            let lines: Vec<&str> = content.lines().filter(|l| !l.trim().is_empty()).collect();
            while sent_lines < lines.len() {
                let line = lines[sent_lines];
                sent_lines += 1;
                if let Ok(event) = parse_event_line(line) {
                    let encoded = serde_json::to_string(&event).unwrap_or_else(|_| line.to_string());
                    if socket.send(Message::Text(encoded.into())).await.is_err() {
                        return;
                    }
                    if event.is_terminal() {
                        let _ = socket.close().await;
                        return;
                    }
                }
            }
        }

        if let Some(rec) = state.get_run(&run_id).await {
            if matches!(
                rec.status,
                RunState::Completed | RunState::Failed | RunState::Cancelled
            ) {
                idle_ticks += 1;
                if idle_ticks >= 5 {
                    let _ = socket.close().await;
                    return;
                }
            }
        }

        tokio::time::sleep(Duration::from_millis(100)).await;
    }
}
