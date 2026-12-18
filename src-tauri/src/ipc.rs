use crate::state::{
    AppState, BackendInfoResponse, CreateRunRequest, HealthResponse, RunRecord,
};

pub fn health_check_inner(state: &AppState) -> HealthResponse {
    state.health()
}

pub fn backend_info_inner(state: &AppState) -> BackendInfoResponse {
    state.info()
}

pub async fn start_worker_probe_inner(
    state: &AppState,
    run_id: Option<String>,
) -> Result<RunRecord, String> {
    state
        .create_and_launch_run(CreateRunRequest {
            mode: "probe".to_string(),
            run_id,
            input_design: None,
        })
        .await
}

pub async fn get_run_status_inner(
    state: &AppState,
    run_id: &str,
) -> Result<RunRecord, String> {
    state
        .get_run(run_id)
        .await
        .ok_or_else(|| format!("run not found: {}", run_id))
}

pub async fn pause_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    state.pause_run(run_id).await
}

pub async fn resume_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    state.resume_run(run_id).await
}

pub async fn cancel_run_inner(state: &AppState, run_id: &str) -> Result<RunRecord, String> {
    state.cancel_run(run_id).await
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
