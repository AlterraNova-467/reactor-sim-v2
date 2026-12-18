"""Square Prismatic Block Core archetype (Section 2.3)."""

from __future__ import annotations

from typing import Any

import openmc

from physics.geometry.archetypes.base import (
    CoreArchetype,
    GeometryIssue,
    ViewportPrimitive,
)
from physics.geometry.archetypes.builders import (
    build_subpart_universe,
    make_void_universe,
    resolve_material,
)
from physics.geometry.archetypes.clipping import (
    cell_outside_clip,
    parse_cylindrical_clip,
    validate_cylindrical_clip_config,
)
from physics.geometry.subparts import SubPartLibrary


class SquarePrismaticBlockArchetype(CoreArchetype):
    archetype_id = "square_prismatic_block_core"
    display_name = "Square Prismatic Block Core"

    def parameter_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "required": ["block_pitch_cm", "height_cm", "map"],
            "properties": {
                "block_pitch_cm": {"type": "number", "exclusiveMinimum": 0},
                "height_cm": {"type": "number", "exclusiveMinimum": 0},
                "map": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                },
                "block_channels": {"type": "object"},
                "block_walls": {"type": "object"},
                "gap_material_id": {"type": "string", "minLength": 1},
                "boundary_type": {"type": "string", "enum": ["vacuum", "reflective"]},
                "cylindrical_clip": {
                    "type": "object",
                    "required": ["radial_layer_id", "radius_cm", "surrounding_material_id"],
                    "properties": {
                        "radial_layer_id": {"type": "string", "minLength": 1},
                        "radius_cm": {"type": "number", "exclusiveMinimum": 0},
                        "surrounding_material_id": {"type": "string", "minLength": 1},
                    },
                },
            },
        }

    def validate_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        pitch = config.get("block_pitch_cm")
        height = config.get("height_cm")
        grid = config.get("map")
        block_channels: dict[str, list[dict[str, Any]]] = config.get("block_channels", {})
        block_walls: dict[str, dict[str, Any]] = config.get("block_walls", {})
        if not isinstance(pitch, int | float) or isinstance(pitch, bool) or float(pitch) <= 0.0:
            issues.append(GeometryIssue("INVALID_PITCH", "error", "block_pitch_cm must be > 0 cm", "block_pitch_cm"))
        if not isinstance(height, int | float) or isinstance(height, bool) or float(height) <= 0.0:
            issues.append(GeometryIssue("INVALID_HEIGHT", "error", "height_cm must be > 0 cm", "height_cm"))
        if not isinstance(grid, list) or not grid:
            issues.append(GeometryIssue("INVALID_MAP", "error", "map must be a non-empty 2D list", "map"))
            return issues
        for r_idx, row in enumerate(grid):
            for c_idx, cid in enumerate(row):
                if cid != "" and cid not in subparts:
                    issues.append(
                        GeometryIssue("UNKNOWN_SUBPART", "error", f"Unknown block sub-part {cid!r}", f"map[{r_idx}][{c_idx}]")
                    )
        for bid, placements in block_channels.items():
            if bid not in subparts:
                issues.append(GeometryIssue("UNKNOWN_BLOCK", "error", f"Unknown block {bid!r}", f"block_channels.{bid}"))
            for idx, p in enumerate(placements):
                ch_id = p.get("component_id")
                if ch_id not in subparts:
                    issues.append(
                        GeometryIssue("UNKNOWN_CHANNEL", "error", f"Unknown channel {ch_id!r}", f"block_channels.{bid}[{idx}]")
                    )
        block_walls: dict[str, dict[str, Any]] = config.get("block_walls", {})
        for bid, wall in block_walls.items():
            if bid not in subparts:
                issues.append(GeometryIssue("UNKNOWN_BLOCK", "error", f"Unknown block {bid!r}", f"block_walls.{bid}"))
            if not isinstance(wall, dict):
                issues.append(GeometryIssue("INVALID_BLOCK_WALL", "error", f"block_walls.{bid} must be an object", f"block_walls.{bid}"))
                continue
            w_in = wall.get("inner_width_cm")
            w_out = wall.get("outer_width_cm")
            w_mat = wall.get("material_id")
            if (
                not isinstance(w_in, int | float)
                or isinstance(w_in, bool)
                or not isinstance(w_out, int | float)
                or isinstance(w_out, bool)
                or float(w_in) <= 0.0
                or float(w_out) <= float(w_in)
            ):
                issues.append(
                    GeometryIssue(
                        "INVALID_BLOCK_WALL",
                        "error",
                        f"Block {bid!r} wall requires 0 < inner_width_cm < outer_width_cm, got inner={w_in!r}, outer={w_out!r}",
                        f"block_walls.{bid}",
                        suggested_fix="Set explicit positive inner_width_cm < outer_width_cm <= block_pitch_cm",
                    )
                )
            elif isinstance(pitch, int | float) and not isinstance(pitch, bool) and float(w_out) > float(pitch):
                issues.append(
                    GeometryIssue(
                        "OVERLAP_BLOCK_WALL",
                        "error",
                        f"Block {bid!r} wall outer_width_cm ({float(w_out):.4f} cm) exceeds block_pitch_cm ({float(pitch):.4f} cm)",
                        f"block_walls.{bid}",
                        suggested_fix=f"Reduce outer_width_cm to <= {float(pitch):.4f} cm or increase block_pitch_cm",
                    )
                )
            if not isinstance(w_mat, str) or not w_mat.strip():
                issues.append(
                    GeometryIssue(
                        "UNDEFINED_BLOCK_WALL_MATERIAL",
                        "error",
                        f"Block {bid!r} square-annulus wall requires an explicit material_id",
                        f"block_walls.{bid}.material_id",
                        suggested_fix="Assign an explicit catalog material_id to block_walls",
                    )
                )
        issues.extend(validate_cylindrical_clip_config(config))
        return issues

    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        pitch = float(config["block_pitch_cm"])
        height = float(config["height_cm"])
        grid: list[list[str]] = config["map"]
        block_channels: dict[str, list[dict[str, Any]]] = config.get("block_channels", {})
        block_walls: dict[str, dict[str, Any]] = config.get("block_walls", {})
        nrows = len(grid)
        ncols = len(grid[0])
        gap_mat = resolve_material(config.get("gap_material_id"), materials)
        boundary = config.get("boundary_type", "vacuum")

        clip = parse_cylindrical_clip(config)
        surrounding_univ: openmc.Universe | None = None
        if clip is not None:
            surr_mat = resolve_material(clip.surrounding_material_id, materials)
            surrounding_univ = openmc.Universe(
                name="cylindrical_clip_surrounding",
                cells=[openmc.Cell(name="cylindrical_clip_surrounding_cell", fill=surr_mat)],
            )

        univ_cache: dict[str, openmc.Universe] = {}
        void_univ = make_void_universe("square_block_blank_void")

        lat_universes: list[list[openmc.Universe]] = []
        for r_idx, row in enumerate(grid):
            u_row: list[openmc.Universe] = []
            for c_idx, cid in enumerate(row):
                if clip is not None and cell_outside_clip(r_idx, c_idx, nrows, ncols, pitch, clip.radius_cm):
                    assert surrounding_univ is not None
                    u_row.append(surrounding_univ)
                elif cid == "":
                    u_row.append(void_univ)
                else:
                    if cid not in univ_cache:
                        univ_cache[cid] = build_subpart_universe(
                            subparts.require(cid),
                            subparts,
                            materials,
                            background_material=gap_mat,
                            channel_placements=block_channels.get(cid),
                            square_annulus_wall=block_walls.get(cid),
                        )
                    u_row.append(univ_cache[cid])
            lat_universes.append(u_row)

        lattice = openmc.RectLattice(name="square_prismatic_block_lattice")
        lattice.pitch = (pitch, pitch)
        lattice.lower_left = (-0.5 * ncols * pitch, -0.5 * nrows * pitch)
        lattice.universes = lat_universes
        if surrounding_univ is not None:
            lattice.outer = surrounding_univ
        elif gap_mat is not None:
            lattice.outer = openmc.Universe(cells=[openmc.Cell(fill=gap_mat)])

        hz = 0.5 * height
        if clip is not None:
            bound_region = (
                -openmc.ZCylinder(r=float(clip.radius_cm), boundary_type=boundary)
                & +openmc.ZPlane(z0=-hz, boundary_type=boundary)
                & -openmc.ZPlane(z0=hz, boundary_type=boundary)
            )
        else:
            hx = 0.5 * ncols * pitch
            hy = 0.5 * nrows * pitch
            bound_region = (
                +openmc.XPlane(x0=-hx, boundary_type=boundary)
                & -openmc.XPlane(x0=hx, boundary_type=boundary)
                & +openmc.YPlane(y0=-hy, boundary_type=boundary)
                & -openmc.YPlane(y0=hy, boundary_type=boundary)
                & +openmc.ZPlane(z0=-hz, boundary_type=boundary)
                & -openmc.ZPlane(z0=hz, boundary_type=boundary)
            )
        root_cell = openmc.Cell(name="square_prismatic_block_core", fill=lattice, region=bound_region)
        return openmc.Geometry([root_cell])

    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        pitch = float(config["block_pitch_cm"])
        height = float(config["height_cm"])
        grid: list[list[str]] = config["map"]
        nrows = len(grid)
        ncols = len(grid[0])
        clip = parse_cylindrical_clip(config)
        primitives: list[ViewportPrimitive] = []
        for r_idx, row in enumerate(grid):
            y = (0.5 * (nrows - 1) - r_idx) * pitch
            for c_idx, cid in enumerate(row):
                if clip is not None and cell_outside_clip(r_idx, c_idx, nrows, ncols, pitch, clip.radius_cm):
                    continue
                x = (c_idx - 0.5 * (ncols - 1)) * pitch
                if cid == "":
                    primitives.append(
                        ViewportPrimitive(
                            primitive_id=f"blank_{r_idx}_{c_idx}",
                            kind="blank_cell",
                            center_cm=(x, y, 0.0),
                            dimensions_cm={"width_cm": pitch, "height_cm": height},
                            is_blank_cell=True,
                            label="UNFILLED VOID CELL",
                        )
                    )
                else:
                    part = subparts.require(cid)
                    primitives.append(
                        ViewportPrimitive(
                            primitive_id=f"{cid}_{r_idx}_{c_idx}",
                            kind="box",
                            center_cm=(x, y, 0.0),
                            dimensions_cm={"width_cm": pitch, "height_cm": height},
                            material_id=part.material_id,
                            label=part.name,
                        )
                    )
        return primitives
