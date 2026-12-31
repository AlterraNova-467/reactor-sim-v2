//! Pre-run validation gate exposure (M5-T43).
//!
//! Calls the existing `physics.prerun.registry.run_prerun_gate`. Findings are
//! mapped to hard_block / warning without reimplementing geometry or physics
//! checks. Quick-Fix metadata is the gate's `suggested_fix` when present.

use serde_json::{json, Value};
use std::path::Path;

use super::python_rpc::{invoke_python_json, PythonRpcError};

const GATE_SCRIPT: &str = r#"
import json
import sys
import traceback

def emit(payload, code=0):
    sys.stdout.write(json.dumps(payload) + "\n")
    raise SystemExit(code)

try:
    req = json.load(sys.stdin)
except Exception as exc:
    emit({"ok": False, "error": f"pre-run request JSON is invalid: {exc}", "error_code": "invalid_request"}, 2)

if not isinstance(req, dict):
    emit({"ok": False, "error": "pre-run request JSON must be an object", "error_code": "invalid_request"}, 2)

design = req.get("design")
if not isinstance(design, dict):
    emit({"ok": False, "error": "design object is required", "error_code": "invalid_request"}, 2)

library_name = req.get("library_name")
if library_name is not None and not isinstance(library_name, str):
    emit({"ok": False, "error": "library_name must be a string when provided", "error_code": "invalid_request"}, 2)

try:
    from physics.prerun.registry import run_prerun_gate
except Exception as exc:
    emit({
        "ok": False,
        "error": f"pre-run gate import failed: {exc}",
        "error_code": "gate_runtime_unavailable",
        "detail": traceback.format_exc(),
    }, 2)

try:
    kwargs = {}
    if isinstance(library_name, str) and library_name.strip():
        kwargs["library_name"] = library_name
    report = run_prerun_gate(design, **kwargs)
except Exception as exc:
    emit({
        "ok": False,
        "error": f"pre-run gate failed: {exc}",
        "error_code": "gate_runtime_unavailable",
        "detail": traceback.format_exc(),
    }, 2)

findings = []
for finding in report.findings:
    severity = "hard_block" if finding.severity == "error" else "warning"
    quick_fix = None
    if finding.suggested_fix:
        quick_fix = {
            "suggested_fix": finding.suggested_fix,
            "label": finding.suggested_fix,
        }
    findings.append({
        "severity": severity,
        "gate_severity": finding.severity,
        "code": finding.code,
        "message": finding.message,
        "path": finding.location,
        "location": finding.location,
        "rule_id": finding.rule_id,
        "quick_fix": quick_fix,
        "suggested_fix": finding.suggested_fix,
        "source_basis": finding.source_basis,
    })

emit({
    "ok": True,
    "run_blocked": bool(report.run_blocked),
    "error_count": report.error_count,
    "warning_count": report.warning_count,
    "executed_rule_ids": list(report.executed_rule_ids),
    "findings": findings,
})
"#;

#[derive(Debug, Clone)]
pub struct PreRunGateError {
    pub error: String,
    pub error_code: String,
}

impl PreRunGateError {
    pub fn http_status(&self) -> u16 {
        match self.error_code.as_str() {
            "invalid_request" => 400,
            "gate_runtime_unavailable" => 503,
            _ => 500,
        }
    }

    pub fn to_body(&self) -> Value {
        json!({
            "error": self.error,
            "error_code": self.error_code,
        })
    }

    pub fn to_ipc_string(&self) -> String {
        serde_json::to_string(&self.to_body()).unwrap_or_else(|_| self.error.clone())
    }
}

impl From<PythonRpcError> for PreRunGateError {
    fn from(err: PythonRpcError) -> Self {
        Self {
            error: err.error,
            error_code: err.error_code,
        }
    }
}

/// Extract the design JSON the run path accepts: the object itself, or
/// `input_design` / `design` wrappers used by run and library payloads.
pub fn design_from_request(payload: &Value) -> Result<(Value, Option<String>), PreRunGateError> {
    if !payload.is_object() {
        return Err(PreRunGateError {
            error: "pre-run validation requires a design JSON object".to_string(),
            error_code: "invalid_request".to_string(),
        });
    }
    let library_name = payload
        .get("library_name")
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    if let Some(design) = payload.get("input_design") {
        if design.is_object() {
            return Ok((design.clone(), library_name));
        }
        return Err(PreRunGateError {
            error: "input_design must be a JSON object".to_string(),
            error_code: "invalid_request".to_string(),
        });
    }
    if let Some(design) = payload.get("design") {
        if payload.get("archetype").is_none() && design.is_object() {
            return Ok((design.clone(), library_name));
        }
    }
    Ok((payload.clone(), library_name))
}

pub fn validate_design(repo_root: &Path, payload: &Value) -> Result<Value, PreRunGateError> {
    let (design, library_name) = design_from_request(payload)?;
    let mut request = json!({ "design": design });
    if let Some(name) = library_name {
        request["library_name"] = json!(name);
    }
    invoke_python_json(repo_root, GATE_SCRIPT, &request).map_err(Into::into)
}
