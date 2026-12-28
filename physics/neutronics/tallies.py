"""Neutronics tallies, thermal-power normalization, and tally_summary.json extraction (M3-T11).

Implements Section 2.5 MVP neutronics tallies:
- Core-total normalization tally (kappa-fission, fission, heating-local)
- Per-physical-pin-instance fission power tally (CellInstanceFilter over all physical fuel
  pin instances via geometry.determine_paths(), e.g. 41,448 pins in AP1000)
- Per-physical-pin-instance axial Z-zone fission power tally (MeshFilter(axial_mesh) x
  CellInstanceFilter) for exact hot-pin q'(z) and 3D pin-axial F_Q
- Assembly / channel 2D fission power tally (RegularMesh aligned to core grid)
- 3D regular mesh flux and heating/power tally (nx x ny x n_axial_zones, viewer-ready)
- Radial power profile (concentric radial rings derived from 2D core mesh)
- Axial power profile (1D RegularMesh with user-selected 10-20 axial zones)

All stored values and 1-sigma uncertainties are full float64 with explicit units and
normalization basis.
"""

from __future__ import annotations

import math
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import openmc

from physics.neutronics.peaking import compute_peaking_factor
from physics.neutronics.spectrum import (
    ResolvedGroupStructure,
    build_flux_spectrum_tally,
    extract_flux_spectrum,
    resolve_group_structure,
)

# Exact 2019 SI definition of 1 eV in Joules (NIST CODATA 2018 / 2022)
EV_TO_JOULES: float = 1.602176634e-19

AXIAL_ZONES_MIN: int = 10
AXIAL_ZONES_MAX: int = 20
DEFAULT_AXIAL_ZONES: int = 16
DEFAULT_RADIAL_RINGS: int = 8

# Maximum bin count to echo verbatim into summary["tallies"] raw traceability map
RAW_TALLY_MAX_BINS: int = 4096
TOP_PINS_LIMIT: int = 20

_LATTICE_TOKEN_RE = re.compile(r"^l(\d+)\(([^)]+)\)$")

# Tally relative 1-sigma uncertainty thresholds tally_uncertainty_thresholds_v1 (reviewed in M3-T22).
# Approved by Nuclear engineer and Nova as advisory: per-tally warning flags/badges only,
# never a hard gate on verified.value.
PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS: dict[str, Any] = {
    "proposal_id": "tally_uncertainty_thresholds_v1",
    "status": "approved_advisory_warning_flags_only",
    "enforcement": "advisory_warning_flags_and_badges_not_a_hard_gate_on_verified",
    "review_ticket": "M3-T22",
    "max_rel_std_dev_pct": {
        "core_total_kappa_fission": 0.25,
        "assembly_fission_power": 1.0,
        "axial_power_profile": 1.0,
        "radial_power_profile": 1.0,
        "pin_or_cell_fission_power": 2.0,
        "mesh_3d_flux_and_heating": 3.0,
        "flux_energy_spectrum": 5.0,
    },
}


@dataclass(frozen=True)
class TallyConfig:
    """User-configurable settings for M3-T11 neutronics tallies."""

    enable_tallies: bool = True
    axial_zones: int = DEFAULT_AXIAL_ZONES
    mesh_xy_dimension: tuple[int, int] | None = None
    radial_rings: int = DEFAULT_RADIAL_RINGS
    thermal_power_W: float | None = None
    include_pin_cell_tally: bool = True
    enable_spectrum: bool = True
    spectrum_group_structure: str | None = None
    spectrum_custom_edges_eV: tuple[float, ...] | None = None
    preset: str = "standard"

    def validate(self) -> None:
        if not (AXIAL_ZONES_MIN <= int(self.axial_zones) <= AXIAL_ZONES_MAX):
            raise ValueError(
                f"axial_zones must be in [{AXIAL_ZONES_MIN}, {AXIAL_ZONES_MAX}] "
                f"(Section 2.5), got {self.axial_zones}"
            )
        if self.mesh_xy_dimension is not None:
            nx, ny = self.mesh_xy_dimension
            if int(nx) < 1 or int(ny) < 1:
                raise ValueError(
                    f"mesh_xy_dimension entries must be >= 1, got {self.mesh_xy_dimension}"
                )
        if int(self.radial_rings) < 1:
            raise ValueError(f"radial_rings must be >= 1, got {self.radial_rings}")
        if self.thermal_power_W is not None:
            p = float(self.thermal_power_W)
            if not math.isfinite(p) or p <= 0.0:
                raise ValueError(f"thermal_power_W must be finite and > 0, got {self.thermal_power_W}")
        if self.enable_spectrum:
            resolve_group_structure(
                self.spectrum_group_structure,
                preset=self.preset,
                custom_edges_eV=self.spectrum_custom_edges_eV,
            )


@dataclass(frozen=True)
class TallyMetadata:
    """Geometry and mesh metadata recorded alongside tallies.xml for statepoint extraction."""

    core_lower_left_cm: tuple[float, float, float]
    core_upper_right_cm: tuple[float, float, float]
    assembly_xy_dimension: tuple[int, int]
    mesh_3d_dimension: tuple[int, int, int]
    axial_zones: int
    radial_rings: int
    fuel_cell_ids: tuple[int, ...]
    fuel_cell_names: dict[int, str]
    thermal_power_W: float | None
    spectrum_structure: ResolvedGroupStructure | None = None
    fuel_cell_instance_counts: dict[int, int] = field(default_factory=dict)
    fuel_instance_xy_cm: tuple[tuple[float, float], ...] | None = field(
        default=None, repr=False, compare=False
    )

    def total_fuel_instances(self) -> int:
        if self.fuel_cell_instance_counts:
            return sum(int(self.fuel_cell_instance_counts.get(cid, 1)) for cid in self.fuel_cell_ids)
        return len(self.fuel_cell_ids)

    def fuel_cell_instances(self) -> list[tuple[int, int]]:
        pairs: list[tuple[int, int]] = []
        for cid in self.fuel_cell_ids:
            n_inst = int(self.fuel_cell_instance_counts.get(cid, 1))
            for inst in range(n_inst):
                pairs.append((int(cid), inst))
        return pairs

    def to_dict(self) -> dict[str, Any]:
        return {
            "core_lower_left_cm": list(self.core_lower_left_cm),
            "core_upper_right_cm": list(self.core_upper_right_cm),
            "assembly_xy_dimension": list(self.assembly_xy_dimension),
            "mesh_3d_dimension": list(self.mesh_3d_dimension),
            "axial_zones": int(self.axial_zones),
            "radial_rings": int(self.radial_rings),
            "fuel_cell_ids": list(self.fuel_cell_ids),
            "fuel_cell_names": {str(k): v for k, v in self.fuel_cell_names.items()},
            "fuel_cell_instance_counts": {
                str(k): int(v) for k, v in self.fuel_cell_instance_counts.items()
            },
            "thermal_power_W": float(self.thermal_power_W) if self.thermal_power_W is not None else None,
            "spectrum_structure": (
                self.spectrum_structure.to_metadata_dict()
                if self.spectrum_structure is not None
                else None
            ),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> TallyMetadata:
        ll = raw["core_lower_left_cm"]
        ur = raw["core_upper_right_cm"]
        axy = raw["assembly_xy_dimension"]
        m3 = raw["mesh_3d_dimension"]
        return cls(
            core_lower_left_cm=(float(ll[0]), float(ll[1]), float(ll[2])),
            core_upper_right_cm=(float(ur[0]), float(ur[1]), float(ur[2])),
            assembly_xy_dimension=(int(axy[0]), int(axy[1])),
            mesh_3d_dimension=(int(m3[0]), int(m3[1]), int(m3[2])),
            axial_zones=int(raw["axial_zones"]),
            radial_rings=int(raw["radial_rings"]),
            fuel_cell_ids=tuple(int(i) for i in raw.get("fuel_cell_ids", [])),
            fuel_cell_names={int(k): str(v) for k, v in raw.get("fuel_cell_names", {}).items()},
            fuel_cell_instance_counts={
                int(k): int(v) for k, v in raw.get("fuel_cell_instance_counts", {}).items()
            },
            thermal_power_W=(
                float(raw["thermal_power_W"]) if raw.get("thermal_power_W") is not None else None
            ),
            spectrum_structure=(
                ResolvedGroupStructure.from_metadata_dict(raw["spectrum_structure"])
                if isinstance(raw.get("spectrum_structure"), dict)
                else None
            ),
        )


def resolve_core_bounding_box(
    archetype_config: dict[str, Any],
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[int, int]]:
    """Compute core active bounding box (lower_left_cm, upper_right_cm) and assembly (nx, ny)."""
    height = float(archetype_config["height_cm"])
    hz = 0.5 * height

    grid = archetype_config.get("map")
    pitch_raw = archetype_config.get("block_pitch_cm", archetype_config.get("pitch_cm"))
    if (
        isinstance(grid, list)
        and grid
        and isinstance(grid[0], list)
        and grid[0]
        and pitch_raw is not None
    ):
        ny = len(grid)
        nx = len(grid[0])
        pitch = float(pitch_raw)
        hx = 0.5 * nx * pitch
        hy = 0.5 * ny * pitch
        return ((-hx, -hy, -hz), (hx, hy, hz), (nx, ny))

    clip = archetype_config.get("cylindrical_clip")
    if isinstance(clip, dict) and clip.get("radius_cm") is not None:
        r = float(clip["radius_cm"])
        return ((-r, -r, -hz), (r, r, hz), (10, 10))

    r = float(archetype_config.get("core_radius_cm", 50.0))
    return ((-r, -r, -hz), (r, r, hz), (10, 10))


def _resolve_instance_xy_cm(
    path: str,
    cells: dict[int, openmc.Cell],
    lattices: dict[int, openmc.Lattice],
) -> tuple[float, float]:
    """Compute exact world (x, y) center in cm for an OpenMC cell instance path."""
    x = 0.0
    y = 0.0
    leaf_cell: openmc.Cell | None = None
    for tok in path.split("->"):
        if tok.startswith("c"):
            cid = int(tok[1:])
            cell = cells.get(cid)
            if cell is not None:
                leaf_cell = cell
                if cell.translation is not None:
                    x += float(cell.translation[0])
                    y += float(cell.translation[1])
        elif tok.startswith("l"):
            m = _LATTICE_TOKEN_RE.match(tok)
            if m:
                lid = int(m.group(1))
                lat = lattices.get(lid)
                idx_parts = [int(p.strip()) for p in m.group(2).split(",")]
                if isinstance(lat, openmc.RectLattice) and len(idx_parts) >= 2:
                    ix, iy = idx_parts[0], idx_parts[1]
                    x += float(lat.lower_left[0]) + (ix + 0.5) * float(lat.pitch[0])
                    y += float(lat.lower_left[1]) + (iy + 0.5) * float(lat.pitch[1])
                elif isinstance(lat, openmc.HexLattice):
                    x += float(lat.center[0])
                    y += float(lat.center[1])
    if leaf_cell is not None and leaf_cell.region is not None:
        bbox = leaf_cell.bounding_box
        lx, ly = float(bbox.lower_left[0]), float(bbox.lower_left[1])
        ux, uy = float(bbox.upper_right[0]), float(bbox.upper_right[1])
        if math.isfinite(lx) and math.isfinite(ux):
            x += 0.5 * (lx + ux)
        if math.isfinite(ly) and math.isfinite(uy):
            y += 0.5 * (ly + uy)
    return (x, y)


def _collect_fuel_cell_instances(
    geometry: openmc.Geometry,
    fuel_openmc_material_ids: set[int],
) -> tuple[
    list[openmc.Cell],
    list[tuple[int, int]],
    dict[int, int],
    tuple[tuple[float, float], ...],
]:
    """Resolve all physical fuel cell instances (cell_id, instance) and world (x, y) centers."""
    geometry.determine_paths()
    cells = geometry.get_all_cells()
    lattices = geometry.get_all_lattices()

    fuel_cells: list[openmc.Cell] = []
    for cid in sorted(cells.keys()):
        cell = cells[cid]
        if isinstance(cell.fill, openmc.Material) and cell.fill.id in fuel_openmc_material_ids:
            fuel_cells.append(cell)

    instances: list[tuple[int, int]] = []
    instance_counts: dict[int, int] = {}
    xy_list: list[tuple[float, float]] = []

    for cell in fuel_cells:
        n_inst = int(cell.num_instances)
        if n_inst <= 0:
            continue
        cid = int(cell.id)
        instance_counts[cid] = n_inst
        paths = cell.paths
        for inst in range(n_inst):
            instances.append((cid, inst))
            if inst < len(paths):
                xy_list.append(_resolve_instance_xy_cm(paths[inst], cells, lattices))
            else:
                xy_list.append((0.0, 0.0))

    active_fuel_cells = [c for c in fuel_cells if int(c.id) in instance_counts]
    return active_fuel_cells, instances, instance_counts, tuple(xy_list)


def _load_xy_for_pairs_from_xml(
    statepoint_path: Path,
    target_pairs: set[tuple[int, int]],
) -> dict[tuple[int, int], tuple[float, float]]:
    """Lazily resolve world (x, y) centers for specific (cell_id, instance) pairs from geometry.xml."""
    xml_dir = statepoint_path.parent
    geom_xml = xml_dir / "geometry.xml"
    mat_xml = xml_dir / "materials.xml"
    if not geom_xml.exists() or not mat_xml.exists():
        return {}
    result: dict[tuple[int, int], tuple[float, float]] = {}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        mats = openmc.Materials.from_xml(str(mat_xml))
        geom = openmc.Geometry.from_xml(path=str(geom_xml), materials=mats)
        geom.determine_paths()
        cells = geom.get_all_cells()
        lattices = geom.get_all_lattices()
        for cid, inst in target_pairs:
            cell = cells.get(cid)
            if cell is not None and inst < len(cell.paths):
                result[(cid, inst)] = _resolve_instance_xy_cm(cell.paths[inst], cells, lattices)
    return result


def build_neutronics_tallies(
    geometry: openmc.Geometry,
    archetype_config: dict[str, Any],
    fuel_openmc_material_ids: set[int],
    config: TallyConfig,
) -> tuple[openmc.Tallies, TallyMetadata]:
    """Build standard M3-T11 OpenMC tallies and return (Tallies, TallyMetadata)."""
    config.validate()
    ll, ur, asm_xy = resolve_core_bounding_box(archetype_config)
    nx_3d, ny_3d = config.mesh_xy_dimension if config.mesh_xy_dimension is not None else asm_xy
    nz = int(config.axial_zones)

    fuel_cells, fuel_instances, instance_counts, instance_xy_cm = _collect_fuel_cell_instances(
        geometry, fuel_openmc_material_ids
    )
    fuel_cell_ids = tuple(int(c.id) for c in fuel_cells)
    fuel_cell_names = {int(c.id): str(c.name or f"cell_{c.id}") for c in fuel_cells}

    tallies = openmc.Tallies()

    # 1. Core-total power normalization tally
    t_norm = openmc.Tally(name="core_power_norm")
    t_norm.scores = ["kappa-fission", "fission", "heating-local"]
    tallies.append(t_norm)

    # Shared 1D axial RegularMesh (10-20 zones) used by axial_power_profile and pin_axial_fission_power
    axial_mesh = openmc.RegularMesh(name="axial_1d_mesh")
    axial_mesh.lower_left = list(ll)
    axial_mesh.upper_right = list(ur)
    axial_mesh.dimension = [1, 1, nz]

    # 2. True per-physical-pin-instance fission power & axial Z-zone power tallies
    if config.include_pin_cell_tally and fuel_instances:
        cif = openmc.CellInstanceFilter(fuel_instances)

        t_cell = openmc.Tally(name="cell_fission_power")
        t_cell.filters = [cif]
        t_cell.scores = ["kappa-fission", "fission"]
        tallies.append(t_cell)

        t_pin_axial = openmc.Tally(name="pin_axial_fission_power")
        t_pin_axial.filters = [openmc.MeshFilter(axial_mesh), cif]
        t_pin_axial.scores = ["kappa-fission"]
        tallies.append(t_pin_axial)

    # 3. Assembly / channel 2D fission power tally
    asm_mesh = openmc.RegularMesh(name="assembly_2d_mesh")
    asm_mesh.lower_left = list(ll)
    asm_mesh.upper_right = list(ur)
    asm_mesh.dimension = [int(asm_xy[0]), int(asm_xy[1]), 1]
    t_asm = openmc.Tally(name="assembly_fission_power")
    t_asm.filters = [openmc.MeshFilter(asm_mesh)]
    t_asm.scores = ["kappa-fission", "fission"]
    tallies.append(t_asm)

    # 4. 3D regular mesh flux and heating/power tally (feeds 3D viewer)
    mesh_3d = openmc.RegularMesh(name="core_3d_mesh")
    mesh_3d.lower_left = list(ll)
    mesh_3d.upper_right = list(ur)
    mesh_3d.dimension = [int(nx_3d), int(ny_3d), nz]
    t_mesh3d = openmc.Tally(name="mesh_3d_flux_heating")
    t_mesh3d.filters = [openmc.MeshFilter(mesh_3d)]
    t_mesh3d.scores = ["flux", "kappa-fission", "heating-local"]
    tallies.append(t_mesh3d)

    # 5. 1D axial power profile tally (10-20 axial zones)
    t_axial = openmc.Tally(name="axial_power_profile")
    t_axial.filters = [openmc.MeshFilter(axial_mesh)]
    t_axial.scores = ["kappa-fission", "fission"]
    tallies.append(t_axial)

    resolved_spec: ResolvedGroupStructure | None = None
    if config.enable_spectrum:
        resolved_spec = resolve_group_structure(
            config.spectrum_group_structure,
            preset=config.preset,
            custom_edges_eV=config.spectrum_custom_edges_eV,
        )
        tallies.append(build_flux_spectrum_tally(resolved_spec))

    meta = TallyMetadata(
        core_lower_left_cm=ll,
        core_upper_right_cm=ur,
        assembly_xy_dimension=(int(asm_xy[0]), int(asm_xy[1])),
        mesh_3d_dimension=(int(nx_3d), int(ny_3d), nz),
        axial_zones=nz,
        radial_rings=int(config.radial_rings),
        fuel_cell_ids=fuel_cell_ids,
        fuel_cell_names=fuel_cell_names,
        thermal_power_W=float(config.thermal_power_W) if config.thermal_power_W is not None else None,
        spectrum_structure=resolved_spec,
        fuel_cell_instance_counts=instance_counts,
        fuel_instance_xy_cm=instance_xy_cm,
    )
    return tallies, meta


def _extract_score_arrays(
    tally: openmc.Tally,
    score_name: str,
) -> tuple[np.ndarray, np.ndarray]:
    scores = [str(s) for s in tally.scores]
    if score_name not in scores:
        raise KeyError(f"Score {score_name!r} not found in tally {tally.name!r} ({scores})")
    idx = scores.index(score_name)
    mean = np.asarray(tally.mean[:, 0, idx], dtype=np.float64)
    std = np.asarray(tally.std_dev[:, 0, idx], dtype=np.float64)
    return mean, std


def _propagate_product_std(
    a: np.ndarray,
    sa: np.ndarray,
    b: float,
    sb: float,
) -> np.ndarray:
    """Propagate 1-sigma uncertainty for c = a * b assuming independent factors."""
    return np.sqrt((sa * b) ** 2 + (a * sb) ** 2, dtype=np.float64)


def _compute_normalization(
    core_kappa_eV: float,
    core_kappa_std_eV: float,
    thermal_power_W: float | None,
) -> dict[str, Any]:
    if thermal_power_W is not None:
        p_w = float(thermal_power_W)
        if p_w <= 0.0 or not math.isfinite(p_w):
            raise ValueError(f"thermal_power_W must be positive finite, got {thermal_power_W}")
        if core_kappa_eV <= 0.0:
            raise ValueError(
                f"Cannot normalize to thermal_power_W={p_w}: core kappa-fission is {core_kappa_eV}"
            )
        e_per_src_J = core_kappa_eV * EV_TO_JOULES
        e_per_src_std_J = core_kappa_std_eV * EV_TO_JOULES
        source_rate = p_w / e_per_src_J
        source_rate_std = source_rate * (e_per_src_std_J / e_per_src_J) if e_per_src_J > 0.0 else 0.0
        power_scale_W_per_eV = source_rate * EV_TO_JOULES
        power_scale_std = source_rate_std * EV_TO_JOULES
        return {
            "basis": "thermal_power_W",
            "energy_score": "kappa-fission",
            "ev_to_joules": EV_TO_JOULES,
            "thermal_power_W": p_w,
            "thermal_power_MWth": p_w / 1.0e6,
            "core_kappa_fission_eV_per_source": float(core_kappa_eV),
            "core_kappa_fission_std_dev_eV_per_source": float(core_kappa_std_eV),
            "source_rate_n_per_s": float(source_rate),
            "source_rate_std_dev_n_per_s": float(source_rate_std),
            "power_scale_W_per_eV": float(power_scale_W_per_eV),
            "power_scale_std_dev_W_per_eV": float(power_scale_std),
            "power_unit": "W",
            "flux_unit": "n/(cm^2*s)",
            "linear_power_unit": "kW/m",
        }
    return {
        "basis": "per_source_particle",
        "energy_score": "kappa-fission",
        "ev_to_joules": EV_TO_JOULES,
        "core_kappa_fission_eV_per_source": float(core_kappa_eV),
        "core_kappa_fission_std_dev_eV_per_source": float(core_kappa_std_eV),
        "source_rate_n_per_s": 1.0,
        "source_rate_std_dev_n_per_s": 0.0,
        "power_scale_W_per_eV": 1.0,
        "power_scale_std_dev_W_per_eV": 0.0,
        "power_unit": "eV/source",
        "flux_unit": "n*cm/source/cm^3",
        "linear_power_unit": "eV/(source*m)",
    }


def _relative_profile(
    values: np.ndarray,
    stds: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Normalize a positive profile to unit mean over non-zero active bins."""
    active = values > 0.0
    if not np.any(active):
        return np.zeros_like(values, dtype=np.float64), np.zeros_like(stds, dtype=np.float64)
    mean_active = float(np.mean(values[active]))
    if mean_active <= 0.0:
        return np.zeros_like(values, dtype=np.float64), np.zeros_like(stds, dtype=np.float64)
    rel = values / mean_active
    rel_std = stds / mean_active
    return rel, rel_std


def _build_pin_instance_record(
    idx: int,
    cid: int,
    inst: int,
    cell_name: str,
    xy_cm: tuple[float, float],
    power: float,
    std_dev: float,
) -> dict[str, Any]:
    return {
        "instance_index": int(idx),
        "cell_id": int(cid),
        "instance": int(inst),
        "cell_name": str(cell_name),
        "pin_id": f"cell_{cid}_inst_{inst}",
        "center_xy_cm": [float(xy_cm[0]), float(xy_cm[1])],
        "power": float(power),
        "std_dev": float(std_dev),
    }


def extract_tally_summary(
    sp: openmc.StatePoint,
    run_id: str,
    metadata: TallyMetadata | None = None,
    *,
    thermal_power_W: float | None = None,
    accuracy_tier: str = "screening",
    verified: bool = False,
) -> dict[str, Any]:
    """Extract all M3-T11 neutronics tallies from an OpenMC StatePoint into tally_summary.json."""
    by_name: dict[str, openmc.Tally] = {
        str(t.name or f"tally_{tid}"): t for tid, t in sp.tallies.items()
    }

    # Preserve compact raw tallies map for traceability (skip huge per-pin-instance arrays
    # whose structured extractions live under pin_cell_fission_power)
    raw_tallies: dict[str, Any] = {}
    for tid, tally in sp.tallies.items():
        if int(tally.mean.size) > RAW_TALLY_MAX_BINS:
            continue
        raw_tallies[str(tid)] = {
            "name": str(tally.name or f"tally_{tid}"),
            "scores": [str(s) for s in tally.scores],
            "mean": [float(x) for x in tally.mean.ravel().tolist()],
            "std_dev": [float(x) for x in tally.std_dev.ravel().tolist()],
        }

    eff_power = thermal_power_W if thermal_power_W is not None else (
        metadata.thermal_power_W if metadata is not None else None
    )

    summary: dict[str, Any] = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "accuracy_tier": str(accuracy_tier),
        "verified": bool(verified),
        "proposed_uncertainty_thresholds": PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS,
        "tallies": raw_tallies,
    }

    if "core_power_norm" not in by_name or metadata is None:
        return summary

    t_norm = by_name["core_power_norm"]
    core_kf, core_kf_std = _extract_score_arrays(t_norm, "kappa-fission")
    core_kf_val = float(core_kf[0])
    core_kf_std_val = float(core_kf_std[0])

    norm = _compute_normalization(core_kf_val, core_kf_std_val, eff_power)
    summary["normalization"] = norm

    scale = float(norm["power_scale_W_per_eV"])
    scale_std = float(norm["power_scale_std_dev_W_per_eV"])
    src_rate = float(norm["source_rate_n_per_s"])
    src_rate_std = float(norm["source_rate_std_dev_n_per_s"])
    p_unit = str(norm["power_unit"])
    f_unit = str(norm["flux_unit"])

    ll = metadata.core_lower_left_cm
    ur = metadata.core_upper_right_cm
    nz_ax = int(metadata.axial_zones)
    z_edges = np.linspace(ll[2], ur[2], nz_ax + 1, dtype=np.float64)
    z_centers = 0.5 * (z_edges[:-1] + z_edges[1:])
    dz_cm = float((ur[2] - ll[2]) / nz_ax)

    # 1. True per-physical-pin-instance fission power & axial Z-zone power
    if "cell_fission_power" in by_name:
        t_cell = by_name["cell_fission_power"]
        c_kf, c_kf_std = _extract_score_arrays(t_cell, "kappa-fission")
        c_pow = c_kf * scale
        c_pow_std = _propagate_product_std(c_kf, c_kf_std, scale, scale_std)
        n_instances = int(c_pow.size)

        # Read exact (cell_id, instance) bins from CellInstanceFilter if present
        pairs: list[tuple[int, int]]
        try:
            cif = t_cell.find_filter(openmc.CellInstanceFilter)
            pairs = [(int(row[0]), int(row[1])) for row in cif.bins]
        except ValueError:
            pairs = metadata.fuel_cell_instances()

        if len(pairs) != n_instances:
            pairs = metadata.fuel_cell_instances()[:n_instances]

        hot_idx = int(np.argmax(c_pow)) if n_instances > 0 else 0
        top_order = np.argsort(c_pow)[::-1][: min(TOP_PINS_LIMIT, n_instances)]

        # Also check pin_axial_fission_power before resolving coordinates so we do at most one XML load
        pz_pow: np.ndarray | None = None
        pz_std: np.ndarray | None = None
        f_q_pin = None
        iz_q = 0
        inst_q = 0
        if "pin_axial_fission_power" in by_name and n_instances > 0:
            t_pz = by_name["pin_axial_fission_power"]
            pz_kf, pz_kf_std = _extract_score_arrays(t_pz, "kappa-fission")
            if int(pz_kf.size) == nz_ax * n_instances:
                pz_pow = (pz_kf * scale).reshape((nz_ax, n_instances))
                pz_std = _propagate_product_std(pz_kf, pz_kf_std, scale, scale_std).reshape(
                    (nz_ax, n_instances)
                )
                f_q_pin = compute_peaking_factor(pz_pow, pz_std, exclude_zeros=False)
                iz_q, inst_q = divmod(int(f_q_pin.peak_flat_index), n_instances)

        # Resolve world (x, y) coordinates for hot pin, top pins, and 3D peak pin
        needed_indices = {int(hot_idx)} | {int(i) for i in top_order.tolist()}
        if f_q_pin is not None:
            needed_indices.add(int(inst_q))

        xy_map: dict[int, tuple[float, float]] = {}
        if (
            metadata.fuel_instance_xy_cm is not None
            and len(metadata.fuel_instance_xy_cm) == n_instances
        ):
            for idx in needed_indices:
                xy_map[idx] = metadata.fuel_instance_xy_cm[idx]
        else:
            sp_file = Path(str(sp._f.filename))
            pair_to_xy = _load_xy_for_pairs_from_xml(
                sp_file, {pairs[idx] for idx in needed_indices if idx < len(pairs)}
            )
            for idx in needed_indices:
                xy_map[idx] = pair_to_xy.get(pairs[idx], (0.0, 0.0)) if idx < len(pairs) else (0.0, 0.0)

        hot_cid, hot_inst = pairs[hot_idx] if n_instances > 0 else (0, 0)
        hot_record = _build_pin_instance_record(
            hot_idx,
            hot_cid,
            hot_inst,
            metadata.fuel_cell_names.get(hot_cid, f"cell_{hot_cid}"),
            xy_map.get(hot_idx, (0.0, 0.0)),
            float(c_pow[hot_idx]) if n_instances > 0 else 0.0,
            float(c_pow_std[hot_idx]) if n_instances > 0 else 0.0,
        )

        top_pins: list[dict[str, Any]] = []
        for idx_np in top_order:
            idx_i = int(idx_np)
            cid_i, inst_i = pairs[idx_i]
            top_pins.append(
                _build_pin_instance_record(
                    idx_i,
                    cid_i,
                    inst_i,
                    metadata.fuel_cell_names.get(cid_i, f"cell_{cid_i}"),
                    xy_map.get(idx_i, (0.0, 0.0)),
                    float(c_pow[idx_i]),
                    float(c_pow_std[idx_i]),
                )
            )

        pin_summary: dict[str, Any] = {
            "unit": p_unit,
            "filter_type": "cell_instance",
            "unique_cell_count": len(metadata.fuel_cell_ids),
            "instance_count": n_instances,
            "cell_count": n_instances,
            "active_instance_count": int(np.count_nonzero(c_pow > 0.0)),
            "total_power": float(np.sum(c_pow)),
            "mean_instance_power": float(np.mean(c_pow)) if n_instances > 0 else 0.0,
            "hot_pin_instance": hot_record,
            "top_pins": top_pins,
            "power": [float(v) for v in c_pow.tolist()],
            "std_dev": [float(v) for v in c_pow_std.tolist()],
        }

        if pz_pow is not None and pz_std is not None and f_q_pin is not None:
            hot_z_pow = pz_pow[:, hot_idx]
            hot_z_std = pz_std[:, hot_idx]
            pin_summary["hot_pin_axial_power"] = {
                "axial_zones": nz_ax,
                "dz_cm": dz_cm,
                "z_edges_cm": [float(v) for v in z_edges.tolist()],
                "z_centers_cm": [float(v) for v in z_centers.tolist()],
                "zone_power": [float(v) for v in hot_z_pow.tolist()],
                "zone_power_std_dev": [float(v) for v in hot_z_std.tolist()],
                "total_power": float(np.sum(hot_z_pow)),
            }
            q_cid, q_inst = pairs[inst_q]
            q_xy = xy_map.get(inst_q, (0.0, 0.0))
            pin_summary["pin_3d_peak"] = {
                "value": float(f_q_pin.value),
                "std_dev": float(f_q_pin.std_dev),
                "active_bin_count": int(f_q_pin.active_bin_count),
                "z_index": int(iz_q),
                "instance_index": int(inst_q),
                "cell_id": int(q_cid),
                "instance": int(q_inst),
                "pin_id": f"cell_{q_cid}_inst_{q_inst}",
                "center_xyz_cm": [float(q_xy[0]), float(q_xy[1]), float(z_centers[iz_q])],
                "power": float(pz_pow[iz_q, inst_q]),
                "std_dev_power": float(pz_std[iz_q, inst_q]),
            }

        summary["pin_cell_fission_power"] = pin_summary

    # 2. Assembly / channel 2D fission power + Radial power profile
    nx_a, ny_a = metadata.assembly_xy_dimension
    x_edges_a = np.linspace(ll[0], ur[0], nx_a + 1, dtype=np.float64)
    y_edges_a = np.linspace(ll[1], ur[1], ny_a + 1, dtype=np.float64)
    x_centers_a = 0.5 * (x_edges_a[:-1] + x_edges_a[1:])
    y_centers_a = 0.5 * (y_edges_a[:-1] + y_edges_a[1:])

    if "assembly_fission_power" in by_name:
        t_asm = by_name["assembly_fission_power"]
        a_kf, a_kf_std = _extract_score_arrays(t_asm, "kappa-fission")
        a_pow = a_kf * scale
        a_pow_std = _propagate_product_std(a_kf, a_kf_std, scale, scale_std)
        # OpenMC RegularMesh flattens x fastest, then y, then z -> reshape (ny, nx)
        a_pow_2d = a_pow.reshape((ny_a, nx_a))
        a_std_2d = a_pow_std.reshape((ny_a, nx_a))
        a_rel_2d, a_rel_std_2d = _relative_profile(a_pow_2d, a_std_2d)

        summary["assembly_fission_power"] = {
            "unit": p_unit,
            "dimension_xy": [int(nx_a), int(ny_a)],
            "index_order": "y_x",
            "x_edges_cm": [float(v) for v in x_edges_a.tolist()],
            "y_edges_cm": [float(v) for v in y_edges_a.tolist()],
            "x_centers_cm": [float(v) for v in x_centers_a.tolist()],
            "y_centers_cm": [float(v) for v in y_centers_a.tolist()],
            "power": [[float(v) for v in row] for row in a_pow_2d.tolist()],
            "std_dev": [[float(v) for v in row] for row in a_std_2d.tolist()],
            "relative_power": [[float(v) for v in row] for row in a_rel_2d.tolist()],
            "relative_std_dev": [[float(v) for v in row] for row in a_rel_std_2d.tolist()],
        }

        # Radial profile: concentric rings from core center (0, 0)
        xx, yy = np.meshgrid(x_centers_a, y_centers_a)
        rr = np.sqrt(xx**2 + yy**2)
        r_max = float(np.max(rr)) + 1.0e-9
        n_rings = max(1, int(metadata.radial_rings))
        r_edges = np.linspace(0.0, r_max, n_rings + 1, dtype=np.float64)
        rings_out: list[dict[str, Any]] = []
        ring_powers: list[float] = []
        ring_stds: list[float] = []
        for ir in range(n_rings):
            r0 = float(r_edges[ir])
            r1 = float(r_edges[ir + 1])
            mask = (rr >= r0) & (rr < r1) if ir < n_rings - 1 else (rr >= r0) & (rr <= r1)
            active_mask = mask & (a_pow_2d > 0.0)
            count = int(np.sum(active_mask))
            if count > 0:
                p_mean = float(np.mean(a_pow_2d[active_mask]))
                p_std = float(np.sqrt(np.sum(a_std_2d[active_mask] ** 2)) / count)
            else:
                p_mean = 0.0
                p_std = 0.0
            ring_powers.append(p_mean)
            ring_stds.append(p_std)
            rings_out.append(
                {
                    "ring_index": ir,
                    "r_inner_cm": r0,
                    "r_outer_cm": r1,
                    "r_center_cm": 0.5 * (r0 + r1),
                    "active_bin_count": count,
                    "mean_bin_power": p_mean,
                    "std_dev": p_std,
                }
            )
        rp_arr = np.asarray(ring_powers, dtype=np.float64)
        rs_arr = np.asarray(ring_stds, dtype=np.float64)
        r_rel, r_rel_std = _relative_profile(rp_arr, rs_arr)
        for ir, item in enumerate(rings_out):
            item["relative_power"] = float(r_rel[ir])
            item["relative_std_dev"] = float(r_rel_std[ir])

        summary["radial_power_profile"] = {
            "unit": p_unit,
            "ring_count": n_rings,
            "rings": rings_out,
        }

    # 3. 3D regular mesh flux and heating/power (viewer-ready)
    if "mesh_3d_flux_heating" in by_name:
        t_m3 = by_name["mesh_3d_flux_heating"]
        nx3, ny3, nz3 = metadata.mesh_3d_dimension
        dx = (ur[0] - ll[0]) / nx3
        dy = (ur[1] - ll[1]) / ny3
        dz = (ur[2] - ll[2]) / nz3
        voxel_vol = dx * dy * dz

        m_flux, m_flux_std = _extract_score_arrays(t_m3, "flux")
        m_kf, m_kf_std = _extract_score_arrays(t_m3, "kappa-fission")
        m_heat, m_heat_std = _extract_score_arrays(t_m3, "heating-local")

        # OpenMC flux tally on mesh is volume-integrated (n*cm/source) -> divide by voxel_vol
        flux_vol = (m_flux / voxel_vol) * src_rate
        flux_vol_std = _propagate_product_std(m_flux / voxel_vol, m_flux_std / voxel_vol, src_rate, src_rate_std)

        pow_3d = m_kf * scale
        pow_3d_std = _propagate_product_std(m_kf, m_kf_std, scale, scale_std)

        heat_3d = m_heat * scale
        heat_3d_std = _propagate_product_std(m_heat, m_heat_std, scale, scale_std)

        x_edges_3 = np.linspace(ll[0], ur[0], nx3 + 1, dtype=np.float64)
        y_edges_3 = np.linspace(ll[1], ur[1], ny3 + 1, dtype=np.float64)
        z_edges_3 = np.linspace(ll[2], ur[2], nz3 + 1, dtype=np.float64)

        summary["mesh_3d_flux_heating"] = {
            "mesh": {
                "lower_left_cm": [float(v) for v in ll],
                "upper_right_cm": [float(v) for v in ur],
                "dimension_xyz": [int(nx3), int(ny3), int(nz3)],
                "shape_zyx": [int(nz3), int(ny3), int(nx3)],
                "index_order": "z_y_x",
                "voxel_volume_cm3": float(voxel_vol),
                "x_edges_cm": [float(v) for v in x_edges_3.tolist()],
                "y_edges_cm": [float(v) for v in y_edges_3.tolist()],
                "z_edges_cm": [float(v) for v in z_edges_3.tolist()],
            },
            "flux": {
                "unit": f_unit,
                "mean": [float(v) for v in flux_vol.tolist()],
                "std_dev": [float(v) for v in flux_vol_std.tolist()],
            },
            "fission_power": {
                "unit": p_unit,
                "mean": [float(v) for v in pow_3d.tolist()],
                "std_dev": [float(v) for v in pow_3d_std.tolist()],
            },
            "heating_local": {
                "unit": p_unit,
                "mean": [float(v) for v in heat_3d.tolist()],
                "std_dev": [float(v) for v in heat_3d_std.tolist()],
            },
        }

    # 4. 1D axial power profile (10-20 axial zones)
    if "axial_power_profile" in by_name:
        t_ax = by_name["axial_power_profile"]
        dz_m = dz_cm / 100.0

        ax_kf, ax_kf_std = _extract_score_arrays(t_ax, "kappa-fission")
        ax_pow = ax_kf * scale
        ax_pow_std = _propagate_product_std(ax_kf, ax_kf_std, scale, scale_std)
        ax_rel, ax_rel_std = _relative_profile(ax_pow, ax_pow_std)

        if norm["basis"] == "thermal_power_W":
            ax_lhgr = (ax_pow / dz_m) / 1000.0  # kW/m
            ax_lhgr_std = (ax_pow_std / dz_m) / 1000.0
        else:
            ax_lhgr = ax_pow / dz_m
            ax_lhgr_std = ax_pow_std / dz_m

        summary["axial_power_profile"] = {
            "unit": p_unit,
            "linear_power_unit": str(norm["linear_power_unit"]),
            "axial_zones": nz_ax,
            "dz_cm": dz_cm,
            "z_edges_cm": [float(v) for v in z_edges.tolist()],
            "z_centers_cm": [float(v) for v in z_centers.tolist()],
            "power": [float(v) for v in ax_pow.tolist()],
            "std_dev": [float(v) for v in ax_pow_std.tolist()],
            "linear_power": [float(v) for v in ax_lhgr.tolist()],
            "linear_power_std_dev": [float(v) for v in ax_lhgr_std.tolist()],
            "relative_power": [float(v) for v in ax_rel.tolist()],
            "relative_std_dev": [float(v) for v in ax_rel_std.tolist()],
        }

    # 5. Core flux energy spectrum (M3-T12)
    if "core_flux_spectrum" in by_name and metadata.spectrum_structure is not None:
        core_vol = (
            (ur[0] - ll[0]) * (ur[1] - ll[1]) * (ur[2] - ll[2])
        )
        summary["flux_spectrum"] = extract_flux_spectrum(
            by_name["core_flux_spectrum"],
            metadata.spectrum_structure,
            source_rate_n_per_s=src_rate,
            source_rate_std_dev_n_per_s=src_rate_std,
            core_volume_cm3=core_vol,
            flux_unit=f_unit,
        )

    return summary
