use chrono::{SecondsFormat, Utc};
use serde::{Deserialize, Serialize};
use serde_json::Value;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

use crate::APP_VERSION;

pub const JOB_LAYOUT_VERSION: &str = "p7.v1";
pub const PROVENANCE_SCHEMA_VERSION: &str = "1.0.0";

/// Run-archive provenance written to jobs/<run_id>/provenance.json.
/// Field names and required fields follow docs/schemas/provenance.schema.json.
/// At job creation the archive is "initialized": solver, version, library, seed,
/// batches, and particles are recorded only once a solver execution exists, and
/// are never filled with placeholder values (Section 0.2).
#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct ProvenanceRecord {
    pub schema_version: String,
    pub run_id: String,
    pub execution_state: String,
    pub layout_version: String,
    pub created_utc: String,
    pub input_design_sha256: String,
    pub hardware: BTreeMap<String, Value>,
    pub toolchain_versions: BTreeMap<String, String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub solver: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub version: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub library: Option<Value>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub seed: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub batches: Option<u64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub particles: Option<u64>,
}

/// Real hardware information of the machine creating the run archive (Section 2.9).
pub fn collect_hardware() -> BTreeMap<String, Value> {
    let mut hardware = BTreeMap::new();
    hardware.insert("os".to_string(), Value::from(std::env::consts::OS));
    hardware.insert("architecture".to_string(), Value::from(std::env::consts::ARCH));
    hardware.insert("os_family".to_string(), Value::from(std::env::consts::FAMILY));
    let logical = std::thread::available_parallelism()
        .map(|n| n.get())
        .unwrap_or(1);
    hardware.insert("logical_cpu_count".to_string(), Value::from(logical));
    hardware
}

/// Versions of the Rust backend toolchain that wrote the run archive.
pub fn collect_toolchain_versions() -> BTreeMap<String, String> {
    let mut versions = BTreeMap::new();
    versions.insert("reactor_sim_v2_app".to_string(), APP_VERSION.to_string());
    versions.insert("writer".to_string(), "rust-backend".to_string());
    versions
}

#[derive(Debug, Clone)]
pub struct JobFolder {
    pub run_id: String,
    pub root: PathBuf,
    pub input_design_path: PathBuf,
    pub openmc_xml_dir: PathBuf,
    pub events_path: PathBuf,
    pub result_summary_path: PathBuf,
    pub tally_summary_path: PathBuf,
    pub provenance_path: PathBuf,
    pub checkpoints_dir: PathBuf,
    pub worker_log_path: PathBuf,
    pub input_design_sha256: String,
}

pub fn sha256_hex(bytes: &[u8]) -> String {
    let mut hasher = Sha256::new();
    hasher.update(bytes);
    let digest = hasher.finalize();
    digest.iter().map(|b| format!("{:02x}", b)).collect()
}

pub fn compute_file_sha256(path: &Path) -> Result<String, String> {
    let bytes = fs::read(path)
        .map_err(|e| format!("failed to read file for SHA-256 {}: {}", path.display(), e))?;
    Ok(sha256_hex(&bytes))
}

impl JobFolder {
    /// Initialize an immutable Playbook P.7 job folder under jobs_root/run_id.
    /// Writes input_design.json, marks it read-only, records its SHA-256 in provenance.json,
    /// creates openmc_xml/, and initializes empty events.jsonl and worker.log.
    /// Does NOT pre-create checkpoints/ (created lazily on pause/checkpoint).
    pub fn initialize(
        jobs_root: &Path,
        run_id: &str,
        input_design: &Value,
    ) -> Result<Self, String> {
        if run_id.trim().is_empty()
            || !run_id
                .chars()
                .all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
        {
            return Err("run_id must contain only ASCII alphanumeric, '-' or '_'".to_string());
        }

        let root = jobs_root.join(run_id);
        if root.exists() {
            return Err(format!("job folder already exists: {}", root.display()));
        }

        let openmc_xml_dir = root.join("openmc_xml");
        fs::create_dir_all(&openmc_xml_dir)
            .map_err(|e| format!("failed to create job folder / openmc_xml: {}", e))?;

        let input_design_path = root.join("input_design.json");
        let serialized = serde_json::to_vec_pretty(input_design)
            .map_err(|e| format!("failed to serialize input_design.json: {}", e))?;
        let digest = sha256_hex(&serialized);

        fs::write(&input_design_path, &serialized)
            .map_err(|e| format!("failed to write input_design.json: {}", e))?;

        // Enforce immutability at the filesystem level
        let mut perms = fs::metadata(&input_design_path)
            .map_err(|e| format!("failed to read input_design.json metadata: {}", e))?
            .permissions();
        perms.set_readonly(true);
        fs::set_permissions(&input_design_path, perms)
            .map_err(|e| format!("failed to mark input_design.json read-only: {}", e))?;

        let events_path = root.join("events.jsonl");
        fs::write(&events_path, b"")
            .map_err(|e| format!("failed to create events.jsonl: {}", e))?;

        let worker_log_path = root.join("worker.log");
        fs::write(&worker_log_path, b"")
            .map_err(|e| format!("failed to create worker.log: {}", e))?;

        let provenance = ProvenanceRecord {
            schema_version: PROVENANCE_SCHEMA_VERSION.to_string(),
            run_id: run_id.to_string(),
            execution_state: "initialized".to_string(),
            layout_version: JOB_LAYOUT_VERSION.to_string(),
            created_utc: Utc::now().to_rfc3339_opts(SecondsFormat::Micros, true),
            input_design_sha256: digest.clone(),
            hardware: collect_hardware(),
            toolchain_versions: collect_toolchain_versions(),
            solver: None,
            version: None,
            library: None,
            seed: None,
            batches: None,
            particles: None,
        };
        let provenance_path = root.join("provenance.json");
        let prov_bytes = serde_json::to_vec_pretty(&provenance)
            .map_err(|e| format!("failed to serialize provenance.json: {}", e))?;
        fs::write(&provenance_path, prov_bytes)
            .map_err(|e| format!("failed to write provenance.json: {}", e))?;

        Ok(Self {
            run_id: run_id.to_string(),
            root: root.clone(),
            input_design_path,
            openmc_xml_dir,
            events_path,
            result_summary_path: root.join("result_summary.json"),
            tally_summary_path: root.join("tally_summary.json"),
            provenance_path,
            checkpoints_dir: root.join("checkpoints"),
            worker_log_path,
            input_design_sha256: digest,
        })
    }

    /// Create the checkpoints/ directory lazily when a run is paused or checkpointed.
    pub fn ensure_checkpoints_dir(&self) -> Result<PathBuf, String> {
        fs::create_dir_all(&self.checkpoints_dir)
            .map_err(|e| format!("failed to create checkpoints directory: {}", e))?;
        Ok(self.checkpoints_dir.clone())
    }

    /// Verify that input_design.json is still read-only and its SHA-256 matches provenance.json.
    pub fn verify_input_design_integrity(&self) -> Result<(), String> {
        let meta = fs::metadata(&self.input_design_path)
            .map_err(|e| format!("missing input_design.json: {}", e))?;
        if !meta.permissions().readonly() {
            return Err("input_design.json is no longer read-only".to_string());
        }

        let prov_raw = fs::read_to_string(&self.provenance_path)
            .map_err(|e| format!("failed to read provenance.json: {}", e))?;
        let prov: ProvenanceRecord = serde_json::from_str(&prov_raw)
            .map_err(|e| format!("invalid provenance.json: {}", e))?;

        let actual = compute_file_sha256(&self.input_design_path)?;
        if actual != prov.input_design_sha256 {
            return Err(format!(
                "input_design.json SHA-256 mismatch: expected {}, got {}",
                prov.input_design_sha256, actual
            ));
        }
        Ok(())
    }
}

/// Persist a run-archive execution_state so cancellation and failure remain
/// detectable after the in-memory run table is gone.
pub fn update_provenance_execution_state(job_dir: &Path, execution_state: &str) -> Result<(), String> {
    let provenance_path = job_dir.join("provenance.json");
    let raw = fs::read_to_string(&provenance_path)
        .map_err(|e| format!("failed to read provenance.json: {}", e))?;
    let mut prov: Value = serde_json::from_str(&raw)
        .map_err(|e| format!("invalid provenance.json: {}", e))?;
    let obj = prov
        .as_object_mut()
        .ok_or_else(|| "provenance.json is not a JSON object".to_string())?;
    obj.insert(
        "execution_state".to_string(),
        Value::from(execution_state.to_string()),
    );
    obj.insert(
        "updated_utc".to_string(),
        Value::from(Utc::now().to_rfc3339_opts(SecondsFormat::Micros, true)),
    );
    let encoded = serde_json::to_vec_pretty(&prov)
        .map_err(|e| format!("failed to serialize provenance.json: {}", e))?;
    fs::write(&provenance_path, encoded)
        .map_err(|e| format!("failed to write provenance.json: {}", e))?;
    Ok(())
}
