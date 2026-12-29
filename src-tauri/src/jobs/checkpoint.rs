use chrono::Utc;
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};

pub const CHECKPOINT_FILENAME: &str = "checkpoint.json";

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CheckpointRecord {
    pub schema_version: String,
    pub run_id: String,
    pub created_utc: String,
    pub stage: String,
    pub completed_steps: u64,
    pub total_steps: u64,
    pub progress_pct: f64,
    pub state: Value,
}

pub fn checkpoint_file_path(job_dir: &Path) -> PathBuf {
    job_dir.join("checkpoints").join(CHECKPOINT_FILENAME)
}

pub fn write_checkpoint(job_dir: &Path, record: &CheckpointRecord) -> Result<PathBuf, String> {
    let dir = job_dir.join("checkpoints");
    std::fs::create_dir_all(&dir)
        .map_err(|e| format!("failed to create checkpoints directory: {}", e))?;
    let target = dir.join(CHECKPOINT_FILENAME);
    let tmp = dir.join(format!("{}.tmp", CHECKPOINT_FILENAME));
    let encoded = serde_json::to_string_pretty(record)
        .map_err(|e| format!("failed to serialize checkpoint: {}", e))?;
    std::fs::write(&tmp, format!("{}\n", encoded))
        .map_err(|e| format!("failed to write temp checkpoint: {}", e))?;
    std::fs::rename(&tmp, &target)
        .map_err(|e| format!("failed to commit checkpoint file: {}", e))?;
    Ok(target)
}

pub fn read_checkpoint(job_dir: &Path) -> Result<CheckpointRecord, String> {
    let target = checkpoint_file_path(job_dir);
    let raw = std::fs::read_to_string(&target)
        .map_err(|e| format!("failed to read checkpoint {}: {}", target.display(), e))?;
    serde_json::from_str(&raw).map_err(|e| format!("invalid checkpoint JSON: {}", e))
}

/// Discard partial simulation outputs on cancellation while preserving immutable
/// input_design.json, provenance.json, and events.jsonl audit trail.
pub fn discard_partial_results(job_dir: &Path) -> Result<(), String> {
    let checkpoints_dir = job_dir.join("checkpoints");
    if checkpoints_dir.exists() {
        std::fs::remove_dir_all(&checkpoints_dir)
            .map_err(|e| format!("failed to remove checkpoints/: {}", e))?;
    }
    for name in ["result_summary.json", "tally_summary.json", ".pause_request"] {
        let p = job_dir.join(name);
        if p.exists() {
            std::fs::remove_file(&p)
                .map_err(|e| format!("failed to remove partial output {}: {}", name, e))?;
        }
    }
    // M3-T23: also remove plot data, multi-run result files and OpenMC output files
    // so a cancelled run cannot expose stale result or plot payloads.
    crate::jobs::feedback::discard_cancelled_outputs(job_dir)?;
    Ok(())
}

/// Write an explicit failed result_summary.json for an Interrupted run so partial
/// output is never presented as completed.
pub fn write_interrupted_result_summary(
    job_dir: &Path,
    run_id: &str,
    failure_reason: &str,
) -> Result<PathBuf, String> {
    let summary = json!({
        "schema_version": "1.0.0",
        "run_id": run_id,
        "status": "failed",
        "verified": {
            "value": false,
            "reason": failure_reason,
        },
        "accuracy_tier": "screening",
        "completed_utc": Utc::now().to_rfc3339(),
        "failure_reason": failure_reason,
    });
    let path = job_dir.join("result_summary.json");
    let encoded = serde_json::to_string_pretty(&summary)
        .map_err(|e| format!("failed to serialize interrupted result_summary: {}", e))?;
    std::fs::write(&path, format!("{}\n", encoded))
        .map_err(|e| format!("failed to write interrupted result_summary.json: {}", e))?;
    Ok(path)
}
