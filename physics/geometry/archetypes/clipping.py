"""Cylindrical clipping for rectangular lattices and radial-layer corner checks (M3-T02, G4/A2)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from physics.geometry.archetypes.base import GeometryIssue
from physics.geometry.radial.layers import RadialLayerStack


@dataclass(frozen=True)
class CylindricalClip:
    """Explicit cylindrical clip boundary for a rectangular lattice."""

    radial_layer_id: str
    radius_cm: float
    surrounding_material_id: str

    def __post_init__(self) -> None:
        if not isinstance(self.radial_layer_id, str) or not self.radial_layer_id.strip():
            raise ValueError("cylindrical_clip.radial_layer_id must be a non-empty string")
        if (
            not isinstance(self.radius_cm, int | float)
            or isinstance(self.radius_cm, bool)
            or not math.isfinite(float(self.radius_cm))
            or float(self.radius_cm) <= 0.0
        ):
            raise ValueError(f"cylindrical_clip.radius_cm must be > 0 cm, got {self.radius_cm!r}")
        if (
            not isinstance(self.surrounding_material_id, str)
            or not self.surrounding_material_id.strip()
        ):
            raise ValueError(
                "cylindrical_clip.surrounding_material_id must be a non-empty material_id"
            )


def parse_cylindrical_clip(config: dict[str, Any]) -> CylindricalClip | None:
    """Return CylindricalClip if explicitly declared on config, else None."""
    raw = config.get("cylindrical_clip")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("cylindrical_clip must be an object")
    return CylindricalClip(
        radial_layer_id=raw.get("radial_layer_id", ""),
        radius_cm=raw.get("radius_cm", 0.0),
        surrounding_material_id=raw.get("surrounding_material_id", ""),
    )


def validate_cylindrical_clip_config(config: dict[str, Any]) -> list[GeometryIssue]:
    """Validate cylindrical_clip fields if present on a rectangular lattice config."""
    raw = config.get("cylindrical_clip")
    if raw is None:
        return []
    issues: list[GeometryIssue] = []
    if not isinstance(raw, dict):
        issues.append(
            GeometryIssue(
                "INVALID_CYLINDRICAL_CLIP",
                "error",
                "cylindrical_clip must be an object with radial_layer_id, radius_cm, and surrounding_material_id",
                "cylindrical_clip",
            )
        )
        return issues
    try:
        parse_cylindrical_clip(config)
    except (TypeError, ValueError) as exc:
        issues.append(
            GeometryIssue(
                "INVALID_CYLINDRICAL_CLIP",
                "error",
                str(exc),
                "cylindrical_clip",
                suggested_fix="Provide valid radial_layer_id, positive radius_cm, and surrounding_material_id",
            )
        )
    return issues


def cell_corner_radii_cm(
    r_idx: int,
    c_idx: int,
    nrows: int,
    ncols: int,
    pitch_cm: float,
) -> tuple[float, float]:
    """Return (r_min_cm, r_max_cm) from origin for a square lattice cell at (r_idx, c_idx)."""
    xc = (c_idx - 0.5 * (ncols - 1)) * pitch_cm
    yc = (0.5 * (nrows - 1) - r_idx) * pitch_cm
    half = 0.5 * pitch_cm
    dx_min = max(0.0, abs(xc) - half)
    dy_min = max(0.0, abs(yc) - half)
    r_min = math.hypot(dx_min, dy_min)
    r_max = math.hypot(abs(xc) + half, abs(yc) + half)
    return r_min, r_max


def cell_outside_clip(
    r_idx: int,
    c_idx: int,
    nrows: int,
    ncols: int,
    pitch_cm: float,
    clip_radius_cm: float,
    tolerance_cm: float = 1e-6,
) -> bool:
    """Return True if any part of the square lattice cell extends beyond clip_radius_cm."""
    _, r_max = cell_corner_radii_cm(r_idx, c_idx, nrows, ncols, pitch_cm)
    return r_max > float(clip_radius_cm) + tolerance_cm


def check_lattice_radial_clipping(
    archetype_id: str,
    config: dict[str, Any],
    radial_stack: RadialLayerStack,
    available_material_ids: set[str],
) -> list[GeometryIssue]:
    """Check rectangular lattice corner cells against cylindrical radial layers (G4/A2)."""
    if archetype_id not in ("square_pin_lattice", "square_prismatic_block_core"):
        return []
    pitch_key = "pitch_cm" if archetype_id == "square_pin_lattice" else "block_pitch_cm"
    pitch = config.get(pitch_key)
    grid = config.get("map")
    if (
        not isinstance(pitch, int | float)
        or isinstance(pitch, bool)
        or float(pitch) <= 0.0
        or not isinstance(grid, list)
        or not grid
        or not isinstance(grid[0], list)
        or not grid[0]
    ):
        return []

    pitch_f = float(pitch)
    nrows = len(grid)
    ncols = len(grid[0])
    issues: list[GeometryIssue] = []

    raw_clip = config.get("cylindrical_clip")
    if raw_clip is not None:
        try:
            clip = parse_cylindrical_clip(config)
        except (TypeError, ValueError):
            return issues
        assert clip is not None
        layers_by_id = {layer.layer_id: layer for layer in radial_stack.layers}
        target_layer = layers_by_id.get(clip.radial_layer_id)
        if target_layer is None:
            issues.append(
                GeometryIssue(
                    "INVALID_CLIP_LAYER",
                    "error",
                    f"cylindrical_clip references unknown radial layer {clip.radial_layer_id!r}",
                    "cylindrical_clip.radial_layer_id",
                    suggested_fix=f"Choose an existing radial layer_id from {sorted(layers_by_id)}",
                    source_basis="M3-T02 (G4/A2): cylindrical clip boundary must reference a declared radial layer",
                )
            )
        else:
            if abs(float(clip.radius_cm) - float(target_layer.inner_radius_cm)) > radial_stack.tolerance_cm:
                issues.append(
                    GeometryIssue(
                        "CLIP_RADIUS_MISMATCH",
                        "error",
                        f"cylindrical_clip radius_cm ({clip.radius_cm:.6f} cm) does not match "
                        f"radial layer {target_layer.layer_id!r} inner_radius_cm "
                        f"({target_layer.inner_radius_cm:.6f} cm)",
                        "cylindrical_clip.radius_cm",
                        suggested_fix=f"Set cylindrical_clip.radius_cm to {target_layer.inner_radius_cm:.6f}",
                        source_basis="M3-T02 (G4/A2): cylindrical clip radius must match the referenced radial layer inner boundary",
                    )
                )
        if clip.surrounding_material_id not in available_material_ids:
            issues.append(
                GeometryIssue(
                    "MISSING_MATERIAL",
                    "error",
                    f"cylindrical_clip surrounding_material_id references missing material {clip.surrounding_material_id!r}",
                    "cylindrical_clip.surrounding_material_id",
                    suggested_fix=f"Import material {clip.surrounding_material_id!r} or select an existing material",
                    source_basis="Section 2.3 pre-run check: every referenced material must exist",
                )
            )
        return issues

    # No clip declared: check whether any lattice cell extends into a cylindrical radial layer.
    if not radial_stack.layers:
        return issues

    for layer in radial_stack.layers:
        crossing_count = 0
        max_r = 0.0
        for r_idx in range(nrows):
            for c_idx in range(ncols):
                _, r_max = cell_corner_radii_cm(r_idx, c_idx, nrows, ncols, pitch_f)
                if r_max > float(layer.inner_radius_cm) + radial_stack.tolerance_cm:
                    crossing_count += 1
                    max_r = max(max_r, r_max)
        if crossing_count > 0:
            issues.append(
                GeometryIssue(
                    "OVERLAP_LATTICE_RADIAL_LAYER",
                    "error",
                    f"Rectangular lattice ({nrows}x{ncols}, pitch={pitch_f:.4f} cm) has {crossing_count} "
                    f"cell(s) extending to r={max_r:.4f} cm, crossing cylindrical radial layer "
                    f"{layer.layer_id!r} (inner_radius={layer.inner_radius_cm:.4f} cm) with no cylindrical_clip declared",
                    f"lattice->{layer.layer_id}",
                    suggested_fix=(
                        f"Declare an explicit cylindrical_clip referencing radial layer {layer.layer_id!r} "
                        f"at radius_cm={layer.inner_radius_cm:.6f} with surrounding_material_id, "
                        f"or reduce the lattice extent"
                    ),
                    source_basis="M3-T02 (G4/A2): rectangular lattice corner cells must not silently overlap cylindrical radial layers",
                )
            )
    return issues
