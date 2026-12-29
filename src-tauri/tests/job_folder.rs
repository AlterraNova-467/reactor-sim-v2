use reactor_sim_v2::jobs::{
    events::{parse_event_line, read_events_jsonl, EventType},
    folder::{update_provenance_execution_state, JobFolder},
};
use serde_json::json;
use std::fs;
use std::path::Path;

fn cleanup_job_root(root: &Path) {
    if let Ok(entries) = fs::read_dir(root) {
        for entry in entries.flatten() {
            let p = entry.path();
            if p.is_dir() {
                cleanup_job_root(&p);
            } else if let Ok(meta) = fs::metadata(&p) {
                let mut perms = meta.permissions();
                if perms.readonly() {
                    perms.set_readonly(false);
                    let _ = fs::set_permissions(&p, perms);
                }
            }
        }
    }
    let _ = fs::remove_dir_all(root);
}

#[test]
fn job_folder_creates_p7_layout_and_enforces_immutable_input_design() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-job-p7-{}",
        uuid::Uuid::new_v4().simple()
    ));

    let design = json!({
        "schema_version": "0.1.0",
        "name": "immutable-layout-check",
        "parameters": { "batches": 100 }
    });

    let folder = JobFolder::initialize(&temp_jobs, "job-p7-01", &design)
        .expect("initialize P.7 job folder");

    assert!(folder.root.is_dir());
    assert!(folder.openmc_xml_dir.is_dir());
    assert!(folder.input_design_path.is_file());
    assert!(folder.events_path.is_file());
    assert!(folder.provenance_path.is_file());
    assert!(folder.worker_log_path.is_file());
    // checkpoints/ must not exist before pause/checkpoint
    assert!(!folder.checkpoints_dir.exists());

    // SHA-256 verification succeeds
    folder
        .verify_input_design_integrity()
        .expect("initial input_design.json integrity check");
    assert_eq!(folder.input_design_sha256.len(), 64);

    // Direct mutation attempt on read-only input_design.json must fail
    let mutation = fs::write(&folder.input_design_path, b"{\"tampered\": true}");
    assert!(
        mutation.is_err(),
        "expected mutation of read-only input_design.json to fail"
    );

    // Lazy creation of checkpoints/ on pause
    let cp_dir = folder
        .ensure_checkpoints_dir()
        .expect("create checkpoints dir on pause");
    assert!(cp_dir.is_dir());

    cleanup_job_root(&temp_jobs);
}

#[test]
fn job_folder_events_jsonl_parses_all_eight_event_types_and_rejects_invalid() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-job-events-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let folder = JobFolder::initialize(&temp_jobs, "job-events-01", &json!({"mode": "test"}))
        .expect("initialize job folder");

    let valid_types = [
        ("stage_start", EventType::StageStart),
        ("batch_update", EventType::BatchUpdate),
        ("entropy_update", EventType::EntropyUpdate),
        ("heartbeat", EventType::Heartbeat),
        ("warning", EventType::Warning),
        ("checkpoint", EventType::Checkpoint),
        ("complete", EventType::Complete),
        ("error", EventType::Error),
    ];

    let mut lines = String::new();
    for (idx, (name, _)) in valid_types.iter().enumerate() {
        let pct = (idx as f64) * 12.5;
        lines.push_str(&format!(
            "{{\"ts_utc\":\"2026-12-17T23:00:00Z\",\"run_id\":\"job-events-01\",\"event_type\":\"{}\",\"stage\":\"test\",\"progress_pct\":{},\"payload\":{{\"idx\":{}}}}}\n",
            name, pct, idx
        ));
    }
    fs::write(&folder.events_path, lines).expect("write events.jsonl");

    let parsed = read_events_jsonl(&folder.events_path).expect("read events.jsonl");
    assert_eq!(parsed.len(), 8);
    for (ev, (_, expected_type)) in parsed.iter().zip(valid_types.iter()) {
        assert_eq!(ev.event_type, *expected_type);
        assert_eq!(ev.run_id, "job-events-01");
    }

    let invalid = r#"{"ts_utc":"2026-12-17T23:00:00Z","run_id":"job-events-01","event_type":"unknown_type","stage":"test","progress_pct":50.0,"payload":{}}"#;
    assert!(parse_event_line(invalid).is_err());

    let out_of_range = r#"{"ts_utc":"2026-12-17T23:00:00Z","run_id":"job-events-01","event_type":"heartbeat","stage":"test","progress_pct":150.0,"payload":{}}"#;
    assert!(parse_event_line(out_of_range).is_err());

    cleanup_job_root(&temp_jobs);
}

#[test]
fn job_folder_exports_provenance_for_schema_validation() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-job-provenance-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let folder = JobFolder::initialize(
        &temp_jobs,
        "job-provenance-01",
        &json!({"schema_version": "1.0.0", "fixture": "schema-test structural fixture"}),
    )
    .expect("initialize job folder");

    let raw = fs::read_to_string(&folder.provenance_path).expect("read provenance.json");
    let prov: serde_json::Value = serde_json::from_str(&raw).expect("parse provenance.json");
    assert_eq!(prov["run_id"], "job-provenance-01");
    assert_eq!(prov["execution_state"], "initialized");
    assert_eq!(prov["input_design_sha256"], folder.input_design_sha256.as_str());
    assert!(prov["created_utc"].as_str().expect("created_utc string").ends_with('Z'));
    assert!(prov["hardware"].as_object().expect("hardware object").len() > 0);
    assert!(prov["toolchain_versions"]
        .as_object()
        .expect("toolchain_versions object")
        .len()
        > 0);
    // Solver execution fields are absent until a solver run exists; never placeholders.
    for key in ["solver", "version", "library", "seed", "batches", "particles"] {
        assert!(prov.get(key).is_none(), "{} must be absent before execution", key);
    }
    folder
        .verify_input_design_integrity()
        .expect("integrity check with renamed provenance fields");

    if let Ok(export_dir) = std::env::var("RSV2_PROVENANCE_EXPORT_DIR") {
        let export_dir = std::path::PathBuf::from(export_dir);
        fs::create_dir_all(&export_dir).expect("create export dir");
        fs::write(export_dir.join("provenance.json"), raw.as_bytes()).expect("export provenance");
    }

    cleanup_job_root(&temp_jobs);
}

#[test]
fn provenance_execution_state_update_records_cancelled() {
    let temp_jobs = std::env::temp_dir().join(format!(
        "reactor-sim-v2-job-prov-cancel-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let folder = JobFolder::initialize(&temp_jobs, "job-prov-cancel-01", &json!({"mode": "test"}))
        .expect("initialize job folder");
    update_provenance_execution_state(&folder.root, "cancelled")
        .expect("persist cancelled execution_state");
    let raw = fs::read_to_string(&folder.provenance_path).expect("read provenance.json");
    let prov: serde_json::Value = serde_json::from_str(&raw).expect("parse provenance.json");
    assert_eq!(prov["execution_state"], "cancelled");
    assert!(prov["updated_utc"].as_str().expect("updated_utc").ends_with('Z'));
    cleanup_job_root(&temp_jobs);
}
