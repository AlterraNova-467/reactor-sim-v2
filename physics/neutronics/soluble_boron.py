"""Soluble boron addition to coolant/moderator OpenMC materials (M3-T17 criticality search).

Soluble boron concentration is expressed in ppm by weight (ppm wt) of elemental boron in the
host material, matching the catalog field dissolved_boron_range_ppm (unit ppm_wt) on the H2O
moderator and reflector records. The boron is added as natural boron using the OpenMC 0.16.0
natural abundance table (openmc.data.NATURAL_ABUNDANCE), and the host constituents are scaled
by (1 - ppm * 1e-6) so the mixture weight fractions sum to one. The host mass density is kept
at its evaluated value (dissolved boric acid changes water density only marginally at ppm
levels; density is not adjusted here).
"""

from __future__ import annotations

import openmc

PPM_TO_WEIGHT_FRACTION = 1.0e-6


def natural_boron_atom_fractions() -> dict[str, float]:
    """Return natural boron B10/B11 atom fractions from the OpenMC natural abundance table."""
    a10 = float(openmc.data.NATURAL_ABUNDANCE["B10"])
    a11 = float(openmc.data.NATURAL_ABUNDANCE["B11"])
    total = a10 + a11
    if total <= 0.0:
        raise ValueError("OpenMC natural abundance table has no boron isotopes")
    return {"B10": a10 / total, "B11": a11 / total}


def _nuclide_weight_fractions(mat: openmc.Material) -> dict[str, float]:
    """Convert an OpenMC material nuclide list (ao or wo) into normalized weight fractions."""
    masses: dict[str, float] = {}
    for name, percent, ptype in mat.nuclides:
        value = float(percent)
        if value <= 0.0:
            continue
        if ptype == "wo":
            masses[name] = masses.get(name, 0.0) + value
        elif ptype == "ao":
            masses[name] = masses.get(name, 0.0) + value * float(openmc.data.atomic_mass(name))
        else:
            raise ValueError(f"Unsupported nuclide percent type {ptype!r} in material {mat.name!r}")
    total = sum(masses.values())
    if total <= 0.0:
        raise ValueError(f"Material {mat.name!r} has no positive composition entries")
    return {name: m / total for name, m in masses.items()}


def apply_soluble_boron_to_material(mat: openmc.Material, boron_ppm_wt: float) -> openmc.Material:
    """Add elemental natural boron at boron_ppm_wt ppm by weight to an OpenMC material in place."""
    ppm = float(boron_ppm_wt)
    if not (ppm >= 0.0) or ppm >= 1.0e6:
        raise ValueError(f"soluble boron concentration must be in [0, 1e6) ppm wt, got {boron_ppm_wt!r}")
    if ppm == 0.0:
        return mat
    w_b = ppm * PPM_TO_WEIGHT_FRACTION
    host = _nuclide_weight_fractions(mat)
    boron_atoms = natural_boron_atom_fractions()
    boron_molar_mass = sum(
        frac * float(openmc.data.atomic_mass(nuc)) for nuc, frac in boron_atoms.items()
    )

    mixed: dict[str, float] = {name: w * (1.0 - w_b) for name, w in host.items()}
    for nuc, frac in boron_atoms.items():
        nuc_weight = w_b * frac * float(openmc.data.atomic_mass(nuc)) / boron_molar_mass
        mixed[nuc] = mixed.get(nuc, 0.0) + nuc_weight

    density = mat.density
    density_units = mat.density_units
    mat.nuclides.clear()
    for name, w in mixed.items():
        if w > 0.0:
            mat.add_nuclide(name, w, percent_type="wo")
    if density is not None:
        mat.set_density(density_units, density)
    return mat
