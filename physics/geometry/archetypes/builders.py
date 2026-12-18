"""Shared heterogeneous OpenMC universe builders for user-defined sub-parts (M2-T04).

Supports:
- Flow around pins (concentric pellet -> gap -> clad inside coolant background)
- Multiple channels in blocks (explicit (x_cm, y_cm) child channel positions)
- Pins inside blocks (concentric pins placed at channel positions inside a block)
- Pool type and mixed coolant configurations
- Blank cells as explicit void universes (fill=None, never placeholder materials)
Zero homogenization occurs anywhere in this module.
"""

from __future__ import annotations

from typing import Any

import openmc

from physics.geometry.shapes import AnnularShape, SquareShape
from physics.geometry.subparts import SubPart, SubPartLibrary


def make_void_universe(name: str = "blank_void_cell") -> openmc.Universe:
    """Create an explicit void OpenMC universe for an unfilled blank cell (Section 2.3)."""
    cell = openmc.Cell(name=name, fill=None)
    return openmc.Universe(name=name, cells=[cell])


def resolve_material(
    material_id: str | None,
    materials: dict[str, openmc.Material],
) -> openmc.Material | None:
    if material_id is None:
        return None
    return materials.get(material_id)


def build_subpart_universe(
    subpart: SubPart,
    subparts: SubPartLibrary,
    materials: dict[str, openmc.Material],
    background_material: openmc.Material | None = None,
    channel_placements: list[dict[str, Any]] | None = None,
    square_annulus_wall: dict[str, Any] | None = None,
) -> openmc.Universe:
    """Build a heterogeneous OpenMC Universe for a user-defined SubPart.

    If channel_placements is provided (for blocks with multiple channels or pins
    inside blocks), each entry specifies component_id, x_cm, y_cm and is placed
    as a distinct heterogeneous region inside the block matrix material.
    Otherwise, if subpart.children is non-empty, children are built as nested
    concentric regions ordered from innermost to outermost bounding radius.
    """
    cells: list[openmc.Cell] = []

    if channel_placements:
        outside_all_channels: openmc.Region | None = None
        bore_fills: list[tuple[float, int, SubPart, float, float, str]] = []
        for idx, placement in enumerate(channel_placements):
            child = subparts.require(placement["component_id"])
            cx = float(placement.get("x_cm", 0.0))
            cy = float(placement.get("y_cm", 0.0))
            child_region = child.shape.build_openmc_region(center_xy=(cx, cy))
            if child.children:
                child_univ = build_subpart_universe(
                    child,
                    subparts,
                    materials,
                    background_material=resolve_material(child.material_id, materials),
                )
                child_cell = openmc.Cell(
                    name=f"{subpart.component_id}_{child.component_id}_{idx}",
                    fill=child_univ,
                    region=child_region,
                )
                child_cell.translation = (cx, cy, 0.0)
            else:
                child_cell = openmc.Cell(
                    name=f"{subpart.component_id}_{child.component_id}_{idx}",
                    fill=resolve_material(child.material_id, materials),
                    region=child_region,
                )
            cells.append(child_cell)
            comp = ~child_region
            outside_all_channels = comp if outside_all_channels is None else (outside_all_channels & comp)

            explicit_fill = placement.get("interior_fill", child.interior_fill)
            if explicit_fill is not None:
                if not isinstance(child.shape, AnnularShape):
                    raise ValueError(
                        f"interior_fill declared for non-annular channel {child.component_id!r}"
                    )
                bore_fills.append(
                    (float(child.shape.inner_radius_cm), idx, child, cx, cy, str(explicit_fill))
                )

        # Build bore interior cells from smallest to largest inner radius so nested
        # annular channels with distinct interior_fill values never overlap.
        claimed_bores: list[openmc.Region] = []
        bore_fills.sort(key=lambda item: item[0])
        for _r_in, idx, child, cx, cy, fill_id in bore_fills:
            assert isinstance(child.shape, AnnularShape)
            bore_region = child.shape.build_interior_region(center_xy=(cx, cy))
            effective_bore = bore_region
            if outside_all_channels is not None:
                effective_bore = effective_bore & outside_all_channels
            for prev_bore in claimed_bores:
                effective_bore = effective_bore & ~prev_bore
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_{child.component_id}_{idx}_interior_fill",
                    fill=resolve_material(fill_id, materials),
                    region=effective_bore,
                )
            )
            claimed_bores.append(bore_region)

        matrix_mat = resolve_material(subpart.material_id, materials)
        if square_annulus_wall is not None:
            inner_w = float(square_annulus_wall["inner_width_cm"])
            outer_w = float(square_annulus_wall["outer_width_cm"])
            if inner_w <= 0.0 or outer_w <= inner_w:
                raise ValueError(
                    f"Invalid square_annulus_wall widths on {subpart.component_id!r}: "
                    f"inner={inner_w}, outer={outer_w}"
                )
            wall_mat_id = square_annulus_wall.get("material_id")
            if not isinstance(wall_mat_id, str) or not wall_mat_id.strip():
                raise ValueError(
                    f"square_annulus_wall on {subpart.component_id!r} requires explicit material_id"
                )
            inner_box = SquareShape(inner_w).build_openmc_region()
            outer_box = SquareShape(outer_w).build_openmc_region()
            matrix_region = inner_box
            if outside_all_channels is not None:
                matrix_region = matrix_region & outside_all_channels
            for bore_region in claimed_bores:
                matrix_region = matrix_region & ~bore_region
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_matrix",
                    fill=matrix_mat,
                    region=matrix_region,
                )
            )
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_channel_wall",
                    fill=resolve_material(wall_mat_id, materials),
                    region=outer_box & ~inner_box,
                )
            )
            outer_bg_region = ~outer_box
        else:
            matrix_region = subpart.shape.build_openmc_region()
            if outside_all_channels is not None:
                matrix_region = matrix_region & outside_all_channels
            for bore_region in claimed_bores:
                matrix_region = matrix_region & ~bore_region
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_matrix",
                    fill=matrix_mat,
                    region=matrix_region,
                )
            )
            outer_bg_region = ~subpart.shape.build_openmc_region()
        cells.append(
            openmc.Cell(
                name=f"{subpart.component_id}_outer_coolant",
                fill=background_material,
                region=outer_bg_region,
            )
        )
        return openmc.Universe(name=f"univ_{subpart.component_id}", cells=cells)

    if subpart.children:
        child_parts = [subparts.require(cid) for cid in subpart.children]
        child_parts.sort(key=lambda p: p.shape.bounding_radius_cm())
        outside_prior: openmc.Region | None = None
        for child in child_parts:
            cur_region = child.shape.build_openmc_region()
            shell_region = cur_region if outside_prior is None else (cur_region & outside_prior)
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_{child.component_id}",
                    fill=resolve_material(child.material_id, materials),
                    region=shell_region,
                )
            )
            comp = ~cur_region
            outside_prior = comp if outside_prior is None else (outside_prior & comp)

        parent_region = subpart.shape.build_openmc_region()
        if outside_prior is not None and subpart.shape.bounding_radius_cm() > child_parts[-1].shape.bounding_radius_cm():
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_body",
                    fill=resolve_material(subpart.material_id, materials),
                    region=parent_region & outside_prior,
                )
            )
            outer_region = ~parent_region
        else:
            outer_region = outside_prior if outside_prior is not None else ~parent_region

        cells.append(
            openmc.Cell(
                name=f"{subpart.component_id}_coolant",
                fill=background_material,
                region=outer_region,
            )
        )
        return openmc.Universe(name=f"univ_{subpart.component_id}", cells=cells)

    part_region = subpart.shape.build_openmc_region()
    cells.append(
        openmc.Cell(
            name=f"{subpart.component_id}_body",
            fill=resolve_material(subpart.material_id, materials),
            region=part_region,
        )
    )
    if subpart.interior_fill is not None and isinstance(subpart.shape, AnnularShape):
        bore_region = subpart.shape.build_interior_region()
        cells.append(
            openmc.Cell(
                name=f"{subpart.component_id}_interior_fill",
                fill=resolve_material(subpart.interior_fill, materials),
                region=bore_region,
            )
        )
        bg_region = ~part_region & ~bore_region
    else:
        bg_region = ~part_region
    cells.append(
        openmc.Cell(
            name=f"{subpart.component_id}_background",
            fill=background_material,
            region=bg_region,
        )
    )
    return openmc.Universe(name=f"univ_{subpart.component_id}", cells=cells)
