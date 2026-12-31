//! M5-T41: 3D result field exposure from fixture job folders.
//!
//! Fixture numbers below are test-only copies used to prove the API returns
//! job-folder values unchanged. They are not physics results.

use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{
    api::{build_router, run_field_data_payload, run_field_list_payload},
    jobs::fields::{
        build_field_data_from_job_dir, build_field_list_from_job_dir, FIELD_MESH_3D_FLUX_HEATING,
        FIELD_TEMPERATURE_FIELDS, TEMPERATURE_REQUIRES_COUPLED_RUN,
    },
    jobs::folder::JobFolder,
    state::{AppState, RunRecord, RunState},
};
use serde_json::{json, Value};
use std::path::{Path, PathBuf};
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

fn temp_jobs(tag: &str) -> PathBuf {
    std::env::temp_dir().join(format!(
        "reactor-sim-v2-m5-t41-{}-{}",
        tag,
        uuid::Uuid::new_v4().simple()
    ))
}

fn write_json(path: &Path, value: &Value) {
    std::fs::write(path, serde_json::to_string_pretty(value).unwrap()).unwrap();
}

async fn register(state: &AppState, run_id: &str, status: RunState, job_dir: &Path) {
    let record = RunRecord {
        run_id: run_id.to_string(),
        mode: "eigenvalue".to_string(),
        status,
        interrupted: false,
        failure_reason: None,
        created_at_utc: "2026-12-31T00:00:00Z".to_string(),
        updated_at_utc: "2026-12-31T00:00:00Z".to_string(),
        job_dir: job_dir.to_string_lossy().to_string(),
        events_path: job_dir.join("events.jsonl").to_string_lossy().to_string(),
        input_design_sha256: String::new(),
        exit_code: None,
        error: None,
        quality: None,
        run_config: None,
    };
    state.runs.write().await.insert(run_id.to_string(), record);
}

async fn get_json(state: AppState, uri: &str) -> (StatusCode, Value) {
    let response = build_router(state)
        .oneshot(Request::builder().uri(uri).body(Body::empty()).unwrap())
        .await
        .unwrap();
    let status = response.status();
    let body = response.into_body().collect().await.unwrap().to_bytes();
    let json: Value = serde_json::from_slice(&body).unwrap();
    (status, json)
}

/// Fixture mesh_3d_flux_heating shaped like physics/neutronics/tallies.py.
/// Values are fixture markers, not computed physics.
fn fixture_mesh_3d() -> Value {
    json!({
        "mesh": {
            "lower_left_cm": [-10.0, -10.0, -20.0],
            "upper_right_cm": [10.0, 10.0, 20.0],
            "dimension_xyz": [2, 2, 2],
            "shape_zyx": [2, 2, 2],
            "index_order": "z_y_x",
            "voxel_volume_cm3": 1000.0,
            "x_edges_cm": [-10.0, 0.0, 10.0],
            "y_edges_cm": [-10.0, 0.0, 10.0],
            "z_edges_cm": [-20.0, 0.0, 20.0]
        },
        "flux": {
            "unit": "n/(cm^2*s)",
            "mean": [1.1, 1.2, 1.3, 1.4, 1.5, 1.6, 1.7, 1.8],
            "std_dev": [0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.07, 0.08]
        },
        "fission_power": {
            "unit": "W",
            "mean": [2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8],
            "std_dev": [0.11, 0.12, 0.13, 0.14, 0.15, 0.16, 0.17, 0.18]
        },
        "heating_local": {
            "unit": "W",
            "mean": [3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8],
            "std_dev": [0.21, 0.22, 0.23, 0.24, 0.25, 0.26, 0.27, 0.28]
        }
    })
}

fn fixture_normalization() -> Value {
    json!({
        "basis": "thermal_power_W",
        "energy_score": "kappa-fission",
        "ev_to_joules": 1.602176634e-19,
        "thermal_power_W": 1000.0,
        "thermal_power_MWth": 0.001,
        "core_kappa_fission_eV_per_source": 1.0,
        "core_kappa_fission_std_dev_eV_per_source": 0.01,
        "source_rate_n_per_s": 1.0,
        "source_rate_std_dev_n_per_s": 0.0,
        "power_scale_W_per_eV": 1.0,
        "power_scale_std_dev_W_per_eV": 0.0,
        "power_unit": "W",
        "flux_unit": "n/(cm^2*s)",
        "linear_power_unit": "kW/m"
    })
}

fn write_eigenvalue_job(job_dir: &Path, run_id: &str, include_mesh: bool) {
    write_json(
        &job_dir.join("result_summary.json"),
        &json!({
            "schema_version": "1.0.0",
            "run_id": run_id,
            "status": "completed",
            "verified": { "value": false, "reason": "fixture run" },
            "accuracy_tier": "screening",
            "shannon_entropy": { "per_batch": [1.0], "source_converged": true }
        }),
    );
    let mut tally = json!({
        "schema_version": "1.0.0",
        "run_id": run_id,
        "accuracy_tier": "screening",
        "verified": false,
        "normalization": fixture_normalization(),
        "tallies": {},
        "peaking_and_hot_pin": {
            "usable_for_final_margins": false,
            "margin_usability_reason": "fixture: screening tier"
        }
    });
    if include_mesh {
        tally
            .as_object_mut()
            .unwrap()
            .insert("mesh_3d_flux_heating".to_string(), fixture_mesh_3d());
    }
    write_json(&job_dir.join("tally_summary.json"), &tally);
    write_json(
        &job_dir.join("provenance.json"),
        &json!({ "execution_state": "executed", "run_id": run_id }),
    );
}

#[tokio::test]
async fn field_present_copies_values_units_and_mesh_exactly() {
    let jobs = temp_jobs("present");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder =
        JobFolder::initialize(&jobs, "fld-present", &json!({"mode": "eigenvalue"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-present", true);
    register(&state, "fld-present", RunState::Completed, &folder.root).await;

    let on_disk: Value = serde_json::from_str(
        &std::fs::read_to_string(folder.root.join("tally_summary.json")).unwrap(),
    )
    .unwrap();
    let expected_mesh = on_disk["mesh_3d_flux_heating"].clone();
    let (status, list) = get_json(state.clone(), "/api/v1/runs/fld-present/fields").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(list["run_id"], "fld-present");
    assert_eq!(list["fields"]["mesh_3d_flux_heating"]["available"], true);
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["source"],
        "tally_summary.json"
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["units"]["flux"],
        "n/(cm^2*s)"
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["units"]["fission_power"],
        "W"
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["mesh"]["dimension_xyz"],
        expected_mesh["mesh"]["dimension_xyz"]
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["mesh"]["lower_left_cm"],
        expected_mesh["mesh"]["lower_left_cm"]
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["mesh"]["voxel_volume_cm3"],
        expected_mesh["mesh"]["voxel_volume_cm3"]
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["mesh"]["index_order"],
        "z_y_x"
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["normalization"]["basis"],
        "thermal_power_W"
    );
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["validity"]["usable_for_final_margins"],
        false
    );
    assert_eq!(list["fields"]["temperature_fields"]["available"], false);
    assert_eq!(
        list["fields"]["temperature_fields"]["reason"],
        TEMPERATURE_REQUIRES_COUPLED_RUN
    );
    assert!(list["fields"]["mesh_3d_flux_heating"].get("mean").is_none());

    let (status, data) = get_json(
        state.clone(),
        "/api/v1/runs/fld-present/fields/mesh_3d_flux_heating",
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(data["available"], true);
    assert_eq!(data["mesh_3d_flux_heating"], expected_mesh);
    assert_eq!(data["mesh"], expected_mesh["mesh"]);
    assert_eq!(data["units"]["heating_local"], "W");
    assert_eq!(data["normalization"], on_disk["normalization"]);
    assert_eq!(
        data["mesh_3d_flux_heating"]["flux"]["std_dev"],
        expected_mesh["flux"]["std_dev"]
    );
    assert_eq!(data["validity"]["source_converged"], true);

    let ipc_list = run_field_list_payload(&state, "fld-present").await.unwrap();
    assert_eq!(
        ipc_list["fields"]["mesh_3d_flux_heating"]["available"],
        true
    );
    let ipc_data = run_field_data_payload(&state, "fld-present", FIELD_MESH_3D_FLUX_HEATING)
        .await
        .unwrap();
    assert_eq!(ipc_data["mesh_3d_flux_heating"], expected_mesh);

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn field_absent_is_unavailable_and_never_zero_filled() {
    let jobs = temp_jobs("absent");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder =
        JobFolder::initialize(&jobs, "fld-absent", &json!({"mode": "eigenvalue"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-absent", false);
    register(&state, "fld-absent", RunState::Completed, &folder.root).await;

    let (status, list) = get_json(state.clone(), "/api/v1/runs/fld-absent/fields").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(list["fields"]["mesh_3d_flux_heating"]["available"], false);
    assert_eq!(
        list["fields"]["mesh_3d_flux_heating"]["reason"],
        "tally_summary.json has no mesh_3d_flux_heating"
    );
    assert!(list["fields"]["mesh_3d_flux_heating"].get("mesh").is_none());
    assert!(list["fields"]["mesh_3d_flux_heating"]
        .get("mesh_3d_flux_heating")
        .is_none());

    let (status, data) = get_json(
        state.clone(),
        "/api/v1/runs/fld-absent/fields/mesh_3d_flux_heating",
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(data["available"], false);
    assert_eq!(
        data["reason"],
        "tally_summary.json has no mesh_3d_flux_heating"
    );
    assert!(data.get("mesh_3d_flux_heating").is_none());
    assert!(data.get("flux").is_none());

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn cancelled_run_refuses_field_payloads() {
    let jobs = temp_jobs("cancel");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder =
        JobFolder::initialize(&jobs, "fld-cancel", &json!({"mode": "eigenvalue"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-cancel", true);
    register(&state, "fld-cancel", RunState::Cancelled, &folder.root).await;
    write_json(
        &folder.root.join("provenance.json"),
        &json!({ "execution_state": "cancelled", "run_id": "fld-cancel" }),
    );

    let (status, list) = get_json(state.clone(), "/api/v1/runs/fld-cancel/fields").await;
    assert_eq!(status, StatusCode::GONE);
    assert_eq!(list["error_code"], "run_cancelled");
    assert_eq!(list["status"], "cancelled");
    assert_eq!(list["results_discarded"], true);
    assert!(list.get("fields").is_none());

    let (status, data) = get_json(
        state.clone(),
        "/api/v1/runs/fld-cancel/fields/mesh_3d_flux_heating",
    )
    .await;
    assert_eq!(status, StatusCode::GONE);
    assert_eq!(data["error_code"], "run_cancelled");
    assert!(data.get("mesh_3d_flux_heating").is_none());

    let ipc_err = run_field_list_payload(&state, "fld-cancel")
        .await
        .unwrap_err();
    assert_eq!(ipc_err.code(), "run_cancelled");
    let ipc_data_err = run_field_data_payload(&state, "fld-cancel", FIELD_MESH_3D_FLUX_HEATING)
        .await
        .unwrap_err();
    assert_eq!(ipc_data_err.code(), "run_cancelled");

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn temperature_unavailable_reason_on_eigenvalue_only_run() {
    let jobs = temp_jobs("temp");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder = JobFolder::initialize(&jobs, "fld-temp", &json!({"mode": "eigenvalue"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-temp", true);
    register(&state, "fld-temp", RunState::Completed, &folder.root).await;

    let (status, data) = get_json(
        state.clone(),
        "/api/v1/runs/fld-temp/fields/temperature_fields",
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(data["available"], false);
    assert_eq!(data["reason"], "requires coupled run (M5-T45)");
    assert!(data.get("temperature_fields").is_none());
    assert!(data.get("fuel").is_none());

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn temperature_fields_copied_as_written_when_present() {
    let jobs = temp_jobs("th");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder = JobFolder::initialize(&jobs, "fld-th", &json!({"mode": "coupled"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-th", true);
    let written = json!({
        "fuel": [{ "channel_id": "ch-1", "axial_zone": 0, "T_K": 900.0 }],
        "clad": [{ "channel_id": "ch-1", "axial_zone": 0, "T_K": 600.0 }],
        "coolant": [{ "channel_id": "ch-1", "axial_zone": 0, "T_K": 580.0 }],
        "structure": [{ "source": "declared_structure_temperature_K", "T_K": 560.0 }]
    });
    write_json(
        &folder.root.join("th_summary.json"),
        &json!({
            "accuracy_tier": "screening",
            "temperature_fields": written,
            "usable_for_final_margins": false,
            "margin_usability_reasons": ["fixture"],
            "validity_flags": [{ "flag": "out_of_validity_range" }]
        }),
    );
    register(&state, "fld-th", RunState::Completed, &folder.root).await;

    let (status, data) = get_json(
        state.clone(),
        "/api/v1/runs/fld-th/fields/temperature_fields",
    )
    .await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(data["available"], true);
    assert_eq!(data["source"], "th_summary.json");
    assert_eq!(data["temperature_fields"], written);
    assert_eq!(data["mapped_to_3d_positions"], false);
    assert_eq!(data["validity"]["usable_for_final_margins"], false);
    assert!(data["temperature_fields"]["fuel"][0].get("x_cm").is_none());

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn unknown_field_id_is_invalid_request() {
    let jobs = temp_jobs("unknown");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder =
        JobFolder::initialize(&jobs, "fld-unknown", &json!({"mode": "eigenvalue"})).unwrap();
    write_eigenvalue_job(&folder.root, "fld-unknown", true);
    register(&state, "fld-unknown", RunState::Completed, &folder.root).await;

    let (status, body) =
        get_json(state.clone(), "/api/v1/runs/fld-unknown/fields/not_a_field").await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(body["error_code"], "invalid_request");

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn missing_artifacts_are_not_ready() {
    let jobs = temp_jobs("pending");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder =
        JobFolder::initialize(&jobs, "fld-pending", &json!({"mode": "eigenvalue"})).unwrap();
    register(&state, "fld-pending", RunState::Running, &folder.root).await;

    let (status, body) = get_json(state.clone(), "/api/v1/runs/fld-pending/fields").await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert_eq!(body["error_code"], "result_not_ready");

    let _ = std::fs::remove_dir_all(&jobs);
}

/// Verifier path: set REACTOR_SIM_V2_JOB_DIR to a completed eigenvalue job folder.
/// Optional REACTOR_SIM_V2_RUN_ID defaults to the folder name.
#[test]
fn read_fields_from_real_job_folder_when_env_set() {
    let Ok(dir) = std::env::var("REACTOR_SIM_V2_JOB_DIR") else {
        return;
    };
    let job_dir = PathBuf::from(&dir);
    assert!(
        job_dir.is_dir(),
        "REACTOR_SIM_V2_JOB_DIR is not a directory: {}",
        dir
    );
    let run_id = std::env::var("REACTOR_SIM_V2_RUN_ID").unwrap_or_else(|_| {
        job_dir
            .file_name()
            .map(|n| n.to_string_lossy().to_string())
            .unwrap_or_else(|| "job".to_string())
    });
    let list = build_field_list_from_job_dir(&job_dir, &run_id).expect("field list");
    println!("{}", serde_json::to_string_pretty(&list).unwrap());
    if list["fields"][FIELD_MESH_3D_FLUX_HEATING]["available"] == true {
        let data =
            build_field_data_from_job_dir(&job_dir, &run_id, FIELD_MESH_3D_FLUX_HEATING).unwrap();
        let on_disk: Value = serde_json::from_str(
            &std::fs::read_to_string(job_dir.join("tally_summary.json")).unwrap(),
        )
        .unwrap();
        assert_eq!(
            data["mesh_3d_flux_heating"],
            on_disk["mesh_3d_flux_heating"]
        );
        println!(
            "mesh_3d_flux_heating copied exactly; flux unit = {}",
            data["units"]["flux"]
        );
    }
    let temp = build_field_data_from_job_dir(&job_dir, &run_id, FIELD_TEMPERATURE_FIELDS).unwrap();
    println!("{}", serde_json::to_string_pretty(&temp).unwrap());
}
