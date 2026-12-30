"""Live solver hooks for trade-study points.

Production evaluation calls OpenMC, full-core 3D TH, MWt-bound search, and
paired reactivity-coefficient runs. Missing solver inputs raise; no metric is
interpolated or filled from a surrogate.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import fields, replace
from pathlib import Path
from typing import Any

from physics.trade_studies.errors import TradeStudyError

Evaluator = Callable[[dict[str, Any]], dict[str, Any]]


def _require_mapping(payload: Mapping[str, Any], field: str) -> Mapping[str, Any]:
    value = payload.get(field)
    if not isinstance(value, Mapping):
        raise TradeStudyError(
            "missing_required_input",
            f"Live evaluation requires explicit {field}.",
            {"missing": [field]},
        )
    return value


def _require_run_config(request: Mapping[str, Any]) -> dict[str, Any]:
    raw = request.get("run_config")
    if not isinstance(raw, Mapping):
        raise TradeStudyError(
            "missing_required_input",
            "Live OpenMC evaluation requires explicit run_config "
            "(batches, inactive, particles, seed).",
            {"missing": ["run_config"]},
        )
    missing = [key for key in ("batches", "inactive", "particles", "seed") if raw.get(key) is None]
    if missing:
        raise TradeStudyError(
            "missing_required_input",
            "Live OpenMC evaluation is missing run_config fields.",
            {"missing": [f"run_config.{key}" for key in missing]},
        )
    return dict(raw)


def _eigenvalue_config(run_config: Mapping[str, Any]) -> Any:
    from physics.neutronics.runner import EigenvalueRunConfig

    kwargs: dict[str, Any] = {
        "batches": int(run_config["batches"]),
        "inactive": int(run_config["inactive"]),
        "particles": int(run_config["particles"]),
        "seed": int(run_config["seed"]),
    }
    if run_config.get("preset") is not None:
        kwargs["preset"] = run_config["preset"]
    if run_config.get("library_name") is not None:
        kwargs["library_name"] = run_config["library_name"]
    if run_config.get("accuracy_tier") is not None:
        kwargs["accuracy_tier"] = run_config["accuracy_tier"]
    if run_config.get("thermal_power_W") is not None:
        kwargs["thermal_power_W"] = float(run_config["thermal_power_W"])
    return EigenvalueRunConfig(**kwargs)


def _set_path_numeric(design: dict[str, Any], path: str, value: float) -> None:
    node: Any = design
    tokens = path.split(".")
    for token in tokens[:-1]:
        if not isinstance(node, dict) or token not in node:
            raise TradeStudyError(
                "parameter_path_not_found",
                f"Parameter path {path!r} was not found in the design snapshot.",
                {"path": path},
            )
        node = node[token]
    last = tokens[-1]
    if not isinstance(node, dict) or last not in node:
        raise TradeStudyError(
            "parameter_path_not_found",
            f"Parameter path {path!r} was not found in the design snapshot.",
            {"path": path},
        )
    current = node[last]
    if isinstance(current, bool) or not isinstance(current, (int, float)):
        raise TradeStudyError(
            "parameter_not_numeric",
            f"Parameter {path!r} is not numeric.",
            {"path": path},
        )
    node[last] = float(value)


def _set_enrichment_local(design: dict[str, Any], wt_pct: float) -> None:
    touched = False
    hierarchy = design.get("hierarchy")
    parts = []
    if isinstance(hierarchy, dict):
        parts = list(hierarchy.get("sub_parts") or [])
    parts.extend(list(design.get("sub_parts") or []))
    for part in parts:
        if not isinstance(part, dict):
            continue
        material_id = str(part.get("material_id") or "")
        if part.get("enrichment_wt_pct") is not None or material_id.startswith("fuel."):
            part["enrichment_wt_pct"] = float(wt_pct)
            touched = True
    if not touched:
        raise TradeStudyError(
            "no_fuel_enrichment_target",
            "No fuel sub-part found to set enrichment_wt_pct.",
            {},
        )


def _apply_parameter_local(design: dict[str, Any], parameter: Any, value: float) -> dict[str, Any]:
    overrides: dict[str, Any] = {}
    if isinstance(parameter, Mapping) and parameter.get("path"):
        _set_path_numeric(design, str(parameter["path"]), value)
        return overrides
    shortcut = parameter if isinstance(parameter, str) else None
    if isinstance(parameter, Mapping):
        shortcut = parameter.get("shortcut")
        if parameter.get("path"):
            _set_path_numeric(design, str(parameter["path"]), value)
            return overrides
    if shortcut == "enrichment_wt_pct":
        if not (0.0 < value <= 99.0):
            raise TradeStudyError(
                "enrichment_out_of_range",
                f"Enrichment must be in (0, 99] wt%, got {value}.",
                {},
            )
        _set_enrichment_local(design, value)
        return overrides
    if shortcut == "active_height_cm":
        if value <= 0.0:
            raise TradeStudyError("invalid_active_height", f"Active height must be > 0, got {value}.", {})
        config = design.setdefault("archetype_config", {})
        if not isinstance(config, dict):
            raise TradeStudyError("invalid_design", "archetype_config must be an object.", {})
        config["height_cm"] = float(value)
        return overrides
    if shortcut == "pitch_cm":
        config = design.get("archetype_config")
        if not isinstance(config, dict):
            raise TradeStudyError("invalid_design", "pitch_cm requires archetype_config.", {})
        key = "pitch_cm" if "pitch_cm" in config else "pin_pitch_cm" if "pin_pitch_cm" in config else None
        if key is None:
            raise TradeStudyError("parameter_path_not_found", "No pitch field found in archetype_config.", {})
        config[key] = float(value)
        return overrides
    if shortcut == "rod_position":
        if not (0.0 <= value <= 1.0):
            raise TradeStudyError(
                "rod_position_out_of_range",
                f"Rod insertion fraction must be in [0, 1], got {value}.",
                {},
            )
        overrides["rod_position"] = float(value)
        return overrides
    if isinstance(parameter, str) and "." in parameter:
        _set_path_numeric(design, parameter, value)
        return overrides
    raise TradeStudyError(
        "unsupported_parameter",
        f"Parameter {parameter!r} cannot be applied without the live design-parameter module.",
        {"parameter": parameter},
    )


def apply_point_parameters(design: Mapping[str, Any], point: Mapping[str, Any], axes: list[dict[str, Any]]) -> dict[str, Any]:
    derived = copy.deepcopy(dict(design))
    overrides: dict[str, Any] = {}
    inputs = point["inputs"]
    official_apply = None
    official_coerce = None
    try:
        from physics.optimizers.parameters import apply_parameter, coerce_parameter_ref

        official_apply = apply_parameter
        official_coerce = coerce_parameter_ref
    except ImportError:
        official_apply = None
        official_coerce = None

    for axis in axes:
        name = axis["name"]
        if name not in inputs:
            raise TradeStudyError(
                "missing_point_input",
                f"Grid point is missing axis {name!r}.",
                {"axis": name},
            )
        parameter = axis["parameter"]
        value = float(inputs[name])
        if name == "thermal_power_mwt":
            overrides["thermal_power_W"] = value * 1.0e6
            continue
        if official_apply is not None and official_coerce is not None:
            ref = official_coerce(_parameter_with_coerced_banks(parameter))
            applied = official_apply(derived, ref, value)
            derived = applied.design
            overrides.update(applied.config_overrides)
            continue
        overrides.update(_apply_parameter_local(derived, parameter, value))
    return {"design": derived, "overrides": overrides}


def _parameter_with_coerced_banks(parameter: Any) -> Any:
    if not isinstance(parameter, Mapping) or "control_banks" not in parameter:
        return parameter
    coerced = dict(parameter)
    coerced["control_banks"] = tuple(_coerce_control_bank(item) for item in parameter["control_banks"])
    return coerced


def _coerce_control_bank(raw: Any) -> Any:
    from physics.geometry.control import (
        ControlElementPlacement,
        ControlSystem,
        ControlType,
        InsertionDirection,
        ReferenceControlState,
    )
    from physics.neutronics.coefficients import ControlBankSpec

    if isinstance(raw, ControlBankSpec):
        return raw
    if not isinstance(raw, Mapping):
        raise TradeStudyError(
            "invalid_control_banks",
            "Each control bank must be a ControlBankSpec or an object.",
            {},
        )
    if raw.get("bank_id") is None:
        raise TradeStudyError(
            "missing_required_input",
            "Each control bank requires bank_id.",
            {"missing": ["bank_id"]},
        )
    system_raw = raw.get("control_system")
    if not isinstance(system_raw, Mapping):
        raise TradeStudyError(
            "invalid_control_banks",
            "Each control bank requires a control_system object.",
            {"bank_id": raw.get("bank_id")},
        )
    system_required = (
        "control_id",
        "control_type",
        "component_ids",
        "reference_state",
        "placements",
        "core_z_bottom_cm",
        "core_z_top_cm",
    )
    missing_system = [key for key in system_required if system_raw.get(key) is None]
    if missing_system:
        raise TradeStudyError(
            "missing_required_input",
            "control_system is missing required fields.",
            {"missing": missing_system, "bank_id": raw.get("bank_id")},
        )
    placements_raw = system_raw.get("placements")
    if not isinstance(placements_raw, list) or not placements_raw:
        raise TradeStudyError(
            "invalid_control_banks",
            "control_system.placements must be a non-empty list.",
            {"bank_id": raw.get("bank_id")},
        )
    placements = []
    for item in placements_raw:
        if not isinstance(item, Mapping):
            raise TradeStudyError("invalid_control_banks", "Each placement must be an object.", {})
        required = ("component_id", "x_cm", "y_cm", "z_bottom_cm", "z_top_cm", "insertion_fraction")
        missing = [key for key in required if item.get(key) is None]
        if missing:
            raise TradeStudyError(
                "missing_required_input",
                "Control placement is missing required fields.",
                {"missing": missing},
            )
        placements.append(
            ControlElementPlacement(
                component_id=str(item["component_id"]),
                x_cm=float(item["x_cm"]),
                y_cm=float(item["y_cm"]),
                z_bottom_cm=float(item["z_bottom_cm"]),
                z_top_cm=float(item["z_top_cm"]),
                insertion_fraction=float(item["insertion_fraction"]),
                drum_angle_deg=(
                    None if item.get("drum_angle_deg") is None else float(item["drum_angle_deg"])
                ),
                absorber_arc_deg=(
                    None if item.get("absorber_arc_deg") is None else float(item["absorber_arc_deg"])
                ),
                blade_span_cm=(
                    None if item.get("blade_span_cm") is None else float(item["blade_span_cm"])
                ),
                blade_thickness_cm=(
                    None
                    if item.get("blade_thickness_cm") is None
                    else float(item["blade_thickness_cm"])
                ),
                coating_thickness_cm=(
                    None
                    if item.get("coating_thickness_cm") is None
                    else float(item["coating_thickness_cm"])
                ),
            )
        )
    direction = system_raw.get("insertion_direction")
    system = ControlSystem(
        control_id=str(system_raw["control_id"]),
        control_type=ControlType(str(system_raw["control_type"])),
        component_ids=tuple(str(cid) for cid in system_raw["component_ids"]),
        reference_state=ReferenceControlState(str(system_raw["reference_state"])),
        placements=tuple(placements),
        core_z_bottom_cm=float(system_raw["core_z_bottom_cm"]),
        core_z_top_cm=float(system_raw["core_z_top_cm"]),
        insertion_direction=None if direction is None else InsertionDirection(str(direction)),
    )
    kwargs: dict[str, Any] = {
        "bank_id": str(raw["bank_id"]),
        "control_system": system,
    }
    if raw.get("aro_drum_angle_deg") is not None:
        kwargs["aro_drum_angle_deg"] = float(raw["aro_drum_angle_deg"])
    if raw.get("ari_drum_angle_deg") is not None:
        kwargs["ari_drum_angle_deg"] = float(raw["ari_drum_angle_deg"])
    return ControlBankSpec(**kwargs)


def _metric(value: float, unit: str, sigma: float | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {"value": float(value), "unit": unit}
    if sigma is not None:
        record["sigma"] = float(sigma)
    return record


def _preserve_margin_flags(source: Mapping[str, Any]) -> dict[str, Any]:
    flags: dict[str, Any] = {}
    if "usable_for_final_margins" in source:
        flags["usable_for_final_margins"] = bool(source["usable_for_final_margins"])
        flags["not_usable_for_final_margins"] = not bool(source["usable_for_final_margins"])
    if "not_usable_for_final_margins" in source:
        flags["not_usable_for_final_margins"] = source["not_usable_for_final_margins"]
        if "usable_for_final_margins" not in flags:
            flags["usable_for_final_margins"] = not bool(source["not_usable_for_final_margins"])
    if "validity_flags" in source:
        flags["validity_flags"] = list(source["validity_flags"])
    if "margin_usability_reasons" in source:
        flags["margin_usability_reasons"] = list(source["margin_usability_reasons"])
    return flags


def evaluate_keff_point(context: dict[str, Any]) -> dict[str, Any]:
    from physics.optimizers.evaluation import LiveEvaluationEngine, RunOverrides

    request = context["request"]
    design = context["design"]
    _require_run_config(request)
    engine: LiveEvaluationEngine = context["engine"]
    if engine is None:
        raise TradeStudyError(
            "live_solver_unavailable",
            "Live OpenMC evaluation engine is not available for this sweep.",
            {},
        )
    overrides = dict(context.get("overrides") or {})
    thermal_power_W = overrides.pop("thermal_power_W", None)
    if thermal_power_W is not None:
        engine.base_run_config = replace(
            engine.base_run_config, thermal_power_W=float(thermal_power_W)
        )
    applied = RunOverrides(design, overrides)
    evaluation = engine.evaluate(applied, context["label"])
    summary = engine.summaries[-1]
    verified_reason = "OpenMC eigenvalue evaluation"
    verified_raw = summary.get("verified")
    if isinstance(verified_raw, Mapping) and isinstance(verified_raw.get("reason"), str):
        verified_reason = str(verified_raw["reason"])
    elif isinstance(summary.get("verified_reason"), str):
        verified_reason = str(summary["verified_reason"])
    payload = {
        "status": "completed",
        "metrics": {"k_eff": _metric(evaluation.k_eff, "1", evaluation.sigma_k)},
        "accuracy_tier": evaluation.accuracy_tier,
        "verified": evaluation.verified,
        "verified_reason": verified_reason,
        "run_id": evaluation.run_id,
        "provenance": {
            "computed_by": "physics.optimizers.evaluation.LiveEvaluationEngine.evaluate",
            "solver": "openmc_eigenvalue",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
        },
    }
    payload.update(_preserve_margin_flags(summary))
    return payload


def _th_inputs_from_request(request: Mapping[str, Any], design: Mapping[str, Any]) -> Any:
    from physics.thermal_hydraulics.solver import THSolveInputs

    raw = dict(_require_mapping(request, "th_inputs"))
    missing = [key for key in ("inlet_temperature_K", "inlet_pressure_Pa") if raw.get(key) is None]
    if missing:
        raise TradeStudyError(
            "missing_required_input",
            "Full-core TH evaluation is missing required th_inputs fields.",
            {"missing": [f"th_inputs.{key}" for key in missing]},
        )
    allowed = {item.name for item in fields(THSolveInputs)}
    unknown = sorted(key for key in raw if key not in allowed)
    if unknown:
        raise TradeStudyError(
            "invalid_th_inputs",
            "th_inputs contains fields that are not part of THSolveInputs.",
            {"unknown": unknown},
        )
    raw["design"] = design
    return THSolveInputs(**raw)


def _job_dir(engine: Any, run_id: str) -> Path:
    return Path(engine.jobs_root) / str(run_id)


def _resolve_statepoint_path(engine: Any, run_id: str, summary: Mapping[str, Any]) -> Path:
    job_dir = _job_dir(engine, run_id)
    candidates: list[Path] = []
    for key in ("statepoint_path", "statepoint_file"):
        raw = summary.get(key)
        if isinstance(raw, str) and raw.strip():
            path = Path(raw)
            candidates.append(path if path.is_absolute() else job_dir / path)
    result_path = job_dir / "result_summary.json"
    if result_path.is_file():
        payload = json.loads(result_path.read_text(encoding="utf-8"))
        if isinstance(payload, Mapping):
            for key in ("statepoint_path", "statepoint_file"):
                raw = payload.get(key)
                if isinstance(raw, str) and raw.strip():
                    path = Path(raw)
                    candidates.append(path if path.is_absolute() else job_dir / path)
    xml_dir = job_dir / "openmc_xml"
    if xml_dir.is_dir():
        candidates.extend(sorted(xml_dir.glob("statepoint.*.h5")))
    for path in candidates:
        if path.is_file():
            return path
    raise TradeStudyError(
        "missing_required_input",
        "TH power mapping requires the live OpenMC statepoint from the same run.",
        {"missing": ["statepoint"], "run_id": run_id},
    )


def _map_live_power(engine: Any, design: Mapping[str, Any], run_id: str) -> Any:
    from physics.thermal_hydraulics.mesh import build_th_mesh
    from physics.thermal_hydraulics.power_mapping import map_power

    summary = engine.summaries[-1]
    mesh = build_th_mesh(design)
    tally_summary = summary.get("tally_summary")
    job_dir = _job_dir(engine, run_id)
    if not isinstance(tally_summary, Mapping):
        tally_path = job_dir / "tally_summary.json"
        if not tally_path.is_file():
            raise TradeStudyError(
                "missing_required_input",
                "TH power mapping requires a live OpenMC tally_summary.json.",
                {"missing": ["tally_summary"]},
            )
        tally_summary = json.loads(tally_path.read_text(encoding="utf-8"))
    result_summary = None
    result_path = job_dir / "result_summary.json"
    if result_path.is_file():
        loaded = json.loads(result_path.read_text(encoding="utf-8"))
        if isinstance(loaded, Mapping):
            result_summary = loaded
    statepoint_path = _resolve_statepoint_path(engine, run_id, summary)
    power = map_power(
        mesh,
        tally_summary,
        statepoint_path=statepoint_path,
        result_summary=result_summary,
    )
    return mesh, power


def _peak_fuel_temperature_K(th_summary: Mapping[str, Any]) -> float:
    fields = th_summary.get("temperature_fields")
    if not isinstance(fields, Mapping):
        raise TradeStudyError(
            "metric_unavailable",
            "TH result has no temperature_fields from which peak fuel temperature can be read.",
            {},
        )
    fuel = fields.get("fuel")
    if not isinstance(fuel, list) or not fuel:
        raise TradeStudyError(
            "metric_unavailable",
            "TH result has no fuel temperature field.",
            {},
        )
    values = []
    for item in fuel:
        if isinstance(item, Mapping) and item.get("T_K") is not None:
            values.append(float(item["T_K"]))
    if not values:
        raise TradeStudyError(
            "metric_unavailable",
            "TH fuel temperature field contains no T_K values.",
            {},
        )
    return max(values)


def evaluate_th_metrics_point(context: dict[str, Any]) -> dict[str, Any]:
    from physics.thermal_hydraulics.solver import solve_full_core_th

    request = context["request"]
    design = context["design"]
    keff_payload = evaluate_keff_point(context)
    engine = context["engine"]
    mesh, power = _map_live_power(engine, design, str(keff_payload["run_id"]))
    th_inputs = _th_inputs_from_request(request, design)
    result = solve_full_core_th(mesh, power, th_inputs)
    th_summary = result.th_summary
    metrics: dict[str, Any] = {}
    if th_summary.get("mdnbr") is not None:
        metrics["mdnbr"] = _metric(float(th_summary["mdnbr"]), "1")
    metrics["peak_fuel_temperature_K"] = _metric(_peak_fuel_temperature_K(th_summary), "K")
    payload = {
        "status": "completed",
        "metrics": metrics,
        "accuracy_tier": result.accuracy_tier,
        "verified": False,
        "verified_reason": "TH solve records accuracy tier; verification remains a neutronics criterion",
        "run_id": keff_payload["run_id"],
        "provenance": {
            "computed_by": "physics.thermal_hydraulics.solver.solve_full_core_th",
            "solver": "full_core_3d_th",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
            "openmc_run_id": keff_payload["run_id"],
        },
    }
    payload.update(_preserve_margin_flags(th_summary))
    payload.update({k: v for k, v in _preserve_margin_flags(result.as_dict()).items() if k not in payload})
    return payload


def evaluate_mwt_point(context: dict[str, Any], metric_name: str) -> dict[str, Any]:
    from physics.power_conversion.mwt_bounds import calculate_mwt_bounds

    request = context["request"]
    design = context["design"]
    if request.get("mwt_selection") is None:
        raise TradeStudyError(
            "missing_required_input",
            "MWt sweep requires explicit mwt_selection of max_operating or max_safe.",
            {"missing": ["mwt_selection"]},
        )
    keff_payload = evaluate_keff_point(context)
    engine = context["engine"]
    mesh, power = _map_live_power(engine, design, str(keff_payload["run_id"]))
    th_inputs = _th_inputs_from_request(request, design)
    bounds = calculate_mwt_bounds(
        design=design,
        th_inputs=th_inputs,
        reference_power=power,
        mesh=mesh,
        mwt_selection=request.get("mwt_selection"),
        coupling_mode=request.get("coupling_mode"),
    )
    selected = bounds.get("selected") if isinstance(bounds.get("selected"), Mapping) else bounds
    mwt_value = None
    if isinstance(selected, Mapping):
        mwt_value = selected.get("mwt")
        if mwt_value is None:
            mwt_value = selected.get("value_mwt")
    if mwt_value is None and request.get("mwt_selection") == "max_operating":
        operating = bounds.get("max_operating")
        if isinstance(operating, Mapping):
            mwt_value = operating.get("mwt")
    if mwt_value is None and request.get("mwt_selection") == "max_safe":
        safe = bounds.get("max_safe")
        if isinstance(safe, Mapping):
            mwt_value = safe.get("mwt")
    if mwt_value is None:
        raise TradeStudyError(
            "metric_unavailable",
            "MWt bound search did not return a calculated MWt value.",
            {"mwt_selection": request.get("mwt_selection")},
        )
    payload = {
        "status": "completed",
        "metrics": {metric_name: _metric(float(mwt_value), "MWt")},
        "accuracy_tier": str(bounds.get("accuracy_tier") or keff_payload["accuracy_tier"]),
        "verified": False,
        "verified_reason": str(
            bounds.get("verified_reason")
            or "MWt bounds are calculated searches and are not a neutronics verification result"
        ),
        "run_id": keff_payload["run_id"],
        "provenance": {
            "computed_by": "physics.power_conversion.mwt_bounds.calculate_mwt_bounds",
            "solver": "mwt_bounds",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
            "openmc_run_id": keff_payload["run_id"],
        },
    }
    payload.update(_preserve_margin_flags(bounds))
    return payload


def evaluate_void_worth_point(context: dict[str, Any]) -> dict[str, Any]:
    from physics.neutronics.coefficients import (
        CoefficientSuiteConfig,
        run_reactivity_coefficients_suite,
    )
    from physics.optimizers.parameters import moderator_to_fuel_ratio
    from physics.worker.queue import SerialJobQueue

    request = context["request"]
    design = context["design"]
    run_config = _eigenvalue_config(_require_run_config(request))
    jobs_root = Path(context["jobs_root"])
    parent_job_id = f"{context['study_id']}__void_{context['point_index']:03d}"
    suite = run_reactivity_coefficients_suite(
        design,
        jobs_root,
        parent_job_id,
        run_config,
        CoefficientSuiteConfig(coolant_void=True),
        queue=SerialJobQueue(jobs_root),
        child_executor=context.get("child_executor"),
        skip_prerun_gate=bool(request.get("skip_prerun_gate", False)),
    )
    payload_src = suite.payload
    coefficients = payload_src.get("coefficients") if isinstance(payload_src, Mapping) else None
    void_entry = None
    if isinstance(coefficients, Mapping):
        void_entry = coefficients.get("coolant_void")
    worth = None
    sigma = None
    if isinstance(void_entry, Mapping):
        partial = void_entry.get("partial_void")
        if isinstance(partial, Mapping):
            worth = partial.get("dk_over_k", partial.get("value"))
            sigma = partial.get("sigma_dk_over_k", partial.get("sigma", partial.get("std_dev")))
        if worth is None:
            worth = void_entry.get("dk_over_k", void_entry.get("value"))
            sigma = void_entry.get("sigma_dk_over_k", void_entry.get("sigma", void_entry.get("std_dev")))
    if worth is None:
        raise TradeStudyError(
            "metric_unavailable",
            "Coolant-void coefficient suite did not return a void worth.",
            {},
        )
    ratio = moderator_to_fuel_ratio(dict(design))
    ratio_value = ratio.get("v_mod_to_v_fuel", ratio.get("moderator_to_fuel_ratio"))
    if ratio_value is None:
        raise TradeStudyError(
            "metric_unavailable",
            "Moderator-to-fuel ratio calculation did not return a ratio.",
            {"ratio_keys": sorted(ratio)},
        )
    metrics = {
        "void_worth_dk_over_k": _metric(float(worth), "dk/k", None if sigma is None else float(sigma)),
        "moderator_to_fuel_ratio": _metric(float(ratio_value), "1"),
    }
    accuracy_tier = str(payload_src.get("accuracy_tier") or "screening")
    verified_reason = str(
        payload_src.get("accuracy_tier_reason")
        or "paired OpenMC coolant-void runs record accuracy tier"
    )
    result = {
        "status": "completed",
        "metrics": metrics,
        "accuracy_tier": accuracy_tier,
        "verified": bool(payload_src.get("all_verified", False)),
        "verified_reason": verified_reason,
        "run_id": parent_job_id,
        "provenance": {
            "computed_by": "physics.neutronics.coefficients.run_reactivity_coefficients_suite",
            "solver": "reactivity_coefficients",
            "live_evaluation": True,
            "surrogate_used": False,
            "interpolation_used": False,
            "ratio_computed_by": "physics.optimizers.parameters.moderator_to_fuel_ratio",
        },
    }
    result.update(_preserve_margin_flags(payload_src if isinstance(payload_src, Mapping) else {}))
    return result


def live_evaluator_for_preset(preset_id: str | None, metrics: list[str]) -> Evaluator:
    if preset_id == "dnbr_peak_temp_vs_power" or (
        "mdnbr" in metrics or "peak_fuel_temperature_K" in metrics
    ):
        return evaluate_th_metrics_point
    if preset_id == "mwt_vs_enrichment" or "mwt" in metrics:
        return lambda context: evaluate_mwt_point(context, "mwt")
    if preset_id == "max_power_vs_core_size" or "max_power_mwt" in metrics:
        return lambda context: evaluate_mwt_point(context, "max_power_mwt")
    if preset_id == "void_worth_vs_moderator_ratio" or "void_worth_dk_over_k" in metrics:
        return evaluate_void_worth_point
    return evaluate_keff_point
