"""Hexagonal Prismatic Block Core archetype (Section 2.3)."""

from __future__ import annotations

import math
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
from physics.geometry.subparts import SubPartLibrary


class HexagonalPrismaticBlockArchetype(CoreArchetype):
    archetype_id = "hexagonal_prismatic_block_core"
    display_name = "Hexagonal Prismatic Block Core"

    def parameter_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "required": ["block_pitch_cm", "height_cm", "rings"],
            "properties": {
                "block_pitch_cm": {"type": "number", "exclusiveMinimum": 0},
                "height_cm": {"type": "number", "exclusiveMinimum": 0},
                "rings": {
                    "type": "array",
                    "minItems": 1,
                    "items": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                },
                "block_channels": {"type": "object"},
                "orientation": {"type": "string", "enum": ["x", "y"]},
                "gap_material_id": {"type": "string", "minLength": 1},
                "boundary_type": {"type": "string", "enum": ["vacuum", "reflective"]},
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
        rings = config.get("rings")
        block_channels: dict[str, list[dict[str, Any]]] = config.get("block_channels", {})
        if not isinstance(pitch, int | float) or isinstance(pitch, bool) or float(pitch) <= 0.0:
            issues.append(GeometryIssue("INVALID_PITCH", "error", "block_pitch_cm must be > 0 cm", "block_pitch_cm"))
        if not isinstance(height, int | float) or isinstance(height, bool) or float(height) <= 0.0:
            issues.append(GeometryIssue("INVALID_HEIGHT", "error", "height_cm must be > 0 cm", "height_cm"))
        if not isinstance(rings, list) or not rings:
            issues.append(GeometryIssue("INVALID_RINGS", "error", "rings must be a non-empty list", "rings"))
            return issues
        num_rings = len(rings)
        for idx, ring in enumerate(rings):
            ring_index = num_rings - 1 - idx
            expected = 1 if ring_index == 0 else 6 * ring_index
            if not isinstance(ring, list) or len(ring) != expected:
                issues.append(
                    GeometryIssue("INVALID_RING_LENGTH", "error", f"Hex ring {idx} must have {expected} blocks", f"rings[{idx}]")
                )
                continue
            for pos, cid in enumerate(ring):
                if cid != "" and cid not in subparts:
                    issues.append(
                        GeometryIssue("UNKNOWN_SUBPART", "error", f"Unknown block {cid!r}", f"rings[{idx}][{pos}]")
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
        return issues

    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        pitch = float(config["block_pitch_cm"])
        height = float(config["height_cm"])
        rings: list[list[str]] = config["rings"]
        block_channels: dict[str, list[dict[str, Any]]] = config.get("block_channels", {})
        orientation = config.get("orientation", "y")
        gap_mat = resolve_material(config.get("gap_material_id"), materials)
        boundary = config.get("boundary_type", "vacuum")

        univ_cache: dict[str, openmc.Universe] = {}
        void_univ = make_void_universe("hex_block_blank_void")

        lat_rings: list[list[openmc.Universe]] = []
        for ring in rings:
            u_ring: list[openmc.Universe] = []
            for cid in ring:
                if cid == "":
                    u_ring.append(void_univ)
                else:
                    if cid not in univ_cache:
                        univ_cache[cid] = build_subpart_universe(
                            subparts.require(cid),
                            subparts,
                            materials,
                            background_material=gap_mat,
                            channel_placements=block_channels.get(cid),
                        )
                    u_ring.append(univ_cache[cid])
            lat_rings.append(u_ring)

        lattice = openmc.HexLattice(name="hex_prismatic_block_lattice")
        lattice.center = (0.0, 0.0)
        lattice.pitch = (pitch,)
        lattice.orientation = orientation
        lattice.universes = lat_rings
        if gap_mat is not None:
            lattice.outer = openmc.Universe(cells=[openmc.Cell(fill=gap_mat)])

        outer_flat_to_flat = (2 * len(rings) - 1) * pitch
        edge_len = outer_flat_to_flat / math.sqrt(3.0)
        prism = openmc.model.HexagonalPrism(
            edge_length=edge_len,
            orientation=orientation,
            boundary_type=boundary,
        )
        hz = 0.5 * height
        bound_region = (
            -prism
            & +openmc.ZPlane(z0=-hz, boundary_type=boundary)
            & -openmc.ZPlane(z0=hz, boundary_type=boundary)
        )
        root_cell = openmc.Cell(name="hex_prismatic_block_core", fill=lattice, region=bound_region)
        return openmc.Geometry([root_cell])

    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        pitch = float(config["block_pitch_cm"])
        height = float(config["height_cm"])
        rings: list[list[str]] = config["rings"]
        primitives: list[ViewportPrimitive] = []
        num_rings = len(rings)
        for idx, ring in enumerate(rings):
            r_num = num_rings - 1 - idx
            for pos, cid in enumerate(ring):
                if r_num == 0:
                    x, y = 0.0, 0.0
                else:
                    angle = 2.0 * math.pi * pos / (6 * r_num)
                    x = r_num * pitch * math.cos(angle)
                    y = r_num * pitch * math.sin(angle)
                if cid == "":
                    primitives.append(
                        ViewportPrimitive(
                            primitive_id=f"blank_r{r_num}_{pos}",
                            kind="blank_cell",
                            center_cm=(x, y, 0.0),
                            dimensions_cm={"flat_to_flat_cm": pitch, "height_cm": height},
                            is_blank_cell=True,
                            label="UNFILLED VOID CELL",
                        )
                    )
                else:
                    part = subparts.require(cid)
                    primitives.append(
                        ViewportPrimitive(
                            primitive_id=f"{cid}_r{r_num}_{pos}",
                            kind="hex_prism",
                            center_cm=(x, y, 0.0),
                            dimensions_cm={"flat_to_flat_cm": pitch, "height_cm": height},
                            material_id=part.material_id,
                            label=part.name,
                        )
                    )
        return primitives
