"""Built-in cited read-only 3-tier thermal limits and safety margins (M4-T12).

Tiers: Normal Operating (default active), Design-Basis Accident, and
Melting/Boiling/Freezing. Limit values are read from
data/thermal_hydraulics/limits/thermal_limits.json. Catalog melting points are
the values already stored on the M2 material records. DNBR and MCPR limits are
selected through M4-T11 chf.select_thermal_limit and are not reimplemented.

Margin definition (difference divided by the limit):
- Upper-bound temperature limit: difference = T_limit - T_value;
  percent_margin = difference / T_limit, with temperatures in Kelvin.
- Lower-bound freezing limit: difference = T_value - T_limit;
  percent_margin = difference / T_limit.
- DNBR and MCPR are lower bounds: difference = value - limit;
  percent_margin = difference / limit.
A positive margin means the evaluated value is on the safe side of the limit.

Missing cited limits are reported as data gaps. Values are not invented.
User overrides on built-in materials are rejected.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from physics.materials.catalog import load_material
from physics.thermal_hydraulics.chf import (
    LimitSelectionError,
    evaluate_limit_status,
    select_thermal_limit,
)
from physics.thermal_hydraulics.conduction import RadialConductionResult
from physics.thermal_hydraulics.coolant_properties import (
    SaturationNotApplicableError,
    resolve_coolant_id,
    saturation_temperature_K,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LIMITS_PATH = REPO_ROOT / "data" / "thermal_hydraulics" / "limits" / "thermal_limits.json"

TIER_NORMAL = "normal_operating"
TIER_DBA = "design_basis_accident"
TIER_MELT = "melting_boiling_freezing"
TIERS = (TIER_NORMAL, TIER_DBA, TIER_MELT)
DEFAULT_ACTIVE_TIER = TIER_NORMAL

LIMITS_ID = "THERMAL-LIMITS-3-TIER"


class ThermalLimitError(ValueError):
    """Raised when a thermal-limit request is invalid."""


class LimitOverrideError(ThermalLimitError):
    """Raised when a user override of a built-in cited limit is rejected."""


@lru_cache(maxsize=1)
def load_thermal_limits() -> dict[str, Any]:
    """Load the built-in cited 3-tier thermal-limit record."""
    record = json.loads(LIMITS_PATH.read_text(encoding="utf-8"))
    if record.get("record_type") != "thermal_limits_3_tier":
        raise ThermalLimitError("thermal limits record_type is not thermal_limits_3_tier")
    if record.get("default_active_tier") != DEFAULT_ACTIVE_TIER:
        raise ThermalLimitError("default active tier must be normal_operating")
    if record.get("read_only") is not True:
        raise ThermalLimitError("built-in thermal limits must be read-only")
    return record


def _materials_by_id() -> dict[str, dict[str, Any]]:
    return {item["material_id"]: item for item in load_thermal_limits()["materials"]}


def list_th_materials() -> tuple[str, ...]:
    """Material identifiers that carry a 3-tier thermal-limit record."""
    return tuple(item["material_id"] for item in load_thermal_limits()["materials"])


def select_active_tier(selection: Any = None) -> str:
    """Select a built-in tier. Default active tier is Normal Operating.

    Free numeric entry is rejected, matching the M4-T11 limit-selection pattern.
    """
    if selection is None:
        return DEFAULT_ACTIVE_TIER
    if isinstance(selection, (int, float)) and not isinstance(selection, bool):
        raise LimitSelectionError(
            "free numeric thermal-limit entry is rejected; select a built-in tier identifier"
        )
    if not isinstance(selection, str) or selection not in TIERS:
        raise LimitSelectionError(
            f"unknown thermal-limit tier {selection!r}; built-in tiers: {list(TIERS)}"
        )
    return selection


def reject_limit_override(material_id: str, override: Any) -> None:
    """Reject any user override of a built-in cited limit on a catalog material."""
    if material_id not in _materials_by_id():
        raise ThermalLimitError(f"unknown TH material {material_id!r}")
    raise LimitOverrideError(
        f"user override of built-in cited thermal limits is rejected for {material_id!r}; "
        f"received {override!r}"
    )


def material_limit_record(material_id: str) -> dict[str, Any]:
    """Return the 3-tier record for one TH material."""
    records = _materials_by_id()
    if material_id not in records:
        raise ThermalLimitError(
            f"unknown TH material {material_id!r}; known: {sorted(records)}"
        )
    return records[material_id]


def hover_note_for_limit(limit: Mapping[str, Any]) -> str:
    """Citation text for the hover note of one limit."""
    note = limit.get("hover_note")
    if isinstance(note, str) and note.strip():
        return note
    citation = str(limit.get("source_citation", "")).strip()
    page = str(limit.get("source_page_or_table", "")).strip()
    if not citation or not page:
        raise ThermalLimitError("every limit must carry a citation and page or table reference")
    return f"{citation}; {page}"


def _finite_temperature(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise ThermalLimitError(
            f"{name} must be a positive finite temperature in Kelvin, got {value}"
        )
    return value


def compute_temperature_margin(
    value_K: float,
    limit_K: float,
    *,
    bound: str,
) -> dict[str, Any]:
    """Temperature margin with difference and percentage.

    Upper bound: difference = T_limit - T_value; percent = difference / T_limit.
    Lower bound (freezing): difference = T_value - T_limit; percent = difference / T_limit.
    """
    t_val = _finite_temperature("value_K", value_K)
    t_lim = _finite_temperature("limit_K", limit_K)
    if bound == "upper":
        difference = t_lim - t_val
    elif bound == "lower":
        difference = t_val - t_lim
    else:
        raise ThermalLimitError(f"bound must be 'upper' or 'lower', got {bound!r}")
    percent = difference / t_lim
    return {
        "value_K": t_val,
        "limit_K": t_lim,
        "bound": bound,
        "difference_K": difference,
        "percent_margin": percent,
        "percent_definition": "difference divided by the limit",
        "meets_limit": difference >= 0.0,
        "unit": "K",
    }


def compute_ratio_margin(value: float, limit: float) -> dict[str, Any]:
    """DNBR or MCPR margin. Both metrics are lower bounds.

    difference = value - limit; percent_margin = difference / limit.
    """
    value = float(value)
    limit = float(limit)
    if not math.isfinite(value) or not math.isfinite(limit) or limit <= 0.0:
        raise ThermalLimitError("DNBR/MCPR value and limit must be finite and the limit positive")
    difference = value - limit
    return {
        "value": value,
        "limit": limit,
        "bound": "lower",
        "difference": difference,
        "percent_margin": difference / limit,
        "percent_definition": "difference divided by the limit",
        "meets_limit": difference >= 0.0,
    }


def _resolve_limit_value_K(
    limit: Mapping[str, Any],
    *,
    material_id: str,
    pressure_Pa: float | None,
) -> tuple[float | None, list[str], bool]:
    notes: list[str] = []
    usable = True
    if limit.get("estimate"):
        usable = False
        notes.append(
            f"{limit['limit_id']}: cited value is marked as an estimate and is not "
            "usable for final margins"
        )
    if limit.get("citation_incomplete"):
        usable = False
        notes.append(
            f"{limit['limit_id']}: melting or sublimation citation is incomplete and is not "
            "usable for final margins"
        )
    if limit.get("pressure_dependent"):
        if pressure_Pa is None:
            notes.append(
                f"{limit['limit_id']}: pressure_Pa is required for the saturation boiling limit"
            )
            return None, notes, False
        coolant_id = resolve_coolant_id(material_id)
        try:
            sat = saturation_temperature_K(coolant_id, float(pressure_Pa))
        except (SaturationNotApplicableError, ValueError) as exc:
            notes.append(f"{limit['limit_id']}: saturation temperature unavailable ({exc})")
            return None, notes, False
        if sat.value is None:
            notes.append(f"{limit['limit_id']}: M4-T04 saturation temperature is unavailable")
            return None, notes, False
        if sat.out_of_validity_range or not sat.usable_for_final_margins:
            usable = False
            notes.append(
                f"{limit['limit_id']}: M4-T04 saturation temperature is outside a cited "
                "validity range or is not usable for final margins"
            )
        notes.append(
            f"{limit['limit_id']}: boiling limit is saturation temperature "
            f"{sat.value} K at {float(pressure_Pa)} Pa from M4-T04"
        )
        return float(sat.value), notes, usable
    value = limit.get("value_K")
    if value is None:
        notes.append(f"{limit['limit_id']}: cited numeric limit is unavailable")
        return None, notes, False
    return float(value), notes, usable


def evaluate_material_tier(
    material_id: str,
    temperature_K: float,
    *,
    tier: Any = None,
    pressure_Pa: float | None = None,
    allow_override: Any = None,
) -> dict[str, Any]:
    """Evaluate one material temperature against the selected built-in tier."""
    if allow_override is not None:
        reject_limit_override(material_id, allow_override)
    active = select_active_tier(tier)
    record = material_limit_record(material_id)
    tier_record = record["tiers"][active]
    temperature_K = _finite_temperature("temperature_K", temperature_K)
    results: list[dict[str, Any]] = []
    data_gaps: list[dict[str, Any]] = []
    notes: list[str] = []
    usable = True

    if tier_record["status"] == "data_gap" and not tier_record["limits"]:
        data_gaps.append(
            {
                "material_id": material_id,
                "tier": active,
                "status": "data_gap",
                "reason": tier_record["reason"],
            }
        )
        usable = False
    else:
        if tier_record["status"] in {"data_gap", "partial"}:
            data_gaps.append(
                {
                    "material_id": material_id,
                    "tier": active,
                    "status": tier_record["status"],
                    "reason": tier_record["reason"],
                }
            )
            usable = False
        for limit in tier_record["limits"]:
            hover = hover_note_for_limit(limit)
            limit_K, resolve_notes, resolve_usable = _resolve_limit_value_K(
                limit, material_id=material_id, pressure_Pa=pressure_Pa
            )
            notes.extend(resolve_notes)
            if not resolve_usable:
                usable = False
            item: dict[str, Any] = {
                "limit_id": limit["limit_id"],
                "kind": limit["kind"],
                "bound": limit["bound"],
                "hover_note": hover,
                "source_citation": limit["source_citation"],
                "source_page_or_table": limit["source_page_or_table"],
                "read_only": True,
            }
            if limit.get("estimate"):
                item["estimate"] = True
            if limit.get("citation_incomplete"):
                item["citation_incomplete"] = True
            if limit_K is None:
                item["status"] = "unavailable"
                item["margin"] = None
                usable = False
            else:
                margin = compute_temperature_margin(
                    temperature_K, limit_K, bound=str(limit["bound"])
                )
                item["status"] = "evaluated"
                item["limit_K"] = limit_K
                item["margin"] = margin
            results.append(item)

    catalog = load_material(material_id)
    return {
        "material_id": material_id,
        "th_role": record["th_role"],
        "active_tier": active,
        "default_active_tier": DEFAULT_ACTIVE_TIER,
        "temperature_K": temperature_K,
        "tier_status": tier_record["status"],
        "limits": results,
        "related_criteria": list(record.get("related_criteria", [])),
        "data_gaps": data_gaps,
        "usable_for_final_margins": usable and not data_gaps,
        "read_only": True,
        "catalog_material_id": catalog["material_id"],
        "notes": notes,
        "correlation_id": LIMITS_ID,
    }


def evaluate_dnbr_mcpr_margin(
    value: float | None,
    selection: Any,
) -> dict[str, Any]:
    """DNBR or MCPR margin using the M4-T11 built-in cited limit selection."""
    limit_record = select_thermal_limit(selection)
    status = evaluate_limit_status(value, limit_record)
    margin = None
    if value is not None:
        margin = compute_ratio_margin(float(value), float(limit_record["limit"]))
    return {
        "limit_id": limit_record["limit_id"],
        "metric": limit_record["metric"],
        "limit": limit_record["limit"],
        "citation": limit_record["citation"],
        "hover_note": limit_record["citation"],
        "citation_status": limit_record["citation_status"],
        "status": status,
        "margin": margin,
        "reuse": "physics.thermal_hydraulics.chf.select_thermal_limit",
    }


def margins_from_radial_conduction(
    result: RadialConductionResult,
    *,
    fuel_material_id: str,
    clad_material_id: str,
    tier: Any = None,
    pressure_Pa: float | None = None,
) -> dict[str, Any]:
    """Margins from M4-T10 fuel and clad temperatures.

    Fuel uses fuel_center_K. Clad uses the higher of clad_inner_K and clad_outer_K
    when both are present, otherwise the available clad temperature.
    """
    active = select_active_tier(tier)
    fuel = evaluate_material_tier(
        fuel_material_id,
        result.fuel_center_K,
        tier=active,
        pressure_Pa=pressure_Pa,
    )
    clad_temps = [t for t in (result.clad_inner_K, result.clad_outer_K) if t is not None]
    if not clad_temps:
        raise ThermalLimitError("radial conduction result has no clad temperature")
    clad_T = max(clad_temps)
    clad = evaluate_material_tier(
        clad_material_id,
        clad_T,
        tier=active,
        pressure_Pa=pressure_Pa,
    )
    usable = (
        bool(result.usable_for_final_margins)
        and bool(fuel["usable_for_final_margins"])
        and bool(clad["usable_for_final_margins"])
    )
    return {
        "active_tier": active,
        "fuel_center_K": result.fuel_center_K,
        "clad_temperature_K": clad_T,
        "fuel": fuel,
        "clad": clad,
        "usable_for_final_margins": usable,
        "conduction_usable_for_final_margins": result.usable_for_final_margins,
    }


def list_data_gaps() -> list[dict[str, Any]]:
    """Cited-limit data gaps recorded on the built-in record."""
    return list(load_thermal_limits()["data_gaps"])
