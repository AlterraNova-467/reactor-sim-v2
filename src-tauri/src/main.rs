#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use reactor_sim_v2::{api, default_api_bind, ipc, state::AppState, DEFAULT_API_PORT};
use std::path::PathBuf;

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

    tauri::Builder::default()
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
        .invoke_handler(tauri::generate_handler![
            ipc::health_check,
            ipc::backend_info,
            ipc::start_worker_probe,
            ipc::get_run_status,
            ipc::pause_run,
            ipc::resume_run,
            ipc::cancel_run
        ])
        .run(tauri::generate_context!())
        .expect("error while running Reactor Sim v2");
}
