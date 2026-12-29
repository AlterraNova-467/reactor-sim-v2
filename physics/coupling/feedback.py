"""Map 3D TH temperatures onto OpenMC material temperatures and densities."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from physics.coupling.criteria import PicardCriteria
from physics.coupling.temperature import temperature_range_flags
from physics.materials.catalog import load_all_materials
from physics.materials.density import evaluate_material_density
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.solver import FullCoreTHResult

BOILING_REACTOR_TYPES = frozenset({"BWR", "RBMK", "RBMK-1000", "BWR/4"})


class FeedbackError(ValueError):
    """Raised when TH temperatures cannot be mapped without inventing values."""


def _design_parts(design: Mapping[str, Any]) -> list[dict[str, Any]]:
    hierarchy = design.get("hierarchy")
    if isinstance(hierarchy, dict):
        return list(hierarchy.get("sub_parts", []))
    return list(design.get("sub_parts", []))


def material_ids_by_role(design: Mapping[str, Any]) -> dict[str, list[str]]:
    fuel: list[str] = []
    clad: list[str] = []
    coolant: list[str] = []
    for part in _design_parts(design):
        mid = part.get("material_id")
        if not isinstance(mid, str) or not mid.strip():
            continue
        kind = str(part.get("kind", ""))
        if kind == "fuel_pellet" or mid.startswith("fuel."):
            fuel.append(mid)
        elif mid.startswith("clad."):
            clad.append(mid)
    config = design.get("archetype_config") or {}
    coolant_id = config.get("coolant_material_id")
    if isinstance(coolant_id, str) and coolant_id.strip():
        coolant.append(coolant_id)
    return {
        "fuel": sorted(set(fuel)),
        "clad": sorted(set(clad)),
        "coolant": sorted(set(coolant)),
    }


def _volume_weighted_mean(pairs: Sequence[tuple[float, float]]) -> float:
    weight = sum(w for _, w in pairs)
    if weight <= 0.0:
        raise FeedbackError("temperature weighting volume is zero")
    return sum(t * w for t, w in pairs) / weight


def map_th_temperatures_to_materials(
    *,
    design: Mapping[str, Any],
    mesh: THMesh,
    th_result: FullCoreTHResult,
    treatment: Mapping[str, Any],
    pressure_MPa: float,
) -> dict[str, Any]:
    roles = material_ids_by_role(design)
    cells_by_key = {(cell.channel_id, cell.axial_zone): cell for cell in mesh.cells}
    fuel_pairs: list[tuple[float, float]] = []
    clad_pairs: list[tuple[float, float]] = []
    coolant_pairs: list[tuple[float, float]] = []
    missing: list[str] = []
    flags: list[dict[str, Any]] = []

    for rec in th_result.channels:
        for cell in rec.cells:
            mesh_cell = cells_by_key.get((rec.channel_id, int(cell["axial_zone"])))
            if mesh_cell is None:
                missing.append(f"{rec.channel_id} zone {cell['axial_zone']} missing from mesh")
                continue
            if cell.get("T_fuel_K") is not None:
                volume = mesh_cell.fuel_volume_m3 or mesh_cell.heat_source_volume_m3
                fuel_pairs.append((float(cell["T_fuel_K"]), float(volume)))
            if cell.get("T_clad_outer_K") is not None:
                clad_pairs.append((float(cell["T_clad_outer_K"]), float(mesh_cell.heated_area_m2)))
            if cell.get("T_coolant_K") is not None:
                volume = float(mesh_cell.flow_area_m2) * float(mesh_cell.dz_m)
                coolant_pairs.append((float(cell["T_coolant_K"]), volume))

    temperatures: dict[str, float] = {}
    if roles["fuel"]:
        if not fuel_pairs:
            missing.append("fuel temperatures from 3D TH")
        else:
            t_fuel = _volume_weighted_mean(fuel_pairs)
            for mid in roles["fuel"]:
                temperatures[mid] = t_fuel
    if roles["clad"]:
        if not clad_pairs:
            missing.append("clad temperatures from 3D TH")
        else:
            t_clad = _volume_weighted_mean(clad_pairs)
            for mid in roles["clad"]:
                temperatures[mid] = t_clad
    if roles["coolant"]:
        if not coolant_pairs:
            missing.append("coolant temperatures from 3D TH")
        else:
            t_cool = _volume_weighted_mean(coolant_pairs)
            for mid in roles["coolant"]:
                temperatures[mid] = t_cool
    if missing:
        raise FeedbackError("cannot update OpenMC materials: " + "; ".join(missing))

    catalog = load_all_materials()
    densities: dict[str, dict[str, Any]] = {}
    usable = True
    reasons: list[str] = []
    for mid, temp in temperatures.items():
        flags.extend(temperature_range_flags(temp, dict(treatment)))
        record = catalog[mid]
        evaluation = evaluate_material_density(
            record,
            temp,
            float(pressure_MPa),
            policy="warn",
        )
        if evaluation.cancelled or evaluation.density_g_cm3 is None:
            raise FeedbackError(f"density evaluation failed for {mid} at {temp} K")
        densities[mid] = {
            "temperature_K": temp,
            "pressure_MPa": float(pressure_MPa),
            "density_g_cm3": float(evaluation.density_g_cm3),
            "computed_by": "physics.materials.density.evaluate_material_density",
        }
        if flags:
            usable = False
    if flags:
        reasons.append("material temperature outside approved OpenMC temperature range")
        usable = False
    return {
        "temperature_overrides_K": temperatures,
        "pressure_overrides_MPa": {mid: float(pressure_MPa) for mid in temperatures},
        "densities": densities,
        "mapping": "per_material_fallback_volume_weighted_mean_of_3d_th_cells",
        "mapping_note": (
            "Per-material temperatures are retained only as the explicit fallback "
            "when a distributed-cell quantity cannot be assigned. Primary feedback "
            "uses OpenMC 0.16 Cell.temperature and Cell.density instance lists."
        ),
        "flags": flags,
        "usable_for_final_margins": usable,
        "reasons": reasons,
        "max_fuel_temperature_K": max((t for t, _ in fuel_pairs), default=None),
        "max_coolant_temperature_K": max((t for t, _ in coolant_pairs), default=None),
        "max_clad_temperature_K": max((t for t, _ in clad_pairs), default=None),
    }


def detect_sign_flip_oscillation(series: Sequence[float]) -> bool:
    if len(series) < 3:
        return False
    d1 = series[-2] - series[-3]
    d2 = series[-1] - series[-2]
    return d1 * d2 < 0.0


def select_under_relaxation_omega(
    *,
    criteria: PicardCriteria,
    reactor_type: str | None,
    regimes_present: Sequence[str],
    oscillating: bool,
) -> dict[str, Any]:
    boiling = False
    if reactor_type is not None and reactor_type in BOILING_REACTOR_TYPES:
        boiling = True
    if "two_phase_boiling" in regimes_present:
        boiling = True
    if boiling or oscillating:
        omega = criteria.under_relaxation_omega_boiling_or_oscillation
        reason = "boiling_or_high_void_feedback" if boiling else "sign_flip_oscillation"
    else:
        omega = criteria.under_relaxation_omega_single_phase
        reason = "single_phase"
    return {
        "omega": omega,
        "reason": reason,
        "oscillating": oscillating,
        "boiling_or_high_void_feedback": boiling,
        "numerical_setting": True,
        "source": "PICARD-CONVERGENCE-CRITERIA under_relaxation parameters",
    }


def apply_under_relaxation(
    previous: Mapping[str, float] | None,
    proposed: Mapping[str, float],
    omega: float,
) -> dict[str, float]:
    if previous is None or omega == 1.0:
        return {key: float(value) for key, value in proposed.items()}
    relaxed: dict[str, float] = {}
    for key, value in proposed.items():
        if key not in previous:
            relaxed[key] = float(value)
        else:
            relaxed[key] = float(previous[key]) + float(omega) * (
                float(value) - float(previous[key])
            )
    return relaxed
