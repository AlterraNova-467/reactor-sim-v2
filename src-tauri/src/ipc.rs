use crate::shutdown::{ShutdownCoordinator, ShutdownReport};
use crate::state::{AppState, BackendInfoResponse, CreateRunRequest, HealthResponse, RunRecord};

pub fn health_check_inner(state: &AppState) -> HealthResponse {
    state.health()
}

pub fn backend_info_inner(state: &AppState) -> BackendInfoResponse {
    state.info()
}

fn require_valid_run_id(run_id: &str) -> Result<(), String> {
    if crate::jobs::feedback::is_valid_run_id(run_id) {
        Ok(())
    } else {
        Err(format!("invalid run_id: {}", run_id))
    }
}

pub async fn start_worker_probe_inner(
    state: &AppState,
    run_id: Option<String>,
) -> Result<RunRecord, String> {
    if let Some(id) = run_id.as_deref() {
        if !id.trim().is_empty() {
            require_valid_run_id(id)?;
        }
    }
    state
        .create_and_launch_run(CreateRunRequest {
            mode: "probe".to_string(),
            run_id,
            input_design: None,
        })
        .await
}

pub async fn get_run_status_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    require_valid_run_id(run_id)?;
    state
        .get_run(run_id)
        .await
        .ok_or_else(|| format!("run not found: {}", run_id))
}

pub async fn pause_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    require_valid_run_id(run_id)?;
    state.pause_run(run_id).await
}

pub async fn resume_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    require_valid_run_id(run_id)?;
    state.resume_run(run_id).await
}

pub async fn cancel_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    require_valid_run_id(run_id)?;
    state.cancel_run(run_id).await
}

pub async fn get_active_runs_inner(state: &AppState) -> Vec<String> {
    state.active_run_ids().await
}

pub async fn confirm_close_and_exit_inner(state: &AppState) -> ShutdownReport {
    ShutdownCoordinator::confirm_shutdown_and_terminate(state).await
}

#[tauri::command]
pub fn health_check(state: tauri::State<'_, AppState>) -> HealthResponse {
    health_check_inner(&state)
}

#[tauri::command]
pub fn backend_info(state: tauri::State<'_, AppState>) -> BackendInfoResponse {
    backend_info_inner(&state)
}

#[tauri::command]
pub async fn start_worker_probe(
    state: tauri::State<'_, AppState>,
    run_id: Option<String>,
) -> Result<RunRecord, String> {
    start_worker_probe_inner(&state, run_id).await
}

#[tauri::command]
pub async fn get_run_status(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<RunRecord, String> {
    get_run_status_inner(&state, &run_id).await
}

#[tauri::command]
pub async fn pause_run(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<RunRecord, String> {
    pause_run_inner(&state, &run_id).await
}

#[tauri::command]
pub async fn resume_run(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<RunRecord, String> {
    resume_run_inner(&state, &run_id).await
}

#[tauri::command]
pub async fn cancel_run(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<RunRecord, String> {
    cancel_run_inner(&state, &run_id).await
}

#[tauri::command]
pub async fn get_active_runs(state: tauri::State<'_, AppState>) -> Result<Vec<String>, String> {
    Ok(get_active_runs_inner(&state).await)
}

#[tauri::command]
pub async fn confirm_close_and_exit(
    state: tauri::State<'_, AppState>,
    app: tauri::AppHandle,
) -> Result<ShutdownReport, String> {
    let report = confirm_close_and_exit_inner(&state).await;
    app.exit(0);
    Ok(report)
}
// ---------------------------------------------------------------------------
// M3-T23 / M4-T19: live run progress, results and plot data (same payloads as the
// localhost API; errors are returned as JSON text with error_code and status).
// get_run_result and get_run_plot_data include M4 TH, decay heat, MWt bounds
// and power-conversion fields when those job-folder artifacts are present.
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn get_run_progress(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    crate::api::run_progress_payload(&state, &run_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))
}

#[tauri::command]
pub async fn get_run_events(
    state: tauri::State<'_, AppState>,
    run_id: String,
    after: Option<usize>,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    let run = crate::api::locate_run(&state, &run_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))?;
    let events = crate::jobs::feedback::read_events_strict(&run.job_dir.join("events.jsonl"))
        .map_err(|e| e.to_ipc_string(&run_id))?;
    let start = after.unwrap_or(0).min(events.len());
    let slice: Vec<&crate::jobs::events::WorkerEvent> = events.iter().skip(start).collect();
    Ok(serde_json::json!({
        "run_id": run_id,
        "source": crate::jobs::feedback::PROGRESS_SOURCE,
        "event_count": events.len(),
        "after": start,
        "events": slice,
    }))
}

#[tauri::command]
pub async fn get_run_result(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    crate::api::run_result_payload(&state, &run_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))
}

#[tauri::command]
pub async fn get_run_plot_data(
    state: tauri::State<'_, AppState>,
    run_id: String,
    plot_id: Option<String>,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    crate::api::run_plot_data_payload(&state, &run_id, plot_id.as_deref())
        .await
        .map_err(|e| e.to_ipc_string(&run_id))
}
