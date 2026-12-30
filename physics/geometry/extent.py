"""Core height, radial extent, and tally/source bounding boxes from archetype parameters.

Every extent is derived from the declared geometry. Arbitrary fallback radii are forbidden
(Section 0.2). Axial stacks, when present, supply the modeled z bounds.
"""

from __future__ import annotations

import math
from typing import Any

from physics.geometry.archetypes.clipping import parse_cylindrical_clip
from physics.geometry.axial import AxialFeatureKind, AxialStack


class CoreExtentError(ValueError):
    """Raised when a core bounding box or outer radius cannot be determined."""


def resolve_core_height_cm(archetype_config: dict[str, Any]) -> float:
    """Return the modeled core height in cm for the active archetype."""
    if archetype_config.get("cylinder_height_cm") is not None:
        height = float(archetype_config["cylinder_height_cm"])
    elif archetype_config.get("height_cm") is not None:
        height = float(archetype_config["height_cm"])
    else:
        raise CoreExtentError(
            "Core height is undefined: pebble-bed designs require cylinder_height_cm "
            "and other archetypes require height_cm"
        )
    if not math.isfinite(height) or height <= 0.0:
        raise CoreExtentError(f"Core height must be > 0 cm, got {height!r}")
    return height


def resolve_axial_z_bounds_cm(
    archetype_config: dict[str, Any],
    axial_stack: AxialStack | None = None,
) -> tuple[float, float]:
    """Return modeled (z_bottom_cm, z_top_cm).

    Axial stacks, when supplied, must already be aligned so the active fuel band
    occupies the origin-centered archetype height. Radial layers use the full
    translated stack. Tally and source boxes keep the origin-centered core height.
    """
    if axial_stack is not None:
        return (float(axial_stack.z_min_cm), float(axial_stack.z_max_cm))
    height = resolve_core_height_cm(archetype_config)
    hz = 0.5 * height
    return (-hz, hz)


def align_axial_stack_to_active_height(
    axial_stack: AxialStack,
    height_cm: float,
) -> AxialStack:
    """Translate declared axial layers so active fuel occupies [-height/2, +height/2].

    M3 tally axial meshes and the M4 TH mesh both use the origin-centered archetype
    height. Declared fixture coordinates (for example AP1000 fuel from 0.0 to
    426.72 cm) are a rigid shift of that band. Relative layer thicknesses are
    preserved. The active-fuel span must equal the archetype height.
    """
    height = float(height_cm)
    if not math.isfinite(height) or height <= 0.0:
        raise CoreExtentError(f"Core height must be > 0 cm, got {height_cm!r}")
    fuel_layers = [
        layer for layer in axial_stack.layers if layer.feature == AxialFeatureKind.ENRICHMENT_ZONE
    ]
    if not fuel_layers:
        raise CoreExtentError(
            "Axial stack declares no enrichment_zone; cannot align active fuel to the core height"
        )
    fuel_bottom = min(float(layer.z_bottom_cm) for layer in fuel_layers)
    fuel_top = max(float(layer.z_top_cm) for layer in fuel_layers)
    fuel_height = fuel_top - fuel_bottom
    if abs(fuel_height - height) > 1.0e-9 * max(1.0, height):
        raise CoreExtentError(
            f"Active fuel height {fuel_height} cm in axial_layers does not equal "
            f"the archetype core height {height} cm"
        )
    shift = -0.5 * height - fuel_bottom
    return axial_stack.translated(shift)


def _hex_flat_to_flat_cm(archetype_config: dict[str, Any]) -> tuple[float, str]:
    rings = archetype_config.get("rings")
    if not isinstance(rings, list) or not rings:
        raise CoreExtentError("Hexagonal archetype requires a non-empty rings list")
    pitch_raw = archetype_config.get("block_pitch_cm", archetype_config.get("pitch_cm"))
    if pitch_raw is None:
        raise CoreExtentError("Hexagonal archetype requires pitch_cm or block_pitch_cm")
    pitch = float(pitch_raw)
    if pitch <= 0.0:
        raise CoreExtentError(f"Hexagonal pitch must be > 0 cm, got {pitch!r}")
    orientation = str(archetype_config.get("orientation", "y"))
    if orientation not in ("x", "y"):
        raise CoreExtentError(f"Hexagonal orientation must be 'x' or 'y', got {orientation!r}")
    flat_to_flat = (2 * len(rings) - 1) * pitch
    return flat_to_flat, orientation


def hex_core_half_widths_cm(archetype_config: dict[str, Any]) -> tuple[float, float]:
    """Axis-aligned half-widths of the hexagonal core outer prism (cm).

    OpenMC HexagonalPrism orientation 'x' places two faces perpendicular to x;
    orientation 'y' places two faces perpendicular to y.
    """
    flat_to_flat, orientation = _hex_flat_to_flat_cm(archetype_config)
    half_ftf = 0.5 * flat_to_flat
    half_corner = flat_to_flat / math.sqrt(3.0)
    if orientation == "x":
        return (half_ftf, half_corner)
    return (half_corner, half_ftf)


def resolve_core_outer_radius_cm(
    archetype_id: str,
    archetype_config: dict[str, Any],
    radial_core_outer_radius_cm: float | None = None,
) -> float:
    """Return the core outer radial extent used to attach cylindrical radial layers."""
    if radial_core_outer_radius_cm is not None:
        radius = float(radial_core_outer_radius_cm)
        if radius <= 0.0:
            raise CoreExtentError(f"radial stack core_outer_radius_cm must be > 0, got {radius!r}")
        return radius

    clip = parse_cylindrical_clip(archetype_config)
    if clip is not None:
        return float(clip.radius_cm)

    if archetype_id == "pebble_bed" or archetype_config.get("cylinder_radius_cm") is not None:
        radius = float(archetype_config["cylinder_radius_cm"])
        if radius <= 0.0:
            raise CoreExtentError(f"cylinder_radius_cm must be > 0, got {radius!r}")
        return radius

    rings = archetype_config.get("rings")
    if archetype_id == "concentric_rings" or (
        isinstance(rings, list) and rings and isinstance(rings[0], dict)
    ):
        outers = [float(ring["outer_radius_cm"]) for ring in rings]
        radius = max(outers)
        if radius <= 0.0:
            raise CoreExtentError("concentric rings outermost outer_radius_cm must be > 0")
        return radius

    if archetype_id in ("hexagonal_pin_lattice", "hexagonal_prismatic_block_core") or (
        isinstance(rings, list) and rings and isinstance(rings[0], list)
    ):
        flat_to_flat, _orientation = _hex_flat_to_flat_cm(archetype_config)
        # Circumradius of the outer hexagon (vertex to center).
        return flat_to_flat / math.sqrt(3.0)

    grid = archetype_config.get("map")
    pitch_raw = archetype_config.get("block_pitch_cm", archetype_config.get("pitch_cm"))
    if isinstance(grid, list) and grid and isinstance(grid[0], list) and grid[0] and pitch_raw is not None:
        nx = len(grid[0])
        ny = len(grid)
        pitch = float(pitch_raw)
        return 0.5 * math.hypot(nx * pitch, ny * pitch)

    raise CoreExtentError(
        f"Cannot determine core outer radius for archetype {archetype_id!r} from {sorted(archetype_config)}"
    )


def resolve_core_bounding_box(
    archetype_config: dict[str, Any],
    *,
    archetype_id: str | None = None,
    axial_stack: AxialStack | None = None,
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[int, int]]:
    """Compute core bounding box (lower_left_cm, upper_right_cm) and assembly (nx, ny)."""
    # Tally and source boxes stay on the origin-centered archetype height so M3
    # axial edges remain aligned with the M4 TH mesh. Geometry placement uses the
    # translated axial stack separately. The axial_stack argument is retained for
    # call-site compatibility.
    _ = axial_stack
    z_bot, z_top = resolve_axial_z_bounds_cm(archetype_config, None)

    grid = archetype_config.get("map")
    pitch_raw = archetype_config.get("block_pitch_cm", archetype_config.get("pitch_cm"))
    if (
        isinstance(grid, list)
        and grid
        and isinstance(grid[0], list)
        and grid[0]
        and pitch_raw is not None
    ):
        ny = len(grid)
        nx = len(grid[0])
        pitch = float(pitch_raw)
        hx = 0.5 * nx * pitch
        hy = 0.5 * ny * pitch
        clip = parse_cylindrical_clip(archetype_config)
        if clip is not None:
            r = float(clip.radius_cm)
            hx = min(hx, r)
            hy = min(hy, r)
        return ((-hx, -hy, z_bot), (hx, hy, z_top), (nx, ny))

    clip = parse_cylindrical_clip(archetype_config)
    if clip is not None:
        r = float(clip.radius_cm)
        return ((-r, -r, z_bot), (r, r, z_top), (10, 10))

    if archetype_config.get("cylinder_radius_cm") is not None:
        r = float(archetype_config["cylinder_radius_cm"])
        if r <= 0.0:
            raise CoreExtentError(f"cylinder_radius_cm must be > 0, got {r!r}")
        return ((-r, -r, z_bot), (r, r, z_top), (10, 10))

    rings = archetype_config.get("rings")
    if isinstance(rings, list) and rings and isinstance(rings[0], dict):
        r = max(float(ring["outer_radius_cm"]) for ring in rings)
        return ((-r, -r, z_bot), (r, r, z_top), (10, 10))

    if isinstance(rings, list) and rings and isinstance(rings[0], list):
        hx, hy = hex_core_half_widths_cm(archetype_config)
        n = max(1, 2 * len(rings) - 1)
        return ((-hx, -hy, z_bot), (hx, hy, z_top), (n, n))

    aid = archetype_id or "unknown"
    raise CoreExtentError(
        f"Cannot determine core bounding box for archetype {aid!r}; "
        "refusing hardcoded core_radius_cm fallback"
    )
