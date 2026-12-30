//! M5-T01 trade-study backend: preset listing, Pareto computation, and sweep
//! validation/execution through the Python runner `python -m physics.trade_studies`.
//!
//! Results are stored under `<jobs_root>/trade_studies/<study_id>/`. Failed
//! points are retained. Disabled presets are refused with a structured error.

use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use uuid::Uuid;

use crate::solver_runner::supervisor::configure_headless;
use crate::solver_runner::{
    default_runner, resolve_native_python, BackendKind, DEFAULT_WSL_PYTHON,
};

pub const TRADE_STUDIES_SUBDIR: &str = "trade_studies";
pub const RESULT_FILE: &str = "trade_study_result.json";
pub const STATUS_FILE: &str = "status.json";
pub const CANCEL_FILE: &str = ".cancel_request";

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct TradeStudyErrorBody {
    pub error: String,
    pub error_code: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub study_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

#[derive(Debug, Clone)]
pub enum TradeStudyError {
    InvalidRequest(String),
    InvalidStudyId(String),
    NotFound(String),
    ResultNotReady(String),
    DisabledPreset { preset_id: String, reason: String },
    PythonFailure(String),
    Io(String),
}

impl TradeStudyError {
    pub fn error_code(&self) -> &'static str {
        match self {
            TradeStudyError::InvalidRequest(_) => "invalid_request",
            TradeStudyError::InvalidStudyId(_) => "invalid_study_id",
            TradeStudyError::NotFound(_) => "study_not_found",
            TradeStudyError::ResultNotReady(_) => "result_not_ready",
            TradeStudyError::DisabledPreset { .. } => "preset_disabled",
            TradeStudyError::PythonFailure(_) => "python_failure",
            TradeStudyError::Io(_) => "io_failure",
        }
    }

    pub fn http_status(&self) -> u16 {
        match self {
            TradeStudyError::InvalidRequest(_) | TradeStudyError::InvalidStudyId(_) => 400,
            TradeStudyError::NotFound(_) => 404,
            TradeStudyError::ResultNotReady(_) | TradeStudyError::DisabledPreset { .. } => 409,
            TradeStudyError::PythonFailure(_) | TradeStudyError::Io(_) => 500,
        }
    }

    pub fn message(&self) -> String {
        match self {
            TradeStudyError::InvalidRequest(msg)
            | TradeStudyError::InvalidStudyId(msg)
            | TradeStudyError::NotFound(msg)
            | TradeStudyError::ResultNotReady(msg)
            | TradeStudyError::PythonFailure(msg)
            | TradeStudyError::Io(msg) => msg.clone(),
            TradeStudyError::DisabledPreset { preset_id, reason } => {
                format!("Preset {preset_id} is disabled: {reason}.")
            }
        }
    }

    pub fn to_body(&self) -> TradeStudyErrorBody {
        let mut body = TradeStudyErrorBody {
            error: self.message(),
            error_code: self.error_code().to_string(),
            study_id: None,
            details: None,
        };
        match self {
            TradeStudyError::NotFound(study_id) | TradeStudyError::ResultNotReady(study_id) => {
                body.study_id = Some(study_id.clone());
            }
            TradeStudyError::DisabledPreset { preset_id, reason } => {
                body.details = Some(json!({
                    "preset_id": preset_id,
                    "enabled": false,
                    "status": "disabled",
                    "reason": reason,
                }));
            }
            _ => {}
        }
        body
    }

    pub fn to_ipc_string(&self) -> String {
        serde_json::to_string(&self.to_body()).unwrap_or_else(|_| self.message())
    }
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct StudyStatus {
    pub study_id: String,
    pub status: String,
    pub result_available: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub error_code: Option<String>,
}

pub fn is_valid_study_id(study_id: &str) -> bool {
    !study_id.trim().is_empty()
        && study_id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

pub fn study_dir(jobs_root: &Path, study_id: &str) -> PathBuf {
    jobs_root.join(TRADE_STUDIES_SUBDIR).join(study_id)
}

fn looks_like_windows_store_stub(candidate: &str) -> bool {
    candidate
        .replace('/', "\\")
        .to_ascii_lowercase()
        .contains("\\windowsapps\\")
}

fn translate_host_path(path: &Path) -> Result<String, TradeStudyError> {
    default_runner()
        .translate_path(path)
        .map_err(TradeStudyError::PythonFailure)
}

fn translate_payload_paths(payload: &Value) -> Result<Value, TradeStudyError> {
    let mut translated = payload.clone();
    if let Some(jobs_root) = translated.get("jobs_root").and_then(|v| v.as_str()) {
        let host = PathBuf::from(jobs_root);
        translated["jobs_root"] = json!(translate_host_path(&host)?);
    }
    Ok(translated)
}

fn build_rpc_command(repo_root: &Path) -> Result<(Command, String), TradeStudyError> {
    let runner = default_runner();
    let translated_root = runner
        .translate_path(repo_root)
        .map_err(TradeStudyError::PythonFailure)?;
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
                .arg("-m")
                .arg("physics.trade_studies")
                .arg("rpc")
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            Ok((
                cmd,
                format!("wsl.exe {DEFAULT_WSL_PYTHON} -m physics.trade_studies rpc"),
            ))
        }
        BackendKind::Native => {
            let python = resolve_native_python();
            if looks_like_windows_store_stub(&python) {
                return Err(TradeStudyError::PythonFailure(format!(
                    "refusing Microsoft Store Python stub at {python}"
                )));
            }
            let mut cmd = Command::new(&python);
            configure_headless(&mut cmd);
            cmd.arg("-m")
                .arg("physics.trade_studies")
                .arg("rpc")
                .current_dir(repo_root)
                .env("PYTHONPATH", repo_root)
                .stdin(Stdio::piped())
                .stdout(Stdio::piped())
                .stderr(Stdio::piped());
            Ok((cmd, format!("{python} -m physics.trade_studies rpc")))
        }
    }
}

fn invoke_python(repo_root: &Path, payload: &Value) -> Result<Value, TradeStudyError> {
    let translated_payload = translate_payload_paths(payload)?;
    let (mut cmd, launch_label) = build_rpc_command(repo_root)?;
    let mut child = cmd.spawn().map_err(|e| {
        TradeStudyError::PythonFailure(format!("failed to launch {launch_label}: {e}"))
    })?;
    {
        let mut stdin = child.stdin.take().ok_or_else(|| {
            TradeStudyError::PythonFailure("trade-study runner stdin was not available".to_string())
        })?;
        let encoded = serde_json::to_vec(&translated_payload).map_err(|e| {
            TradeStudyError::InvalidRequest(format!("failed to encode runner request: {e}"))
        })?;
        stdin.write_all(&encoded).map_err(|e| {
            TradeStudyError::PythonFailure(format!("failed to write runner stdin: {e}"))
        })?;
    }
    let output = child.wait_with_output().map_err(|e| {
        TradeStudyError::PythonFailure(format!("failed to wait for trade-study runner: {e}"))
    })?;
    let stdout = String::from_utf8_lossy(&output.stdout).trim().to_string();
    let stderr = String::from_utf8_lossy(&output.stderr).trim().to_string();
    if stdout.is_empty() {
        return Err(TradeStudyError::PythonFailure(format!(
            "trade-study runner produced no JSON stdout (exit {:?}): {stderr}",
            output.status.code()
        )));
    }
    let parsed: Value = serde_json::from_str(&stdout).map_err(|e| {
        TradeStudyError::PythonFailure(format!(
            "trade-study runner stdout was not JSON ({e}): {stdout}"
        ))
    })?;
    if !output.status.success() {
        if parsed.get("error_code").and_then(|v| v.as_str()) == Some("preset_disabled") {
            let details = parsed.get("details").cloned().unwrap_or(json!({}));
            return Err(TradeStudyError::DisabledPreset {
                preset_id: details
                    .get("preset_id")
                    .and_then(|v| v.as_str())
                    .unwrap_or("lifetime_vs_enrichment")
                    .to_string(),
                reason: details
                    .get("reason")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Later - v2.1 Depletion")
                    .to_string(),
            });
        }
        let message = parsed
            .get("error")
            .and_then(|v| v.as_str())
            .unwrap_or("trade-study runner failed")
            .to_string();
        let code = parsed
            .get("error_code")
            .and_then(|v| v.as_str())
            .unwrap_or("python_failure");
        if code == "invalid_request"
            || code.starts_with("invalid_")
            || code.starts_with("missing_")
            || code == "unknown_preset"
            || code == "parameter_out_of_bounds"
            || code == "preset_disabled"
        {
            return Err(TradeStudyError::InvalidRequest(message));
        }
        return Err(TradeStudyError::PythonFailure(message));
    }
    Ok(parsed)
}

pub fn list_presets(repo_root: &Path) -> Result<Value, TradeStudyError> {
    invoke_python(repo_root, &json!({ "command": "presets" }))
}

pub fn compute_pareto(repo_root: &Path, payload: &Value) -> Result<Value, TradeStudyError> {
    let points = payload.get("points").cloned().ok_or_else(|| {
        TradeStudyError::InvalidRequest("Pareto request requires a points list.".to_string())
    })?;
    let objectives = payload.get("objectives").cloned().ok_or_else(|| {
        TradeStudyError::InvalidRequest("Pareto request requires an objectives list.".to_string())
    })?;
    invoke_python(
        repo_root,
        &json!({
            "command": "pareto",
            "points": points,
            "objectives": objectives,
        }),
    )
}

pub fn validate_sweep(repo_root: &Path, request: &Value) -> Result<Value, TradeStudyError> {
    invoke_python(
        repo_root,
        &json!({
            "command": "validate",
            "request": request,
        }),
    )
}

fn write_status(dir: &Path, status: &StudyStatus) -> Result<(), TradeStudyError> {
    fs::create_dir_all(dir)
        .map_err(|e| TradeStudyError::Io(format!("failed to create study dir: {e}")))?;
    let path = dir.join(STATUS_FILE);
    let encoded = serde_json::to_string_pretty(status)
        .map_err(|e| TradeStudyError::Io(format!("failed to encode status: {e}")))?;
    fs::write(&path, encoded + "\n")
        .map_err(|e| TradeStudyError::Io(format!("failed to write status: {e}")))
}

fn read_status(dir: &Path, study_id: &str) -> Result<StudyStatus, TradeStudyError> {
    let path = dir.join(STATUS_FILE);
    if !path.is_file() {
        return Err(TradeStudyError::NotFound(study_id.to_string()));
    }
    let raw = fs::read_to_string(&path)
        .map_err(|e| TradeStudyError::Io(format!("failed to read status: {e}")))?;
    serde_json::from_str(&raw)
        .map_err(|e| TradeStudyError::Io(format!("status.json is invalid: {e}")))
}

pub fn execute_sweep(
    repo_root: &Path,
    jobs_root: &Path,
    request: Value,
    study_id: Option<String>,
) -> Result<StudyStatus, TradeStudyError> {
    let study_id = study_id
        .filter(|s| !s.trim().is_empty())
        .unwrap_or_else(|| format!("trade-{}", Uuid::new_v4().simple()));
    if !is_valid_study_id(&study_id) {
        return Err(TradeStudyError::InvalidStudyId(format!(
            "invalid study_id: {study_id}"
        )));
    }
    validate_sweep(repo_root, &request)?;
    let dir = study_dir(jobs_root, &study_id);
    fs::create_dir_all(&dir)
        .map_err(|e| TradeStudyError::Io(format!("failed to create study dir: {e}")))?;
    let running = StudyStatus {
        study_id: study_id.clone(),
        status: "running".to_string(),
        result_available: false,
        error: None,
        error_code: None,
    };
    write_status(&dir, &running)?;

    let repo = repo_root.to_path_buf();
    let jobs = jobs_root.to_path_buf();
    let request_clone = request.clone();
    let study_clone = study_id.clone();
    std::thread::spawn(move || {
        let outcome = invoke_python(
            &repo,
            &json!({
                "command": "run",
                "request": request_clone,
                "jobs_root": jobs.to_string_lossy(),
                "study_id": study_clone,
            }),
        );
        let dir = study_dir(&jobs, &study_clone);
        let status = match outcome {
            Ok(result) => StudyStatus {
                study_id: study_clone.clone(),
                status: result
                    .get("status")
                    .and_then(|v| v.as_str())
                    .unwrap_or("completed")
                    .to_string(),
                result_available: dir.join(RESULT_FILE).is_file(),
                error: None,
                error_code: None,
            },
            Err(err) => StudyStatus {
                study_id: study_clone.clone(),
                status: "failed".to_string(),
                result_available: dir.join(RESULT_FILE).is_file(),
                error: Some(err.message()),
                error_code: Some(err.error_code().to_string()),
            },
        };
        let _ = write_status(&dir, &status);
    });

    Ok(running)
}

pub fn get_study_status(jobs_root: &Path, study_id: &str) -> Result<StudyStatus, TradeStudyError> {
    if !is_valid_study_id(study_id) {
        return Err(TradeStudyError::InvalidStudyId(format!(
            "invalid study_id: {study_id}"
        )));
    }
    read_status(&study_dir(jobs_root, study_id), study_id)
}

pub fn get_study_result(jobs_root: &Path, study_id: &str) -> Result<Value, TradeStudyError> {
    if !is_valid_study_id(study_id) {
        return Err(TradeStudyError::InvalidStudyId(format!(
            "invalid study_id: {study_id}"
        )));
    }
    let dir = study_dir(jobs_root, study_id);
    let status = read_status(&dir, study_id)?;
    let path = dir.join(RESULT_FILE);
    if !path.is_file() {
        if status.status == "running" {
            return Err(TradeStudyError::ResultNotReady(study_id.to_string()));
        }
        return Err(TradeStudyError::NotFound(study_id.to_string()));
    }
    let raw = fs::read_to_string(&path)
        .map_err(|e| TradeStudyError::Io(format!("failed to read result: {e}")))?;
    serde_json::from_str(&raw)
        .map_err(|e| TradeStudyError::Io(format!("result JSON is invalid: {e}")))
}

pub fn cancel_study(
    repo_root: &Path,
    jobs_root: &Path,
    study_id: &str,
) -> Result<Value, TradeStudyError> {
    if !is_valid_study_id(study_id) {
        return Err(TradeStudyError::InvalidStudyId(format!(
            "invalid study_id: {study_id}"
        )));
    }
    let dir = study_dir(jobs_root, study_id);
    if !dir.is_dir() {
        return Err(TradeStudyError::NotFound(study_id.to_string()));
    }
    invoke_python(
        repo_root,
        &json!({
            "command": "cancel",
            "jobs_root": jobs_root.to_string_lossy(),
            "study_id": study_id,
        }),
    )
}
