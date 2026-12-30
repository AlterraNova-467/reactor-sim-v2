"""OpenMC material conversion from M2 catalog records, density correlations, and S(a,b) tables (M3-T04)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import openmc
import openmc.data

from physics.materials.catalog import load_material
from physics.materials.density import (
    DensityEvaluation,
    OutOfBoundsPolicy,
    evaluate_material_density,
)
from physics.materials.isotopics import (
    IsotopicVector,
    fresh_enriched_uranium_wt_pct,
    load_isotopic_preset,
)
from physics.materials.sab import resolve_sab_tables
from physics.neutronics.soluble_boron import apply_soluble_boron_to_material

NUCLIDE_TOKEN_RE = re.compile(r"^[A-Z][a-z]?[0-9]{1,3}(?:_m[0-9]+)?$")
ALLOWED_PU_PRESETS = frozenset({"mox_pu_fuel_grade", "mox_pu_power_grade"})


class MissingIsotopicVectorError(ValueError):
    """Raised when an element with no natural isotopes is requested without a cited vector."""


class CatalogRangeError(ValueError):
    """Raised when a configurable isotopic parameter is outside the cited catalog range."""


@dataclass(frozen=True)
class BuiltMaterialRecord:
    material_id: str
    openmc_material: openmc.Material
    temperature_K: float
    pressure_MPa: float
    density_g_cm3: float
    sab_tables: tuple[str, ...]
    density_evaluation: DensityEvaluation
    isotopics_provenance: dict[str, Any] = field(default_factory=dict)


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


def _catalog_property(record: dict[str, Any], key: str) -> dict[str, Any] | None:
    props = record.get("thermophysical_properties")
    if not isinstance(props, dict):
        return None
    item = props.get(key)
    return item if isinstance(item, dict) else None


def _catalog_range(record: dict[str, Any], key: str) -> tuple[float, float] | None:
    item = _catalog_property(record, key)
    if item is None:
        return None
    value = item.get("value")
    if isinstance(value, list) and len(value) == 2:
        return (float(value[0]), float(value[1]))
    return None


def _element_expands_to_natural_isotopes(symbol: str) -> bool:
    expanded = list(openmc.Element(symbol).expand(100.0, percent_type="ao"))
    return bool(expanded)


def _resolve_pu_vector(
    *,
    pu_preset_id: str | None,
    pu_isotopics: dict[str, Any] | IsotopicVector | None,
) -> tuple[IsotopicVector, str]:
    if isinstance(pu_isotopics, IsotopicVector):
        return pu_isotopics, "user_imported_pu_vector"
    if isinstance(pu_isotopics, dict):
        basis = str(pu_isotopics.get("basis", "wt%"))
        fractions = {str(k): float(v) for k, v in dict(pu_isotopics["fractions"]).items()}
        citation = str(pu_isotopics.get("citation") or pu_isotopics.get("source") or "Imported Pu vector")
        return IsotopicVector(basis=basis, fractions=fractions, citation=citation), "user_imported_pu_vector"
    if pu_preset_id is None:
        raise MissingIsotopicVectorError(
            "Elemental Pu has no natural isotopes in OpenMC 0.16.0. Select a cited Pu vector "
            "preset ('mox_pu_fuel_grade' or 'mox_pu_power_grade') or supply a user-imported "
            "burned Pu vector before building the material."
        )
    preset = str(pu_preset_id)
    if preset not in ALLOWED_PU_PRESETS:
        raise MissingIsotopicVectorError(
            f"Unknown Pu vector preset {preset!r}; expected one of {sorted(ALLOWED_PU_PRESETS)}"
        )
    return load_isotopic_preset(preset), preset


def _add_scaled_vector(
    mat: openmc.Material,
    vector: IsotopicVector,
    element_fraction: float,
    entry_percent_type: str,
) -> None:
    target_basis = "wt%" if entry_percent_type == "wo" else "at%"
    converted = vector.to_basis(target_basis)
    for nuc, pct in converted.fractions.items():
        mat.add_nuclide(nuc, element_fraction * (pct / 100.0), percent_type=entry_percent_type)


def _apply_uranium_enrichment(
    mat: openmc.Material,
    uranium_fraction: float,
    enrichment_wt_pct: float,
    entry_percent_type: str,
) -> dict[str, Any]:
    vec_wt = fresh_enriched_uranium_wt_pct(float(enrichment_wt_pct))
    _add_scaled_vector(mat, vec_wt, uranium_fraction, entry_percent_type)
    return {
        "enrichment_wt_pct": float(enrichment_wt_pct),
        "uranium_vector_basis": "wt%" if entry_percent_type == "wo" else "at%",
        "citation": vec_wt.citation,
    }


def _li7_range_for_record(record: dict[str, Any]) -> tuple[float, float] | None:
    declared = _catalog_range(record, "li7_enrichment_range_at_pct")
    if declared is not None:
        return declared
    # FLiBe-UF4 fuel uses the same configurable FLiBe Li-7 range declared on coolant.flibe.
    if str(record.get("material_id")) == "fuel.flibe_uf4":
        return _catalog_range(load_material("coolant.flibe"), "li7_enrichment_range_at_pct")
    return None


def _apply_li7_enrichment(
    mat: openmc.Material,
    lithium_fraction: float,
    li7_enrichment_at_pct: float,
    entry_percent_type: str,
    record: dict[str, Any],
) -> dict[str, Any]:
    li7 = float(li7_enrichment_at_pct)
    bounds = _li7_range_for_record(record)
    if bounds is None:
        raise CatalogRangeError(
            f"Material {record.get('material_id')!r} has elemental Li but no cited "
            "li7_enrichment_range_at_pct; refusing to apply an uncited Li-7 enrichment"
        )
    lo, hi = bounds
    if not (lo <= li7 <= hi):
        raise CatalogRangeError(
            f"Li-7 enrichment {li7} at% is outside the cited catalog range [{lo}, {hi}] at% "
            f"for {record.get('material_id')!r}"
        )
    li6 = 100.0 - li7
    if li6 <= 0.0:
        raise CatalogRangeError(f"Li-7 enrichment {li7} at% leaves a non-positive Li-6 balance")
    range_prop = _catalog_property(record, "li7_enrichment_range_at_pct")
    if range_prop is None and str(record.get("material_id")) == "fuel.flibe_uf4":
        range_prop = _catalog_property(load_material("coolant.flibe"), "li7_enrichment_range_at_pct")
    citation = ""
    if isinstance(range_prop, dict):
        citation = str(range_prop.get("source_citation") or "")
        page = range_prop.get("source_page_or_table")
        if page:
            citation = f"{citation}; {page}" if citation else str(page)
    vec_at = IsotopicVector(
        basis="at%",
        fractions={"Li6": li6, "Li7": li7},
        citation=citation,
    )
    _add_scaled_vector(mat, vec_at, lithium_fraction, entry_percent_type)
    return {
        "li7_enrichment_at_pct": li7,
        "li6_at_pct": li6,
        "valid_range_at_pct": [lo, hi],
        "citation": vec_at.citation,
    }


def _d2o_purity_entries(
    record: dict[str, Any],
    d2o_purity_wt_pct: float,
) -> tuple[list[tuple[str, float, str]], dict[str, Any]]:
    purity = float(d2o_purity_wt_pct)
    range_record = record
    bounds = _catalog_range(record, "d2o_purity_range_wt_pct")
    if bounds is None:
        for companion_id in ("moderator.d2o", "reflector.d2o"):
            companion = load_material(companion_id)
            companion_bounds = _catalog_range(companion, "d2o_purity_range_wt_pct")
            if companion_bounds is not None:
                range_record = companion
                bounds = companion_bounds
                break
    if bounds is None:
        raise CatalogRangeError(
            f"Material {record.get('material_id')!r} has no cited d2o_purity_range_wt_pct"
        )
    lo, hi = bounds
    if not (lo <= purity <= hi):
        raise CatalogRangeError(
            f"D2O purity {purity} wt% is outside the cited catalog range [{lo}, {hi}] wt% "
            f"for {record.get('material_id')!r}"
        )

    d2o_h2 = None
    d2o_o = None
    for entry in record["isotopics_or_composition"]["entries"]:
        if entry.get("nuclide") == "H2":
            d2o_h2 = float(entry["fraction"])
        elif entry.get("constituent") == "O":
            d2o_o = float(entry["fraction"])
    if d2o_h2 is None or d2o_o is None:
        raise CatalogRangeError(
            f"Material {record.get('material_id')!r} D2O catalog vector is missing H2 or O"
        )

    h2o = load_material("coolant.h2o")
    h2o_h = None
    h2o_o = None
    for entry in h2o["isotopics_or_composition"]["entries"]:
        if entry.get("constituent") == "H":
            h2o_h = float(entry["fraction"])
        elif entry.get("constituent") == "O":
            h2o_o = float(entry["fraction"])
    if h2o_h is None or h2o_o is None:
        raise CatalogRangeError("coolant.h2o catalog vector is missing H or O")

    w_d2o = purity / 100.0
    w_h2o = 1.0 - w_d2o
    h2_wt = w_d2o * d2o_h2
    h1_wt = w_h2o * h2o_h
    o_wt = w_d2o * d2o_o + w_h2o * h2o_o
    entries = [("H2", h2_wt, "wo"), ("H1", h1_wt, "wo"), ("O", o_wt, "wo")]
    range_prop = _catalog_property(range_record, "d2o_purity_range_wt_pct") or {}
    citation_parts = [
        str(range_prop.get("source_citation") or ""),
        str(range_prop.get("source_page_or_table") or ""),
        str(record.get("source_citation") or ""),
        str(record.get("source_page_or_table") or ""),
        str(h2o.get("source_citation") or ""),
        str(h2o.get("source_page_or_table") or ""),
    ]
    provenance = {
        "d2o_purity_wt_pct": purity,
        "valid_range_wt_pct": [lo, hi],
        "range_material_id": str(range_record.get("material_id")),
        "h2_wt_pct": h2_wt,
        "h1_wt_pct": h1_wt,
        "o_wt_pct": o_wt,
        "citation": "; ".join(part for part in citation_parts if part),
    }
    return entries, provenance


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
    pu_preset_id: str | None = None,
    pu_isotopics: dict[str, Any] | IsotopicVector | None = None,
    li7_enrichment_at_pct: float | None = None,
    d2o_purity_wt_pct: float | None = None,
) -> BuiltMaterialRecord:
    """Convert a catalog material JSON record into an OpenMC Material.

    - Evaluates density at (temp_K, pressure_MPa) via M2 density correlations.
    - Attaches every required S(alpha,beta) table; blocks with MissingThermalScatteringError
      if any required table is absent from the active nuclear data library.
    - Expands elemental Pu only with an explicit cited vector; never calls add_element('Pu').
    - Applies U enrichment on both wt% and at% catalog bases.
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

    isotopics_provenance: dict[str, Any] = {}
    comp = record["isotopics_or_composition"]
    default_basis = str(comp.get("basis", "wt%"))
    entries = list(comp.get("entries", []))
    if not entries:
        raise ValueError(f"Material {material_id!r} has no composition entries")

    if d2o_purity_wt_pct is not None:
        purity_entries, purity_prov = _d2o_purity_entries(record, float(d2o_purity_wt_pct))
        isotopics_provenance["d2o_purity"] = purity_prov
        for nuc_or_el, frac, ptype in purity_entries:
            if NUCLIDE_TOKEN_RE.match(nuc_or_el):
                mat.add_nuclide(nuc_or_el, frac, percent_type=ptype)
            else:
                mat.add_element(nuc_or_el, frac, percent_type=ptype)
    else:
        pu_vector: IsotopicVector | None = None
        pu_source: str | None = None
        for entry in entries:
            frac = float(entry["fraction"])
            if frac <= 0.0:
                continue
            ptype = _percent_type(str(entry.get("basis", default_basis)))
            if entry.get("nuclide"):
                mat.add_nuclide(str(entry["nuclide"]), frac, percent_type=ptype)
                continue
            constituent = str(entry["constituent"])
            if constituent == "U" and enrichment_wt_pct is not None:
                isotopics_provenance["uranium_enrichment"] = _apply_uranium_enrichment(
                    mat, frac, float(enrichment_wt_pct), ptype
                )
            elif constituent == "Pu":
                if pu_vector is None:
                    pu_vector, pu_source = _resolve_pu_vector(
                        pu_preset_id=pu_preset_id, pu_isotopics=pu_isotopics
                    )
                _add_scaled_vector(mat, pu_vector, frac, ptype)
                isotopics_provenance["pu_vector"] = {
                    "preset_id": pu_source,
                    "basis": pu_vector.basis,
                    "citation": pu_vector.citation,
                    "pu_element_fraction": frac,
                    "entry_percent_type": ptype,
                }
            elif constituent == "Li" and li7_enrichment_at_pct is not None:
                isotopics_provenance["li7_enrichment"] = _apply_li7_enrichment(
                    mat, frac, float(li7_enrichment_at_pct), ptype, record
                )
            elif NUCLIDE_TOKEN_RE.match(constituent):
                mat.add_nuclide(constituent, frac, percent_type=ptype)
            else:
                if not _element_expands_to_natural_isotopes(constituent):
                    raise MissingIsotopicVectorError(
                        f"Element {constituent!r} in material {material_id!r} has no natural "
                        "isotopes in OpenMC 0.16.0; supply an explicit cited isotopic vector"
                    )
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
        isotopics_provenance=isotopics_provenance,
    )
