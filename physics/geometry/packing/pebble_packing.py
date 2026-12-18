"""Reproducible seeded random pebble packing and computed packing-fraction range (M2-T08).

All packing bounds are computed locally from first-principles sphere-in-cylinder
geometry and deterministic random sequential addition (RSA) with a recorded seed.
No assumed or hardcoded packing-fraction constants are used.

Mathematical basis:
- Single sphere volume: V_p = (4/3) * pi * r^3
- Cylinder volume: V_c = pi * R^2 * H
- Exact wall-exclusion center domain: R_eff = R - r, H_eff = H - 2r
- Kepler close-packing theorem upper limit (Hales, 2005, Annals of Mathematics):
  phi_kepler = pi / (3 * sqrt(2))
- Finite-cylinder geometric upper bound:
  phi_max_geom = phi_kepler * ((R - r) / R)^2 * ((H - 2r) / H)
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class PackingFractionRange:
    """Locally computed packing-fraction range for a pebble-bed cylinder."""

    min_computed_pf: float
    max_geometric_pf: float
    single_pebble_volume_cm3: float
    cylinder_volume_cm3: float
    max_theoretical_pebble_count: int
    method: str


@dataclass(frozen=True)
class PebblePackingResult:
    """Reproducible random pebble packing result."""

    seed: int
    pebble_radius_cm: float
    cylinder_radius_cm: float
    cylinder_height_cm: float
    centers_cm: tuple[tuple[float, float, float], ...]
    achieved_packing_fraction: float
    computed_range: PackingFractionRange

    @property
    def pebble_count(self) -> int:
        return len(self.centers_cm)


def _validate_cylinder_and_pebble(
    cylinder_radius_cm: float,
    cylinder_height_cm: float,
    pebble_radius_cm: float,
) -> tuple[float, float, float]:
    r_cyl = float(cylinder_radius_cm)
    h_cyl = float(cylinder_height_cm)
    r_peb = float(pebble_radius_cm)
    if r_cyl <= 0.0 or h_cyl <= 0.0 or r_peb <= 0.0:
        raise ValueError("cylinder_radius_cm, cylinder_height_cm, and pebble_radius_cm must be > 0 cm")
    if r_peb >= r_cyl:
        raise ValueError(
            f"pebble_radius_cm ({r_peb}) must be < cylinder_radius_cm ({r_cyl})"
        )
    if 2.0 * r_peb >= h_cyl:
        raise ValueError(
            f"pebble diameter ({2.0 * r_peb}) must be < cylinder_height_cm ({h_cyl})"
        )
    return r_cyl, h_cyl, r_peb


def compute_packing_fraction_range(
    cylinder_radius_cm: float,
    cylinder_height_cm: float,
    pebble_radius_cm: float,
) -> PackingFractionRange:
    """Compute the physical packing-fraction bounds from first-principles geometry."""
    r_cyl, h_cyl, r_peb = _validate_cylinder_and_pebble(
        cylinder_radius_cm, cylinder_height_cm, pebble_radius_cm
    )
    v_peb = (4.0 / 3.0) * math.pi * (r_peb**3)
    v_cyl = math.pi * (r_cyl**2) * h_cyl

    # Exact Kepler close-packing density pi / (3 * sqrt(2)) scaled by exact finite-cylinder wall exclusion
    kepler_limit = math.pi / (3.0 * math.sqrt(2.0))
    wall_factor = ((r_cyl - r_peb) / r_cyl) ** 2 * ((h_cyl - 2.0 * r_peb) / h_cyl)
    max_geom_pf = kepler_limit * wall_factor

    # Minimum non-empty single-pebble packing fraction computed directly from V_p / V_c
    min_pf = v_peb / v_cyl
    max_count = max(1, math.floor(max_geom_pf * v_cyl / v_peb))

    return PackingFractionRange(
        min_computed_pf=min_pf,
        max_geometric_pf=max_geom_pf,
        single_pebble_volume_cm3=v_peb,
        cylinder_volume_cm3=v_cyl,
        max_theoretical_pebble_count=max_count,
        method="first_principles_kepler_wall_exclusion",
    )


def pack_pebbles_in_cylinder(
    cylinder_radius_cm: float,
    cylinder_height_cm: float,
    pebble_radius_cm: float,
    target_packing_fraction: float,
    seed: int,
    max_attempts_per_pebble: int = 2000,
) -> PebblePackingResult:
    """Pack non-overlapping spheres into a cylinder centered at z=0 using a recorded seed.

    Uses deterministic Random Sequential Addition (RSA) with exact Euclidean
    center-to-center distance checks (dist >= 2 * pebble_radius_cm) and exact
    wall-clearance checks (r_xy <= R - r_p, |z| <= H/2 - r_p).
    """
    r_cyl, h_cyl, r_peb = _validate_cylinder_and_pebble(
        cylinder_radius_cm, cylinder_height_cm, pebble_radius_cm
    )
    pf_range = compute_packing_fraction_range(r_cyl, h_cyl, r_peb)
    target_pf = float(target_packing_fraction)
    if target_pf <= 0.0 or target_pf > pf_range.max_geometric_pf:
        raise ValueError(
            f"target_packing_fraction ({target_pf:.6f}) is outside computed geometric range "
            f"(0, {pf_range.max_geometric_pf:.6f}] for R={r_cyl} cm, H={h_cyl} cm, r_p={r_peb} cm"
        )

    target_count = max(
        1,
        round(target_pf * pf_range.cylinder_volume_cm3 / pf_range.single_pebble_volume_cm3),
    )
    r_max = r_cyl - r_peb
    z_half = 0.5 * h_cyl - r_peb
    min_dist_sq = (2.0 * r_peb) ** 2

    rng = np.random.default_rng(int(seed))
    placed = np.empty((target_count, 3), dtype=np.float64)
    count = 0

    for _ in range(target_count):
        placed_this = False
        for _attempt in range(max_attempts_per_pebble):
            # Uniform area sampling in disk of radius r_max
            u = rng.random()
            theta = 2.0 * math.pi * rng.random()
            rad = r_max * math.sqrt(u)
            x = rad * math.cos(theta)
            y = rad * math.sin(theta)
            z = rng.uniform(-z_half, z_half)

            if count == 0:
                placed[0] = (x, y, z)
                count = 1
                placed_this = True
                break

            diffs = placed[:count] - np.array([x, y, z])
            dist_sq = np.einsum("ij,ij->i", diffs, diffs)
            if np.all(dist_sq >= min_dist_sq):
                placed[count] = (x, y, z)
                count += 1
                placed_this = True
                break
        if not placed_this:
            break

    centers = tuple((float(p[0]), float(p[1]), float(p[2])) for p in placed[:count])
    achieved_pf = count * pf_range.single_pebble_volume_cm3 / pf_range.cylinder_volume_cm3

    return PebblePackingResult(
        seed=int(seed),
        pebble_radius_cm=r_peb,
        cylinder_radius_cm=r_cyl,
        cylinder_height_cm=h_cyl,
        centers_cm=centers,
        achieved_packing_fraction=achieved_pf,
        computed_range=pf_range,
    )
