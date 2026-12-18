"""Control curve sweeps from ARO to ARI, worth curves, k-range bar, and N-1 shutdown margin (M3-T16).

Implements:
1. Control curve sweeps: every control bank (individual rods, rod clusters, rotating drums,
   cruciform blades, combinations) is stepped from ARO (insertion_fraction 0.0, drum angle
   aro_drum_angle_deg) to ARI (insertion_fraction 1.0, drum angle ari_drum_angle_deg) as one
   ganged sweep, plus optional per-bank sweeps with all other banks held at ARO. Every child run
   executes through the serial job queue (M3-T06, job_kind "sweep") and honors the explicit
   InsertionDirection (top_entry, bottom_entry) or rotating_drum motion through the M3-T15 helper
   set_control_system_insertion.
2. Nominal metrics: the design's reference control state (nominal_control_state: per-bank
   reference_state and the placement positions exactly as designed) is preserved and recorded
   separately from the ARO / ARI sweep endpoints, with its own k_eff run.
3. Worth curves: integral worth of each step relative to the ARO reference and differential worth
   between consecutive steps, in dk/k and pcm, with 1-sigma uncertainties propagated in float64.
4. k_range_bar: k_eff_aro (+/- sigma) to k_eff_ari (+/- sigma), span delta_k, dk/k and pcm, and
   whether k = 1.0 lies inside [min(k_ari, k_aro), max(k_ari, k_aro)].
5. N-1 shutdown margin: identical candidate planning, ARI states (set_control_system_insertion
   with stuck_placement_index), highest-k_eff selection, and metric helper
   (compute_shutdown_margin_metrics) as M3-T15, giving exact parity.
6. Plot data export: export_worth_curve_plot_data plus export_worth_curve_svg and
   export_worth_curve_png (matplotlib Agg backend).
7. Explicit accuracy_tier and child_accuracy_tiers via aggregate_multi_run_accuracy_tier (M3-T14),
   validated against docs/schemas/control_sweep_result.schema.json.
"""

from __future__ import annotations

import itertools
import json
import math
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import jsonschema
import numpy as np

from physics.geometry.control import ControlSystem, ControlType, ReferenceControlState
from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.accuracy_tier import (
    MultiRunAccuracyTier,
    aggregate_multi_run_accuracy_tier,
)
from physics.neutronics.coefficients import (
    DEFAULT_SIGNIFICANCE_SIGMA,
    ChildRunExecutor,
    ControlBankSpec,
    _default_child_run_executor,
    _extract_k_and_sigma,
    compute_paired_reactivity,
    compute_shutdown_margin_metrics,
    set_control_system_insertion,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig
from physics.worker.events import utc_now_iso
from physics.worker.job_folder import JobFolder
from physics.worker.queue import QueuedRunSpec, SerialJobQueue

SWEEPABLE_CONTROL_TYPES: frozenset[ControlType] = frozenset(
    {
        ControlType.INDIVIDUAL_RODS,
        ControlType.ROD_CLUSTER,
        ControlType.ROTATING_DRUM,
        ControlType.CRUCIFORM_BLADE,
        ControlType.COMBINATION,
    }
)

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"
CONTROL_SWEEP_SCHEMA_PATH = SCHEMAS_DIR / "control_sweep_result.schema.json"

INTEGRAL_WORTH_FORMULA_TEXT = (
    "integral_worth_dk_over_k(x) = (k(x) - k_ARO) / k_ARO; "
    "sigma = sqrt((sigma_k(x) / k_ARO)^2 + (k(x) * sigma_ARO / k_ARO^2)^2); "
    "integral_worth_delta_rho(x) = 1 / k_ARO - 1 / k(x); "
    "sigma = sqrt((sigma_ARO / k_ARO^2)^2 + (sigma_k(x) / k(x)^2)^2); pcm = delta_rho * 1e5"
)

DIFFERENTIAL_WORTH_FORMULA_TEXT = (
    "differential_worth_dk_over_k_per_unit(x_i) = ((k(x_i) - k(x_i-1)) / k_ARO) / (x_i - x_i-1); "
    "sigma = sqrt((sigma_i / k_ARO)^2 + (sigma_i-1 / k_ARO)^2 + ((k(x_i) - k(x_i-1)) * sigma_ARO / k_ARO^2)^2) "
    "/ |x_i - x_i-1| (shared ARO reference covariance included); "
    "differential_worth_delta_rho_per_unit(x_i) = (1 / k(x_i-1) - 1 / k(x_i)) / (x_i - x_i-1); "
    "sigma = sqrt((sigma_i-1 / k(x_i-1)^2)^2 + (sigma_i / k(x_i)^2)^2) / |x_i - x_i-1|; pcm = delta_rho * 1e5"
)

K_RANGE_BAR_FORMULA_TEXT = (
    "span_delta_k = k_ARO - k_ARI; sigma_span_delta_k = sqrt(sigma_ARO^2 + sigma_ARI^2); "
    "span_dk_over_k = (k_ARO - k_ARI) / k_ARO; "
    "span_delta_rho = 1 / k_ARI - 1 / k_ARO; pcm = delta_rho * 1e5; "
    "criticality_bracketed = min(k_ARI, k_ARO) <= 1.0 <= max(k_ARI, k_ARO)"
)

SweepScope = Literal["ganged", "per_bank"]


def generate_sweep_positions(
    n_steps: int | None = None,
    positions: tuple[float, ...] | list[float] | None = None,
) -> tuple[float, ...]:
    """Return strictly increasing insertion fractions from ARO (0.0) to ARI (1.0).

    Exactly one of n_steps (number of equally spaced points including both endpoints, >= 2) or
    positions (explicit fractions) must be given. Explicit positions must start at 0.0 and end at 1.0.
    """
    if (n_steps is None) == (positions is None):
        raise ValueError("Specify exactly one of n_steps or positions for the control sweep.")
    if positions is not None:
        vals = tuple(float(np.float64(p)) for p in positions)
        if len(vals) < 2:
            raise ValueError("positions must contain at least the ARO (0.0) and ARI (1.0) endpoints.")
        if vals[0] != 0.0 or vals[-1] != 1.0:
            raise ValueError(f"positions must start at ARO 0.0 and end at ARI 1.0, got {vals!r}")
        for a, b in itertools.pairwise(vals):
            if not (math.isfinite(a) and math.isfinite(b)) or not (a < b):
                raise ValueError(f"positions must be finite and strictly increasing, got {vals!r}")
        return vals
    assert n_steps is not None
    n = int(n_steps)
    if n < 2:
        raise ValueError(f"n_steps must be >= 2 (ARO and ARI endpoints), got {n_steps!r}")
    return tuple(float(np.float64(i) / np.float64(n - 1)) for i in range(n))


def drum_angle_for_fraction(bank: ControlBankSpec, insertion_fraction: float) -> float:
    """Linear drum angle (deg) for an insertion fraction, using the bank's ARO/ARI drum angles."""
    frac = np.float64(insertion_fraction)
    aro = np.float64(bank.aro_drum_angle_deg)
    ari = np.float64(bank.ari_drum_angle_deg)
    return float((aro + frac * (ari - aro)) % np.float64(360.0))


def _bank_position_axis(bank: ControlBankSpec) -> tuple[Literal["insertion_fraction", "drum_angle_deg"], str]:
    if bank.control_system.control_type == ControlType.ROTATING_DRUM:
        return "drum_angle_deg", "deg"
    return "insertion_fraction", "fraction_inserted"


def _bank_axis_value(bank: ControlBankSpec, insertion_fraction: float) -> float:
    if bank.control_system.control_type == ControlType.ROTATING_DRUM:
        return drum_angle_for_fraction(bank, insertion_fraction)
    return float(insertion_fraction)


def _validate_banks(banks: tuple[ControlBankSpec, ...]) -> None:
    if not banks:
        raise ValueError("Control sweep requires at least one control bank.")
    ids = [b.bank_id for b in banks]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Control bank ids must be unique, got {ids!r}")
    for b in banks:
        ctype = b.control_system.control_type
        if ctype not in SWEEPABLE_CONTROL_TYPES:
            raise ValueError(
                f"Control bank {b.bank_id!r} has control_type {ctype.value!r}, which is not a movable "
                "control system (rods, clusters, drums, cruciform blades, combinations)."
            )
        if not b.control_system.placements:
            raise ValueError(f"Control bank {b.bank_id!r} has no control element placements.")
        if ctype == ControlType.ROTATING_DRUM:
            for p in b.control_system.placements:
                if p.absorber_arc_deg is None:
                    raise ValueError(
                        f"Rotating drum bank {b.bank_id!r} placement {p.component_id!r} requires absorber_arc_deg."
                    )
            if float(b.aro_drum_angle_deg) == float(b.ari_drum_angle_deg):
                raise ValueError(f"Rotating drum bank {b.bank_id!r} has identical ARO and ARI drum angles.")


def capture_nominal_control_state(banks: tuple[ControlBankSpec, ...]) -> dict[str, Any]:
    """Record the design's reference control state and as-designed placement positions per bank."""
    out_banks: list[dict[str, Any]] = []
    for b in banks:
        sys_obj = b.control_system
        placements: list[dict[str, Any]] = []
        for idx, p in enumerate(sys_obj.placements):
            entry: dict[str, Any] = {
                "placement_index": idx,
                "component_id": p.component_id,
                "insertion_fraction": float(p.insertion_fraction),
            }
            if p.drum_angle_deg is not None:
                entry["drum_angle_deg"] = float(p.drum_angle_deg)
            placements.append(entry)
        out_banks.append(
            {
                "bank_id": b.bank_id,
                "control_type": sys_obj.control_type.value,
                "insertion_direction": b.direction_label,
                "reference_state": sys_obj.reference_state.value,
                "placements": placements,
            }
        )
    return {"banks": out_banks}


@dataclass(frozen=True)
class ControlSweepConfig:
    """Sweep discretization, per-bank sweep flag, and optional N-1 shutdown margin."""

    n_steps: int | None = None
    positions: tuple[float, ...] | None = None
    include_per_bank_sweeps: bool = True
    include_shutdown_margin: bool = True
    shutdown_margin_candidates: tuple[tuple[str, int], ...] | None = None
    significance_sigma_threshold: float = DEFAULT_SIGNIFICANCE_SIGMA

    def __post_init__(self) -> None:
        generate_sweep_positions(self.n_steps, self.positions)
        if not math.isfinite(float(self.significance_sigma_threshold)) or float(self.significance_sigma_threshold) <= 0.0:
            raise ValueError(
                f"significance_sigma_threshold must be > 0, got {self.significance_sigma_threshold!r}"
            )

    @property
    def sweep_positions(self) -> tuple[float, ...]:
        return generate_sweep_positions(self.n_steps, self.positions)


def _integral_worth(
    *,
    curve_id: str,
    aro_run_id: str,
    step_run_id: str,
    k_aro: float,
    s_aro: float,
    k_step: float,
    s_step: float,
    insertion_fraction: float,
    thresh: float,
) -> dict[str, Any]:
    paired = compute_paired_reactivity(
        coefficient=f"control_integral_worth:{curve_id}",
        ref_run_id=aro_run_id,
        pert_run_id=step_run_id,
        k_ref=k_aro,
        sigma_ref=s_aro,
        k_pert=k_step,
        sigma_pert=s_step,
        unit="dk/k",
        perturbation_description=f"ARO reference vs control sweep step insertion_fraction={insertion_fraction:.6g}",
        significance_sigma_threshold=thresh,
    )
    return {
        "integral_worth_dk_over_k": paired.dk_over_k,
        "sigma_integral_worth_dk_over_k": paired.sigma_dk_over_k,
        "integral_worth_dk_over_k_pcm": float(np.float64(paired.dk_over_k) * np.float64(1.0e5)),
        "sigma_integral_worth_dk_over_k_pcm": float(np.float64(paired.sigma_dk_over_k) * np.float64(1.0e5)),
        "integral_worth_delta_rho": paired.delta_rho,
        "sigma_integral_worth_delta_rho": paired.sigma_delta_rho,
        "integral_worth_delta_rho_pcm": paired.delta_rho_pcm,
        "sigma_integral_worth_delta_rho_pcm": paired.sigma_delta_rho_pcm,
    }


def compute_differential_worth(
    *,
    k_prev: float,
    sigma_prev: float,
    k_curr: float,
    sigma_curr: float,
    k_aro: float,
    sigma_aro: float,
    x_prev: float,
    x_curr: float,
) -> dict[str, float]:
    """Differential control worth per unit position between consecutive sweep steps (float64)."""
    kp = np.float64(k_prev)
    sp = np.float64(sigma_prev)
    kc = np.float64(k_curr)
    sc = np.float64(sigma_curr)
    ka = np.float64(k_aro)
    sa = np.float64(sigma_aro)
    dx = np.float64(x_curr) - np.float64(x_prev)
    if not np.isfinite(dx) or dx == 0.0:
        raise ValueError(f"Consecutive sweep positions must differ, got {x_prev!r} and {x_curr!r}")
    for name, val in (("k_prev", kp), ("k_curr", kc), ("k_aro", ka)):
        if not (np.isfinite(val) and val > 0.0):
            raise ValueError(f"{name} must be finite and > 0, got {float(val)!r}")
    adx = abs(dx)

    d_dk_k = ((kc - kp) / ka) / dx
    s_dk_k = np.sqrt((sc / ka) ** 2 + (sp / ka) ** 2 + (((kc - kp) * sa) / (ka * ka)) ** 2) / adx

    d_rho = ((np.float64(1.0) / kp) - (np.float64(1.0) / kc)) / dx
    s_rho = np.hypot(sp / (kp * kp), sc / (kc * kc)) / adx

    return {
        "differential_worth_dk_over_k_per_unit": float(d_dk_k),
        "sigma_differential_worth_dk_over_k_per_unit": float(s_dk_k),
        "differential_worth_dk_over_k_pcm_per_unit": float(d_dk_k * np.float64(1.0e5)),
        "sigma_differential_worth_dk_over_k_pcm_per_unit": float(s_dk_k * np.float64(1.0e5)),
        "differential_worth_delta_rho_per_unit": float(d_rho),
        "sigma_differential_worth_delta_rho_per_unit": float(s_rho),
        "differential_worth_delta_rho_pcm_per_unit": float(d_rho * np.float64(1.0e5)),
        "sigma_differential_worth_delta_rho_pcm_per_unit": float(s_rho * np.float64(1.0e5)),
    }


def compute_k_range_bar(
    *,
    aro_run_id: str,
    ari_run_id: str,
    k_eff_aro: float,
    sigma_k_eff_aro: float,
    k_eff_ari: float,
    sigma_k_eff_ari: float,
) -> dict[str, Any]:
    """Build the k-range bar spanning ARO to ARI with 1-sigma uncertainties (float64)."""
    ka = np.float64(k_eff_aro)
    sa = np.float64(sigma_k_eff_aro)
    ki = np.float64(k_eff_ari)
    si = np.float64(sigma_k_eff_ari)
    for name, val in (("k_eff_aro", ka), ("k_eff_ari", ki)):
        if not (np.isfinite(val) and val > 0.0):
            raise ValueError(f"{name} must be finite and > 0, got {float(val)!r}")
    for name, val in (("sigma_k_eff_aro", sa), ("sigma_k_eff_ari", si)):
        if not (np.isfinite(val) and val >= 0.0):
            raise ValueError(f"{name} must be finite and >= 0, got {float(val)!r}")

    span = ka - ki
    sigma_span = np.hypot(sa, si)
    span_dk_k = span / ka
    sigma_span_dk_k = np.hypot(si / ka, (ki * sa) / (ka * ka))
    span_rho = (np.float64(1.0) / ki) - (np.float64(1.0) / ka)
    sigma_span_rho = np.hypot(si / (ki * ki), sa / (ka * ka))
    k_low = min(ka, ki)
    k_high = max(ka, ki)
    one = np.float64(1.0)

    return {
        "aro_run_id": aro_run_id,
        "ari_run_id": ari_run_id,
        "k_eff_aro": float(ka),
        "sigma_k_eff_aro": float(sa),
        "k_eff_ari": float(ki),
        "sigma_k_eff_ari": float(si),
        "k_low": float(k_low),
        "k_high": float(k_high),
        "span_delta_k": float(span),
        "sigma_span_delta_k": float(sigma_span),
        "span_dk_over_k": float(span_dk_k),
        "sigma_span_dk_over_k": float(sigma_span_dk_k),
        "span_dk_over_k_pcm": float(span_dk_k * np.float64(1.0e5)),
        "sigma_span_dk_over_k_pcm": float(sigma_span_dk_k * np.float64(1.0e5)),
        "span_delta_rho": float(span_rho),
        "sigma_span_delta_rho": float(sigma_span_rho),
        "span_delta_rho_pcm": float(span_rho * np.float64(1.0e5)),
        "sigma_span_delta_rho_pcm": float(sigma_span_rho * np.float64(1.0e5)),
        "criticality_bracketed": bool(k_low <= one <= k_high),
        "k_eff_ari_subcritical": bool(ki < one),
        "k_eff_aro_supercritical": bool(ka > one),
        "formula": K_RANGE_BAR_FORMULA_TEXT,
    }


def _curve_axis(
    scope: SweepScope,
    banks: tuple[ControlBankSpec, ...],
    moved_bank: ControlBankSpec | None,
) -> tuple[str, str]:
    if scope == "per_bank":
        assert moved_bank is not None
        return _bank_position_axis(moved_bank)
    if all(b.control_system.control_type == ControlType.ROTATING_DRUM for b in banks) and len(
        {(b.aro_drum_angle_deg, b.ari_drum_angle_deg) for b in banks}
    ) == 1:
        return "drum_angle_deg", "deg"
    return "insertion_fraction", "fraction_inserted"


def build_worth_curve(
    *,
    curve_id: str,
    scope: SweepScope,
    banks: tuple[ControlBankSpec, ...],
    moved_bank: ControlBankSpec | None,
    step_run_ids: list[str],
    positions: tuple[float, ...],
    k_by_run: dict[str, tuple[float, float]],
    aro_run_id: str,
    thresh: float,
) -> dict[str, Any]:
    """Assemble one worth curve (points with k_eff, integral worth, differential worth)."""
    axis, axis_unit = _curve_axis(scope, banks, moved_bank)
    axis_banks = (moved_bank,) if moved_bank is not None else banks
    k_aro, s_aro = k_by_run[aro_run_id]

    def axis_value(frac: float) -> float:
        if axis == "drum_angle_deg":
            return drum_angle_for_fraction(axis_banks[0], frac)
        return float(frac)

    points: list[dict[str, Any]] = []
    for idx, (frac, rid) in enumerate(zip(positions, step_run_ids, strict=True)):
        k_s, s_s = k_by_run[rid]
        point: dict[str, Any] = {
            "step_index": idx,
            "insertion_fraction": float(frac),
            "position": axis_value(frac),
            "run_id": rid,
            "k_eff": float(k_s),
            "sigma_k_eff": float(s_s),
            "bank_positions": [
                {
                    "bank_id": b.bank_id,
                    "insertion_fraction": float(
                        frac if (moved_bank is None or b.bank_id == moved_bank.bank_id) else 0.0
                    ),
                    **(
                        {
                            "drum_angle_deg": drum_angle_for_fraction(
                                b, frac if (moved_bank is None or b.bank_id == moved_bank.bank_id) else 0.0
                            )
                        }
                        if b.control_system.control_type == ControlType.ROTATING_DRUM
                        else {}
                    ),
                }
                for b in banks
            ],
        }
        point.update(
            _integral_worth(
                curve_id=curve_id,
                aro_run_id=aro_run_id,
                step_run_id=rid,
                k_aro=k_aro,
                s_aro=s_aro,
                k_step=k_s,
                s_step=s_s,
                insertion_fraction=frac,
                thresh=thresh,
            )
        )
        if idx > 0:
            prev_frac = positions[idx - 1]
            k_p, s_p = k_by_run[step_run_ids[idx - 1]]
            diff = compute_differential_worth(
                k_prev=k_p,
                sigma_prev=s_p,
                k_curr=k_s,
                sigma_curr=s_s,
                k_aro=k_aro,
                sigma_aro=s_aro,
                x_prev=axis_value(prev_frac),
                x_curr=axis_value(frac),
            )
            diff_entry: dict[str, Any] = {
                "from_step_index": idx - 1,
                "to_step_index": idx,
                "position_midpoint": float(
                    (np.float64(axis_value(prev_frac)) + np.float64(axis_value(frac))) / np.float64(2.0)
                ),
                "delta_position": float(np.float64(axis_value(frac)) - np.float64(axis_value(prev_frac))),
                **diff,
            }
            point["differential_worth_from_previous"] = diff_entry
        points.append(point)

    curve: dict[str, Any] = {
        "curve_id": curve_id,
        "scope": scope,
        "bank_ids": [b.bank_id for b in banks] if moved_bank is None else [moved_bank.bank_id],
        "insertion_directions": {
            b.bank_id: b.direction_label for b in (banks if moved_bank is None else (moved_bank,))
        },
        "position_axis": axis,
        "position_unit": axis_unit,
        "aro_reference_run_id": aro_run_id,
        "points": points,
        "integral_worth_formula": INTEGRAL_WORTH_FORMULA_TEXT,
        "differential_worth_formula": DIFFERENTIAL_WORTH_FORMULA_TEXT,
    }
    return curve


def export_worth_curve_plot_data(payload: dict[str, Any], curve_id: str | None = None) -> dict[str, Any]:
    """Return structured, renderer-independent plot data for the worth curves in a sweep payload."""
    curves = payload["worth_curves"]
    if curve_id is not None:
        curves = [c for c in curves if c["curve_id"] == curve_id]
        if not curves:
            raise KeyError(f"No worth curve with curve_id {curve_id!r}")
    out_curves: list[dict[str, Any]] = []
    for c in curves:
        integral = [
            {
                "x": p["position"],
                "y": p["integral_worth_dk_over_k"],
                "sigma_y": p["sigma_integral_worth_dk_over_k"],
                "y_pcm": p["integral_worth_dk_over_k_pcm"],
                "sigma_y_pcm": p["sigma_integral_worth_dk_over_k_pcm"],
                "k_eff": p["k_eff"],
                "sigma_k_eff": p["sigma_k_eff"],
            }
            for p in c["points"]
        ]
        differential = [
            {
                "x": p["differential_worth_from_previous"]["position_midpoint"],
                "y": p["differential_worth_from_previous"]["differential_worth_dk_over_k_per_unit"],
                "sigma_y": p["differential_worth_from_previous"]["sigma_differential_worth_dk_over_k_per_unit"],
                "y_pcm": p["differential_worth_from_previous"]["differential_worth_dk_over_k_pcm_per_unit"],
                "sigma_y_pcm": p["differential_worth_from_previous"][
                    "sigma_differential_worth_dk_over_k_pcm_per_unit"
                ],
            }
            for p in c["points"]
            if "differential_worth_from_previous" in p
        ]
        axis_label = (
            "Drum angle (deg)" if c["position_axis"] == "drum_angle_deg" else "Insertion fraction (0 = ARO, 1 = ARI)"
        )
        out_curves.append(
            {
                "curve_id": c["curve_id"],
                "scope": c["scope"],
                "x_axis": {
                    "field": c["position_axis"],
                    "unit": c["position_unit"],
                    "label": axis_label,
                },
                "integral_worth": {
                    "y_label": "Integral control worth (dk/k, relative to ARO)",
                    "points": integral,
                },
                "differential_worth": {
                    "y_label": f"Differential control worth (dk/k per {c['position_unit']})",
                    "points": differential,
                },
            }
        )
    bar = payload["k_range_bar"]
    return {
        "parent_job_id": payload["parent_job_id"],
        "accuracy_tier": payload["accuracy_tier"],
        "curves": out_curves,
        "k_range_bar": {
            "k_eff_aro": bar["k_eff_aro"],
            "sigma_k_eff_aro": bar["sigma_k_eff_aro"],
            "k_eff_ari": bar["k_eff_ari"],
            "sigma_k_eff_ari": bar["sigma_k_eff_ari"],
            "k_low": bar["k_low"],
            "k_high": bar["k_high"],
            "criticality_bracketed": bar["criticality_bracketed"],
        },
    }


def _render_worth_curves(plot_data: dict[str, Any], out_path: Path, fmt: Literal["svg", "png"]) -> Path:
    import matplotlib

    matplotlib.use("Agg", force=False)
    import matplotlib.pyplot as plt

    curves = plot_data["curves"]
    fig, axes = plt.subplots(len(curves), 2, figsize=(11.0, 4.0 * len(curves)), squeeze=False)
    for row, c in enumerate(curves):
        ax_i = axes[row][0]
        ip = c["integral_worth"]["points"]
        ax_i.errorbar(
            [p["x"] for p in ip],
            [p["y"] for p in ip],
            yerr=[p["sigma_y"] for p in ip],
            marker="o",
            capsize=3,
            label=c["curve_id"],
        )
        ax_i.axhline(0.0, color="black", linewidth=0.6)
        ax_i.set_xlabel(c["x_axis"]["label"])
        ax_i.set_ylabel(c["integral_worth"]["y_label"])
        ax_i.set_title(f"Integral worth: {c['curve_id']}")
        ax_i.grid(True, linewidth=0.4)

        ax_d = axes[row][1]
        dp = c["differential_worth"]["points"]
        ax_d.errorbar(
            [p["x"] for p in dp],
            [p["y"] for p in dp],
            yerr=[p["sigma_y"] for p in dp],
            marker="s",
            capsize=3,
            label=c["curve_id"],
        )
        ax_d.axhline(0.0, color="black", linewidth=0.6)
        ax_d.set_xlabel(c["x_axis"]["label"])
        ax_d.set_ylabel(c["differential_worth"]["y_label"])
        ax_d.set_title(f"Differential worth: {c['curve_id']}")
        ax_d.grid(True, linewidth=0.4)
    bar = plot_data["k_range_bar"]
    fig.suptitle(
        f"Control worth curves ({plot_data['parent_job_id']}, accuracy tier {plot_data['accuracy_tier']}); "
        f"k-range ARO {bar['k_eff_aro']:.5f} to ARI {bar['k_eff_ari']:.5f}; "
        f"criticality bracketed: {bar['criticality_bracketed']}"
    )
    fig.tight_layout()
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, format=fmt, dpi=120)
    plt.close(fig)
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"Worth curve {fmt.upper()} export produced no data at {out_path}")
    return out_path


def export_worth_curve_svg(plot_data: dict[str, Any], out_path: Path) -> Path:
    """Render worth curves (integral and differential, 1-sigma error bars) to an SVG file."""
    return _render_worth_curves(plot_data, Path(out_path), "svg")


def export_worth_curve_png(plot_data: dict[str, Any], out_path: Path) -> Path:
    """Render worth curves (integral and differential, 1-sigma error bars) to a PNG file."""
    return _render_worth_curves(plot_data, Path(out_path), "png")


def validate_control_sweep_result_schema(payload: dict[str, Any]) -> None:
    """Validate a control_sweep_result payload against docs/schemas/control_sweep_result.schema.json."""
    schema = json.loads(CONTROL_SWEEP_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = [f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors]
        raise ValueError(f"control_sweep_result.json failed schema validation: {msgs}")


@dataclass(frozen=True)
class ControlSweepResult:
    parent_job_id: str
    parent_dir: Path
    result_path: Path
    payload: dict[str, Any]
    accuracy_tier_rollup: MultiRunAccuracyTier
    child_run_ids: tuple[str, ...]
    execution_order: tuple[str, ...]
    plot_data_path: Path
    svg_path: Path
    png_path: Path


def _nominal_matches_uniform_fraction(banks: tuple[ControlBankSpec, ...], frac: float) -> bool:
    """True when every as-designed placement sits exactly at the uniform sweep fraction frac."""
    for b in banks:
        for p in b.control_system.placements:
            if float(p.insertion_fraction) != frac:
                return False
            if b.control_system.control_type == ControlType.ROTATING_DRUM:
                if p.drum_angle_deg is None:
                    return False
                designed = float(np.float64(p.drum_angle_deg) % np.float64(360.0))
                if abs(designed - drum_angle_for_fraction(b, frac)) > 1.0e-9:
                    return False
    return True


def _frac_key(frac: float) -> str:
    return f"{round(float(frac) * 1_000_000):07d}"


def run_control_curve_sweep(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    control_banks: tuple[ControlBankSpec, ...],
    sweep_config: ControlSweepConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
) -> ControlSweepResult:
    """Run control curve sweeps ARO to ARI through SerialJobQueue and write control_sweep_result.json."""
    banks = tuple(control_banks)
    _validate_banks(banks)
    positions = sweep_config.sweep_positions
    jobs_root = Path(jobs_root)
    thresh = float(sweep_config.significance_sigma_threshold)

    nominal_state = capture_nominal_control_state(banks)

    planned: dict[str, tuple[EigenvalueRunConfig, str]] = {}
    planned_order: list[str] = []

    def _plan(key: str, systems: tuple[ControlSystem, ...], label: str) -> str:
        run_id = f"{parent_job_id}__{key}"
        if run_id not in planned:
            planned[run_id] = (replace(base_run_config, control_systems=systems), label)
            planned_order.append(run_id)
        return run_id

    def _systems_for(fracs: dict[str, float]) -> tuple[ControlSystem, ...]:
        out: list[ControlSystem] = []
        for b in banks:
            f = fracs[b.bank_id]
            ref = (
                ReferenceControlState.ARO
                if f == 0.0
                else ReferenceControlState.ARI
                if f == 1.0
                else ReferenceControlState.USER_DEFINED_POSITION
            )
            out.append(set_control_system_insertion(b, f, reference_state=ref))
        return tuple(out)

    all_ids = [b.bank_id for b in banks]

    # Ganged sweep: identical geometry at equal fractions shares one run (ARO / ARI shared with per-bank sweeps)
    ganged_ids: list[str] = []
    for frac in positions:
        if frac == 0.0:
            key = "control_aro"
        elif frac == 1.0:
            key = "control_ari"
        else:
            key = f"sweep_ganged_{_frac_key(frac)}"
        ganged_ids.append(
            _plan(key, _systems_for(dict.fromkeys(all_ids, frac)), f"ganged control sweep insertion_fraction={frac:.6g}")
        )
    aro_run_id = ganged_ids[0]
    ari_run_id = ganged_ids[-1]

    per_bank_ids: list[tuple[ControlBankSpec, list[str]]] = []
    if sweep_config.include_per_bank_sweeps:
        for b_idx, bank in enumerate(banks):
            ids: list[str] = []
            for step_idx, frac in enumerate(positions):
                if frac == 0.0:
                    ids.append(aro_run_id)
                    continue
                if len(banks) == 1:
                    # A single bank's per-bank sweep is geometrically identical to the ganged sweep
                    ids.append(ganged_ids[step_idx])
                    continue
                fracs = dict.fromkeys(all_ids, 0.0)
                fracs[bank.bank_id] = frac
                ids.append(
                    _plan(
                        f"sweep_bank_{b_idx}_{_frac_key(frac)}",
                        _systems_for(fracs),
                        f"bank {bank.bank_id} sweep insertion_fraction={frac:.6g}",
                    )
                )
            per_bank_ids.append((bank, ids))

    # Nominal reference control state exactly as designed (separate from sweep endpoints)
    if _nominal_matches_uniform_fraction(banks, 0.0):
        nominal_run_id = aro_run_id
    elif _nominal_matches_uniform_fraction(banks, 1.0):
        nominal_run_id = ari_run_id
    else:
        nominal_systems = tuple(b.control_system for b in banks)
        nominal_run_id = _plan(
            "nominal_control_state", nominal_systems, "design reference control state (nominal)"
        )

    # N-1 shutdown margin candidates: identical planning to M3-T15
    n_minus_1_candidates: list[tuple[ControlBankSpec, int, str]] = []
    if sweep_config.include_shutdown_margin:
        banks_by_id = {b.bank_id: b for b in banks}
        if sweep_config.shutdown_margin_candidates is not None:
            cand_pairs = list(sweep_config.shutdown_margin_candidates)
        else:
            cand_pairs = [
                (b.bank_id, elem_idx) for b in banks for elem_idx in range(len(b.control_system.placements))
            ]
        if not cand_pairs:
            raise ValueError("shutdown margin requested but no control element placements exist.")
        for cand_idx, (bank_id, elem_idx) in enumerate(cand_pairs):
            if bank_id not in banks_by_id:
                raise KeyError(f"shutdown_margin candidate references unknown bank_id {bank_id!r}")
            nm1_systems = tuple(
                set_control_system_insertion(
                    b,
                    1.0,
                    stuck_placement_index=elem_idx if b.bank_id == bank_id else None,
                )
                for b in banks
            )
            nm1_run_id = _plan(
                f"shutdown_n_minus_1_{cand_idx}",
                nm1_systems,
                f"shutdown N-1 stuck {bank_id}[{elem_idx}]",
            )
            n_minus_1_candidates.append((banks_by_id[bank_id], elem_idx, nm1_run_id))

    active_queue = queue if queue is not None else SerialJobQueue(jobs_root)
    child_specs = [
        QueuedRunSpec(
            run_id=rid,
            design_snapshot=design_snapshot,
            settings={"label": planned[rid][1], "preset": base_run_config.preset},
            parent_job_id=parent_job_id,
            label=planned[rid][1],
            library_name=base_run_config.library_name,
        )
        for rid in planned_order
    ]
    active_queue.enqueue_multi_run(
        parent_job_id,
        "sweep",
        child_specs,
        metadata={
            "suite": "control_curve_sweep",
            "sweep_positions": list(positions),
            "preset": base_run_config.preset,
        },
        skip_prerun_gate=skip_prerun_gate,
    )

    child_summaries: dict[str, dict[str, Any]] = {}

    def _queue_executor(folder: JobFolder, spec: QueuedRunSpec, _attempt: int) -> dict[str, Any]:
        cfg, _label = planned[spec.run_id]
        if child_executor is not None:
            _res, summary = child_executor(design_snapshot, jobs_root, spec.run_id, cfg, folder)
        else:
            _res, summary = _default_child_run_executor(
                design_snapshot,
                jobs_root,
                spec.run_id,
                cfg,
                folder,
                manifest_path=manifest_path,
                materials_dir=materials_dir,
            )
        child_summaries[spec.run_id] = summary
        return summary

    records = active_queue.run_all(_queue_executor)
    failed = [r for r in records if r.state != "completed"]
    if failed:
        raise RuntimeError(
            "Control curve sweep aborted because child run(s) failed: "
            + ", ".join(f"{r.spec.run_id} ({r.failure_reason})" for r in failed)
        )

    k_by_run = {rid: _extract_k_and_sigma(child_summaries[rid]) for rid in planned_order}

    worth_curves = [
        build_worth_curve(
            curve_id="ganged",
            scope="ganged",
            banks=banks,
            moved_bank=None,
            step_run_ids=ganged_ids,
            positions=positions,
            k_by_run=k_by_run,
            aro_run_id=aro_run_id,
            thresh=thresh,
        )
    ]
    for bank, ids in per_bank_ids:
        worth_curves.append(
            build_worth_curve(
                curve_id=f"bank:{bank.bank_id}",
                scope="per_bank",
                banks=banks,
                moved_bank=bank,
                step_run_ids=ids,
                positions=positions,
                k_by_run=k_by_run,
                aro_run_id=aro_run_id,
                thresh=thresh,
            )
        )

    k_aro, s_aro = k_by_run[aro_run_id]
    k_ari, s_ari = k_by_run[ari_run_id]
    k_range_bar = compute_k_range_bar(
        aro_run_id=aro_run_id,
        ari_run_id=ari_run_id,
        k_eff_aro=k_aro,
        sigma_k_eff_aro=s_aro,
        k_eff_ari=k_ari,
        sigma_k_eff_ari=s_ari,
    )

    k_nom, s_nom = k_by_run[nominal_run_id]
    nominal_state.update(
        {
            "run_id": nominal_run_id,
            "run_reused_from_sweep_endpoint": nominal_run_id in (aro_run_id, ari_run_id),
            "k_eff": float(k_nom),
            "sigma_k_eff": float(s_nom),
            "matches_aro_endpoint": nominal_run_id == aro_run_id,
            "matches_ari_endpoint": nominal_run_id == ari_run_id,
        }
    )

    warnings: list[dict[str, Any]] = []
    shutdown_margin: dict[str, Any] | None = None
    if sweep_config.include_shutdown_margin:
        cand_evals: list[dict[str, Any]] = []
        worst: tuple[ControlBankSpec, int, str, float, float] | None = None
        for bank, elem_idx, nm1_run_id in n_minus_1_candidates:
            k_c, s_c = k_by_run[nm1_run_id]
            cand_evals.append(
                {
                    "bank_id": bank.bank_id,
                    "element_index": int(elem_idx),
                    "run_id": nm1_run_id,
                    "k_eff": k_c,
                    "sigma_k_eff": s_c,
                    "insertion_direction": bank.direction_label,
                }
            )
            if worst is None or k_c > worst[3]:
                worst = (bank, elem_idx, nm1_run_id, k_c, s_c)
        assert worst is not None
        w_bank, w_idx, w_run_id, w_k, w_s = worst
        shutdown_margin = compute_shutdown_margin_metrics(
            ari_run_id=ari_run_id,
            n_minus_1_run_id=w_run_id,
            k_eff_ari=k_ari,
            sigma_k_eff_ari=s_ari,
            k_eff_ari_n_minus_1=w_k,
            sigma_k_eff_ari_n_minus_1=w_s,
            stuck_bank_id=w_bank.bank_id,
            stuck_element_index=w_idx,
            stuck_element_insertion_direction=w_bank.direction_label,
            candidate_evaluations=cand_evals,
            significance_sigma_threshold=thresh,
        )
        warnings.extend(shutdown_margin["warnings"])

    if not k_range_bar["criticality_bracketed"]:
        warnings.append(
            {
                "code": "CRITICALITY_NOT_BRACKETED",
                "coefficient": "control_curve_sweep",
                "message": (
                    f"k = 1.0 is outside the ARO to ARI k-range "
                    f"[{k_range_bar['k_low']:.6f}, {k_range_bar['k_high']:.6f}]; the control systems "
                    "cannot bring the core through critical between ARO and ARI."
                ),
            }
        )

    tier_rollup = aggregate_multi_run_accuracy_tier([child_summaries[rid] for rid in planned_order])

    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "preset": base_run_config.preset,
        "accuracy_tier": tier_rollup.accuracy_tier,
        "all_verified": tier_rollup.all_verified,
        "accuracy_tier_reason": tier_rollup.reason,
        "child_accuracy_tiers": [c.to_dict() for c in tier_rollup.child_accuracy_tiers],
        "significance_sigma_threshold": thresh,
        "sweep_positions": [float(p) for p in positions],
        "control_banks": [
            {
                "bank_id": b.bank_id,
                "control_type": b.control_system.control_type.value,
                "insertion_direction": b.direction_label,
                "placement_count": len(b.control_system.placements),
                **(
                    {
                        "aro_drum_angle_deg": float(b.aro_drum_angle_deg),
                        "ari_drum_angle_deg": float(b.ari_drum_angle_deg),
                    }
                    if b.control_system.control_type == ControlType.ROTATING_DRUM
                    else {}
                ),
            }
            for b in banks
        ],
        "nominal_control_state": nominal_state,
        "sweep_endpoints": {
            "aro": {
                "run_id": aro_run_id,
                "insertion_fraction": 0.0,
                "k_eff": float(k_aro),
                "sigma_k_eff": float(s_aro),
            },
            "ari": {
                "run_id": ari_run_id,
                "insertion_fraction": 1.0,
                "k_eff": float(k_ari),
                "sigma_k_eff": float(s_ari),
            },
        },
        "worth_curves": worth_curves,
        "k_range_bar": k_range_bar,
        "warnings": warnings,
        "child_run_ids": list(planned_order),
        "execution_order": list(active_queue.execution_order),
    }
    if shutdown_margin is not None:
        payload["shutdown_margin"] = shutdown_margin

    validate_control_sweep_result_schema(payload)

    parent_dir = jobs_root / parent_job_id
    parent_dir.mkdir(parents=True, exist_ok=True)
    result_path = parent_dir / "control_sweep_result.json"
    result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    plot_data = export_worth_curve_plot_data(payload)
    plot_data_path = parent_dir / "control_worth_curves_plot_data.json"
    plot_data_path.write_text(json.dumps(plot_data, indent=2) + "\n", encoding="utf-8")
    svg_path = export_worth_curve_svg(plot_data, parent_dir / "control_worth_curves.svg")
    png_path = export_worth_curve_png(plot_data, parent_dir / "control_worth_curves.png")

    return ControlSweepResult(
        parent_job_id=parent_job_id,
        parent_dir=parent_dir,
        result_path=result_path,
        payload=payload,
        accuracy_tier_rollup=tier_rollup,
        child_run_ids=tuple(planned_order),
        execution_order=tuple(active_queue.execution_order),
        plot_data_path=plot_data_path,
        svg_path=svg_path,
        png_path=png_path,
    )
