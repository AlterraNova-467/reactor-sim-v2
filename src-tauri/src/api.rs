use axum::{
    extract::{
        ws::{Message, WebSocket, WebSocketUpgrade},
        Path, Query, State,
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
        .route(
            "/api/v1/runs/{run_id}/events/snapshot",
            get(get_run_events_snapshot),
        )
        .route("/api/v1/runs/{run_id}/progress", get(get_run_progress))
        .route("/api/v1/runs/{run_id}/result", get(get_run_result))
        .route("/api/v1/runs/{run_id}/plots", get(get_run_plots))
        .route("/api/v1/runs/{run_id}/plots/{plot_id}", get(get_run_plot))
        .route("/api/v1/runs/{run_id}/fields", get(get_run_fields))
        .route(
            "/api/v1/runs/{run_id}/fields/{field_id}",
            get(get_run_field),
        )
        .route("/api/v1/library/{kind}/designs", get(list_designs))
        .route(
            "/api/v1/library/{kind}/designs/{design_id}",
            get(get_design).put(save_design).delete(delete_design),
        )
        .route(
            "/api/v1/library/user/designs/{design_id}/migrate/preview",
            post(preview_migrate),
        )
        .route(
            "/api/v1/library/user/designs/{design_id}/migrate/confirm",
            post(confirm_migrate),
        )
        .route("/api/v1/library/hash", post(compute_design_hash))
        .route("/api/v1/library/dirty", post(is_dirty))
        .route("/api/v1/disk-space", get(get_disk_space))
        .route("/api/v1/disk-space/pre-run-check", post(pre_run_disk_check))
        .route(
            "/api/v1/trade-studies/presets",
            get(list_trade_study_presets),
        )
        .route(
            "/api/v1/trade-studies/pareto",
            post(compute_trade_study_pareto),
        )
        .route("/api/v1/trade-studies/validate", post(validate_trade_study))
        .route("/api/v1/trade-studies/run", post(run_trade_study))
        .route("/api/v1/trade-studies/{study_id}", get(get_trade_study))
        .route(
            "/api/v1/trade-studies/{study_id}/result",
            get(get_trade_study_result),
        )
        .route(
            "/api/v1/trade-studies/{study_id}/cancel",
            post(cancel_trade_study),
        )
        .route("/api/v1/runs/{run_id}/publish", post(post_publish_run))
        .route("/api/v1/export/publish", post(post_export_publish))
        .route("/api/v1/materials", get(list_materials))
        .route("/api/v1/materials/{material_id}", get(get_material))
        .route("/api/v1/prerun/validate", post(validate_prerun_gate))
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
    if let Some(run_id) = payload.run_id.as_deref() {
        if !run_id.trim().is_empty() && !crate::jobs::feedback::is_valid_run_id(run_id) {
            return invalid_run_id_response(run_id);
        }
    }
    match state.create_and_launch_run(payload).await {
        Ok(record) => with_localhost_cors((StatusCode::CREATED, Json(record)).into_response()),
        Err(err) => {
            if let Ok(value) = serde_json::from_str::<serde_json::Value>(&err) {
                if value.get("blocked").and_then(|v| v.as_bool()) == Some(true) {
                    return with_localhost_cors(
                        (StatusCode::CONFLICT, Json(value)).into_response(),
                    );
                }
            }
            with_localhost_cors(
                (StatusCode::BAD_REQUEST, Json(json!({ "error": err }))).into_response(),
            )
        }
    }
}

fn invalid_run_id_response(run_id: &str) -> Response {
    with_localhost_cors(
        (
            StatusCode::BAD_REQUEST,
            Json(json!({
                "error": format!("invalid run_id: {}", run_id),
                "error_code": "invalid_request",
                "run_id": run_id,
            })),
        )
            .into_response(),
    )
}

async fn get_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    if !crate::jobs::feedback::is_valid_run_id(&run_id) {
        return invalid_run_id_response(&run_id);
    }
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
    if !crate::jobs::feedback::is_valid_run_id(&run_id) {
        return invalid_run_id_response(&run_id);
    }
    match state.pause_run(&run_id).await {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => lifecycle_err_response(err),
    }
}

async fn post_resume_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    if !crate::jobs::feedback::is_valid_run_id(&run_id) {
        return invalid_run_id_response(&run_id);
    }
    match state.resume_run(&run_id).await {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => lifecycle_err_response(err),
    }
}

async fn post_cancel_run(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    if !crate::jobs::feedback::is_valid_run_id(&run_id) {
        return invalid_run_id_response(&run_id);
    }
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
    if !crate::jobs::feedback::is_valid_run_id(&run_id) {
        return invalid_run_id_response(&run_id);
    }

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
                    let encoded =
                        serde_json::to_string(&event).unwrap_or_else(|_| line.to_string());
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
// ---------------------------------------------------------------------------
// M3-T23 / M4-T19: live run progress, results and plot data.
// M4 TH, decay heat, MWt bounds and power-conversion artifacts are included
// in the same /result and /plots payloads when the job-folder files exist.
// ---------------------------------------------------------------------------

use crate::jobs::feedback::{self, FeedbackError, LocatedRun};
use crate::state::RunRecord;
use serde::Deserialize;
use serde_json::Value;

/// Locate a run in the in-memory run table, falling back to an on-disk job folder
/// under jobs_root (for example a parent multi-run folder written by the serial queue).
pub async fn locate_run(state: &AppState, run_id: &str) -> Result<LocatedRun, FeedbackError> {
    if !feedback::is_valid_run_id(run_id) {
        return Err(FeedbackError::InvalidRequest(format!(
            "invalid run_id: {}",
            run_id
        )));
    }
    if let Some(rec) = state.get_run(run_id).await {
        return Ok(LocatedRun {
            run_id: rec.run_id,
            job_dir: PathBuf::from(rec.job_dir),
            status: Some(rec.status),
        });
    }
    feedback::locate_on_disk(&state.jobs_root, run_id)
}

/// 1-based position of a queued run among queued runs ordered by creation time.
/// A run that is not queued has no queued position.
pub async fn queued_position(state: &AppState, run_id: &str) -> Option<u64> {
    let guard = state.runs.read().await;
    let target = guard.get(run_id)?;
    if target.status != RunState::Queued {
        return None;
    }
    let mut queued: Vec<&RunRecord> = guard
        .values()
        .filter(|r| r.status == RunState::Queued)
        .collect();
    queued.sort_by(|a, b| {
        a.created_at_utc
            .cmp(&b.created_at_utc)
            .then_with(|| a.run_id.cmp(&b.run_id))
    });
    queued
        .iter()
        .position(|r| r.run_id == run_id)
        .map(|idx| idx as u64 + 1)
}

pub async fn run_progress_payload(
    state: &AppState,
    run_id: &str,
) -> Result<serde_json::Value, FeedbackError> {
    let run = locate_run(state, run_id).await?;
    let queued = queued_position(state, run_id).await;
    let progress = feedback::build_progress(&run, queued)?;
    serde_json::to_value(progress)
        .map_err(|e| FeedbackError::ReadFailure(format!("failed to encode progress: {}", e)))
}

pub async fn run_result_payload(
    state: &AppState,
    run_id: &str,
) -> Result<serde_json::Value, FeedbackError> {
    let run = locate_run(state, run_id).await?;
    feedback::build_result(&run)
}

pub async fn run_plot_data_payload(
    state: &AppState,
    run_id: &str,
    plot_id: Option<&str>,
) -> Result<serde_json::Value, FeedbackError> {
    let run = locate_run(state, run_id).await?;
    feedback::build_plot_data(&run, plot_id)
}

pub async fn run_field_list_payload(
    state: &AppState,
    run_id: &str,
) -> Result<serde_json::Value, FeedbackError> {
    let run = locate_run(state, run_id).await?;
    crate::jobs::fields::build_field_list(&run)
}

pub async fn run_field_data_payload(
    state: &AppState,
    run_id: &str,
    field_id: &str,
) -> Result<serde_json::Value, FeedbackError> {
    let run = locate_run(state, run_id).await?;
    crate::jobs::fields::build_field_data(&run, field_id)
}

fn feedback_err_response(run_id: &str, err: FeedbackError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_json(run_id))).into_response())
}

#[derive(Debug, Deserialize)]
struct EventsQuery {
    after: Option<usize>,
}

async fn get_run_progress(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match run_progress_payload(&state, &run_id).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

/// Structured events.jsonl records as JSON (snapshot form of the events stream).
/// Optional ?after=N skips the first N records.
async fn get_run_events_snapshot(
    State(state): State<AppState>,
    Path(run_id): Path<String>,
    Query(query): Query<EventsQuery>,
) -> Response {
    let run = match locate_run(&state, &run_id).await {
        Ok(r) => r,
        Err(err) => return feedback_err_response(&run_id, err),
    };
    match feedback::read_events_strict(&run.job_dir.join("events.jsonl")) {
        Ok(events) => {
            let after = query.after.unwrap_or(0).min(events.len());
            let slice: Vec<&crate::jobs::events::WorkerEvent> = events.iter().skip(after).collect();
            with_localhost_cors(
                (
                    StatusCode::OK,
                    Json(json!({
                        "run_id": run_id,
                        "source": feedback::PROGRESS_SOURCE,
                        "event_count": events.len(),
                        "after": after,
                        "events": slice,
                    })),
                )
                    .into_response(),
            )
        }
        Err(err) => feedback_err_response(&run_id, err),
    }
}

async fn get_run_result(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match run_result_payload(&state, &run_id).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

async fn get_run_plots(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match run_plot_data_payload(&state, &run_id, None).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

async fn get_run_plot(
    State(state): State<AppState>,
    Path((run_id, plot_id)): Path<(String, String)>,
) -> Response {
    match run_plot_data_payload(&state, &run_id, Some(&plot_id)).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

async fn get_run_fields(State(state): State<AppState>, Path(run_id): Path<String>) -> Response {
    match run_field_list_payload(&state, &run_id).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

async fn get_run_field(
    State(state): State<AppState>,
    Path((run_id, field_id)): Path<(String, String)>,
) -> Response {
    match run_field_data_payload(&state, &run_id, &field_id).await {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => feedback_err_response(&run_id, err),
    }
}

// ---------------------------------------------------------------------------
// M5-T02: Design Library, content hash, dirty-state, and pre-run disk space.
// ---------------------------------------------------------------------------

use crate::library::{DesignKind, DiskSpaceCheckRequest, LibraryError};

fn library_err_response(err: LibraryError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_body())).into_response())
}

fn parse_kind(kind: &str) -> Result<DesignKind, LibraryError> {
    DesignKind::parse(kind)
}

async fn list_designs(State(state): State<AppState>, Path(kind): Path<String>) -> Response {
    match parse_kind(&kind).and_then(|k| state.design_library().list_designs(k)) {
        Ok(designs) => with_localhost_cors(
            (
                StatusCode::OK,
                Json(json!({
                    "kind": kind,
                    "designs": designs,
                    "usable_as_starter_template": false,
                })),
            )
                .into_response(),
        ),
        Err(err) => library_err_response(err),
    }
}

async fn get_design(
    State(state): State<AppState>,
    Path((kind, design_id)): Path<(String, String)>,
) -> Response {
    match parse_kind(&kind).and_then(|k| state.design_library().get_design(k, &design_id)) {
        Ok(record) => {
            if record.schema_status == crate::library::SchemaStatus::UnsupportedNewer {
                return with_localhost_cors(
                    (
                        StatusCode::CONFLICT,
                        Json(json!({
                            "error": record.error,
                            "error_code": "unsupported_newer_schema_version",
                            "design_id": record.design_id,
                            "schema_version": record.schema_version,
                            "read_only": true,
                            "run_blocked": true,
                            "design": record.design,
                        })),
                    )
                        .into_response(),
                );
            }
            with_localhost_cors((StatusCode::OK, Json(record)).into_response())
        }
        Err(err) => library_err_response(err),
    }
}

async fn save_design(
    State(state): State<AppState>,
    Path((kind, design_id)): Path<(String, String)>,
    Json(payload): Json<Value>,
) -> Response {
    match parse_kind(&kind) {
        Ok(DesignKind::Example) => {
            library_err_response(state.design_library().save_example_rejected(&design_id))
        }
        Ok(DesignKind::User) => match state.design_library().save_design(&design_id, payload) {
            Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
            Err(err) => library_err_response(err),
        },
        Err(err) => library_err_response(err),
    }
}

async fn delete_design(
    State(state): State<AppState>,
    Path((kind, design_id)): Path<(String, String)>,
) -> Response {
    match parse_kind(&kind).and_then(|k| state.design_library().delete_design(k, &design_id)) {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => library_err_response(err),
    }
}

async fn preview_migrate(State(state): State<AppState>, Path(design_id): Path<String>) -> Response {
    match state.design_library().preview_migrate(&design_id) {
        Ok(preview) => with_localhost_cors((StatusCode::OK, Json(preview)).into_response()),
        Err(err) => library_err_response(err),
    }
}

async fn confirm_migrate(State(state): State<AppState>, Path(design_id): Path<String>) -> Response {
    match state.design_library().confirm_migrate(&design_id) {
        Ok(record) => with_localhost_cors((StatusCode::OK, Json(record)).into_response()),
        Err(err) => library_err_response(err),
    }
}

async fn compute_design_hash(
    State(state): State<AppState>,
    Json(payload): Json<Value>,
) -> Response {
    let design = payload.get("design").cloned().unwrap_or(payload);
    match state.design_library().compute_hash_value(&design) {
        Ok(hash) => with_localhost_cors((StatusCode::OK, Json(hash)).into_response()),
        Err(err) => library_err_response(err),
    }
}

#[derive(Debug, Deserialize)]
struct DirtyRequest {
    design: Value,
    #[serde(default)]
    saved_hash: Option<String>,
    #[serde(default)]
    design_id: Option<String>,
}

async fn is_dirty(State(state): State<AppState>, Json(payload): Json<DirtyRequest>) -> Response {
    match state.design_library().is_dirty(
        &payload.design,
        payload.saved_hash.as_deref(),
        payload.design_id.as_deref(),
    ) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => library_err_response(err),
    }
}

async fn get_disk_space(State(state): State<AppState>) -> Response {
    match state.design_library().disk_snapshot(None) {
        Ok(snapshot) => with_localhost_cors((StatusCode::OK, Json(snapshot)).into_response()),
        Err(err) => library_err_response(err),
    }
}

async fn pre_run_disk_check(
    State(state): State<AppState>,
    Json(payload): Json<DiskSpaceCheckRequest>,
) -> Response {
    match state.design_library().pre_run_disk_check(&payload) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => library_err_response(err),
    }
}

// ---------------------------------------------------------------------------
// M5-T01: trade-study presets, Pareto frontier, sweep validation/execution.
// ---------------------------------------------------------------------------

use crate::trade_studies::{self, TradeStudyError};

fn trade_study_err_response(err: TradeStudyError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_body())).into_response())
}

async fn list_trade_study_presets(State(state): State<AppState>) -> Response {
    match trade_studies::list_presets(&state.repo_root) {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

async fn compute_trade_study_pareto(
    State(state): State<AppState>,
    Json(payload): Json<Value>,
) -> Response {
    match trade_studies::compute_pareto(&state.repo_root, &payload) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

async fn validate_trade_study(
    State(state): State<AppState>,
    Json(payload): Json<Value>,
) -> Response {
    match trade_studies::validate_sweep(&state.repo_root, &payload) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

#[derive(Debug, Deserialize)]
struct TradeStudyRunRequest {
    #[serde(default)]
    study_id: Option<String>,
    request: Value,
}

async fn run_trade_study(
    State(state): State<AppState>,
    Json(payload): Json<TradeStudyRunRequest>,
) -> Response {
    match trade_studies::execute_sweep(
        &state.repo_root,
        &state.jobs_root,
        payload.request,
        payload.study_id,
    ) {
        Ok(status) => with_localhost_cors((StatusCode::ACCEPTED, Json(status)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

async fn get_trade_study(State(state): State<AppState>, Path(study_id): Path<String>) -> Response {
    match trade_studies::get_study_status(&state.jobs_root, &study_id) {
        Ok(status) => with_localhost_cors((StatusCode::OK, Json(status)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

async fn get_trade_study_result(
    State(state): State<AppState>,
    Path(study_id): Path<String>,
) -> Response {
    match trade_studies::get_study_result(&state.jobs_root, &study_id) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

async fn cancel_trade_study(
    State(state): State<AppState>,
    Path(study_id): Path<String>,
) -> Response {
    match trade_studies::cancel_study(&state.repo_root, &state.jobs_root, &study_id) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => trade_study_err_response(err),
    }
}

// ---------------------------------------------------------------------------
// M5-T03: publish-bundle export for completed runs.
// ---------------------------------------------------------------------------

use crate::export::{self, PublishExportError, PublishRequest};

fn publish_err_response(err: PublishExportError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_body())).into_response())
}

async fn publish_located_run(state: &AppState, run_id: &str, payload: PublishRequest) -> Response {
    if let Err(err) = export::validate_run_id(run_id) {
        return publish_err_response(err);
    }
    let located = match locate_run(state, run_id).await {
        Ok(run) => run,
        Err(err) => {
            if err.code() == "run_not_found" {
                return publish_err_response(PublishExportError::NotFound(run_id.to_string()));
            }
            return feedback_err_response(run_id, err);
        }
    };
    match export::export_publish_bundle(&located.job_dir, &payload, run_id, located.status) {
        Ok(result) => with_localhost_cors((StatusCode::OK, Json(result)).into_response()),
        Err(err) => publish_err_response(err),
    }
}

async fn post_publish_run(
    State(state): State<AppState>,
    Path(run_id): Path<String>,
    Json(payload): Json<PublishRequest>,
) -> Response {
    publish_located_run(&state, &run_id, payload).await
}

async fn post_export_publish(
    State(state): State<AppState>,
    Json(payload): Json<PublishRequest>,
) -> Response {
    let Some(run_id) = payload.run_id.clone() else {
        return publish_err_response(PublishExportError::InvalidRequest(
            "run_id is required.".to_string(),
        ));
    };
    publish_located_run(&state, &run_id, payload).await
}

// ---------------------------------------------------------------------------
// M5-T43: cited materials catalog and pre-run validation gate.
// ---------------------------------------------------------------------------

use crate::jobs::materials_catalog::{self, CatalogError};
use crate::jobs::prerun_gate::{self, PreRunGateError};

fn catalog_err_response(err: CatalogError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_body())).into_response())
}

fn prerun_err_response(err: PreRunGateError) -> Response {
    let status =
        StatusCode::from_u16(err.http_status()).unwrap_or(StatusCode::INTERNAL_SERVER_ERROR);
    with_localhost_cors((status, Json(err.to_body())).into_response())
}

async fn list_materials(State(state): State<AppState>) -> Response {
    match materials_catalog::list_materials(&state.repo_root) {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => catalog_err_response(err),
    }
}

async fn get_material(State(state): State<AppState>, Path(material_id): Path<String>) -> Response {
    match materials_catalog::get_material(&state.repo_root, &material_id) {
        Ok(payload) => with_localhost_cors((StatusCode::OK, Json(payload)).into_response()),
        Err(err) => catalog_err_response(err),
    }
}

async fn validate_prerun_gate(
    State(state): State<AppState>,
    Json(payload): Json<Value>,
) -> Response {
    match prerun_gate::validate_design(&state.repo_root, &payload) {
        Ok(report) => with_localhost_cors((StatusCode::OK, Json(report)).into_response()),
        Err(err) => prerun_err_response(err),
    }
}
