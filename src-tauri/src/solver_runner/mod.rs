pub mod native;
pub mod path_translation;
pub mod supervisor;
pub mod wsl2;

use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::{Path, PathBuf};

use crate::resources::CpuPolicy;

pub const DEFAULT_WSL_PYTHON: &str =
    "/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python";

/// Resolve the native Python interpreter used to launch the physics worker.
/// Order: REACTOR_SIM_V2_PYTHON, the locked reactor_sim_v2 interpreter when that
/// file exists, then python3 on PATH. The locked path remains the documented
/// WSL/Linux environment in docs/ENVIRONMENT_LOCK.md.
pub fn resolve_native_python() -> String {
    if let Ok(explicit) = std::env::var("REACTOR_SIM_V2_PYTHON") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    if Path::new(DEFAULT_WSL_PYTHON).is_file() {
        return DEFAULT_WSL_PYTHON.to_string();
    }
    "python3".to_string()
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum BackendKind {
    Wsl2,
    Native,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "state", rename_all = "snake_case")]
pub enum ProcessStatus {
    Idle,
    Running { pid: u32 },
    Exited { code: Option<i32> },
    Terminated,
}

#[derive(Debug, Clone)]
pub struct WorkerSpec {
    pub script_path: PathBuf,
    pub job_dir: PathBuf,
    pub args: Vec<String>,
    pub env: HashMap<String, String>,
}

impl WorkerSpec {
    pub fn new(script_path: PathBuf, job_dir: PathBuf, args: Vec<String>) -> Self {
        Self {
            script_path,
            job_dir,
            args,
            env: HashMap::new(),
        }
    }

    pub fn with_cpu_policy(mut self, policy: &CpuPolicy) -> Self {
        for (k, v) in policy.env_vars() {
            self.env.insert(k, v);
        }
        self.args.extend(policy.worker_args());
        self
    }
}

pub trait SolverRunner: Send {
    fn backend_kind(&self) -> BackendKind;
    fn translate_path(&self, host_path: &Path) -> Result<String, String>;
    fn spawn_worker(&mut self, spec: &WorkerSpec) -> Result<u32, String>;
    fn status(&mut self) -> Result<ProcessStatus, String>;
    fn terminate_process_tree(&mut self) -> Result<(), String>;
}

pub fn default_runner() -> Box<dyn SolverRunner> {
    #[cfg(target_os = "windows")]
    {
        Box::new(wsl2::Wsl2SolverRunner::default_env())
    }
    #[cfg(not(target_os = "windows"))]
    {
        Box::new(native::NativeSolverRunner::new(resolve_native_python()))
    }
}
