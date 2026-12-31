#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use reactor_sim_v2::{
    api, default_api_bind, ipc,
    shutdown::{CloseRequestDecision, ShutdownCoordinator},
    state::AppState,
    DEFAULT_API_PORT,
};
use serde_json::json;
use std::path::PathBuf;
use tauri::{Emitter, Manager};

fn resolve_repo_root() -> PathBuf {
    if let Ok(env_root) = std::env::var("REACTOR_SIM_V2_ROOT") {
        return PathBuf::from(env_root);
    }
    let cwd = std::env::current_dir().unwrap_or_else(|_| PathBuf::from("."));
    if cwd.join("physics").is_dir() {
        cwd
    } else if let Some(parent) = cwd.parent() {
        if parent.join("physics").is_dir() {
            parent.to_path_buf()
        } else {
            cwd
        }
    } else {
        cwd
    }
}

fn main() {
    let repo_root = resolve_repo_root();
    let jobs_root = repo_root.join("jobs");
    let app_state = AppState::new(default_api_bind(), repo_root, jobs_root);
    let api_state = app_state.clone();

    let app = tauri::Builder::default()
        .manage(app_state)
        .setup(move |_app| {
            tauri::async_runtime::spawn(async move {
                match api::bind_localhost(DEFAULT_API_PORT).await {
                    Ok((listener, _addr)) => {
                        let router = api::build_router(api_state);
                        if let Err(err) = axum::serve(listener, router).await {
                            eprintln!("localhost API server error: {}", err);
                        }
                    }
                    Err(err) => {
                        eprintln!(
                            "failed to bind localhost API on 127.0.0.1:{}: {}",
                            DEFAULT_API_PORT, err
                        );
                    }
                }
            });
            Ok(())
        })
        .on_window_event(|window, event| {
            if let tauri::WindowEvent::CloseRequested { api, .. } = event {
                let state = window.state::<AppState>();
                let decision = tauri::async_runtime::block_on(
                    ShutdownCoordinator::evaluate_close_request(&state),
                );
                match decision {
                    CloseRequestDecision::PromptActiveRuns { active_run_ids } => {
                        api.prevent_close();
                        let _ = window.emit(
                            "confirm_close_active_run",
                            json!({ "active_run_ids": active_run_ids }),
                        );
                    }
                    CloseRequestDecision::AllowClose => {
                        let _ = tauri::async_runtime::block_on(
                            ShutdownCoordinator::confirm_shutdown_and_terminate(&state),
                        );
                    }
                }
            }
        })
        .invoke_handler(tauri::generate_handler![
            ipc::health_check,
            ipc::backend_info,
            ipc::start_worker_probe,
            ipc::start_run,
            ipc::get_run_status,
            ipc::pause_run,
            ipc::resume_run,
            ipc::cancel_run,
            ipc::get_active_runs,
            ipc::confirm_close_and_exit,
            ipc::get_run_progress,
            ipc::get_run_events,
            ipc::get_run_result,
            ipc::get_run_plot_data,
            ipc::get_run_fields,
            ipc::get_run_field,
            ipc::list_designs,
            ipc::get_design,
            ipc::save_design,
            ipc::delete_design,
            ipc::preview_migrate,
            ipc::confirm_migrate,
            ipc::compute_design_hash,
            ipc::is_dirty,
            ipc::get_disk_space,
            ipc::pre_run_disk_check,
            ipc::list_trade_study_presets,
            ipc::compute_trade_study_pareto,
            ipc::validate_trade_study,
            ipc::run_trade_study,
            ipc::get_trade_study,
            ipc::get_trade_study_result,
            ipc::cancel_trade_study,
            ipc::publish_run,
            ipc::list_materials,
            ipc::get_material,
            ipc::validate_prerun_gate
        ])
        .build(tauri::generate_context!())
        .expect("error while building Reactor Sim v2");

    app.run(|app_handle, event| {
        if let tauri::RunEvent::Exit = event {
            let state = app_handle.state::<AppState>();
            let _ = tauri::async_runtime::block_on(
                ShutdownCoordinator::confirm_shutdown_and_terminate(&state),
            );
        }
    });
}
