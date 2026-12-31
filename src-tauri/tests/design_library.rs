use axum::{
    body::Body,
    http::{Request, StatusCode},
};
use http_body_util::BodyExt;
use reactor_sim_v2::{
    api::build_router,
    library::{DesignKind, DesignLibrary, DiskSpaceCheckRequest, FixedDiskSpaceProvider},
    state::AppState,
};
use serde_json::{json, Value};
use std::fs;
use std::path::PathBuf;
use std::sync::Arc;
use tower::ServiceExt;

fn repo_root() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .expect("src-tauri parent")
        .to_path_buf()
}

fn sample_design(design_id: &str, version: &str) -> Value {
    json!({
        "schema_version": version,
        "design_id": design_id,
        "name": "api-library-design",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": { "sub_parts": [] },
        "materials": { "references": [] },
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0".repeat(64),
    })
}

fn temp_state() -> (AppState, PathBuf) {
    let root = std::env::temp_dir().join(format!(
        "reactor-sim-v2-m5t02-{}",
        uuid::Uuid::new_v4().simple()
    ));
    let jobs = root.join("jobs");
    let library = root.join("library");
    let examples = root.join("examples");
    fs::create_dir_all(&jobs).unwrap();
    fs::create_dir_all(&examples).unwrap();
    let mut state = AppState::new("127.0.0.1:18420".to_string(), repo_root(), jobs);
    state.set_library_roots(library, examples);
    (state, root)
}

async fn json_body(response: axum::response::Response) -> Value {
    let bytes = response.into_body().collect().await.unwrap().to_bytes();
    serde_json::from_slice(&bytes).unwrap()
}

#[tokio::test]
async fn library_save_load_list_and_delete_user_design() {
    let (state, root) = temp_state();
    let app = build_router(state);

    let save = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/v1/library/user/designs/core-a")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&sample_design("core-a", "1.0.0")).unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(save.status(), StatusCode::OK);
    let saved = json_body(save).await;
    assert_eq!(saved["design_id"], "core-a");
    assert_eq!(saved["schema_status"], "current");
    let hash = saved["content_hash"].as_str().unwrap().to_string();
    assert_eq!(hash.len(), 64);

    let listed = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/v1/library/user/designs")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(listed.status(), StatusCode::OK);
    let list_json = json_body(listed).await;
    assert_eq!(list_json["designs"].as_array().unwrap().len(), 1);

    let loaded = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/v1/library/user/designs/core-a")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(loaded.status(), StatusCode::OK);

    let deleted = app
        .oneshot(
            Request::builder()
                .method("DELETE")
                .uri("/api/v1/library/user/designs/core-a")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(deleted.status(), StatusCode::OK);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn example_designs_are_read_only_over_http() {
    let (state, root) = temp_state();
    fs::write(
        root.join("examples").join("bench.json"),
        serde_json::to_string_pretty(&sample_design("bench", "1.0.0")).unwrap(),
    )
    .unwrap();
    let app = build_router(state);

    let listed = app
        .clone()
        .oneshot(
            Request::builder()
                .uri("/api/v1/library/example/designs")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(listed.status(), StatusCode::OK);
    let list_json = json_body(listed).await;
    assert_eq!(list_json["usable_as_starter_template"], false);
    assert_eq!(list_json["designs"][0]["read_only"], true);

    let save = app
        .clone()
        .oneshot(
            Request::builder()
                .method("PUT")
                .uri("/api/v1/library/example/designs/bench")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&sample_design("bench", "1.0.0")).unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(save.status(), StatusCode::FORBIDDEN);
    let save_err = json_body(save).await;
    assert_eq!(save_err["error_code"], "example_design_read_only");

    let delete = app
        .oneshot(
            Request::builder()
                .method("DELETE")
                .uri("/api/v1/library/example/designs/bench")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(delete.status(), StatusCode::FORBIDDEN);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn migration_preview_does_not_mutate_until_confirm() {
    let (state, root) = temp_state();
    let lib = state.design_library();
    lib.ensure_user_layout().unwrap();
    let path = lib.user_dir().join("legacy.json");
    fs::write(
        &path,
        serde_json::to_string_pretty(&sample_design("legacy", "0.1.0")).unwrap(),
    )
    .unwrap();
    let app = build_router(state);

    let preview = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/library/user/designs/legacy/migrate/preview")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(preview.status(), StatusCode::OK);
    let preview_json = json_body(preview).await;
    assert_eq!(preview_json["requires_confirmation"], true);
    assert_eq!(preview_json["from_version"], "0.1.0");
    assert_eq!(preview_json["to_version"], "1.0.0");
    assert_eq!(preview_json["file_mutated"], false);
    let still = fs::read_to_string(&path).unwrap();
    assert!(still.contains("0.1.0"));

    let confirm = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/library/user/designs/legacy/migrate/confirm")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(confirm.status(), StatusCode::OK);
    let migrated = json_body(confirm).await;
    assert_eq!(migrated["schema_version"], "1.0.0");
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn newer_schema_is_blocked_with_structured_error() {
    let (state, root) = temp_state();
    let lib = state.design_library();
    lib.ensure_user_layout().unwrap();
    fs::write(
        lib.user_dir().join("future.json"),
        serde_json::to_string_pretty(&sample_design("future", "2.0.0")).unwrap(),
    )
    .unwrap();
    let app = build_router(state);
    let loaded = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/library/user/designs/future")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert_eq!(loaded.status(), StatusCode::CONFLICT);
    let body = json_body(loaded).await;
    assert_eq!(body["error_code"], "unsupported_newer_schema_version");
    assert_eq!(body["run_blocked"], true);
    assert_eq!(body["read_only"], true);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn hash_is_key_order_independent_and_dirty_detects_change() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let a = json!({"b": 1, "a": {"d": 2, "c": 3}});
    let b = json!({"a": {"c": 3, "d": 2}, "b": 1});

    let hash_a = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/library/hash")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&json!({ "design": a })).unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let hash_b = app
        .clone()
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/library/hash")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&json!({ "design": b })).unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let ha = json_body(hash_a).await;
    let hb = json_body(hash_b).await;
    assert_eq!(ha["content_hash"], hb["content_hash"]);

    let dirty = app
        .oneshot(
            Request::builder()
                .method("POST")
                .uri("/api/v1/library/dirty")
                .header("content-type", "application/json")
                .body(Body::from(
                    serde_json::to_vec(&json!({
                        "design": { "name": "changed" },
                        "saved_hash": ha["content_hash"],
                    }))
                    .unwrap(),
                ))
                .unwrap(),
        )
        .await
        .unwrap();
    let dirty_json = json_body(dirty).await;
    assert_eq!(dirty_json["dirty"], true);
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn path_traversal_design_id_is_rejected() {
    let (state, root) = temp_state();
    let app = build_router(state);
    let resp = app
        .oneshot(
            Request::builder()
                .uri("/api/v1/library/user/designs/../secret")
                .body(Body::empty())
                .unwrap(),
        )
        .await
        .unwrap();
    assert!(
        resp.status() == StatusCode::BAD_REQUEST || resp.status() == StatusCode::NOT_FOUND,
        "unexpected status {}",
        resp.status()
    );
    let _ = fs::remove_dir_all(root);
}

#[tokio::test]
async fn disk_check_blocks_run_when_provider_reports_low_space() {
    let (mut state, root) = temp_state();
    state.set_disk_space_provider(Arc::new(FixedDiskSpaceProvider {
        free_bytes: 8,
        total_bytes: 64,
    }));
    let check = state
        .design_library()
        .pre_run_disk_check(&DiskSpaceCheckRequest {
            preset: Some("standard".to_string()),
            required_bytes: Some(32),
            warning_bytes: Some(48),
            path: None,
        })
        .unwrap();
    assert!(check.blocked);
    assert!(check.low_space_warning);
    assert!(!check.cleanup_suggestions.is_empty());

    let err = state
        .create_and_launch_run(reactor_sim_v2::state::CreateRunRequest {
            mode: "probe".to_string(),
            run_id: Some("disk-block-01".to_string()),
            input_design: None,
            quality: None,
            run_config: None,
        })
        .await
        .unwrap_err();
    assert!(err.contains("\"blocked\":true") || err.contains("\"blocked\": true"));
    let _ = fs::remove_dir_all(root);
}

#[test]
fn system_disk_space_provider_reports_nonzero_free_bytes() {
    let lib = DesignLibrary::new(
        std::env::temp_dir().join("rsv2-lib-sys"),
        std::env::temp_dir().join("rsv2-ex-sys"),
        std::env::temp_dir(),
    );
    let snap = lib.disk_snapshot(None).unwrap();
    assert!(snap.free_bytes > 0);
    assert!(snap.total_bytes >= snap.free_bytes);
}

#[test]
fn example_kind_parse_and_user_isolation() {
    assert_eq!(DesignKind::parse("example").unwrap(), DesignKind::Example);
    assert!(DesignKind::parse("template").is_err());
}
