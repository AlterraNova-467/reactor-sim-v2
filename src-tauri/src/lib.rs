pub mod api;
pub mod export;
pub mod ipc;
pub mod jobs;
pub mod library;
pub mod lifecycle;
pub mod resources;
pub mod shutdown;
pub mod solver_adapter;
pub mod solver_runner;
pub mod state;
pub mod trade_studies;
pub mod watchdog;
pub mod worker_supervisor;

pub const DEFAULT_API_HOST: &str = "127.0.0.1";
pub const DEFAULT_API_PORT: u16 = 18420;
pub const SERVICE_NAME: &str = "reactor-sim-v2";
pub const APP_VERSION: &str = env!("CARGO_PKG_VERSION");

pub fn default_api_bind() -> String {
    format!("{}:{}", DEFAULT_API_HOST, DEFAULT_API_PORT)
}
