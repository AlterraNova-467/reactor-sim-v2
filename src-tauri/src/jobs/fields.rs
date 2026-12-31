//! M5-T41: read-only 3D result field exposure from a completed job folder.
//!
//! Values, units, mesh definition, uncertainties, normalization and validity
//! flags are copied from files written by the physics worker. Missing artifacts
//! stay absent with an unavailable reason. Nothing is zero-filled, resampled,
//! interpolated, or mapped onto 3D positions (OQ-7 remains open).
//! Cancelled runs never return field payloads.

use serde_json::{json, Map, Value};
use std::path::Path;

use crate::jobs::feedback::{
    cancelled_error, detect_cancelled, infer_status_from_events, insert_opt, read_events_strict,
    read_json_if_exists, status_label, FeedbackError, LocatedRun,
};
use crate::jobs::m4_results::{FILE_RESULT_SUMMARY, FILE_TH_SUMMARY};

pub const FILE_TALLY_SUMMARY: &str = "tally_summary.json";

pub const FIELD_MESH_3D_FLUX_HEATING: &str = "mesh_3d_flux_heating";
pub const FIELD_TEMPERATURE_FIELDS: &str = "temperature_fields";

pub const FIELD_IDS: [&str; 2] = [FIELD_MESH_3D_FLUX_HEATING, FIELD_TEMPERATURE_FIELDS];

/// Exact reason required when an eigenvalue-only job folder has no temperature field.
pub const TEMPERATURE_REQUIRES_COUPLED_RUN: &str = "requires coupled run (M5-T45)";

const MESH_ABSENT_NO_TALLY: &str = "tally_summary.json is not available";
const MESH_ABSENT_NO_MESH: &str = "tally_summary.json has no mesh_3d_flux_heating";

fn field_unavailable(reason: &str) -> Value {
    json!({ "available": false, "reason": reason })
}

fn run_status(
    run: &LocatedRun,
    events: &[crate::jobs::events::WorkerEvent],
    summary: Option<&Value>,
) -> String {
    status_label(run.status)
        .or_else(|| {
            summary
                .and_then(|s| s.get("status"))
                .and_then(|v| v.as_str())
                .map(|s| s.to_string())
        })
        .unwrap_or_else(|| infer_status_from_events(events, false))
}

fn refuse_if_cancelled(
    run: &LocatedRun,
) -> Result<Vec<crate::jobs::events::WorkerEvent>, FeedbackError> {
    let events = read_events_strict(&run.job_dir.join("events.jsonl"))?;
    if detect_cancelled(run, &events) {
        return Err(cancelled_error(&run.run_id, "fields"));
    }
    if let Some(summary) = read_json_if_exists(&run.job_dir.join(FILE_RESULT_SUMMARY))? {
        if summary.get("status").and_then(|v| v.as_str()) == Some("cancelled") {
            return Err(cancelled_error(&run.run_id, "fields"));
        }
    }
    Ok(events)
}

fn artifacts_present(job_dir: &Path) -> Result<bool, FeedbackError> {
    if read_json_if_exists(&job_dir.join(FILE_TALLY_SUMMARY))?.is_some() {
        return Ok(true);
    }
    if read_json_if_exists(&job_dir.join(FILE_RESULT_SUMMARY))?.is_some() {
        return Ok(true);
    }
    if read_json_if_exists(&job_dir.join(FILE_TH_SUMMARY))?.is_some() {
        return Ok(true);
    }
    Ok(false)
}

/// Copy validity flags that already exist on the tally or result summary.
/// Absent flags stay absent.
fn copy_validity_flags(tally: Option<&Value>, summary: Option<&Value>) -> Map<String, Value> {
    let mut flags = Map::new();
    if let Some(t) = tally {
        insert_opt(&mut flags, "accuracy_tier", t.get("accuracy_tier").cloned());
        insert_opt(&mut flags, "verified", t.get("verified").cloned());
        insert_opt(
            &mut flags,
            "proposed_uncertainty_thresholds",
            t.get("proposed_uncertainty_thresholds").cloned(),
        );
        insert_opt(&mut flags, "warnings", t.get("warnings").cloned());
        if let Some(p) = t.get("peaking_and_hot_pin") {
            insert_opt(
                &mut flags,
                "usable_for_final_margins",
                p.get("usable_for_final_margins").cloned(),
            );
            insert_opt(
                &mut flags,
                "margin_usability_reason",
                p.get("margin_usability_reason").cloned(),
            );
        }
    }
    if let Some(s) = summary {
        if !flags.contains_key("accuracy_tier") {
            insert_opt(&mut flags, "accuracy_tier", s.get("accuracy_tier").cloned());
        }
        if !flags.contains_key("verified") {
            insert_opt(&mut flags, "verified", s.get("verified").cloned());
        }
        insert_opt(
            &mut flags,
            "verified_reason",
            s.get("verified")
                .and_then(|v| v.get("reason"))
                .cloned()
                .or_else(|| s.get("verified_reason").cloned()),
        );
        insert_opt(
            &mut flags,
            "source_converged",
            s.get("shannon_entropy")
                .and_then(|e| e.get("source_converged"))
                .cloned(),
        );
    }
    flags
}

fn mesh_units(mesh_field: &Value) -> Map<String, Value> {
    let mut units = Map::new();
    insert_opt(
        &mut units,
        "flux",
        mesh_field.get("flux").and_then(|f| f.get("unit")).cloned(),
    );
    insert_opt(
        &mut units,
        "fission_power",
        mesh_field
            .get("fission_power")
            .and_then(|f| f.get("unit"))
            .cloned(),
    );
    insert_opt(
        &mut units,
        "heating_local",
        mesh_field
            .get("heating_local")
            .and_then(|f| f.get("unit"))
            .cloned(),
    );
    units
}

/// Mesh metadata copied from the written mesh object. Voxel edge lengths are
/// not computed: tallies.py writes voxel_volume_cm3 and the edge arrays.
fn mesh_metadata(mesh: &Value) -> Value {
    let mut meta = Map::new();
    insert_opt(
        &mut meta,
        "dimension_xyz",
        mesh.get("dimension_xyz").cloned(),
    );
    insert_opt(&mut meta, "shape_zyx", mesh.get("shape_zyx").cloned());
    insert_opt(&mut meta, "index_order", mesh.get("index_order").cloned());
    insert_opt(
        &mut meta,
        "lower_left_cm",
        mesh.get("lower_left_cm").cloned(),
    );
    insert_opt(
        &mut meta,
        "upper_right_cm",
        mesh.get("upper_right_cm").cloned(),
    );
    insert_opt(
        &mut meta,
        "voxel_volume_cm3",
        mesh.get("voxel_volume_cm3").cloned(),
    );
    insert_opt(&mut meta, "x_edges_cm", mesh.get("x_edges_cm").cloned());
    insert_opt(&mut meta, "y_edges_cm", mesh.get("y_edges_cm").cloned());
    insert_opt(&mut meta, "z_edges_cm", mesh.get("z_edges_cm").cloned());
    // tallies.py does not write a named coordinate_frame. The mesh coordinates
    // are the centimetre Cartesian values already stored on the mesh object.
    if let Some(frame) = mesh.get("coordinate_frame") {
        meta.insert("coordinate_frame".to_string(), frame.clone());
    } else {
        meta.insert("coordinate_frame_written".to_string(), Value::from(false));
        meta.insert(
            "coordinate_frame_reason".to_string(),
            Value::from(
                "tallies.py does not write a coordinate_frame field; mesh coordinates are the centimetre Cartesian values in lower_left_cm, upper_right_cm and the edge arrays",
            ),
        );
    }
    if mesh.get("voxel_size_cm").is_none() {
        meta.insert("voxel_size_written".to_string(), Value::from(false));
        meta.insert(
            "voxel_size_reason".to_string(),
            Value::from(
                "tallies.py writes voxel_volume_cm3 and x/y/z_edges_cm; a separate voxel_size_cm is not written and is not computed here",
            ),
        );
    } else {
        insert_opt(
            &mut meta,
            "voxel_size_cm",
            mesh.get("voxel_size_cm").cloned(),
        );
    }
    Value::Object(meta)
}

struct LocatedTemperatureFields {
    fields: Value,
    source: &'static str,
    th_summary: Option<Value>,
}

fn locate_temperature_fields(
    job_dir: &Path,
    summary: Option<&Value>,
) -> Result<Option<LocatedTemperatureFields>, FeedbackError> {
    if let Some(th) = read_json_if_exists(&job_dir.join(FILE_TH_SUMMARY))? {
        if let Some(fields) = th.get("temperature_fields") {
            return Ok(Some(LocatedTemperatureFields {
                fields: fields.clone(),
                source: FILE_TH_SUMMARY,
                th_summary: Some(th),
            }));
        }
    }
    if let Some(s) = summary {
        if let Some(th) = s.get("th_summary") {
            if let Some(fields) = th.get("temperature_fields") {
                return Ok(Some(LocatedTemperatureFields {
                    fields: fields.clone(),
                    source: FILE_RESULT_SUMMARY,
                    th_summary: Some(th.clone()),
                }));
            }
        }
        if let Some(fields) = s.get("temperature_fields") {
            return Ok(Some(LocatedTemperatureFields {
                fields: fields.clone(),
                source: FILE_RESULT_SUMMARY,
                th_summary: None,
            }));
        }
    }
    Ok(None)
}

fn copy_th_validity(th: Option<&Value>) -> Map<String, Value> {
    let mut flags = Map::new();
    let Some(th) = th else {
        return flags;
    };
    for key in [
        "accuracy_tier",
        "usable_for_final_margins",
        "margin_usability_reasons",
        "unvalidated_loop_solver",
        "validity_flags",
        "flags",
        "usable_for_final_margins_reason",
        "out_of_validity_range",
    ] {
        insert_opt(&mut flags, key, th.get(key).cloned());
    }
    flags
}

fn mesh_list_entry(tally: Option<&Value>, summary: Option<&Value>) -> Value {
    let Some(tally) = tally else {
        return field_unavailable(MESH_ABSENT_NO_TALLY);
    };
    let Some(mesh_field) = tally.get(FIELD_MESH_3D_FLUX_HEATING) else {
        return field_unavailable(MESH_ABSENT_NO_MESH);
    };
    let mut entry = Map::new();
    entry.insert("available".to_string(), Value::from(true));
    entry.insert("source".to_string(), Value::from(FILE_TALLY_SUMMARY));
    entry.insert(
        "field_id".to_string(),
        Value::from(FIELD_MESH_3D_FLUX_HEATING),
    );
    if let Some(mesh) = mesh_field.get("mesh") {
        entry.insert("mesh".to_string(), mesh_metadata(mesh));
    }
    let units = mesh_units(mesh_field);
    if !units.is_empty() {
        entry.insert("units".to_string(), Value::Object(units));
    }
    insert_opt(
        &mut entry,
        "normalization",
        tally.get("normalization").cloned(),
    );
    let validity = copy_validity_flags(Some(tally), summary);
    if !validity.is_empty() {
        entry.insert("validity".to_string(), Value::Object(validity));
    }
    // Uncertainties live on each vector field as std_dev; list metadata records
    // whether those arrays are present without copying the full data.
    let mut uncertainty_present = Map::new();
    for key in ["flux", "fission_power", "heating_local"] {
        let present = mesh_field
            .get(key)
            .and_then(|f| f.get("std_dev"))
            .map(|v| v.is_array())
            .unwrap_or(false);
        uncertainty_present.insert(key.to_string(), Value::from(present));
    }
    entry.insert(
        "uncertainty_std_dev_present".to_string(),
        Value::Object(uncertainty_present),
    );
    Value::Object(entry)
}

fn temperature_list_entry(located: Option<&LocatedTemperatureFields>) -> Value {
    let Some(located) = located else {
        return field_unavailable(TEMPERATURE_REQUIRES_COUPLED_RUN);
    };
    let fields = &located.fields;
    let source = located.source;
    let th = &located.th_summary;
    let mut entry = Map::new();
    entry.insert("available".to_string(), Value::from(true));
    entry.insert("source".to_string(), Value::from(source));
    entry.insert(
        "field_id".to_string(),
        Value::from(FIELD_TEMPERATURE_FIELDS),
    );
    // Channel records are copied as written. They are not mapped onto 3D
    // mesh positions (OQ-7 remains open).
    if let Some(obj) = fields.as_object() {
        let mut keys = Vec::new();
        for key in ["fuel", "clad", "coolant", "structure"] {
            if obj.contains_key(key) {
                keys.push(Value::from(key));
            }
        }
        if !keys.is_empty() {
            entry.insert("regions".to_string(), Value::Array(keys));
        }
    }
    let validity = copy_th_validity(th.as_ref());
    if !validity.is_empty() {
        entry.insert("validity".to_string(), Value::Object(validity));
    }
    entry.insert("mapped_to_3d_positions".to_string(), Value::from(false));
    entry.insert(
        "mapping_reason".to_string(),
        Value::from("OQ-7 is open; temperature records are returned as written"),
    );
    Value::Object(entry)
}

fn mesh_data_payload(
    run: &LocatedRun,
    status: &str,
    tally: Option<&Value>,
    summary: Option<&Value>,
) -> Value {
    let mut out = Map::new();
    out.insert("run_id".to_string(), Value::from(run.run_id.clone()));
    out.insert("status".to_string(), Value::from(status));
    out.insert(
        "field_id".to_string(),
        Value::from(FIELD_MESH_3D_FLUX_HEATING),
    );
    let Some(tally) = tally else {
        out.insert("available".to_string(), Value::from(false));
        out.insert("reason".to_string(), Value::from(MESH_ABSENT_NO_TALLY));
        return Value::Object(out);
    };
    let Some(mesh_field) = tally.get(FIELD_MESH_3D_FLUX_HEATING) else {
        out.insert("available".to_string(), Value::from(false));
        out.insert("reason".to_string(), Value::from(MESH_ABSENT_NO_MESH));
        return Value::Object(out);
    };
    out.insert("available".to_string(), Value::from(true));
    out.insert("source".to_string(), Value::from(FILE_TALLY_SUMMARY));
    // Exact copy of the object written by physics/neutronics/tallies.py.
    out.insert(FIELD_MESH_3D_FLUX_HEATING.to_string(), mesh_field.clone());
    if let Some(mesh) = mesh_field.get("mesh") {
        out.insert("mesh".to_string(), mesh.clone());
        out.insert("mesh_metadata".to_string(), mesh_metadata(mesh));
    }
    let units = mesh_units(mesh_field);
    if !units.is_empty() {
        out.insert("units".to_string(), Value::Object(units));
    }
    insert_opt(
        &mut out,
        "normalization",
        tally.get("normalization").cloned(),
    );
    let validity = copy_validity_flags(Some(tally), summary);
    if !validity.is_empty() {
        out.insert("validity".to_string(), Value::Object(validity));
    }
    Value::Object(out)
}

fn temperature_data_payload(
    run: &LocatedRun,
    status: &str,
    located: Option<&LocatedTemperatureFields>,
) -> Value {
    let mut out = Map::new();
    out.insert("run_id".to_string(), Value::from(run.run_id.clone()));
    out.insert("status".to_string(), Value::from(status));
    out.insert(
        "field_id".to_string(),
        Value::from(FIELD_TEMPERATURE_FIELDS),
    );
    let Some(located) = located else {
        out.insert("available".to_string(), Value::from(false));
        out.insert(
            "reason".to_string(),
            Value::from(TEMPERATURE_REQUIRES_COUPLED_RUN),
        );
        return Value::Object(out);
    };
    out.insert("available".to_string(), Value::from(true));
    out.insert("source".to_string(), Value::from(located.source));
    out.insert(FIELD_TEMPERATURE_FIELDS.to_string(), located.fields.clone());
    out.insert("mapped_to_3d_positions".to_string(), Value::from(false));
    out.insert(
        "mapping_reason".to_string(),
        Value::from("OQ-7 is open; temperature records are returned as written"),
    );
    let validity = copy_th_validity(located.th_summary.as_ref());
    if !validity.is_empty() {
        out.insert("validity".to_string(), Value::Object(validity));
    }
    Value::Object(out)
}

/// List available fields and metadata for a run. Missing artifacts stay
/// unavailable with a reason. Cancelled runs are refused.
pub fn build_field_list(run: &LocatedRun) -> Result<Value, FeedbackError> {
    let events = refuse_if_cancelled(run)?;
    if !artifacts_present(&run.job_dir)? {
        return Err(FeedbackError::NotReady(format!(
            "field artifacts are not available yet for run {}",
            run.run_id
        )));
    }
    let summary = read_json_if_exists(&run.job_dir.join(FILE_RESULT_SUMMARY))?;
    let tally = read_json_if_exists(&run.job_dir.join(FILE_TALLY_SUMMARY))?;
    let temperature = locate_temperature_fields(&run.job_dir, summary.as_ref())?;
    let status = run_status(run, &events, summary.as_ref());

    let mut fields = Map::new();
    fields.insert(
        FIELD_MESH_3D_FLUX_HEATING.to_string(),
        mesh_list_entry(tally.as_ref(), summary.as_ref()),
    );
    fields.insert(
        FIELD_TEMPERATURE_FIELDS.to_string(),
        temperature_list_entry(temperature.as_ref()),
    );

    let mut out = Map::new();
    out.insert("run_id".to_string(), Value::from(run.run_id.clone()));
    out.insert("status".to_string(), Value::from(status));
    out.insert("fields".to_string(), Value::Object(fields));
    Ok(Value::Object(out))
}

/// Full data for one named field. Unknown field ids are invalid_request.
pub fn build_field_data(run: &LocatedRun, field_id: &str) -> Result<Value, FeedbackError> {
    if !FIELD_IDS.contains(&field_id) {
        return Err(FeedbackError::InvalidRequest(format!(
            "unknown field_id: {} (expected one of {})",
            field_id,
            FIELD_IDS.join(", ")
        )));
    }
    let events = refuse_if_cancelled(run)?;
    if !artifacts_present(&run.job_dir)? {
        return Err(FeedbackError::NotReady(format!(
            "field artifacts are not available yet for run {}",
            run.run_id
        )));
    }
    let summary = read_json_if_exists(&run.job_dir.join(FILE_RESULT_SUMMARY))?;
    let tally = read_json_if_exists(&run.job_dir.join(FILE_TALLY_SUMMARY))?;
    let status = run_status(run, &events, summary.as_ref());
    if field_id == FIELD_MESH_3D_FLUX_HEATING {
        return Ok(mesh_data_payload(
            run,
            &status,
            tally.as_ref(),
            summary.as_ref(),
        ));
    }
    let temperature = locate_temperature_fields(&run.job_dir, summary.as_ref())?;
    Ok(temperature_data_payload(run, &status, temperature.as_ref()))
}

/// Read field payloads from a job directory without the HTTP/IPC run table.
/// Used by tests and by a verifier inspecting a completed eigenvalue job folder.
pub fn build_field_list_from_job_dir(job_dir: &Path, run_id: &str) -> Result<Value, FeedbackError> {
    let run = LocatedRun {
        run_id: run_id.to_string(),
        job_dir: job_dir.to_path_buf(),
        status: None,
    };
    build_field_list(&run)
}

pub fn build_field_data_from_job_dir(
    job_dir: &Path,
    run_id: &str,
    field_id: &str,
) -> Result<Value, FeedbackError> {
    let run = LocatedRun {
        run_id: run_id.to_string(),
        job_dir: job_dir.to_path_buf(),
        status: None,
    };
    build_field_data(&run, field_id)
}
