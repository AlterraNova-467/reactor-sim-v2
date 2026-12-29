"""Evaluate one candidate core thermal power under one-way or two-way coupling.

One-way coupling holds the mapped OpenMC power shape fixed and scales total
power, then calls M4-T13 ``solve_full_core_th``. Two-way coupling runs the
M4-T14 Picard loop at the candidate power. Neither path reimplements TH or
Picard physics.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
from typing import Any

from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField
from physics.thermal_hydraulics.solver import THSolveInputs, solve_full_core_th

COUPLING_ONE_WAY = "one_way"
COUPLING_TWO_WAY = "two_way"
DEFAULT_COUPLING_MODE = COUPLING_ONE_WAY
COUPLING_MODES = (COUPLING_ONE_WAY, COUPLING_TWO_WAY)

# Exact SI definition used only at the W <-> MWt boundary.
W_PER_MWT = 1.0e6


class CouplingModeError(ValueError):
    """Raised when a coupling-mode selection is not a built-in identifier."""


def select_coupling_mode(selection: Any = None) -> str:
    """Select one-way (default) or two-way coupling. Numeric entry is rejected."""
    if selection is None:
        return DEFAULT_COUPLING_MODE
    if isinstance(selection, (int, float)) and not isinstance(selection, bool):
        raise CouplingModeError(
            "free numeric coupling-mode entry is rejected; select one_way or two_way"
        )
    if not isinstance(selection, str) or selection not in COUPLING_MODES:
        raise CouplingModeError(
            f"unknown coupling mode {selection!r}; built-in modes: {list(COUPLING_MODES)}"
        )
    return selection


def watts_to_mwt(power_W: float) -> float:
    return float(power_W) / W_PER_MWT


def mwt_to_watts(power_MWt: float) -> float:
    return float(power_MWt) * W_PER_MWT


def scale_mapped_power(power: MappedPowerField, target_power_W: float) -> MappedPowerField:
    """Scale a mapped power field to a candidate core thermal power.

    The spatial shape is preserved. This is the one-way coupling assumption:
    the OpenMC power distribution is independent of the candidate power.
    """
    target = float(target_power_W)
    if target <= 0.0:
        raise ValueError("target_power_W must be positive")
    reference = float(power.core_thermal_power_W)
    if reference <= 0.0:
        raise ValueError("mapped core_thermal_power_W must be positive")
    factor = target / reference
    cells = tuple(
        MappedCellPower(
            channel_id=cell.channel_id,
            radial_position=dict(cell.radial_position),
            axial_zone=cell.axial_zone,
            Q_W=cell.Q_W * factor,
            Q_std_W=cell.Q_std_W * factor,
            q_triple_prime_W_m3=(
                None if cell.q_triple_prime_W_m3 is None else cell.q_triple_prime_W_m3 * factor
            ),
            q_prime_kW_m=cell.q_prime_kW_m * factor,
            q_double_prime_W_m2=(
                None if cell.q_double_prime_W_m2 is None else cell.q_double_prime_W_m2 * factor
            ),
        )
        for cell in power.cells
    )
    hot_q = power.hot_pin_q_prime_kW_m
    hot_std = power.hot_pin_q_prime_std_kW_m
    return MappedPowerField(
        cells=cells,
        core_thermal_power_W=target,
        mapped_power_sum_W=float(power.mapped_power_sum_W) * factor,
        conservation_relative_residual=power.conservation_relative_residual,
        source_tally_power_W=float(power.source_tally_power_W) * factor,
        source_tally_relative_residual=power.source_tally_relative_residual,
        normalization_relative_tolerance=power.normalization_relative_tolerance,
        power_source=power.power_source,
        usable_for_final_margins=power.usable_for_final_margins,
        margin_usability_reason=power.margin_usability_reason,
        verified=power.verified,
        accuracy_tier=power.accuracy_tier,
        source_converged=power.source_converged,
        tally_warnings=power.tally_warnings,
        hot_channel_id=power.hot_channel_id,
        hot_pin_q_prime_kW_m=None if hot_q is None else tuple(v * factor for v in hot_q),
        hot_pin_q_prime_std_kW_m=None if hot_std is None else tuple(v * factor for v in hot_std),
        hot_pin_reference_match=power.hot_pin_reference_match,
    )


def evaluate_one_way(
    mesh: Any,
    reference_power: MappedPowerField,
    th_inputs: THSolveInputs,
    candidate_power_W: float,
    *,
    th_solver: Callable[..., Any] = solve_full_core_th,
) -> dict[str, Any]:
    """One-way coupling: scale the mapped shape and run the M4-T13 TH solver."""
    scaled = scale_mapped_power(reference_power, candidate_power_W)
    try:
        th_result = th_solver(mesh, scaled, th_inputs)
    except Exception as exc:  # noqa: BLE001 - solver refusal is an infeasible candidate
        return {
            "coupling_mode": COUPLING_ONE_WAY,
            "candidate_power_W": float(candidate_power_W),
            "th_summary": None,
            "th_result": None,
            "picard_result": None,
            "solve_failed": True,
            "solve_failure_reason": f"{type(exc).__name__}: {exc}",
            "usable_for_final_margins": False,
            "unvalidated_loop_solver": False,
        }
    summary = dict(th_result.th_summary)
    return {
        "coupling_mode": COUPLING_ONE_WAY,
        "candidate_power_W": float(candidate_power_W),
        "th_summary": summary,
        "th_result": th_result,
        "picard_result": None,
        "solve_failed": False,
        "usable_for_final_margins": bool(th_result.usable_for_final_margins),
        "unvalidated_loop_solver": bool(summary.get("unvalidated_loop_solver")),
        "scaled_power": scaled,
    }


def _picard_config_at_power(picard_config: Any, candidate_power_W: float) -> Any:
    power = float(candidate_power_W)
    eigenvalue = picard_config.eigenvalue
    updated_eigenvalue = replace(eigenvalue, thermal_power_W=power)
    tally = updated_eigenvalue.tally_config
    if tally is not None and getattr(tally, "thermal_power_W", None) is not None:
        updated_eigenvalue = replace(
            updated_eigenvalue,
            tally_config=replace(tally, thermal_power_W=power),
        )
    return replace(
        picard_config,
        thermal_power_W=power,
        eigenvalue=updated_eigenvalue,
    )


def evaluate_two_way(
    picard_config: Any,
    candidate_power_W: float,
    *,
    picard_runner: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Two-way coupling: run the M4-T14 Picard loop at the candidate power."""
    if picard_runner is None:
        from physics.coupling.picard import run_picard_coupling

        picard_runner = run_picard_coupling
    config = _picard_config_at_power(picard_config, candidate_power_W)
    try:
        picard_result = picard_runner(config)
    except Exception as exc:  # noqa: BLE001 - Picard refusal is an infeasible candidate
        return {
            "coupling_mode": COUPLING_TWO_WAY,
            "candidate_power_W": float(candidate_power_W),
            "th_summary": None,
            "th_result": None,
            "picard_result": None,
            "solve_failed": True,
            "solve_failure_reason": f"{type(exc).__name__}: {exc}",
            "usable_for_final_margins": False,
            "unvalidated_loop_solver": False,
        }
    summary = None if picard_result.th_summary is None else dict(picard_result.th_summary)
    usable = bool(picard_result.usable_for_final_margins)
    if summary is not None and not summary.get("usable_for_final_margins", True):
        usable = False
    if not picard_result.converged:
        usable = False
    return {
        "coupling_mode": COUPLING_TWO_WAY,
        "candidate_power_W": float(candidate_power_W),
        "th_summary": summary,
        "th_result": None,
        "picard_result": picard_result,
        "solve_failed": summary is None,
        "solve_failure_reason": None
        if summary is not None
        else "Picard coupling returned no TH summary",
        "usable_for_final_margins": usable,
        "unvalidated_loop_solver": bool(summary.get("unvalidated_loop_solver"))
        if isinstance(summary, Mapping)
        else False,
        "picard_converged": bool(picard_result.converged),
        "picard_verified_reason": picard_result.verified_reason,
    }
