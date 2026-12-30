"""TRISO particle placement inside cylindrical compacts and spherical pebbles.

Packing uses the same first-principles Random Sequential Addition approach as pebble
packing. Particle pitch for a cubic lattice fallback is computed from the declared
packing fraction and particle volume; no hardcoded pitch is used.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


class TrisoPackingError(ValueError):
    """Raised when TRISO dispersion inputs are missing or geometrically impossible."""


@dataclass(frozen=True)
class TrisoPackingResult:
    seed: int
    particle_radius_cm: float
    target_packing_fraction: float
    achieved_packing_fraction: float
    centers_cm: tuple[tuple[float, float, float], ...]
    container_volume_cm3: float
    method: str

    @property
    def particle_count(self) -> int:
        return len(self.centers_cm)


def cubic_lattice_pitch_cm(particle_radius_cm: float, packing_fraction: float) -> float:
    """Cubic-lattice pitch that yields the declared packing fraction."""
    r = float(particle_radius_cm)
    pf = float(packing_fraction)
    if r <= 0.0:
        raise TrisoPackingError(f"particle_radius_cm must be > 0, got {particle_radius_cm!r}")
    if not (0.0 < pf <= 1.0):
        raise TrisoPackingError(f"packing_fraction must be in (0, 1], got {packing_fraction!r}")
    particle_volume = (4.0 / 3.0) * math.pi * (r**3)
    return (particle_volume / pf) ** (1.0 / 3.0)


def _rsa_pack(
    *,
    target_count: int,
    min_dist: float,
    seed: int,
    sampler,
    max_attempts_per_particle: int,
) -> tuple[tuple[float, float, float], ...]:
    rng = np.random.default_rng(int(seed))
    placed = np.empty((target_count, 3), dtype=np.float64)
    count = 0
    min_dist_sq = min_dist * min_dist
    for _ in range(target_count):
        placed_this = False
        for _attempt in range(max_attempts_per_particle):
            x, y, z = sampler(rng)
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
    return tuple((float(p[0]), float(p[1]), float(p[2])) for p in placed[:count])


def pack_triso_in_cylinder(
    *,
    cylinder_radius_cm: float,
    cylinder_height_cm: float,
    particle_radius_cm: float,
    packing_fraction: float,
    seed: int,
    max_attempts_per_particle: int = 2000,
) -> TrisoPackingResult:
    r_cyl = float(cylinder_radius_cm)
    h_cyl = float(cylinder_height_cm)
    r_p = float(particle_radius_cm)
    pf = float(packing_fraction)
    if r_p >= r_cyl:
        raise TrisoPackingError("particle radius must be < compact cylinder radius")
    if 2.0 * r_p >= h_cyl:
        raise TrisoPackingError("particle diameter must be < compact cylinder height")
    if not (0.0 < pf <= 1.0):
        raise TrisoPackingError(f"packing_fraction must be in (0, 1], got {packing_fraction!r}")

    v_p = (4.0 / 3.0) * math.pi * (r_p**3)
    v_c = math.pi * (r_cyl**2) * h_cyl
    kepler = math.pi / (3.0 * math.sqrt(2.0))
    wall = ((r_cyl - r_p) / r_cyl) ** 2 * ((h_cyl - 2.0 * r_p) / h_cyl)
    max_pf = kepler * wall
    if pf > max_pf:
        raise TrisoPackingError(
            f"packing_fraction ({pf:.6f}) exceeds computed geometric upper bound ({max_pf:.6f})"
        )
    target_count = max(1, round(pf * v_c / v_p))
    r_max = r_cyl - r_p
    z_half = 0.5 * h_cyl - r_p

    def sampler(rng: np.random.Generator) -> tuple[float, float, float]:
        rad = r_max * math.sqrt(float(rng.random()))
        theta = 2.0 * math.pi * float(rng.random())
        return (rad * math.cos(theta), rad * math.sin(theta), float(rng.uniform(-z_half, z_half)))

    centers = _rsa_pack(
        target_count=target_count,
        min_dist=2.0 * r_p,
        seed=seed,
        sampler=sampler,
        max_attempts_per_particle=max_attempts_per_particle,
    )
    if len(centers) != target_count:
        raise TrisoPackingError(
            f"RSA placed {len(centers)} of {target_count} TRISO particles in the compact cylinder; "
            "incomplete dispersion is forbidden"
        )
    achieved = len(centers) * v_p / v_c
    return TrisoPackingResult(
        seed=int(seed),
        particle_radius_cm=r_p,
        target_packing_fraction=pf,
        achieved_packing_fraction=achieved,
        centers_cm=centers,
        container_volume_cm3=v_c,
        method="rsa_cylinder",
    )


def pack_triso_in_sphere(
    *,
    sphere_radius_cm: float,
    particle_radius_cm: float,
    packing_fraction: float,
    seed: int,
    max_attempts_per_particle: int = 2000,
) -> TrisoPackingResult:
    r_s = float(sphere_radius_cm)
    r_p = float(particle_radius_cm)
    pf = float(packing_fraction)
    if r_p >= r_s:
        raise TrisoPackingError("particle radius must be < pebble fuel-zone radius")
    if not (0.0 < pf <= 1.0):
        raise TrisoPackingError(f"packing_fraction must be in (0, 1], got {packing_fraction!r}")

    v_p = (4.0 / 3.0) * math.pi * (r_p**3)
    v_c = (4.0 / 3.0) * math.pi * (r_s**3)
    kepler = math.pi / (3.0 * math.sqrt(2.0))
    wall = ((r_s - r_p) / r_s) ** 3
    max_pf = kepler * wall
    if pf > max_pf:
        raise TrisoPackingError(
            f"packing_fraction ({pf:.6f}) exceeds computed geometric upper bound ({max_pf:.6f})"
        )
    target_count = max(1, round(pf * v_c / v_p))
    r_max = r_s - r_p

    def sampler(rng: np.random.Generator) -> tuple[float, float, float]:
        # Uniform sampling inside a ball of radius r_max.
        u = float(rng.random())
        rad = r_max * (u ** (1.0 / 3.0))
        theta = 2.0 * math.pi * float(rng.random())
        mu = 2.0 * float(rng.random()) - 1.0
        sin_phi = math.sqrt(max(0.0, 1.0 - mu * mu))
        return (rad * sin_phi * math.cos(theta), rad * sin_phi * math.sin(theta), rad * mu)

    centers = _rsa_pack(
        target_count=target_count,
        min_dist=2.0 * r_p,
        seed=seed,
        sampler=sampler,
        max_attempts_per_particle=max_attempts_per_particle,
    )
    if len(centers) != target_count:
        raise TrisoPackingError(
            f"RSA placed {len(centers)} of {target_count} TRISO particles in the pebble sphere; "
            "incomplete dispersion is forbidden"
        )
    achieved = len(centers) * v_p / v_c
    return TrisoPackingResult(
        seed=int(seed),
        particle_radius_cm=r_p,
        target_packing_fraction=pf,
        achieved_packing_fraction=achieved,
        centers_cm=centers,
        container_volume_cm3=v_c,
        method="rsa_sphere",
    )
