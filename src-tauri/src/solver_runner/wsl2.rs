use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};

use super::path_translation::host_path_to_wsl;
use super::supervisor::{configure_headless, SupervisedChild};
use super::{BackendKind, ProcessStatus, SolverRunner, WorkerSpec, DEFAULT_WSL_PYTHON};

fn is_safe_env_key(key: &str) -> bool {
    let mut chars = key.chars();
    match chars.next() {
        Some(c) if c.is_ascii_alphabetic() || c == '_' => {}
        _ => return false,
    }
    chars.all(|c| c.is_ascii_alphanumeric() || c == '_')
}

fn shell_single_quote(val: &str) -> String {
    format!("'{}'", val.replace('\'', "'\"'\"'"))
}

pub struct Wsl2SolverRunner {
    python_executable: String,
    child: Option<SupervisedChild>,
    pid_file_host: Option<PathBuf>,
    last_status: ProcessStatus,
}

impl Wsl2SolverRunner {
    pub fn new(python_executable: impl Into<String>) -> Self {
        Self {
            python_executable: python_executable.into(),
            child: None,
            pid_file_host: None,
            last_status: ProcessStatus::Idle,
        }
    }

    pub fn default_env() -> Self {
        Self::new(DEFAULT_WSL_PYTHON)
    }

    pub fn pid_file_path(&self) -> Option<&Path> {
        self.pid_file_host.as_deref()
    }

    fn kill_wsl_linux_tree(&self) {
        let Some(pid_file) = &self.pid_file_host else {
            return;
        };
        let Ok(raw_pid) = std::fs::read_to_string(pid_file) else {
            return;
        };
        let linux_pid = raw_pid.trim();
        if linux_pid.is_empty() || !linux_pid.chars().all(|c| c.is_ascii_digit()) {
            return;
        }

        // Terminate the Linux worker and every descendant inside WSL2. pkill -P
        // only reaches direct children, so walk the tree before signalling.
        let kill_script = format!(
            "kill_tree() {{ pid=\"$1\"; sig=\"$2\"; for child in $(pgrep -P \"$pid\" 2>/dev/null); do kill_tree \"$child\" \"$sig\"; done; kill \"-$sig\" \"$pid\" 2>/dev/null || true; }}; kill_tree {pid} TERM; sleep 0.1; kill_tree {pid} KILL",
            pid = linux_pid
        );
        let mut cmd = Command::new("wsl.exe");
        configure_headless(&mut cmd);
        let _ = cmd
            .arg("-e")
            .arg("/bin/sh")
            .arg("-c")
            .arg(kill_script)
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }
}

impl SolverRunner for Wsl2SolverRunner {
    fn backend_kind(&self) -> BackendKind {
        BackendKind::Wsl2
    }

    fn translate_path(&self, host_path: &Path) -> Result<String, String> {
        host_path_to_wsl(host_path)
    }

    fn spawn_worker(&mut self, spec: &WorkerSpec) -> Result<u32, String> {
        std::fs::create_dir_all(&spec.job_dir)
            .map_err(|e| format!("failed to create job_dir: {}", e))?;

        let pid_file_host = spec.job_dir.join(".worker_wsl.pid");
        let launcher_host = spec.job_dir.join(".worker_launch.sh");
        let _ = std::fs::remove_file(&pid_file_host);

        // Write LF-only POSIX launcher with explicit env exports (avoids WSLENV ambiguity).
        let mut launcher = String::from("#!/bin/sh\necho $$ > \"$1\"\nshift\n");
        let mut env_keys: Vec<&String> = spec.env.keys().collect();
        env_keys.sort();
        for key in env_keys {
            if !is_safe_env_key(key) {
                return Err(format!("invalid worker environment variable name: {}", key));
            }
            if let Some(val) = spec.env.get(key) {
                launcher.push_str(&format!("export {}={}\n", key, shell_single_quote(val)));
            }
        }
        launcher.push_str("exec \"$@\"\n");

        std::fs::write(&launcher_host, launcher)
            .map_err(|e| format!("failed to write WSL launcher script: {}", e))?;

        let wsl_launcher = self.translate_path(&launcher_host)?;
        let wsl_pid_file = self.translate_path(&pid_file_host)?;
        let wsl_script = self.translate_path(&spec.script_path)?;

        let mut cmd = Command::new("wsl.exe");
        cmd.arg("-e")
            .arg("/bin/sh")
            .arg(&wsl_launcher)
            .arg(&wsl_pid_file)
            .arg(&self.python_executable)
            .arg(&wsl_script);

        for arg in &spec.args {
            cmd.arg(arg);
        }

        cmd.stdout(Stdio::null()).stderr(Stdio::null());

        let supervised = SupervisedChild::spawn(cmd)?;
        let win_pid = supervised.pid();
        self.child = Some(supervised);
        self.pid_file_host = Some(pid_file_host);
        self.last_status = ProcessStatus::Running { pid: win_pid };
        Ok(win_pid)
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
        self.kill_wsl_linux_tree();
        if let Some(mut child) = self.child.take() {
            child.terminate_tree()?;
        }
        if let Some(pid_file) = self.pid_file_host.take() {
            let _ = std::fs::remove_file(pid_file);
        }
        self.last_status = ProcessStatus::Terminated;
        Ok(())
    }
}
