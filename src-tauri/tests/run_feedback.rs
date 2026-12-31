//! M3-T23: live run progress, result and plot-data payloads over the localhost API.
use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{
    api::{build_router, run_plot_data_payload, run_progress_payload, run_result_payload},
    jobs::{
        events::{append_event_jsonl, EventType, WorkerEvent},
        folder::JobFolder,
    },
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
        "reactor-sim-v2-feedback-{}-{}",
        tag,
        uuid::Uuid::new_v4().simple()
    ))
}

fn event(run_id: &str, ts: &str, kind: EventType, stage: &str, pct: f64, payload: Value) -> WorkerEvent {
    WorkerEvent {
        ts_utc: ts.to_string(),
        run_id: run_id.to_string(),
        event_type: kind,
        stage: stage.to_string(),
        progress_pct: pct,
        payload,
    }
}

async fn register(state: &AppState, run_id: &str, status: RunState, job_dir: &Path) {
    let record = RunRecord {
        run_id: run_id.to_string(),
        mode: "eigenvalue".to_string(),
        status,
        interrupted: false,
        failure_reason: None,
        created_at_utc: "2026-12-21T20:00:00Z".to_string(),
        updated_at_utc: "2026-12-21T20:00:00Z".to_string(),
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

/// Write a structured eigenvalue event stream shaped like physics/neutronics/runner.py.
fn write_running_events(events_path: &Path, run_id: &str) {
    let events = vec![
        event(
            run_id,
            "2026-12-21T20:00:00Z",
            EventType::StageStart,
            "eigenvalue",
            0.0,
            json!({"target_batches": 100, "inactive_batches": 20, "particles": 5000, "seed": 1, "library": "endfb80"}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:05Z",
            EventType::BatchUpdate,
            "eigenvalue",
            10.0,
            json!({"batch": 10, "total_batches": 100, "k_generation": 1.0211}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:05Z",
            EventType::EntropyUpdate,
            "eigenvalue",
            10.0,
            json!({"batch": 10, "shannon_entropy": 7.8125}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:20Z",
            EventType::BatchUpdate,
            "eigenvalue",
            40.0,
            json!({"batch": 40, "total_batches": 100, "k_generation": 1.0123, "keff_mean": 1.0155, "keff_std_dev": 0.0009}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:20Z",
            EventType::EntropyUpdate,
            "eigenvalue",
            40.0,
            json!({"batch": 40, "shannon_entropy": 7.9012}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:25Z",
            EventType::Heartbeat,
            "eigenvalue",
            40.0,
            json!({"elapsed_s": 25.0, "last_batch": 40, "threads": 16}),
        ),
        event(
            run_id,
            "2026-12-21T20:00:26Z",
            EventType::Warning,
            "eigenvalue",
            40.0,
            json!({"warning_code": "example_warning", "reason": "advisory warning recorded by the worker"}),
        ),
    ];
    for ev in &events {
        append_event_jsonl(events_path, ev).expect("append event");
    }
}

fn write_json(path: &Path, value: &Value) {
    std::fs::write(path, serde_json::to_string_pretty(value).unwrap()).unwrap();
}

fn write_completed_outputs(job_dir: &Path, run_id: &str) {
    write_json(
        &job_dir.join("result_summary.json"),
        &json!({
            "schema_version": "1.0.0",
            "run_id": run_id,
            "status": "completed",
            "verified": {"value": true, "reason": "Source converged and 6 sigma_k <= 0.0005"},
            "accuracy_tier": "verification",
            "keff": {"mean": 1.00241, "std_dev": 0.00008, "six_sigma": 0.00048},
            "shannon_entropy": {"per_batch": [7.1, 7.5, 7.8, 7.9], "source_converged": true},
            "provenance": {"solver": "openmc", "version": "0.16.0"}
        }),
    );
    write_json(
        &job_dir.join("tally_summary.json"),
        &json!({
            "schema_version": "1.0.0",
            "run_id": run_id,
            "proposed_uncertainty_thresholds": {
                "proposal_id": "tally_uncertainty_thresholds_v1",
                "enforcement": "advisory_warning_flags_and_badges_not_a_hard_gate_on_verified"
            },
            "radial_power_profile": {
                "unit": "W",
                "ring_count": 2,
                "rings": [
                    {"ring_index": 0, "r_inner_cm": 0.0, "r_outer_cm": 50.0, "r_center_cm": 25.0, "mean_bin_power": 12.0, "std_dev": 0.1, "relative_power": 1.2, "relative_std_dev": 0.01},
                    {"ring_index": 1, "r_inner_cm": 50.0, "r_outer_cm": 100.0, "r_center_cm": 75.0, "mean_bin_power": 8.0, "std_dev": 0.1, "relative_power": 0.8, "relative_std_dev": 0.01}
                ]
            },
            "axial_power_profile": {
                "unit": "W",
                "axial_zones": 2,
                "z_centers_cm": [-50.0, 50.0],
                "power": [9.0, 11.0],
                "std_dev": [0.1, 0.1],
                "relative_power": [0.9, 1.1],
                "relative_std_dev": [0.01, 0.01]
            },
            "flux_spectrum": {
                "group_structure_name": "CASMO-70",
                "group_count": 2,
                "energy_edges_eV": [1.0e-5, 0.625, 2.0e7],
                "flux_per_unit_lethargy": [0.3, 0.7],
                "flux_per_unit_lethargy_std_dev": [0.003, 0.007]
            },
            "peaking_and_hot_pin": {
                "usable_for_final_margins": true,
                "margin_usability_reason": "verified and source converged",
                "hot_pin_axial_lhgr": {"unit": "kW/m", "q_prime_kW_per_m": [10.0, 12.0]}
            }
        }),
    );
    write_json(
        &job_dir.join("entropy_plot_data.json"),
        &json!({
            "schema_version": "1.0.0",
            "criterion_id": "shannon_entropy_stationarity_v1",
            "batches": [1, 2, 3, 4],
            "entropy_float64": [7.1, 7.5, 7.8, 7.9],
            "inactive_end_batch": 2,
            "source_converged": true
        }),
    );
}

async fn get_json(state: AppState, uri: &str) -> (StatusCode, Value) {
    let resp = build_router(state)
        .oneshot(Request::builder().uri(uri).body(Body::empty()).unwrap())
        .await
        .unwrap();
    let status = resp.status();
    let bytes = resp.into_body().collect().await.unwrap().to_bytes();
    let value: Value = serde_json::from_slice(&bytes).unwrap_or(Value::Null);
    (status, value)
}

#[tokio::test]
async fn progress_is_read_from_events_jsonl() {
    let jobs = temp_jobs("progress");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder = JobFolder::initialize(&jobs, "fb-progress", &json!({"mode": "eigenvalue"})).unwrap();
    write_running_events(&folder.events_path, "fb-progress");
    // A misleading raw log line must never influence progress.
    std::fs::write(&folder.worker_log_path, "batch 99 k = 0.5 elapsed 9999\n").unwrap();
    register(&state, "fb-progress", RunState::Running, &folder.root).await;

    let (status, p) = get_json(state.clone(), "/api/v1/runs/fb-progress/progress").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(p["source"], "events.jsonl");
    assert_eq!(p["status"], "running");
    assert_eq!(p["current_stage"], "eigenvalue");
    assert_eq!(p["progress_pct"], 40.0);
    assert_eq!(p["elapsed_s"], 25.0);
    // ETA from elapsed and progress: 25 * 60 / 40 = 37.5 s
    assert_eq!(p["eta_s"], 37.5);
    assert_eq!(p["current_batch"], 40);
    assert_eq!(p["total_batches"], 100);
    assert_eq!(p["current_k_eff"]["value"], 1.0155);
    assert_eq!(p["current_k_eff"]["std_dev"], 0.0009);
    assert_eq!(p["current_k_eff"]["kind"], "cumulative_mean");
    assert_eq!(p["hardware_usage"]["threads"], 16);
    assert_eq!(p["queue_position"], 0);
    assert_eq!(p["warnings"].as_array().unwrap().len(), 1);
    assert_eq!(p["warnings"][0]["message"]["warning_code"], "example_warning");
    assert_eq!(p["errors"].as_array().unwrap().len(), 0);
    assert_eq!(p["cancelled"], false);

    // IPC uses the same payload builder.
    let ipc = run_progress_payload(&state, "fb-progress").await.unwrap();
    assert_eq!(ipc, p);

    let (status, snap) = get_json(state.clone(), "/api/v1/runs/fb-progress/events/snapshot?after=5").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(snap["event_count"], 7);
    assert_eq!(snap["events"].as_array().unwrap().len(), 2);
    assert_eq!(snap["events"][1]["event_type"], "warning");

    let (status, missing) = get_json(state.clone(), "/api/v1/runs/no-such-run/progress").await;
    assert_eq!(status, StatusCode::NOT_FOUND);
    assert_eq!(missing["error_code"], "run_not_found");

    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn queued_runs_report_queue_position() {
    let jobs = temp_jobs("queue");
    std::fs::create_dir_all(&jobs).unwrap();
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    for (id, created) in [("q-b", "2026-12-21T20:00:02Z"), ("q-a", "2026-12-21T20:00:01Z")] {
        let dir = jobs.join(id);
        std::fs::create_dir_all(&dir).unwrap();
        std::fs::write(dir.join("events.jsonl"), "").unwrap();
        register(&state, id, RunState::Queued, &dir).await;
        state.runs.write().await.get_mut(id).unwrap().created_at_utc = created.to_string();
    }
    let (_, a) = get_json(state.clone(), "/api/v1/runs/q-a/progress").await;
    let (_, b) = get_json(state.clone(), "/api/v1/runs/q-b/progress").await;
    assert_eq!(a["status"], "queued");
    assert_eq!(a["queue_position"], 1);
    assert_eq!(b["queue_position"], 2);
    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn result_payload_carries_keff_display_tier_and_verified_reason() {
    let jobs = temp_jobs("result");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder = JobFolder::initialize(&jobs, "fb-result", &json!({"mode": "eigenvalue"})).unwrap();
    write_running_events(&folder.events_path, "fb-result");
    register(&state, "fb-result", RunState::Running, &folder.root).await;

    let (status, pending) = get_json(state.clone(), "/api/v1/runs/fb-result/result").await;
    assert_eq!(status, StatusCode::CONFLICT);
    assert_eq!(pending["error_code"], "result_not_ready");

    write_completed_outputs(&folder.root, "fb-result");
    state.runs.write().await.get_mut("fb-result").unwrap().status = RunState::Completed;

    let (status, r) = get_json(state.clone(), "/api/v1/runs/fb-result/result").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(r["status"], "completed");
    assert_eq!(r["k_eff_display"]["k_eff"], 1.00241);
    assert_eq!(r["k_eff_display"]["sigma_k"], 0.00008);
    assert_eq!(r["k_eff_display"]["six_sigma_k"], 0.00048);
    assert_eq!(
        r["k_eff_display"]["display"],
        "1.002 (1 sigma = 8.0 pcm, 6 sigma = 48.0 pcm)"
    );
    assert_eq!(r["accuracy_tier"], "verification");
    assert_eq!(r["verified"], true);
    assert_eq!(r["verified_reason"], "Source converged and 6 sigma_k <= 0.0005");
    assert_eq!(r["provenance"]["run_id"], "fb-result");
    assert_eq!(
        r["tally_uncertainty_thresholds"]["enforcement"],
        "advisory_warning_flags_and_badges_not_a_hard_gate_on_verified"
    );
    assert_eq!(r["peaking_margin_usability"]["usable_for_final_margins"], true);
    assert_eq!(r["warnings"].as_array().unwrap().len(), 1);

    let ipc = run_result_payload(&state, "fb-result").await.unwrap();
    assert_eq!(ipc, r);
    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn plot_data_exposes_all_five_series() {
    let jobs = temp_jobs("plots");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());
    let folder = JobFolder::initialize(&jobs, "fb-plots", &json!({"mode": "eigenvalue"})).unwrap();
    write_running_events(&folder.events_path, "fb-plots");
    write_completed_outputs(&folder.root, "fb-plots");
    register(&state, "fb-plots", RunState::Completed, &folder.root).await;

    // Parent control sweep folder written by the serial job queue (not in the run table).
    let parent = jobs.join("fb-sweep");
    std::fs::create_dir_all(&parent).unwrap();
    std::fs::write(parent.join("events.jsonl"), "").unwrap();
    write_json(
        &parent.join("control_sweep_result.json"),
        &json!({
            "parent_job_id": "fb-sweep",
            "accuracy_tier": "verification",
            "worth_curves": [],
            "k_range_bar": {"k_low": 0.95, "k_high": 1.1},
            "shutdown_margin": {"n_minus_1_sdm": 0.031, "sigma_n_minus_1_sdm": 0.0004}
        }),
    );
    write_json(
        &parent.join("control_worth_curves_plot_data.json"),
        &json!({
            "parent_job_id": "fb-sweep",
            "accuracy_tier": "verification",
            "curves": [{
                "curve_id": "all_banks",
                "x_axis": {"field": "insertion_fraction", "unit": "fraction", "label": "Insertion fraction (0 = ARO, 1 = ARI)"},
                "integral_worth": {"y_label": "Integral control worth (dk/k, relative to ARO)", "points": [
                    {"x": 0.0, "y": 0.0, "sigma_y": 0.0},
                    {"x": 1.0, "y": -0.12, "sigma_y": 0.001}
                ]},
                "differential_worth": {"y_label": "Differential control worth", "points": [
                    {"x": 0.5, "y": -0.12, "sigma_y": 0.001}
                ]}
            }],
            "k_range_bar": {"k_eff_aro": 1.1, "k_eff_ari": 0.95, "k_low": 0.95, "k_high": 1.1, "criticality_bracketed": true}
        }),
    );

    let (status, p) = get_json(state.clone(), "/api/v1/runs/fb-plots/plots").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(p["export_formats"], json!(["svg", "png"]));
    let plots = &p["plots"];
    assert_eq!(plots["keff_by_batch"]["available"], true);
    assert_eq!(plots["keff_by_batch"]["points"].as_array().unwrap().len(), 2);
    assert_eq!(plots["keff_by_batch"]["points"][1]["keff_mean"], 1.0155);
    assert_eq!(plots["keff_by_batch"]["inactive_batches"], 20);
    assert_eq!(plots["shannon_entropy_by_batch"]["available"], true);
    assert_eq!(plots["shannon_entropy_by_batch"]["source"], "entropy_plot_data.json");
    assert_eq!(plots["shannon_entropy_by_batch"]["entropy_float64"][3], 7.9);
    assert_eq!(plots["power_profiles"]["radial"]["r_center_cm"], json!([25.0, 75.0]));
    assert_eq!(plots["power_profiles"]["radial"]["relative_power"], json!([1.2, 0.8]));
    assert_eq!(plots["power_profiles"]["axial"]["z_centers_cm"], json!([-50.0, 50.0]));
    assert_eq!(plots["power_profiles"]["hot_pin_axial_lhgr"]["unit"], "kW/m");
    assert_eq!(plots["flux_spectrum"]["energy_edges_eV"], json!([1.0e-5, 0.625, 2.0e7]));
    assert_eq!(plots["flux_spectrum"]["flux_per_unit_lethargy_std_dev"], json!([0.003, 0.007]));
    assert_eq!(plots["control_worth_curves"]["available"], false);

    let (status, sweep) = get_json(state.clone(), "/api/v1/runs/fb-sweep/plots/control_worth_curves").await;
    assert_eq!(status, StatusCode::OK);
    let cw = &sweep["plots"]["control_worth_curves"];
    assert_eq!(cw["available"], true);
    assert_eq!(cw["curves"][0]["integral_worth"]["points"][1]["y"], -0.12);
    assert_eq!(cw["k_range_bar"]["criticality_bracketed"], true);
    assert_eq!(cw["shutdown_margin"]["n_minus_1_sdm"], 0.031);
    assert!(sweep["plots"].get("flux_spectrum").is_none());

    let (status, bad) = get_json(state.clone(), "/api/v1/runs/fb-plots/plots/not_a_plot").await;
    assert_eq!(status, StatusCode::BAD_REQUEST);
    assert_eq!(bad["error_code"], "invalid_request");

    let ipc = run_plot_data_payload(&state, "fb-plots", None).await.unwrap();
    assert_eq!(ipc, p);
    let _ = std::fs::remove_dir_all(&jobs);
}

#[tokio::test]
async fn cancel_discards_results_and_refuses_result_and_plot_payloads() {
    let jobs = temp_jobs("cancel");
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs.clone());

    let post = build_router(state.clone())
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs")
                .header("content-type", "application/json")
                .body(Body::from(r#"{"mode":"checkpoint_loop","run_id":"fb-cancel"}"#))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(post.status(), StatusCode::CREATED);
    let job_dir = jobs.join("fb-cancel");

    // Simulate partial outputs present when the user cancels.
    write_completed_outputs(&job_dir, "fb-cancel");
    write_json(&job_dir.join("control_sweep_result.json"), &json!({"partial": true}));
    std::fs::write(job_dir.join("openmc_xml").join("statepoint.10.h5"), b"partial").unwrap();

    let cancel = build_router(state.clone())
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/runs/fb-cancel/cancel")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(cancel.status(), StatusCode::OK);

    for name in [
        "result_summary.json",
        "tally_summary.json",
        "entropy_plot_data.json",
        "control_sweep_result.json",
    ] {
        assert!(!job_dir.join(name).exists(), "{} must be discarded on cancel", name);
    }
    assert!(!job_dir.join("openmc_xml").join("statepoint.10.h5").exists());
    assert!(job_dir.join("events.jsonl").exists());
    assert!(job_dir.join("provenance.json").exists());

    let (status, progress) = get_json(state.clone(), "/api/v1/runs/fb-cancel/progress").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(progress["status"], "cancelled");
    assert_eq!(progress["cancelled"], true);
    assert_eq!(progress["results_discarded"], true);

    // Even if stale files reappear, a cancelled run never returns them.
    write_completed_outputs(&job_dir, "fb-cancel");
    let (status, result) = get_json(state.clone(), "/api/v1/runs/fb-cancel/result").await;
    assert_eq!(status, StatusCode::GONE);
    assert_eq!(result["error_code"], "run_cancelled");
    assert_eq!(result["status"], "cancelled");
    assert!(result.get("k_eff_display").is_none());

    let (status, plots) = get_json(state.clone(), "/api/v1/runs/fb-cancel/plots").await;
    assert_eq!(status, StatusCode::GONE);
    assert_eq!(plots["error_code"], "run_cancelled");
    assert!(plots.get("plots").is_none());

    let ipc_err = run_result_payload(&state, "fb-cancel").await.unwrap_err();
    assert_eq!(ipc_err.code(), "run_cancelled");
    let ipc_plot_err = run_plot_data_payload(&state, "fb-cancel", None).await.unwrap_err();
    assert_eq!(ipc_plot_err.code(), "run_cancelled");
    let _ = std::fs::remove_dir_all(&jobs);
}
