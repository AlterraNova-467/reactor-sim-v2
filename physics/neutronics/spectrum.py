"""Core flux energy spectrum group structures and lethargy flux extraction (M3-T12).

Uses OpenMC 0.16.0 built-in openmc.mgxs.GROUP_STRUCTURES with explicit provenance:
- Default for Standard and High presets: SHEM-361
- Default for Quick preset: CASMO-70
- Additional selectable built-in structures: CASMO-2, ECCO-33, VITAMIN-J-175, CCFE-709
- Optional user-defined energy bin edges in eV (strictly positive, strictly increasing, finite)

Computes per-group core flux and flux per unit lethargy E * phi(E) = phi_g / ln(E_hi / E_lo)
with propagated 1-sigma uncertainties in full float64.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import openmc
from openmc import mgxs

SUPPORTED_GROUP_STRUCTURES: tuple[str, ...] = (
    "SHEM-361",
    "CASMO-70",
    "CASMO-2",
    "ECCO-33",
    "VITAMIN-J-175",
    "CCFE-709",
)

DEFAULT_SPECTRUM_BY_PRESET: dict[str, str] = {
    "quick": "CASMO-70",
    "standard": "SHEM-361",
    "high": "SHEM-361",
    "custom": "SHEM-361",
}

# OpenMC built-in thermal-cutoff groups (e.g. SHEM-361, CASMO-70, CASMO-2) start at 0.0 eV.
# For lethargy width du = ln(E_hi / E_lo), clamp E_lo == 0.0 to 1e-5 eV (ENDF thermal floor).
LETHARGY_LOWER_CLAMP_EV: float = 1.0e-5


@dataclass(frozen=True)
class ResolvedGroupStructure:
    """Resolved energy bin edges and provenance for a flux energy spectrum tally."""

    name: str
    edges_eV: tuple[float, ...]
    source: str
    openmc_version: str | None = None

    @property
    def group_count(self) -> int:
        return len(self.edges_eV) - 1

    def to_metadata_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "group_structure_name": self.name,
            "group_count": self.group_count,
            "source": self.source,
            "energy_unit": "eV",
            "edges_eV": [float(e) for e in self.edges_eV],
        }
        if self.openmc_version is not None:
            out["openmc_version"] = self.openmc_version
        return out

    @classmethod
    def from_metadata_dict(cls, raw: dict[str, Any]) -> ResolvedGroupStructure:
        return cls(
            name=str(raw["group_structure_name"]),
            edges_eV=tuple(float(e) for e in raw["edges_eV"]),
            source=str(raw["source"]),
            openmc_version=str(raw["openmc_version"]) if "openmc_version" in raw else None,
        )


def default_group_structure_for_preset(preset: str) -> str:
    """Return the Section 2.5 default spectrum group structure for a run preset."""
    key = preset.strip().lower()
    if key not in DEFAULT_SPECTRUM_BY_PRESET:
        raise ValueError(
            f"Unknown preset {preset!r}; expected one of {sorted(DEFAULT_SPECTRUM_BY_PRESET)}"
        )
    return DEFAULT_SPECTRUM_BY_PRESET[key]


def validate_custom_energy_edges(edges_eV: list[float] | tuple[float, ...]) -> tuple[float, ...]:
    """Validate user-defined energy bin edges in eV: >= 2 finite, strictly positive, strictly increasing."""
    if not isinstance(edges_eV, (list, tuple)) or len(edges_eV) < 2:
        raise ValueError("Custom spectrum energy bin edges must contain at least 2 edges (>= 1 group).")
    validated: list[float] = []
    prev: float | None = None
    for idx, raw in enumerate(edges_eV):
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise TypeError(f"Custom energy edge at index {idx} must be a number, got {type(raw).__name__}")
        val = float(raw)
        if not math.isfinite(val) or val <= 0.0:
            raise ValueError(
                f"Custom energy edge at index {idx} must be finite and strictly positive (> 0 eV), got {val}"
            )
        if prev is not None and val <= prev:
            raise ValueError(
                f"Custom energy edges must be strictly increasing in eV: "
                f"edge[{idx}]={val} <= edge[{idx - 1}]={prev}"
            )
        validated.append(val)
        prev = val
    return tuple(validated)


def resolve_group_structure(
    group_structure: str | None = None,
    *,
    preset: str = "standard",
    custom_edges_eV: list[float] | tuple[float, ...] | None = None,
) -> ResolvedGroupStructure:
    """Resolve either a named OpenMC built-in group structure or validated custom edges."""
    if custom_edges_eV is not None:
        if group_structure is not None and group_structure != "user_defined":
            raise ValueError(
                f"Provide either a built-in group_structure ({group_structure!r}) or custom_edges_eV, not both."
            )
        edges = validate_custom_energy_edges(custom_edges_eV)
        return ResolvedGroupStructure(
            name="user_defined",
            edges_eV=edges,
            source="user_defined",
            openmc_version=None,
        )

    name = group_structure if group_structure is not None else default_group_structure_for_preset(preset)
    if name not in SUPPORTED_GROUP_STRUCTURES:
        raise ValueError(
            f"Unsupported spectrum group structure {name!r}; "
            f"supported built-in structures: {list(SUPPORTED_GROUP_STRUCTURES)}"
        )
    if name not in mgxs.GROUP_STRUCTURES:
        raise RuntimeError(
            f"OpenMC {openmc.__version__} does not provide expected group structure {name!r}"
        )
    raw_edges = np.asarray(mgxs.GROUP_STRUCTURES[name], dtype=np.float64)
    return ResolvedGroupStructure(
        name=name,
        edges_eV=tuple(float(e) for e in raw_edges.tolist()),
        source="openmc.mgxs.GROUP_STRUCTURES",
        openmc_version=str(openmc.__version__),
    )


def build_flux_spectrum_tally(resolved: ResolvedGroupStructure) -> openmc.Tally:
    """Create the OpenMC core flux energy spectrum tally."""
    energy_filter = openmc.EnergyFilter(list(resolved.edges_eV))
    tally = openmc.Tally(name="core_flux_spectrum")
    tally.filters = [energy_filter]
    tally.scores = ["flux"]
    return tally


def extract_flux_spectrum(
    tally: openmc.Tally,
    resolved: ResolvedGroupStructure,
    *,
    source_rate_n_per_s: float = 1.0,
    source_rate_std_dev_n_per_s: float = 0.0,
    core_volume_cm3: float = 1.0,
    flux_unit: str = "n/(cm^2*s)",
) -> dict[str, Any]:
    """Extract per-group flux and lethargy flux E*phi(E) with 1-sigma uncertainties in float64."""
    scores = [str(s) for s in tally.scores]
    if "flux" not in scores:
        raise KeyError(f"Expected 'flux' score in spectrum tally {tally.name!r}, got {scores}")
    idx = scores.index("flux")
    raw_mean = np.asarray(tally.mean[:, 0, idx], dtype=np.float64)
    raw_std = np.asarray(tally.std_dev[:, 0, idx], dtype=np.float64)

    edges = np.asarray(resolved.edges_eV, dtype=np.float64)
    n_groups = len(edges) - 1
    if len(raw_mean) != n_groups:
        raise ValueError(
            f"Spectrum tally length ({len(raw_mean)}) does not match group count ({n_groups}) "
            f"for {resolved.name}"
        )

    vol = float(core_volume_cm3)
    if vol <= 0.0 or not math.isfinite(vol):
        raise ValueError(f"core_volume_cm3 must be positive finite, got {core_volume_cm3}")

    flux_per_src = raw_mean / vol
    flux_per_src_std = raw_std / vol

    sr = float(source_rate_n_per_s)
    sr_std = float(source_rate_std_dev_n_per_s)
    group_flux = flux_per_src * sr
    group_flux_std = np.sqrt((flux_per_src_std * sr) ** 2 + (flux_per_src * sr_std) ** 2, dtype=np.float64)

    e_lo = edges[:-1]
    e_hi = edges[1:]
    # Clamp only a zero lower edge (OpenMC built-in thermal cutoff at 0.0 eV). Non-zero custom
    # edges below 1e-5 eV keep their own value so ln(E_hi / E_lo) stays positive (M3-T23, M3-T22 Item 3).
    e_lo_eff = np.where(e_lo == 0.0, LETHARGY_LOWER_CLAMP_EV, e_lo)
    if not np.all(e_hi > e_lo_eff):
        bad = [
            (float(lo), float(hi))
            for lo, hi, ok in zip(e_lo_eff.tolist(), e_hi.tolist(), (e_hi > e_lo_eff).tolist(), strict=True)
            if not ok
        ]
        raise ValueError(
            f"Invalid spectrum bins for {resolved.name}: every upper edge must be strictly greater "
            f"than its effective lower edge (zero lower edges are clamped to "
            f"{LETHARGY_LOWER_CLAMP_EV} eV); invalid (E_lo_eff, E_hi) pairs: {bad}"
        )
    delta_u = np.log(e_hi / e_lo_eff)
    e_mid_geom = np.sqrt(e_lo_eff * e_hi)

    lethargy_flux = group_flux / delta_u
    lethargy_flux_std = group_flux_std / delta_u

    out: dict[str, Any] = {
        "group_structure_name": resolved.name,
        "group_count": n_groups,
        "source": resolved.source,
        "energy_unit": "eV",
        "flux_unit": flux_unit,
        "lethargy_flux_unit": f"{flux_unit} per unit lethargy",
        "lethargy_lower_clamp_eV": LETHARGY_LOWER_CLAMP_EV,
        "core_volume_cm3": vol,
        "energy_edges_eV": [float(v) for v in edges.tolist()],
        "energy_midpoints_eV": [float(v) for v in e_mid_geom.tolist()],
        "lethargy_widths": [float(v) for v in delta_u.tolist()],
        "flux": [float(v) for v in group_flux.tolist()],
        "flux_std_dev": [float(v) for v in group_flux_std.tolist()],
        "flux_per_unit_lethargy": [float(v) for v in lethargy_flux.tolist()],
        "flux_per_unit_lethargy_std_dev": [float(v) for v in lethargy_flux_std.tolist()],
        "total_flux": float(np.sum(group_flux)),
    }
    if resolved.openmc_version is not None:
        out["openmc_version"] = resolved.openmc_version
    return out
