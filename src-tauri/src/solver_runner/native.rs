use std::path::Path;
use std::process::{Command, Stdio};

use super::supervisor::SupervisedChild;
use super::{BackendKind, ProcessStatus, SolverRunner, WorkerSpec};

pub struct NativeSolverRunner {
    python_executable: String,
    child: Option<SupervisedChild>,
    last_status: ProcessStatus,
}

impl NativeSolverRunner {
    pub fn new(python_executable: impl Into<String>) -> Self {
        Self {
            python_executable: python_executable.into(),
            child: None,
            last_status: ProcessStatus::Idle,
        }
    }
}

impl SolverRunner for NativeSolverRunner {
    fn backend_kind(&self) -> BackendKind {
        BackendKind::Native
    }

    fn translate_path(&self, host_path: &Path) -> Result<String, String> {
        Ok(host_path.to_string_lossy().to_string())
    }

    fn spawn_worker(&mut self, spec: &WorkerSpec) -> Result<u32, String> {
        std::fs::create_dir_all(&spec.job_dir)
            .map_err(|e| format!("failed to create job_dir: {}", e))?;

        let mut cmd = Command::new(&self.python_executable);
        cmd.arg(&spec.script_path);
        for arg in &spec.args {
            cmd.arg(arg);
        }
        for (k, v) in &spec.env {
            cmd.env(k, v);
        }
        cmd.stdout(Stdio::null()).stderr(Stdio::null());

        let supervised = SupervisedChild::spawn(cmd)?;
        let pid = supervised.pid();
        self.child = Some(supervised);
        self.last_status = ProcessStatus::Running { pid };
        Ok(pid)
    }

    fn status(&mut self) -> Result<ProcessStatus, String> {
        if let Some(child) = self.child.as_mut() {
            match child.try_exit_code()? {
                Some(code) => {
                    self.last_status = ProcessStatus::Exited { code };
                    self.child = None;
                }
                None => {
                    self.last_status = ProcessStatus::Running { pid: child.pid() };
                }
            }
        }
        Ok(self.last_status.clone())
    }

    fn terminate_process_tree(&mut self) -> Result<(), String> {
        if let Some(mut child) = self.child.take() {
            child.terminate_tree()?;
        }
        self.last_status = ProcessStatus::Terminated;
        Ok(())
    }
}
