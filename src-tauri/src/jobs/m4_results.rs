//! M4-T19: expose TH, decay heat, MWt bounds and power-conversion job-folder
//! artifacts through the same result and plot payloads used by M3-T23.
//!
//! Values are copied from files on disk. Missing artifacts stay absent.
//! Cancelled-run refusal remains in feedback.rs.

use serde_json::{json, Map, Value};
use std::path::Path;

use crate::jobs::feedback::{
    insert_opt, read_json_if_exists, series_unavailable, FeedbackError,
    PLOT_COUPLING_ITERATION_HISTORY, PLOT_DECAY_HEAT_CURVES, PLOT_SAFETY_MARGINS,
    PLOT_TEMPERATURE_PROFILES,
};

pub const FILE_TH_SUMMARY: &str = "th_summary.json";
pub const FILE_TH_PLOT: &str = "th_plot_data.json";
pub const FILE_DECAY_HEAT: &str = "decay_heat_result.json";
pub const FILE_DECAY_HEAT_PLOT: &str = "decay_heat_plot_data.json";
pub const FILE_MWT_BOUNDS: &str = "mwt_bounds_result.json";
pub const FILE_POWER_CONVERSION: &str = "power_conversion_result.json";
pub const FILE_POWER_CONVERSION_PLOT: &str = "power_conversion_plot_data.json";
pub const FILE_COUPLING_HISTORY: &str = "coupling_iteration_history.json";
pub const FILE_RESULT_SUMMARY: &str = "result_summary.json";

const M4_RESULT_FILES: [&str; 8] = [
    FILE_TH_SUMMARY,
    FILE_TH_PLOT,
    FILE_DECAY_HEAT,
    FILE_DECAY_HEAT_PLOT,
    FILE_MWT_BOUNDS,
    FILE_POWER_CONVERSION,
    FILE_POWER_CONVERSION_PLOT,
    FILE_COUPLING_HISTORY,
];

pub fn m4_artifacts_present(job_dir: &Path) -> Result<bool, FeedbackError> {
    for name in M4_RESULT_FILES {
        if read_json_if_exists(&job_dir.join(name))?.is_some() {
            return Ok(true);
        }
    }
    Ok(false)
}

fn first_present<'a>(candidates: &'a [Option<&'a Value>]) -> Option<&'a Value> {
    candidates.iter().copied().flatten().next()
}

fn copy_flag_fields(src: &Value, out: &mut Map<String, Value>) {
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
        if !out.contains_key(key) {
            insert_opt(out, key, src.get(key).cloned());
        }
    }
}

fn cooling_time_from(decay: &Value) -> Option<Value> {
    decay
        .get("cooling_time_s")
        .cloned()
        .or_else(|| {
            decay
                .get("required_cooling_time")
                .and_then(|v| v.get("cooling_time_s"))
                .cloned()
        })
        .or_else(|| decay.get("required_cooling_time_s").cloned())
}

fn mwt_bounds_from_power_conversion(pc: &Value) -> Option<Value> {
    if pc.get("max_operating").is_some() || pc.get("max_safe").is_some() {
        Some(pc.clone())
    } else {
        None
    }
}

/// Attach M4 result fields copied from job-folder artifacts and nested
/// result_summary objects. Absent artifacts are reported as unavailable.
pub fn attach_m4_result_fields(
    job_dir: &Path,
    summary: Option<&Value>,
    out: &mut Map<String, Value>,
) -> Result<(), FeedbackError> {
    let th_file = read_json_if_exists(&job_dir.join(FILE_TH_SUMMARY))?;
    let decay_file = read_json_if_exists(&job_dir.join(FILE_DECAY_HEAT))?;
    let mwt_file = read_json_if_exists(&job_dir.join(FILE_MWT_BOUNDS))?;
    let pc_file = read_json_if_exists(&job_dir.join(FILE_POWER_CONVERSION))?;
    let coupling_file = read_json_if_exists(&job_dir.join(FILE_COUPLING_HISTORY))?;
    let th_plot = read_json_if_exists(&job_dir.join(FILE_TH_PLOT))?;

    let nested_th = summary.and_then(|s| s.get("th_summary"));
    let nested_coupling = summary.and_then(|s| s.get("coupling_summary"));
    let nested_pc = summary.and_then(|s| s.get("power_conversion"));
    let nested_decay = summary.and_then(|s| s.get("decay_heat"));

    let th_candidates = [th_file.as_ref(), nested_th];
    let th_summary = first_present(&th_candidates);
    let th_source = if th_file.is_some() {
        Some(FILE_TH_SUMMARY)
    } else if nested_th.is_some() {
        Some(FILE_RESULT_SUMMARY)
    } else {
        None
    };

    out.insert(
        "th_summary_available".to_string(),
        Value::from(th_summary.is_some()),
    );
    if let Some(th) = th_summary {
        out.insert("th_summary".to_string(), th.clone());
        insert_opt(out, "th_summary_source", th_source.map(Value::from));
        insert_opt(
            out,
            "temperature_fields",
            th.get("temperature_fields").cloned(),
        );
        copy_flag_fields(th, out);
        insert_opt(out, "mdnbr", th.get("mdnbr").cloned());
        insert_opt(out, "mcpr", th.get("mcpr").cloned());
        insert_opt(out, "margins", th.get("margins").cloned());
    }

    if let Some(plot) = th_plot.as_ref() {
        insert_opt(out, "safety_margins", plot.get("safety_margins").cloned());
        if !out.contains_key("margins") {
            insert_opt(
                out,
                "margins",
                plot.get("safety_margins")
                    .and_then(|s| s.get("margins"))
                    .cloned(),
            );
        }
        if !out.contains_key("mdnbr") {
            insert_opt(
                out,
                "mdnbr",
                plot.get("safety_margins")
                    .and_then(|s| s.get("mdnbr"))
                    .cloned(),
            );
        }
        if !out.contains_key("mcpr") {
            insert_opt(
                out,
                "mcpr",
                plot.get("safety_margins")
                    .and_then(|s| s.get("mcpr"))
                    .cloned(),
            );
        }
    }

    let coupling_candidates = [nested_coupling, coupling_file.as_ref()];
    let coupling = first_present(&coupling_candidates);
    out.insert(
        "coupling_summary_available".to_string(),
        Value::from(coupling.is_some()),
    );
    if let Some(c) = coupling {
        out.insert("coupling_summary".to_string(), c.clone());
    }

    let decay_candidates = [decay_file.as_ref(), nested_decay];
    let decay = first_present(&decay_candidates);
    let decay_source = if decay_file.is_some() {
        Some(FILE_DECAY_HEAT)
    } else if nested_decay.is_some() {
        Some(FILE_RESULT_SUMMARY)
    } else {
        None
    };
    out.insert(
        "decay_heat_available".to_string(),
        Value::from(decay.is_some()),
    );
    if let Some(d) = decay {
        out.insert("decay_heat".to_string(), d.clone());
        insert_opt(out, "decay_heat_source", decay_source.map(Value::from));
        insert_opt(out, "cooling_time_s", cooling_time_from(d));
        if !out.contains_key("usable_for_final_margins") {
            copy_flag_fields(d, out);
        } else {
            insert_opt(out, "decay_heat_flags", d.get("flags").cloned());
            insert_opt(
                out,
                "decay_heat_usable_for_final_margins",
                d.get("usable_for_final_margins").cloned(),
            );
        }
    }

    let mwt = if let Some(file) = mwt_file.as_ref() {
        Some(file.clone())
    } else {
        nested_pc.and_then(mwt_bounds_from_power_conversion)
    };
    let mwt_source = if mwt_file.is_some() {
        Some(FILE_MWT_BOUNDS)
    } else if nested_pc
        .and_then(mwt_bounds_from_power_conversion)
        .is_some()
    {
        Some(FILE_RESULT_SUMMARY)
    } else {
        None
    };
    out.insert(
        "mwt_bounds_available".to_string(),
        Value::from(mwt.is_some()),
    );
    if let Some(bounds) = mwt {
        out.insert("mwt_bounds".to_string(), bounds.clone());
        insert_opt(out, "mwt_bounds_source", mwt_source.map(Value::from));
        insert_opt(out, "max_operating", bounds.get("max_operating").cloned());
        insert_opt(out, "max_safe", bounds.get("max_safe").cloned());
        insert_opt(out, "coupling_mode", bounds.get("coupling_mode").cloned());
        if let Some(op) = bounds.get("max_operating") {
            insert_opt(out, "max_operating_mwt", op.get("mwt").cloned());
            insert_opt(
                out,
                "max_operating_usable_for_final_margins",
                op.get("usable_for_final_margins").cloned(),
            );
            insert_opt(out, "max_operating_data_gaps", op.get("data_gaps").cloned());
        }
        if let Some(safe) = bounds.get("max_safe") {
            insert_opt(out, "max_safe_mwt", safe.get("mwt").cloned());
            insert_opt(
                out,
                "max_safe_usable_for_final_margins",
                safe.get("usable_for_final_margins").cloned(),
            );
            insert_opt(out, "max_safe_data_gaps", safe.get("data_gaps").cloned());
        }
    }

    let cycle_candidates = [
        pc_file.as_ref(),
        nested_pc.filter(|pc| pc.get("net_MWe").is_some()),
    ];
    let cycle = first_present(&cycle_candidates);
    let cycle_source = if pc_file.is_some() {
        Some(FILE_POWER_CONVERSION)
    } else if nested_pc.and_then(|pc| pc.get("net_MWe")).is_some() {
        Some(FILE_RESULT_SUMMARY)
    } else {
        None
    };
    out.insert(
        "power_conversion_available".to_string(),
        Value::from(cycle.is_some()),
    );
    if let Some(pc) = cycle {
        out.insert("power_conversion".to_string(), pc.clone());
        insert_opt(
            out,
            "power_conversion_source",
            cycle_source.map(Value::from),
        );
        insert_opt(out, "net_MWe", pc.get("net_MWe").cloned());
        insert_opt(out, "gross_MWe", pc.get("gross_MWe").cloned());
        insert_opt(
            out,
            "thermal_efficiency_net",
            pc.get("thermal_efficiency_net").cloned(),
        );
        insert_opt(
            out,
            "thermodynamic_cycle",
            pc.get("thermodynamic_cycle").cloned(),
        );
        insert_opt(out, "working_fluid", pc.get("working_fluid").cloned());
        insert_opt(
            out,
            "power_conversion_usable_for_final_margins",
            pc.get("usable_for_final_margins").cloned(),
        );
        insert_opt(out, "power_conversion_flags", pc.get("flags").cloned());
    }

    Ok(())
}

fn plot_from_file(path_name: &str, value: Value, extra: Map<String, Value>) -> Value {
    let mut s = value.as_object().cloned().unwrap_or_default();
    s.insert("available".to_string(), Value::from(true));
    s.insert("source".to_string(), Value::from(path_name));
    for (k, v) in extra {
        s.entry(k).or_insert(v);
    }
    if !s.contains_key("export_formats") {
        s.insert("export_formats".to_string(), json!(["svg", "png"]));
    }
    Value::Object(s)
}

fn temperature_profiles_series(job_dir: &Path) -> Result<Value, FeedbackError> {
    let Some(plot) = read_json_if_exists(&job_dir.join(FILE_TH_PLOT))? else {
        return Ok(series_unavailable(
            "th_plot_data.json is not available in this job folder",
        ));
    };
    if plot.get("axial_temperature_profiles").is_none()
        && plot.get("radial_temperature_profiles").is_none()
        && plot.get("radial_conduction_profiles").is_none()
    {
        return Ok(series_unavailable(
            "th_plot_data.json has no axial, radial or conduction temperature profiles",
        ));
    }
    let mut extra = Map::new();
    extra.insert(
        "x_label".to_string(),
        Value::from("Axial position / radial location"),
    );
    extra.insert("y_label".to_string(), Value::from("Temperature (K)"));
    Ok(plot_from_file(FILE_TH_PLOT, plot, extra))
}

fn safety_margins_series(job_dir: &Path, summary: Option<&Value>) -> Result<Value, FeedbackError> {
    if let Some(plot) = read_json_if_exists(&job_dir.join(FILE_TH_PLOT))? {
        if let Some(margins) = plot.get("safety_margins") {
            let mut extra = Map::new();
            extra.insert("safety_margins".to_string(), margins.clone());
            extra.insert("x_label".to_string(), Value::from("Safety margin"));
            extra.insert("y_label".to_string(), Value::from("Margin value"));
            if let Some(th) = summary.and_then(|s| s.get("th_summary")) {
                insert_opt(
                    &mut extra,
                    "usable_for_final_margins",
                    th.get("usable_for_final_margins").cloned(),
                );
                insert_opt(
                    &mut extra,
                    "margin_usability_reasons",
                    th.get("margin_usability_reasons").cloned(),
                );
                insert_opt(
                    &mut extra,
                    "unvalidated_loop_solver",
                    th.get("unvalidated_loop_solver").cloned(),
                );
                insert_opt(
                    &mut extra,
                    "validity_flags",
                    th.get("validity_flags").cloned(),
                );
                insert_opt(
                    &mut extra,
                    "accuracy_tier",
                    th.get("accuracy_tier").cloned(),
                );
            }
            return Ok(plot_from_file(FILE_TH_PLOT, plot, extra));
        }
    }
    if let Some(th_file) = read_json_if_exists(&job_dir.join(FILE_TH_SUMMARY))? {
        if th_file.get("margins").is_some()
            || th_file.get("mdnbr").is_some()
            || th_file.get("mcpr").is_some()
        {
            let mut s = Map::new();
            s.insert("available".to_string(), Value::from(true));
            s.insert("source".to_string(), Value::from(FILE_TH_SUMMARY));
            insert_opt(&mut s, "mdnbr", th_file.get("mdnbr").cloned());
            insert_opt(&mut s, "mcpr", th_file.get("mcpr").cloned());
            insert_opt(&mut s, "margins", th_file.get("margins").cloned());
            copy_flag_fields(&th_file, &mut s);
            s.insert("export_formats".to_string(), json!(["svg", "png"]));
            return Ok(Value::Object(s));
        }
    }
    if let Some(th) = summary.and_then(|s| s.get("th_summary")) {
        if th.get("margins").is_some() || th.get("mdnbr").is_some() || th.get("mcpr").is_some() {
            let mut s = Map::new();
            s.insert("available".to_string(), Value::from(true));
            s.insert("source".to_string(), Value::from(FILE_RESULT_SUMMARY));
            insert_opt(&mut s, "mdnbr", th.get("mdnbr").cloned());
            insert_opt(&mut s, "mcpr", th.get("mcpr").cloned());
            insert_opt(&mut s, "margins", th.get("margins").cloned());
            copy_flag_fields(th, &mut s);
            s.insert("export_formats".to_string(), json!(["svg", "png"]));
            return Ok(Value::Object(s));
        }
    }
    Ok(series_unavailable(
        "no th_plot_data.json safety_margins, th_summary.json margins, or result_summary.th_summary margins",
    ))
}

fn decay_heat_curve_payload(value: &Value) -> Option<Value> {
    for key in [
        "decay_heat_curves",
        "curves",
        "curve",
        "cooling_times_s",
        "decay_heat_W_by_cooling_time",
    ] {
        if value.get(key).is_some() {
            return Some(value.clone());
        }
    }
    None
}

fn decay_heat_curves_series(
    job_dir: &Path,
    summary: Option<&Value>,
) -> Result<Value, FeedbackError> {
    if let Some(plot) = read_json_if_exists(&job_dir.join(FILE_DECAY_HEAT_PLOT))? {
        let mut extra = Map::new();
        extra.insert("x_label".to_string(), Value::from("Cooling time (s)"));
        extra.insert("y_label".to_string(), Value::from("Decay heat (W)"));
        return Ok(plot_from_file(FILE_DECAY_HEAT_PLOT, plot, extra));
    }
    if let Some(result) = read_json_if_exists(&job_dir.join(FILE_DECAY_HEAT))? {
        if let Some(curve) = decay_heat_curve_payload(&result) {
            let mut extra = Map::new();
            extra.insert("x_label".to_string(), Value::from("Cooling time (s)"));
            extra.insert("y_label".to_string(), Value::from("Decay heat (W)"));
            copy_flag_fields(&result, &mut extra);
            insert_opt(&mut extra, "cooling_time_s", cooling_time_from(&result));
            return Ok(plot_from_file(FILE_DECAY_HEAT, curve, extra));
        }
        return Ok(series_unavailable(
            "decay_heat_result.json is present but contains no decay-heat curve series",
        ));
    }
    if let Some(decay) = summary.and_then(|s| s.get("decay_heat")) {
        if let Some(curve) = decay_heat_curve_payload(decay) {
            let mut extra = Map::new();
            extra.insert("x_label".to_string(), Value::from("Cooling time (s)"));
            extra.insert("y_label".to_string(), Value::from("Decay heat (W)"));
            copy_flag_fields(decay, &mut extra);
            insert_opt(&mut extra, "cooling_time_s", cooling_time_from(decay));
            return Ok(plot_from_file(FILE_RESULT_SUMMARY, curve, extra));
        }
    }
    Ok(series_unavailable(
        "no decay_heat_plot_data.json or decay-heat curve series in this job folder",
    ))
}

fn coupling_history_series(
    job_dir: &Path,
    summary: Option<&Value>,
) -> Result<Value, FeedbackError> {
    if let Some(history) = read_json_if_exists(&job_dir.join(FILE_COUPLING_HISTORY))? {
        let mut extra = Map::new();
        extra.insert("x_label".to_string(), Value::from("Picard iteration"));
        extra.insert(
            "y_label".to_string(),
            Value::from("k-effective / max fuel temperature"),
        );
        return Ok(plot_from_file(FILE_COUPLING_HISTORY, history, extra));
    }
    if let Some(history) = summary
        .and_then(|s| s.get("coupling_summary"))
        .and_then(|c| c.get("history"))
    {
        let mut s = Map::new();
        s.insert("available".to_string(), Value::from(true));
        s.insert("source".to_string(), Value::from(FILE_RESULT_SUMMARY));
        s.insert("history".to_string(), history.clone());
        s.insert("x_label".to_string(), Value::from("Picard iteration"));
        s.insert(
            "y_label".to_string(),
            Value::from("k-effective / max fuel temperature"),
        );
        s.insert("export_formats".to_string(), json!(["svg", "png"]));
        return Ok(Value::Object(s));
    }
    Ok(series_unavailable(
        "no coupling_iteration_history.json or result_summary.coupling_summary.history",
    ))
}

pub fn insert_m4_plot_series(
    job_dir: &Path,
    plot_id: Option<&str>,
    plots: &mut Map<String, Value>,
) -> Result<(), FeedbackError> {
    let wanted = |id: &str| plot_id.map(|p| p == id).unwrap_or(true);
    let summary = read_json_if_exists(&job_dir.join(FILE_RESULT_SUMMARY))?;
    if wanted(PLOT_TEMPERATURE_PROFILES) {
        plots.insert(
            PLOT_TEMPERATURE_PROFILES.to_string(),
            temperature_profiles_series(job_dir)?,
        );
    }
    if wanted(PLOT_SAFETY_MARGINS) {
        plots.insert(
            PLOT_SAFETY_MARGINS.to_string(),
            safety_margins_series(job_dir, summary.as_ref())?,
        );
    }
    if wanted(PLOT_DECAY_HEAT_CURVES) {
        plots.insert(
            PLOT_DECAY_HEAT_CURVES.to_string(),
            decay_heat_curves_series(job_dir, summary.as_ref())?,
        );
    }
    if wanted(PLOT_COUPLING_ITERATION_HISTORY) {
        plots.insert(
            PLOT_COUPLING_ITERATION_HISTORY.to_string(),
            coupling_history_series(job_dir, summary.as_ref())?,
        );
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::jobs::feedback::{
        build_plot_data, build_result, discard_cancelled_outputs, FeedbackError, LocatedRun,
        CANCELLABLE_OUTPUT_FILES,
    };
    use crate::lifecycle::RunLifecycleState;
    use serde_json::json;
    use std::fs;
    use std::path::PathBuf;

    fn temp_job(tag: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!(
            "reactor-sim-v2-m4-t19-{}-{}",
            tag,
            uuid::Uuid::new_v4().simple()
        ));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("events.jsonl"), "").unwrap();
        dir
    }

    fn write_json(path: &Path, value: &Value) {
        fs::write(path, serde_json::to_string_pretty(value).unwrap()).unwrap();
    }

    fn located(dir: &Path, status: Option<RunLifecycleState>) -> LocatedRun {
        LocatedRun {
            run_id: "m4-run".to_string(),
            job_dir: dir.to_path_buf(),
            status,
        }
    }

    fn th_summary_fixture() -> Value {
        json!({
            "accuracy_tier": "screening",
            "temperature_fields": {
                "fuel": [{"channel_id": "c1", "axial_zone": 0, "T_K": 900.0}],
                "clad": [{"channel_id": "c1", "axial_zone": 0, "T_K": 620.0}],
                "coolant": [{"channel_id": "c1", "axial_zone": 0, "T_K": 580.0}],
                "structure": []
            },
            "mdnbr": 2.4,
            "margins": {"fuel": {"percent_margin": 12.0}},
            "usable_for_final_margins": false,
            "margin_usability_reasons": ["unvalidated loop solver"],
            "unvalidated_loop_solver": true,
            "validity_flags": [{"flag": "out_of_validity_range", "variable": "Re"}],
            "provenance": {"solver": "th"}
        })
    }

    #[test]
    fn cancellable_list_includes_m4_result_filenames() {
        for name in [
            "th_summary.json",
            "th_plot_data.json",
            "decay_heat_result.json",
            "mwt_bounds_result.json",
            "power_conversion_result.json",
            "coupling_iteration_history.json",
        ] {
            assert!(
                CANCELLABLE_OUTPUT_FILES.contains(&name),
                "{} must be discarded on cancel",
                name
            );
        }
    }

    #[test]
    fn result_payload_reads_th_decay_mwt_and_power_conversion_artifacts() {
        let dir = temp_job("result");
        write_json(
            &dir.join("result_summary.json"),
            &json!({
                "schema_version": "1.0.0",
                "run_id": "m4-run",
                "status": "completed",
                "verified": {"value": false, "reason": "TH solve records accuracy tier; verification remains a neutronics criterion"},
                "accuracy_tier": "screening",
                "th_summary": th_summary_fixture()
            }),
        );
        write_json(
            &dir.join("th_plot_data.json"),
            &json!({
                "axial_temperature_profiles": [{"channel_id": "c1", "profile": [{"z_mid_m": 0.1, "T_fuel_K": 900.0}]}],
                "radial_temperature_profiles": [{"axial_zone": 0, "points": [{"T_coolant_K": 580.0}]}],
                "safety_margins": {"mdnbr": 2.4, "margins": {"fuel": {"percent_margin": 12.0}}},
                "export_formats": ["png", "svg"]
            }),
        );
        write_json(
            &dir.join("decay_heat_result.json"),
            &json!({
                "model_id": "ans_5_1_2005",
                "cooling_time_s": 1633.0,
                "fission_product_decay_heat_W": 1.5054,
                "usable_for_final_margins": false,
                "usable_for_final_margins_reason": "U-239/Np-239 constants and fission-product uncertainties are source_coefficients_unavailable",
                "flags": [{"flag": "later_standard_additions_not_included"}],
                "decay_heat_curves": {
                    "cooling_times_s": [0.0, 1633.0],
                    "decay_heat_W": [10.0, 1.5054]
                }
            }),
        );
        write_json(
            &dir.join("mwt_bounds_result.json"),
            &json!({
                "correlation_id": "MWT-BOUNDS",
                "coupling_mode": "one_way",
                "max_operating": {
                    "bound": "max_operating",
                    "available": true,
                    "mwt": 0.365,
                    "unit": "MWt",
                    "usable_for_final_margins": false,
                    "data_gaps": ["fuel.uo2 Normal Operating"]
                },
                "max_safe": {
                    "bound": "max_safe",
                    "available": true,
                    "mwt": 0.380,
                    "unit": "MWt",
                    "usable_for_final_margins": false,
                    "data_gaps": ["clad.zircaloy_4 Normal Operating"]
                }
            }),
        );
        write_json(
            &dir.join("power_conversion_result.json"),
            &json!({
                "correlation_id": "POWER-CONVERSION-COMPONENTS",
                "thermodynamic_cycle": "rankine_steam",
                "working_fluid": "H2O",
                "thermal_power_W": 365000.0,
                "gross_MWe": 120.0,
                "net_MWe": 110.5,
                "thermal_efficiency_net": 0.3027,
                "usable_for_final_margins": false,
                "flags": [{"flag": "source_coefficients_unavailable"}],
                "components": [],
                "state_table": [],
                "balances": {},
                "heat_sinks": [],
                "losses": {},
                "computed_by": "physics.power_conversion.solver.solve_power_conversion",
                "result_filename": "power_conversion_result.json"
            }),
        );

        let payload = build_result(&located(&dir, Some(RunLifecycleState::Completed))).unwrap();
        assert_eq!(payload["accuracy_tier"], "screening");
        assert_eq!(payload["verified"], false);
        assert_eq!(
            payload["verified_reason"],
            "TH solve records accuracy tier; verification remains a neutronics criterion"
        );
        assert_eq!(payload["th_summary_available"], true);
        assert_eq!(payload["th_summary_source"], "result_summary.json");
        assert_eq!(payload["temperature_fields"]["fuel"][0]["T_K"], 900.0);
        assert_eq!(payload["usable_for_final_margins"], false);
        assert_eq!(payload["unvalidated_loop_solver"], true);
        assert_eq!(
            payload["validity_flags"][0]["flag"],
            "out_of_validity_range"
        );
        assert_eq!(
            payload["margin_usability_reasons"][0],
            "unvalidated loop solver"
        );
        assert_eq!(payload["decay_heat_available"], true);
        assert_eq!(payload["cooling_time_s"], 1633.0);
        assert_eq!(payload["decay_heat"]["usable_for_final_margins"], false);
        assert_eq!(payload["mwt_bounds_available"], true);
        assert_eq!(payload["max_operating_mwt"], 0.365);
        assert_eq!(payload["max_safe_mwt"], 0.380);
        assert_eq!(payload["power_conversion_available"], true);
        assert_eq!(payload["net_MWe"], 110.5);
        assert_eq!(
            payload["power_conversion_flags"][0]["flag"],
            "source_coefficients_unavailable"
        );
        assert_eq!(payload["safety_margins"]["mdnbr"], 2.4);

        let plots =
            build_plot_data(&located(&dir, Some(RunLifecycleState::Completed)), None).unwrap();
        assert_eq!(plots["plots"]["temperature_profiles"]["available"], true);
        assert_eq!(
            plots["plots"]["temperature_profiles"]["source"],
            "th_plot_data.json"
        );
        assert_eq!(
            plots["plots"]["temperature_profiles"]["axial_temperature_profiles"][0]["channel_id"],
            "c1"
        );
        assert_eq!(plots["plots"]["safety_margins"]["available"], true);
        assert_eq!(
            plots["plots"]["safety_margins"]["safety_margins"]["mdnbr"],
            2.4
        );
        assert_eq!(plots["plots"]["decay_heat_curves"]["available"], true);
        assert_eq!(
            plots["plots"]["coupling_iteration_history"]["available"],
            false
        );

        let one = build_plot_data(
            &located(&dir, Some(RunLifecycleState::Completed)),
            Some("temperature_profiles"),
        )
        .unwrap();
        assert!(one["plots"].get("keff_by_batch").is_none());
        assert_eq!(one["plots"]["temperature_profiles"]["available"], true);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_m4_artifacts_are_absent_without_invented_values() {
        let dir = temp_job("missing");
        write_json(
            &dir.join("result_summary.json"),
            &json!({
                "schema_version": "1.0.0",
                "run_id": "m4-run",
                "status": "completed",
                "verified": {"value": true, "reason": "Source converged and 6 sigma_k <= 0.0005"},
                "accuracy_tier": "verification",
                "keff": {"mean": 1.00241, "std_dev": 0.00008, "six_sigma": 0.00048},
                "shannon_entropy": {"per_batch": [7.1], "source_converged": true},
                "provenance": {"solver": "openmc", "version": "0.16.0"}
            }),
        );
        let payload = build_result(&located(&dir, Some(RunLifecycleState::Completed))).unwrap();
        assert_eq!(payload["th_summary_available"], false);
        assert!(payload.get("th_summary").is_none());
        assert!(payload.get("temperature_fields").is_none());
        assert_eq!(payload["decay_heat_available"], false);
        assert!(payload.get("decay_heat").is_none());
        assert!(payload.get("cooling_time_s").is_none());
        assert_eq!(payload["mwt_bounds_available"], false);
        assert!(payload.get("mwt_bounds").is_none());
        assert_eq!(payload["power_conversion_available"], false);
        assert!(payload.get("net_MWe").is_none());

        let plots =
            build_plot_data(&located(&dir, Some(RunLifecycleState::Completed)), None).unwrap();
        assert_eq!(plots["plots"]["temperature_profiles"]["available"], false);
        assert_eq!(plots["plots"]["safety_margins"]["available"], false);
        assert_eq!(plots["plots"]["decay_heat_curves"]["available"], false);
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn cancelled_run_returns_no_m4_results_even_if_files_remain() {
        let dir = temp_job("cancel");
        write_json(
            &dir.join("th_plot_data.json"),
            &json!({"axial_temperature_profiles": []}),
        );
        write_json(
            &dir.join("power_conversion_result.json"),
            &json!({"net_MWe": 1.0}),
        );
        write_json(
            &dir.join("result_summary.json"),
            &json!({
                "schema_version": "1.0.0",
                "run_id": "m4-run",
                "status": "cancelled",
                "verified": {"value": false, "reason": "Run cancelled by user"},
                "accuracy_tier": "screening"
            }),
        );
        let err = build_result(&located(&dir, Some(RunLifecycleState::Cancelled))).unwrap_err();
        assert_eq!(err, FeedbackError::Cancelled(err.message().to_string()));
        assert_eq!(err.code(), "run_cancelled");
        let plot_err =
            build_plot_data(&located(&dir, Some(RunLifecycleState::Cancelled)), None).unwrap_err();
        assert_eq!(plot_err.code(), "run_cancelled");

        discard_cancelled_outputs(&dir).unwrap();
        assert!(!dir.join("th_plot_data.json").exists());
        assert!(!dir.join("power_conversion_result.json").exists());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn m4_files_without_result_summary_still_return_payload() {
        let dir = temp_job("files-only");
        write_json(
            &dir.join("power_conversion_result.json"),
            &json!({
                "net_MWe": 42.0,
                "gross_MWe": 45.0,
                "usable_for_final_margins": true,
                "flags": []
            }),
        );
        let payload = build_result(&located(&dir, Some(RunLifecycleState::Completed))).unwrap();
        assert_eq!(payload["power_conversion_available"], true);
        assert_eq!(payload["net_MWe"], 42.0);
        assert_eq!(payload["th_summary_available"], false);
        let _ = fs::remove_dir_all(&dir);
    }
}
