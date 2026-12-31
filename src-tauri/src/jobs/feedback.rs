//! Live run feedback for M3-T23 and M4-T19: progress, result and plot-data payloads.
//!
//! Progress is derived strictly from the structured records in
//! <job_dir>/events.jsonl (never from worker.log or raw solver stdout).
//! Result payloads read result_summary.json, tally_summary.json and provenance.json,
//! then attach M4 job-folder artifacts (th_summary, decay heat, MWt bounds,
//! power conversion) when those files or nested result_summary objects exist.
//! Plot-data payloads expose the M3 plot series and the M4 temperature-profile,
//! safety-margin, decay-heat and coupling-history series.
//! Cancelled runs never return result or plot payloads.

use chrono::{DateTime, FixedOffset};
use serde::Serialize;
use serde_json::{json, Map, Value};
use std::path::{Path, PathBuf};

use crate::jobs::events::{parse_event_line, EventType, WorkerEvent};
use crate::lifecycle::RunLifecycleState;

pub const PROGRESS_SOURCE: &str = "events.jsonl";
pub const EXPORT_FORMATS: [&str; 2] = ["svg", "png"];

pub const PLOT_KEFF_BY_BATCH: &str = "keff_by_batch";
pub const PLOT_SHANNON_ENTROPY_BY_BATCH: &str = "shannon_entropy_by_batch";
pub const PLOT_POWER_PROFILES: &str = "power_profiles";
pub const PLOT_FLUX_SPECTRUM: &str = "flux_spectrum";
pub const PLOT_CONTROL_WORTH_CURVES: &str = "control_worth_curves";
pub const PLOT_TEMPERATURE_PROFILES: &str = "temperature_profiles";
pub const PLOT_SAFETY_MARGINS: &str = "safety_margins";
pub const PLOT_DECAY_HEAT_CURVES: &str = "decay_heat_curves";
pub const PLOT_COUPLING_ITERATION_HISTORY: &str = "coupling_iteration_history";

pub const PLOT_IDS: [&str; 9] = [
    PLOT_KEFF_BY_BATCH,
    PLOT_SHANNON_ENTROPY_BY_BATCH,
    PLOT_POWER_PROFILES,
    PLOT_FLUX_SPECTRUM,
    PLOT_CONTROL_WORTH_CURVES,
    PLOT_TEMPERATURE_PROFILES,
    PLOT_SAFETY_MARGINS,
    PLOT_DECAY_HEAT_CURVES,
    PLOT_COUPLING_ITERATION_HISTORY,
];

/// Result and plot files that a cancellation must remove (partial or stale outputs).
pub const CANCELLABLE_OUTPUT_FILES: [&str; 24] = [
    "result_summary.json",
    "tally_summary.json",
    "entropy_plot_data.json",
    "coupling_iteration_history.json",
    "control_sweep_result.json",
    "control_worth_curves_plot_data.json",
    "control_worth_curves.svg",
    "control_worth_curves.png",
    "coefficients_result.json",
    "two_library_sensitivity_result.json",
    "shielding_dose_result.json",
    "shielding_heatmap_data.json",
    "criticality_search_result.json",
    "criticality_search_pass_record.json",
    "moderation_optimizer_result.json",
    "reflector_optimizer_result.json",
    "sensitivity_sweep_result.json",
    "th_summary.json",
    "th_plot_data.json",
    "decay_heat_result.json",
    "decay_heat_plot_data.json",
    "mwt_bounds_result.json",
    "power_conversion_result.json",
    "power_conversion_plot_data.json",
];

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum FeedbackError {
    NotFound(String),
    Cancelled(String),
    NotReady(String),
    InvalidRequest(String),
    ReadFailure(String),
}

impl FeedbackError {
    pub fn code(&self) -> &'static str {
        match self {
            Self::NotFound(_) => "run_not_found",
            Self::Cancelled(_) => "run_cancelled",
            Self::NotReady(_) => "result_not_ready",
            Self::InvalidRequest(_) => "invalid_request",
            Self::ReadFailure(_) => "read_failure",
        }
    }

    pub fn message(&self) -> &str {
        match self {
            Self::NotFound(m)
            | Self::Cancelled(m)
            | Self::NotReady(m)
            | Self::InvalidRequest(m)
            | Self::ReadFailure(m) => m,
        }
    }

    /// HTTP status used by the localhost API: 404 not found, 410 cancelled
    /// (results discarded), 409 not ready, 400 invalid request, 500 read failure.
    pub fn http_status(&self) -> u16 {
        match self {
            Self::NotFound(_) => 404,
            Self::Cancelled(_) => 410,
            Self::NotReady(_) => 409,
            Self::InvalidRequest(_) => 400,
            Self::ReadFailure(_) => 500,
        }
    }

    pub fn to_json(&self, run_id: &str) -> Value {
        let mut obj = Map::new();
        obj.insert("error".to_string(), Value::from(self.message()));
        obj.insert("error_code".to_string(), Value::from(self.code()));
        obj.insert("run_id".to_string(), Value::from(run_id));
        if matches!(self, Self::Cancelled(_)) {
            obj.insert("status".to_string(), Value::from("cancelled"));
            obj.insert("results_discarded".to_string(), Value::from(true));
        }
        Value::Object(obj)
    }

    /// IPC commands return strings; the structured error is encoded as JSON text.
    pub fn to_ipc_string(&self, run_id: &str) -> String {
        self.to_json(run_id).to_string()
    }
}

pub fn is_valid_run_id(run_id: &str) -> bool {
    !run_id.trim().is_empty()
        && run_id
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

/// A run located either in the in-memory run table or as an on-disk job folder
/// (for example a parent multi-run folder written by the serial job queue).
#[derive(Debug, Clone)]
pub struct LocatedRun {
    pub run_id: String,
    pub job_dir: PathBuf,
    pub status: Option<RunLifecycleState>,
}

pub fn locate_on_disk(jobs_root: &Path, run_id: &str) -> Result<LocatedRun, FeedbackError> {
    if !is_valid_run_id(run_id) {
        return Err(FeedbackError::InvalidRequest(format!(
            "invalid run_id: {}",
            run_id
        )));
    }
    let job_dir = jobs_root.join(run_id);
    if !job_dir.is_dir() {
        return Err(FeedbackError::NotFound(format!(
            "run not found: {}",
            run_id
        )));
    }
    Ok(LocatedRun {
        run_id: run_id.to_string(),
        job_dir,
        status: None,
    })
}

pub(crate) fn read_json_if_exists(path: &Path) -> Result<Option<Value>, FeedbackError> {
    if !path.exists() {
        return Ok(None);
    }
    let raw = std::fs::read_to_string(path).map_err(|e| {
        FeedbackError::ReadFailure(format!("failed to read {}: {}", path.display(), e))
    })?;
    let value: Value = serde_json::from_str(&raw).map_err(|e| {
        FeedbackError::ReadFailure(format!("invalid JSON in {}: {}", path.display(), e))
    })?;
    Ok(Some(value))
}

/// Strictly parse events.jsonl. A trailing line without its newline is treated as a
/// record still being written and is skipped until complete.
pub fn read_events_strict(events_path: &Path) -> Result<Vec<WorkerEvent>, FeedbackError> {
    if !events_path.exists() {
        return Ok(Vec::new());
    }
    let content = std::fs::read_to_string(events_path).map_err(|e| {
        FeedbackError::ReadFailure(format!("failed to read {}: {}", events_path.display(), e))
    })?;
    let complete = content.ends_with('\n');
    let mut lines: Vec<&str> = content.lines().collect();
    if !complete && !lines.is_empty() {
        lines.pop();
    }
    let mut events = Vec::new();
    for (idx, line) in lines.iter().enumerate() {
        let trimmed = line.trim();
        if trimmed.is_empty() {
            continue;
        }
        let ev = parse_event_line(trimmed).map_err(|e| {
            FeedbackError::ReadFailure(format!("events.jsonl line {}: {}", idx + 1, e))
        })?;
        events.push(ev);
    }
    Ok(events)
}

fn payload_str<'a>(ev: &'a WorkerEvent, key: &str) -> Option<&'a str> {
    ev.payload.get(key).and_then(|v| v.as_str())
}

fn payload_f64(ev: &WorkerEvent, key: &str) -> Option<f64> {
    ev.payload.get(key).and_then(|v| v.as_f64())
}

fn payload_u64(ev: &WorkerEvent, key: &str) -> Option<u64> {
    ev.payload.get(key).and_then(|v| v.as_u64())
}

fn parse_ts(ts: &str) -> Option<DateTime<FixedOffset>> {
    DateTime::parse_from_rfc3339(ts).ok()
}

/// True when the run was cancelled: host status cancelled, provenance execution_state
/// cancelled, or a structured cancellation record in events.jsonl.
pub fn detect_cancelled(run: &LocatedRun, events: &[WorkerEvent]) -> bool {
    if run.status == Some(RunLifecycleState::Cancelled) {
        return true;
    }
    if let Ok(Some(prov)) = read_json_if_exists(&run.job_dir.join("provenance.json")) {
        if prov.get("execution_state").and_then(|v| v.as_str()) == Some("cancelled") {
            return true;
        }
    }
    events.iter().any(|ev| {
        ev.stage == "cancelled"
            && payload_str(ev, "reason")
                .map(|r| r.starts_with("cancelled"))
                .unwrap_or(false)
    })
}

pub(crate) fn cancelled_error(run_id: &str, what: &str) -> FeedbackError {
    FeedbackError::Cancelled(format!(
        "run {} was cancelled; partial {} were discarded and are not returned",
        run_id, what
    ))
}

#[derive(Debug, Clone, Serialize)]
pub struct KeffReading {
    pub value: f64,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub std_dev: Option<f64>,
    pub kind: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub estimator: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub batch: Option<u64>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ProgressMessage {
    pub ts_utc: String,
    pub stage: String,
    pub message: Value,
}

#[derive(Debug, Clone, Serialize)]
pub struct RunProgress {
    pub run_id: String,
    pub status: String,
    pub source: String,
    pub event_count: usize,
    pub cancelled: bool,
    pub results_discarded: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub current_stage: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub progress_pct: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub elapsed_s: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub eta_s: Option<f64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub current_batch: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub total_batches: Option<u64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub current_k_eff: Option<KeffReading>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub hardware_usage: Option<Value>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub queue_position: Option<u64>,
    pub warnings: Vec<ProgressMessage>,
    pub errors: Vec<ProgressMessage>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub first_event_ts_utc: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub last_event_ts_utc: Option<String>,
}

pub(crate) fn status_label(status: Option<RunLifecycleState>) -> Option<String> {
    status
        .and_then(|s| serde_json::to_value(s).ok())
        .and_then(|v| v.as_str().map(|s| s.to_string()))
}

pub(crate) fn infer_status_from_events(events: &[WorkerEvent], cancelled: bool) -> String {
    if cancelled {
        return "cancelled".to_string();
    }
    for ev in events.iter().rev() {
        match ev.event_type {
            EventType::Error => return "failed".to_string(),
            EventType::Complete => return "completed".to_string(),
            EventType::Checkpoint
                if ev.payload.get("paused").and_then(|v| v.as_bool()) == Some(true) =>
            {
                return "paused".to_string()
            }
            _ => {}
        }
    }
    if events.is_empty() {
        "queued".to_string()
    } else {
        "running".to_string()
    }
}

const HARDWARE_KEYS: [&str; 9] = [
    "hardware_usage",
    "cpu_percent",
    "cpu_usage_percent",
    "memory_rss_mb",
    "ram_used_mb",
    "memory_percent",
    "gpu_percent",
    "gpu_memory_mb",
    "threads",
];

fn hardware_from_payload(payload: &Value) -> Option<Value> {
    if let Some(h) = payload.get("hardware_usage") {
        if h.is_object() {
            return Some(h.clone());
        }
    }
    let mut out = Map::new();
    for key in HARDWARE_KEYS.iter().skip(1) {
        if let Some(v) = payload.get(*key) {
            if v.is_number() {
                out.insert((*key).to_string(), v.clone());
            }
        }
    }
    if out.is_empty() {
        None
    } else {
        Some(Value::Object(out))
    }
}

/// Build the live progress snapshot from events.jsonl only.
pub fn build_progress(
    run: &LocatedRun,
    queued_position: Option<u64>,
) -> Result<RunProgress, FeedbackError> {
    let events = read_events_strict(&run.job_dir.join("events.jsonl"))?;
    let cancelled = detect_cancelled(run, &events);

    let mut current_stage = None;
    let mut progress_pct = None;
    let mut elapsed_reported = None;
    let mut eta_reported = None;
    let mut current_batch = None;
    let mut total_batches = None;
    let mut current_k_eff: Option<KeffReading> = None;
    let mut hardware_usage = None;
    let mut queue_from_events = None;
    let mut warnings = Vec::new();
    let mut errors = Vec::new();

    for ev in &events {
        if !ev.stage.is_empty() {
            current_stage = Some(ev.stage.clone());
        }
        progress_pct = Some(ev.progress_pct);
        if let Some(e) = payload_f64(ev, "elapsed_s") {
            elapsed_reported = Some(e);
        }
        if let Some(e) = payload_f64(ev, "eta_s") {
            eta_reported = Some(e);
        }
        if let Some(b) = payload_u64(ev, "batch").or_else(|| payload_u64(ev, "last_batch")) {
            current_batch = Some(b);
        } else if let Some(b) = payload_u64(ev, "completed_batches") {
            current_batch = Some(b);
        }
        if let Some(t) =
            payload_u64(ev, "total_batches").or_else(|| payload_u64(ev, "target_batches"))
        {
            total_batches = Some(t);
        }
        if ev.event_type == EventType::BatchUpdate {
            if let Some(mean) = payload_f64(ev, "keff_mean") {
                current_k_eff = Some(KeffReading {
                    value: mean,
                    std_dev: payload_f64(ev, "keff_std_dev"),
                    kind: "cumulative_mean".to_string(),
                    estimator: payload_str(ev, "keff_estimator").map(|s| s.to_string()),
                    batch: payload_u64(ev, "batch"),
                });
            } else if let Some(k) = payload_f64(ev, "k_generation") {
                current_k_eff = Some(KeffReading {
                    value: k,
                    std_dev: None,
                    kind: "generation".to_string(),
                    estimator: payload_str(ev, "keff_estimator")
                        .or_else(|| payload_str(ev, "k_generation_estimator"))
                        .map(|s| s.to_string()),
                    batch: payload_u64(ev, "batch"),
                });
            }
        }
        if ev.event_type == EventType::Complete {
            if let Some(mean) = payload_f64(ev, "keff_mean") {
                current_k_eff = Some(KeffReading {
                    value: mean,
                    std_dev: payload_f64(ev, "keff_std_dev"),
                    kind: "final_mean".to_string(),
                    estimator: payload_str(ev, "keff_estimator").map(|s| s.to_string()),
                    batch: payload_u64(ev, "completed_batches"),
                });
            }
        }
        if let Some(h) = hardware_from_payload(&ev.payload) {
            hardware_usage = Some(h);
        }
        if let Some(q) = payload_u64(ev, "queue_position") {
            queue_from_events = Some(q);
        }
        if ev.event_type == EventType::Warning {
            warnings.push(ProgressMessage {
                ts_utc: ev.ts_utc.clone(),
                stage: ev.stage.clone(),
                message: ev.payload.clone(),
            });
        }
        if ev.event_type == EventType::Error {
            errors.push(ProgressMessage {
                ts_utc: ev.ts_utc.clone(),
                stage: ev.stage.clone(),
                message: ev.payload.clone(),
            });
        }
    }

    let first_ts = events.first().map(|e| e.ts_utc.clone());
    let last_ts = events.last().map(|e| e.ts_utc.clone());

    // Elapsed: the worker-reported heartbeat elapsed_s when present; otherwise the
    // span between the first and last structured event timestamps.
    let elapsed_s = elapsed_reported.or_else(|| {
        let a = parse_ts(first_ts.as_deref()?)?;
        let b = parse_ts(last_ts.as_deref()?)?;
        let secs = (b - a).num_milliseconds() as f64 / 1000.0;
        Some(secs.max(0.0))
    });

    let status =
        status_label(run.status).unwrap_or_else(|| infer_status_from_events(&events, cancelled));
    let terminal = cancelled || matches!(status.as_str(), "completed" | "failed" | "cancelled");

    let eta_s = if terminal {
        Some(0.0)
    } else if let Some(e) = eta_reported {
        Some(e)
    } else {
        match (elapsed_s, progress_pct) {
            (Some(elapsed), Some(pct)) if pct > 0.0 && pct < 100.0 => {
                Some((elapsed * (100.0 - pct) / pct * 100.0).round() / 100.0)
            }
            _ => None,
        }
    };

    let queue_position = if terminal || status == "running" {
        queue_from_events.or(if status == "running" { Some(0) } else { None })
    } else {
        queue_from_events.or(queued_position)
    };

    Ok(RunProgress {
        run_id: run.run_id.clone(),
        status,
        source: PROGRESS_SOURCE.to_string(),
        event_count: events.len(),
        cancelled,
        results_discarded: cancelled,
        current_stage,
        progress_pct,
        elapsed_s,
        eta_s,
        current_batch,
        total_batches,
        current_k_eff: if cancelled { None } else { current_k_eff },
        hardware_usage,
        queue_position,
        warnings,
        errors,
        first_event_ts_utc: first_ts,
        last_event_ts_utc: last_ts,
    })
}

fn supported_keff_decimals(std_dev: f64) -> usize {
    let sigma = std_dev.abs();
    if !sigma.is_finite() || sigma >= 0.5 {
        0
    } else if sigma >= 0.05 {
        1
    } else if sigma >= 0.005 {
        2
    } else {
        3
    }
}

/// Uncertainty-tied k-eff display (M3-T09): at most three decimals, never more digits
/// than 1 sigma supports, followed by 1 sigma and 6 sigma in pcm.
pub fn format_keff_display(mean: f64, std_dev: f64) -> String {
    let sigma = std_dev.abs();
    let decimals = supported_keff_decimals(sigma);
    let one_sigma_pcm = sigma * 100000.0;
    format!(
        "{:.*} (1 sigma = {:.1} pcm, 6 sigma = {:.1} pcm)",
        decimals,
        mean,
        one_sigma_pcm,
        6.0 * one_sigma_pcm
    )
}

fn verified_parts(summary: &Value) -> (Option<bool>, Option<String>) {
    match summary.get("verified") {
        Some(Value::Object(o)) => (
            o.get("value").and_then(|v| v.as_bool()),
            o.get("reason")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string()),
        ),
        Some(Value::Bool(b)) => (Some(*b), None),
        _ => (None, None),
    }
}

pub(crate) fn insert_opt(obj: &mut Map<String, Value>, key: &str, value: Option<Value>) {
    if let Some(v) = value {
        if !v.is_null() {
            obj.insert(key.to_string(), v);
        }
    }
}

/// Structured result payload for a finished (or failed/paused) run.
pub fn build_result(run: &LocatedRun) -> Result<Value, FeedbackError> {
    let events = read_events_strict(&run.job_dir.join("events.jsonl"))?;
    if detect_cancelled(run, &events) {
        return Err(cancelled_error(&run.run_id, "results"));
    }

    let summary_path = run.job_dir.join("result_summary.json");
    let summary = read_json_if_exists(&summary_path)?;
    let parent_results = collect_parent_results(&run.job_dir)?;

    let m4_present = crate::jobs::m4_results::m4_artifacts_present(&run.job_dir)?;
    let summary = match summary {
        Some(s) => s,
        None => {
            if parent_results.is_empty() && !m4_present {
                return Err(FeedbackError::NotReady(format!(
                    "result_summary.json is not available yet for run {}",
                    run.run_id
                )));
            }
            Value::Null
        }
    };

    if summary.get("status").and_then(|v| v.as_str()) == Some("cancelled") {
        return Err(cancelled_error(&run.run_id, "results"));
    }

    let mut out = Map::new();
    out.insert("run_id".to_string(), Value::from(run.run_id.clone()));
    let status = status_label(run.status)
        .or_else(|| {
            summary
                .get("status")
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
        })
        .unwrap_or_else(|| infer_status_from_events(&events, false));
    out.insert("status".to_string(), Value::from(status));
    let summary_for_m4 = if summary.is_null() {
        None
    } else {
        Some(summary.clone())
    };

    if !summary.is_null() {
        let (verified, verified_reason) = verified_parts(&summary);
        insert_opt(&mut out, "verified", verified.map(Value::from));
        insert_opt(
            &mut out,
            "verified_reason",
            verified_reason
                .or_else(|| {
                    summary
                        .get("failure_reason")
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .map(Value::from),
        );
        insert_opt(
            &mut out,
            "accuracy_tier",
            summary.get("accuracy_tier").cloned(),
        );
        insert_opt(
            &mut out,
            "failure_reason",
            summary.get("failure_reason").cloned(),
        );

        if let Some(k) = summary.get("keff") {
            let mean = k.get("mean").and_then(|v| v.as_f64());
            let std = k.get("std_dev").and_then(|v| v.as_f64());
            if let (Some(mean), Some(std)) = (mean, std) {
                let six = k
                    .get("six_sigma")
                    .and_then(|v| v.as_f64())
                    .unwrap_or(6.0 * std);
                out.insert(
                    "k_eff_display".to_string(),
                    json!({
                        "k_eff": mean,
                        "sigma_k": std,
                        "six_sigma_k": six,
                        "display": format_keff_display(mean, std),
                    }),
                );
            }
        }
        insert_opt(
            &mut out,
            "peaking_factors",
            summary.get("peaking_factors").cloned(),
        );
        insert_opt(
            &mut out,
            "shannon_entropy",
            summary.get("shannon_entropy").cloned(),
        );
        insert_opt(
            &mut out,
            "embedded_provenance",
            summary.get("provenance").cloned(),
        );
        out.insert("result_summary".to_string(), summary);
    }

    if let Some(prov) = read_json_if_exists(&run.job_dir.join("provenance.json"))? {
        out.insert("provenance".to_string(), prov);
    }

    if let Some(tally) = read_json_if_exists(&run.job_dir.join("tally_summary.json"))? {
        insert_opt(
            &mut out,
            "tally_uncertainty_thresholds",
            tally.get("proposed_uncertainty_thresholds").cloned(),
        );
        insert_opt(&mut out, "tally_warnings", tally.get("warnings").cloned());
        if let Some(p) = tally.get("peaking_and_hot_pin") {
            insert_opt(
                &mut out,
                "peaking_margin_usability",
                Some(json!({
                    "usable_for_final_margins": p.get("usable_for_final_margins").cloned().unwrap_or(Value::from(false)),
                    "margin_usability_reason": p.get("margin_usability_reason").cloned().unwrap_or(Value::from("")),
                })),
            );
        }
        out.insert("tally_summary_available".to_string(), Value::from(true));
    } else {
        out.insert("tally_summary_available".to_string(), Value::from(false));
    }

    let warnings: Vec<Value> = events
        .iter()
        .filter(|e| e.event_type == EventType::Warning)
        .map(|e| json!({ "ts_utc": e.ts_utc, "stage": e.stage, "payload": e.payload }))
        .collect();
    out.insert("warnings".to_string(), Value::Array(warnings));

    if !parent_results.is_empty() {
        out.insert(
            "multi_run_results".to_string(),
            Value::Object(parent_results),
        );
    }

    crate::jobs::m4_results::attach_m4_result_fields(
        &run.job_dir,
        summary_for_m4.as_ref(),
        &mut out,
    )?;

    Ok(Value::Object(out))
}

const PARENT_RESULT_FILES: [(&str, &str); 8] = [
    ("control_sweep", "control_sweep_result.json"),
    ("coefficients", "coefficients_result.json"),
    (
        "two_library_sensitivity",
        "two_library_sensitivity_result.json",
    ),
    ("shielding_dose", "shielding_dose_result.json"),
    ("criticality_search", "criticality_search_result.json"),
    ("moderation_optimizer", "moderation_optimizer_result.json"),
    ("reflector_optimizer", "reflector_optimizer_result.json"),
    ("sensitivity_sweep", "sensitivity_sweep_result.json"),
];

fn collect_parent_results(job_dir: &Path) -> Result<Map<String, Value>, FeedbackError> {
    let mut out = Map::new();
    for (key, file) in PARENT_RESULT_FILES {
        if let Some(v) = read_json_if_exists(&job_dir.join(file))? {
            out.insert(key.to_string(), v);
        }
    }
    Ok(out)
}

pub(crate) fn series_unavailable(reason: &str) -> Value {
    json!({ "available": false, "reason": reason })
}

fn keff_by_batch_series(events: &[WorkerEvent]) -> Value {
    let mut points = Vec::new();
    for ev in events
        .iter()
        .filter(|e| e.event_type == EventType::BatchUpdate)
    {
        let Some(batch) = payload_u64(ev, "batch") else {
            continue;
        };
        let mut p = Map::new();
        p.insert("batch".to_string(), Value::from(batch));
        insert_opt(
            &mut p,
            "k_generation",
            ev.payload.get("k_generation").cloned(),
        );
        insert_opt(&mut p, "keff_mean", ev.payload.get("keff_mean").cloned());
        insert_opt(
            &mut p,
            "keff_std_dev",
            ev.payload.get("keff_std_dev").cloned(),
        );
        if let Some(inactive_flag) = ev.payload.get("inactive") {
            p.insert("inactive".to_string(), inactive_flag.clone());
        }
        points.push(Value::Object(p));
    }
    if points.is_empty() {
        return series_unavailable("no batch_update records with batch data in events.jsonl");
    }
    let inactive = events
        .iter()
        .find(|e| e.event_type == EventType::StageStart)
        .and_then(|e| payload_u64(e, "inactive_batches"));
    let mut s = Map::new();
    s.insert("available".to_string(), Value::from(true));
    s.insert("source".to_string(), Value::from("events.jsonl"));
    s.insert("x_label".to_string(), Value::from("Batch"));
    s.insert("y_label".to_string(), Value::from("k-effective"));
    insert_opt(&mut s, "inactive_batches", inactive.map(Value::from));
    s.insert("points".to_string(), Value::Array(points));
    s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
    Value::Object(s)
}

fn entropy_series(
    job_dir: &Path,
    events: &[WorkerEvent],
    summary: Option<&Value>,
) -> Result<Value, FeedbackError> {
    if let Some(plot) = read_json_if_exists(&job_dir.join("entropy_plot_data.json"))? {
        let mut s = plot.as_object().cloned().unwrap_or_default();
        s.insert("available".to_string(), Value::from(true));
        s.insert("source".to_string(), Value::from("entropy_plot_data.json"));
        s.insert("x_label".to_string(), Value::from("Batch"));
        s.insert("y_label".to_string(), Value::from("Shannon entropy"));
        s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
        return Ok(Value::Object(s));
    }
    if let Some(per_batch) = summary
        .and_then(|s| s.get("shannon_entropy"))
        .and_then(|e| e.get("per_batch"))
        .and_then(|v| v.as_array())
    {
        if !per_batch.is_empty() {
            let batches: Vec<Value> = (1..=per_batch.len()).map(Value::from).collect();
            let mut s = Map::new();
            s.insert("available".to_string(), Value::from(true));
            s.insert("source".to_string(), Value::from("result_summary.json"));
            s.insert("batches".to_string(), Value::Array(batches));
            s.insert(
                "entropy_float64".to_string(),
                Value::Array(per_batch.clone()),
            );
            insert_opt(
                &mut s,
                "source_converged",
                summary
                    .and_then(|s| s.get("shannon_entropy"))
                    .and_then(|e| e.get("source_converged"))
                    .cloned(),
            );
            s.insert("x_label".to_string(), Value::from("Batch"));
            s.insert("y_label".to_string(), Value::from("Shannon entropy"));
            s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
            return Ok(Value::Object(s));
        }
    }
    let mut batches = Vec::new();
    let mut entropy = Vec::new();
    for ev in events
        .iter()
        .filter(|e| e.event_type == EventType::EntropyUpdate)
    {
        if let (Some(b), Some(h)) = (payload_u64(ev, "batch"), payload_f64(ev, "shannon_entropy")) {
            batches.push(Value::from(b));
            entropy.push(Value::from(h));
        }
    }
    if batches.is_empty() {
        return Ok(series_unavailable(
            "no entropy_plot_data.json, result_summary entropy, or entropy_update records",
        ));
    }
    Ok(json!({
        "available": true,
        "source": "events.jsonl",
        "live": true,
        "batches": batches,
        "entropy_float64": entropy,
        "x_label": "Batch",
        "y_label": "Shannon entropy",
        "export_formats": EXPORT_FORMATS,
    }))
}

fn power_profiles_series(tally: Option<&Value>) -> Value {
    let Some(tally) = tally else {
        return series_unavailable("tally_summary.json is not available");
    };
    let radial = tally.get("radial_power_profile");
    let axial = tally.get("axial_power_profile");
    if radial.is_none() && axial.is_none() {
        return series_unavailable(
            "tally_summary.json has neither radial_power_profile nor axial_power_profile",
        );
    }
    let mut s = Map::new();
    s.insert("available".to_string(), Value::from(true));
    s.insert("source".to_string(), Value::from("tally_summary.json"));
    if let Some(r) = radial {
        let rings = r
            .get("rings")
            .and_then(|v| v.as_array())
            .cloned()
            .unwrap_or_default();
        let mut rr = Map::new();
        insert_opt(&mut rr, "unit", r.get("unit").cloned());
        rr.insert(
            "r_center_cm".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("r_center_cm").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "r_inner_cm".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("r_inner_cm").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "r_outer_cm".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("r_outer_cm").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "mean_bin_power".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("mean_bin_power").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "std_dev".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("std_dev").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "relative_power".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("relative_power").cloned())
                    .collect(),
            ),
        );
        rr.insert(
            "relative_std_dev".to_string(),
            Value::Array(
                rings
                    .iter()
                    .filter_map(|x| x.get("relative_std_dev").cloned())
                    .collect(),
            ),
        );
        rr.insert("x_label".to_string(), Value::from("Radius (cm)"));
        rr.insert("y_label".to_string(), Value::from("Relative radial power"));
        s.insert("radial".to_string(), Value::Object(rr));
    }
    if let Some(a) = axial {
        let mut aa = a.as_object().cloned().unwrap_or_default();
        aa.insert("x_label".to_string(), Value::from("Axial position z (cm)"));
        aa.insert("y_label".to_string(), Value::from("Relative axial power"));
        s.insert("axial".to_string(), Value::Object(aa));
    }
    if let Some(h) = tally
        .get("peaking_and_hot_pin")
        .and_then(|p| p.get("hot_pin_axial_lhgr"))
    {
        s.insert("hot_pin_axial_lhgr".to_string(), h.clone());
    }
    s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
    Value::Object(s)
}

fn flux_spectrum_series(tally: Option<&Value>) -> Value {
    let Some(spec) = tally.and_then(|t| t.get("flux_spectrum")) else {
        return series_unavailable("tally_summary.json has no flux_spectrum");
    };
    let mut s = spec.as_object().cloned().unwrap_or_default();
    s.insert("available".to_string(), Value::from(true));
    s.insert("source".to_string(), Value::from("tally_summary.json"));
    s.insert("x_label".to_string(), Value::from("Neutron energy (eV)"));
    s.insert(
        "y_label".to_string(),
        Value::from("Lethargy flux E*phi(E) per unit lethargy"),
    );
    s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
    Value::Object(s)
}

fn control_worth_series(job_dir: &Path) -> Result<Value, FeedbackError> {
    let plot = read_json_if_exists(&job_dir.join("control_worth_curves_plot_data.json"))?;
    let result = read_json_if_exists(&job_dir.join("control_sweep_result.json"))?;
    if plot.is_none() && result.is_none() {
        return Ok(series_unavailable(
            "no control_sweep_result.json or control_worth_curves_plot_data.json in this job folder",
        ));
    }
    let mut s = Map::new();
    s.insert("available".to_string(), Value::from(true));
    if let Some(p) = plot {
        s.insert(
            "source".to_string(),
            Value::from("control_worth_curves_plot_data.json"),
        );
        if let Some(o) = p.as_object() {
            for (k, v) in o {
                s.insert(k.clone(), v.clone());
            }
        }
    } else {
        s.insert(
            "source".to_string(),
            Value::from("control_sweep_result.json"),
        );
    }
    if let Some(r) = result {
        if !s.contains_key("curves") {
            insert_opt(&mut s, "worth_curves", r.get("worth_curves").cloned());
            insert_opt(&mut s, "k_range_bar", r.get("k_range_bar").cloned());
        }
        insert_opt(&mut s, "shutdown_margin", r.get("shutdown_margin").cloned());
        insert_opt(&mut s, "accuracy_tier", r.get("accuracy_tier").cloned());
        insert_opt(&mut s, "sweep_warnings", r.get("warnings").cloned());
        insert_opt(&mut s, "control_banks", r.get("control_banks").cloned());
    }
    s.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
    Ok(Value::Object(s))
}

/// All five plot series (or one named series) for a run.
pub fn build_plot_data(run: &LocatedRun, plot_id: Option<&str>) -> Result<Value, FeedbackError> {
    if let Some(id) = plot_id {
        if !PLOT_IDS.contains(&id) {
            return Err(FeedbackError::InvalidRequest(format!(
                "unknown plot_id: {} (expected one of {})",
                id,
                PLOT_IDS.join(", ")
            )));
        }
    }
    let events = read_events_strict(&run.job_dir.join("events.jsonl"))?;
    if detect_cancelled(run, &events) {
        return Err(cancelled_error(&run.run_id, "plot data"));
    }
    let summary = read_json_if_exists(&run.job_dir.join("result_summary.json"))?;
    if summary
        .as_ref()
        .and_then(|s| s.get("status"))
        .and_then(|v| v.as_str())
        == Some("cancelled")
    {
        return Err(cancelled_error(&run.run_id, "plot data"));
    }
    let tally = read_json_if_exists(&run.job_dir.join("tally_summary.json"))?;

    let mut plots = Map::new();
    let wanted = |id: &str| plot_id.map(|p| p == id).unwrap_or(true);
    if wanted(PLOT_KEFF_BY_BATCH) {
        plots.insert(
            PLOT_KEFF_BY_BATCH.to_string(),
            keff_by_batch_series(&events),
        );
    }
    if wanted(PLOT_SHANNON_ENTROPY_BY_BATCH) {
        plots.insert(
            PLOT_SHANNON_ENTROPY_BY_BATCH.to_string(),
            entropy_series(&run.job_dir, &events, summary.as_ref())?,
        );
    }
    if wanted(PLOT_POWER_PROFILES) {
        plots.insert(
            PLOT_POWER_PROFILES.to_string(),
            power_profiles_series(tally.as_ref()),
        );
    }
    if wanted(PLOT_FLUX_SPECTRUM) {
        plots.insert(
            PLOT_FLUX_SPECTRUM.to_string(),
            flux_spectrum_series(tally.as_ref()),
        );
    }
    if wanted(PLOT_CONTROL_WORTH_CURVES) {
        plots.insert(
            PLOT_CONTROL_WORTH_CURVES.to_string(),
            control_worth_series(&run.job_dir)?,
        );
    }
    crate::jobs::m4_results::insert_m4_plot_series(&run.job_dir, plot_id, &mut plots)?;

    let mut out = Map::new();
    out.insert("run_id".to_string(), Value::from(run.run_id.clone()));
    out.insert(
        "status".to_string(),
        Value::from(
            status_label(run.status)
                .or_else(|| {
                    summary
                        .as_ref()
                        .and_then(|s| s.get("status"))
                        .and_then(|v| v.as_str())
                        .map(|s| s.to_string())
                })
                .unwrap_or_else(|| infer_status_from_events(&events, false)),
        ),
    );
    out.insert("export_formats".to_string(), json!(EXPORT_FORMATS));
    out.insert("plots".to_string(), Value::Object(plots));
    Ok(Value::Object(out))
}

/// Remove every partial or stale result and plot file from a cancelled job folder.
/// Immutable input_design.json, provenance.json and the events.jsonl audit trail stay.
pub fn discard_cancelled_outputs(job_dir: &Path) -> Result<Vec<String>, String> {
    let mut removed = Vec::new();
    for name in CANCELLABLE_OUTPUT_FILES {
        let p = job_dir.join(name);
        if p.exists() {
            std::fs::remove_file(&p)
                .map_err(|e| format!("failed to remove cancelled output {}: {}", name, e))?;
            removed.push(name.to_string());
        }
    }
    let xml_dir = job_dir.join("openmc_xml");
    if xml_dir.is_dir() {
        let entries = std::fs::read_dir(&xml_dir)
            .map_err(|e| format!("failed to list openmc_xml/: {}", e))?;
        for entry in entries.flatten() {
            let name = entry.file_name().to_string_lossy().to_string();
            let is_output = (name.starts_with("statepoint.") && name.ends_with(".h5"))
                || name == "summary.h5"
                || name == "tallies.out";
            if is_output && entry.path().is_file() {
                std::fs::remove_file(entry.path())
                    .map_err(|e| format!("failed to remove cancelled output {}: {}", name, e))?;
                removed.push(format!("openmc_xml/{}", name));
            }
        }
    }
    Ok(removed)
}
