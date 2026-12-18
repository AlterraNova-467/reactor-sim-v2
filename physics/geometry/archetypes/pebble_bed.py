"""Pebble Bed core archetype behind the Core Archetype Registry (Section 2.3, M2-T08)."""

from __future__ import annotations

from typing import Any

import openmc

from physics.geometry.archetypes.base import (
    CoreArchetype,
    GeometryIssue,
    ViewportPrimitive,
)
from physics.geometry.archetypes.builders import build_subpart_universe, resolve_material
from physics.geometry.packing.pebble_packing import (
    compute_packing_fraction_range,
    pack_pebbles_in_cylinder,
)
from physics.geometry.subparts import SubPartLibrary


class PebbleBedArchetype(CoreArchetype):
    archetype_id = "pebble_bed"
    display_name = "Pebble Bed Core"

    def parameter_schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "required": [
                "cylinder_radius_cm",
                "cylinder_height_cm",
                "pebble_component_id",
                "target_packing_fraction",
                "seed",
            ],
            "properties": {
                "cylinder_radius_cm": {"type": "number", "exclusiveMinimum": 0},
                "cylinder_height_cm": {"type": "number", "exclusiveMinimum": 0},
                "pebble_component_id": {"type": "string", "minLength": 1},
                "target_packing_fraction": {"type": "number", "exclusiveMinimum": 0, "maximum": 1},
                "seed": {"type": "integer"},
                "coolant_material_id": {"type": "string", "minLength": 1},
                "boundary_type": {"type": "string", "enum": ["vacuum", "reflective"]},
            },
        }

    def validate_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        r_cyl = config.get("cylinder_radius_cm")
        h_cyl = config.get("cylinder_height_cm")
        peb_id = config.get("pebble_component_id")
        target_pf = config.get("target_packing_fraction")
        seed = config.get("seed")

        if not isinstance(r_cyl, int | float) or isinstance(r_cyl, bool) or float(r_cyl) <= 0.0:
            issues.append(GeometryIssue("INVALID_RADIUS", "error", "cylinder_radius_cm must be > 0 cm", "cylinder_radius_cm"))
        if not isinstance(h_cyl, int | float) or isinstance(h_cyl, bool) or float(h_cyl) <= 0.0:
            issues.append(GeometryIssue("INVALID_HEIGHT", "error", "cylinder_height_cm must be > 0 cm", "cylinder_height_cm"))
        if not isinstance(seed, int) or isinstance(seed, bool):
            issues.append(GeometryIssue("INVALID_SEED", "error", "seed must be an integer for reproducible packing", "seed"))
        if not isinstance(peb_id, str) or peb_id not in subparts:
            issues.append(GeometryIssue("UNKNOWN_PEBBLE_SUBPART", "error", f"Unknown pebble_component_id {peb_id!r}", "pebble_component_id"))
            return issues

        if not issues:
            pebble = subparts.require(peb_id)
            r_peb = pebble.shape.bounding_radius_cm()
            try:
                pf_range = compute_packing_fraction_range(float(r_cyl), float(h_cyl), r_peb)
            except ValueError as exc:
                issues.append(GeometryIssue("INVALID_PEBBLE_GEOMETRY", "error", str(exc)))
                return issues
            if (
                not isinstance(target_pf, int | float)
                or isinstance(target_pf, bool)
                or float(target_pf) <= 0.0
                or float(target_pf) > pf_range.max_geometric_pf
            ):
                issues.append(
                    GeometryIssue(
                        "PACKING_FRACTION_OUT_OF_RANGE",
                        "error",
                        f"target_packing_fraction ({target_pf}) exceeds computed geometric upper bound "
                        f"({pf_range.max_geometric_pf:.6f})",
                        "target_packing_fraction",
                        suggested_fix=f"Choose a packing fraction <= {pf_range.max_geometric_pf:.4f}",
                    )
                )
        return issues

    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        r_cyl = float(config["cylinder_radius_cm"])
        h_cyl = float(config["cylinder_height_cm"])
        pebble = subparts.require(config["pebble_component_id"])
        r_peb = pebble.shape.bounding_radius_cm()
        bg_mat = resolve_material(config.get("coolant_material_id"), materials)
        boundary = config.get("boundary_type", "vacuum")

        packing = pack_pebbles_in_cylinder(
            cylinder_radius_cm=r_cyl,
            cylinder_height_cm=h_cyl,
            pebble_radius_cm=r_peb,
            target_packing_fraction=float(config["target_packing_fraction"]),
            seed=int(config["seed"]),
        )
        pebble_univ = build_subpart_universe(pebble, subparts, materials, background_material=bg_mat)

        trisos = [
            openmc.model.TRISO(r_peb, pebble_univ, center)
            for center in packing.centers_cm
        ]
        hz = 0.5 * h_cyl
        cyl = openmc.ZCylinder(r=r_cyl, boundary_type=boundary)
        z_bot = openmc.ZPlane(z0=-hz, boundary_type=boundary)
        z_top = openmc.ZPlane(z0=hz, boundary_type=boundary)
        core_region = -cyl & +z_bot & -z_top

        ll = (-r_cyl, -r_cyl, -hz)
        ur = (r_cyl, r_cyl, hz)
        shape = (
            max(1, round(2.0 * r_cyl / (4.0 * r_peb))),
            max(1, round(2.0 * r_cyl / (4.0 * r_peb))),
            max(1, round(h_cyl / (4.0 * r_peb))),
        )
        lattice = openmc.model.create_triso_lattice(
            trisos, ll, tuple((u - l) / n for l, u, n in zip(ll, ur, shape, strict=True)), shape, bg_mat
        )
        root_cell = openmc.Cell(name="pebble_bed_core", fill=lattice, region=core_region)
        return openmc.Geometry([root_cell])

    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        pebble = subparts.require(config["pebble_component_id"])
        r_peb = pebble.shape.bounding_radius_cm()
        packing = pack_pebbles_in_cylinder(
            cylinder_radius_cm=float(config["cylinder_radius_cm"]),
            cylinder_height_cm=float(config["cylinder_height_cm"]),
            pebble_radius_cm=r_peb,
            target_packing_fraction=float(config["target_packing_fraction"]),
            seed=int(config["seed"]),
        )
        return [
            ViewportPrimitive(
                primitive_id=f"pebble_{idx}",
                kind="sphere",
                center_cm=center,
                dimensions_cm={"radius_cm": r_peb},
                material_id=pebble.material_id,
                label=pebble.name,
            )
            for idx, center in enumerate(packing.centers_cm)
        ]
