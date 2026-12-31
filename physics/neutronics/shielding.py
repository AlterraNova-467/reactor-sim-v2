"""Coupled neutron-photon shielding transport, dose rates, and radial heatmap data (M3-T20).

Scope:
- Full radial shield geometry out to the external building comes from the M2-T07 radial
  layer stack (reflector, pressure vessel, thermal shield, biological shield, building
  structure) attached by physics/neutronics/model_builder.py; the outermost radial surface
  and the axial planes keep the vacuum outer boundary.
- Coupled neutron-photon transport: settings.photon_transport = True, using the photon
  cross sections already present in the verified nuclear data library.
- Dose-rate tallies in the annular cells immediately outside the reactor pressure vessel
  (outside_vessel), immediately outside the biological shield (outside_shield), and in the
  outermost radial layer at the external building boundary (external_building). Each
  location scores neutron flux, photon flux, neutron dose response and photon dose response
  with openmc.ParticleFilter plus openmc.EnergyFunctionFilter built from the cited
  flux-to-dose coefficients (ICRP-116 (2010) effective dose, AP geometry).
- Radial (r, z) cylindrical-mesh heatmap data (azimuthally integrated over the full 2*pi)
  of neutron flux, photon flux, neutron dose rate, photon dose rate and total dose rate,
  each with float64 1-sigma uncertainty, plus r and z bin edges for the M5 viewer.

Units (dimensionally exact):
  track-length tally [particle*cm/source] / volume [cm^3] * S [source/s]
      = flux [particles/(cm^2*s)]
  dose-response tally [pSv*cm/source] / volume [cm^3] * S [source/s]
      = flux-weighted dose [pSv/s]
  dose rate [Sv/h] = dose response [pSv/s] * 1e-12 [Sv/pSv] * 3600 [s/h]
  1 Sv/h = 1000 mSv/h; 1 mSv/h = 100 mrem/h.
  S = P_th / (kappa_fission_eV_per_source * 1.602176634e-19 J/eV)  (M3-T11 normalization).

Uncertainty propagation (float64, 1-sigma, independent-factor first order):
  X = A * S with A = tally / volume, so sigma_X = sqrt((sigma_A * S)^2 + (A * sigma_S)^2).
  total = neutron + photon, sigma_total = sqrt(sigma_n^2 + sigma_p^2).
"""

from __future__ import annotations

import copy
import itertools
import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import jsonschema
import numpy as np
import openmc

from physics.geometry.radial import RadialLayerRole, RadialLayerStack
from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.library import DEFAULT_MANIFEST_PATH, select_nuclear_data_library
from physics.neutronics.library_sensitivity import verify_two_libraries
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.neutronics.tallies import EV_TO_JOULES
from physics.worker.job_folder import JobFolder, sha256_file
from physics.worker.queue import QueuedRunSpec, SerialJobQueue, WorkerCancelSignal

REPO_ROOT = Path(__file__).resolve().parents[2]
FLUX_TO_DOSE_PATH = REPO_ROOT / "data" / "shielding" / "flux_to_dose_coefficients.json"
SHIELDING_DOSE_SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "shielding_dose_result.schema.json"
RESULT_FILENAME = "shielding_dose_result.json"
HEATMAP_FILENAME = "shielding_heatmap_data.json"
LAYOUT_FILENAME = "shielding_tally_layout.json"

PSV_TO_SV = 1.0e-12
SECONDS_PER_HOUR = 3600.0
MSV_PER_SV = 1000.0
MREM_PER_MSV = 100.0

PRIMARY_DATA_SOURCE = "icrp116"
FALLBACK_DATA_SOURCE = "icrp74"
DOSE_GEOMETRY = "AP"
PARTICLES: tuple[str, str] = ("neutron", "photon")

LOCATION_OUTSIDE_VESSEL = "outside_vessel"
LOCATION_OUTSIDE_SHIELD = "outside_shield"
LOCATION_EXTERNAL_BUILDING = "external_building"
DOSE_LOCATIONS: tuple[str, str, str] = (
    LOCATION_OUTSIDE_VESSEL,
    LOCATION_OUTSIDE_SHIELD,
    LOCATION_EXTERNAL_BUILDING,
)

# Exact M5-T21 readout label. The outermost cylindrical layer is a building-boundary
# approximation. It is not dose at the drywell, torus, or containment shell.
DOSE_READOUT_LABEL = "cylindrical approximation at the building boundary, operating source"
SOURCE_STATE_OPERATING = "operating"
SOURCE_MODEL_OPERATING_FISSION = "operating_fission"
_NON_OPERATING_SOURCE_TOKENS = frozenset(
    {
        "shutdown",
        "accident",
        "decay",
        "decay_heat",
        "spent_fuel",
        "post_shutdown",
    }
)
_SOURCE_REQUEST_KEYS = (
    "shielding_source",
    "dose_source",
    "source_state",
    "source_model",
    "radiation_source",
)

NORM_TALLY_NAME = "shielding_core_power_norm"
HEATMAP_TALLY_PREFIX = "shielding_heatmap"


class ShieldingError(ValueError):
    """Structured shielding input or geometry error."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


def _f64(value: Any) -> float:
    return float(np.float64(value))


# --------------------------------------------------------------------------------------
# Flux-to-dose coefficients
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class FluxToDoseCoefficients:
    """Cited fluence-to-effective-dose conversion coefficients for neutrons and photons."""

    data_source: str
    geometry: str
    dose_quantity: str
    record_path: Path
    record_sha256: str
    source_citation: str
    source_page_or_table: str
    energy_eV: dict[str, np.ndarray]
    coefficient_pSv_cm2: dict[str, np.ndarray]
    openmc_version: str
    matches_openmc_exactly: bool
    fallback_used: bool

    def provenance(self) -> dict[str, Any]:
        return {
            "data_source": self.data_source,
            "publication": (
                "ICRP Publication 116 (2010)" if self.data_source == "icrp116" else "ICRP Publication 74 (1996)"
            ),
            "geometry": self.geometry,
            "dose_quantity": self.dose_quantity,
            "record_path": str(self.record_path),
            "record_sha256": self.record_sha256,
            "source_citation": self.source_citation,
            "source_page_or_table": self.source_page_or_table,
            "coefficient_unit": "pSv*cm^2",
            "energy_unit": "eV",
            "openmc_version": self.openmc_version,
            "openmc_function": "openmc.data.dose_coefficients",
            "matches_openmc_exactly": self.matches_openmc_exactly,
            "fallback_used": self.fallback_used,
            "interpolation": "linear-linear (openmc.EnergyFunctionFilter)",
            "point_counts": {p: int(self.energy_eV[p].size) for p in PARTICLES},
        }


def _openmc_dose_coefficients(particle: str, data_source: str) -> tuple[np.ndarray, np.ndarray]:
    energy, coeff = openmc.data.dose_coefficients(
        particle, geometry=DOSE_GEOMETRY, data_source=data_source, dose_quantity="effective"
    )
    return np.asarray(energy, dtype=np.float64), np.asarray(coeff, dtype=np.float64)


def load_flux_to_dose_coefficients(path: Path = FLUX_TO_DOSE_PATH) -> FluxToDoseCoefficients:
    """Load the shipped coefficient record and verify it against OpenMC 0.16.0 exactly.

    ICRP-116 AP is the primary source. ICRP-74 AP is used only when OpenMC does not
    provide ICRP-116 data; in that case the record must carry data_source icrp74.
    """
    path = Path(path)
    if not path.is_file():
        raise ShieldingError("flux_to_dose_record_missing", f"Flux-to-dose record not found: {path}")
    record = json.loads(path.read_text(encoding="utf-8"))

    fallback_used = False
    try:
        _openmc_dose_coefficients("neutron", PRIMARY_DATA_SOURCE)
        expected_source = PRIMARY_DATA_SOURCE
    except (ValueError, OSError):
        expected_source = FALLBACK_DATA_SOURCE
        fallback_used = True

    if record.get("data_source") != expected_source:
        raise ShieldingError(
            "flux_to_dose_source_mismatch",
            f"Record data_source {record.get('data_source')!r} does not match expected {expected_source!r}",
        )
    if record.get("geometry") != DOSE_GEOMETRY:
        raise ShieldingError("flux_to_dose_geometry_mismatch", "Record geometry must be AP")

    energies: dict[str, np.ndarray] = {}
    coeffs: dict[str, np.ndarray] = {}
    exact = True
    for particle in PARTICLES:
        block = record[particle]
        e = np.asarray(block["energy_eV"], dtype=np.float64)
        c = np.asarray(block["coefficient_pSv_cm2"], dtype=np.float64)
        if e.size != c.size or e.size < 2 or int(block["point_count"]) != int(e.size):
            raise ShieldingError("flux_to_dose_record_invalid", f"Inconsistent {particle} grid in {path}")
        ref_e, ref_c = _openmc_dose_coefficients(particle, expected_source)
        if not (np.array_equal(e, ref_e) and np.array_equal(c, ref_c)):
            exact = False
        energies[particle] = e
        coeffs[particle] = c
    if not exact:
        raise ShieldingError(
            "flux_to_dose_record_mismatch",
            f"Record values differ from openmc.data.dose_coefficients ({expected_source}, AP)",
        )
    return FluxToDoseCoefficients(
        data_source=expected_source,
        geometry=DOSE_GEOMETRY,
        dose_quantity="effective",
        record_path=path.resolve(),
        record_sha256=sha256_file(path),
        source_citation=str(record["source_citation"]),
        source_page_or_table=str(record["source_page_or_table"]),
        energy_eV=energies,
        coefficient_pSv_cm2=coeffs,
        openmc_version=str(openmc.__version__),
        matches_openmc_exactly=exact,
        fallback_used=fallback_used,
    )


# --------------------------------------------------------------------------------------
# Unit conversion and uncertainty propagation
# --------------------------------------------------------------------------------------


def dose_rate_sv_per_h(flux_weighted_dose_pSv_per_s: Any) -> np.ndarray:
    """Convert a flux-weighted dose response in pSv/s to Sv/h (exact float64)."""
    x = np.asarray(flux_weighted_dose_pSv_per_s, dtype=np.float64)
    return x * np.float64(PSV_TO_SV) * np.float64(SECONDS_PER_HOUR)


def sv_per_h_to_msv_per_h(value_sv_per_h: Any) -> np.ndarray:
    return np.asarray(value_sv_per_h, dtype=np.float64) * np.float64(MSV_PER_SV)


def msv_per_h_to_mrem_per_h(value_msv_per_h: Any) -> np.ndarray:
    return np.asarray(value_msv_per_h, dtype=np.float64) * np.float64(MREM_PER_MSV)


def scale_with_source_rate(
    tally_per_source: Any,
    tally_std_per_source: Any,
    volume_cm3: Any,
    source_rate_per_s: float,
    source_rate_std_per_s: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Return (X, sigma_X) for X = tally / volume * S, propagated to 1-sigma float64."""
    t = np.asarray(tally_per_source, dtype=np.float64)
    st = np.asarray(tally_std_per_source, dtype=np.float64)
    v = np.asarray(volume_cm3, dtype=np.float64)
    if np.any(v <= 0.0):
        raise ShieldingError("non_positive_volume", "Tally normalization volume must be > 0 cm^3")
    a = t / v
    sa = st / v
    s = np.float64(source_rate_per_s)
    ss = np.float64(source_rate_std_per_s)
    x = a * s
    sx = np.sqrt((sa * s) ** 2 + (a * ss) ** 2, dtype=np.float64)
    return x.astype(np.float64), sx.astype(np.float64)


def combine_neutron_photon(
    neutron: Any, neutron_std: Any, photon: Any, photon_std: Any
) -> tuple[np.ndarray, np.ndarray]:
    """Total = neutron + photon with quadrature 1-sigma uncertainty."""
    n = np.asarray(neutron, dtype=np.float64)
    sn = np.asarray(neutron_std, dtype=np.float64)
    p = np.asarray(photon, dtype=np.float64)
    sp = np.asarray(photon_std, dtype=np.float64)
    return (n + p).astype(np.float64), np.sqrt(sn**2 + sp**2, dtype=np.float64).astype(np.float64)


def dose_rate_units(value_sv_per_h: float, std_sv_per_h: float) -> dict[str, float]:
    v = _f64(value_sv_per_h)
    s = _f64(std_sv_per_h)
    msv = _f64(sv_per_h_to_msv_per_h(v))
    smsv = _f64(sv_per_h_to_msv_per_h(s))
    return {
        "Sv_per_h": v,
        "std_dev_Sv_per_h": s,
        "mSv_per_h": msv,
        "std_dev_mSv_per_h": smsv,
        "mrem_per_h": _f64(msv_per_h_to_mrem_per_h(msv)),
        "std_dev_mrem_per_h": _f64(msv_per_h_to_mrem_per_h(smsv)),
    }


# --------------------------------------------------------------------------------------
# Radial shielding geometry inspection and tally layout
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class RadialCellInfo:
    cell_id: int
    name: str
    role: str
    layer_id: str
    inner_radius_cm: float
    outer_radius_cm: float
    z_bottom_cm: float
    z_top_cm: float
    outer_boundary_type: str
    material: str

    @property
    def volume_cm3(self) -> float:
        return float(
            math.pi
            * (self.outer_radius_cm**2 - self.inner_radius_cm**2)
            * (self.z_top_cm - self.z_bottom_cm)
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "cell_id": int(self.cell_id),
            "cell_name": self.name,
            "role": self.role,
            "layer_id": self.layer_id,
            "inner_radius_cm": _f64(self.inner_radius_cm),
            "outer_radius_cm": _f64(self.outer_radius_cm),
            "z_bottom_cm": _f64(self.z_bottom_cm),
            "z_top_cm": _f64(self.z_top_cm),
            "volume_cm3": _f64(self.volume_cm3),
            "material": self.material,
        }


def require_operating_fission_source(design_snapshot: dict[str, Any]) -> dict[str, str]:
    """Accept only the operating fission source. Shutdown and accident sources fail closed."""
    requested: list[tuple[str, str]] = []
    for key in _SOURCE_REQUEST_KEYS:
        if key not in design_snapshot:
            continue
        raw = design_snapshot[key]
        if isinstance(raw, dict):
            for nested_key in ("state", "model", "kind", "source"):
                if nested_key in raw:
                    requested.append((f"{key}.{nested_key}", str(raw[nested_key])))
        else:
            requested.append((key, str(raw)))
    for key, value in requested:
        token = value.strip().lower().replace("-", "_").replace(" ", "_")
        if token in _NON_OPERATING_SOURCE_TOKENS or token not in {
            SOURCE_STATE_OPERATING,
            SOURCE_MODEL_OPERATING_FISSION,
            "operating_source",
            "fission",
        }:
            raise ShieldingError(
                "non_operating_source_rejected",
                "Shielding dose uses the operating fission source only; "
                f"{key}={value!r} is not an operating source",
                {"field": key, "value": value, "allowed_source_state": SOURCE_STATE_OPERATING},
            )
    return {
        "source_state": SOURCE_STATE_OPERATING,
        "source_model": SOURCE_MODEL_OPERATING_FISSION,
        "dose_readout_label": DOSE_READOUT_LABEL,
    }


def _radial_stack_from_design(design_snapshot: dict[str, Any]) -> RadialLayerStack:
    from physics.geometry.radial.resolve import RadialStackResolveError, resolve_radial_stack

    try:
        stack = resolve_radial_stack(design_snapshot)
    except RadialStackResolveError as exc:
        raise ShieldingError(exc.code, exc.message, exc.details) from exc
    if stack is None or not stack.layers:
        raise ShieldingError(
            "radial_stack_missing",
            "Shielding dose run requires design radial layers out to the external building (M2-T07)",
        )
    return stack


def inspect_radial_cells(geometry_xml: Path, materials_xml: Path) -> list[RadialCellInfo]:
    """Return root-level annular radial layer cells from an exported geometry.xml, ordered by radius."""
    mats = openmc.Materials.from_xml(str(materials_xml))
    geom = openmc.Geometry.from_xml(str(geometry_xml), materials=mats)
    out: list[RadialCellInfo] = []
    for cell in geom.root_universe.cells.values():
        name = str(cell.name or "")
        if name.startswith("radial_gap_before_"):
            role = "gap"
            layer_id = name[len("radial_gap_before_") :]
        elif name.startswith("radial_"):
            role = ""
            layer_id = ""
        else:
            continue
        if cell.region is None:
            continue
        surfaces = cell.region.get_surfaces()
        cyl = sorted((s for s in surfaces.values() if isinstance(s, openmc.ZCylinder)), key=lambda s: float(s.r))
        zp = sorted((s for s in surfaces.values() if isinstance(s, openmc.ZPlane)), key=lambda s: float(s.z0))
        if len(cyl) != 2 or len(zp) != 2:
            continue
        if not role:
            for r in RadialLayerRole:
                prefix = f"radial_{r.value}_"
                if name.startswith(prefix):
                    role = r.value
                    layer_id = name[len(prefix) :]
                    break
            if not role:
                continue
        fill = cell.fill
        material = (
            "void" if fill is None else str(getattr(fill, "name", "") or f"material_{getattr(fill, 'id', '')}")
        )
        out.append(
            RadialCellInfo(
                cell_id=int(cell.id),
                name=name,
                role=role,
                layer_id=layer_id,
                inner_radius_cm=float(cyl[0].r),
                outer_radius_cm=float(cyl[1].r),
                z_bottom_cm=float(zp[0].z0),
                z_top_cm=float(zp[1].z0),
                outer_boundary_type=str(cyl[1].boundary_type),
                material=material,
            )
        )
    out.sort(key=lambda c: c.inner_radius_cm)
    return out


def resolve_dose_locations(radial_cells: list[RadialCellInfo]) -> dict[str, RadialCellInfo]:
    """Map dose locations to annular cells: outside vessel, outside biological shield, external building."""
    if not radial_cells:
        raise ShieldingError("radial_layers_missing", "No radial layer cells found in geometry")
    roles = [c.role for c in radial_cells]
    if RadialLayerRole.PRESSURE_VESSEL.value not in roles:
        raise ShieldingError("pressure_vessel_missing", "Radial stack has no pressure_vessel layer", {"roles": roles})
    if RadialLayerRole.BIOLOGICAL_SHIELD.value not in roles:
        raise ShieldingError(
            "biological_shield_missing", "Radial stack has no biological_shield layer", {"roles": roles}
        )
    vessel_idx = max(i for i, r in enumerate(roles) if r == RadialLayerRole.PRESSURE_VESSEL.value)
    shield_idx = max(i for i, r in enumerate(roles) if r == RadialLayerRole.BIOLOGICAL_SHIELD.value)
    if vessel_idx + 1 >= len(radial_cells):
        raise ShieldingError("outside_vessel_region_missing", "No radial cell exists outside the pressure vessel")
    if shield_idx + 1 >= len(radial_cells):
        raise ShieldingError(
            "outside_shield_region_missing",
            "No radial cell exists outside the biological shield; add the external building layer",
        )
    outermost = radial_cells[-1]
    if outermost.outer_boundary_type != "vacuum":
        raise ShieldingError(
            "outer_boundary_not_vacuum",
            f"Outermost radial surface boundary is {outermost.outer_boundary_type!r}, expected vacuum",
        )
    return {
        LOCATION_OUTSIDE_VESSEL: radial_cells[vessel_idx + 1],
        LOCATION_OUTSIDE_SHIELD: radial_cells[shield_idx + 1],
        LOCATION_EXTERNAL_BUILDING: outermost,
    }


@dataclass(frozen=True)
class ShieldingTallyConfig:
    """Configuration of the M3-T20 shielding dose tallies and heatmap mesh."""

    thermal_power_W: float
    heatmap_radial_bins_per_layer: int = 4
    heatmap_core_radial_bins: int = 6
    heatmap_axial_bins: int = 10
    flux_to_dose_path: Path = FLUX_TO_DOSE_PATH

    def validate(self) -> None:
        p = float(self.thermal_power_W)
        if not math.isfinite(p) or p <= 0.0:
            raise ShieldingError("invalid_thermal_power", f"thermal_power_W must be finite and > 0, got {p}")
        for name in ("heatmap_radial_bins_per_layer", "heatmap_core_radial_bins", "heatmap_axial_bins"):
            if int(getattr(self, name)) < 1:
                raise ShieldingError("invalid_heatmap_bins", f"{name} must be >= 1")


def heatmap_radial_edges_cm(stack: RadialLayerStack, core_bins: int, bins_per_layer: int) -> list[float]:
    """Radial bin edges from core center through every M2-T07 layer boundary to the external building."""
    anchors = stack.tally_radial_bins_cm()
    edges: list[float] = [float(x) for x in np.linspace(0.0, anchors[1], int(core_bins) + 1)]
    for a, b in itertools.pairwise(anchors[1:]):
        seg = np.linspace(a, b, int(bins_per_layer) + 1)
        edges.extend(float(x) for x in seg[1:])
    return edges


def _tally_names(location: str) -> dict[str, str]:
    return {
        "neutron_flux": f"shielding_{location}_neutron_flux",
        "photon_flux": f"shielding_{location}_photon_flux",
        "neutron_dose": f"shielding_{location}_neutron_dose",
        "photon_dose": f"shielding_{location}_photon_dose",
    }


def apply_shielding_tallies(
    xml_dir: Path,
    design_snapshot: dict[str, Any],
    config: ShieldingTallyConfig,
) -> dict[str, Any]:
    """Enable photon transport and append shielding dose and heatmap tallies to exported XML."""
    config.validate()
    require_operating_fission_source(design_snapshot)
    xml_dir = Path(xml_dir)
    coeffs = load_flux_to_dose_coefficients(config.flux_to_dose_path)
    stack = _radial_stack_from_design(design_snapshot)

    settings_path = xml_dir / "settings.xml"
    settings = openmc.Settings.from_xml(str(settings_path))
    settings.photon_transport = True
    settings.export_to_xml(str(settings_path))

    mats = openmc.Materials.from_xml(str(xml_dir / "materials.xml"))
    geom = openmc.Geometry.from_xml(str(xml_dir / "geometry.xml"), materials=mats)
    cells_by_id = geom.root_universe.cells
    radial_cells = inspect_radial_cells(xml_dir / "geometry.xml", xml_dir / "materials.xml")
    locations = resolve_dose_locations(radial_cells)

    tallies_path = xml_dir / "tallies.xml"
    tallies = (
        openmc.Tallies.from_xml(str(tallies_path)) if tallies_path.is_file() else openmc.Tallies()
    )

    norm = openmc.Tally(name=NORM_TALLY_NAME)
    norm.scores = ["kappa-fission"]
    tallies.append(norm)

    layout: dict[str, Any] = {
        "locations": {},
        "radial_cells": [c.to_dict() for c in radial_cells],
        "thermal_power_W": float(config.thermal_power_W),
    }
    for location, info in locations.items():
        names = _tally_names(location)
        cell = cells_by_id[info.cell_id]
        cf = openmc.CellFilter([cell])
        for particle in PARTICLES:
            pf = openmc.ParticleFilter([particle])
            t_flux = openmc.Tally(name=names[f"{particle}_flux"])
            t_flux.filters = [cf, pf]
            t_flux.scores = ["flux"]
            tallies.append(t_flux)
            t_dose = openmc.Tally(name=names[f"{particle}_dose"])
            t_dose.filters = [
                cf,
                pf,
                openmc.EnergyFunctionFilter(coeffs.energy_eV[particle], coeffs.coefficient_pSv_cm2[particle]),
            ]
            t_dose.scores = ["flux"]
            tallies.append(t_dose)
        layout["locations"][location] = {**info.to_dict(), "tally_names": names}

    r_edges = heatmap_radial_edges_cm(stack, config.heatmap_core_radial_bins, config.heatmap_radial_bins_per_layer)
    outer_r = radial_cells[-1].outer_radius_cm
    if abs(r_edges[-1] - outer_r) > 1e-6 * max(1.0, outer_r):
        raise ShieldingError(
            "heatmap_radial_extent_mismatch",
            f"Radial stack outer radius {r_edges[-1]} cm differs from geometry outer radius {outer_r} cm",
        )
    z_bottom = radial_cells[-1].z_bottom_cm
    z_top = radial_cells[-1].z_top_cm
    z_edges = [float(x) for x in np.linspace(z_bottom, z_top, int(config.heatmap_axial_bins) + 1)]
    mesh = openmc.CylindricalMesh(
        r_grid=r_edges, z_grid=z_edges, phi_grid=[0.0, 2.0 * math.pi], name="shielding_rz_mesh"
    )
    mf = openmc.MeshFilter(mesh)
    heatmap_names: dict[str, str] = {}
    for particle in PARTICLES:
        pf = openmc.ParticleFilter([particle])
        for kind in ("flux", "dose"):
            t = openmc.Tally(name=f"{HEATMAP_TALLY_PREFIX}_{particle}_{kind}")
            filters: list[Any] = [mf, pf]
            if kind == "dose":
                filters.append(
                    openmc.EnergyFunctionFilter(coeffs.energy_eV[particle], coeffs.coefficient_pSv_cm2[particle])
                )
            t.filters = filters
            t.scores = ["flux"]
            tallies.append(t)
            heatmap_names[f"{particle}_{kind}"] = str(t.name)
    tallies.export_to_xml(str(tallies_path))

    layout["heatmap"] = {
        "mesh": "CylindricalMesh",
        "r_edges_cm": r_edges,
        "z_edges_cm": z_edges,
        "phi_bins": 1,
        "tally_names": heatmap_names,
    }
    layout["flux_to_dose_provenance"] = coeffs.provenance()
    (xml_dir / LAYOUT_FILENAME).write_text(json.dumps(layout, indent=2) + "\n", encoding="utf-8")
    return layout


# --------------------------------------------------------------------------------------
# Statepoint extraction
# --------------------------------------------------------------------------------------


def _tally_scalar(tally: openmc.Tally) -> tuple[float, float]:
    return _f64(np.ravel(tally.mean)[0]), _f64(np.ravel(tally.std_dev)[0])


def _mesh_rz_arrays(tally: openmc.Tally, n_r: int, n_z: int) -> tuple[np.ndarray, np.ndarray]:
    """Reshape a CylindricalMesh tally (one phi bin) to arrays indexed [z_index][r_index]."""
    mean = np.asarray(tally.mean, dtype=np.float64).reshape(-1)
    std = np.asarray(tally.std_dev, dtype=np.float64).reshape(-1)
    if mean.size != n_r * n_z:
        raise ShieldingError(
            "heatmap_bin_count_mismatch", f"Heatmap tally has {mean.size} bins, expected {n_r * n_z}"
        )
    # OpenMC orders mesh bins with the first dimension (r) varying fastest, then phi, then z.
    return mean.reshape(n_z, n_r), std.reshape(n_z, n_r)


def cylindrical_bin_volumes_cm3(r_edges: list[float], z_edges: list[float]) -> np.ndarray:
    r = np.asarray(r_edges, dtype=np.float64)
    z = np.asarray(z_edges, dtype=np.float64)
    ring = math.pi * (r[1:] ** 2 - r[:-1] ** 2)
    dz = z[1:] - z[:-1]
    return np.outer(dz, ring).astype(np.float64)


def _list2d(a: np.ndarray) -> list[list[float]]:
    return [[_f64(x) for x in row] for row in np.asarray(a, dtype=np.float64)]


def extract_shielding_results(
    statepoint_path: Path,
    layout: dict[str, Any],
    thermal_power_W: float,
) -> dict[str, Any]:
    """Compute normalized dose rates and heatmap arrays from a coupled statepoint."""
    with openmc.StatePoint(str(statepoint_path)) as sp:
        by_name = {str(t.name): t for t in sp.tallies.values()}
        particles_in_tallies = sorted(
            {
                str(p)
                for t in sp.tallies.values()
                for f in t.filters
                if isinstance(f, openmc.ParticleFilter)
                for p in f.bins
            }
        )
        kf, kf_std = _tally_scalar(by_name[NORM_TALLY_NAME])
        if kf <= 0.0:
            raise ShieldingError("kappa_fission_non_positive", f"core kappa-fission is {kf}")
        source_rate = float(thermal_power_W) / (kf * EV_TO_JOULES)
        source_rate_std = source_rate * (kf_std / kf)

        locations: dict[str, Any] = {}
        for location, info in layout["locations"].items():
            vol = float(info["volume_cm3"])
            names = info["tally_names"]
            rec: dict[str, Any] = {
                "location": location,
                "cell_id": info["cell_id"],
                "cell_name": info["cell_name"],
                "role": info["role"],
                "layer_id": info["layer_id"],
                "inner_radius_cm": info["inner_radius_cm"],
                "outer_radius_cm": info["outer_radius_cm"],
                "volume_cm3": vol,
                "estimator": "cell track-length flux, volume-averaged over the annular cell",
            }
            dose_vals: dict[str, tuple[float, float]] = {}
            for particle in PARTICLES:
                fm, fs = _tally_scalar(by_name[names[f"{particle}_flux"]])
                flux, flux_std = scale_with_source_rate(fm, fs, vol, source_rate, source_rate_std)
                dm, ds = _tally_scalar(by_name[names[f"{particle}_dose"]])
                resp, resp_std = scale_with_source_rate(dm, ds, vol, source_rate, source_rate_std)
                dr = dose_rate_sv_per_h(resp)
                dr_std = dose_rate_sv_per_h(resp_std)
                rec[f"{particle}_flux"] = {
                    "value": _f64(flux),
                    "std_dev": _f64(flux_std),
                    "unit": "particles/(cm^2*s)",
                }
                rec[f"{particle}_dose_rate"] = dose_rate_units(_f64(dr), _f64(dr_std))
                dose_vals[particle] = (_f64(dr), _f64(dr_std))
            tot, tot_std = combine_neutron_photon(
                dose_vals["neutron"][0],
                dose_vals["neutron"][1],
                dose_vals["photon"][0],
                dose_vals["photon"][1],
            )
            rec["total_dose_rate"] = dose_rate_units(_f64(tot), _f64(tot_std))
            if location == LOCATION_EXTERNAL_BUILDING:
                rec["dose_readout_label"] = DOSE_READOUT_LABEL
                rec["source_state"] = SOURCE_STATE_OPERATING
                rec["source_model"] = SOURCE_MODEL_OPERATING_FISSION
            locations[location] = rec

        hm = layout["heatmap"]
        r_edges = [float(x) for x in hm["r_edges_cm"]]
        z_edges = [float(x) for x in hm["z_edges_cm"]]
        n_r = len(r_edges) - 1
        n_z = len(z_edges) - 1
        vols = cylindrical_bin_volumes_cm3(r_edges, z_edges)
        arrays: dict[str, np.ndarray] = {}
        for particle in PARTICLES:
            for kind in ("flux", "dose"):
                m, s = _mesh_rz_arrays(by_name[hm["tally_names"][f"{particle}_{kind}"]], n_r, n_z)
                x, sx = scale_with_source_rate(m, s, vols, source_rate, source_rate_std)
                if kind == "dose":
                    x = dose_rate_sv_per_h(x)
                    sx = dose_rate_sv_per_h(sx)
                arrays[f"{particle}_{kind}"] = x
                arrays[f"{particle}_{kind}_std"] = sx
        tot, tot_std = combine_neutron_photon(
            arrays["neutron_dose"], arrays["neutron_dose_std"], arrays["photon_dose"], arrays["photon_dose_std"]
        )

    heatmap = {
        "mesh": "CylindricalMesh",
        "coordinate_system": "cylindrical (r, z), azimuthally integrated over phi in [0, 2*pi]",
        "array_indexing": "array[z_index][r_index]",
        "shape": [n_z, n_r],
        "r_edges_cm": r_edges,
        "z_edges_cm": z_edges,
        "bin_volumes_cm3": _list2d(vols),
        "neutron_flux": {
            "unit": "particles/(cm^2*s)",
            "values": _list2d(arrays["neutron_flux"]),
            "std_dev": _list2d(arrays["neutron_flux_std"]),
        },
        "photon_flux": {
            "unit": "particles/(cm^2*s)",
            "values": _list2d(arrays["photon_flux"]),
            "std_dev": _list2d(arrays["photon_flux_std"]),
        },
        "neutron_dose_rate": {
            "unit": "Sv/h",
            "values": _list2d(arrays["neutron_dose"]),
            "std_dev": _list2d(arrays["neutron_dose_std"]),
        },
        "photon_dose_rate": {
            "unit": "Sv/h",
            "values": _list2d(arrays["photon_dose"]),
            "std_dev": _list2d(arrays["photon_dose_std"]),
        },
        "total_dose_rate": {"unit": "Sv/h", "values": _list2d(tot), "std_dev": _list2d(tot_std)},
        "radial_layer_boundaries_cm": [
            {
                "layer_id": c["layer_id"],
                "role": c["role"],
                "inner_radius_cm": c["inner_radius_cm"],
                "outer_radius_cm": c["outer_radius_cm"],
            }
            for c in layout["radial_cells"]
        ],
    }
    normalization = {
        "basis": "thermal_power_W",
        "energy_score": "kappa-fission",
        "formula": "S = P_th / (kappa_fission_eV_per_source * 1.602176634e-19 J/eV)",
        "ev_to_joules": EV_TO_JOULES,
        "thermal_power_W": float(thermal_power_W),
        "core_kappa_fission_eV_per_source": kf,
        "core_kappa_fission_std_dev_eV_per_source": kf_std,
        "source_rate_n_per_s": _f64(source_rate),
        "source_rate_std_dev_n_per_s": _f64(source_rate_std),
        "reuse": "M3-T11 power normalization",
        "source_state": SOURCE_STATE_OPERATING,
        "source_model": SOURCE_MODEL_OPERATING_FISSION,
    }
    return {
        "locations": locations,
        "heatmap": heatmap,
        "normalization": normalization,
        "particles_in_tallies": particles_in_tallies,
    }


def validate_shielding_dose_result_schema(payload: dict[str, Any]) -> None:
    schema = json.loads(SHIELDING_DOSE_SCHEMA_PATH.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator(schema).validate(payload)


def settings_photon_transport_enabled(settings_xml: Path) -> bool:
    root = ET.parse(str(settings_xml)).getroot()
    node = root.find("photon_transport")
    return node is not None and str(node.text).strip().lower() == "true"


# --------------------------------------------------------------------------------------
# Runner through SerialJobQueue
# --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ShieldingDoseResult:
    run_id: str
    payload: dict[str, Any]
    result_path: Path
    heatmap_path: Path | None = None
    queue_states: dict[str, str] = field(default_factory=dict)


def _nuclear_data_provenance(library_name: str | None, manifest_path: Path) -> dict[str, Any]:
    selection = select_nuclear_data_library(library_name=library_name, manifest_path=manifest_path)
    verified = verify_two_libraries(manifest_path)
    lib = verified.get(selection.name)
    if lib is None:
        raise ShieldingError("library_not_verified", f"Library {selection.name!r} is not a manifest library")
    prov = lib.provenance()
    prov["photon_cross_sections"] = "photon library files referenced by the verified cross_sections.xml"
    return prov


def run_shielding_dose(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    run_id: str,
    run_config: EigenvalueRunConfig,
    shielding_config: ShieldingTallyConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    cancel_check: Callable[[], bool] | None = None,
    skip_prerun_gate: bool = False,
) -> ShieldingDoseResult:
    """Run one coupled neutron-photon shielding calculation through SerialJobQueue."""
    shielding_config.validate()
    source_record = require_operating_fission_source(design_snapshot)
    _radial_stack_from_design(design_snapshot)
    jobs_root = Path(jobs_root)
    q = queue if queue is not None else SerialJobQueue(jobs_root)
    nd_prov = _nuclear_data_provenance(run_config.library_name, manifest_path)
    child_id = f"{run_id}__coupled_ngamma"
    parent_dir = jobs_root / run_id
    parent_dir.mkdir(parents=True, exist_ok=True)
    result_path = parent_dir / RESULT_FILENAME

    def canceled() -> bool:
        return bool(cancel_check is not None and cancel_check())

    base: dict[str, Any] = {
        "schema_version": "1.0.0",
        "run_id": run_id,
        "child_run_id": child_id,
        "ticket": "M3-T20",
        "transport_mode": "coupled_neutron_photon",
        "photon_transport": True,
        "nuclear_data_provenance": nd_prov,
        "dose_readout_label": source_record["dose_readout_label"],
        "source_state": source_record["source_state"],
        "source_model": source_record["source_model"],
    }

    def write(payload: dict[str, Any]) -> Path:
        result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return result_path

    if canceled():
        payload = {
            **base,
            "status": "failed",
            "canceled": True,
            "reason": "canceled_by_user",
            "stale_value_written": False,
        }
        return ShieldingDoseResult(run_id, payload, write(payload))

    q.enqueue_multi_run(
        run_id,
        "single",
        [
            QueuedRunSpec(
                run_id=child_id,
                design_snapshot=copy.deepcopy(design_snapshot),
                parent_job_id=run_id,
                label="coupled_neutron_photon_shielding",
                library_name=run_config.library_name,
            )
        ],
        metadata={"suite": "shielding_dose", "transport_mode": "coupled_neutron_photon"},
        skip_prerun_gate=skip_prerun_gate,
    )

    holder: dict[str, Any] = {}

    def _exec(folder: JobFolder, spec: QueuedRunSpec, _attempt: int) -> dict[str, Any]:
        if canceled():
            raise WorkerCancelSignal()

        def _transform(xml_dir: Path) -> None:
            holder["layout"] = apply_shielding_tallies(xml_dir, spec.design_snapshot, shielding_config)

        res = run_openmc_eigenvalue(
            spec.design_snapshot,
            jobs_root,
            spec.run_id,
            replace(run_config, photon_transport=True),
            manifest_path=manifest_path,
            materials_dir=materials_dir,
            existing_job_folder=folder,
            openmc_xml_dir_transform=_transform,
        )
        holder["result"] = res
        if res.status != "completed":
            raise RuntimeError(
                f"Coupled shielding run {spec.run_id!r} status={res.status}: {res.failure_reason}"
            )
        return json.loads((folder.root / "result_summary.json").read_text(encoding="utf-8"))

    records = q.run_all(_exec)
    states = {r.spec.run_id: str(r.state) for r in records}
    res = holder.get("result")
    if res is None or res.status != "completed" or "layout" not in holder:
        if (res is not None and res.status == "cancelled") or canceled():
            reason = "canceled_by_user"
        elif res is not None and res.failure_reason:
            reason = str(res.failure_reason)
        else:
            reason = "coupled_shielding_run_failed"
        payload = {
            **base,
            "status": "failed",
            "canceled": reason == "canceled_by_user",
            "reason": reason,
            "stale_value_written": False,
            "queue_states": states,
        }
        return ShieldingDoseResult(run_id, payload, write(payload), queue_states=states)

    child_dir = jobs_root / child_id
    xml_dir = child_dir / "openmc_xml"
    layout = holder["layout"]
    extracted = extract_shielding_results(
        Path(res.statepoint_path), layout, shielding_config.thermal_power_W
    )
    child_summary = json.loads((child_dir / "result_summary.json").read_text(encoding="utf-8"))
    child_summary["nuclear_data_provenance"] = nd_prov
    child_summary["transport_mode"] = "coupled_neutron_photon"
    (child_dir / "result_summary.json").write_text(json.dumps(child_summary, indent=2) + "\n", encoding="utf-8")

    payload = {
        **base,
        "status": "completed",
        "photon_transport_in_settings_xml": settings_photon_transport_enabled(xml_dir / "settings.xml"),
        "statepoint_file": str(Path(res.statepoint_path).relative_to(child_dir)).replace("\\", "/"),
        "particles_in_tallies": extracted["particles_in_tallies"],
        "keff": {"mean": _f64(res.keff_mean), "std_dev": _f64(res.keff_std_dev)},
        "accuracy_tier": str(res.accuracy_tier),
        "verified": {"value": bool(res.verified), "reason": str(res.verified_reason)},
        "source_converged": bool(res.source_converged),
        "normalization": extracted["normalization"],
        "dose_rate_locations": extracted["locations"],
        "radial_geometry": layout["radial_cells"],
        "heatmap": extracted["heatmap"],
        "flux_to_dose_provenance": layout["flux_to_dose_provenance"],
        "unit_conversion": {
            "formula": (
                "dose_rate[Sv/h] = flux[particles/(cm^2*s)] * coefficient[pSv*cm^2] "
                "* 1e-12[Sv/pSv] * 3600[s/h]"
            ),
            "pSv_to_Sv": PSV_TO_SV,
            "seconds_per_hour": SECONDS_PER_HOUR,
            "mSv_per_Sv": MSV_PER_SV,
            "mrem_per_mSv": MREM_PER_MSV,
        },
        "uncertainty": (
            "float64 1-sigma; tally and source-rate uncertainties combined as independent factors; "
            "neutron and photon totals combined in quadrature"
        ),
        "queue_states": states,
    }
    validate_shielding_dose_result_schema(payload)
    heatmap_path = parent_dir / HEATMAP_FILENAME
    heatmap_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "run_id": run_id,
                "accuracy_tier": payload["accuracy_tier"],
                "flux_to_dose_provenance": payload["flux_to_dose_provenance"],
                "heatmap": payload["heatmap"],
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return ShieldingDoseResult(run_id, payload, write(payload), heatmap_path, states)

