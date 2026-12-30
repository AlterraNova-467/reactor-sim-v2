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
from physics.geometry.axial import AxialFeatureKind, AxialStack
from physics.geometry.control import ControlSystem
from physics.geometry.extent import (
    align_axial_stack_to_active_height,
    resolve_core_bounding_box,
    resolve_core_height_cm,
)
from physics.geometry.radial import RadialLayer, RadialLayerRole, RadialLayerStack
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import TrisoChannelShape
from physics.geometry.subparts import SubPartLibrary
from physics.materials.catalog import MATERIALS_DIR, load_all_materials
from physics.materials.density import OutOfBoundsPolicy
from physics.neutronics.axial_attach import (
    apply_axial_stack_to_core,
    attach_outer_radial_layers,
    parse_axial_stack,
)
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
    axial_stack: AxialStack | None = None,
) -> set[str]:
    """Collect every catalog material_id referenced by sub-parts, config, and radial layers."""
    ids: set[str] = set()
    for part in subparts.all_parts():
        if part.material_id is not None:
            ids.add(part.material_id)
        if part.interior_fill is not None:
            ids.add(part.interior_fill)
        if isinstance(part.shape, TrisoChannelShape):
            for mid in part.shape.layer_material_ids().values():
                if mid:
                    ids.add(mid)
            if part.shape.matrix_material_id:
                ids.add(part.shape.matrix_material_id)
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
    if axial_stack is not None:
        for layer in axial_stack.layers:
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
    *,
    archetype_id: str = "",
    axial_stack: AxialStack | None = None,
) -> openmc.Geometry:
    """Wrap radial layers outside the core into one non-overlapping full-3D geometry."""
    return attach_outer_radial_layers(
        core_geometry,
        archetype_id,
        archetype_config,
        radial_stack,
        materials,
        axial_stack=axial_stack,
        void_radial_layer_ids=void_radial_layer_ids,
    )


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

    updated_roots: list[openmc.Cell] = []
    bounded_control_cells: list[openmc.Cell] = []
    seen_control: set[str] = set()
    for core_cell in root_cells:
        core_region = core_cell.region
        if core_region is None or str(core_cell.name or "").startswith("radial_"):
            updated_roots.append(core_cell)
            continue
        new_core_region = core_region
        for cell in active_cells:
            if cell.region is None:
                continue
            overlap = cell.region & core_region
            new_core_region = new_core_region & ~cell.region
            key = f"{cell.name}:{core_cell.name}"
            if key in seen_control:
                continue
            seen_control.add(key)
            bounded_control_cells.append(
                openmc.Cell(
                    name=cell.name,
                    fill=cell.fill,
                    region=overlap,
                )
            )
        updated_roots.append(
            openmc.Cell(
                name=core_cell.name,
                fill=core_cell.fill,
                region=new_core_region,
            )
        )

    if not bounded_control_cells:
        return geometry
    return openmc.Geometry([*updated_roots, *bounded_control_cells])


def _core_source_box(
    archetype_config: dict[str, Any],
    *,
    archetype_id: str | None = None,
    axial_stack: AxialStack | None = None,
) -> tuple[list[float], list[float]]:
    ll, ur, _asm = resolve_core_bounding_box(
        archetype_config,
        archetype_id=archetype_id,
        axial_stack=axial_stack,
    )
    # Keep the historical 0.9 inset so the initial source sits inside the modeled core.
    cx = 0.5 * (ll[0] + ur[0])
    cy = 0.5 * (ll[1] + ur[1])
    cz = 0.5 * (ll[2] + ur[2])
    hx = 0.5 * (ur[0] - ll[0]) * 0.9
    hy = 0.5 * (ur[1] - ll[1]) * 0.9
    hz = 0.5 * (ur[2] - ll[2]) * 0.9
    return ([cx - hx, cy - hy, cz - hz], [cx + hx, cy + hy, cz + hz])


def _design_isotopic_inputs(design_snapshot: dict[str, Any]) -> dict[str, Any]:
    materials = design_snapshot.get("materials")
    nested = materials if isinstance(materials, dict) else {}
    return {
        "pu_preset_id": design_snapshot.get("pu_vector_preset")
        or design_snapshot.get("mox_pu_preset")
        or nested.get("pu_vector_preset"),
        "pu_isotopics": design_snapshot.get("pu_isotopics") or nested.get("pu_isotopics"),
        "li7_enrichment_at_pct": design_snapshot.get("li7_enrichment_at_pct")
        if design_snapshot.get("li7_enrichment_at_pct") is not None
        else nested.get("li7_enrichment_at_pct"),
        "d2o_purity_wt_pct": design_snapshot.get("d2o_purity_wt_pct")
        if design_snapshot.get("d2o_purity_wt_pct") is not None
        else nested.get("d2o_purity_wt_pct"),
    }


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
    axial_stack = parse_axial_stack(design_snapshot)
    if axial_stack is not None:
        axial_stack = align_axial_stack_to_active_height(
            axial_stack, resolve_core_height_cm(raw_config)
        )
    referenced_ids = collect_referenced_material_ids(
        subparts, raw_config, radial_stack=radial_stack, axial_stack=axial_stack
    )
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
    isotopic_inputs = _design_isotopic_inputs(design_snapshot)
    t_overrides = temperature_overrides_K or {}
    p_overrides = pressure_overrides_MPa or {}
    scale_overrides = density_scale_overrides or {}
    void_ids = set(void_material_ids or ())

    def _build_one(mid: str, enrich: float | None, name_override: str | None = None) -> BuiltMaterialRecord:
        rec = catalog[mid]
        built = build_openmc_material(
            rec,
            available_sab_tables=library.available_sab_tables,
            library_name=library.name,
            temp_K=t_overrides.get(mid),
            pressure_MPa=p_overrides.get(mid),
            enrichment_wt_pct=enrich if rec.get("category") == "fuel" else None,
            density_policy=density_policy,
            density_scale=scale_overrides.get(mid),
            soluble_boron_ppm=(
                soluble_boron_ppm
                if soluble_boron_material_ids is not None and mid in set(soluble_boron_material_ids)
                else None
            ),
            pu_preset_id=isotopic_inputs["pu_preset_id"],
            pu_isotopics=isotopic_inputs["pu_isotopics"],
            li7_enrichment_at_pct=isotopic_inputs["li7_enrichment_at_pct"],
            d2o_purity_wt_pct=(
                isotopic_inputs["d2o_purity_wt_pct"]
                if "d2o" in mid
                else None
            ),
        )
        if name_override is not None:
            built.openmc_material.name = name_override
        return built

    built_records: dict[str, BuiltMaterialRecord] = {}
    openmc_mats_by_id: dict[str, openmc.Material] = {}
    for mid in sorted(referenced_ids):
        if mid in void_ids:
            continue
        built = _build_one(mid, enrichment_wt_pct)
        built_records[mid] = built
        openmc_mats_by_id[mid] = built.openmc_material

    arch = DEFAULT_REGISTRY.get(archetype_id)
    core_geom = arch.build_openmc_geometry(raw_config, subparts, openmc_mats_by_id)
    if axial_stack is not None:
        enrichment_fills: dict[str, Any] = {}
        zone_enrichments = {
            layer.layer_id: layer.enrichment_wt_pct
            for layer in axial_stack.layers
            if layer.feature == AxialFeatureKind.ENRICHMENT_ZONE
        }
        base_enrichment = enrichment_wt_pct
        for layer_id, zone_enr in zone_enrichments.items():
            if zone_enr is None or base_enrichment is None or float(zone_enr) == float(base_enrichment):
                continue
            zone_mats = dict(openmc_mats_by_id)
            for mid in list(openmc_mats_by_id):
                if catalog.get(mid, {}).get("category") == "fuel" or str(mid).startswith("fuel."):
                    clone_name = f"{mid}__{layer_id}"
                    cloned = _build_one(mid, float(zone_enr), name_override=clone_name)
                    built_records[clone_name] = cloned
                    zone_mats[mid] = cloned.openmc_material
                    openmc_mats_by_id[clone_name] = cloned.openmc_material
            zone_geom = arch.build_openmc_geometry(raw_config, subparts, zone_mats)
            zone_roots = list(zone_geom.root_universe.cells.values())
            if len(zone_roots) == 1:
                enrichment_fills[layer_id] = zone_roots[0].fill
            else:
                enrichment_fills[layer_id] = zone_geom.root_universe
        core_geom = apply_axial_stack_to_core(
            core_geom,
            axial_stack,
            openmc_mats_by_id,
            enrichment_fills=enrichment_fills,
        )
    if radial_stack is not None:
        geometry = _attach_outer_radial_layers(
            core_geom,
            raw_config,
            radial_stack,
            openmc_mats_by_id,
            void_radial_layer_ids=set(void_radial_layer_ids or ()),
            archetype_id=archetype_id,
            axial_stack=axial_stack,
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
    ll, ur = _core_source_box(raw_config, archetype_id=archetype_id)
    settings.source = openmc.IndependentSource(
        space=openmc.stats.Box(ll, ur),
        constraints={"fissionable": True},
    )
    # Expand entropy mesh slightly beyond the 0.9x source box so all fission sites stay inside.
    # Expand about the source-box center so axial stacks that are not origin-centered stay covered.
    entropy_mesh = openmc.RegularMesh()
    entropy_ll: list[float] = []
    entropy_ur: list[float] = []
    for lo, hi in zip(ll, ur, strict=True):
        center = 0.5 * (lo + hi)
        half = 0.5 * (hi - lo) * 1.01
        entropy_ll.append(center - half)
        entropy_ur.append(center + half)
    entropy_mesh.lower_left = entropy_ll
    entropy_mesh.upper_right = entropy_ur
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
            if mid.startswith("fuel.")
            or catalog.get(mid.split("__", 1)[0], {}).get("category") == "fuel"
        }
        tallies, tally_metadata = build_neutronics_tallies(
            geometry,
            raw_config,
            fuel_openmc_ids,
            tally_config,
            archetype_id=archetype_id,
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
            "isotopics_provenance": b.isotopics_provenance,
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
