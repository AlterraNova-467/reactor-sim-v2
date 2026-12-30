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

import math
from typing import Any

import openmc

from physics.geometry.packing.triso_packing import pack_triso_in_cylinder, pack_triso_in_sphere
from physics.geometry.shapes import AnnularShape, CircularShape, SquareShape, TrisoChannelShape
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


def _fill_for_child(
    child: SubPart,
    subparts: SubPartLibrary,
    materials: dict[str, openmc.Material],
    background_material: openmc.Material | None,
) -> openmc.Material | openmc.Universe | None:
    if isinstance(child.shape, TrisoChannelShape) or child.children:
        return build_subpart_universe(
            child,
            subparts,
            materials,
            background_material=background_material,
        )
    return resolve_material(child.material_id, materials)


def build_triso_particle_universe(
    shape: TrisoChannelShape,
    materials: dict[str, openmc.Material],
    *,
    name: str,
    fallback_kernel_material_id: str | None = None,
) -> openmc.Universe:
    """Build kernel/buffer/IPyC/SiC/OPyC spherical shells. Never homogenize coatings."""
    layer_ids = dict(shape.layer_material_ids())
    if layer_ids["kernel"] is None and fallback_kernel_material_id:
        layer_ids["kernel"] = fallback_kernel_material_id
    missing = [layer for layer, mid in layer_ids.items() if not mid]
    if missing:
        raise ValueError(
            f"TRISO particle {name!r} is missing coating material ids {missing}. "
            "Declare kernel/buffer/IPyC/SiC/OPyC materials; silent coating drop is forbidden."
        )
    radii = shape.layer_outer_radii_cm
    order = ("kernel", "buffer", "ipyc", "sic", "opyc")
    cells: list[openmc.Cell] = []
    prev_r = 0.0
    for layer in order:
        r_out = float(radii[layer])
        sph = openmc.Sphere(r=r_out)
        region = -sph if prev_r == 0.0 else (+openmc.Sphere(r=prev_r) & -sph)
        cells.append(
            openmc.Cell(
                name=f"{name}_{layer}",
                fill=resolve_material(str(layer_ids[layer]), materials),
                region=region,
            )
        )
        prev_r = r_out
    cells.append(openmc.Cell(name=f"{name}_outside", fill=None, region=+openmc.Sphere(r=prev_r)))
    return openmc.Universe(name=f"univ_{name}", cells=cells)


def _dispersed_triso_universe(
    *,
    name: str,
    particle_univ: openmc.Universe,
    particle_radius_cm: float,
    centers: tuple[tuple[float, float, float], ...],
    container_region: openmc.Region,
    matrix_material: openmc.Material | None,
    background_material: openmc.Material | None,
    outer_region: openmc.Region,
) -> openmc.Universe:
    trisos = [
        openmc.model.TRISO(particle_radius_cm, particle_univ, center) for center in centers
    ]
    bbox = container_region.bounding_box
    ll = tuple(float(v) for v in bbox.lower_left)
    ur = tuple(float(v) for v in bbox.upper_right)
    if not all(math.isfinite(v) for v in (*ll, *ur)):
        xs = [c[0] for c in centers]
        ys = [c[1] for c in centers]
        zs = [c[2] for c in centers]
        ll = (
            min(xs) - particle_radius_cm,
            min(ys) - particle_radius_cm,
            min(zs) - particle_radius_cm,
        )
        ur = (
            max(xs) + particle_radius_cm,
            max(ys) + particle_radius_cm,
            max(zs) + particle_radius_cm,
        )
    diameter = 2.0 * float(particle_radius_cm)
    shape = tuple(max(1, math.ceil((u - l) / diameter)) for l, u in zip(ll, ur, strict=True))
    lattice = openmc.model.create_triso_lattice(
        trisos,
        ll,
        tuple((u - l) / n for l, u, n in zip(ll, ur, shape, strict=True)),
        shape,
        matrix_material,
    )
    cells = [
        openmc.Cell(name=f"{name}_dispersion", fill=lattice, region=container_region),
        openmc.Cell(name=f"{name}_background", fill=background_material, region=outer_region),
    ]
    return openmc.Universe(name=f"univ_{name}", cells=cells)


def _build_triso_universe(
    subpart: SubPart,
    materials: dict[str, openmc.Material],
    background_material: openmc.Material | None,
) -> openmc.Universe:
    shape = subpart.shape
    if not isinstance(shape, TrisoChannelShape):
        raise TypeError("TRISO universe builder requires TrisoChannelShape")
    particle_univ = build_triso_particle_universe(
        shape,
        materials,
        name=subpart.component_id,
        fallback_kernel_material_id=subpart.material_id,
    )
    if shape.compact_radius_cm is None:
        outer = openmc.Sphere(r=shape.particle_outer_radius_cm)
        cells = [
            openmc.Cell(
                name=f"{subpart.component_id}_particle",
                fill=particle_univ,
                region=-outer,
            ),
            openmc.Cell(
                name=f"{subpart.component_id}_background",
                fill=background_material,
                region=+outer,
            ),
        ]
        return openmc.Universe(name=f"univ_{subpart.component_id}", cells=cells)

    if shape.packing_fraction is None or shape.seed is None:
        raise ValueError(
            f"TRISO compact {subpart.component_id!r} requires explicit packing_fraction and seed. "
            "Stochastic TRISO dispersion is not inferred; homogenized compact fuel is forbidden."
        )
    if shape.compact_height_cm is None:
        raise ValueError(
            f"TRISO compact {subpart.component_id!r} requires compact_height_cm for 3D particle placement."
        )
    matrix_id = shape.matrix_material_id or subpart.material_id
    if matrix_id is None:
        raise ValueError(
            f"TRISO compact {subpart.component_id!r} requires matrix_material_id or material_id."
        )
    packing = pack_triso_in_cylinder(
        cylinder_radius_cm=float(shape.compact_radius_cm),
        cylinder_height_cm=float(shape.compact_height_cm),
        particle_radius_cm=shape.particle_outer_radius_cm,
        packing_fraction=float(shape.packing_fraction),
        seed=int(shape.seed),
    )
    hz = 0.5 * float(shape.compact_height_cm)
    cyl = openmc.ZCylinder(r=float(shape.compact_radius_cm))
    z_bot = openmc.ZPlane(z0=-hz)
    z_top = openmc.ZPlane(z0=hz)
    container = -cyl & +z_bot & -z_top
    return _dispersed_triso_universe(
        name=subpart.component_id,
        particle_univ=particle_univ,
        particle_radius_cm=shape.particle_outer_radius_cm,
        centers=packing.centers_cm,
        container_region=container,
        matrix_material=resolve_material(matrix_id, materials),
        background_material=background_material,
        outer_region=~container,
    )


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
            if child.children or isinstance(child.shape, TrisoChannelShape):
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

    if isinstance(subpart.shape, TrisoChannelShape):
        return _build_triso_universe(subpart, materials, background_material)

    if subpart.children:
        child_parts = [subparts.require(cid) for cid in subpart.children]
        triso_children = [p for p in child_parts if isinstance(p.shape, TrisoChannelShape)]
        if triso_children:
            if len(triso_children) != 1:
                raise ValueError(
                    f"Sub-part {subpart.component_id!r} declares multiple TRISO child types; "
                    "declare one TRISO particle child with packing_fraction and seed."
                )
            triso_child = triso_children[0]
            triso_shape = triso_child.shape
            assert isinstance(triso_shape, TrisoChannelShape)
            pf = triso_shape.packing_fraction
            seed = triso_shape.seed
            if pf is None or seed is None:
                raise ValueError(
                    f"Dispersed TRISO in {subpart.component_id!r} requires packing_fraction and seed "
                    f"on child {triso_child.component_id!r}. Homogenized pebble/compact fuel is forbidden."
                )
            particle_univ = build_triso_particle_universe(
                triso_shape,
                materials,
                name=triso_child.component_id,
                fallback_kernel_material_id=triso_child.material_id,
            )
            if isinstance(subpart.shape, CircularShape):
                packing = pack_triso_in_sphere(
                    sphere_radius_cm=float(subpart.shape.outer_radius_cm),
                    particle_radius_cm=triso_shape.particle_outer_radius_cm,
                    packing_fraction=float(pf),
                    seed=int(seed),
                )
                container = -openmc.Sphere(r=float(subpart.shape.outer_radius_cm))
            elif isinstance(subpart.shape, TrisoChannelShape) and subpart.shape.compact_radius_cm:
                height = subpart.shape.compact_height_cm
                if height is None:
                    raise ValueError(
                        f"TRISO compact {subpart.component_id!r} requires compact_height_cm"
                    )
                packing = pack_triso_in_cylinder(
                    cylinder_radius_cm=float(subpart.shape.compact_radius_cm),
                    cylinder_height_cm=float(height),
                    particle_radius_cm=triso_shape.particle_outer_radius_cm,
                    packing_fraction=float(pf),
                    seed=int(seed),
                )
                hz = 0.5 * float(height)
                container = (
                    -openmc.ZCylinder(r=float(subpart.shape.compact_radius_cm))
                    & +openmc.ZPlane(z0=-hz)
                    & -openmc.ZPlane(z0=hz)
                )
            else:
                raise ValueError(
                    f"TRISO dispersion in {subpart.component_id!r} requires a spherical pebble "
                    "or cylindrical compact parent shape."
                )
            matrix_id = subpart.material_id
            return _dispersed_triso_universe(
                name=subpart.component_id,
                particle_univ=particle_univ,
                particle_radius_cm=triso_shape.particle_outer_radius_cm,
                centers=packing.centers_cm,
                container_region=container,
                matrix_material=resolve_material(matrix_id, materials),
                background_material=background_material,
                outer_region=~container,
            )

        child_parts.sort(key=lambda p: p.shape.bounding_radius_cm())
        outside_prior: openmc.Region | None = None
        for child in child_parts:
            cur_region = child.shape.build_openmc_region()
            shell_region = cur_region if outside_prior is None else (cur_region & outside_prior)
            cells.append(
                openmc.Cell(
                    name=f"{subpart.component_id}_{child.component_id}",
                    fill=_fill_for_child(child, subparts, materials, background_material),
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
