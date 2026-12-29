"""Approved Picard convergence criteria (M4-T01 item 16)."""

from __future__ import annotations

import math
import statistics
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from physics.coupling.records import PICARD_RECORD_ID, ApprovedRecordError, load_approved_record
from physics.thermal_hydraulics.power_mapping import MappedPowerField


@dataclass(frozen=True)
class PicardCriteria:
    epsilon_P_floor: float
    epsilon_P_sigma_multiplier: float
    epsilon_P_hard_ceiling: float
    epsilon_T_fuel_K: float
    epsilon_T_coolant_clad_K: float
    k_eff_sigma_multiplier: float
    k_eff_floor: float
    consecutive_iterations: int
    iteration_cap: int
    under_relaxation_omega_boiling_or_oscillation: float
    under_relaxation_omega_single_phase: float
    source_citation: str
    source_page_or_table: str
    approval_record_path: str


def load_picard_criteria() -> PicardCriteria:
    record = load_approved_record(PICARD_RECORD_ID)
    params = record.get("parameters")
    if not isinstance(params, dict):
        raise ApprovedRecordError(f"{PICARD_RECORD_ID} is missing parameters")
    required = (
        "epsilon_P_floor",
        "epsilon_P_sigma_multiplier",
        "epsilon_P_hard_ceiling",
        "epsilon_T_fuel_K",
        "epsilon_T_coolant_clad_K",
        "k_eff_sigma_multiplier",
        "k_eff_floor",
        "consecutive_iterations",
        "iteration_cap",
        "under_relaxation_omega_boiling_or_oscillation",
        "under_relaxation_omega_single_phase",
    )
    missing = [key for key in required if key not in params]
    if missing:
        raise ApprovedRecordError(f"{PICARD_RECORD_ID} is missing parameters: {missing}")
    return PicardCriteria(
        epsilon_P_floor=float(params["epsilon_P_floor"]),
        epsilon_P_sigma_multiplier=float(params["epsilon_P_sigma_multiplier"]),
        epsilon_P_hard_ceiling=float(params["epsilon_P_hard_ceiling"]),
        epsilon_T_fuel_K=float(params["epsilon_T_fuel_K"]),
        epsilon_T_coolant_clad_K=float(params["epsilon_T_coolant_clad_K"]),
        k_eff_sigma_multiplier=float(params["k_eff_sigma_multiplier"]),
        k_eff_floor=float(params["k_eff_floor"]),
        consecutive_iterations=int(params["consecutive_iterations"]),
        iteration_cap=int(params["iteration_cap"]),
        under_relaxation_omega_boiling_or_oscillation=float(
            params["under_relaxation_omega_boiling_or_oscillation"]
        ),
        under_relaxation_omega_single_phase=float(params["under_relaxation_omega_single_phase"]),
        source_citation=str(record["source_citation"]),
        source_page_or_table=str(record["source_page_or_table"]),
        approval_record_path="docs/M4_Correlation_Approval_Record.md item 16",
    )


def median_relative_power_sigma(power: MappedPowerField) -> float:
    rels: list[float] = []
    for cell in power.cells:
        if cell.Q_W > 0.0:
            rels.append(abs(cell.Q_std_W) / cell.Q_W)
    if not rels:
        raise ApprovedRecordError("mapped pin-zone power field has no positive cell powers")
    return float(statistics.median(rels))


def epsilon_P_from_power(power: MappedPowerField, criteria: PicardCriteria) -> dict[str, Any]:
    median_sigma = median_relative_power_sigma(power)
    raw = max(
        criteria.epsilon_P_floor,
        criteria.epsilon_P_sigma_multiplier * median_sigma,
    )
    insufficient = raw > criteria.epsilon_P_hard_ceiling
    epsilon_p = min(raw, criteria.epsilon_P_hard_ceiling)
    return {
        "median_sigma_P_rel": median_sigma,
        "epsilon_P_raw": raw,
        "epsilon_P": epsilon_p,
        "insufficient_tally_precision": insufficient,
    }


def _cell_power_map(power: MappedPowerField) -> dict[tuple[str, int], float]:
    return {(cell.channel_id, cell.axial_zone): float(cell.Q_W) for cell in power.cells}


def max_relative_pin_zone_power_change(
    current: MappedPowerField, previous: MappedPowerField
) -> float:
    now = _cell_power_map(current)
    prev = _cell_power_map(previous)
    keys = set(now) | set(prev)
    if not keys:
        raise ApprovedRecordError("pin-zone power maps are empty")
    max_rel = 0.0
    for key in keys:
        p_now = now.get(key, 0.0)
        p_prev = prev.get(key, 0.0)
        if p_now == 0.0 and p_prev == 0.0:
            rel = 0.0
        elif p_prev == 0.0:
            rel = math.inf
        else:
            rel = abs(p_now - p_prev) / abs(p_prev)
        max_rel = max(max_rel, rel)
    return max_rel


def _field_map(rows: Sequence[Mapping[str, Any]]) -> dict[tuple[str, int], float]:
    out: dict[tuple[str, int], float] = {}
    for row in rows:
        if row.get("T_K") is None:
            continue
        out[(str(row["channel_id"]), int(row["axial_zone"]))] = float(row["T_K"])
    return out


def max_abs_temperature_change(
    current_rows: Sequence[Mapping[str, Any]],
    previous_rows: Sequence[Mapping[str, Any]],
) -> float | None:
    now = _field_map(current_rows)
    prev = _field_map(previous_rows)
    keys = set(now) & set(prev)
    if not keys:
        return None
    return max(abs(now[key] - prev[key]) for key in keys)


def keff_guard_threshold(
    std_now: float, std_prev: float, criteria: PicardCriteria
) -> float:
    combined = criteria.k_eff_sigma_multiplier * math.sqrt(std_now**2 + std_prev**2)
    return max(combined, criteria.k_eff_floor)


def evaluate_iteration_pair(
    *,
    current: Mapping[str, Any],
    previous: Mapping[str, Any],
    criteria: PicardCriteria,
    epsilon_p: float,
) -> dict[str, Any]:
    power_change = float(current["max_relative_pin_zone_power_change"])
    fuel_change = current.get("max_abs_fuel_temperature_change_K")
    coolant_change = current.get("max_abs_coolant_temperature_change_K")
    clad_change = current.get("max_abs_clad_temperature_change_K")
    keff_change = abs(float(current["keff"]) - float(previous["keff"]))
    keff_limit = keff_guard_threshold(
        float(current["keff_std_dev"]),
        float(previous["keff_std_dev"]),
        criteria,
    )
    fuel_ok = fuel_change is not None and float(fuel_change) <= criteria.epsilon_T_fuel_K
    coolant_ok = (
        coolant_change is not None
        and float(coolant_change) <= criteria.epsilon_T_coolant_clad_K
    )
    clad_ok = clad_change is None or float(clad_change) <= criteria.epsilon_T_coolant_clad_K
    power_ok = power_change <= epsilon_p
    keff_ok = keff_change <= keff_limit
    return {
        "power_ok": power_ok,
        "fuel_ok": fuel_ok,
        "coolant_ok": coolant_ok,
        "clad_ok": clad_ok,
        "keff_ok": keff_ok,
        "pair_converged": bool(power_ok and fuel_ok and coolant_ok and clad_ok and keff_ok),
        "max_relative_pin_zone_power_change": power_change,
        "max_abs_fuel_temperature_change_K": fuel_change,
        "max_abs_coolant_temperature_change_K": coolant_change,
        "max_abs_clad_temperature_change_K": clad_change,
        "keff_abs_change": keff_change,
        "keff_guard": keff_limit,
        "epsilon_P": epsilon_p,
    }


def evaluate_picard_convergence(
    history: Sequence[Mapping[str, Any]],
    criteria: PicardCriteria,
    epsilon_p: float,
) -> dict[str, Any]:
    needed = criteria.consecutive_iterations
    if len(history) < needed + 1:
        return {
            "converged": False,
            "reason": (
                f"Picard convergence requires {needed} consecutive iteration pairs; "
                f"history has {len(history)} iterations"
            ),
            "pairs": [],
        }
    pairs = []
    for offset in range(needed):
        current = history[-(offset + 1)]
        previous = history[-(offset + 2)]
        pairs.append(
            evaluate_iteration_pair(
                current=current,
                previous=previous,
                criteria=criteria,
                epsilon_p=epsilon_p,
            )
        )
    converged = all(pair["pair_converged"] for pair in pairs)
    return {
        "converged": converged,
        "reason": (
            "approved Picard criteria satisfied for two successive iterations"
            if converged
            else "approved Picard criteria not yet satisfied for two successive iterations"
        ),
        "pairs": pairs,
    }
