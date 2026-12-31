use reactor_sim_v2::state::{
    build_worker_args, validate_create_run_request, CreateRunRequest, RunConfigRequest,
};
use serde_json::json;

#[test]
fn create_run_request_defaults_to_probe() {
    let req: CreateRunRequest = serde_json::from_value(json!({})).expect("parse empty body");
    assert_eq!(req.mode, "probe");
    assert!(req.quality.is_none());
    assert!(req.run_config.is_none());
    validate_create_run_request(&req).expect("probe default is valid");
}

#[test]
fn create_run_request_parses_eigenvalue_quality_and_custom_config() {
    let req: CreateRunRequest = serde_json::from_value(json!({
        "mode": "eigenvalue",
        "quality": "custom",
        "input_design": {"archetype": "square_pin_lattice"},
        "run_config": {
            "particles": 50,
            "inactive": 2,
            "batches": 6,
            "seed": 42
        }
    }))
    .expect("parse eigenvalue body");
    validate_create_run_request(&req).expect("custom eigenvalue request is valid");
    assert_eq!(req.mode, "eigenvalue");
    assert_eq!(req.quality.as_deref(), Some("custom"));
    let cfg = req.run_config.expect("run_config");
    assert_eq!(cfg.particles, Some(50));
    assert_eq!(cfg.inactive, Some(2));
    assert_eq!(cfg.batches, Some(6));
    assert_eq!(cfg.seed, Some(42));
}

#[test]
fn eigenvalue_request_rejects_missing_quality_and_invalid_custom_counts() {
    let missing_quality: CreateRunRequest = serde_json::from_value(json!({
        "mode": "eigenvalue",
        "input_design": {"archetype": "square_pin_lattice"}
    }))
    .unwrap();
    let err = validate_create_run_request(&missing_quality).unwrap_err();
    assert!(err.contains("quality"));

    let bad_custom: CreateRunRequest = serde_json::from_value(json!({
        "mode": "eigenvalue",
        "quality": "custom",
        "input_design": {"archetype": "square_pin_lattice"},
        "run_config": {"particles": 50, "inactive": 6, "batches": 6}
    }))
    .unwrap();
    let err = validate_create_run_request(&bad_custom).unwrap_err();
    assert!(err.contains("batches"));
}

#[test]
fn worker_args_include_eigenvalue_quality_and_resume_checkpoint() {
    let cfg = RunConfigRequest {
        particles: Some(50),
        inactive: Some(2),
        batches: Some(6),
        seed: Some(42),
    };
    let args = build_worker_args(
        "eigenvalue",
        "eig-args-01",
        "/tmp/jobs/eig-args-01",
        Some("/tmp/jobs/eig-args-01/checkpoints/checkpoint.json"),
        Some("custom"),
        Some(&cfg),
    );
    assert_eq!(
        args,
        vec![
            "--mode",
            "eigenvalue",
            "--run-id",
            "eig-args-01",
            "--job-dir",
            "/tmp/jobs/eig-args-01",
            "--quality",
            "custom",
            "--particles",
            "50",
            "--inactive",
            "2",
            "--batches",
            "6",
            "--seed",
            "42",
            "--resume-checkpoint",
            "/tmp/jobs/eig-args-01/checkpoints/checkpoint.json",
        ]
    );

    let probe_args = build_worker_args("probe", "probe-01", "/tmp/jobs/probe-01", None, None, None);
    assert_eq!(
        probe_args,
        vec![
            "--mode",
            "probe",
            "--run-id",
            "probe-01",
            "--job-dir",
            "/tmp/jobs/probe-01",
        ]
    );
}
