pub mod native;
pub mod path_translation;
pub mod supervisor;
pub mod wsl2;

use serde::{Deserialize, Serialize};
use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::process::Command;

use crate::resources::CpuPolicy;
use crate::solver_runner::supervisor::configure_headless;

pub const DEFAULT_WSL_PYTHON: &str =
    "/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python";

/// PATH fallbacks for native worker launch. Windows prefers `python` /
/// `python.exe` because `python3` is often the non-executable Microsoft Store
/// App Execution Alias.
pub fn native_python_fallback_candidates() -> &'static [&'static str] {
    #[cfg(windows)]
    {
        &["python", "python.exe", "python3", "python3.exe"]
    }
    #[cfg(not(windows))]
    {
        &["python3", "python"]
    }
}

fn python_version_output_is_real(text: &str) -> bool {
    let trimmed = text.trim();
    let Some(rest) = trimmed.strip_prefix("Python ") else {
        return false;
    };
    rest.chars()
        .next()
        .map(|c| c.is_ascii_digit())
        .unwrap_or(false)
}

/// True when `candidate --version` exits 0 and prints a CPython-style version.
/// Microsoft Store stubs print "Python was not found..." and fail this check.
pub fn interpreter_reports_version(candidate: &str) -> bool {
    let mut cmd = Command::new(candidate);
    configure_headless(&mut cmd);
    cmd.arg("--version");
    match cmd.output() {
        Ok(output) if output.status.success() => {
            let stdout = String::from_utf8_lossy(&output.stdout);
            let stderr = String::from_utf8_lossy(&output.stderr);
            python_version_output_is_real(&stdout) || python_version_output_is_real(&stderr)
        }
        _ => false,
    }
}

/// Resolve the native Python interpreter used to launch the physics worker.
/// Order: REACTOR_SIM_V2_PYTHON, the locked reactor_sim_v2 interpreter when that
/// file exists and `--version` succeeds, then platform PATH candidates that
/// execute `--version` cleanly. The locked path remains the documented
/// WSL/Linux environment in docs/ENVIRONMENT_LOCK.md.
pub fn resolve_native_python() -> String {
    if let Ok(explicit) = std::env::var("REACTOR_SIM_V2_PYTHON") {
        let trimmed = explicit.trim();
        if !trimmed.is_empty() {
            return trimmed.to_string();
        }
    }
    if Path::new(DEFAULT_WSL_PYTHON).is_file() && interpreter_reports_version(DEFAULT_WSL_PYTHON) {
        return DEFAULT_WSL_PYTHON.to_string();
    }
    for candidate in native_python_fallback_candidates() {
        if interpreter_reports_version(candidate) {
            return (*candidate).to_string();
        }
    }
    #[cfg(windows)]
    {
        "python".to_string()
    }
    #[cfg(not(windows))]
    {
        "python3".to_string()
    }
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
