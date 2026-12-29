"""Calculated max operating and max safe MWt bounds (M4-T16).

Approved record MWT-BOUNDS (Rev 5 Section 2.7): both bounds are found by
calculated search from geometry, materials, flow and cited limits. A user
never supplies an MWt value. The user selects only between max operating and
max safe, and between one-way (default) and two-way coupling.

Max operating MWt is the highest core thermal power at which every available
cited Normal Operating temperature limit (M4-T12) and the M4-T11 operating
DNBR/MCPR warning thresholds are met.

Max safe MWt is the highest core thermal power at which every available cited
Design-Basis Accident limit, melting/boiling/freezing limit, and M4-T11 safety
DNBR/MCPR limit is met.

Missing cited Normal Operating or DBA limits are data gaps. Limits are not
invented. The bound then uses only cited limits that exist and is flagged as
limited by available cited limits / not usable for final margins.

Search method and numerical settings are documented in
docs/M4_T16_MWt_Bounds.md. Those settings are numerical, not physics values.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from physics.coupling.mwt_eval import (
    COUPLING_ONE_WAY,
    COUPLING_TWO_WAY,
    DEFAULT_COUPLING_MODE,
    CouplingModeError,
    evaluate_one_way,
    evaluate_two_way,
    select_coupling_mode,
    watts_to_mwt,
)
from physics.thermal_hydraulics.chf import (
    BWR_TYPES,
    LimitSelectionError,
    evaluate_limit_status,
    select_thermal_limit,
)
from physics.thermal_hydraulics.coolant_properties import (
    UnknownCoolantError,
    resolve_coolant_id,
)
from physics.thermal_hydraulics.limits import (
    TIER_DBA,
    TIER_MELT,
    TIER_NORMAL,
    ThermalLimitError,
    evaluate_material_tier,
    list_th_materials,
)
from physics.thermal_hydraulics.mesh import THMesh, build_th_mesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField
from physics.thermal_hydraulics.solver import THSolveInputs, solve_full_core_th

MWT_BOUNDS_ID = "MWT-BOUNDS"

MWT_SELECTION_OPERATING = "max_operating"
MWT_SELECTION_SAFE = "max_safe"
_SELECTION_ALIASES = {
    MWT_SELECTION_OPERATING: MWT_SELECTION_OPERATING,
    MWT_SELECTION_SAFE: MWT_SELECTION_SAFE,
    "max_operating_mwt": MWT_SELECTION_OPERATING,
    "max_safe_mwt": MWT_SELECTION_SAFE,
}

# Numerical search settings, not physics values.
MWT_SEARCH_RELATIVE_TOLERANCE = 1.0e-4
MWT_SEARCH_MAX_BISECTION_ITERATIONS = 48
MWT_SEARCH_MAX_BRACKET_EXPANSIONS = 48

_OVERRIDE_KEYS = frozenset(
    {
        "mwt",
        "MWt",
        "mwt_override",
        "user_mwt",
        "override_mwt",
        "thermal_power_MWt",
        "thermal_power_mwt",
        "thermal_power_MWth",
        "core_thermal_power_MWt",
        "operating_mwt",
        "safe_mwt",
        "max_mwt",
    }
)


class MWtBoundError(ValueError):
    """Raised when an MWt bound cannot be calculated without inventing inputs."""


class MWtSelectionError(MWtBoundError):
    """Raised when the user selection is not a built-in bound or coupling identifier."""


class MWtOverrideError(MWtBoundError):
    """Raised when a user-supplied MWt value is rejected."""


@dataclass(frozen=True)
class SearchSettings:
    relative_tolerance: float
    max_bisection_iterations: int
    max_bracket_expansions: int

    def as_dict(self) -> dict[str, Any]:
        return {
            "method": "bracketed_bisection",
            "relative_tolerance": self.relative_tolerance,
            "max_bisection_iterations": self.max_bisection_iterations,
            "max_bracket_expansions": self.max_bracket_expansions,
            "kind": "numerical_settings_not_physics_values",
        }


def default_search_settings() -> SearchSettings:
    return SearchSettings(
        relative_tolerance=MWT_SEARCH_RELATIVE_TOLERANCE,
        max_bisection_iterations=MWT_SEARCH_MAX_BISECTION_ITERATIONS,
        max_bracket_expansions=MWT_SEARCH_MAX_BRACKET_EXPANSIONS,
    )


def resolve_search_settings(
    *,
    relative_tolerance: float | None = None,
    max_bisection_iterations: int | None = None,
    max_bracket_expansions: int | None = None,
) -> SearchSettings:
    settings = default_search_settings()
    tol = settings.relative_tolerance if relative_tolerance is None else float(relative_tolerance)
    n_bisect = (
        settings.max_bisection_iterations
        if max_bisection_iterations is None
        else int(max_bisection_iterations)
    )
    n_expand = (
        settings.max_bracket_expansions
        if max_bracket_expansions is None
        else int(max_bracket_expansions)
    )
    if not math.isfinite(tol) or tol <= 0.0:
        raise MWtBoundError("search relative_tolerance must be a positive finite numerical setting")
    if n_bisect <= 0 or n_expand <= 0:
        raise MWtBoundError("search iteration caps must be positive integers")
    return SearchSettings(tol, n_bisect, n_expand)


def select_mwt_mode(selection: Any) -> str:
    """Select max_operating or max_safe. Numeric MWt entry is rejected."""
    if isinstance(selection, (int, float)) and not isinstance(selection, bool):
        raise MWtOverrideError(
            "user-supplied MWt override is rejected; select max_operating or max_safe"
        )
    if not isinstance(selection, str) or selection not in _SELECTION_ALIASES:
        raise MWtSelectionError(
            f"unknown MWt selection {selection!r}; select max_operating or max_safe"
        )
    return _SELECTION_ALIASES[selection]


def reject_user_mwt_override(payload: Any) -> None:
    """Reject any user-supplied MWt value. Bounds are calculated, never given."""
    if payload is None:
        return
    if isinstance(payload, (int, float)) and not isinstance(payload, bool):
        raise MWtOverrideError(
            f"user-supplied MWt override is rejected; received numeric value {payload!r}"
        )
    if isinstance(payload, str):
        return
    if isinstance(payload, Mapping):
        for key, value in payload.items():
            if key in _OVERRIDE_KEYS and value is not None:
                raise MWtOverrideError(
                    f"user-supplied MWt override is rejected; field {key!r} received {value!r}"
                )
            if key in {"max_operating_mwt", "max_safe_mwt", "selected_mwt"} and isinstance(
                value, (int, float)
            ) and not isinstance(value, bool):
                raise MWtOverrideError(
                    f"user-supplied MWt override is rejected; field {key!r} received {value!r}"
                )
            if key == "power_conversion" and isinstance(value, Mapping):
                reject_user_mwt_override(value)
            if key == "mwt_selection" and isinstance(value, (int, float)) and not isinstance(
                value, bool
            ):
                raise MWtOverrideError(
                    "user-supplied MWt override is rejected; mwt_selection must be "
                    "max_operating or max_safe"
                )
        return
    if isinstance(payload, Sequence) and not isinstance(payload, (bytes, bytearray)):
        for item in payload:
            reject_user_mwt_override(item)


def _omit_none(value: Any) -> Any:
    """Drop None entries so result payloads never carry placeholder nulls."""
    if isinstance(value, Mapping):
        return {k: _omit_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_omit_none(v) for v in value]
    if isinstance(value, tuple):
        return [_omit_none(v) for v in value]
    return value


def catalog_limit_material_id(identifier: str) -> str:
    """Map a TH coolant or catalog identifier onto an M4-T12 material_id."""
    known = set(list_th_materials())
    if identifier in known:
        return identifier
    try:
        resolved = resolve_coolant_id(identifier)
    except UnknownCoolantError as exc:
        raise ThermalLimitError(str(exc)) from exc
    for material_id in known:
        if not material_id.startswith("coolant."):
            continue
        try:
            if resolve_coolant_id(material_id) == resolved:
                return material_id
        except UnknownCoolantError:
            continue
    raise ThermalLimitError(
        f"no M4-T12 thermal-limit record for coolant {identifier!r}"
    )


def design_fingerprint(
    design: Mapping[str, Any] | None,
    th_inputs: THSolveInputs,
    mesh: THMesh | None = None,
) -> str:
    """Stable fingerprint of geometry, materials, flow and declared TH inputs."""
    payload = {
        "design": None if design is None else json.loads(json.dumps(design, sort_keys=True, default=str)),
        "inlet_temperature_K": th_inputs.inlet_temperature_K,
        "inlet_pressure_Pa": th_inputs.inlet_pressure_Pa,
        "total_mass_flow_kg_s": th_inputs.total_mass_flow_kg_s,
        "coolant_id": th_inputs.coolant_id,
        "fuel_material_id": th_inputs.fuel_material_id,
        "clad_material_id": th_inputs.clad_material_id,
        "coolant_material_id": th_inputs.coolant_material_id,
        "structure_material_id": th_inputs.structure_material_id,
        "reactor_type": th_inputs.reactor_type,
        "flow_mode": th_inputs.flow_mode,
        "mesh_channel_ids": None if mesh is None else [col.channel_id for col in mesh.columns],
        "mesh_axial_zones": None if mesh is None else mesh.axial_zone_count,
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _field_extrema(th_summary: Mapping[str, Any]) -> dict[str, float | None]:
    fields = th_summary.get("temperature_fields") or {}

    def _vals(name: str) -> list[float]:
        rows = fields.get(name) or []
        out: list[float] = []
        for row in rows:
            if isinstance(row, Mapping) and row.get("T_K") is not None:
                out.append(float(row["T_K"]))
        return out

    fuel = _vals("fuel")
    clad = _vals("clad")
    coolant = _vals("coolant")
    structure = _vals("structure")
    return {
        "fuel_max_K": max(fuel) if fuel else None,
        "clad_max_K": max(clad) if clad else None,
        "coolant_max_K": max(coolant) if coolant else None,
        "coolant_min_K": min(coolant) if coolant else None,
        "structure_K": structure[0] if structure else None,
    }


def _dnbr_mcpr_threshold(limit_record: Mapping[str, Any], *, operating: bool) -> dict[str, Any]:
    if operating and limit_record.get("warning_below") is not None:
        threshold = float(limit_record["warning_below"])
        kind = "operating_warning_threshold"
        citation = (
            f"{limit_record['citation']}; operating threshold is the M4-T11 "
            f"warning_below value {threshold}"
        )
    else:
        threshold = float(limit_record["limit"])
        kind = "safety_limit" if not operating else "cited_operating_limit"
        citation = str(limit_record["citation"])
    return {
        "limit_id": limit_record["limit_id"],
        "metric": limit_record["metric"],
        "threshold": threshold,
        "kind": kind,
        "citation": citation,
        "citation_status": limit_record["citation_status"],
        "safety_limit": float(limit_record["limit"]),
        "warning_below": limit_record.get("warning_below"),
    }


def _collect_temperature_constraints(
    *,
    material_id: str,
    t_hot_K: float | None,
    t_cold_K: float | None,
    tiers: Sequence[str],
    pressure_Pa: float,
    role: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str], bool]:
    constraints: list[dict[str, Any]] = []
    data_gaps: list[dict[str, Any]] = []
    notes: list[str] = []
    usable = True
    if t_hot_K is None:
        data_gaps.append(
            {
                "material_id": material_id,
                "role": role,
                "status": "temperature_unavailable",
                "reason": f"{role} temperature field is unavailable",
            }
        )
        return constraints, data_gaps, notes, False
    t_cold = t_hot_K if t_cold_K is None else t_cold_K
    for tier in tiers:
        hot = evaluate_material_tier(material_id, float(t_hot_K), tier=tier, pressure_Pa=pressure_Pa)
        cold = evaluate_material_tier(material_id, float(t_cold), tier=tier, pressure_Pa=pressure_Pa)
        data_gaps.extend(hot["data_gaps"])
        notes.extend(hot["notes"])
        if not hot["usable_for_final_margins"]:
            usable = False
        evaluated_any = False
        for hot_limit, cold_limit in zip(hot["limits"], cold["limits"], strict=True):
            chosen = hot_limit if hot_limit.get("bound") == "upper" else cold_limit
            item = {
                "constraint_id": f"{role}:{chosen['limit_id']}",
                "role": role,
                "material_id": material_id,
                "tier": tier,
                "limit_id": chosen["limit_id"],
                "kind": chosen["kind"],
                "bound": chosen["bound"],
                "status": chosen["status"],
                "hover_note": chosen.get("hover_note"),
                "source_citation": chosen.get("source_citation"),
            }
            if chosen["status"] != "evaluated" or chosen.get("margin") is None:
                item["meets_limit"] = False
                item["available"] = False
                usable = False
                constraints.append(item)
                continue
            evaluated_any = True
            margin = chosen["margin"]
            item["available"] = True
            item["value_K"] = margin["value_K"]
            item["limit_K"] = margin["limit_K"]
            item["difference_K"] = margin["difference_K"]
            item["percent_margin"] = margin["percent_margin"]
            item["meets_limit"] = bool(margin["meets_limit"])
            constraints.append(item)
        if not evaluated_any and not hot["limits"]:
            notes.append(
                f"{material_id} tier {tier}: no cited numeric limit; data gap recorded, "
                "no limit invented"
            )
    return constraints, data_gaps, notes, usable


def evaluate_bound_feasibility(
    th_summary: Mapping[str, Any] | None,
    th_inputs: THSolveInputs,
    *,
    bound: str,
    solve_failed: bool = False,
    solve_failure_reason: str | None = None,
) -> dict[str, Any]:
    """Return whether a TH state meets the cited limits for one bound type."""
    operating = bound == MWT_SELECTION_OPERATING
    tiers = (TIER_NORMAL,) if operating else (TIER_DBA, TIER_MELT)
    reasons: list[str] = []
    notes: list[str] = []
    data_gaps: list[dict[str, Any]] = []
    constraints: list[dict[str, Any]] = []
    usable = True
    if solve_failed or th_summary is None:
        return {
            "feasible": False,
            "usable_for_final_margins": False,
            "constraints": [],
            "data_gaps": [
                {
                    "status": "th_solve_failed",
                    "reason": solve_failure_reason or "TH summary unavailable",
                }
            ],
            "notes": [solve_failure_reason or "TH summary unavailable"],
            "governing_constraint": None,
            "active_limit_tiers": list(tiers),
            "cited_limit_count": 0,
        }

    extrema = _field_extrema(th_summary)
    pressure = float(th_inputs.inlet_pressure_Pa)
    materials: list[tuple[str, str, float | None, float | None]] = []
    if th_inputs.fuel_material_id:
        materials.append(("fuel", th_inputs.fuel_material_id, extrema["fuel_max_K"], None))
    if th_inputs.clad_material_id:
        materials.append(("clad", th_inputs.clad_material_id, extrema["clad_max_K"], None))
    coolant_id = th_inputs.coolant_material_id or th_inputs.coolant_id
    if coolant_id:
        try:
            coolant_material = catalog_limit_material_id(str(coolant_id))
            materials.append(
                (
                    "coolant",
                    coolant_material,
                    extrema["coolant_max_K"],
                    extrema["coolant_min_K"],
                )
            )
        except ThermalLimitError as exc:
            data_gaps.append(
                {
                    "material_id": coolant_id,
                    "status": "data_gap",
                    "reason": str(exc),
                }
            )
            usable = False
    if th_inputs.structure_material_id and extrema["structure_K"] is not None:
        materials.append(
            ("structure", th_inputs.structure_material_id, extrema["structure_K"], None)
        )

    for role, material_id, t_hot, t_cold in materials:
        try:
            found, gaps, mat_notes, mat_usable = _collect_temperature_constraints(
                material_id=material_id,
                t_hot_K=t_hot,
                t_cold_K=t_cold,
                tiers=tiers,
                pressure_Pa=pressure,
                role=role,
            )
        except (ThermalLimitError, ValueError) as exc:
            data_gaps.append(
                {
                    "material_id": material_id,
                    "role": role,
                    "status": "unavailable",
                    "reason": str(exc),
                }
            )
            usable = False
            continue
        constraints.extend(found)
        data_gaps.extend(gaps)
        notes.extend(mat_notes)
        if not mat_usable:
            usable = False

    dnbr_id = th_inputs.dnbr_limit_id or "LIMIT-DNBR-DEFAULT"
    mcpr_id = th_inputs.mcpr_limit_id or "LIMIT-MCPR-DEFAULT"
    mdnbr = th_summary.get("mdnbr")
    mcpr = th_summary.get("mcpr")
    water = False
    coolant_token = th_inputs.coolant_id or th_inputs.coolant_material_id
    if coolant_token:
        try:
            water = resolve_coolant_id(str(coolant_token)) in {"H2O", "D2O"}
        except UnknownCoolantError:
            water = str(coolant_token) in {"H2O", "D2O", "coolant.h2o", "coolant.d2o"}

    if water:
        try:
            dnbr_record = select_thermal_limit(dnbr_id)
        except LimitSelectionError as exc:
            raise MWtBoundError(str(exc)) from exc
        threshold = _dnbr_mcpr_threshold(dnbr_record, operating=operating)
        status = evaluate_limit_status(
            None if mdnbr is None else float(mdnbr),
            {**dnbr_record, "limit": threshold["threshold"], "warning_below": None},
        )
        item = {
            "constraint_id": f"dnbr:{threshold['limit_id']}:{threshold['kind']}",
            "role": "dnbr",
            "metric": "DNBR",
            "limit_id": threshold["limit_id"],
            "kind": threshold["kind"],
            "threshold": threshold["threshold"],
            "citation": threshold["citation"],
            "citation_status": threshold["citation_status"],
            "value": None if mdnbr is None else float(mdnbr),
            "available": mdnbr is not None,
            "meets_limit": bool(status["meets_limit"]) and mdnbr is not None,
            "status": status["status"],
        }
        if mdnbr is not None:
            item["percent_margin"] = (float(mdnbr) - threshold["threshold"]) / threshold["threshold"]
        constraints.append(item)
        if mdnbr is None:
            reasons.append("MDNBR unavailable")
            usable = False
        if threshold["citation_status"] != "cited":
            usable = False
            notes.append(
                f"{threshold['limit_id']} citation_status is {threshold['citation_status']}"
            )

    if th_inputs.reactor_type in BWR_TYPES:
        try:
            mcpr_record = select_thermal_limit(mcpr_id)
        except LimitSelectionError as exc:
            raise MWtBoundError(str(exc)) from exc
        threshold = _dnbr_mcpr_threshold(mcpr_record, operating=operating)
        status = evaluate_limit_status(
            None if mcpr is None else float(mcpr),
            {**mcpr_record, "limit": threshold["threshold"], "warning_below": None},
        )
        item = {
            "constraint_id": f"mcpr:{threshold['limit_id']}:{threshold['kind']}",
            "role": "mcpr",
            "metric": "MCPR",
            "limit_id": threshold["limit_id"],
            "kind": threshold["kind"],
            "threshold": threshold["threshold"],
            "citation": threshold["citation"],
            "citation_status": threshold["citation_status"],
            "value": None if mcpr is None else float(mcpr),
            "available": mcpr is not None,
            "meets_limit": bool(status["meets_limit"]) and mcpr is not None,
            "status": status["status"],
        }
        if mcpr is not None:
            item["percent_margin"] = (float(mcpr) - threshold["threshold"]) / threshold["threshold"]
        constraints.append(item)
        if mcpr is None:
            reasons.append("MCPR unavailable")
            usable = False
        if threshold["citation_status"] != "cited":
            usable = False
            notes.append(
                f"{threshold['limit_id']} citation_status is {threshold['citation_status']}"
            )

    cited = [c for c in constraints if c.get("available")]
    failed = [c for c in cited if not c.get("meets_limit")]
    if not cited:
        reasons.append("no cited limit was available to evaluate")
        usable = False
        feasible = False
    else:
        feasible = not failed and not any(
            (not c.get("available")) and c.get("role") in {"dnbr", "mcpr"} for c in constraints
        )

    governing = None
    if failed:
        ranked_failed = [c for c in failed if c.get("percent_margin") is not None]
        governing = (
            min(ranked_failed, key=lambda c: float(c["percent_margin"]))
            if ranked_failed
            else failed[0]
        )
    else:
        ranked = [c for c in cited if c.get("percent_margin") is not None]
        if ranked:
            governing = min(ranked, key=lambda c: float(c["percent_margin"]))

    if data_gaps:
        usable = False
        notes.append(
            "bound is limited by available cited limits; missing cited Normal Operating "
            "or DBA values are recorded as data gaps and are not invented"
        )
    if not th_summary.get("usable_for_final_margins", False):
        usable = False
        reasons.extend(list(th_summary.get("margin_usability_reasons") or []))
    if th_summary.get("unvalidated_loop_solver"):
        usable = False
        reasons.append("unvalidated loop solver")

    return {
        "feasible": feasible,
        "usable_for_final_margins": usable and feasible,
        "constraints": constraints,
        "data_gaps": data_gaps,
        "notes": list(dict.fromkeys([*notes, *reasons])),
        "governing_constraint": governing,
        "active_limit_tiers": list(tiers),
        "cited_limit_count": len(cited),
        "failed_constraints": failed,
        "temperature_extrema": extrema,
        "mdnbr": mdnbr,
        "mcpr": mcpr,
    }


def _explanatory_note(
    *,
    bound: str,
    coupling_mode: str,
    evaluation: Mapping[str, Any],
    search: Mapping[str, Any],
    assumptions: Sequence[str],
) -> str:
    governing = evaluation.get("governing_constraint") or {}
    governing_id = governing.get("constraint_id", "none evaluated")
    gaps = evaluation.get("data_gaps") or []
    gap_text = "none" if not gaps else "; ".join(
        str(g.get("reason") or g.get("status")) for g in gaps
    )
    flags = evaluation.get("notes") or []
    flag_text = "none" if not flags else "; ".join(str(x) for x in flags)
    assumption_text = "; ".join(assumptions)
    return (
        f"MWt estimate for {bound} by calculated search ({search['method']}). "
        f"Assumptions: {assumption_text}. "
        f"Active limit tiers: {', '.join(evaluation.get('active_limit_tiers') or [])}. "
        f"Governing limiting constraint: {governing_id}. "
        f"Coupling mode: {coupling_mode}. "
        f"Data gaps: {gap_text}. "
        f"Propagated flags: {flag_text}."
    )


def _evaluate_candidate(
    *,
    coupling_mode: str,
    mesh: THMesh,
    reference_power: MappedPowerField,
    th_inputs: THSolveInputs,
    candidate_power_W: float,
    bound: str,
    th_solver: Callable[..., Any],
    picard_config: Any,
    picard_runner: Callable[..., Any] | None,
) -> dict[str, Any]:
    if coupling_mode == COUPLING_ONE_WAY:
        coupled = evaluate_one_way(
            mesh,
            reference_power,
            th_inputs,
            candidate_power_W,
            th_solver=th_solver,
        )
    else:
        if picard_config is None:
            raise MWtBoundError("two-way coupling requires a PicardConfig")
        coupled = evaluate_two_way(
            picard_config,
            candidate_power_W,
            picard_runner=picard_runner,
        )
    feasibility = evaluate_bound_feasibility(
        coupled.get("th_summary"),
        th_inputs,
        bound=bound,
        solve_failed=bool(coupled.get("solve_failed")),
        solve_failure_reason=coupled.get("solve_failure_reason"),
    )
    if coupled.get("unvalidated_loop_solver"):
        feasibility["usable_for_final_margins"] = False
        feasibility["notes"] = list(
            dict.fromkeys([*feasibility["notes"], "unvalidated loop solver"])
        )
    if coupling_mode == COUPLING_TWO_WAY and coupled.get("picard_converged") is False:
        feasibility["usable_for_final_margins"] = False
        feasibility["notes"] = list(
            dict.fromkeys(
                [
                    *feasibility["notes"],
                    coupled.get("picard_verified_reason")
                    or "Picard coupling did not converge",
                ]
            )
        )
    return {"coupled": coupled, "feasibility": feasibility}


def search_mwt_bound(
    *,
    bound: str,
    coupling_mode: str,
    mesh: THMesh,
    reference_power: MappedPowerField,
    th_inputs: THSolveInputs,
    search: SearchSettings,
    th_solver: Callable[..., Any] = solve_full_core_th,
    picard_config: Any = None,
    picard_runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Find the highest feasible core thermal power by bracketed bisection."""
    seed_W = float(reference_power.core_thermal_power_W)
    if seed_W <= 0.0:
        raise MWtBoundError("reference mapped power must be positive")

    cache: dict[float, dict[str, Any]] = {}

    def _at(power_W: float) -> dict[str, Any]:
        key = float(power_W)
        if key not in cache:
            cache[key] = _evaluate_candidate(
                coupling_mode=coupling_mode,
                mesh=mesh,
                reference_power=reference_power,
                th_inputs=th_inputs,
                candidate_power_W=key,
                bound=bound,
                th_solver=th_solver,
                picard_config=picard_config,
                picard_runner=picard_runner,
            )
        return cache[key]

    lo = seed_W
    lo_eval = _at(lo)
    expansions = 0
    if not lo_eval["feasibility"]["feasible"]:
        found_feasible = False
        for expansions in range(1, search.max_bracket_expansions + 1):
            lo = lo * 0.5
            lo_eval = _at(lo)
            if lo_eval["feasibility"]["feasible"]:
                found_feasible = True
                break
        if not found_feasible:
            return {
                "available": False,
                "mwt": None,
                "power_W": None,
                "reason": (
                    "no feasible power found while reducing the search seed; "
                    "cited limits are already violated or the TH/Picard solve failed"
                ),
                "search": {
                    **search.as_dict(),
                    "expansions": expansions,
                    "bisection_iterations": 0,
                    "bracket_W": None,
                    "evaluations": len(cache),
                },
                "evaluation": lo_eval["feasibility"],
                "coupled": lo_eval["coupled"],
            }

    hi = lo
    hi_eval = lo_eval
    bracketed = False
    for expansions in range(1, search.max_bracket_expansions + 1):
        hi = hi * 2.0
        hi_eval = _at(hi)
        if not hi_eval["feasibility"]["feasible"]:
            bracketed = True
            break
        lo = hi
        lo_eval = hi_eval
    monotonic = _search_is_monotonic(cache)
    if not bracketed:
        evaluation = dict(lo_eval["feasibility"])
        evaluation["notes"] = list(
            dict.fromkeys(
                [
                    *evaluation.get("notes", []),
                    "search expansion cap reached while cited limits were still met",
                ]
            )
        )
        return {
            "available": True,
            "mwt": watts_to_mwt(lo),
            "power_W": lo,
            "reason": (
                "search expansion cap reached while the candidate still met cited limits; "
                "the reported value is a lower estimate, not a closed bound"
            ),
            "search": {
                **search.as_dict(),
                "expansions": expansions,
                "bisection_iterations": 0,
                "bracket_W": [lo, hi],
                "bracket_closed": False,
                "evaluations": len(cache),
                "monotonic": monotonic,
            },
            "evaluation": evaluation,
            "coupled": lo_eval["coupled"],
            "usable_for_final_margins": False,
        }

    iterations = 0
    for iterations in range(1, search.max_bisection_iterations + 1):
        if (hi - lo) / hi <= search.relative_tolerance:
            break
        mid = 0.5 * (lo + hi)
        mid_eval = _at(mid)
        if mid_eval["feasibility"]["feasible"]:
            lo = mid
            lo_eval = mid_eval
        else:
            hi = mid
            hi_eval = mid_eval
    monotonic = _search_is_monotonic(cache)
    evaluation = dict(lo_eval["feasibility"])
    upper = hi_eval["feasibility"]
    upper_coupled = hi_eval["coupled"]
    if upper_coupled.get("solve_failed"):
        evaluation["governing_constraint"] = {
            "constraint_id": "th_or_picard_solve_unavailable",
            "role": "solver",
            "reason": upper_coupled.get("solve_failure_reason"),
        }
        evaluation["notes"] = list(
            dict.fromkeys(
                [
                    *evaluation.get("notes", []),
                    "upper search bracket is infeasible because the TH or Picard solve failed",
                    str(upper_coupled.get("solve_failure_reason")),
                ]
            )
        )
        evaluation["usable_for_final_margins"] = False
    elif upper.get("failed_constraints"):
        evaluation["governing_constraint"] = upper.get("governing_constraint")
    if not monotonic:
        evaluation["usable_for_final_margins"] = False
        evaluation["notes"] = list(
            dict.fromkeys(
                [
                    *evaluation.get("notes", []),
                    "feasibility was not monotonic in core power on the evaluated points",
                ]
            )
        )
    return {
        "available": True,
        "mwt": watts_to_mwt(lo),
        "power_W": lo,
        "reason": "highest feasible power found by bracketed bisection",
        "search": {
            **search.as_dict(),
            "expansions": expansions,
            "bisection_iterations": iterations,
            "bracket_W": [lo, hi],
            "bracket_closed": True,
            "evaluations": len(cache),
            "monotonic": monotonic,
        },
        "evaluation": evaluation,
        "coupled": lo_eval["coupled"],
        "usable_for_final_margins": bool(evaluation["usable_for_final_margins"]) and monotonic,
    }


def _search_is_monotonic(cache: Mapping[float, Mapping[str, Any]]) -> bool:
    seen_infeasible = False
    for power_W in sorted(cache):
        feasible = bool(cache[power_W]["feasibility"]["feasible"])
        if not feasible:
            seen_infeasible = True
        elif seen_infeasible:
            return False
    return True


def _bound_payload(
    *,
    bound: str,
    coupling_mode: str,
    search_result: Mapping[str, Any],
    assumptions: Sequence[str],
) -> dict[str, Any]:
    evaluation = search_result["evaluation"]
    search = search_result["search"]
    note = _explanatory_note(
        bound=bound,
        coupling_mode=coupling_mode,
        evaluation=evaluation,
        search=search,
        assumptions=assumptions,
    )
    usable = bool(search_result.get("usable_for_final_margins", False))
    if not search_result.get("available"):
        usable = False
    if evaluation.get("data_gaps"):
        usable = False
    payload = {
        "bound": bound,
        "available": bool(search_result.get("available")),
        "mwt": search_result.get("mwt"),
        "power_W": search_result.get("power_W"),
        "unit": "MWt",
        "coupling_mode": coupling_mode,
        "active_limit_tiers": evaluation.get("active_limit_tiers"),
        "governing_constraint": evaluation.get("governing_constraint"),
        "constraints": evaluation.get("constraints"),
        "data_gaps": evaluation.get("data_gaps"),
        "limited_by_available_cited_limits": bool(evaluation.get("data_gaps")),
        "usable_for_final_margins": usable,
        "explanatory_note": note,
        "assumptions": list(assumptions),
        "notes": evaluation.get("notes"),
        "search": search,
        "reason": search_result.get("reason"),
        "mdnbr": evaluation.get("mdnbr"),
        "mcpr": evaluation.get("mcpr"),
        "temperature_extrema": evaluation.get("temperature_extrema"),
        "correlation_id": MWT_BOUNDS_ID,
        "citation": "Reactor Sim v2 Builder's Instructions Rev 5 Section 2.7",
    }
    if payload["mwt"] is None:
        payload.pop("mwt")
        payload.pop("power_W")
    return payload


def calculate_mwt_bounds(
    *,
    design: Mapping[str, Any],
    th_inputs: THSolveInputs,
    reference_power: MappedPowerField,
    mesh: THMesh | None = None,
    axial_zones: int | None = None,
    mwt_selection: Any = None,
    coupling_mode: Any = None,
    picard_config: Any = None,
    picard_runner: Callable[..., Any] | None = None,
    th_solver: Callable[..., Any] = solve_full_core_th,
    mesh_builder: Callable[..., THMesh] = build_th_mesh,
    search_relative_tolerance: float | None = None,
    search_max_bisection_iterations: int | None = None,
    search_max_bracket_expansions: int | None = None,
    user_mwt_override: Any = None,
) -> dict[str, Any]:
    """Calculate max operating and max safe MWt. Never accept a user MWt value."""
    reject_user_mwt_override(user_mwt_override)
    reject_user_mwt_override(design)
    if isinstance(design, Mapping):
        reject_user_mwt_override(design.get("power_conversion"))

    selection = None
    if mwt_selection is not None:
        selection = select_mwt_mode(mwt_selection)
    elif isinstance(design, Mapping):
        pc = design.get("power_conversion")
        if isinstance(pc, Mapping) and pc.get("mwt_selection") is not None:
            selection = select_mwt_mode(pc.get("mwt_selection"))

    mode_source = coupling_mode
    if mode_source is None and isinstance(design, Mapping):
        pc = design.get("power_conversion")
        if isinstance(pc, Mapping):
            mode_source = pc.get("coupling_mode")
    try:
        mode = select_coupling_mode(mode_source)
    except CouplingModeError as exc:
        raise MWtSelectionError(str(exc)) from exc

    search = resolve_search_settings(
        relative_tolerance=search_relative_tolerance,
        max_bisection_iterations=search_max_bisection_iterations,
        max_bracket_expansions=search_max_bracket_expansions,
    )

    if mesh is None:
        mesh_kwargs: dict[str, Any] = {}
        if axial_zones is not None:
            mesh_kwargs["axial_zones"] = int(axial_zones)
        mesh = mesh_builder(design, **mesh_kwargs)

    assumptions = [
        "bounds are calculated from geometry, materials, declared flow and cited limits",
        "the user does not supply an MWt value",
        "one-way coupling holds the mapped power shape fixed while total power is scaled"
        if mode == COUPLING_ONE_WAY
        else "two-way coupling re-runs the M4-T14 Picard loop at each candidate power",
        "max operating uses M4-T12 Normal Operating limits plus M4-T11 operating DNBR/MCPR thresholds",
        "max safe uses M4-T12 Design-Basis Accident and melting/boiling/freezing limits plus M4-T11 safety DNBR/MCPR limits",
        "missing cited Normal Operating or DBA limits are data gaps; no limit is invented",
        "control-element repositioning is not searched; the declared control state is held fixed",
    ]

    operating = search_mwt_bound(
        bound=MWT_SELECTION_OPERATING,
        coupling_mode=mode,
        mesh=mesh,
        reference_power=reference_power,
        th_inputs=th_inputs,
        search=search,
        th_solver=th_solver,
        picard_config=picard_config,
        picard_runner=picard_runner,
    )
    safe = search_mwt_bound(
        bound=MWT_SELECTION_SAFE,
        coupling_mode=mode,
        mesh=mesh,
        reference_power=reference_power,
        th_inputs=th_inputs,
        search=search,
        th_solver=th_solver,
        picard_config=picard_config,
        picard_runner=picard_runner,
    )
    operating_payload = _bound_payload(
        bound=MWT_SELECTION_OPERATING,
        coupling_mode=mode,
        search_result=operating,
        assumptions=assumptions,
    )
    safe_payload = _bound_payload(
        bound=MWT_SELECTION_SAFE,
        coupling_mode=mode,
        search_result=safe,
        assumptions=assumptions,
    )
    selected = None
    if selection == MWT_SELECTION_OPERATING:
        selected = operating_payload
    elif selection == MWT_SELECTION_SAFE:
        selected = safe_payload

    fingerprint = design_fingerprint(design, th_inputs, mesh)
    result = {
        "correlation_id": MWT_BOUNDS_ID,
        "citation": "Reactor Sim v2 Builder's Instructions Rev 5 Section 2.7",
        "coupling_mode": mode,
        "default_coupling_mode": DEFAULT_COUPLING_MODE,
        "mwt_selection": selection,
        "max_operating": operating_payload,
        "max_safe": safe_payload,
        "selected": selected,
        "design_fingerprint": fingerprint,
        "search": search.as_dict(),
        "user_mwt_override_accepted": False,
        "computed_by": "physics.power_conversion.mwt_bounds.calculate_mwt_bounds",
        "reuse": [
            "physics.thermal_hydraulics.solver.solve_full_core_th",
            "physics.thermal_hydraulics.limits.evaluate_material_tier",
            "physics.thermal_hydraulics.chf.select_thermal_limit",
            "physics.coupling.picard.run_picard_coupling",
        ],
    }
    if selected is None:
        result.pop("selected")
        result.pop("mwt_selection")
    return _omit_none(result)


def select_mwt_bound(bounds: Mapping[str, Any], selection: Any) -> dict[str, Any]:
    """Return the user-selected calculated bound. Numeric MWt entry is rejected."""
    mode = select_mwt_mode(selection)
    key = "max_operating" if mode == MWT_SELECTION_OPERATING else "max_safe"
    if key not in bounds:
        raise MWtBoundError(f"calculated bounds payload is missing {key}")
    chosen = dict(bounds[key])
    chosen["mwt_selection"] = mode
    return chosen
