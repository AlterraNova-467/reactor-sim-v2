"""Isotopics editor logic with sum-to-100% validation and cited presets (M2-T15).

Section 2.1 / 2.4 / NN-23 rules:
- wt% or at% vectors must sum to 100% on a single basis (tolerance 1e-6).
- Enrichment is strictly in wt% and selectable up to at least 90 wt% (no artificial 20% cap).
- Cited presets: fresh enriched U with U-234 correlation (ASTM C996 / ORNL/TM-2005/39),
  and PNNL-15870 Rev. 2 / OECD-NEA reactor-grade MOX Pu presets.
- Burned-fuel isotopics import from CSV or JSON (including prior v2 depletion runs).
"""

from __future__ import annotations

import csv
import io
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import openmc.data

SUM_TOLERANCE_PCT = 1e-6
NUCLIDE_RE = re.compile(r"^[A-Z][a-z]?[0-9]{1,3}(?:_m[0-9]+)?$")
PRESETS_DIR = Path(__file__).resolve().parents[2] / "data" / "materials" / "isotopics_presets"

Basis = Literal["wt%", "at%"]


@dataclass(frozen=True)
class IsotopicVector:
    """Validated isotopic vector on a single basis summing to 100%."""

    basis: Basis
    fractions: dict[str, float]
    citation: str = ""

    def __post_init__(self) -> None:
        if self.basis not in ("wt%", "at%"):
            raise ValueError(f"Basis must be 'wt%' or 'at%', got {self.basis!r}")
        if not self.fractions:
            raise ValueError("Isotopic vector cannot be empty")
        total = 0.0
        for nuc, val in self.fractions.items():
            if not NUCLIDE_RE.match(nuc):
                raise ValueError(f"Invalid nuclide name {nuc!r}")
            if not isinstance(val, (int, float)) or isinstance(val, bool) or val <= 0.0:
                raise ValueError(f"Fraction for {nuc!r} must be positive, got {val!r}")
            total += float(val)
        if abs(total - 100.0) > SUM_TOLERANCE_PCT:
            raise ValueError(f"Isotopic vector sums to {total:.8f}%, must equal 100% within {SUM_TOLERANCE_PCT}%")

    def to_basis(self, target_basis: Basis) -> IsotopicVector:
        if target_basis == self.basis:
            return self
        if self.basis == "wt%" and target_basis == "at%":
            moles = {nuc: val / float(openmc.data.atomic_mass(nuc)) for nuc, val in self.fractions.items()}
            total = sum(moles.values())
            converted = {nuc: (m / total) * 100.0 for nuc, m in moles.items()}
            return IsotopicVector(basis="at%", fractions=converted, citation=self.citation)
        # at% -> wt%
        masses = {nuc: val * float(openmc.data.atomic_mass(nuc)) for nuc, val in self.fractions.items()}
        total = sum(masses.values())
        converted = {nuc: (m / total) * 100.0 for nuc, m in masses.items()}
        return IsotopicVector(basis="wt%", fractions=converted, citation=self.citation)


def fresh_enriched_uranium_wt_pct(enrichment_wt_pct: float) -> IsotopicVector:
    """Compute fresh enriched uranium wt% vector (U234, U235, U238) from U-235 wt% enrichment.

    Enrichment is strictly in wt% (Section 2.1) and selectable up to at least 90 wt%
    (accepted range: 0.0 < enrichment_wt_pct <= 99.0 wt%, Section 0.1).
    U-234 correlation: w_234 = 0.0089 * w_235 (ORNL/TM-2005/39; ASTM C996 commercial diffusion/centrifuge fit).
    The U-234 correlation is verified only for LEU/HALEU enrichment from 0.711 to 20.0 wt% U-235;
    above 20.0 wt% (HEU) the computed U-234 is extrapolated and should be replaced by a
    user-supplied or assay value (see u234_correlation_verification_status).
    """
    if not (0.0 < enrichment_wt_pct <= 99.0):
        raise ValueError(
            f"U-235 enrichment {enrichment_wt_pct} wt% outside allowed range (0, 99.0] wt%."
        )
    w235 = float(enrichment_wt_pct)
    w234 = min(0.0089 * w235, max(0.0, 100.0 - w235 - 1e-4))
    w238 = 100.0 - w235 - w234
    if w238 <= 0.0:
        raise ValueError("Enrichment leaves non-positive U-238 balance")
    return IsotopicVector(
        basis="wt%",
        fractions={"U234": w234, "U235": w235, "U238": w238},
        citation="ORNL/TM-2005/39 and ASTM C996 (w_U234 = 0.0089 * w_U235 wt%)",
    )


U234_CORRELATION_VERIFIED_RANGE_WT_PCT = (0.711, 20.0)


def u234_correlation_verification_status(enrichment_wt_pct: float) -> str:
    """Return 'verified' inside the LEU/HALEU fit range [0.711, 20.0] wt% U-235, else 'extrapolated'."""
    low, high = U234_CORRELATION_VERIFIED_RANGE_WT_PCT
    return "verified" if low <= enrichment_wt_pct <= high else "extrapolated"


def load_isotopic_preset(preset_name: str, presets_dir: Path = PRESETS_DIR) -> IsotopicVector:
    """Load a cited isotopic preset JSON from data/materials/isotopics_presets/."""
    path = presets_dir / f"{preset_name}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Isotopic preset {preset_name!r} not found at {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    val = data["value"]
    basis = val["basis"]
    fractions = {k: float(v) for k, v in val["fractions"].items()}
    cit = f"{data.get('source_citation', '')} ({data.get('source_page_or_table', '')})"
    return IsotopicVector(basis=basis, fractions=fractions, citation=cit)


def import_burned_fuel_isotopics_csv(source: Path | str) -> IsotopicVector:
    """Import burned-fuel isotopics from CSV (columns: nuclide, fraction, basis)."""
    text = source.read_text(encoding="utf-8") if isinstance(source, Path) else source
    reader = csv.DictReader(io.StringIO(text.strip()))
    if not reader.fieldnames or not {"nuclide", "fraction", "basis"}.issubset(set(reader.fieldnames)):
        raise ValueError("CSV must contain columns: nuclide, fraction, basis")
    bases: set[str] = set()
    fractions: dict[str, float] = {}
    for row in reader:
        nuc = row["nuclide"].strip()
        basis = row["basis"].strip()
        frac = float(row["fraction"].strip())
        bases.add(basis)
        if nuc in fractions:
            raise ValueError(f"Duplicate nuclide {nuc!r} in burned-fuel CSV")
        fractions[nuc] = frac
    if len(bases) != 1:
        raise ValueError(f"Burned-fuel CSV must use a single basis ('wt%' or 'at%'), found {sorted(bases)}")
    only_basis = next(iter(bases))
    if only_basis not in ("wt%", "at%"):
        raise ValueError(f"Unsupported basis {only_basis!r}")
    return IsotopicVector(basis=only_basis, fractions=fractions, citation="Imported burned-fuel CSV")


def import_burned_fuel_isotopics_json(source: Path | str) -> IsotopicVector:
    """Import burned-fuel isotopics from JSON (either direct {basis, fractions} or v2 depletion step record)."""
    raw: dict[str, Any] = json.loads(source.read_text(encoding="utf-8")) if isinstance(source, Path) else json.loads(source)
    if "isotopics" in raw and isinstance(raw["isotopics"], dict):
        raw = raw["isotopics"]
    if "basis" not in raw or "fractions" not in raw:
        raise ValueError("Burned-fuel JSON must contain 'basis' and 'fractions'")
    basis = raw["basis"]
    fractions = {str(k): float(v) for k, v in raw["fractions"].items()}
    cit = str(raw.get("source", "Imported burned-fuel JSON"))
    return IsotopicVector(basis=basis, fractions=fractions, citation=cit)
