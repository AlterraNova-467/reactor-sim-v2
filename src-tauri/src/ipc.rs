use crate::shutdown::{ShutdownCoordinator, ShutdownReport};
use crate::state::{
    AppState, BackendInfoResponse, CreateRunRequest, HealthResponse, RunConfigRequest, RunRecord,
};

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
            quality: None,
            run_config: None,
        })
        .await
}

pub async fn start_run_inner(
    state: &AppState,
    request: CreateRunRequest,
) -> Result<RunRecord, String> {
    if let Some(id) = request.run_id.as_deref() {
        if !id.trim().is_empty() {
            require_valid_run_id(id)?;
        }
    }
    state.create_and_launch_run(request).await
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
pub async fn start_run(
    state: tauri::State<'_, AppState>,
    mode: Option<String>,
    run_id: Option<String>,
    input_design: Option<serde_json::Value>,
    quality: Option<String>,
    run_config: Option<RunConfigRequest>,
) -> Result<RunRecord, String> {
    start_run_inner(
        &state,
        CreateRunRequest {
            mode: mode.unwrap_or_else(|| "probe".to_string()),
            run_id,
            input_design,
            quality,
            run_config,
        },
    )
    .await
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

// ---------------------------------------------------------------------------
// M5-T41: 3D result field list and field data (same payloads as the localhost
// API). Cancelled runs return the same JSON error string as result/plot IPC.
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn get_run_fields(
    state: tauri::State<'_, AppState>,
    run_id: String,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    crate::api::run_field_list_payload(&state, &run_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))
}

#[tauri::command]
pub async fn get_run_field(
    state: tauri::State<'_, AppState>,
    run_id: String,
    field_id: String,
) -> Result<serde_json::Value, String> {
    require_valid_run_id(&run_id)?;
    crate::api::run_field_data_payload(&state, &run_id, &field_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))
}

// ---------------------------------------------------------------------------
// M5-T02: Design Library, content hash, dirty-state, and pre-run disk space.
// ---------------------------------------------------------------------------

use crate::library::{DesignKind, DiskSpaceCheckRequest};

fn library_kind(kind: &str) -> Result<DesignKind, String> {
    DesignKind::parse(kind).map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn list_designs(
    state: tauri::State<'_, AppState>,
    kind: String,
) -> Result<serde_json::Value, String> {
    let parsed = library_kind(&kind)?;
    let designs = state
        .design_library()
        .list_designs(parsed)
        .map_err(|e| e.to_ipc_string())?;
    Ok(serde_json::json!({
        "kind": kind,
        "designs": designs,
        "usable_as_starter_template": false,
    }))
}

#[tauri::command]
pub fn get_design(
    state: tauri::State<'_, AppState>,
    kind: String,
    design_id: String,
) -> Result<serde_json::Value, String> {
    let parsed = library_kind(&kind)?;
    let record = state
        .design_library()
        .get_design(parsed, &design_id)
        .map_err(|e| e.to_ipc_string())?;
    if record.schema_status == crate::library::SchemaStatus::UnsupportedNewer {
        return Err(crate::library::LibraryError::UnsupportedNewerSchema {
            design_id: record.design_id,
            schema_version: record.schema_version,
        }
        .to_ipc_string());
    }
    serde_json::to_value(record).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn save_design(
    state: tauri::State<'_, AppState>,
    kind: String,
    design_id: String,
    design: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let parsed = library_kind(&kind)?;
    if parsed == DesignKind::Example {
        return Err(state
            .design_library()
            .save_example_rejected(&design_id)
            .to_ipc_string());
    }
    let record = state
        .design_library()
        .save_design(&design_id, design)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(record).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn delete_design(
    state: tauri::State<'_, AppState>,
    kind: String,
    design_id: String,
) -> Result<serde_json::Value, String> {
    let parsed = library_kind(&kind)?;
    state
        .design_library()
        .delete_design(parsed, &design_id)
        .map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn preview_migrate(
    state: tauri::State<'_, AppState>,
    design_id: String,
) -> Result<serde_json::Value, String> {
    let preview = state
        .design_library()
        .preview_migrate(&design_id)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(preview).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn confirm_migrate(
    state: tauri::State<'_, AppState>,
    design_id: String,
) -> Result<serde_json::Value, String> {
    let record = state
        .design_library()
        .confirm_migrate(&design_id)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(record).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn compute_design_hash(
    state: tauri::State<'_, AppState>,
    design: serde_json::Value,
) -> Result<serde_json::Value, String> {
    let hash = state
        .design_library()
        .compute_hash_value(&design)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(hash).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn is_dirty(
    state: tauri::State<'_, AppState>,
    design: serde_json::Value,
    saved_hash: Option<String>,
    design_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let result = state
        .design_library()
        .is_dirty(&design, saved_hash.as_deref(), design_id.as_deref())
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(result).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_disk_space(state: tauri::State<'_, AppState>) -> Result<serde_json::Value, String> {
    let snapshot = state
        .design_library()
        .disk_snapshot(None)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(snapshot).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn pre_run_disk_check(
    state: tauri::State<'_, AppState>,
    preset: Option<String>,
    required_bytes: Option<u64>,
    warning_bytes: Option<u64>,
) -> Result<serde_json::Value, String> {
    let result = state
        .design_library()
        .pre_run_disk_check(&DiskSpaceCheckRequest {
            preset,
            required_bytes,
            warning_bytes,
            path: None,
        })
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(result).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------------------
// M5-T01: trade-study presets, Pareto frontier, sweep validation/execution.
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn list_trade_study_presets(
    state: tauri::State<'_, AppState>,
) -> Result<serde_json::Value, String> {
    crate::trade_studies::list_presets(&state.repo_root).map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn compute_trade_study_pareto(
    state: tauri::State<'_, AppState>,
    points: serde_json::Value,
    objectives: serde_json::Value,
) -> Result<serde_json::Value, String> {
    crate::trade_studies::compute_pareto(
        &state.repo_root,
        &serde_json::json!({ "points": points, "objectives": objectives }),
    )
    .map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn validate_trade_study(
    state: tauri::State<'_, AppState>,
    request: serde_json::Value,
) -> Result<serde_json::Value, String> {
    crate::trade_studies::validate_sweep(&state.repo_root, &request).map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn run_trade_study(
    state: tauri::State<'_, AppState>,
    request: serde_json::Value,
    study_id: Option<String>,
) -> Result<serde_json::Value, String> {
    let status =
        crate::trade_studies::execute_sweep(&state.repo_root, &state.jobs_root, request, study_id)
            .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(status).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_trade_study(
    state: tauri::State<'_, AppState>,
    study_id: String,
) -> Result<serde_json::Value, String> {
    let status = crate::trade_studies::get_study_status(&state.jobs_root, &study_id)
        .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(status).map_err(|e| e.to_string())
}

#[tauri::command]
pub fn get_trade_study_result(
    state: tauri::State<'_, AppState>,
    study_id: String,
) -> Result<serde_json::Value, String> {
    crate::trade_studies::get_study_result(&state.jobs_root, &study_id)
        .map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn cancel_trade_study(
    state: tauri::State<'_, AppState>,
    study_id: String,
) -> Result<serde_json::Value, String> {
    crate::trade_studies::cancel_study(&state.repo_root, &state.jobs_root, &study_id)
        .map_err(|e| e.to_ipc_string())
}

// ---------------------------------------------------------------------------
// M5-T03: publish-bundle export for completed runs.
// ---------------------------------------------------------------------------

#[tauri::command]
pub async fn publish_run(
    state: tauri::State<'_, AppState>,
    run_id: String,
    output_path: String,
    format: Option<String>,
    plots: Option<Vec<String>>,
) -> Result<serde_json::Value, String> {
    crate::export::validate_run_id(&run_id).map_err(|e| e.to_ipc_string())?;
    let located = crate::api::locate_run(&state, &run_id)
        .await
        .map_err(|e| e.to_ipc_string(&run_id))?;
    let request = crate::export::PublishRequest {
        output_path,
        format: format.unwrap_or_else(|| "directory".to_string()),
        plots: plots.unwrap_or_default(),
        run_id: Some(run_id.clone()),
    };
    let result =
        crate::export::export_publish_bundle(&located.job_dir, &request, &run_id, located.status)
            .map_err(|e| e.to_ipc_string())?;
    serde_json::to_value(result).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------------------
// M5-T43: cited materials catalog and pre-run validation gate.
// Registered in src-tauri/src/main.rs generate_handler.
// ---------------------------------------------------------------------------

#[tauri::command]
pub fn list_materials(state: tauri::State<'_, AppState>) -> Result<serde_json::Value, String> {
    crate::jobs::materials_catalog::list_materials(&state.repo_root).map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn get_material(
    state: tauri::State<'_, AppState>,
    material_id: String,
) -> Result<serde_json::Value, String> {
    crate::jobs::materials_catalog::get_material(&state.repo_root, &material_id)
        .map_err(|e| e.to_ipc_string())
}

#[tauri::command]
pub fn validate_prerun_gate(
    state: tauri::State<'_, AppState>,
    design: serde_json::Value,
) -> Result<serde_json::Value, String> {
    crate::jobs::prerun_gate::validate_design(&state.repo_root, &design)
        .map_err(|e| e.to_ipc_string())
}
