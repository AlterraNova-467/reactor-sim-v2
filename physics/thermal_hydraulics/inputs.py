"""Explicit thermal-hydraulics design inputs and input-completeness checks (M4-T03).

The design schema (docs/schemas/design.schema.json, thermal_hydraulics) accepts optional,
explicit user-declared inputs for natural-circulation loop geometry, form-loss
coefficients, fuel-clad gap fill-gas state, channel surface roughness and thermal
radiation emissivity. None of these inputs has a default value in the schema or in code.

Dependent thermal-hydraulics calculations call require_th_inputs(...) (or the named
wrappers) before running. When a required explicit input is absent the calculation is
blocked with MissingTHInputError, which lists every missing field. Nothing is defaulted,
inferred or substituted (M4 ticket plan M4-T03; approved correlation records
NC-LOOP-MOMENTUM-BALANCE, F8-IDELCHIK-1994-FORM-LOSSES and GAP-CONDUCTANCE-CTF).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from typing import Any

TH_SECTION = "thermal_hydraulics"

NATURAL_CIRCULATION_LOOP = "thermal_hydraulics.natural_circulation_loop"
FORM_LOSS_COEFFICIENTS = "thermal_hydraulics.form_loss_coefficients"
GAP_FILL_GAS = "thermal_hydraulics.gap_fill_gas"
SURFACE_ROUGHNESS = "thermal_hydraulics.surface_roughness_m"
EMISSIVITY = "thermal_hydraulics.emissivity"

# Required explicit inputs per dependent calculation. Field paths are dotted design paths.
# Loop elevation difference is satisfied by delta_z_m, or by both hot_leg_height_m and
# cold_leg_height_m (checked separately in _loop_elevation_missing).
CALCULATION_REQUIRED_INPUTS: dict[str, tuple[str, ...]] = {
    "natural_circulation_loop_balance": (
        NATURAL_CIRCULATION_LOOP,
        NATURAL_CIRCULATION_LOOP + ".segments",
    ),
    "form_losses": (FORM_LOSS_COEFFICIENTS,),
    "fuel_clad_gap_conductance": (
        GAP_FILL_GAS,
        GAP_FILL_GAS + ".gas_species",
        GAP_FILL_GAS + ".cold_fill_pressure_MPa",
        GAP_FILL_GAS + ".fill_temperature_K",
        GAP_FILL_GAS + ".fuel_surface_roughness_m",
        GAP_FILL_GAS + ".clad_surface_roughness_m",
        GAP_FILL_GAS + ".fuel_emissivity",
        GAP_FILL_GAS + ".clad_emissivity",
    ),
    "rough_wall_friction": (SURFACE_ROUGHNESS,),
    "thermal_radiation": (EMISSIVITY,),
}

_SEGMENT_REQUIRED = ("length_m", "hydraulic_diameter_m", "flow_area_m2", "elevation_change_m")
_FORM_LOSS_REQUIRED = ("location", "K")


class MissingTHInputError(ValueError):
    """Raised when an explicit TH input required by a requested calculation is absent."""

    def __init__(self, calculation: str, missing_fields: Iterable[str]) -> None:
        self.calculation = calculation
        self.missing_fields = tuple(missing_fields)
        listed = ", ".join(self.missing_fields)
        super().__init__(
            f"MissingTHInputError: calculation {calculation!r} is blocked because required "
            f"explicit thermal-hydraulics design inputs are missing: {listed}. "
            "Missing inputs are never defaulted; declare them explicitly in the design."
        )


def _lookup(design: Mapping[str, Any], dotted: str) -> tuple[bool, Any]:
    node: Any = design
    for key in dotted.split("."):
        if not isinstance(node, Mapping) or key not in node:
            return False, None
        node = node[key]
    if node is None:
        return False, None
    return True, node


def _is_finite_number(value: Any) -> bool:
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and math.isfinite(float(value))
    )


def _loop_elevation_missing(loop: Mapping[str, Any]) -> list[str]:
    if "delta_z_m" in loop and _is_finite_number(loop["delta_z_m"]):
        return []
    missing = []
    for key in ("hot_leg_height_m", "cold_leg_height_m"):
        if key not in loop or not _is_finite_number(loop[key]):
            missing.append(f"{NATURAL_CIRCULATION_LOOP}.{key}")
    if missing:
        return [
            (
                f"{NATURAL_CIRCULATION_LOOP}.delta_z_m (or both "
                f"{NATURAL_CIRCULATION_LOOP}.hot_leg_height_m and "
                f"{NATURAL_CIRCULATION_LOOP}.cold_leg_height_m)"
            )
        ]
    return []


def missing_th_inputs(
    design: Mapping[str, Any],
    calculation: str,
    *,
    extra_required: Iterable[str] = (),
) -> list[str]:
    """Return the list of missing explicit input paths for a calculation (empty if complete)."""
    if calculation not in CALCULATION_REQUIRED_INPUTS:
        raise KeyError(
            f"Unknown TH calculation {calculation!r}; known: {sorted(CALCULATION_REQUIRED_INPUTS)}"
        )
    missing: list[str] = []
    for path in (*CALCULATION_REQUIRED_INPUTS[calculation], *tuple(extra_required)):
        present, value = _lookup(design, path)
        if not present or (isinstance(value, list | dict) and len(value) == 0):
            missing.append(path)

    if calculation == "natural_circulation_loop_balance":
        present, loop = _lookup(design, NATURAL_CIRCULATION_LOOP)
        if present and isinstance(loop, Mapping):
            missing.extend(_loop_elevation_missing(loop))
            segments = loop.get("segments")
            if isinstance(segments, list):
                for idx, seg in enumerate(segments):
                    if not isinstance(seg, Mapping):
                        missing.append(f"{NATURAL_CIRCULATION_LOOP}.segments[{idx}]")
                        continue
                    for key in _SEGMENT_REQUIRED:
                        if key not in seg or not _is_finite_number(seg[key]):
                            missing.append(f"{NATURAL_CIRCULATION_LOOP}.segments[{idx}].{key}")
    elif calculation == "form_losses":
        present, losses = _lookup(design, FORM_LOSS_COEFFICIENTS)
        if present and isinstance(losses, list):
            for idx, item in enumerate(losses):
                if not isinstance(item, Mapping):
                    missing.append(f"{FORM_LOSS_COEFFICIENTS}[{idx}]")
                    continue
                for key in _FORM_LOSS_REQUIRED:
                    if key not in item or (key == "K" and not _is_finite_number(item[key])):
                        missing.append(f"{FORM_LOSS_COEFFICIENTS}[{idx}].{key}")
                if not (item.get("citation") or item.get("label")):
                    missing.append(
                        f"{FORM_LOSS_COEFFICIENTS}[{idx}].citation (or label)"
                    )
    return missing


def require_th_inputs(
    design: Mapping[str, Any],
    calculation: str,
    *,
    extra_required: Iterable[str] = (),
) -> dict[str, Any]:
    """Return the explicit TH inputs for a calculation, or raise MissingTHInputError.

    extra_required lists additional dotted paths a caller needs (for example a specific
    form-loss location). No default is ever supplied for a missing input.
    """
    missing = missing_th_inputs(design, calculation, extra_required=extra_required)
    if missing:
        raise MissingTHInputError(calculation, missing)
    th = design[TH_SECTION]
    return {k: v for k, v in th.items()}


def require_natural_circulation_loop(design: Mapping[str, Any]) -> dict[str, Any]:
    """Return the explicit natural-circulation loop geometry or raise MissingTHInputError."""
    require_th_inputs(design, "natural_circulation_loop_balance")
    return dict(design[TH_SECTION]["natural_circulation_loop"])


def require_form_loss_coefficients(
    design: Mapping[str, Any],
    locations: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """Return explicit form-loss K coefficients or raise MissingTHInputError.

    When locations is given, every named location must have an explicit K entry.
    """
    require_th_inputs(design, "form_losses")
    losses = list(design[TH_SECTION]["form_loss_coefficients"])
    declared = {str(item["location"]) for item in losses}
    missing = [f"{FORM_LOSS_COEFFICIENTS}[location={loc}]" for loc in locations if loc not in declared]
    if missing:
        raise MissingTHInputError("form_losses", missing)
    return [dict(item) for item in losses]


def require_gap_fill_gas(design: Mapping[str, Any]) -> dict[str, Any]:
    """Return the explicit fuel-clad gap fill-gas state or raise MissingTHInputError."""
    require_th_inputs(design, "fuel_clad_gap_conductance")
    return dict(design[TH_SECTION]["gap_fill_gas"])


def require_surface_roughness_m(design: Mapping[str, Any]) -> float:
    """Return the explicit channel surface roughness in m or raise MissingTHInputError."""
    require_th_inputs(design, "rough_wall_friction")
    return float(design[TH_SECTION]["surface_roughness_m"])


def require_emissivity(design: Mapping[str, Any]) -> float:
    """Return the explicit thermal radiation emissivity or raise MissingTHInputError."""
    require_th_inputs(design, "thermal_radiation")
    return float(design[TH_SECTION]["emissivity"])
