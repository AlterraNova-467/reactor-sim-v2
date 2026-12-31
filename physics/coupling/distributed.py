"""Per-instance OpenMC distributed-cell temperature and density feedback (M4-T14).

OpenMC 0.16.0 ``Cell.temperature`` and ``Cell.density`` accept a list with one
value per distributed instance. Instance index ``i`` is ``cell.paths[i]`` after
``Geometry.determine_paths()``, the same ordering M4-T03 uses with
``CellInstanceFilter`` bins ``(cell_id, instance)``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import openmc

from physics.coupling.feedback import FeedbackError, material_ids_by_role
from physics.materials.catalog import load_all_materials
from physics.materials.density import evaluate_material_density
from physics.neutronics.tallies import _resolve_instance_xy_cm
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.solver import FullCoreTHResult

# Same world-xy match tolerance used by M4-T03 pin-instance mapping.
XY_MATCH_TOL_CM = 1.0e-4

FEEDBACK_SPATIAL_RESOLUTION_AXIAL_LIMITED = (
    "per_instance_radial; axial_limited_to_existing_cell_discretization"
)
FEEDBACK_SPATIAL_RESOLUTION_PER_INSTANCE_AXIAL = "per_instance_and_per_axial_cell"

STRUCTURE_CATEGORIES = frozenset({"clad_structure", "reflector", "structure"})


def inspect_openmc_distributed_property_support() -> dict[str, Any]:
    """Record OpenMC 0.16 list semantics for cell temperature and density."""
    version = str(openmc.__version__)
    temperature_doc = str(getattr(openmc.Cell.temperature, "__doc__", "") or "")
    density_doc = str(getattr(openmc.Cell.density, "__doc__", "") or "")
    # Confirmed against OpenMC 0.16.0 Cell setters: Iterable of Real is accepted
    # and XML writes a space-separated list, one value per distributed instance.
    temperature_lists = True
    density_lists = True
    return {
        "openmc_version": version,
        "cell_temperature_accepts_instance_list": temperature_lists,
        "cell_density_accepts_instance_list": density_lists,
        "instance_order": (
            "cell.paths[i] after Geometry.determine_paths(); "
            "index i matches CellInstanceFilter instance i"
        ),
        "temperature_property_doc": temperature_doc.strip() or (
            "Temperature of the cell in Kelvin. Multiple temperatures can be "
            "given to give each distributed cell instance a unique temperature."
        ),
        "density_property_doc": density_doc.strip() or (
            "Density of the cell in [g/cm3]. Multiple densities can be given to "
            "give each distributed cell instance a unique density."
        ),
    }


def _structure_material_ids(design: Mapping[str, Any], catalog: Mapping[str, Any]) -> list[str]:
    roles = material_ids_by_role(design)
    clad = set(roles["clad"])
    found: set[str] = set()
    from physics.geometry.radial.resolve import resolve_radial_stack

    radial = resolve_radial_stack(dict(design))
    if radial is not None:
        for layer in radial.layers:
            mid = layer.material_id
            if isinstance(mid, str) and mid.strip():
                found.add(mid)
    th = design.get("thermal_hydraulics")
    if isinstance(th, dict):
        mid = th.get("structure_material_id")
        if isinstance(mid, str) and mid.strip():
            found.add(mid)
    used = set(found)
    hierarchy = design.get("hierarchy")
    parts = (
        list(hierarchy.get("sub_parts", []))
        if isinstance(hierarchy, dict)
        else list(design.get("sub_parts", []))
    )
    for part in parts:
        mid = part.get("material_id")
        if not isinstance(mid, str) or mid in clad:
            continue
        record = catalog.get(mid)
        if record is not None and str(record.get("category", "")) in STRUCTURE_CATEGORIES:
            used.add(mid)
    return sorted(used)


def _channel_zone_lookup(
    mesh: THMesh, th_result: FullCoreTHResult
) -> dict[str, dict[int, dict[str, Any]]]:
    cells_by_key = {(cell.channel_id, cell.axial_zone): cell for cell in mesh.cells}
    lookup: dict[str, dict[int, dict[str, Any]]] = {}
    for rec in th_result.channels:
        zones: dict[int, dict[str, Any]] = {}
        for cell in rec.cells:
            zone = int(cell["axial_zone"])
            mesh_cell = cells_by_key.get((rec.channel_id, zone))
            if mesh_cell is None:
                raise FeedbackError(
                    f"{rec.channel_id} zone {zone} is missing from the TH mesh"
                )
            zones[zone] = {
                "axial_zone": zone,
                "z_bottom_cm": float(mesh_cell.z_bottom_cm),
                "z_top_cm": float(mesh_cell.z_top_cm),
                "dz_m": float(mesh_cell.dz_m),
                "T_fuel_K": None if cell.get("T_fuel_K") is None else float(cell["T_fuel_K"]),
                "T_clad_K": None
                if cell.get("T_clad_outer_K") is None
                else float(cell["T_clad_outer_K"]),
                "T_coolant_K": None
                if cell.get("T_coolant_K") is None
                else float(cell["T_coolant_K"]),
            }
        lookup[rec.channel_id] = zones
    return lookup


def build_distributed_feedback_payload(
    *,
    design: Mapping[str, Any],
    mesh: THMesh,
    th_result: FullCoreTHResult,
    pressure_MPa: float,
    material_fallback: Mapping[str, Any],
    structure_temperature_K: float | None = None,
) -> dict[str, Any]:
    """Serialize the 3D TH field so the next OpenMC build can assign cell lists."""
    catalog = load_all_materials()
    roles = material_ids_by_role(design)
    zone_lookup = _channel_zone_lookup(mesh, th_result)
    channels: list[dict[str, Any]] = []
    for column in mesh.columns:
        zones = zone_lookup.get(column.channel_id)
        if not zones:
            raise FeedbackError(f"TH result has no cells for channel {column.channel_id}")
        channels.append(
            {
                "channel_id": column.channel_id,
                "x_cm": float(column.x_cm),
                "y_cm": float(column.y_cm),
                "zones": [zones[z] for z in sorted(zones)],
            }
        )
    support = inspect_openmc_distributed_property_support()
    payload = {
        "pressure_MPa": float(pressure_MPa),
        "channels": channels,
        "roles": {
            "fuel": list(roles["fuel"]),
            "clad": list(roles["clad"]),
            "coolant": list(roles["coolant"]),
            "structure": _structure_material_ids(design, catalog),
        },
        "material_fallback": {
            "temperature_overrides_K": dict(material_fallback["temperature_overrides_K"]),
            "densities": dict(material_fallback["densities"]),
        },
        "openmc_support": support,
        "xy_match_tolerance_cm": XY_MATCH_TOL_CM,
        "mapping": "distributed_cell_instance_lists_from_3d_th_via_m4_t03_paths",
    }
    if structure_temperature_K is not None:
        payload["structure_temperature_K"] = float(structure_temperature_K)
    return payload


def apply_under_relaxation_to_payload(
    previous: Mapping[str, Any] | None,
    proposed: Mapping[str, Any],
    omega: float,
) -> dict[str, Any]:
    """Under-relax per-channel, per-zone TH temperatures used for cell lists."""
    relaxed = {
        "pressure_MPa": proposed["pressure_MPa"],
        "channels": [],
        "roles": dict(proposed["roles"]),
        "material_fallback": dict(proposed["material_fallback"]),
        "openmc_support": dict(proposed["openmc_support"]),
        "xy_match_tolerance_cm": proposed["xy_match_tolerance_cm"],
        "mapping": proposed["mapping"],
    }
    if "structure_temperature_K" in proposed:
        relaxed["structure_temperature_K"] = proposed["structure_temperature_K"]
    if previous is None or omega == 1.0:
        relaxed["channels"] = [dict(channel) for channel in proposed["channels"]]
        return relaxed

    prev_by_id = {ch["channel_id"]: ch for ch in previous.get("channels") or []}
    for channel in proposed["channels"]:
        prev = prev_by_id.get(channel["channel_id"])
        prev_zones = {}
        if prev is not None:
            prev_zones = {int(z["axial_zone"]): z for z in prev.get("zones") or []}
        zones_out = []
        for zone in channel["zones"]:
            out = dict(zone)
            old = prev_zones.get(int(zone["axial_zone"]))
            if old is not None:
                for key in ("T_fuel_K", "T_clad_K", "T_coolant_K"):
                    if zone.get(key) is None or old.get(key) is None:
                        continue
                    out[key] = float(old[key]) + float(omega) * (
                        float(zone[key]) - float(old[key])
                    )
            zones_out.append(out)
        relaxed["channels"].append(
            {
                "channel_id": channel["channel_id"],
                "x_cm": channel["x_cm"],
                "y_cm": channel["y_cm"],
                "zones": zones_out,
            }
        )
    if (
        "structure_temperature_K" in proposed
        and previous is not None
        and previous.get("structure_temperature_K") is not None
        and omega != 1.0
    ):
        relaxed["structure_temperature_K"] = float(previous["structure_temperature_K"]) + float(
            omega
        ) * (
            float(proposed["structure_temperature_K"])
            - float(previous["structure_temperature_K"])
        )
    return relaxed


def _match_channel(
    x_cm: float, y_cm: float, channels: Sequence[Mapping[str, Any]], tol: float
) -> Mapping[str, Any] | None:
    best: Mapping[str, Any] | None = None
    best_d = None
    for channel in channels:
        dist = math.hypot(float(channel["x_cm"]) - x_cm, float(channel["y_cm"]) - y_cm)
        if dist <= tol and (best_d is None or dist < best_d):
            best = channel
            best_d = dist
    return best


def _cell_z_range_cm(cell: openmc.Cell, channels: Sequence[Mapping[str, Any]]) -> tuple[float, float]:
    bbox = cell.bounding_box
    z0 = float(bbox.lower_left[2])
    z1 = float(bbox.upper_right[2])
    if math.isfinite(z0) and math.isfinite(z1) and z1 > z0:
        return z0, z1
    bottoms = [float(z["z_bottom_cm"]) for ch in channels for z in ch["zones"]]
    tops = [float(z["z_top_cm"]) for ch in channels for z in ch["zones"]]
    if not bottoms or not tops:
        raise FeedbackError("TH channels have no axial zone bounds")
    return min(bottoms), max(tops)


def _overlap_weighted_temperature(
    zones: Sequence[Mapping[str, Any]],
    z_bottom_cm: float,
    z_top_cm: float,
    key: str,
) -> tuple[float, int]:
    pairs: list[tuple[float, float]] = []
    for zone in zones:
        zb = float(zone["z_bottom_cm"])
        zt = float(zone["z_top_cm"])
        overlap = min(z_top_cm, zt) - max(z_bottom_cm, zb)
        if overlap <= 0.0:
            continue
        value = zone.get(key)
        if value is None:
            raise FeedbackError(f"TH zone {zone['axial_zone']} is missing {key}")
        pairs.append((float(value), overlap))
    if not pairs:
        raise FeedbackError(
            f"no TH axial zone overlaps cell z-range [{z_bottom_cm}, {z_top_cm}] cm"
        )
    weight = sum(w for _, w in pairs)
    temperature = sum(t * w for t, w in pairs) / weight
    return temperature, len(pairs)


def _density_g_cm3(material_id: str, temperature_K: float, pressure_MPa: float) -> float:
    catalog = load_all_materials()
    record = catalog.get(material_id)
    if record is None:
        raise FeedbackError(f"catalog material {material_id!r} is missing")
    evaluation = evaluate_material_density(
        record, float(temperature_K), float(pressure_MPa), policy="warn"
    )
    if evaluation.cancelled or evaluation.density_g_cm3 is None:
        raise FeedbackError(
            f"density evaluation failed for {material_id} at {temperature_K} K"
        )
    return float(evaluation.density_g_cm3)


def _role_for_material(material_id: str, roles: Mapping[str, Sequence[str]]) -> str | None:
    if material_id in roles.get("fuel", ()):
        return "fuel"
    if material_id in roles.get("clad", ()):
        return "clad"
    if material_id in roles.get("coolant", ()):
        return "coolant"
    if material_id in roles.get("structure", ()):
        return "structure"
    return None


_TEMP_KEY = {
    "fuel": "T_fuel_K",
    "clad": "T_clad_K",
    "coolant": "T_coolant_K",
}


def apply_distributed_cell_feedback(
    geometry: openmc.Geometry,
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Assign per-instance cell temperature (and density) lists on ``geometry``."""
    support = dict(payload.get("openmc_support") or inspect_openmc_distributed_property_support())
    temperature_lists = bool(support.get("cell_temperature_accepts_instance_list"))
    density_lists = bool(support.get("cell_density_accepts_instance_list"))
    channels = list(payload["channels"])
    roles = payload["roles"]
    pressure_MPa = float(payload["pressure_MPa"])
    fallback_T = dict(payload["material_fallback"]["temperature_overrides_K"])
    fallback_rho = dict(payload["material_fallback"]["densities"])
    tol = float(payload.get("xy_match_tolerance_cm", XY_MATCH_TOL_CM))

    geometry.determine_paths()
    cells = geometry.get_all_cells()
    lattices = geometry.get_all_lattices()

    assigned: list[dict[str, Any]] = []
    fallbacks: list[dict[str, Any]] = []
    axial_limited = False
    axial_resolved = False
    max_zones_overlapped = 1

    for cell in cells.values():
        if cell.fill_type not in ("material", "distribmat"):
            continue
        if not isinstance(cell.fill, openmc.Material):
            continue
        material_id = str(cell.fill.name or "")
        role = _role_for_material(material_id, roles)
        if role is None:
            continue
        n_inst = int(cell.num_instances)
        if n_inst <= 0:
            continue
        paths = list(cell.paths)
        if len(paths) != n_inst:
            raise FeedbackError(
                f"cell {cell.id} path count {len(paths)} != num_instances {n_inst}"
            )

        temperatures: list[float] = []
        densities: list[float] = []
        instance_rows: list[dict[str, Any]] = []
        used_fallback = False
        fallback_reason = None

        if role == "structure":
            struct_T = payload.get("structure_temperature_K")
            if struct_T is None:
                fallbacks.append(
                    {
                        "cell_id": int(cell.id),
                        "cell_name": str(cell.name or ""),
                        "material_id": material_id,
                        "quantity": "temperature",
                        "reason": (
                            "structure_temperature_K was not declared on the TH solve; "
                            "structure cells keep the catalog/material temperature"
                        ),
                    }
                )
                continue
            z0, z1 = _cell_z_range_cm(cell, channels)
            for inst in range(n_inst):
                temperatures.append(float(struct_T))
                densities.append(_density_g_cm3(material_id, float(struct_T), pressure_MPa))
                instance_rows.append(
                    {
                        "instance": inst,
                        "path": paths[inst],
                        "temperature_K": float(struct_T),
                        "z_bottom_cm": z0,
                        "z_top_cm": z1,
                    }
                )
        else:
            temp_key = _TEMP_KEY[role]
            z0, z1 = _cell_z_range_cm(cell, channels)
            for inst in range(n_inst):
                x_cm, y_cm = _resolve_instance_xy_cm(paths[inst], cells, lattices)
                channel = _match_channel(x_cm, y_cm, channels, tol)
                if channel is None:
                    if role == "coolant" and material_id in fallback_T:
                        used_fallback = True
                        fallback_reason = (
                            f"coolant cell instance {inst} at ({x_cm}, {y_cm}) cm "
                            "has no matching TH channel; per-material coolant "
                            "temperature is used for this unmatched cell only"
                        )
                        t_val = float(fallback_T[material_id])
                        temperatures.append(t_val)
                        densities.append(_density_g_cm3(material_id, t_val, pressure_MPa))
                        instance_rows.append(
                            {
                                "instance": inst,
                                "path": paths[inst],
                                "x_cm": x_cm,
                                "y_cm": y_cm,
                                "temperature_K": t_val,
                                "fallback": "per_material",
                            }
                        )
                        continue
                    raise FeedbackError(
                        f"{role} cell {cell.id} instance {inst} path {paths[inst]!r} "
                        f"at ({x_cm}, {y_cm}) cm has no matching TH channel"
                    )
                t_val, n_overlap = _overlap_weighted_temperature(
                    channel["zones"], z0, z1, temp_key
                )
                if n_overlap > 1:
                    axial_limited = True
                    max_zones_overlapped = max(max_zones_overlapped, n_overlap)
                else:
                    axial_resolved = True
                temperatures.append(t_val)
                densities.append(_density_g_cm3(material_id, t_val, pressure_MPa))
                instance_rows.append(
                    {
                        "instance": inst,
                        "path": paths[inst],
                        "channel_id": channel["channel_id"],
                        "x_cm": x_cm,
                        "y_cm": y_cm,
                        "temperature_K": t_val,
                        "overlapping_axial_zones": n_overlap,
                    }
                )

        if used_fallback:
            fallbacks.append(
                {
                    "cell_id": int(cell.id),
                    "cell_name": str(cell.name or ""),
                    "material_id": material_id,
                    "quantity": "temperature_and_density",
                    "reason": fallback_reason,
                }
            )

        if temperature_lists:
            cell.temperature = temperatures if n_inst > 1 else temperatures[0]
        else:
            if material_id not in fallback_T:
                raise FeedbackError(
                    f"OpenMC cell temperature lists are unsupported and no "
                    f"per-material fallback exists for {material_id}"
                )
            cell.temperature = float(fallback_T[material_id])
            fallbacks.append(
                {
                    "cell_id": int(cell.id),
                    "material_id": material_id,
                    "quantity": "temperature",
                    "reason": (
                        "OpenMC Cell.temperature instance lists are not supported; "
                        "fell back to the per-material temperature"
                    ),
                }
            )

        if density_lists:
            cell.density = densities if n_inst > 1 else densities[0]
        else:
            dens = fallback_rho.get(material_id) or {}
            rho = dens.get("density_g_cm3")
            if rho is None:
                raise FeedbackError(
                    f"OpenMC cell density lists are unsupported and no "
                    f"per-material fallback exists for {material_id}"
                )
            cell.density = float(rho)
            fallbacks.append(
                {
                    "cell_id": int(cell.id),
                    "material_id": material_id,
                    "quantity": "density",
                    "reason": (
                        "OpenMC Cell.density instance lists are not supported; "
                        "fell back to the per-material density"
                    ),
                }
            )

        assigned.append(
            {
                "cell_id": int(cell.id),
                "cell_name": str(cell.name or ""),
                "material_id": material_id,
                "role": role,
                "num_instances": n_inst,
                "temperature_is_list": isinstance(cell.temperature, list),
                "density_is_list": isinstance(cell.density, list),
                "instances": instance_rows,
            }
        )

    if axial_limited:
        spatial = FEEDBACK_SPATIAL_RESOLUTION_AXIAL_LIMITED
        axial_note = (
            "OpenMC fuel, clad and coolant cells span more than one TH axial zone "
            "because axial zones are not separate geometry cells. Each instance "
            "receives the overlap-weighted axial temperature of that channel. "
            "Axial resolution of feedback is limited to the existing axial cell "
            "discretization."
        )
    elif axial_resolved:
        spatial = FEEDBACK_SPATIAL_RESOLUTION_PER_INSTANCE_AXIAL
        axial_note = (
            "Each assigned cell instance overlapped a single TH axial zone, so "
            "feedback follows the existing axial cell discretization."
        )
    else:
        spatial = FEEDBACK_SPATIAL_RESOLUTION_AXIAL_LIMITED
        axial_note = (
            "No fuel/clad/coolant cell instance was assigned a single-zone "
            "temperature; axial resolution follows the existing cell discretization."
        )

    return {
        "mapping": payload["mapping"],
        "feedback_spatial_resolution": spatial,
        "axial_resolution_note": axial_note,
        "max_overlapping_axial_zones": max_zones_overlapped,
        "per_instance_temperature": temperature_lists,
        "per_instance_density": density_lists,
        "openmc_support": support,
        "assigned_cells": assigned,
        "fallbacks": fallbacks,
        "n_assigned_cells": len(assigned),
    }


def apply_distributed_cell_feedback_to_xml(
    geometry_xml: str,
    materials_xml: str,
    payload: Mapping[str, Any],
    output_geometry_xml: str | None = None,
) -> dict[str, Any]:
    """Load exported XML, apply distributed lists, and rewrite geometry.xml."""
    materials = openmc.Materials.from_xml(materials_xml)
    geometry = openmc.Geometry.from_xml(path=geometry_xml, materials=materials)
    report = apply_distributed_cell_feedback(geometry, payload)
    geometry.export_to_xml(output_geometry_xml or geometry_xml)
    return report
