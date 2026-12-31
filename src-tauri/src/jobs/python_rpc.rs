//! Shared native/WSL Python launch for short JSON stdin/stdout calls.
//!
//! Uses the same interpreter resolution and path translation as trade studies
//! and the physics worker. Does not start OpenMC simulations.

use serde_json::Value;
use std::io::Write;
use std::path::Path;
use std::process::{Command, Stdio};

use crate::solver_runner::supervisor::configure_headless;
use crate::solver_runner::{
    default_runner, resolve_native_python, BackendKind, DEFAULT_WSL_PYTHON,
};

#[derive(Debug, Clone)]
pub struct PythonRpcError {
    pub error: String,
    pub error_code: String,
}

impl PythonRpcError {
    pub fn python_failure(message: impl Into<String>) -> Self {
        Self {
            error: message.into(),
            error_code: "python_failure".to_string(),
        }
    }

    pub fn invalid_request(message: impl Into<String>) -> Self {
        Self {
            error: message.into(),
            error_code: "invalid_request".to_string(),
        }
    }
}

fn looks_like_windows_store_stub(candidate: &str) -> bool {
    candidate
        .replace('/', "\\")
        .to_ascii_lowercase()
        .contains("\\windowsapps\\")
}

fn build_python_c_command(
    repo_root: &Path,
    script: &str,
) -> Result<(Command, String), PythonRpcError> {
    let runner = default_runner();
    let translated_root = runner
        .translate_path(repo_root)
        .map_err(PythonRpcError::python_failure)?;
    match runner.backend_kind() {
        BackendKind::Wsl2 => {
            let mut cmd = Command::new("wsl.exe");
            configure_headless(&mut cmd);
            cmd.arg("--cd")
                .arg(&translated_root)
                .arg("-e")
                .arg("/usr/bin/env")
                .arg(format!("PYTHONPATH={translated_root}"))
                .arg(DEFAULT_WSL_PYTHON)
                .arg("-c")
                .arg(script)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            Ok((cmd, format!("wsl.exe {DEFAULT_WSL_PYTHON} -c <m5-t43-rpc>")))
        }
        BackendKind::Native => {
            let python = resolve_native_python();
            if looks_like_windows_store_stub(&python) {
                return Err(PythonRpcError::python_failure(format!(
                    "refusing Microsoft Store Python stub at {python}"
                )));
            }
            let mut cmd = Command::new(&python);
            configure_headless(&mut cmd);
            cmd.arg("-c")
                .arg(script)
                .current_dir(repo_root)
                .env("PYTHONPATH", repo_root)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            Ok((cmd, format!("{python} -c <m5-t43-rpc>")))
        }
    }
}

/// Run a Python `-c` script that reads one JSON object from stdin and writes
/// one JSON object to stdout. Existing catalog and pre-run callables are
/// invoked this way because they have no `python -m` CLI.
pub fn invoke_python_json(
    repo_root: &Path,
    script: &str,
    payload: &Value,
) -> Result<Value, PythonRpcError> {
    let (mut cmd, launch_label) = build_python_c_command(repo_root, script)?;
    let mut child = cmd.spawn().map_err(|e| {
        PythonRpcError::python_failure(format!("failed to launch {launch_label}: {e}"))
    })?;
    {
        let mut stdin = child.stdin.take().ok_or_else(|| {
            PythonRpcError::python_failure("python rpc stdin was not available".to_string())
        })?;
        let encoded = serde_json::to_vec(payload).map_err(|e| {
            PythonRpcError::invalid_request(format!("failed to encode runner request: {e}"))
        })?;
        stdin.write_all(&encoded).map_err(|e| {
            PythonRpcError::python_failure(format!("failed to write runner stdin: {e}"))
        })?;
    }
    let output = child.wait_with_output().map_err(|e| {
        PythonRpcError::python_failure(format!("failed to wait for python rpc: {e}"))
    })?;
    let stdout = String::from_utf8_lossy(&output.stdout).trim().to_string();
    let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
    if stdout.is_empty() {
        return Err(PythonRpcError::python_failure(format!(
            "python rpc produced no JSON stdout (exit {:?}): {stderr}",
            output.status.code()
        )));
    }
    let parsed: Value = serde_json::from_str(&stdout).map_err(|e| {
        PythonRpcError::python_failure(format!(
            "python rpc stdout was not JSON ({e}): {stdout}; stderr: {stderr}"
        ))
    })?;
    if !output.status.success() {
        let message = parsed
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("python rpc failed")
            .to_string();
        let code = parsed
            .get("error_code")
            .and_then(|v| v.as_str())
            .unwrap_or("python_failure")
            .to_string();
        return Err(PythonRpcError {
            error: message,
            error_code: code,
        });
    }
    if parsed.get("ok") == Some(&Value::Bool(false)) {
        let message = parsed
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("python rpc failed")
            .to_string();
        let code = parsed
            .get("error_code")
            .and_then(|v| v.as_str())
            .unwrap_or("python_failure")
            .to_string();
        return Err(PythonRpcError {
            error: message,
            error_code: code,
        });
    }
    Ok(parsed)
}
