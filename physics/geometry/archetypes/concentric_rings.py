"""Concentric Rings core archetype behind the Core Archetype Registry (Section 2.3, M2-T08)."""

from __future__ import annotations

import itertools
from typing import Any

import openmc

from physics.geometry.archetypes.base import (
    CoreArchetype,
    GeometryIssue,
    ViewportPrimitive,
)
from physics.geometry.archetypes.builders import resolve_material
from physics.geometry.subparts import SubPartLibrary


class ConcentricRingsArchetype(CoreArchetype):
    archetype_id = "concentric_rings"
    display_name = "Concentric Rings Core"

    def parameter_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "required": ["height_cm", "rings"],
            "properties": {
                "height_cm": {"type": "number", "exclusiveMinimum": 0},
                "rings": {
                    "type": "array",
                    "minItems": 1,
                    "items": {
                        "type": "object",
                        "required": ["ring_id", "inner_radius_cm", "outer_radius_cm", "component_id"],
                        "properties": {
                            "ring_id": {"type": "string", "minLength": 1},
                            "inner_radius_cm": {"type": "number", "minimum": 0},
                            "outer_radius_cm": {"type": "number", "exclusiveMinimum": 0},
                            "component_id": {"type": "string"},
                        },
                    },
                },
                "boundary_type": {"type": "string", "enum": ["vacuum", "reflective"]},
            },
        }

    def validate_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        height = config.get("height_cm")
        rings = config.get("rings")
        if not isinstance(height, int | float) or isinstance(height, bool) or float(height) <= 0.0:
            issues.append(GeometryIssue("INVALID_HEIGHT", "error", "height_cm must be > 0 cm", "height_cm"))
        if not isinstance(rings, list) or not rings:
            issues.append(GeometryIssue("INVALID_RINGS", "error", "rings must be a non-empty list", "rings"))
            return issues

        for idx, ring in enumerate(rings):
            r_in = ring.get("inner_radius_cm")
            r_out = ring.get("outer_radius_cm")
            cid = ring.get("component_id", "")
            if not isinstance(r_in, int | float) or float(r_in) < 0.0:
                issues.append(GeometryIssue("INVALID_INNER_RADIUS", "error", "inner_radius_cm must be >= 0", f"rings[{idx}]"))
            if not isinstance(r_out, int | float) or float(r_out) <= float(r_in or 0.0):
                issues.append(GeometryIssue("INVALID_OUTER_RADIUS", "error", "outer_radius_cm must be > inner_radius_cm", f"rings[{idx}]"))
            if cid != "" and cid not in subparts:
                issues.append(GeometryIssue("UNKNOWN_SUBPART", "error", f"Unknown sub-part {cid!r}", f"rings[{idx}]"))

        for prev, cur in itertools.pairwise(rings):
            if float(cur["inner_radius_cm"]) < float(prev["outer_radius_cm"]) - 1e-6:
                issues.append(
                    GeometryIssue(
                        "CONCENTRIC_RING_OVERLAP",
                        "error",
                        f"Ring {cur['ring_id']!r} inner radius ({cur['inner_radius_cm']} cm) overlaps "
                        f"ring {prev['ring_id']!r} outer radius ({prev['outer_radius_cm']} cm)",
                        f"{prev['ring_id']}->{cur['ring_id']}",
                        suggested_fix=f"Set {cur['ring_id']}.inner_radius_cm >= {prev['outer_radius_cm']} cm",
                    )
                )
        return issues

    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        height = float(config["height_cm"])
        rings: list[dict[str, Any]] = config["rings"]
        boundary = config.get("boundary_type", "vacuum")
        hz = 0.5 * height
        z_bot = openmc.ZPlane(z0=-hz, boundary_type=boundary)
        z_top = openmc.ZPlane(z0=hz, boundary_type=boundary)
        axial = +z_bot & -z_top

        cells: list[openmc.Cell] = []
        for idx, ring in enumerate(rings):
            r_in = float(ring["inner_radius_cm"])
            r_out = float(ring["outer_radius_cm"])
            is_outermost = idx == len(rings) - 1
            c_out = openmc.ZCylinder(
                r=r_out,
                boundary_type=boundary if is_outermost else "transmission",
            )
            radial = -c_out if r_in == 0.0 else (+openmc.ZCylinder(r=r_in) & -c_out)
            cid = ring["component_id"]
            if cid == "":
                cells.append(
                    openmc.Cell(
                        name=f"concentric_blank_void_{ring['ring_id']}",
                        fill=None,
                        region=radial & axial,
                    )
                )
            else:
                part = subparts.require(cid)
                mat = resolve_material(part.material_id, materials)
                cells.append(
                    openmc.Cell(
                        name=f"concentric_ring_{ring['ring_id']}",
                        fill=mat,
                        region=radial & axial,
                    )
                )
        return openmc.Geometry(cells)

    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        height = float(config["height_cm"])
        rings: list[dict[str, Any]] = config["rings"]
        prims: list[ViewportPrimitive] = []
        for ring in rings:
            cid = ring["component_id"]
            if cid == "":
                prims.append(
                    ViewportPrimitive(
                        primitive_id=f"blank_{ring['ring_id']}",
                        kind="blank_cell",
                        center_cm=(0.0, 0.0, 0.0),
                        dimensions_cm={
                            "inner_radius_cm": float(ring["inner_radius_cm"]),
                            "outer_radius_cm": float(ring["outer_radius_cm"]),
                            "height_cm": height,
                        },
                        is_blank_cell=True,
                        label="UNFILLED VOID CELL",
                    )
                )
            else:
                part = subparts.require(cid)
                prims.append(
                    ViewportPrimitive(
                        primitive_id=f"ring_{ring['ring_id']}",
                        kind="annulus",
                        center_cm=(0.0, 0.0, 0.0),
                        dimensions_cm={
                            "inner_radius_cm": float(ring["inner_radius_cm"]),
                            "outer_radius_cm": float(ring["outer_radius_cm"]),
                            "height_cm": height,
                        },
                        material_id=part.material_id,
                        label=part.name,
                    )
                )
        return prims
