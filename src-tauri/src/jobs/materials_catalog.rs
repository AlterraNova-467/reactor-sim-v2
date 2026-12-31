//! Read-only cited materials catalog exposure (M5-T43).
//!
//! Calls `physics.materials.catalog.load_all_materials` and `load_material`.
//! Catalog values and citations are passed through unchanged. Missing UI
//! fields are emitted as JSON null.

use serde_json::{json, Value};
use std::path::Path;

use super::python_rpc::{invoke_python_json, PythonRpcError};

const CATALOG_SCRIPT: &str = r#"
import json
import sys

from physics.materials.catalog import load_all_materials, load_material

UI_FIELDS = (
    ("id", "material_id"),
    ("material_id", "material_id"),
    ("name", "name"),
    ("category", "category"),
    ("density", "nominal_density_g_cm3"),
    ("nominal_density_g_cm3", "nominal_density_g_cm3"),
    ("composition", "isotopics_or_composition"),
    ("isotopics_or_composition", "isotopics_or_composition"),
    ("source_citation", "source_citation"),
    ("source_page_or_table", "source_page_or_table"),
    ("date_added", "date_added"),
    ("verified_by", "verified_by"),
)


def project(rec):
    out = {}
    for dest, src in UI_FIELDS:
        out[dest] = rec[src] if src in rec else None
    out["record"] = rec
    out["read_only"] = True
    return out


def emit(payload, code=0):
    sys.stdout.write(json.dumps(payload) + "\n")
    raise SystemExit(code)


try:
    req = json.load(sys.stdin)
except Exception as exc:
    emit({"ok": False, "error": f"catalog request JSON is invalid: {exc}", "error_code": "invalid_request"}, 2)

if not isinstance(req, dict):
    emit({"ok": False, "error": "catalog request JSON must be an object", "error_code": "invalid_request"}, 2)

command = req.get("command")
try:
    if command == "list":
        catalog = load_all_materials()
        materials = [project(catalog[mid]) for mid in sorted(catalog)]
        emit({
            "ok": True,
            "read_only": True,
            "material_count": len(materials),
            "materials": materials,
        })
    if command == "get":
        material_id = req.get("material_id")
        if not isinstance(material_id, str) or not material_id.strip():
            emit({"ok": False, "error": "material_id is required", "error_code": "invalid_request"}, 2)
        try:
            rec = load_material(material_id)
        except KeyError:
            emit({
                "ok": False,
                "error": f"Material {material_id!r} not found in catalog",
                "error_code": "material_not_found",
                "material_id": material_id,
            }, 2)
        payload = project(rec)
        payload["ok"] = True
        emit(payload)
    emit({"ok": False, "error": "command must be list or get", "error_code": "invalid_request"}, 2)
except SystemExit:
    raise
except Exception as exc:
    emit({"ok": False, "error": str(exc), "error_code": "python_failure"}, 2)
"#;

#[derive(Debug, Clone)]
pub struct CatalogError {
    pub error: String,
    pub error_code: String,
    pub material_id: Option<String>,
}

impl CatalogError {
    pub fn http_status(&self) -> u16 {
        match self.error_code.as_str() {
            "invalid_request" => 400,
            "material_not_found" => 404,
            _ => 500,
        }
    }

    pub fn to_body(&self) -> Value {
        json!({
            "error": self.error,
            "error_code": self.error_code,
            "material_id": self.material_id,
            "read_only": true,
        })
    }

    pub fn to_ipc_string(&self) -> String {
        serde_json::to_string(&self.to_body()).unwrap_or_else(|_| self.error.clone())
    }
}

impl From<PythonRpcError> for CatalogError {
    fn from(err: PythonRpcError) -> Self {
        Self {
            error: err.error,
            error_code: err.error_code,
            material_id: None,
        }
    }
}

pub fn is_valid_material_id(material_id: &str) -> bool {
    let trimmed = material_id.trim();
    !trimmed.is_empty()
        && !trimmed.contains("..")
        && !trimmed.contains('/')
        && !trimmed.contains('\\')
        && trimmed
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || c == '.' || c == '_' || c == '-')
}

pub fn list_materials(repo_root: &Path) -> Result<Value, CatalogError> {
    invoke_python_json(repo_root, CATALOG_SCRIPT, &json!({ "command": "list" })).map_err(Into::into)
}

pub fn get_material(repo_root: &Path, material_id: &str) -> Result<Value, CatalogError> {
    if !is_valid_material_id(material_id) {
        return Err(CatalogError {
            error: format!("invalid material_id: {material_id}"),
            error_code: "invalid_request".to_string(),
            material_id: Some(material_id.to_string()),
        });
    }
    match invoke_python_json(
        repo_root,
        CATALOG_SCRIPT,
        &json!({ "command": "get", "material_id": material_id }),
    ) {
        Ok(payload) => Ok(payload),
        Err(err) => Err(CatalogError {
            error: err.error,
            error_code: err.error_code,
            material_id: Some(material_id.to_string()),
        }),
    }
}
