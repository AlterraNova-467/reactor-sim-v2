"""OpenMC material conversion from M2 catalog records, density correlations, and S(a,b) tables (M3-T04)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import openmc

from physics.materials.density import (
    DensityEvaluation,
    OutOfBoundsPolicy,
    evaluate_material_density,
)
from physics.materials.isotopics import fresh_enriched_uranium_wt_pct
from physics.materials.sab import resolve_sab_tables
from physics.neutronics.soluble_boron import apply_soluble_boron_to_material

NUCLIDE_TOKEN_RE = re.compile(r"^[A-Z][a-z]?[0-9]{1,3}(?:_m[0-9]+)?$")


@dataclass(frozen=True)
class BuiltMaterialRecord:
    material_id: str
    openmc_material: openmc.Material
    temperature_K: float
    pressure_MPa: float
    density_g_cm3: float
    sab_tables: tuple[str, ...]
    density_evaluation: DensityEvaluation


def _percent_type(basis: str) -> str:
    b = basis.strip().lower()
    if b in ("wt%", "wo", "weight"):
        return "wo"
    if b in ("at%", "ao", "atom"):
        return "ao"
    raise ValueError(f"Unsupported composition basis {basis!r}; expected 'wt%' or 'at%'")


def _default_pressure_mpa(record: dict[str, Any]) -> float:
    nom_p = record.get("nominal_pressure_MPa")
    if isinstance(nom_p, dict) and isinstance(nom_p.get("value"), int | float):
        return float(nom_p["value"])
    p_range = record.get("valid_pressure_range_MPa")
    if isinstance(p_range, list) and len(p_range) == 2:
        lo, hi = float(p_range[0]), float(p_range[1])
        if lo <= 0.101325 <= hi:
            return 0.101325
        return lo
    return 0.101325


def build_openmc_material(
    record: dict[str, Any],
    *,
    available_sab_tables: set[str] | frozenset[str],
    library_name: str,
    temp_K: float | None = None,
    pressure_MPa: float | None = None,
    enrichment_wt_pct: float | None = None,
    density_policy: OutOfBoundsPolicy = "warn",
    manual_density_g_cm3: float | None = None,
    density_scale: float | None = None,
    soluble_boron_ppm: float | None = None,
) -> BuiltMaterialRecord:
    """Convert a catalog material JSON record into an OpenMC Material.

    - Evaluates density at (temp_K, pressure_MPa) via M2 density correlations.
    - Attaches every required S(alpha,beta) table; blocks with MissingThermalScatteringError
      if any required table is absent from the active nuclear data library.
    """
    material_id = str(record["material_id"])
    t_val = float(record["nominal_temp_K"]["value"]) if temp_K is None else float(temp_K)
    p_val = _default_pressure_mpa(record) if pressure_MPa is None else float(pressure_MPa)

    density_eval = evaluate_material_density(
        record,
        t_val,
        p_val,
        policy=density_policy,
        manual_density_g_cm3=manual_density_g_cm3,
    )
    if density_eval.cancelled or density_eval.density_g_cm3 is None:
        raise ValueError(f"Density evaluation cancelled for material {material_id!r}")

    sab_tables = resolve_sab_tables(
        record,
        set(available_sab_tables),
        library_name=library_name,
    )

    effective_density = float(density_eval.density_g_cm3)
    if density_scale is not None:
        scale_val = float(density_scale)
        if not (0.0 < scale_val <= 10.0):
            raise ValueError(
                f"density_scale for material {material_id!r} must be in (0, 10], got {density_scale!r}"
            )
        effective_density = effective_density * scale_val

    mat = openmc.Material(name=material_id)
    mat.temperature = t_val
    mat.set_density("g/cm3", effective_density)

    comp = record["isotopics_or_composition"]
    default_basis = str(comp.get("basis", "wt%"))
    entries = comp.get("entries", [])
    if not entries:
        raise ValueError(f"Material {material_id!r} has no composition entries")

    for entry in entries:
        frac = float(entry["fraction"])
        if frac <= 0.0:
            continue
        ptype = _percent_type(str(entry.get("basis", default_basis)))
        if entry.get("nuclide"):
            mat.add_nuclide(str(entry["nuclide"]), frac, percent_type=ptype)
        else:
            constituent = str(entry["constituent"])
            if constituent == "U" and enrichment_wt_pct is not None and ptype == "wo":
                vec = fresh_enriched_uranium_wt_pct(float(enrichment_wt_pct))
                for nuc, pct in vec.fractions.items():
                    mat.add_nuclide(nuc, frac * (pct / 100.0), percent_type="wo")
            elif NUCLIDE_TOKEN_RE.match(constituent):
                mat.add_nuclide(constituent, frac, percent_type=ptype)
            else:
                mat.add_element(constituent, frac, percent_type=ptype)

    for table in sab_tables:
        mat.add_s_alpha_beta(table)

    if soluble_boron_ppm is not None and float(soluble_boron_ppm) > 0.0:
        apply_soluble_boron_to_material(mat, float(soluble_boron_ppm))

    return BuiltMaterialRecord(
        material_id=material_id,
        openmc_material=mat,
        temperature_K=t_val,
        pressure_MPa=p_val,
        density_g_cm3=effective_density,
        sab_tables=tuple(sab_tables),
        density_evaluation=density_eval,
    )
