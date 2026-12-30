//! M5-T03 publish-bundle export backend.
//!
//! Completed runs are copied into a self-describing directory and optional zip
//! archive. Missing optional artifacts stay absent. PDF export is deferred.
//! Implementation is pure Rust so Windows hosts do not need native Python.

use serde::{Deserialize, Serialize};
use serde_json::{json, Map, Value};
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};

use crate::jobs::feedback::is_valid_run_id;
use crate::jobs::m4_results::{
    FILE_COUPLING_HISTORY, FILE_DECAY_HEAT, FILE_DECAY_HEAT_PLOT, FILE_MWT_BOUNDS,
    FILE_POWER_CONVERSION, FILE_POWER_CONVERSION_PLOT, FILE_TH_PLOT, FILE_TH_SUMMARY,
};
use crate::lifecycle::RunLifecycleState;

pub const PUBLISH_SCHEMA_VERSION: &str = "1.0.0";
pub const DESIGN_BUNDLE_NAME: &str = "design.json";
pub const SUMMARY_BUNDLE_NAME: &str = "summary.json";
pub const MANIFEST_NAME: &str = "manifest.json";
pub const REPORT_JSON_NAME: &str = "accuracy_provenance_report.json";
pub const REPORT_MD_NAME: &str = "accuracy_provenance_report.md";

const DESIGN_SOURCES: [&str; 2] = ["input_design.json", "design.json"];
const SUMMARY_SOURCES: [&str; 2] = ["result_summary.json", "summary.json"];

const OPTIONAL_COPY: [(&str, &str); 19] = [
    ("tally_summary.json", "tally_summary.json"),
    ("provenance.json", "provenance.json"),
    (FILE_TH_SUMMARY, FILE_TH_SUMMARY),
    (FILE_TH_PLOT, FILE_TH_PLOT),
    (FILE_DECAY_HEAT, FILE_DECAY_HEAT),
    ("decay_heat_summary.json", "decay_heat_summary.json"),
    (FILE_DECAY_HEAT_PLOT, FILE_DECAY_HEAT_PLOT),
    (FILE_MWT_BOUNDS, FILE_MWT_BOUNDS),
    ("mwt_bounds.json", "mwt_bounds.json"),
    (FILE_POWER_CONVERSION, FILE_POWER_CONVERSION),
    (FILE_POWER_CONVERSION_PLOT, FILE_POWER_CONVERSION_PLOT),
    (FILE_COUPLING_HISTORY, FILE_COUPLING_HISTORY),
    ("entropy_plot_data.json", "entropy_plot_data.json"),
    ("control_sweep_result.json", "control_sweep_result.json"),
    ("coefficients_result.json", "coefficients_result.json"),
    (
        "two_library_sensitivity_result.json",
        "two_library_sensitivity_result.json",
    ),
    ("shielding_dose_result.json", "shielding_dose_result.json"),
    (
        "criticality_search_result.json",
        "criticality_search_result.json",
    ),
    (
        "moderation_optimizer_result.json",
        "moderation_optimizer_result.json",
    ),
];

const OPTIONAL_COPY_TAIL: [(&str, &str); 2] = [
    (
        "reflector_optimizer_result.json",
        "reflector_optimizer_result.json",
    ),
    (
        "sensitivity_sweep_result.json",
        "sensitivity_sweep_result.json",
    ),
];

const OPTIONAL_EXPECTED: [&str; 6] = [
    "tally_summary.json",
    "provenance.json",
    FILE_TH_SUMMARY,
    FILE_DECAY_HEAT,
    FILE_MWT_BOUNDS,
    FILE_POWER_CONVERSION,
];

const FLAG_KEYS: [&str; 12] = [
    "accuracy_tier",
    "verified",
    "verified_reason",
    "unvalidated_loop_solver",
    "not_usable_for_final_margins",
    "usable_for_final_margins",
    "usable_for_final_margins_reason",
    "margin_usability_reasons",
    "validity_flags",
    "flags",
    "warnings",
    "fences",
];

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct PublishExportErrorBody {
    pub error: String,
    pub error_code: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub run_id: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub details: Option<Value>,
}

#[derive(Debug, Clone)]
pub enum PublishExportError {
    InvalidRequest(String),
    InvalidRunId(String),
    PathTraversal(String),
    InvalidPlotExtension(String),
    PdfDeferred,
    NotFound(String),
    Cancelled {
        run_id: String,
        status: String,
    },
    Failed {
        run_id: String,
        status: String,
    },
    Running {
        run_id: String,
        status: String,
    },
    Paused {
        run_id: String,
        status: String,
    },
    Incomplete {
        run_id: String,
        message: String,
        details: Value,
    },
    Io(String),
}

impl PublishExportError {
    pub fn error_code(&self) -> &'static str {
        match self {
            Self::InvalidRequest(_) => "invalid_request",
            Self::InvalidRunId(_) => "invalid_run_id",
            Self::PathTraversal(_) => "path_traversal",
            Self::InvalidPlotExtension(_) => "invalid_plot_extension",
            Self::PdfDeferred => "pdf_export_deferred",
            Self::NotFound(_) => "run_not_found",
            Self::Cancelled { .. } => "run_cancelled",
            Self::Failed { .. } => "run_failed",
            Self::Running { .. } => "run_running",
            Self::Paused { .. } => "run_paused",
            Self::Incomplete { .. } => "run_incomplete",
            Self::Io(_) => "io_failure",
        }
    }

    pub fn http_status(&self) -> u16 {
        match self {
            Self::InvalidRequest(_)
            | Self::InvalidRunId(_)
            | Self::PathTraversal(_)
            | Self::InvalidPlotExtension(_)
            | Self::PdfDeferred => 400,
            Self::NotFound(_) => 404,
            Self::Cancelled { .. }
            | Self::Failed { .. }
            | Self::Running { .. }
            | Self::Paused { .. }
            | Self::Incomplete { .. } => 409,
            Self::Io(_) => 500,
        }
    }

    pub fn message(&self) -> String {
        match self {
            Self::InvalidRequest(msg)
            | Self::InvalidRunId(msg)
            | Self::PathTraversal(msg)
            | Self::InvalidPlotExtension(msg)
            | Self::NotFound(msg)
            | Self::Io(msg) => msg.clone(),
            Self::PdfDeferred => {
                "PDF export is deferred to Later (Rev 5 Sections 0.1 and 3.6).".to_string()
            }
            Self::Cancelled { run_id, status }
            | Self::Failed { run_id, status }
            | Self::Running { run_id, status }
            | Self::Paused { run_id, status } => {
                format!("run {run_id} is {status} and cannot be published.")
            }
            Self::Incomplete { message, .. } => message.clone(),
        }
    }

    pub fn to_body(&self) -> PublishExportErrorBody {
        let mut body = PublishExportErrorBody {
            error: self.message(),
            error_code: self.error_code().to_string(),
            run_id: None,
            details: None,
        };
        match self {
            Self::NotFound(run_id) | Self::InvalidRunId(run_id) => {
                body.run_id = Some(run_id.clone());
            }
            Self::Cancelled { run_id, status }
            | Self::Failed { run_id, status }
            | Self::Running { run_id, status }
            | Self::Paused { run_id, status } => {
                body.run_id = Some(run_id.clone());
                body.details = Some(json!({ "status": status }));
            }
            Self::Incomplete {
                run_id, details, ..
            } => {
                body.run_id = Some(run_id.clone());
                body.details = Some(details.clone());
            }
            _ => {}
        }
        body
    }

    pub fn to_ipc_string(&self) -> String {
        serde_json::to_string(&self.to_body()).unwrap_or_else(|_| self.message())
    }
}

#[derive(Debug, Clone, Deserialize)]
pub struct PublishRequest {
    pub output_path: String,
    #[serde(default = "default_format")]
    pub format: String,
    #[serde(default)]
    pub plots: Vec<String>,
    #[serde(default)]
    pub run_id: Option<String>,
}

fn default_format() -> String {
    "directory".to_string()
}

#[derive(Debug, Clone, Serialize)]
pub struct PublishResult {
    pub run_id: String,
    pub status: String,
    pub schema_version: String,
    pub bundle_dir: String,
    pub manifest_path: String,
    pub file_count: usize,
    pub pdf_export: String,
    pub format: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub zip_path: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub zip_sha256: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub zip_bytes: Option<u64>,
}

pub fn validate_run_id(run_id: &str) -> Result<(), PublishExportError> {
    reject_traversal(run_id, "run_id")?;
    if !is_valid_run_id(run_id) {
        return Err(PublishExportError::InvalidRunId(run_id.to_string()));
    }
    Ok(())
}

pub fn reject_traversal(raw: &str, field: &str) -> Result<(), PublishExportError> {
    if raw.contains('\0') {
        return Err(PublishExportError::PathTraversal(format!(
            "{field} contains a NUL byte."
        )));
    }
    let normalized = raw.replace('\\', "/");
    if normalized.split('/').any(|part| part == "..")
        || Path::new(raw)
            .components()
            .any(|c| matches!(c, Component::ParentDir))
    {
        return Err(PublishExportError::PathTraversal(format!(
            "{field} rejects path traversal: {raw}"
        )));
    }
    Ok(())
}

fn first_existing(job_dir: &Path, names: &[&str]) -> Option<PathBuf> {
    names
        .iter()
        .map(|name| job_dir.join(name))
        .find(|path| path.is_file())
}

fn read_json(path: &Path) -> Result<Value, PublishExportError> {
    let raw = fs::read_to_string(path)
        .map_err(|e| PublishExportError::Io(format!("failed to read {}: {e}", path.display())))?;
    serde_json::from_str(&raw)
        .map_err(|e| PublishExportError::Io(format!("invalid JSON in {}: {e}", path.display())))
}

fn sha256_file(path: &Path) -> Result<String, PublishExportError> {
    let mut file = File::open(path)
        .map_err(|e| PublishExportError::Io(format!("failed to open {}: {e}", path.display())))?;
    let mut hasher = Sha256::new();
    let mut buf = [0u8; 8192];
    loop {
        let n = file.read(&mut buf).map_err(|e| {
            PublishExportError::Io(format!("failed to read {}: {e}", path.display()))
        })?;
        if n == 0 {
            break;
        }
        hasher.update(&buf[..n]);
    }
    Ok(hasher
        .finalize()
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect())
}

fn copy_file(source: &Path, dest: &Path) -> Result<(), PublishExportError> {
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent).map_err(|e| {
            PublishExportError::Io(format!("failed to create {}: {e}", parent.display()))
        })?;
    }
    fs::copy(source, dest).map_err(|e| {
        PublishExportError::Io(format!(
            "failed to copy {} to {}: {e}",
            source.display(),
            dest.display()
        ))
    })?;
    Ok(())
}

fn write_pretty_json(path: &Path, value: &Value) -> Result<(), PublishExportError> {
    let encoded = serde_json::to_string_pretty(value)
        .map_err(|e| PublishExportError::Io(format!("failed to encode JSON: {e}")))?;
    fs::write(path, encoded + "\n")
        .map_err(|e| PublishExportError::Io(format!("failed to write {}: {e}", path.display())))
}

fn host_status_label(status: Option<RunLifecycleState>) -> Option<String> {
    status.map(|s| match s {
        RunLifecycleState::Queued => "queued".to_string(),
        RunLifecycleState::Running => "running".to_string(),
        RunLifecycleState::Paused => "paused".to_string(),
        RunLifecycleState::Completed => "completed".to_string(),
        RunLifecycleState::Failed => "failed".to_string(),
        RunLifecycleState::Cancelled => "cancelled".to_string(),
    })
}

fn refuse_status(run_id: &str, status: &str) -> Result<(), PublishExportError> {
    match status {
        "cancelled" => Err(PublishExportError::Cancelled {
            run_id: run_id.to_string(),
            status: status.to_string(),
        }),
        "failed" | "interrupted" => Err(PublishExportError::Failed {
            run_id: run_id.to_string(),
            status: status.to_string(),
        }),
        "running" => Err(PublishExportError::Running {
            run_id: run_id.to_string(),
            status: status.to_string(),
        }),
        "paused" => Err(PublishExportError::Paused {
            run_id: run_id.to_string(),
            status: status.to_string(),
        }),
        "queued" => Err(PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!("run {run_id} is queued and cannot be published."),
            details: json!({ "status": status }),
        }),
        _ => Ok(()),
    }
}

fn load_summary(
    job_dir: &Path,
    run_id: &str,
) -> Result<Option<(PathBuf, Value)>, PublishExportError> {
    let Some(path) = first_existing(job_dir, &SUMMARY_SOURCES) else {
        return Ok(None);
    };
    let value = read_json(&path)?;
    if !value.is_object() {
        return Err(PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!("run {run_id} summary is not a JSON object."),
            details: json!({ "missing": "summary.json" }),
        });
    }
    Ok(Some((path, value)))
}

pub fn refuse_if_not_publishable(
    run_id: &str,
    job_dir: &Path,
    host_status: Option<RunLifecycleState>,
) -> Result<Value, PublishExportError> {
    let summary_pair = load_summary(job_dir, run_id)?;
    let summary_status = summary_pair
        .as_ref()
        .and_then(|(_, v)| v.get("status"))
        .and_then(|v| v.as_str())
        .map(|s| s.to_string());
    let provenance_state = job_dir.join("provenance.json");
    let provenance_status = if provenance_state.is_file() {
        read_json(&provenance_state).ok().and_then(|v| {
            v.get("execution_state")
                .and_then(|s| s.as_str())
                .map(|s| s.to_string())
        })
    } else {
        None
    };
    if let Some(status) = host_status_label(host_status) {
        refuse_status(run_id, &status)?;
    } else if let Some(status) = summary_status.as_deref() {
        refuse_status(run_id, status)?;
    } else if let Some(status) = provenance_status.as_deref() {
        refuse_status(run_id, status)?;
    }
    let Some((_, summary)) = summary_pair else {
        return Err(PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!("run {run_id} is missing required completed state or summary.json."),
            details: json!({ "missing": "summary.json" }),
        });
    };
    if summary.get("status").and_then(|v| v.as_str()) != Some("completed") {
        let status = summary
            .get("status")
            .and_then(|v| v.as_str())
            .unwrap_or("unknown");
        refuse_status(run_id, status)?;
        return Err(PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!(
                "run {run_id} summary status is {status:?}; publish requires completed."
            ),
            details: json!({ "status": status }),
        });
    }
    Ok(summary)
}

fn collect_flag_records(value: &Value, path: &str, out: &mut Vec<Value>) {
    match value {
        Value::Object(map) => {
            let mut fields = Map::new();
            for key in FLAG_KEYS {
                if let Some(item) = map.get(key) {
                    fields.insert(key.to_string(), item.clone());
                }
            }
            if let Some(Value::Object(verified)) = map.get("verified") {
                if let Some(reason) = verified.get("reason") {
                    fields
                        .entry("verified_reason".to_string())
                        .or_insert_with(|| reason.clone());
                }
            }
            if map.contains_key("out_of_validity_range") {
                fields.insert(
                    "out_of_validity_range".to_string(),
                    map.get("out_of_validity_range")
                        .cloned()
                        .unwrap_or(Value::Null),
                );
            }
            if !fields.is_empty() {
                out.push(json!({ "source_path": path, "fields": fields }));
            }
            let mut keys: Vec<&String> = map.keys().collect();
            keys.sort();
            for key in keys {
                let child_path = if path.is_empty() {
                    key.clone()
                } else {
                    format!("{path}.{key}")
                };
                collect_flag_records(&map[key], &child_path, out);
            }
        }
        Value::Array(items) => {
            for (index, child) in items.iter().enumerate() {
                collect_flag_records(child, &format!("{path}[{index}]"), out);
            }
        }
        _ => {}
    }
}

fn build_report(
    run_id: &str,
    artifacts: &Map<String, Value>,
    included_files: &[String],
    missing_optional: &[String],
) -> Value {
    let mut records = Vec::new();
    let mut names: Vec<&String> = artifacts.keys().collect();
    names.sort();
    for name in names {
        collect_flag_records(&artifacts[name], name, &mut records);
    }
    let summary = artifacts.get(SUMMARY_BUNDLE_NAME);
    let accuracy_tier = summary.and_then(|s| s.get("accuracy_tier")).cloned();
    let (verified, verified_reason) = match summary.and_then(|s| s.get("verified")) {
        Some(Value::Object(obj)) => (
            obj.get("value").cloned(),
            obj.get("reason")
                .cloned()
                .or_else(|| summary.and_then(|s| s.get("verified_reason")).cloned()),
        ),
        Some(Value::Bool(flag)) => (
            Some(Value::Bool(*flag)),
            summary.and_then(|s| s.get("verified_reason")).cloned(),
        ),
        _ => (
            None,
            summary.and_then(|s| s.get("verified_reason")).cloned(),
        ),
    };
    json!({
        "schema_version": PUBLISH_SCHEMA_VERSION,
        "run_id": run_id,
        "report_kind": "accuracy_provenance_report",
        "pdf_export": "deferred_later",
        "accuracy_tier": accuracy_tier,
        "verified": verified,
        "verified_reason": verified_reason,
        "included_files": included_files,
        "missing_optional_artifacts": missing_optional,
        "flag_records": records,
        "preservation_rule": "Validity flags, accuracy_tier, verified_reason, unvalidated_loop_solver, not_usable_for_final_margins, warnings, and fences are copied verbatim from the job-folder artifacts. Missing optional artifacts are omitted.",
    })
}

fn report_markdown(report: &Value) -> String {
    let mut lines = vec![
        "# Accuracy and provenance report".to_string(),
        String::new(),
        format!(
            "Run identifier: `{}`",
            report.get("run_id").and_then(|v| v.as_str()).unwrap_or("")
        ),
        format!(
            "Report schema version: `{}`",
            report
                .get("schema_version")
                .and_then(|v| v.as_str())
                .unwrap_or("")
        ),
        "PDF export: deferred to Later (Rev 5 Sections 0.1 and 3.6).".to_string(),
        String::new(),
        "## Summary fields".to_string(),
        String::new(),
        format!(
            "- accuracy_tier: `{}`",
            report.get("accuracy_tier").cloned().unwrap_or(Value::Null)
        ),
        format!(
            "- verified: `{}`",
            report.get("verified").cloned().unwrap_or(Value::Null)
        ),
        format!(
            "- verified_reason: `{}`",
            report
                .get("verified_reason")
                .cloned()
                .unwrap_or(Value::Null)
        ),
        String::new(),
        "## Included files".to_string(),
        String::new(),
    ];
    if let Some(files) = report.get("included_files").and_then(|v| v.as_array()) {
        for name in files {
            if let Some(text) = name.as_str() {
                lines.push(format!("- `{text}`"));
            }
        }
    }
    lines.push(String::new());
    lines.push("## Missing optional artifacts".to_string());
    lines.push(String::new());
    let missing = report
        .get("missing_optional_artifacts")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    if missing.is_empty() {
        lines.push("- none".to_string());
    } else {
        for name in missing {
            if let Some(text) = name.as_str() {
                lines.push(format!("- `{text}` (absent; not invented)"));
            }
        }
    }
    lines.push(String::new());
    lines.push("## Verbatim validity flags, warnings, and fences".to_string());
    lines.push(String::new());
    let records = report
        .get("flag_records")
        .and_then(|v| v.as_array())
        .cloned()
        .unwrap_or_default();
    if records.is_empty() {
        lines.push(
            "No accuracy or validity fields were present in the exported artifacts.".to_string(),
        );
    }
    for record in records {
        let source = record
            .get("source_path")
            .and_then(|v| v.as_str())
            .unwrap_or("");
        lines.push(format!("### `{source}`"));
        lines.push(String::new());
        lines.push("```json".to_string());
        let fields = record.get("fields").cloned().unwrap_or(Value::Null);
        lines.push(serde_json::to_string_pretty(&fields).unwrap_or_else(|_| "{}".to_string()));
        lines.push("```".to_string());
        lines.push(String::new());
    }
    lines.push("## Preservation rule".to_string());
    lines.push(String::new());
    lines.push(
        report
            .get("preservation_rule")
            .and_then(|v| v.as_str())
            .unwrap_or("")
            .to_string(),
    );
    lines.push(String::new());
    lines.join("\n")
}

fn collect_job_plots(job_dir: &Path) -> Result<Vec<PathBuf>, PublishExportError> {
    let mut found = Vec::new();
    let mut push_matching = |dir: &Path| -> Result<(), PublishExportError> {
        if !dir.is_dir() {
            return Ok(());
        }
        let entries = fs::read_dir(dir).map_err(|e| {
            PublishExportError::Io(format!("failed to list {}: {e}", dir.display()))
        })?;
        for entry in entries {
            let entry = entry.map_err(|e| {
                PublishExportError::Io(format!("failed to read directory entry: {e}"))
            })?;
            let path = entry.path();
            if !path.is_file() {
                continue;
            }
            let ext = path
                .extension()
                .and_then(|e| e.to_str())
                .unwrap_or("")
                .to_ascii_lowercase();
            if ext == "png" || ext == "svg" {
                found.push(path);
            }
        }
        Ok(())
    };
    push_matching(job_dir)?;
    push_matching(&job_dir.join("plots"))?;
    found.sort();
    Ok(found)
}

fn validate_plot_path(path: &Path) -> Result<(), PublishExportError> {
    reject_traversal(&path.to_string_lossy(), "plot_path")?;
    let ext = path
        .extension()
        .and_then(|e| e.to_str())
        .unwrap_or("")
        .to_ascii_lowercase();
    if ext != "png" && ext != "svg" {
        return Err(PublishExportError::InvalidPlotExtension(format!(
            "plot files must use .png or .svg extensions: {}",
            path.display()
        )));
    }
    Ok(())
}

fn list_bundle_files(bundle_dir: &Path) -> Result<Vec<PathBuf>, PublishExportError> {
    let mut files = Vec::new();
    fn walk(dir: &Path, files: &mut Vec<PathBuf>) -> Result<(), PublishExportError> {
        let entries = fs::read_dir(dir).map_err(|e| {
            PublishExportError::Io(format!("failed to list {}: {e}", dir.display()))
        })?;
        for entry in entries {
            let entry = entry.map_err(|e| {
                PublishExportError::Io(format!("failed to read directory entry: {e}"))
            })?;
            let path = entry.path();
            if path.is_dir() {
                walk(&path, files)?;
            } else if path.is_file() {
                files.push(path);
            }
        }
        Ok(())
    }
    walk(bundle_dir, &mut files)?;
    files.sort();
    Ok(files)
}

fn crc32(data: &[u8]) -> u32 {
    let mut crc = 0xFFFF_FFFFu32;
    for byte in data {
        crc ^= u32::from(*byte);
        for _ in 0..8 {
            let mask = (!(crc & 1)).wrapping_add(1);
            crc = (crc >> 1) ^ (0xEDB8_8320 & mask);
        }
    }
    !crc
}

fn write_store_zip(bundle_dir: &Path, zip_path: &Path) -> Result<(), PublishExportError> {
    if let Some(parent) = zip_path.parent() {
        fs::create_dir_all(parent).map_err(|e| {
            PublishExportError::Io(format!("failed to create {}: {e}", parent.display()))
        })?;
    }
    let files = list_bundle_files(bundle_dir)?;
    let mut out = File::create(zip_path).map_err(|e| {
        PublishExportError::Io(format!("failed to create {}: {e}", zip_path.display()))
    })?;
    let mut central = Vec::new();
    let mut offset = 0u32;
    let mut count = 0u16;
    for path in files {
        let relative = path
            .strip_prefix(bundle_dir)
            .map_err(|e| PublishExportError::Io(format!("zip path error: {e}")))?
            .to_string_lossy()
            .replace('\\', "/");
        let data = fs::read(&path).map_err(|e| {
            PublishExportError::Io(format!("failed to read {}: {e}", path.display()))
        })?;
        let crc = crc32(&data);
        let name_bytes = relative.as_bytes();
        let name_len = name_bytes.len() as u16;
        let size = data.len() as u32;
        let mut local = Vec::new();
        local.extend_from_slice(&0x0403_4b50u32.to_le_bytes());
        local.extend_from_slice(&20u16.to_le_bytes());
        local.extend_from_slice(&0u16.to_le_bytes());
        local.extend_from_slice(&0u16.to_le_bytes());
        local.extend_from_slice(&0u16.to_le_bytes());
        local.extend_from_slice(&0x0021u16.to_le_bytes());
        local.extend_from_slice(&crc.to_le_bytes());
        local.extend_from_slice(&size.to_le_bytes());
        local.extend_from_slice(&size.to_le_bytes());
        local.extend_from_slice(&name_len.to_le_bytes());
        local.extend_from_slice(&0u16.to_le_bytes());
        local.extend_from_slice(name_bytes);
        out.write_all(&local)
            .and_then(|_| out.write_all(&data))
            .map_err(|e| PublishExportError::Io(format!("failed to write zip: {e}")))?;

        let mut dirent = Vec::new();
        dirent.extend_from_slice(&0x0201_4b50u32.to_le_bytes());
        dirent.extend_from_slice(&20u16.to_le_bytes());
        dirent.extend_from_slice(&20u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0x0021u16.to_le_bytes());
        dirent.extend_from_slice(&crc.to_le_bytes());
        dirent.extend_from_slice(&size.to_le_bytes());
        dirent.extend_from_slice(&size.to_le_bytes());
        dirent.extend_from_slice(&name_len.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u16.to_le_bytes());
        dirent.extend_from_slice(&0u32.to_le_bytes());
        dirent.extend_from_slice(&offset.to_le_bytes());
        dirent.extend_from_slice(name_bytes);
        central.extend_from_slice(&dirent);
        offset = offset
            .checked_add(local.len() as u32 + size)
            .ok_or_else(|| PublishExportError::Io("zip offset overflow".to_string()))?;
        count = count
            .checked_add(1)
            .ok_or_else(|| PublishExportError::Io("zip entry count overflow".to_string()))?;
    }
    let cd_offset = offset;
    out.write_all(&central)
        .map_err(|e| PublishExportError::Io(format!("failed to write zip directory: {e}")))?;
    let mut eocd = Vec::new();
    eocd.extend_from_slice(&0x0605_4b50u32.to_le_bytes());
    eocd.extend_from_slice(&0u16.to_le_bytes());
    eocd.extend_from_slice(&0u16.to_le_bytes());
    eocd.extend_from_slice(&count.to_le_bytes());
    eocd.extend_from_slice(&count.to_le_bytes());
    eocd.extend_from_slice(&(central.len() as u32).to_le_bytes());
    eocd.extend_from_slice(&cd_offset.to_le_bytes());
    eocd.extend_from_slice(&0u16.to_le_bytes());
    out.write_all(&eocd)
        .map_err(|e| PublishExportError::Io(format!("failed to write zip end record: {e}")))?;
    Ok(())
}

fn resolve_output_paths(
    output_path: &Path,
    archive_format: &str,
) -> Result<(PathBuf, Option<PathBuf>), PublishExportError> {
    match archive_format {
        "directory" => Ok((output_path.to_path_buf(), None)),
        "zip" => {
            let zip_path = if output_path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| e.eq_ignore_ascii_case("zip"))
                .unwrap_or(false)
            {
                output_path.to_path_buf()
            } else {
                output_path.with_extension("zip")
            };
            let bundle_dir = if output_path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| e.eq_ignore_ascii_case("zip"))
                .unwrap_or(false)
            {
                output_path.with_extension("")
            } else {
                output_path.to_path_buf()
            };
            Ok((bundle_dir, Some(zip_path)))
        }
        "both" => {
            let zip_path = if output_path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| e.eq_ignore_ascii_case("zip"))
                .unwrap_or(false)
            {
                output_path.to_path_buf()
            } else {
                PathBuf::from(format!("{}.zip", output_path.display()))
            };
            let bundle_dir = if output_path
                .extension()
                .and_then(|e| e.to_str())
                .map(|e| e.eq_ignore_ascii_case("zip"))
                .unwrap_or(false)
            {
                output_path.with_extension("")
            } else {
                output_path.to_path_buf()
            };
            Ok((bundle_dir, Some(zip_path)))
        }
        "pdf" => Err(PublishExportError::PdfDeferred),
        other => Err(PublishExportError::InvalidRequest(format!(
            "format must be directory, zip, or both, got {other}"
        ))),
    }
}

pub fn export_publish_bundle(
    job_dir: &Path,
    request: &PublishRequest,
    run_id: &str,
    host_status: Option<RunLifecycleState>,
) -> Result<PublishResult, PublishExportError> {
    validate_run_id(run_id)?;
    reject_traversal(&request.output_path, "output_path")?;
    if request.output_path.trim().is_empty() {
        return Err(PublishExportError::InvalidRequest(
            "output_path must be a non-empty path.".to_string(),
        ));
    }
    if !job_dir.is_dir() {
        return Err(PublishExportError::NotFound(run_id.to_string()));
    }
    let summary = refuse_if_not_publishable(run_id, job_dir, host_status)?;
    let design_path =
        first_existing(job_dir, &DESIGN_SOURCES).ok_or_else(|| PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!("run {run_id} is missing required design JSON."),
            details: json!({ "missing": "design.json" }),
        })?;
    let design = read_json(&design_path)?;
    if design
        .get("schema_version")
        .and_then(|v| v.as_str())
        .is_none()
    {
        return Err(PublishExportError::Incomplete {
            run_id: run_id.to_string(),
            message: format!("run {run_id} design JSON is missing schema_version."),
            details: json!({ "missing": "schema_version" }),
        });
    }
    let (bundle_dir, zip_path) =
        resolve_output_paths(Path::new(&request.output_path), &request.format)?;
    if bundle_dir.exists() {
        if bundle_dir.is_file() {
            return Err(PublishExportError::InvalidRequest(format!(
                "output_path exists as a file: {}",
                bundle_dir.display()
            )));
        }
        fs::remove_dir_all(&bundle_dir).map_err(|e| {
            PublishExportError::Io(format!(
                "failed to replace existing bundle {}: {e}",
                bundle_dir.display()
            ))
        })?;
    }
    fs::create_dir_all(&bundle_dir).map_err(|e| {
        PublishExportError::Io(format!(
            "failed to create bundle directory {}: {e}",
            bundle_dir.display()
        ))
    })?;

    copy_file(&design_path, &bundle_dir.join(DESIGN_BUNDLE_NAME))?;
    let summary_path = first_existing(job_dir, &SUMMARY_SOURCES).expect("summary checked");
    copy_file(&summary_path, &bundle_dir.join(SUMMARY_BUNDLE_NAME))?;

    let mut copied = vec![
        DESIGN_BUNDLE_NAME.to_string(),
        SUMMARY_BUNDLE_NAME.to_string(),
    ];
    let mut artifacts = Map::new();
    artifacts.insert(DESIGN_BUNDLE_NAME.to_string(), design);
    artifacts.insert(SUMMARY_BUNDLE_NAME.to_string(), summary);
    let mut written = std::collections::BTreeSet::new();

    let copy_optional = |source_name: &str,
                         dest_name: &str,
                         copied: &mut Vec<String>,
                         artifacts: &mut Map<String, Value>,
                         written: &mut std::collections::BTreeSet<String>|
     -> Result<(), PublishExportError> {
        let source = job_dir.join(source_name);
        if !source.is_file() || written.contains(dest_name) {
            return Ok(());
        }
        copy_file(&source, &bundle_dir.join(dest_name))?;
        copied.push(dest_name.to_string());
        written.insert(dest_name.to_string());
        if dest_name.ends_with(".json") {
            artifacts.insert(
                dest_name.to_string(),
                read_json(&bundle_dir.join(dest_name))?,
            );
        }
        Ok(())
    };

    for (source_name, dest_name) in OPTIONAL_COPY {
        copy_optional(
            source_name,
            dest_name,
            &mut copied,
            &mut artifacts,
            &mut written,
        )?;
    }
    for (source_name, dest_name) in OPTIONAL_COPY_TAIL {
        copy_optional(
            source_name,
            dest_name,
            &mut copied,
            &mut artifacts,
            &mut written,
        )?;
    }

    let mut missing_optional = Vec::new();
    for expected in OPTIONAL_EXPECTED {
        let alias_present = (expected == FILE_DECAY_HEAT
            && written.contains("decay_heat_summary.json"))
            || (expected == FILE_MWT_BOUNDS && written.contains("mwt_bounds.json"));
        if !written.contains(expected) && !alias_present {
            missing_optional.push(expected.to_string());
        }
    }

    let plot_sources = if request.plots.is_empty() {
        collect_job_plots(job_dir)?
    } else {
        request
            .plots
            .iter()
            .map(|raw| {
                let path = PathBuf::from(raw);
                if path.is_absolute() {
                    path
                } else {
                    job_dir.join(path)
                }
            })
            .collect()
    };
    let mut used_names = std::collections::BTreeSet::new();
    for plot in plot_sources {
        validate_plot_path(&plot)?;
        if !plot.is_file() {
            return Err(PublishExportError::InvalidRequest(format!(
                "plot file not found: {}",
                plot.display()
            )));
        }
        let mut dest_name = plot
            .file_name()
            .and_then(|n| n.to_str())
            .ok_or_else(|| {
                PublishExportError::PathTraversal("plot file name is invalid".to_string())
            })?
            .to_string();
        reject_traversal(&dest_name, "plot_path")?;
        if used_names.contains(&dest_name) {
            dest_name = format!(
                "{}_{}{}",
                plot.file_stem().and_then(|s| s.to_str()).unwrap_or("plot"),
                used_names.len(),
                plot.extension()
                    .and_then(|e| e.to_str())
                    .map(|e| format!(".{e}"))
                    .unwrap_or_default()
            );
        }
        used_names.insert(dest_name.clone());
        copy_file(&plot, &bundle_dir.join("plots").join(&dest_name))?;
        copied.push(format!("plots/{dest_name}"));
    }

    copied.sort();
    let report = build_report(run_id, &artifacts, &copied, &missing_optional);
    write_pretty_json(&bundle_dir.join(REPORT_JSON_NAME), &report)?;
    fs::write(bundle_dir.join(REPORT_MD_NAME), report_markdown(&report))
        .map_err(|e| PublishExportError::Io(format!("failed to write markdown report: {e}")))?;

    let mut files = Vec::new();
    for path in list_bundle_files(&bundle_dir)? {
        let relative = path
            .strip_prefix(&bundle_dir)
            .map_err(|e| PublishExportError::Io(format!("manifest path error: {e}")))?
            .to_string_lossy()
            .replace('\\', "/");
        if relative == MANIFEST_NAME {
            continue;
        }
        files.push(json!({
            "path": relative,
            "sha256": sha256_file(&path)?,
            "bytes": fs::metadata(&path).map(|m| m.len()).unwrap_or(0),
        }));
    }
    files.sort_by(|a, b| {
        a.get("path")
            .and_then(|v| v.as_str())
            .cmp(&b.get("path").and_then(|v| v.as_str()))
    });
    let manifest = json!({
        "schema_version": PUBLISH_SCHEMA_VERSION,
        "bundle_kind": "publish_bundle",
        "run_id": run_id,
        "pdf_export": "deferred_later",
        "files": files,
    });
    write_pretty_json(&bundle_dir.join(MANIFEST_NAME), &manifest)?;

    let mut result = PublishResult {
        run_id: run_id.to_string(),
        status: "completed".to_string(),
        schema_version: PUBLISH_SCHEMA_VERSION.to_string(),
        bundle_dir: bundle_dir.to_string_lossy().to_string(),
        manifest_path: bundle_dir.join(MANIFEST_NAME).to_string_lossy().to_string(),
        file_count: files.len() + 1,
        pdf_export: "deferred_later".to_string(),
        format: request.format.clone(),
        zip_path: None,
        zip_sha256: None,
        zip_bytes: None,
    };
    if let Some(zip_path) = zip_path {
        write_store_zip(&bundle_dir, &zip_path)?;
        result.zip_sha256 = Some(sha256_file(&zip_path)?);
        result.zip_bytes = Some(fs::metadata(&zip_path).map(|m| m.len()).unwrap_or(0));
        result.zip_path = Some(zip_path.to_string_lossy().to_string());
    }
    Ok(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::fs;

    fn temp_dir(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "reactor-sim-v2-export-{}-{}",
            tag,
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    fn write_json(path: &Path, value: &Value) {
        fs::write(path, serde_json::to_string_pretty(value).unwrap()).unwrap();
    }

    fn completed_job(dir: &Path) {
        write_json(
            &dir.join("input_design.json"),
            &json!({
                "schema_version": "1.0.0",
                "design_id": "core-a",
                "name": "core-a",
                "units": "nuclear-si"
            }),
        );
        write_json(
            &dir.join("result_summary.json"),
            &json!({
                "schema_version": "1.0.0",
                "run_id": "runok",
                "status": "completed",
                "accuracy_tier": "screening",
                "verified": {"value": false, "reason": "screening tier"},
                "unvalidated_loop_solver": true,
                "not_usable_for_final_margins": true,
                "validity_flags": [{"flag": "out_of_validity_range", "variable": "Re"}],
                "warnings": ["unconverged tally"],
                "fences": ["do_not_use_for_final_margins"]
            }),
        );
        write_json(
            &dir.join("tally_summary.json"),
            &json!({"schema_version": "1.0.0", "run_id": "runok", "accuracy_tier": "screening"}),
        );
        write_json(
            &dir.join("th_summary.json"),
            &json!({
                "accuracy_tier": "screening",
                "unvalidated_loop_solver": true,
                "usable_for_final_margins": false
            }),
        );
    }

    #[test]
    fn completed_run_writes_manifest_and_verbatim_flags() {
        let root = temp_dir("ok");
        let job = root.join("job");
        fs::create_dir_all(&job).unwrap();
        completed_job(&job);
        let out = root.join("bundle");
        let result = export_publish_bundle(
            &job,
            &PublishRequest {
                output_path: out.to_string_lossy().to_string(),
                format: "both".to_string(),
                plots: Vec::new(),
                run_id: None,
            },
            "runok",
            Some(RunLifecycleState::Completed),
        )
        .unwrap();
        assert!(out.join("design.json").is_file());
        assert!(out.join("summary.json").is_file());
        assert!(out.join("manifest.json").is_file());
        assert!(result.zip_path.is_some());
        let report: Value =
            serde_json::from_str(&fs::read_to_string(out.join(REPORT_JSON_NAME)).unwrap()).unwrap();
        let encoded = report.to_string();
        assert!(encoded.contains("unvalidated_loop_solver"));
        assert!(encoded.contains("not_usable_for_final_margins"));
        assert!(encoded.contains("out_of_validity_range"));
        let md = fs::read_to_string(out.join(REPORT_MD_NAME)).unwrap();
        assert!(md.contains("unvalidated_loop_solver"));
        assert!(md.contains("not_usable_for_final_margins"));
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn cancelled_run_is_refused() {
        let root = temp_dir("cancel");
        let job = root.join("job");
        fs::create_dir_all(&job).unwrap();
        completed_job(&job);
        let err = export_publish_bundle(
            &job,
            &PublishRequest {
                output_path: root.join("bundle").to_string_lossy().to_string(),
                format: "directory".to_string(),
                plots: Vec::new(),
                run_id: None,
            },
            "runok",
            Some(RunLifecycleState::Cancelled),
        )
        .unwrap_err();
        assert_eq!(err.error_code(), "run_cancelled");
        assert_eq!(err.http_status(), 409);
        let _ = fs::remove_dir_all(root);
    }

    #[test]
    fn path_traversal_is_rejected() {
        assert!(validate_run_id("../escape").is_err());
        assert!(reject_traversal("../out", "output_path").is_err());
        assert!(reject_traversal("plots/../../x.png", "plot_path").is_err());
    }
}
