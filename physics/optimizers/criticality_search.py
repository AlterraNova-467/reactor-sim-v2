"""Criticality search over enrichment, rod position, drum angle, core size, and boron (M3-T17).

Contract (M3 ticket plan, M3-T17):
- Every evaluation is a live OpenMC eigenvalue run executed through SerialJobQueue (M3-T06)
  as a child of one parent multi-run job with job_kind "search". No precomputed tables,
  no surrogate models.
- Searchable parameters, individually or combined: enrichment (U-235 wt%, never at%),
  rod_position (insertion fraction in [0, 1], honoring top_entry / bottom_entry through
  set_control_system_insertion), drum_angle (degrees in [0, 180]), core_size (active height,
  cylindrical clip radius, or uniform radial scale), boron_concentration (soluble boron ppm wt).
  Enrichment is never restricted by any weapons-limit rule here (that gate is held in M3-T25).
- Default target k-eff = 1.000 (user editable). Convergence tolerance at each evaluation is
  max(0.001, 2 * sigma_k) using that evaluation's own sigma_k.
- Single parameter: evaluate both bounds, then a safeguarded Illinois regula-falsi iteration
  inside the bracket, with bisection fallback whenever the interpolation leaves the bracket,
  the denominator is degenerate, or the step is smaller than the Monte Carlo noise allows.
- Combined (2+ parameters): staged coordinate search in user order. Each stage runs the 1D
  safeguarded search on one parameter with the others held fixed. If the stage saturates at a
  bound without reaching the target, that parameter stays at the bound nearest the target and
  the next parameter continues. Stages repeat in cycles until convergence, until a full cycle
  moves no parameter (bounds_saturated), or until the evaluation cap (iteration_cap_reached).
- Non-convergence returns status "not_converged", converged False, an exact reason, the best
  achieved point, and the full iteration history.
- Cancellation: cancel_event / is_canceled checked before every evaluation and forwarded to the
  OpenMC runner. A canceled pass has status "failed", canceled True, reason "canceled_by_user",
  never mutates the caller's design, and writes no result file and no converged values.
- accuracy_tier and child_accuracy_tiers are rolled up with aggregate_multi_run_accuracy_tier
  (M3-T14) over every executed child run.
"""

from __future__ import annotations

import copy
import json
import math
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal

import jsonschema
import numpy as np

from physics.geometry.control import ControlType
from physics.materials.catalog import MATERIALS_DIR, load_all_materials
from physics.neutronics.accuracy_tier import MultiRunAccuracyTier, aggregate_multi_run_accuracy_tier
from physics.neutronics.coefficients import (
    ChildRunExecutor,
    ControlBankSpec,
    _default_child_run_executor,
    _extract_k_and_sigma,
    set_control_system_insertion,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.worker.events import utc_now_iso
from physics.worker.job_folder import JobFolder
from physics.worker.queue import QueuedRunSpec, SerialJobQueue, WorkerCancelSignal

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"
CRITICALITY_SEARCH_SCHEMA_PATH = SCHEMAS_DIR / "criticality_search_result.schema.json"

SearchParameterName = Literal[
    "enrichment", "rod_position", "drum_angle", "core_size", "boron_concentration"
]
SEARCH_PARAMETERS: tuple[str, ...] = (
    "enrichment",
    "rod_position",
    "drum_angle",
    "core_size",
    "boron_concentration",
)
CoreSizeMode = Literal["active_height_cm", "clip_radius_cm", "radial_scale"]
CORE_SIZE_MODES: tuple[str, ...] = ("active_height_cm", "clip_radius_cm", "radial_scale")

PARAMETER_UNITS: dict[str, str] = {
    "enrichment": "wt%",
    "rod_position": "insertion_fraction",
    "drum_angle": "deg",
    "boron_concentration": "ppm_wt",
}
CORE_SIZE_UNITS: dict[str, str] = {
    "active_height_cm": "cm",
    "clip_radius_cm": "cm",
    "radial_scale": "dimensionless",
}

# Physics validity of the fresh enriched uranium vector (physics/materials/isotopics.py):
# 0.0 < enrichment_wt_pct <= 99.0 wt%. No weapons-limit restriction is applied (Gate 4, M3-T25).
ENRICHMENT_VALID_WT_PCT: tuple[float, float] = (0.0, 99.0)
ROD_POSITION_VALID: tuple[float, float] = (0.0, 1.0)
DRUM_ANGLE_VALID_DEG: tuple[float, float] = (0.0, 180.0)
# Physical ceiling for a solute mass fraction (1e6 ppm wt = pure solute); material records may
# declare a tighter dissolved_boron_range_ppm.
BORON_PHYSICAL_MAX_PPM = 1.0e6

DEFAULT_TARGET_K_EFF = 1.000
ABSOLUTE_TOLERANCE_FLOOR = 0.001
SIGMA_TOLERANCE_MULTIPLIER = 2.0
DEFAULT_MAX_EVALUATIONS = 30

TOLERANCE_FORMULA_TEXT = "tol = max(0.001, 2 * sigma_k), sigma_k from the same evaluation"
SINGLE_SEARCH_METHOD_TEXT = (
    "Single parameter: both user bounds are evaluated first; if the target is bracketed, a "
    "safeguarded Illinois regula-falsi iteration runs inside the bracket with bisection fallback "
    "(out-of-bracket, degenerate, or sub-noise interpolation steps fall back to the midpoint)."
)
COMBINED_SEARCH_METHOD_TEXT = (
    "Combined parameters: staged coordinate search in user order. Each stage runs the safeguarded "
    "1D search on one parameter with the others fixed; a parameter that saturates at a bound "
    "without reaching the target stays at the bound nearest the target while later parameters "
    "continue. Stages cycle until convergence, until a full cycle moves no parameter "
    "(bounds_saturated), or until the evaluation cap (iteration_cap_reached)."
)

SearchStatus = Literal["converged", "not_converged", "failed"]
NotConvergedReason = Literal[
    "iteration_cap_reached", "target_not_bracketed", "bounds_saturated"
]


class CriticalitySearchInputError(ValueError):
    """Structured rejection of invalid search inputs (bounds, parameters, configuration)."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


class _EvaluationCapReached(Exception):
    pass


class _SearchCanceled(Exception):
    pass


@dataclass(frozen=True)
class SearchParameterSpec:
    """One searchable parameter with user bounds.

    name: enrichment | rod_position | drum_angle | core_size | boron_concentration
    lower_bound / upper_bound: user search bounds in the parameter unit.
    control_banks: banks moved by rod_position or drum_angle.
    core_size_mode: active_height_cm | clip_radius_cm | radial_scale (core_size only).
    boron_material_ids: host materials receiving soluble boron (default: design coolant material).
    """

    name: SearchParameterName
    lower_bound: float
    upper_bound: float
    control_banks: tuple[ControlBankSpec, ...] = ()
    core_size_mode: CoreSizeMode = "active_height_cm"
    boron_material_ids: tuple[str, ...] | None = None

    @property
    def key(self) -> str:
        if self.name == "core_size":
            return f"core_size:{self.core_size_mode}"
        return str(self.name)

    @property
    def unit(self) -> str:
        if self.name == "core_size":
            return CORE_SIZE_UNITS[self.core_size_mode]
        return PARAMETER_UNITS[self.name]


@dataclass(frozen=True)
class CriticalitySearchConfig:
    parameters: tuple[SearchParameterSpec, ...]
    target_k_eff: float = DEFAULT_TARGET_K_EFF
    max_evaluations: int = DEFAULT_MAX_EVALUATIONS
    base_control_banks: tuple[ControlBankSpec, ...] = ()
    boron_material_ids: tuple[str, ...] | None = None


@dataclass
class EvaluationRecord:
    evaluation_index: int
    run_id: str
    stage: int
    parameter_key: str
    parameter_values: dict[str, float]
    k_eff: float
    sigma_k: float
    tolerance: float
    abs_deviation: float
    within_tolerance: bool
    accuracy_tier: str
    verified: bool
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "evaluation_index": self.evaluation_index,
            "run_id": self.run_id,
            "stage": self.stage,
            "parameter_key": self.parameter_key,
            "parameter_values": dict(self.parameter_values),
            "k_eff": self.k_eff,
            "sigma_k": self.sigma_k,
            "tolerance": self.tolerance,
            "abs_deviation": self.abs_deviation,
            "within_tolerance": self.within_tolerance,
            "accuracy_tier": self.accuracy_tier,
            "verified": self.verified,
            "note": self.note,
        }


@dataclass
class CriticalitySearchResult:
    parent_job_id: str
    status: SearchStatus
    converged: bool
    payload: dict[str, Any]
    result_path: Path | None
    accuracy_tier_rollup: MultiRunAccuracyTier | None
    child_run_ids: tuple[str, ...]
    applied_design: dict[str, Any] | None = None
    applied_control_systems: tuple[Any, ...] | None = None


def convergence_tolerance(sigma_k: float) -> float:
    """Return max(0.001, 2 * sigma_k) as float64."""
    s = float(np.float64(sigma_k))
    if not math.isfinite(s) or s < 0.0:
        raise ValueError(f"sigma_k must be a finite non-negative number, got {sigma_k!r}")
    return float(max(np.float64(ABSOLUTE_TOLERANCE_FLOOR), np.float64(SIGMA_TOLERANCE_MULTIPLIER) * s))


def _finite(value: Any) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _subparts_list(design: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(design.get("hierarchy"), dict):
        return list(design["hierarchy"].get("sub_parts", []))
    return list(design.get("sub_parts", []))


def _default_boron_material_ids(design: dict[str, Any]) -> tuple[str, ...]:
    cfg = design.get("archetype_config", {})
    mid = cfg.get("coolant_material_id") if isinstance(cfg, dict) else None
    return (str(mid),) if isinstance(mid, str) and mid else ()


def boron_validity_range_ppm(
    material_ids: Sequence[str], catalog: dict[str, dict[str, Any]]
) -> tuple[float, float, str]:
    """Material validity range for soluble boron (ppm wt) across the host materials."""
    lo, hi = 0.0, BORON_PHYSICAL_MAX_PPM
    basis = "physical solute ceiling [0, 1e6) ppm wt"
    for mid in material_ids:
        rec = catalog.get(mid)
        if rec is None:
            raise CriticalitySearchInputError(
                "unknown_boron_material",
                f"Boron host material {mid!r} is not in the material catalog.",
                {"material_id": mid},
            )
        rng = rec.get("thermophysical_properties", {}).get("dissolved_boron_range_ppm")
        if rng is None and "." in mid:
            # The same substance catalogued under another role (e.g. coolant.h2o vs
            # moderator.h2o) carries the dissolved boron envelope.
            suffix = mid.split(".", 1)[1]
            for other_id, other in sorted(catalog.items()):
                if other_id != mid and other_id.split(".", 1)[-1] == suffix:
                    cand = other.get("thermophysical_properties", {}).get("dissolved_boron_range_ppm")
                    if isinstance(cand, dict):
                        rng = cand
                        break
        if isinstance(rng, dict) and isinstance(rng.get("value"), list) and len(rng["value"]) == 2:
            lo = max(lo, float(rng["value"][0]))
            hi = min(hi, float(rng["value"][1]))
            basis = f"{mid} dissolved_boron_range_ppm [{rng['value'][0]}, {rng['value'][1]}] ppm wt"
    return lo, hi, basis


def _core_size_validity(
    design: dict[str, Any], mode: str
) -> tuple[float, float, bool, bool, str]:
    """Return (valid_low, valid_high, low_inclusive, high_inclusive, basis) for a core size mode."""
    cfg = design.get("archetype_config", {})
    if mode == "active_height_cm":
        return 0.0, math.inf, False, False, "active core height must be positive and finite"
    if mode == "clip_radius_cm":
        clip = cfg.get("cylindrical_clip")
        if not isinstance(clip, dict):
            raise CriticalitySearchInputError(
                "core_size_mode_unsupported",
                "core_size clip_radius_cm requires archetype_config.cylindrical_clip in the design.",
                {"core_size_mode": mode},
            )
        high = math.inf
        basis = "cylindrical clip radius must be positive"
        from physics.geometry.radial.resolve import resolve_radial_stack

        stack = resolve_radial_stack(design)
        if stack is not None and stack.layers:
            high = min(float(layer.outer_radius_cm) for layer in stack.layers)
            basis = (
                "cylindrical clip radius must be positive and must not exceed the outer radius of "
                f"the innermost radial layer ({high} cm)"
            )
        return 0.0, high, False, True, basis
    if mode == "radial_scale":
        return 0.0, math.inf, False, False, "uniform radial scale must be positive and finite"
    raise CriticalitySearchInputError(
        "unknown_core_size_mode",
        f"Unknown core_size_mode {mode!r}; expected one of {list(CORE_SIZE_MODES)}.",
        {"core_size_mode": mode},
    )


def validate_search_parameters(
    design_snapshot: dict[str, Any],
    config: CriticalitySearchConfig,
    catalog: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """Validate parameters and clamp-check user bounds against geometry/material validity ranges."""
    params = tuple(config.parameters)
    if not params:
        raise CriticalitySearchInputError(
            "no_parameters", "At least one searchable parameter is required.", {}
        )
    if not _finite(config.target_k_eff) or float(config.target_k_eff) <= 0.0:
        raise CriticalitySearchInputError(
            "invalid_target",
            f"target_k_eff must be a positive finite number, got {config.target_k_eff!r}.",
            {"target_k_eff": config.target_k_eff},
        )
    if int(config.max_evaluations) < 2:
        raise CriticalitySearchInputError(
            "invalid_max_evaluations",
            f"max_evaluations must be at least 2 (both bounds), got {config.max_evaluations!r}.",
            {"max_evaluations": config.max_evaluations},
        )

    seen: set[str] = set()
    resolved: list[dict[str, Any]] = []
    for p in params:
        if p.name not in SEARCH_PARAMETERS:
            raise CriticalitySearchInputError(
                "unknown_parameter",
                f"Unknown search parameter {p.name!r}; expected one of {list(SEARCH_PARAMETERS)}.",
                {"parameter": p.name},
            )
        if p.key in seen:
            raise CriticalitySearchInputError(
                "duplicate_parameter",
                f"Search parameter {p.key!r} is listed more than once.",
                {"parameter": p.key},
            )
        seen.add(p.key)
        if not _finite(p.lower_bound) or not _finite(p.upper_bound):
            raise CriticalitySearchInputError(
                "non_finite_bounds",
                f"Bounds for {p.key!r} must be finite numbers.",
                {"lower_bound": p.lower_bound, "upper_bound": p.upper_bound},
            )
        lo, hi = float(p.lower_bound), float(p.upper_bound)
        if not lo < hi:
            raise CriticalitySearchInputError(
                "inverted_or_empty_bounds",
                f"Bounds for {p.key!r} must satisfy lower_bound < upper_bound, got [{lo}, {hi}].",
                {"parameter": p.key, "lower_bound": lo, "upper_bound": hi},
            )

        if p.name == "enrichment":
            v_lo, v_hi, lo_inc, hi_inc = (*ENRICHMENT_VALID_WT_PCT, False, True)
            basis = "fresh enriched uranium vector validity 0 < enrichment <= 99.0 wt% (wt% only)"
        elif p.name == "rod_position":
            v_lo, v_hi, lo_inc, hi_inc = (*ROD_POSITION_VALID, True, True)
            basis = "control insertion fraction in [0, 1]"
        elif p.name == "drum_angle":
            v_lo, v_hi, lo_inc, hi_inc = (*DRUM_ANGLE_VALID_DEG, True, True)
            basis = "rotating drum angle in [0, 180] deg"
        elif p.name == "boron_concentration":
            ids = p.boron_material_ids or config.boron_material_ids or _default_boron_material_ids(
                design_snapshot
            )
            if not ids:
                raise CriticalitySearchInputError(
                    "no_boron_host_material",
                    "boron_concentration search needs a host material (archetype_config."
                    "coolant_material_id or boron_material_ids).",
                    {},
                )
            v_lo, v_hi, basis = boron_validity_range_ppm(ids, catalog)
            lo_inc, hi_inc = True, True
        else:
            v_lo, v_hi, lo_inc, hi_inc, basis = _core_size_validity(design_snapshot, p.core_size_mode)

        low_ok = lo >= v_lo if lo_inc else lo > v_lo
        high_ok = hi <= v_hi if hi_inc else hi < v_hi
        if not (low_ok and high_ok):
            raise CriticalitySearchInputError(
                "bounds_outside_validity_range",
                f"Bounds [{lo}, {hi}] {p.unit} for {p.key!r} exceed the validity range: {basis}.",
                {
                    "parameter": p.key,
                    "lower_bound": lo,
                    "upper_bound": hi,
                    "valid_low": v_lo,
                    "valid_high": v_hi if math.isfinite(v_hi) else None,
                    "validity_basis": basis,
                },
            )

        if p.name in ("rod_position", "drum_angle"):
            if not p.control_banks:
                raise CriticalitySearchInputError(
                    "missing_control_banks",
                    f"{p.name} search requires at least one control bank.",
                    {"parameter": p.key},
                )
            for bank in p.control_banks:
                is_drum = bank.control_system.control_type == ControlType.ROTATING_DRUM
                if p.name == "drum_angle" and not is_drum:
                    raise CriticalitySearchInputError(
                        "drum_angle_requires_rotating_drum",
                        f"Bank {bank.bank_id!r} is not a rotating drum bank.",
                        {"bank_id": bank.bank_id},
                    )
                if p.name == "rod_position" and is_drum:
                    raise CriticalitySearchInputError(
                        "rod_position_rejects_rotating_drum",
                        f"Bank {bank.bank_id!r} is a rotating drum; search drum_angle instead.",
                        {"bank_id": bank.bank_id},
                    )
                if p.name == "drum_angle":
                    a0, a1 = float(bank.aro_drum_angle_deg), float(bank.ari_drum_angle_deg)
                    if not (min(a0, a1) <= lo and hi <= max(a0, a1)):
                        raise CriticalitySearchInputError(
                            "drum_angle_outside_bank_travel",
                            f"Drum angle bounds [{lo}, {hi}] deg exceed bank {bank.bank_id!r} "
                            f"travel [{min(a0, a1)}, {max(a0, a1)}] deg.",
                            {"bank_id": bank.bank_id},
                        )

        resolved.append(
            {
                "key": p.key,
                "name": p.name,
                "unit": p.unit,
                "lower_bound": lo,
                "upper_bound": hi,
                "valid_low": v_lo,
                "valid_high": v_hi if math.isfinite(v_hi) else None,
                "validity_basis": basis,
                **({"core_size_mode": p.core_size_mode} if p.name == "core_size" else {}),
            }
        )
    return resolved


def _set_enrichment(design: dict[str, Any], wt_pct: float) -> None:
    parts = (
        design["hierarchy"].get("sub_parts", [])
        if isinstance(design.get("hierarchy"), dict)
        else design.get("sub_parts", [])
    )
    touched = False
    for part in parts:
        if part.get("enrichment_wt_pct") is not None or (part.get("material_id") or "").startswith("fuel."):
            part["enrichment_wt_pct"] = float(wt_pct)
            touched = True
    for layer in design.get("axial_layers", []) or []:
        if layer.get("enrichment_wt_pct") is not None:
            layer["enrichment_wt_pct"] = float(wt_pct)
            touched = True
    if not touched:
        raise CriticalitySearchInputError(
            "no_fuel_enrichment_target",
            "enrichment search found no fuel sub-part or axial layer to set enrichment_wt_pct on.",
            {},
        )


def _scale_radial(design: dict[str, Any], scale: float) -> None:
    from physics.geometry.radial.resolve import (
        mutable_radial_layer_lists,
        sync_legacy_radial_stack_from_hierarchy,
    )

    cfg = design["archetype_config"]
    s = float(scale)
    for key in ("pitch_cm", "block_pitch_cm", "core_radius_cm"):
        if isinstance(cfg.get(key), int | float):
            cfg[key] = float(cfg[key]) * s
    clip = cfg.get("cylindrical_clip")
    if isinstance(clip, dict):
        clip["radius_cm"] = float(clip["radius_cm"]) * s
    stack = design.get("radial_stack")
    if isinstance(stack, dict) and stack.get("core_outer_radius_cm") is not None:
        stack["core_outer_radius_cm"] = float(stack["core_outer_radius_cm"]) * s
    seen: set[int] = set()
    for layers in mutable_radial_layer_lists(design):
        for layer in layers:
            marker = id(layer)
            if marker in seen:
                continue
            seen.add(marker)
            layer["inner_radius_cm"] = float(layer["inner_radius_cm"]) * s
            layer["outer_radius_cm"] = float(layer["outer_radius_cm"]) * s
    sync_legacy_radial_stack_from_hierarchy(design)


def _set_clip_radius(design: dict[str, Any], radius: float) -> None:
    cfg = design["archetype_config"]
    clip = cfg["cylindrical_clip"]
    old = float(clip["radius_cm"])
    clip["radius_cm"] = float(radius)
    from physics.geometry.radial.resolve import (
        mutable_radial_layer_lists,
        sync_legacy_radial_stack_from_hierarchy,
    )

    stack = design.get("radial_stack")
    if (
        isinstance(stack, dict)
        and stack.get("core_outer_radius_cm") is not None
        and abs(float(stack["core_outer_radius_cm"]) - old) <= 1e-9
    ):
        stack["core_outer_radius_cm"] = float(radius)
    seen: set[int] = set()
    for layers in mutable_radial_layer_lists(design):
        for layer in layers:
            marker = id(layer)
            if marker in seen:
                continue
            seen.add(marker)
            if abs(float(layer["inner_radius_cm"]) - old) <= 1e-9:
                layer["inner_radius_cm"] = float(radius)
    sync_legacy_radial_stack_from_hierarchy(design)


def _drum_fraction_for_angle(bank: ControlBankSpec, angle: float) -> float:
    a0, a1 = float(bank.aro_drum_angle_deg), float(bank.ari_drum_angle_deg)
    if a1 == a0:
        raise CriticalitySearchInputError(
            "drum_bank_zero_travel",
            f"Drum bank {bank.bank_id!r} has identical ARO and ARI angles.",
            {"bank_id": bank.bank_id},
        )
    frac = (float(angle) - a0) / (a1 - a0)
    return float(min(1.0, max(0.0, frac)))


def apply_search_point(
    design_snapshot: dict[str, Any],
    config: CriticalitySearchConfig,
    values: dict[str, float],
) -> tuple[dict[str, Any], EigenvalueRunConfig | None, tuple[Any, ...]]:
    """Build a derived design copy and control/boron overrides for one search point.

    The caller's design_snapshot is never mutated. Returns (design_copy, overrides, controls).
    """
    design = copy.deepcopy(design_snapshot)
    by_key = {p.key: p for p in config.parameters}

    if "enrichment" in values:
        _set_enrichment(design, values["enrichment"])

    radial_scale = float(values.get("core_size:radial_scale", 1.0))
    if "core_size:radial_scale" in values:
        _scale_radial(design, radial_scale)
    if "core_size:clip_radius_cm" in values:
        _set_clip_radius(design, values["core_size:clip_radius_cm"])

    height_scale = 1.0
    if "core_size:active_height_cm" in values:
        cfg = design["archetype_config"]
        old_h = float(cfg["height_cm"])
        new_h = float(values["core_size:active_height_cm"])
        height_scale = new_h / old_h
        cfg["height_cm"] = new_h

    searched_bank_ids: dict[str, tuple[ControlBankSpec, float]] = {}
    for key in ("rod_position", "drum_angle"):
        if key in values and key in by_key:
            for bank in by_key[key].control_banks:
                if key == "rod_position":
                    frac = float(values[key])
                else:
                    frac = _drum_fraction_for_angle(bank, float(values[key]))
                searched_bank_ids[bank.bank_id] = (bank, frac)

    controls: list[Any] = []
    emitted: set[str] = set()
    for bank in config.base_control_banks:
        if bank.bank_id in searched_bank_ids:
            b, frac = searched_bank_ids[bank.bank_id]
            sys_obj = set_control_system_insertion(b, frac)
        else:
            sys_obj = bank.control_system
        controls.append(sys_obj)
        emitted.add(bank.bank_id)
    for bid, (b, frac) in searched_bank_ids.items():
        if bid not in emitted:
            controls.append(set_control_system_insertion(b, frac))

    if height_scale != 1.0 or radial_scale != 1.0:
        scaled = []
        for sys_obj in controls:
            placements = tuple(
                replace(
                    pl,
                    x_cm=float(pl.x_cm) * radial_scale,
                    y_cm=float(pl.y_cm) * radial_scale,
                    z_bottom_cm=float(pl.z_bottom_cm) * height_scale,
                    z_top_cm=float(pl.z_top_cm) * height_scale,
                )
                for pl in sys_obj.placements
            )
            scaled.append(
                replace(
                    sys_obj,
                    placements=placements,
                    core_z_bottom_cm=float(sys_obj.core_z_bottom_cm) * height_scale,
                    core_z_top_cm=float(sys_obj.core_z_top_cm) * height_scale,
                )
            )
        controls = scaled

    boron_ppm: float | None = None
    boron_ids: tuple[str, ...] | None = None
    if "boron_concentration" in values:
        boron_ppm = float(values["boron_concentration"])
        spec = by_key["boron_concentration"]
        boron_ids = tuple(
            spec.boron_material_ids
            or config.boron_material_ids
            or _default_boron_material_ids(design_snapshot)
        )

    return design, (boron_ppm, boron_ids), tuple(controls)


def _illinois_next(
    a: float, fa: float, b: float, fb: float, side_a_count: int, side_b_count: int
) -> tuple[float, str]:
    """Safeguarded Illinois step; falls back to bisection when interpolation is unsafe."""
    mid = 0.5 * (a + b)
    if side_a_count >= 3 or side_b_count >= 3:
        # One bracket end has been retained three times in a row (typical for concave
        # k(x) curves): bisect to guarantee geometric bracket shrinkage.
        return mid, "bisection_fallback_stagnation"
    wa, wb = fa, fb
    if side_a_count >= 2:
        wb = 0.5 * fb
    if side_b_count >= 2:
        wa = 0.5 * fa
    denom = wb - wa
    if denom == 0.0 or not math.isfinite(denom):
        return mid, "bisection_fallback_degenerate"
    x = (a * wb - b * wa) / denom
    lo, hi = (a, b) if a < b else (b, a)
    width = hi - lo
    margin = 1.0e-3 * width
    if not math.isfinite(x) or x <= lo + margin or x >= hi - margin:
        return mid, "bisection_fallback_out_of_bracket"
    return float(x), "illinois"


@dataclass
class _Engine:
    design_snapshot: dict[str, Any]
    jobs_root: Path
    parent_job_id: str
    base_run_config: EigenvalueRunConfig
    config: CriticalitySearchConfig
    queue: SerialJobQueue
    manifest_path: Path
    materials_dir: Path
    child_executor: ChildRunExecutor | None
    skip_prerun_gate: bool
    cancel_event: threading.Event | None
    is_canceled: Callable[[], bool] | None
    target: float
    history: list[EvaluationRecord] = field(default_factory=list)
    summaries: list[dict[str, Any]] = field(default_factory=list)
    child_run_ids: list[str] = field(default_factory=list)
    cache: dict[tuple[tuple[str, float], ...], EvaluationRecord] = field(default_factory=dict)
    group_created: bool = False
    stage: int = 0

    def canceled(self) -> bool:
        if self.cancel_event is not None and self.cancel_event.is_set():
            return True
        return bool(self.is_canceled is not None and self.is_canceled())

    def evaluate(self, values: dict[str, float], parameter_key: str, note: str) -> EvaluationRecord:
        if self.canceled():
            raise _SearchCanceled()
        cache_key = tuple(sorted((k, float(v)) for k, v in values.items()))
        if cache_key in self.cache:
            return self.cache[cache_key]
        if len(self.child_run_ids) >= int(self.config.max_evaluations):
            raise _EvaluationCapReached()

        idx = len(self.child_run_ids) + 1
        run_id = f"{self.parent_job_id}__search_eval_{idx:03d}"
        design, (boron_ppm, boron_ids), controls = apply_search_point(
            self.design_snapshot, self.config, values
        )
        cfg = replace(
            self.base_run_config,
            control_systems=controls if controls else self.base_run_config.control_systems,
            soluble_boron_ppm=boron_ppm,
            soluble_boron_material_ids=boron_ids,
        )
        label = f"criticality search eval {idx}: " + ", ".join(
            f"{k}={v:.8g}" for k, v in sorted(values.items())
        )
        spec = QueuedRunSpec(
            run_id=run_id,
            design_snapshot=design,
            settings={
                "label": label,
                "preset": self.base_run_config.preset,
                "search_parameter_values": dict(values),
            },
            parent_job_id=self.parent_job_id,
            label=label,
            library_name=self.base_run_config.library_name,
        )
        if not self.group_created:
            self.queue.enqueue_multi_run(
                self.parent_job_id,
                "search",
                [spec],
                metadata={
                    "suite": "criticality_search",
                    "parameters": [p.key for p in self.config.parameters],
                    "target_k_eff": self.target,
                    "preset": self.base_run_config.preset,
                },
                skip_prerun_gate=self.skip_prerun_gate,
            )
            self.group_created = True
        else:
            self.queue.enqueue(spec, skip_prerun_gate=self.skip_prerun_gate)
            group = self.queue.get_group(self.parent_job_id)
            group.child_run_ids.append(run_id)
            self.queue._write_group_manifest(group)
        self.child_run_ids.append(run_id)

        holder: dict[str, Any] = {}

        def _exec(folder: JobFolder, qspec: QueuedRunSpec, _attempt: int) -> dict[str, Any]:
            if self.canceled():
                raise WorkerCancelSignal()
            if self.child_executor is not None:
                res, summary = self.child_executor(
                    qspec.design_snapshot, self.jobs_root, qspec.run_id, cfg, folder
                )
            else:
                res, summary = _default_child_run_executor(
                    qspec.design_snapshot,
                    self.jobs_root,
                    qspec.run_id,
                    cfg,
                    folder,
                    manifest_path=self.manifest_path,
                    materials_dir=self.materials_dir,
                )
            holder["summary"] = summary
            holder["status"] = res.status
            return summary

        record = self.queue.run_next(_exec)
        if record is None or record.state == "cancelled" or self.canceled():
            raise _SearchCanceled()
        if record.state != "completed":
            raise RuntimeError(
                f"Criticality search child run {run_id!r} failed: {record.failure_reason}"
            )
        summary = holder["summary"]
        k, s = _extract_k_and_sigma(summary)
        tol = convergence_tolerance(s)
        dev = abs(float(k) - self.target)
        verified_raw = summary.get("verified")
        verified = bool(verified_raw["value"]) if isinstance(verified_raw, dict) else bool(verified_raw)
        rec = EvaluationRecord(
            evaluation_index=idx,
            run_id=run_id,
            stage=self.stage,
            parameter_key=parameter_key,
            parameter_values=dict(values),
            k_eff=float(k),
            sigma_k=float(s),
            tolerance=tol,
            abs_deviation=dev,
            within_tolerance=bool(dev <= tol),
            accuracy_tier=str(summary["accuracy_tier"]),
            verified=verified,
            note=note,
        )
        self.history.append(rec)
        self.summaries.append(summary)
        self.cache[cache_key] = rec
        if self.canceled():
            raise _SearchCanceled()
        return rec


@dataclass
class _LineOutcome:
    status: Literal["converged", "saturated", "not_bracketed"]
    best: EvaluationRecord
    value: float


def _search_line(
    engine: _Engine,
    current: dict[str, float],
    spec: SearchParameterSpec,
) -> _LineOutcome:
    """Safeguarded 1D search on one parameter with the others held at current values."""
    key = spec.key
    lo, hi = float(spec.lower_bound), float(spec.upper_bound)

    def at(x: float, note: str) -> EvaluationRecord:
        vals = dict(current)
        vals[key] = float(x)
        return engine.evaluate(vals, key, note)

    r_lo = at(lo, "bound_low")
    if r_lo.within_tolerance:
        return _LineOutcome("converged", r_lo, lo)
    r_hi = at(hi, "bound_high")
    if r_hi.within_tolerance:
        return _LineOutcome("converged", r_hi, hi)

    f_lo = r_lo.k_eff - engine.target
    f_hi = r_hi.k_eff - engine.target
    best = min((r_lo, r_hi), key=lambda r: r.abs_deviation)
    if f_lo * f_hi > 0.0:
        return _LineOutcome("not_bracketed", best, best.parameter_values[key])

    a, fa = lo, f_lo
    b, fb = hi, f_hi
    side_a = 0
    side_b = 0
    while True:
        x, method = _illinois_next(a, fa, b, fb, side_a, side_b)
        rx = at(x, method)
        if rx.within_tolerance:
            return _LineOutcome("converged", rx, x)
        fx = rx.k_eff - engine.target
        if rx.abs_deviation < best.abs_deviation:
            best = rx
        if fx * fa < 0.0:
            b, fb = a, fa
            a, fa = x, fx
            side_b = 0
            side_a += 1
        else:
            a, fa = x, fx
            side_a = 0
            side_b += 1
        # Bracket collapsed below numerical resolution without meeting tolerance: the
        # Monte Carlo noise dominates; keep bisecting until the evaluation cap stops it.
        if abs(b - a) <= 1.0e-12 * max(1.0, abs(a), abs(b)):
            side_a = side_b = 0


def validate_criticality_search_result_schema(payload: dict[str, Any]) -> None:
    """Validate a criticality search payload against docs/schemas/criticality_search_result.schema.json."""
    schema = json.loads(CRITICALITY_SEARCH_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = "; ".join(f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in errors[:5])
        raise ValueError(f"criticality_search_result.json failed schema validation: {msgs}")


def run_criticality_search(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    search_config: CriticalitySearchConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
    cancel_event: threading.Event | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> CriticalitySearchResult:
    """Run a criticality search through SerialJobQueue and write criticality_search_result.json.

    The caller's design_snapshot is never mutated. On convergence the derived design with the
    converged values applied is returned as applied_design (and applied_control_systems).
    """
    jobs_root = Path(jobs_root)
    catalog = load_all_materials(materials_dir)
    resolved = validate_search_parameters(design_snapshot, search_config, catalog)
    target = float(np.float64(search_config.target_k_eff))
    params = tuple(search_config.parameters)
    combined = len(params) > 1

    active_queue = queue if queue is not None else SerialJobQueue(jobs_root)
    engine = _Engine(
        design_snapshot=design_snapshot,
        jobs_root=jobs_root,
        parent_job_id=parent_job_id,
        base_run_config=base_run_config,
        config=search_config,
        queue=active_queue,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        child_executor=child_executor,
        skip_prerun_gate=skip_prerun_gate,
        cancel_event=cancel_event,
        is_canceled=is_canceled,
        target=target,
    )

    current: dict[str, float] = {p.key: float(p.lower_bound) for p in params}
    status: SearchStatus = "not_converged"
    reason: str | None = None
    converged_rec: EvaluationRecord | None = None
    saturated_keys: list[str] = []

    try:
        if not combined:
            engine.stage = 1
            outcome = _search_line(engine, current, params[0])
            if outcome.status == "converged":
                status, converged_rec = "converged", outcome.best
            else:
                reason = "target_not_bracketed"
        else:
            cycle = 0
            while True:
                cycle += 1
                moved = False
                for spec in params:
                    engine.stage = cycle
                    before = current[spec.key]
                    outcome = _search_line(engine, current, spec)
                    if outcome.status == "converged":
                        status, converged_rec = "converged", outcome.best
                        current[spec.key] = outcome.value
                        break
                    new_val = float(outcome.best.parameter_values[spec.key])
                    if outcome.status == "not_bracketed" and spec.key not in saturated_keys:
                        saturated_keys.append(spec.key)
                    current[spec.key] = new_val
                    if new_val != before:
                        moved = True
                if status == "converged":
                    break
                if not moved:
                    reason = "bounds_saturated"
                    break
    except _EvaluationCapReached:
        status, reason = "not_converged", "iteration_cap_reached"
    except _SearchCanceled:
        for rid in active_queue.pending_run_ids():
            active_queue.cancel(rid)
        payload = {
            "schema_version": "1.0.0",
            "parent_job_id": parent_job_id,
            "created_utc": utc_now_iso(),
            "status": "failed",
            "converged": False,
            "canceled": True,
            "reason": "canceled_by_user",
            "target_k_eff": target,
            "search_parameters": resolved,
            "completed_evaluations": len(engine.history),
            "iteration_history": [h.to_dict() for h in engine.history],
            "stale_value_written": False,
            "design_mutated": False,
        }
        if engine.summaries:
            roll = aggregate_multi_run_accuracy_tier(engine.summaries)
            payload["accuracy_tier"] = roll.accuracy_tier
            payload["child_accuracy_tiers"] = [c.to_dict() for c in roll.child_accuracy_tiers]
        else:
            roll = None
        parent_dir = jobs_root / parent_job_id
        pass_path: Path | None = None
        if engine.group_created:
            parent_dir.mkdir(parents=True, exist_ok=True)
            pass_path = parent_dir / "criticality_search_pass_record.json"
            pass_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return CriticalitySearchResult(
            parent_job_id=parent_job_id,
            status="failed",
            converged=False,
            payload=payload,
            result_path=pass_path,
            accuracy_tier_rollup=roll,
            child_run_ids=tuple(engine.child_run_ids),
            applied_design=None,
            applied_control_systems=None,
        )

    if not engine.summaries:
        raise RuntimeError("Criticality search executed no evaluations.")
    rollup = aggregate_multi_run_accuracy_tier(engine.summaries)
    best = converged_rec if converged_rec is not None else min(
        engine.history, key=lambda r: r.abs_deviation
    )

    payload = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "preset": base_run_config.preset,
        "status": status,
        "converged": status == "converged",
        "canceled": False,
        "reason": reason,
        "target_k_eff": target,
        "tolerance_formula": TOLERANCE_FORMULA_TEXT,
        "search_method": COMBINED_SEARCH_METHOD_TEXT if combined else SINGLE_SEARCH_METHOD_TEXT,
        "combined_search": combined,
        "max_evaluations": int(search_config.max_evaluations),
        "evaluations_used": len(engine.child_run_ids),
        "search_parameters": resolved,
        "saturated_parameters": saturated_keys,
        "best_achieved": {
            "run_id": best.run_id,
            "parameter_values": dict(best.parameter_values),
            "k_eff": best.k_eff,
            "sigma_k": best.sigma_k,
            "tolerance": best.tolerance,
            "abs_deviation": best.abs_deviation,
        },
        "iteration_history": [h.to_dict() for h in engine.history],
        "accuracy_tier": rollup.accuracy_tier,
        "all_verified": rollup.all_verified,
        "accuracy_tier_reason": rollup.reason,
        "child_accuracy_tiers": [c.to_dict() for c in rollup.child_accuracy_tiers],
        "child_run_ids": list(engine.child_run_ids),
        "execution_order": [r for r in active_queue.execution_order if r in set(engine.child_run_ids)],
        "enrichment_basis": "wt%",
    }
    applied_design = None
    applied_controls = None
    if status == "converged":
        payload["converged_values"] = dict(best.parameter_values)
        payload["converged_k_eff"] = best.k_eff
        payload["converged_sigma_k"] = best.sigma_k
        payload["converged_tolerance"] = best.tolerance
        applied_design, _, applied_controls = apply_search_point(
            design_snapshot, search_config, best.parameter_values
        )

    validate_criticality_search_result_schema(payload)
    parent_dir = jobs_root / parent_job_id
    parent_dir.mkdir(parents=True, exist_ok=True)
    result_path = parent_dir / "criticality_search_result.json"
    result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return CriticalitySearchResult(
        parent_job_id=parent_job_id,
        status=status,
        converged=status == "converged",
        payload=payload,
        result_path=result_path,
        accuracy_tier_rollup=rollup,
        child_run_ids=tuple(engine.child_run_ids),
        applied_design=applied_design,
        applied_control_systems=applied_controls,
    )
