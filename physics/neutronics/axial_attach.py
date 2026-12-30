"""Apply declared axial layers and outer radial stacks to a built core geometry."""

from __future__ import annotations

import math
from typing import Any

import openmc

from physics.geometry.archetypes.clipping import parse_cylindrical_clip
from physics.geometry.axial import AxialFeatureKind, AxialLayer, AxialStack
from physics.geometry.extent import resolve_axial_z_bounds_cm, resolve_core_outer_radius_cm
from physics.geometry.radial import RadialLayerStack


def parse_axial_stack(design_snapshot: dict[str, Any]) -> AxialStack | None:
    raw = design_snapshot.get("axial_layers")
    if not raw and isinstance(design_snapshot.get("hierarchy"), dict):
        raw = design_snapshot["hierarchy"].get("axial_layers")
    if not isinstance(raw, list) or not raw:
        return None
    layers = tuple(
        AxialLayer(
            layer_id=item["layer_id"],
            feature=item["feature"],
            z_bottom_cm=float(item["z_bottom_cm"]),
            z_top_cm=float(item["z_top_cm"]),
            material_id=item.get("material_id"),
            enrichment_wt_pct=item.get("enrichment_wt_pct"),
            lattice_id=item.get("lattice_id"),
        )
        for item in raw
    )
    stack = AxialStack(layers=layers)
    issues = stack.validate()
    errors = [i for i in issues if i.severity == "error"]
    if errors:
        raise ValueError("; ".join(i.message for i in errors))
    return stack


def _finite(value: float) -> bool:
    return math.isfinite(float(value))


def _cell_z_mid(cell: openmc.Cell) -> float:
    if cell.region is None:
        return 0.0
    zs = [
        float(s.z0)
        for s in cell.region.get_surfaces().values()
        if isinstance(s, openmc.ZPlane)
    ]
    if len(zs) >= 2:
        return 0.5 * (min(zs) + max(zs))
    if zs:
        return zs[0]
    return 0.0


def _region_contains(region: openmc.Region, point: tuple[float, float, float]) -> bool:
    return point in region


def _interior_point(cell: openmc.Cell) -> tuple[float, float, float]:
    z_mid = _cell_z_mid(cell)
    candidates = [(0.0, 0.0, z_mid)]
    bbox = cell.bounding_box
    if _finite(bbox.lower_left[0]) and _finite(bbox.upper_right[0]):
        candidates.append(
            (
                0.5 * (float(bbox.lower_left[0]) + float(bbox.upper_right[0])),
                0.0 if not _finite(bbox.lower_left[1]) else 0.5 * (float(bbox.lower_left[1]) + float(bbox.upper_right[1])),
                z_mid,
            )
        )
        r_hi = max(abs(float(bbox.lower_left[0])), abs(float(bbox.upper_right[0])))
        for frac in (0.25, 0.5, 0.75, 0.9):
            candidates.append((frac * r_hi, 0.0, z_mid))
            candidates.append((0.0, frac * r_hi, z_mid))
    if cell.region is not None:
        cyl_radii = sorted(
            {
                float(surf.r)
                for surf in cell.region.get_surfaces().values()
                if isinstance(surf, openmc.ZCylinder)
            }
        )
        if cyl_radii:
            r_outer = cyl_radii[-1]
            r_inner = cyl_radii[0] if len(cyl_radii) > 1 else 0.0
            r_mid = 0.5 * (r_inner + r_outer) if r_inner > 0.0 else 0.5 * r_outer
            candidates.append((r_mid, 0.0, z_mid))
            candidates.append((0.0, r_mid, z_mid))
    if cell.region is None:
        return candidates[0]
    for point in candidates:
        if _region_contains(cell.region, point):
            return point
    raise ValueError(f"Could not find an interior point for cell {cell.name!r}")


def radial_region_of_cell(cell: openmc.Cell) -> openmc.Region:
    """Return the cell region with axial ZPlanes removed."""
    if cell.region is None:
        raise ValueError(f"Cell {cell.name!r} has no region")
    radial_surfs = [
        surf
        for surf in cell.region.get_surfaces().values()
        if not isinstance(surf, openmc.ZPlane)
    ]
    if not radial_surfs:
        return cell.region
    point = _interior_point(cell)
    rebuilt: openmc.Region | None = None
    for surf in radial_surfs:
        minus = -surf
        half = minus if point in minus else +surf
        rebuilt = half if rebuilt is None else (rebuilt & half)
    if rebuilt is None:
        return cell.region
    return rebuilt


def clone_fill_with_material_map(
    fill: Any,
    material_map: dict[str, openmc.Material],
    universe_cache: dict[int, openmc.Universe] | None = None,
    lattice_cache: dict[int, openmc.Lattice] | None = None,
) -> Any:
    """Clone a universe/lattice/material fill, substituting materials by name."""
    universe_cache = {} if universe_cache is None else universe_cache
    lattice_cache = {} if lattice_cache is None else lattice_cache
    if fill is None:
        return None
    if isinstance(fill, openmc.Material):
        return material_map.get(str(fill.name), fill)
    if isinstance(fill, openmc.Universe):
        if fill.id in universe_cache:
            return universe_cache[fill.id]
        cloned = openmc.Universe(name=fill.name)
        universe_cache[fill.id] = cloned
        for cell in fill.cells.values():
            new_cell = openmc.Cell(
                name=cell.name,
                fill=clone_fill_with_material_map(cell.fill, material_map, universe_cache, lattice_cache),
                region=cell.region,
            )
            if cell.translation is not None:
                new_cell.translation = cell.translation
            cloned.add_cell(new_cell)
        return cloned
    if isinstance(fill, openmc.Lattice):
        if fill.id in lattice_cache:
            return lattice_cache[fill.id]
        cloned_lat = type(fill)(name=fill.name)
        lattice_cache[fill.id] = cloned_lat
        if isinstance(fill, openmc.RectLattice):
            cloned_lat.pitch = fill.pitch
            cloned_lat.lower_left = fill.lower_left
            cloned_lat.universes = [
                [
                    clone_fill_with_material_map(univ, material_map, universe_cache, lattice_cache)
                    for univ in row
                ]
                for row in fill.universes
            ]
        elif isinstance(fill, openmc.HexLattice):
            cloned_lat.center = fill.center
            cloned_lat.pitch = fill.pitch
            cloned_lat.orientation = fill.orientation
            cloned_lat.universes = [
                [
                    clone_fill_with_material_map(univ, material_map, universe_cache, lattice_cache)
                    for univ in ring
                ]
                for ring in fill.universes
            ]
        if fill.outer is not None:
            cloned_lat.outer = clone_fill_with_material_map(
                fill.outer, material_map, universe_cache, lattice_cache
            )
        return cloned_lat
    return fill


def apply_axial_stack_to_core(
    core_geometry: openmc.Geometry,
    axial_stack: AxialStack,
    materials: dict[str, openmc.Material],
    enrichment_fills: dict[str, Any] | None = None,
) -> openmc.Geometry:
    """Split every core root cell at declared axial boundaries using shared ZPlanes."""
    enrichment_fills = enrichment_fills or {}
    root_cells: list[openmc.Cell] = []
    ordered = sorted(axial_stack.layers, key=lambda layer: layer.z_bottom_cm)
    for orig in core_geometry.root_universe.cells.values():
        radial = radial_region_of_cell(orig)
        layer_fills: dict[str, Any] = {}
        for layer in ordered:
            if layer.feature == AxialFeatureKind.ENRICHMENT_ZONE:
                layer_fills[layer.layer_id] = enrichment_fills.get(layer.layer_id, orig.fill)
            else:
                layer_fills[layer.layer_id] = (
                    materials.get(layer.material_id) if layer.material_id is not None else None
                )
        cells = axial_stack.build_openmc_axial_cells(radial, layer_fills)
        for cell, layer in zip(cells, ordered, strict=True):
            suffix = f"_{orig.name}" if orig.name else ""
            cell.name = f"axial_{layer.feature.value}_{layer.layer_id}{suffix}"
        root_cells.extend(cells)
    if not root_cells:
        raise ValueError("Axial stack application produced no core cells")
    return openmc.Geometry(root_cells)


def _set_radial_vacuum_to_transmission(cell: openmc.Cell) -> None:
    if cell.region is None:
        return
    for surf in cell.region.get_surfaces().values():
        if isinstance(surf, openmc.ZPlane):
            continue
        if getattr(surf, "boundary_type", None) == "vacuum":
            surf.boundary_type = "transmission"


def attach_outer_radial_layers(
    core_geometry: openmc.Geometry,
    archetype_id: str,
    archetype_config: dict[str, Any],
    radial_stack: RadialLayerStack,
    materials: dict[str, openmc.Material],
    *,
    axial_stack: AxialStack | None = None,
    void_radial_layer_ids: set[str] | frozenset[str] | None = None,
) -> openmc.Geometry:
    """Attach radial layers outside clipped, hex, pebble, concentric, and unclipped cores."""
    z_bot_cm, z_top_cm = resolve_axial_z_bounds_cm(archetype_config, axial_stack)
    z_bot = openmc.ZPlane(z0=z_bot_cm, boundary_type="vacuum")
    z_top = openmc.ZPlane(z0=z_top_cm, boundary_type="vacuum")
    axial_band = +z_bot & -z_top

    core_r = float(radial_stack.core_outer_radius_cm)
    if core_r <= 0.0:
        core_r = resolve_core_outer_radius_cm(archetype_id, archetype_config)

    outer_layers = [
        layer
        for layer in radial_stack.layers
        if float(layer.inner_radius_cm) >= core_r - radial_stack.tolerance_cm
    ]
    if not outer_layers:
        raise ValueError(
            "Radial stack is declared but no layer starts at or outside core_outer_radius_cm; "
            "radial layers cannot be attached"
        )

    core_cells: list[openmc.Cell] = []
    for orig in core_geometry.root_universe.cells.values():
        _set_radial_vacuum_to_transmission(orig)
        core_cells.append(orig)

    root_cells: list[openmc.Cell] = list(core_cells)
    clip = parse_cylindrical_clip(archetype_config)
    cylindrical_core = clip is not None or archetype_id in ("pebble_bed", "concentric_rings")
    prev_r = float(clip.radius_cm) if clip is not None else core_r
    prev_cyl = openmc.ZCylinder(r=prev_r, boundary_type="transmission")

    if not cylindrical_core:
        gap_region: openmc.Region = -prev_cyl & axial_band
        for cell in core_cells:
            if cell.region is not None:
                gap_region = gap_region & ~cell.region
        bg_id = (
            archetype_config.get("coolant_material_id")
            or archetype_config.get("gap_material_id")
            or archetype_config.get("background_material_id")
        )
        root_cells.append(
            openmc.Cell(
                name="radial_gap_outside_core",
                fill=materials.get(bg_id) if isinstance(bg_id, str) else None,
                region=gap_region,
            )
        )

    for idx, layer in enumerate(outer_layers):
        is_last = idx == len(outer_layers) - 1
        r_in = float(layer.inner_radius_cm)
        r_out = float(layer.outer_radius_cm)
        if r_in > prev_r + radial_stack.tolerance_cm:
            gap_outer_cyl = openmc.ZCylinder(r=r_in, boundary_type="transmission")
            root_cells.append(
                openmc.Cell(
                    name=f"radial_gap_before_{layer.layer_id}",
                    fill=None,
                    region=+prev_cyl & -gap_outer_cyl & axial_band,
                )
            )
            c_in = gap_outer_cyl
        elif abs(r_in - prev_r) <= radial_stack.tolerance_cm:
            c_in = prev_cyl
        else:
            c_in = openmc.ZCylinder(r=r_in, boundary_type="transmission")

        c_out = openmc.ZCylinder(
            r=r_out,
            boundary_type="vacuum" if is_last else "transmission",
        )
        is_voided_layer = bool(void_radial_layer_ids and layer.layer_id in void_radial_layer_ids)
        mat = None if is_voided_layer else (
            materials.get(layer.material_id) if layer.material_id is not None else None
        )
        root_cells.append(
            openmc.Cell(
                name=f"radial_{layer.role.value}_{layer.layer_id}",
                fill=mat,
                region=+c_in & -c_out & axial_band,
            )
        )
        prev_cyl = c_out
        prev_r = r_out

    return openmc.Geometry(root_cells)
