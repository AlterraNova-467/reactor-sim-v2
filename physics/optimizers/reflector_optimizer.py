"""Reflector sizing optimizer (M3-T18).

Evaluates radial reflector thickness from 0.0 cm (bare / voided reflector) upward with live
OpenMC runs on the actual core through SerialJobQueue. The effective optimum is detected from
the live k-effective(thickness) curve: the smallest evaluated thickness whose accumulated
reflector worth reaches knee_worth_fraction of the asymptotic reflector worth, where the
asymptotic worth is confirmed once the marginal reflector worth per cm is statistically
indistinguishable from zero. The evaluated and reported range is capped at
2.0 * effective_optimum_cm. No material-specific thicknesses or precomputed tables are used.
"""

from __future__ import annotations

import copy
import itertools
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.coefficients import ChildRunExecutor
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.optimizers.evaluation import (
    SCHEMAS_DIR,
    SIGMA_SIGNIFICANCE_MULTIPLIER,
    EvaluationCanceled,
    LiveEvaluationEngine,
    OptimizerInputError,
    RunOverrides,
    canceled_payload,
    combined_sigma,
    f64,
    require_finite,
    rollup_fields,
    validate_payload_schema,
    write_canceled_record,
)
from physics.optimizers.parameters import (
    reflector_layers,
    reflector_thickness_cm,
    set_reflector_thickness,
)
from physics.worker.events import utc_now_iso
from physics.worker.queue import SerialJobQueue

REFLECTOR_SCHEMA_PATH = SCHEMAS_DIR / "reflector_optimizer_result.schema.json"
DEFAULT_KNEE_WORTH_FRACTION = 0.95
CAP_MULTIPLIER = 2.0
DEFAULT_STEP_DIVISIONS = 4
DEFAULT_MAX_EVALUATIONS = 40

REFLECTOR_METHOD_TEXT = (
    "Thickness starts at 0.0 cm (reflector layer voided, bare core) and increases by "
    "thickness_step_cm. Reflector worth W(t) = k(t) - k(0). The asymptotic worth is declared "
    "once two consecutive marginal worth increments dk are statistically indistinguishable from "
    "zero, i.e. dk <= 2 * sqrt(sigma_i^2 + sigma_(i-1)^2) for both increments; the asymptotic "
    "worth is W at the last evaluated thickness with 1-sigma uncertainty sqrt(sigma_last^2 + "
    "sigma_0^2). The effective optimum (most effective knee) is the smallest evaluated thickness "
    "with W(t) >= knee_worth_fraction * W_asymptotic. Evaluation continues until the thickness "
    "reaches cap = 2.0 * effective_optimum_cm, evaluating the cap thickness exactly."
)


@dataclass(frozen=True)
class ReflectorOptimizerConfig:
    thickness_step_cm: float | None = None
    knee_worth_fraction: float = DEFAULT_KNEE_WORTH_FRACTION
    max_evaluations: int = DEFAULT_MAX_EVALUATIONS
    layer_ids: tuple[str, ...] = ()
    max_thickness_cm: float | None = None


@dataclass
class ReflectorOptimizerResult:
    parent_job_id: str
    status: str
    payload: dict[str, Any]
    result_path: Path | None
    child_run_ids: tuple[str, ...]
    optimized_design: dict[str, Any] | None = None
    optimized_thickness_cm: float | None = None


def validate_reflector_optimizer_result_schema(payload: dict[str, Any]) -> None:
    validate_payload_schema(payload, REFLECTOR_SCHEMA_PATH, "reflector_optimizer_result.json")


def _point(ev: Any, t: float, voided: bool, k0: float | None, s0: float | None) -> dict[str, Any]:
    d = ev.base_dict()
    d["thickness_cm"] = f64(t)
    d["reflector_voided"] = bool(voided)
    if k0 is None:
        d["reflector_worth_dk"] = 0.0
        d["reflector_worth_sigma"] = 0.0
    else:
        d["reflector_worth_dk"] = f64(ev.k_eff - k0)
        d["reflector_worth_sigma"] = f64(combined_sigma(ev.sigma_k, s0))
    return d


def _insignificant(dk: float, sigma: float) -> bool:
    return dk <= SIGMA_SIGNIFICANCE_MULTIPLIER * sigma


def detect_reflector_markers(
    points: list[dict[str, Any]], knee_worth_fraction: float
) -> dict[str, Any] | None:
    """Return markers when the asymptotic worth is confirmed from the live curve, else None."""
    if len(points) < 4:
        return None
    incs = []
    for a, b in itertools.pairwise(points):
        dt = b["thickness_cm"] - a["thickness_cm"]
        dk = b["k_eff"] - a["k_eff"]
        sig = combined_sigma(a["sigma_k"], b["sigma_k"])
        incs.append(
            {
                "from_cm": a["thickness_cm"],
                "to_cm": b["thickness_cm"],
                "dk": f64(dk),
                "dk_per_cm": f64(dk / dt) if dt > 0 else 0.0,
                "combined_sigma": f64(sig),
                "statistically_significant": not _insignificant(dk, sig),
            }
        )
    plateau_start = None
    for i in range(len(incs) - 1):
        if not incs[i]["statistically_significant"] and not incs[i + 1]["statistically_significant"]:
            plateau_start = i
            break
    if plateau_start is None:
        return None
    # Require that some earlier increment was significant, otherwise the reflector has no worth.
    if not any(inc["statistically_significant"] and inc["dk"] > 0 for inc in incs[: plateau_start + 1]):
        return {"no_reflector_worth": True, "increments": incs}
    last = points[-1]
    w_asym = last["reflector_worth_dk"]
    w_asym_sigma = last["reflector_worth_sigma"]
    target = knee_worth_fraction * w_asym
    knee = None
    for p in points[1:]:
        if p["reflector_worth_dk"] >= target:
            knee = p
            break
    if knee is None:
        knee = last
    marginal_knee = None
    for inc in incs:
        if not inc["statistically_significant"]:
            marginal_knee = inc["from_cm"]
            break
    return {
        "increments": incs,
        "asymptotic_worth_dk": f64(w_asym),
        "asymptotic_worth_sigma": f64(w_asym_sigma),
        "worth_threshold_dk": f64(target),
        "effective_optimum_cm": f64(knee["thickness_cm"]),
        "effective_optimum_worth_dk": f64(knee["reflector_worth_dk"]),
        "most_effective_knee_cm": f64(knee["thickness_cm"]),
        "marginal_worth_knee_cm": None if marginal_knee is None else f64(marginal_knee),
    }


def run_reflector_sizing_optimizer(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    config: ReflectorOptimizerConfig | None = None,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
    cancel_event: threading.Event | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> ReflectorOptimizerResult:
    cfg = config or ReflectorOptimizerConfig()
    frac = require_finite("knee_worth_fraction", cfg.knee_worth_fraction)
    if not (0.0 < frac < 1.0):
        raise OptimizerInputError(
            "invalid_knee_worth_fraction", f"knee_worth_fraction must be in (0, 1), got {frac}.", {}
        )
    layer_ids = tuple(cfg.layer_ids)
    layers = reflector_layers(design_snapshot, layer_ids)
    design_thickness = reflector_thickness_cm(design_snapshot, layer_ids)
    if cfg.thickness_step_cm is None:
        # Geometry-derived step: a quarter of the design reflector thickness (no material table).
        step = design_thickness / DEFAULT_STEP_DIVISIONS
    else:
        step = require_finite("thickness_step_cm", cfg.thickness_step_cm)
    if not step > 0.0:
        raise OptimizerInputError(
            "invalid_thickness_step", f"thickness_step_cm must be > 0, got {step}.", {}
        )
    hard_max = None if cfg.max_thickness_cm is None else require_finite(
        "max_thickness_cm", cfg.max_thickness_cm
    )

    engine = LiveEvaluationEngine(
        design_snapshot,
        jobs_root,
        parent_job_id,
        base_run_config,
        suite="reflector_sizing_optimizer",
        run_tag="reflector_point",
        queue=queue,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        child_executor=child_executor,
        skip_prerun_gate=skip_prerun_gate,
        cancel_event=cancel_event,
        is_canceled=is_canceled,
        group_metadata={"reflector_layer_ids": [layer["layer_id"] for layer in layers]},
    )

    points: list[dict[str, Any]] = []
    designs: dict[float, dict[str, Any]] = {}

    def evaluate_thickness(t: float) -> None:
        design = copy.deepcopy(design_snapshot)
        void_ids = set_reflector_thickness(design, t, layer_ids)
        overrides: dict[str, Any] = {}
        if void_ids:
            overrides["void_radial_layer_ids"] = void_ids
        ev = engine.evaluate(RunOverrides(design, overrides), f"reflector_thickness_cm={t:.8g}")
        k0 = points[0]["k_eff"] if points else None
        s0 = points[0]["sigma_k"] if points else None
        points.append(_point(ev, t, bool(void_ids), k0, s0))
        designs[f64(t)] = design

    markers: dict[str, Any] | None = None
    stop_reason = "max_evaluations_reached"
    try:
        evaluate_thickness(0.0)
        t = step
        while len(points) < int(cfg.max_evaluations):
            if hard_max is not None and t > hard_max + 1e-12:
                stop_reason = "max_thickness_reached_before_asymptote"
                break
            evaluate_thickness(t)
            markers = detect_reflector_markers(points, frac)
            if markers is not None and markers.get("no_reflector_worth"):
                stop_reason = "no_positive_reflector_worth"
                break
            if markers is not None:
                cap = CAP_MULTIPLIER * markers["effective_optimum_cm"]
                last_t = points[-1]["thickness_cm"]
                if last_t >= cap - 1e-12:
                    stop_reason = "cap_reached"
                    break
                nxt = last_t + step
                if nxt > cap:
                    evaluate_thickness(cap)
                    stop_reason = "cap_reached"
                    break
                t = nxt
                continue
            t = points[-1]["thickness_cm"] + step
    except EvaluationCanceled:
        payload = canceled_payload(engine, suite="reflector_sizing_optimizer")
        path = write_canceled_record(engine, payload, "reflector_optimizer_pass_record.json")
        return ReflectorOptimizerResult(
            parent_job_id, "failed", payload, path, tuple(engine.child_run_ids)
        )

    roll = engine.rollup()
    assert roll is not None
    base = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "suite": "reflector_sizing_optimizer",
        "preset": base_run_config.preset,
        "canceled": False,
        "reflector_layer_ids": [str(layer["layer_id"]) for layer in layers],
        "reflector_material_ids": [layer.get("material_id") for layer in layers],
        "design_reflector_thickness_cm": f64(design_thickness),
        "thickness_step_cm": f64(step),
        "knee_worth_fraction": f64(frac),
        "cap_multiplier": CAP_MULTIPLIER,
        "method": REFLECTOR_METHOD_TEXT,
        "points": points,
        "stop_reason": stop_reason,
        "targets_source": "live_openmc_runs_on_actual_core",
        "precomputed_tables_used": False,
        **rollup_fields(roll),
        "child_run_ids": list(engine.child_run_ids),
        "execution_order": engine.execution_order(),
        "design_mutated": not engine.caller_design_unchanged(),
    }
    optimized_design = None
    optimized_t = None
    if markers is not None and not markers.get("no_reflector_worth") and stop_reason == "cap_reached":
        opt = markers["effective_optimum_cm"]
        cap = CAP_MULTIPLIER * opt
        base.update(
            {
                "status": "completed",
                "markers": {
                    "zero_thickness_cm": 0.0,
                    "most_effective_knee_cm": markers["most_effective_knee_cm"],
                    "marginal_worth_knee_cm": markers["marginal_worth_knee_cm"],
                    "effective_optimum_cm": opt,
                    "cap_thickness_cm": f64(cap),
                    "asymptotic_worth_dk": markers["asymptotic_worth_dk"],
                    "asymptotic_worth_sigma": markers["asymptotic_worth_sigma"],
                    "effective_optimum_worth_dk": markers["effective_optimum_worth_dk"],
                    "bare_k_eff": points[0]["k_eff"],
                    "bare_sigma_k": points[0]["sigma_k"],
                },
                "marginal_increments": markers["increments"],
                "evaluated_thickness_max_cm": f64(max(p["thickness_cm"] for p in points)),
                "optimized_thickness_cm": opt,
            }
        )
        optimized_t = f64(opt)
        optimized_design = copy.deepcopy(designs[f64(opt)])
        status = "completed"
    else:
        base.update(
            {
                "status": "not_converged",
                "reason": stop_reason
                if stop_reason != "max_evaluations_reached" or markers is None
                else "asymptote_not_reached",
                "markers": None,
            }
        )
        if markers is not None and markers.get("no_reflector_worth"):
            base["reason"] = "no_positive_reflector_worth"
        status = "not_converged"
    validate_reflector_optimizer_result_schema(base)
    parent = engine.parent_dir()
    parent.mkdir(parents=True, exist_ok=True)
    path = parent / "reflector_optimizer_result.json"
    path.write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8")
    return ReflectorOptimizerResult(
        parent_job_id,
        status,
        base,
        path,
        tuple(engine.child_run_ids),
        optimized_design=optimized_design,
        optimized_thickness_cm=optimized_t,
    )


__all__ = [
    "ReflectorOptimizerConfig",
    "ReflectorOptimizerResult",
    "detect_reflector_markers",
    "run_reflector_sizing_optimizer",
    "validate_reflector_optimizer_result_schema",
]