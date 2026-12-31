use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{
    api::build_router,
    jobs::{materials_catalog, prerun_gate},
    state::AppState,
};
use serde_json::{json, Value};
use std::fs;
use std::path::PathBuf;
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

fn temp_state() -> (AppState, PathBuf) {
    let root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-m5t43-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let jobs = root.join("jobs");
    fs::create_dir_all(&jobs).unwrap();
    let state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs);
    (state, root)
}

async fn json_body(response: axum::response::Response) -> Value {
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    serde_json::from_slice(&bytes).unwrap()
}

fn catalog_uo2_from_disk() -> Value {
    let path = repo_root().join("data/materials/fuels/uo2.json");
    serde_json::from_str(&fs::read_to_string(path).unwrap()).unwrap()
}

#[tokio::test]
async fn materials_list_returns_cited_catalog_records() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/materials")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["read_only"], true);
    let materials = body["materials"].as_array().expect("materials array");
    assert_eq!(body["material_count"], materials.len() as u64);
    assert!(materials.len() >= 67);
    let uo2 = materials
        .iter()
        .find(|item| item["material_id"] == "fuel.uo2")
        .expect("fuel.uo2");
    let disk = catalog_uo2_from_disk();
    assert_eq!(uo2["id"], "fuel.uo2");
    assert_eq!(uo2["name"], disk["name"]);
    assert_eq!(uo2["category"], disk["category"]);
    assert_eq!(uo2["density"], disk["nominal_density_g_cm3"]);
    assert_eq!(uo2["composition"], disk["isotopics_or_composition"]);
    assert_eq!(uo2["source_citation"], disk["source_citation"]);
    assert_eq!(uo2["source_page_or_table"], disk["source_page_or_table"]);
    assert_eq!(uo2["date_added"], disk["date_added"]);
    assert_eq!(uo2["record"], disk);
    assert_eq!(uo2["read_only"], true);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn materials_get_by_id_returns_one_record() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/materials/fuel.uo2")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    let disk = catalog_uo2_from_disk();
    assert_eq!(body["material_id"], "fuel.uo2");
    assert_eq!(body["record"], disk);
    assert_eq!(body["source_citation"], disk["source_citation"]);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn materials_get_unknown_id_returns_not_found() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/materials/fuel.does_not_exist")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::NOT_FOUND);
    let body = json_body(response).await;
    assert_eq!(body["error_code"], "material_not_found");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn materials_get_rejects_path_traversal() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/materials/..%2Fuo2")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let _ = fs::remove_dir_all(root);
}

#[test]
fn catalog_helpers_match_python_loader_ids() {
    let listed = materials_catalog::list_materials(&repo_root()).expect("list catalog");
    let ids: Vec<&str> = listed["materials"]
        .as_array()
        .unwrap()
        .iter()
        .map(|item| item["material_id"].as_str().unwrap())
        .collect();
    assert!(ids.contains(&"fuel.uo2"));
    assert!(ids.contains(&"coolant.h2o"));
    let got = materials_catalog::get_material(&repo_root(), "coolant.h2o").expect("get h2o");
    assert_eq!(got["material_id"], "coolant.h2o");
}

fn gate_runtime_available() -> bool {
    let design = json!({
        "archetype": "square_pin_lattice",
        "sub_parts": [],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [[""]]
        }
    });
    prerun_gate::validate_design(&repo_root(), &design).is_ok()
}

#[tokio::test]
async fn prerun_validate_rejects_non_object_design() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/prerun/validate")
                .header("content-type", "application/json")
                .body(Body::from("[]"))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::BAD_REQUEST);
    let body = json_body(response).await;
    assert_eq!(body["error_code"], "invalid_request");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
#[ignore = "requires OpenMC import and nuclear data cross_sections.xml; verify on the laptop worker"]
async fn prerun_validate_blank_cell_design_uses_existing_gate() {
    if !gate_runtime_available() {
        panic!(
            "existing run_prerun_gate needs OpenMC import and nuclear data \
             cross_sections.xml; this ignored test is for the laptop worker"
        );
    }
    let (state, root) = temp_state();
    let app = build_router(state);
    let design = json!({
        "archetype": "square_pin_lattice",
        "sub_parts": [
            {
                "component_id": "fuel_pin",
                "name": "Fuel Pin",
                "kind": "pin",
                "shape": "circular",
                "geometry": {"outer_radius_cm": 0.4},
                "material_id": "fuel.uo2"
            }
        ],
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "coolant_material_id": "coolant.h2o",
            "map": [["fuel_pin", ""], ["fuel_pin", "fuel_pin"]]
        }
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/prerun/validate")
                .header("content-type", "application/json")
                .body(Body::from(design.to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::OK);
    let body = json_body(response).await;
    assert_eq!(body["run_blocked"], true);
    let findings = body["findings"].as_array().expect("findings");
    let blank = findings
        .iter()
        .find(|item| item["code"] == "UNDEFINED_BLANK_CELLS")
        .expect("blank-cell finding from existing gate");
    assert_eq!(blank["severity"], "hard_block");
    assert_eq!(blank["gate_severity"], "error");
    assert!(blank["quick_fix"]["suggested_fix"].as_str().unwrap().len() > 0);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn prerun_validate_reports_runtime_gap_when_gate_cannot_start() {
    if gate_runtime_available() {
        return;
    }
    let (state, root) = temp_state();
    let app = build_router(state);
    let design = json!({
        "archetype": "square_pin_lattice",
        "archetype_config": {"pitch_cm": 1.26, "map": [["fuel_pin"]]},
        "sub_parts": []
    });
    let response = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/prerun/validate")
                .header("content-type", "application/json")
                .body(Body::from(json!({ "input_design": design }).to_string()))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(response.status(), StatusCode::SERVICE_UNAVAILABLE);
    let body = json_body(response).await;
    assert_eq!(body["error_code"], "gate_runtime_unavailable");
    let _ = fs::remove_dir_all(root);
}
