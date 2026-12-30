"""Thermodynamic cycle then working-fluid selection (M4-T17)."""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

from physics.power_conversion.air_properties import AIR_FLUID_ID, is_air_identifier
from physics.power_conversion.errors import (
    CycleSelectionError,
    IncompatibleCycleFluidError,
    MissingPowerConversionInputError,
)
from physics.power_conversion.orc import is_orc_identifier, resolve_orc_fluid_id
from physics.thermal_hydraulics.coolant_properties import (
    BLOCKED_COOLANTS,
    UnknownCoolantError,
    resolve_coolant_id,
)

_ROOT = Path(__file__).resolve().parents[2]
_COMPAT_PATH = _ROOT / "data" / "power_conversion" / "cycle_fluid_compatibility.json"

CYCLE_ALIASES = {
    "rankine_steam": "rankine_steam",
    "rankine": "rankine_steam",
    "steam_rankine": "rankine_steam",
    "brayton_gas": "brayton_gas",
    "brayton": "brayton_gas",
    "brayton_sco2_simple": "brayton_sco2_simple",
    "sco2_simple": "brayton_sco2_simple",
    "brayton_sco2_recuperated": "brayton_sco2_recuperated",
    "sco2_recuperated": "brayton_sco2_recuperated",
    "combined_indirect": "combined_indirect",
    "combined": "combined_indirect",
    "indirect": "combined_indirect",
    "combined_cycle": "combined_cycle",
}


@cache
def compatibility_record() -> dict[str, Any]:
    return json.loads(_COMPAT_PATH.read_text(encoding="utf-8"))


def supported_cycles() -> tuple[str, ...]:
    return tuple(compatibility_record()["cycles"])


def select_thermodynamic_cycle(cycle: Any) -> str:
    """Select the thermodynamic cycle. This selection is required first."""
    if cycle is None or (isinstance(cycle, str) and not cycle.strip()):
        raise MissingPowerConversionInputError(
            "cycle_selection", ["power_conversion.thermodynamic_cycle"]
        )
    if not isinstance(cycle, str):
        raise CycleSelectionError(
            f"thermodynamic_cycle must be a string identifier, got {type(cycle).__name__}"
        )
    key = cycle.strip().lower()
    if key not in CYCLE_ALIASES:
        raise CycleSelectionError(
            f"unknown thermodynamic cycle {cycle!r}; select one of {list(supported_cycles())}"
        )
    return CYCLE_ALIASES[key]


def _canonical_fluid(fluid: Any, field: str) -> str:
    if fluid is None or (isinstance(fluid, str) and not str(fluid).strip()):
        raise MissingPowerConversionInputError("cycle_selection", [field])
    if not isinstance(fluid, str):
        raise CycleSelectionError(f"{field} must be a string identifier, got {type(fluid).__name__}")
    if is_air_identifier(fluid):
        return AIR_FLUID_ID
    if is_orc_identifier(fluid):
        return resolve_orc_fluid_id(fluid)
    try:
        return resolve_coolant_id(fluid)
    except UnknownCoolantError as exc:
        raise CycleSelectionError(str(exc)) from exc
    except Exception as exc:
        # FLiBe-UF4 raises SourceCoefficientsUnavailableError from resolve_coolant_id
        raise CycleSelectionError(str(exc)) from exc


def select_working_fluid(cycle: Any, fluid: Any) -> str:
    """Validate the working fluid against the already selected cycle."""
    selected_cycle = select_thermodynamic_cycle(cycle)
    cid = _canonical_fluid(fluid, "power_conversion.working_fluid")
    allowed = compatibility_record()["cycles"][selected_cycle]["working_fluids"]
    if cid not in allowed:
        raise IncompatibleCycleFluidError(
            f"working fluid {cid!r} is incompatible with cycle {selected_cycle!r}; "
            f"compatible fluids: {allowed}"
        )
    return cid


def select_primary_fluid(cycle: Any, fluid: Any) -> str | None:
    """Primary reactor fluid for combined/indirect cycles."""
    selected_cycle = select_thermodynamic_cycle(cycle)
    record = compatibility_record()["cycles"][selected_cycle]
    if not record["requires_primary_fluid"]:
        if fluid is None:
            return None
        return _canonical_fluid(fluid, "power_conversion.primary_fluid")
    cid = _canonical_fluid(fluid, "power_conversion.primary_fluid")
    if cid in BLOCKED_COOLANTS:
        raise CycleSelectionError(f"primary fluid {cid!r} is blocked")
    allowed = record["primary_fluids"]
    if cid not in allowed:
        raise IncompatibleCycleFluidError(
            f"primary fluid {cid!r} is incompatible with cycle {selected_cycle!r}; "
            f"compatible primary fluids: {allowed}"
        )
    return cid


def select_combined_cycle_fluids(
    cycle: Any,
    topping_fluid: Any,
    bottoming_fluid: Any,
) -> dict[str, Any]:
    """Select a Combined Cycle topping/bottoming pair. Distinct from combined_indirect."""
    selected_cycle = select_thermodynamic_cycle(cycle)
    if selected_cycle != "combined_cycle":
        raise CycleSelectionError(
            f"combined-cycle fluid selection requires thermodynamic_cycle 'combined_cycle', "
            f"got {selected_cycle!r}"
        )
    record = compatibility_record()["cycles"][selected_cycle]
    topping = _canonical_fluid(topping_fluid, "power_conversion.topping_fluid")
    bottoming = _canonical_fluid(bottoming_fluid, "power_conversion.bottoming_fluid")
    allowed_top = list(record["topping_fluids"])
    allowed_bot = list(record["bottoming_fluids"])
    if topping not in allowed_top:
        raise IncompatibleCycleFluidError(
            f"topping fluid {topping!r} is incompatible with cycle {selected_cycle!r}; "
            f"compatible topping fluids: {allowed_top}"
        )
    if bottoming not in allowed_bot:
        raise IncompatibleCycleFluidError(
            f"bottoming fluid {bottoming!r} is incompatible with cycle {selected_cycle!r}; "
            f"compatible bottoming fluids: {allowed_bot}"
        )
    return {
        "thermodynamic_cycle": selected_cycle,
        "working_fluid": topping,
        "topping_fluid": topping,
        "bottoming_fluid": bottoming,
        "primary_fluid": None,
        "recuperated": bool(record["recuperated"]),
        "requires_primary_fluid": bool(record["requires_primary_fluid"]),
        "citation": compatibility_record()["source_citation"],
        "selection_order": list(record.get("selection_order") or compatibility_record()["selection_order"]),
    }


def select_cycle_and_fluid(
    cycle: Any,
    fluid: Any,
    *,
    primary_fluid: Any = None,
    topping_fluid: Any = None,
    bottoming_fluid: Any = None,
) -> dict[str, Any]:
    """Require cycle first, then working fluid. Incompatible pairs are rejected."""
    selected_cycle = select_thermodynamic_cycle(cycle)
    if selected_cycle == "combined_cycle":
        topping = topping_fluid if topping_fluid is not None else fluid
        return select_combined_cycle_fluids(selected_cycle, topping, bottoming_fluid)
    working = select_working_fluid(selected_cycle, fluid)
    primary = select_primary_fluid(selected_cycle, primary_fluid)
    record = compatibility_record()["cycles"][selected_cycle]
    return {
        "thermodynamic_cycle": selected_cycle,
        "working_fluid": working,
        "primary_fluid": primary,
        "recuperated": bool(record["recuperated"]),
        "requires_primary_fluid": bool(record["requires_primary_fluid"]),
        "citation": compatibility_record()["source_citation"],
        "selection_order": list(compatibility_record()["selection_order"]),
    }
