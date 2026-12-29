"""Full-core 3D OpenMC model builder and job-folder XML writer (M3-T04).

Contract (Sections 1.2, 1.4, 2.3, 2.4, P.7, 4.2 M3):
- Always builds the full 3D core; symmetry is editing-only (no reflective-sector reduction).
- Reloads catalog materials and nuclear data manifest fresh on every run (no warm cache).
- Evaluates material densities at design temperatures through M2 density correlations.
- Attaches required S(alpha,beta) tables; missing tables block the run.
- Blank cells remain explicit void universes (fill=None), never placeholder materials.
- Writes materials.xml, geometry.xml, settings.xml, tallies.xml under jobs/<run_id>/openmc_xml/.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import openmc

from physics.coupling.distributed import apply_distributed_cell_feedback
from physics.coupling.temperature import resolve_temperature_treatment
from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.archetypes.clipping import parse_cylindrical_clip
from physics.geometry.control import ControlSystem
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.subparts import SubPartLibrary
from physics.materials.catalog import MATERIALS_DIR, load_all_materials
from physics.materials.density import OutOfBoundsPolicy
from physics.neutronics.library import (
    DEFAULT_MANIFEST_PATH,
    NuclearDataSelection,
    select_nuclear_data_library,
)
from physics.neutronics.materials_builder import BuiltMaterialRecord, build_openmc_material
from physics.neutronics.tallies import TallyConfig, TallyMetadata, build_neutronics_tallies
from physics.worker.job_folder import JobFolder


@dataclass(frozen=True)
class ModelBuildResult:
    job_folder: JobFolder
    openmc_xml_dir: Path
    materials_xml: Path
    geometry_xml: Path
    settings_xml: Path
    tallies_xml: Path
    library: NuclearDataSelection
    material_records: dict[str, BuiltMaterialRecord]
    tally_metadata: TallyMetadata | None = None
    full_core_enforced: bool = True
    symmetry_editing_only: bool = True


# Production minimum source rejection fraction (M3-T23, approved in M3-T22 Item 13).
DEFAULT_SOURCE_REJECTION_FRACTION: float = 0.001


def _extract_subparts_list(design_snapshot: dict[str, Any]) -> list[dict[str, Any]]:
    if "hierarchy" in design_snapshot and isinstance(design_snapshot["hierarchy"], dict):
        return list(design_snapshot["hierarchy"].get("sub_parts", []))
    return list(design_snapshot.get("sub_parts", []))


def _extract_radial_stack(design_snapshot: dict[str, Any]) -> RadialLayerStack | None:
    spec = design_snapshot.get("radial_stack")
    if not isinstance(spec, dict):
        return None
    layers = tuple(
        RadialLayer(
            layer_id=item["layer_id"],
            role=RadialLayerRole(item["role"]),
            inner_radius_cm=float(item["inner_radius_cm"]),
            outer_radius_cm=float(item["outer_radius_cm"]),
            material_id=item.get("material_id"),
        )
        for item in spec.get("layers", [])
    )
    return RadialLayerStack(
        core_outer_radius_cm=float(spec["core_outer_radius_cm"]),
        layers=layers,
    )


def collect_referenced_material_ids(
    subparts: SubPartLibrary,
    archetype_config: dict[str, Any],
    radial_stack: RadialLayerStack | None = None,
) -> set[str]:
    """Collect every catalog material_id referenced by sub-parts, config, and radial layers."""
    ids: set[str] = set()
    for part in subparts.all_parts():
        if part.material_id is not None:
            ids.add(part.material_id)
        if part.interior_fill is not None:
            ids.add(part.interior_fill)
    for key in ("coolant_material_id", "gap_material_id", "background_material_id"):
        val = archetype_config.get(key)
        if isinstance(val, str) and val.strip():
            ids.add(val)
    clip = parse_cylindrical_clip(archetype_config)
    if clip is not None:
        ids.add(clip.surrounding_material_id)
    for wall in archetype_config.get("block_walls", {}).values():
        if isinstance(wall, dict) and isinstance(wall.get("material_id"), str) and wall["material_id"].strip():
            ids.add(wall["material_id"])
    for placements in archetype_config.get("block_channels", {}).values():
        for pl in placements:
            pl_fill = pl.get("interior_fill")
            if isinstance(pl_fill, str) and pl_fill.strip():
                ids.add(pl_fill)
    if radial_stack is not None:
        for layer in radial_stack.layers:
            if layer.material_id is not None:
                ids.add(layer.material_id)
    return ids


def _extract_fuel_enrichment(design_snapshot: dict[str, Any], subparts: SubPartLibrary) -> float | None:
    # Read enrichment_wt_pct from the design snapshot itself: SubPart.from_design_dict does not
    # carry enrichment_wt_pct into the SubPart objects (M3-T17 enrichment criticality search).
    for item in _extract_subparts_list(design_snapshot):
        if isinstance(item, dict) and item.get("enrichment_wt_pct") is not None:
            return float(item["enrichment_wt_pct"])
    for part in subparts.all_parts():
        if part.enrichment_wt_pct is not None:
            return float(part.enrichment_wt_pct)
    for layer in design_snapshot.get("axial_layers", []):
        if layer.get("enrichment_wt_pct") is not None:
            return float(layer["enrichment_wt_pct"])
    return None


def _attach_outer_radial_layers(
    core_geometry: openmc.Geometry,
    archetype_config: dict[str, Any],
    radial_stack: RadialLayerStack,
    materials: dict[str, openmc.Material],
    void_radial_layer_ids: set[str] | frozenset[str] | None = None,
) -> openmc.Geometry:
    """Wrap radial layers outside a cylindrically clipped core into one non-overlapping full-3D geometry."""
    clip = parse_cylindrical_clip(archetype_config)
    if clip is None:
        return core_geometry

    outer_layers = [
        layer
        for layer in radial_stack.layers
        if float(layer.inner_radius_cm) >= float(clip.radius_cm) - radial_stack.tolerance_cm
    ]
    if not outer_layers:
        return core_geometry

    height = float(archetype_config["height_cm"])
    hz = 0.5 * height
    z_bot = openmc.ZPlane(z0=-hz, boundary_type="vacuum")
    z_top = openmc.ZPlane(z0=hz, boundary_type="vacuum")
    axial_band = +z_bot & -z_top

    # Rebuild core root cell with transmission on the clip cylinder so neutrons stream into radial layers.
    core_cells = list(core_geometry.root_universe.cells.values())
    if len(core_cells) != 1:
        return core_geometry
    orig_root = core_cells[0]
    clip_cyl = openmc.ZCylinder(r=float(clip.radius_cm), boundary_type="transmission")
    new_core_cell = openmc.Cell(
        name=orig_root.name or "full_core_lattice",
        fill=orig_root.fill,
        region=-clip_cyl & axial_band,
    )

    root_cells: list[openmc.Cell] = [new_core_cell]
    prev_cyl = clip_cyl
    prev_r = float(clip.radius_cm)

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
        else:
            c_in = prev_cyl

        c_out = openmc.ZCylinder(
            r=r_out,
            boundary_type="vacuum" if is_last else "transmission",
        )
        is_voided_layer = bool(void_radial_layer_ids and layer.layer_id in void_radial_layer_ids)
        mat = None if is_voided_layer else (materials.get(layer.material_id) if layer.material_id is not None else None)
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



def _attach_control_systems(
    geometry: openmc.Geometry,
    control_systems: list[ControlSystem] | tuple[ControlSystem, ...],
    subparts: SubPartLibrary,
    materials: dict[str, openmc.Material],
) -> openmc.Geometry:
    """Overlay active control element cells into the core root cell without CSG overlap."""
    active_cells: list[openmc.Cell] = []
    for ctrl in control_systems:
        active_cells.extend(ctrl.build_openmc_cells(subparts, materials))
    if not active_cells:
        return geometry

    root_cells = list(geometry.root_universe.cells.values())
    if not root_cells:
        return geometry

    core_cell = root_cells[0]
    core_region = core_cell.region
    if core_region is None:
        return geometry

    new_core_region = core_region
    bounded_control_cells: list[openmc.Cell] = []
    for cell in active_cells:
        if cell.region is None:
            continue
        new_core_region = new_core_region & ~cell.region
        bounded_control_cells.append(
            openmc.Cell(
                name=cell.name,
                fill=cell.fill,
                region=cell.region & core_region,
            )
        )

    if not bounded_control_cells:
        return geometry

    updated_core = openmc.Cell(
        name=core_cell.name,
        fill=core_cell.fill,
        region=new_core_region,
    )
    return openmc.Geometry([updated_core, *root_cells[1:], *bounded_control_cells])


def _core_source_box(archetype_config: dict[str, Any]) -> tuple[list[float], list[float]]:
    height = float(archetype_config["height_cm"])
    hz = 0.5 * height
    clip = parse_cylindrical_clip(archetype_config)
    if clip is not None:
        r = float(clip.radius_cm) * 0.9
        return ([-r, -r, -hz * 0.9], [r, r, hz * 0.9])
    pitch = float(archetype_config.get("block_pitch_cm", archetype_config.get("pitch_cm", 10.0)))
    grid = archetype_config.get("map")
    if isinstance(grid, list) and grid and isinstance(grid[0], list) and grid[0]:
        hx = 0.5 * len(grid[0]) * pitch * 0.9
        hy = 0.5 * len(grid) * pitch * 0.9
        return ([-hx, -hy, -hz * 0.9], [hx, hy, hz * 0.9])
    r = float(archetype_config.get("core_radius_cm", 50.0)) * 0.9
    return ([-r, -r, -hz * 0.9], [r, r, hz * 0.9])


def build_full_core_openmc_model(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    run_id: str,
    *,
    library_name: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    batches: int = 20,
    inactive: int = 5,
    particles: int = 100,
    seed: int = 1,
    temperature_overrides_K: dict[str, float] | None = None,
    distributed_cell_feedback: dict[str, Any] | None = None,
    pressure_overrides_MPa: dict[str, float] | None = None,
    density_scale_overrides: dict[str, float] | None = None,
    void_material_ids: set[str] | frozenset[str] | tuple[str, ...] | None = None,
    void_radial_layer_ids: set[str] | frozenset[str] | tuple[str, ...] | None = None,
    control_systems: list[ControlSystem] | tuple[ControlSystem, ...] | None = None,
    soluble_boron_ppm: float | None = None,
    soluble_boron_material_ids: tuple[str, ...] | list[str] | None = None,
    density_policy: OutOfBoundsPolicy = "warn",
    entropy_mesh_dimension: tuple[int, int, int] = (10, 10, 10),
    statepoint_batches: list[int] | None = None,
    keff_trigger_std_dev: float | None = None,
    trigger_max_batches: int | None = None,
    trigger_batch_interval: int = 5,
    tally_config: TallyConfig | None = None,
    existing_job_folder: JobFolder | None = None,
    source_rejection_fraction: float = DEFAULT_SOURCE_REJECTION_FRACTION,
    photon_transport: bool = False,
) -> ModelBuildResult:
    """Build a full-core 3D OpenMC model and write XML inputs into jobs/<run_id>/openmc_xml/.

    Reloads catalog materials and nuclear data manifest fresh on every call.
    """
    if not (0.0 < float(source_rejection_fraction) < 1.0):
        raise ValueError(
            f"source_rejection_fraction must be strictly between 0 and 1, got {source_rejection_fraction!r}"
        )
    if batches <= inactive or inactive < 0 or particles <= 0:
        raise ValueError(
            f"Invalid Monte Carlo settings: batches={batches}, inactive={inactive}, particles={particles}"
        )

    register_builtin_archetypes()

    # Fresh reload of catalog materials and nuclear data library on every run (P.7 / Section 1.2)
    catalog = load_all_materials(materials_dir)
    library = select_nuclear_data_library(library_name=library_name, manifest_path=manifest_path)

    subparts = SubPartLibrary.from_design_dict(
        {"hierarchy": {"sub_parts": _extract_subparts_list(design_snapshot)}}
    )
    archetype_id = str(design_snapshot["archetype"])
    raw_config = dict(design_snapshot["archetype_config"])

    # Enforce full-core 3D build: symmetry is editing-only, never reflective-sector reduction.
    if raw_config.get("boundary_type") == "reflective":
        raise ValueError(
            "Reflective-sector boundary reduction is forbidden for full-core 3D solver runs "
            "(Section 2.3: symmetry is editing-only)."
        )
    raw_config["boundary_type"] = "vacuum"

    radial_stack = _extract_radial_stack(design_snapshot)
    referenced_ids = collect_referenced_material_ids(subparts, raw_config, radial_stack=radial_stack)
    missing = sorted(mid for mid in referenced_ids if mid not in catalog)
    if missing:
        raise KeyError(f"Referenced material(s) not found in catalog: {missing}")

    if control_systems:
        for ctrl in control_systems:
            for cid in ctrl.component_ids:
                part = subparts.require(cid)
                if part.material_id is not None:
                    referenced_ids.add(part.material_id)
        missing_ctrl = sorted(mid for mid in referenced_ids if mid not in catalog)
        if missing_ctrl:
            raise KeyError(f"Referenced control material(s) not found in catalog: {missing_ctrl}")

    enrichment_wt_pct = _extract_fuel_enrichment(design_snapshot, subparts)
    t_overrides = temperature_overrides_K or {}
    p_overrides = pressure_overrides_MPa or {}
    scale_overrides = density_scale_overrides or {}
    void_ids = set(void_material_ids or ())

    built_records: dict[str, BuiltMaterialRecord] = {}
    openmc_mats_by_id: dict[str, openmc.Material] = {}
    for mid in sorted(referenced_ids):
        if mid in void_ids:
            continue
        rec = catalog[mid]
        mat_enrich = enrichment_wt_pct if rec.get("category") == "fuel" else None
        built = build_openmc_material(
            rec,
            available_sab_tables=library.available_sab_tables,
            library_name=library.name,
            temp_K=t_overrides.get(mid),
            pressure_MPa=p_overrides.get(mid),
            enrichment_wt_pct=mat_enrich,
            density_policy=density_policy,
            density_scale=scale_overrides.get(mid),
            soluble_boron_ppm=(
                soluble_boron_ppm
                if soluble_boron_material_ids is not None and mid in set(soluble_boron_material_ids)
                else None
            ),
        )
        built_records[mid] = built
        openmc_mats_by_id[mid] = built.openmc_material

    arch = DEFAULT_REGISTRY.get(archetype_id)
    core_geom = arch.build_openmc_geometry(raw_config, subparts, openmc_mats_by_id)
    if radial_stack is not None:
        geometry = _attach_outer_radial_layers(
            core_geom,
            raw_config,
            radial_stack,
            openmc_mats_by_id,
            void_radial_layer_ids=set(void_radial_layer_ids or ()),
        )
    else:
        geometry = core_geom
    if control_systems:
        geometry = _attach_control_systems(geometry, control_systems, subparts, openmc_mats_by_id)

    materials = openmc.Materials(list(openmc_mats_by_id.values()))
    materials.cross_sections = str(library.cross_sections_xml)

    settings = openmc.Settings()
    settings.run_mode = "eigenvalue"
    settings.batches = int(batches)
    settings.inactive = int(inactive)
    settings.particles = int(particles)
    settings.seed = int(seed)
    treatment = resolve_temperature_treatment(
        library_name=library.name,
        cross_sections_xml=library.cross_sections_xml,
        photon_transport=bool(photon_transport),
    )
    settings.temperature = {
        "method": treatment["settings_temperature"]["method"],
        "multipole": treatment["settings_temperature"]["multipole"],
        "range": treatment["settings_temperature"]["range"],
    }
    # Fixed production source rejection fraction (M3-T23, M3-T22 Item 13): a batch-0 abort
    # threshold only; it lets low-fuel-fraction cores such as RBMK-1000 initialize the source.
    settings.source_rejection_fraction = float(source_rejection_fraction)
    ll, ur = _core_source_box(raw_config)
    settings.source = openmc.IndependentSource(
        space=openmc.stats.Box(ll, ur),
        constraints={"fissionable": True},
    )
    # Expand entropy mesh slightly beyond the 0.9x source box so all fission sites stay inside
    entropy_mesh = openmc.RegularMesh()
    entropy_mesh.lower_left = [c / 0.9 * 1.01 for c in ll]
    entropy_mesh.upper_right = [c / 0.9 * 1.01 for c in ur]
    entropy_mesh.dimension = list(entropy_mesh_dimension)
    settings.entropy_mesh = entropy_mesh

    if statepoint_batches:
        settings.statepoint = {"batches": sorted({int(b) for b in statepoint_batches if 1 <= int(b) <= int(batches)})}
    if keff_trigger_std_dev is not None:
        if trigger_max_batches is None or int(trigger_max_batches) < int(batches):
            raise ValueError(
                "trigger_max_batches must be provided and >= batches when keff_trigger_std_dev is set"
            )
        settings.trigger_active = True
        settings.trigger_max_batches = int(trigger_max_batches)
        settings.trigger_batch_interval = max(1, int(trigger_batch_interval))
        settings.keff_trigger = {
            "type": "std_dev",
            "threshold": float(keff_trigger_std_dev),
        }

    tally_metadata: TallyMetadata | None = None
    if tally_config is not None and tally_config.enable_tallies:
        fuel_openmc_ids = {
            built.openmc_material.id
            for mid, built in built_records.items()
            if mid.startswith('fuel.') or catalog[mid].get("category") == "fuel"
        }
        tallies, tally_metadata = build_neutronics_tallies(
            geometry,
            raw_config,
            fuel_openmc_ids,
            tally_config,
        )
    else:
        tallies = openmc.Tallies()

    distributed_report: dict[str, Any] | None = None
    if distributed_cell_feedback is not None:
        distributed_report = apply_distributed_cell_feedback(geometry, distributed_cell_feedback)

    # Initialize immutable P.7 job folder and export XMLs
    job_folder = existing_job_folder if existing_job_folder is not None else JobFolder.initialize(jobs_root, run_id, design_snapshot)
    xml_dir = job_folder.openmc_xml_dir
    materials_xml = xml_dir / "materials.xml"
    geometry_xml = xml_dir / "geometry.xml"
    settings_xml = xml_dir / "settings.xml"
    tallies_xml = xml_dir / "tallies.xml"

    materials.export_to_xml(str(materials_xml))
    geometry.export_to_xml(str(geometry_xml))
    settings.export_to_xml(str(settings_xml))
    tallies.export_to_xml(str(tallies_xml))

    # Record nuclear data library and build metadata in provenance.json
    prov = json.loads(job_folder.provenance_path.read_text(encoding="utf-8"))
    prov["nuclear_data_library"] = library.to_provenance_dict()
    prov["temperature_method"] = treatment["temperature_method"]
    prov["wmp_active"] = bool(treatment["wmp_active"])
    prov["wmp_data_available"] = bool(treatment["wmp_data_available"])
    prov["temperature_range_K"] = list(treatment["temperature_range_K"])
    if treatment.get("wmp_disabled_reason"):
        prov["wmp_disabled_reason"] = str(treatment["wmp_disabled_reason"])
    prov["full_core_3d"] = True
    prov["source_rejection_fraction"] = float(source_rejection_fraction)
    prov["symmetry_editing_only"] = True
    prov["openmc_xml"] = {
        "materials": str(materials_xml.relative_to(job_folder.root)),
        "geometry": str(geometry_xml.relative_to(job_folder.root)),
        "settings": str(settings_xml.relative_to(job_folder.root)),
        "tallies": str(tallies_xml.relative_to(job_folder.root)),
    }
    prov["material_densities_g_cm3"] = {
        mid: {
            "temperature_K": b.temperature_K,
            "pressure_MPa": b.pressure_MPa,
            "density_g_cm3": b.density_g_cm3,
            "sab_tables": list(b.sab_tables),
        }
        for mid, b in built_records.items()
    }
    if tally_metadata is not None:
        prov["tally_metadata"] = tally_metadata.to_dict()
    if distributed_report is not None:
        prov["feedback_spatial_resolution"] = distributed_report["feedback_spatial_resolution"]
        prov["distributed_cell_feedback"] = {
            "mapping": distributed_report["mapping"],
            "per_instance_temperature": distributed_report["per_instance_temperature"],
            "per_instance_density": distributed_report["per_instance_density"],
            "n_assigned_cells": distributed_report["n_assigned_cells"],
            "max_overlapping_axial_zones": distributed_report["max_overlapping_axial_zones"],
            "axial_resolution_note": distributed_report["axial_resolution_note"],
            "fallbacks": distributed_report["fallbacks"],
            "openmc_support": distributed_report["openmc_support"],
        }
    job_folder.provenance_path.write_text(json.dumps(prov, indent=2) + "\n", encoding="utf-8")

    return ModelBuildResult(
        job_folder=job_folder,
        openmc_xml_dir=xml_dir,
        materials_xml=materials_xml,
        geometry_xml=geometry_xml,
        settings_xml=settings_xml,
        tallies_xml=tallies_xml,
        library=library,
        material_records=built_records,
        tally_metadata=tally_metadata,
    )
