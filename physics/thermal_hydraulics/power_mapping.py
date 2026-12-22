"""Power mapping from M3 neutronics tallies onto the 3D TH mesh (M4-T03).

Consumes the M3 tally summary (normalization, pin_cell_fission_power, peaking_and_hot_pin,
mesh_3d_flux_heating) and, for pin and block cores, the per-pin-instance axial Z-zone
fission power tally (pin_axial_fission_power) stored in the run statepoint. The M3
tally_summary.json keeps only the hot-pin axial profile, so the full per-pin axial field
is read from the statepoint written by the same run.

For every 3D TH cell the mapping reports:
- Q_iz [W]: cell power
- q'''_iz [W/m^3]: volumetric heat generation (fuel volume for pins; bed or channel volume
  for pebble beds and internally heated channels)
- q'_iz [kW/m]: linear heat generation rate
- q''_iz [W/m^2]: surface heat flux on the heated perimeter

Power conservation: sum(Q_iz) is compared with the core thermal power P_core from the
tally normalization. The mapped tally (pin instances, or mesh voxels for bed/channel
geometries) is also compared with P_core. A mismatch beyond the tally normalization
tolerance raises PowerConservationError.

Margin usability: usable_for_final_margins, verified, accuracy tier and entropy source
convergence are propagated from the M3 summary. A run that M3 marked not usable for final
margins stays usable_for_final_margins = False.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from physics.thermal_hydraulics.mesh import (
    BLOCK_CORE,
    MOLTEN_SALT_CHANNEL,
    PEBBLE_BED,
    PIN_LATTICE_HEXAGONAL,
    PIN_LATTICE_SQUARE,
    THMesh,
)

# Tally normalization tolerance. M3 checks that the sum of pin-instance powers equals the
# core thermal power within rel=1e-6 (physics/tests/test_peaking_and_hot_pin.py).
TALLY_NORMALIZATION_RELATIVE_TOLERANCE = 1.0e-6

_LATTICE_TOKEN_RE = re.compile(r"^l(\d+)\(([^)]+)\)")


class PowerMappingError(ValueError):
    """Raised when tally power cannot be mapped onto the TH mesh without assumptions."""


class PowerConservationError(PowerMappingError):
    """Raised when mapped power does not conserve total core power."""


@dataclass(frozen=True)
class PinAxialPower:
    """Per-pin-instance axial power field in watts with world coordinates."""

    cell_ids: tuple[int, ...]
    instances: tuple[int, ...]
    x_cm: np.ndarray
    y_cm: np.ndarray
    zone_power_W: np.ndarray  # shape (axial_zones, n_instances)
    zone_power_std_W: np.ndarray
    z_edges_cm: tuple[float, ...]
    source: str


@dataclass(frozen=True)
class MappedCellPower:
    channel_id: str
    radial_position: dict[str, Any]
    axial_zone: int
    Q_W: float
    Q_std_W: float
    q_triple_prime_W_m3: float | None
    q_prime_kW_m: float
    q_double_prime_W_m2: float | None


@dataclass(frozen=True)
class MappedPowerField:
    cells: tuple[MappedCellPower, ...]
    core_thermal_power_W: float
    mapped_power_sum_W: float
    conservation_relative_residual: float
    source_tally_power_W: float
    source_tally_relative_residual: float
    normalization_relative_tolerance: float
    power_source: str
    usable_for_final_margins: bool
    margin_usability_reason: str
    verified: bool | None
    accuracy_tier: str | None
    source_converged: bool | None
    tally_warnings: tuple[str, ...]
    hot_channel_id: str | None
    hot_pin_q_prime_kW_m: tuple[float, ...] | None
    hot_pin_q_prime_std_kW_m: tuple[float, ...] | None
    hot_pin_reference_match: dict[str, Any] | None

    def cell_lookup(self) -> dict[tuple[str, int], MappedCellPower]:
        return {(c.channel_id, c.axial_zone): c for c in self.cells}


def world_xy_from_path(path: str, cells: Mapping[int, Any], lattices: Mapping[int, Any]) -> tuple[float, float]:
    """World (x, y) in cm of an OpenMC cell instance path, including lattice offsets.

    Lattice element centres are obtained from Lattice.get_local_coordinates, which handles
    rectangular lattices and both hexagonal orientations.
    """
    x = 0.0
    y = 0.0
    leaf = None
    for tok in path.split("->"):
        if tok.startswith("c"):
            cell = cells.get(int(tok[1:]))
            if cell is None:
                continue
            leaf = cell
            if cell.translation is not None:
                x += float(cell.translation[0])
                y += float(cell.translation[1])
        elif tok.startswith("l"):
            m = _LATTICE_TOKEN_RE.match(tok)
            if m is None:
                raise PowerMappingError(f"Unparseable lattice token {tok!r} in path {path!r}")
            lat = lattices.get(int(m.group(1)))
            if lat is None:
                raise PowerMappingError(f"Lattice {m.group(1)} in path {path!r} not found")
            idx = [int(p.strip()) for p in m.group(2).split(",")]
            loc = lat.get_local_coordinates((0.0, 0.0, 0.0), idx)
            x -= float(loc[0])
            y -= float(loc[1])
    if leaf is not None and leaf.region is not None:
        bb = leaf.bounding_box
        lx, ux = float(bb.lower_left[0]), float(bb.upper_right[0])
        ly, uy = float(bb.lower_left[1]), float(bb.upper_right[1])
        if all(math.isfinite(v) for v in (lx, ux)):
            x += 0.5 * (lx + ux)
        if all(math.isfinite(v) for v in (ly, uy)):
            y += 0.5 * (ly + uy)
    return x, y


def load_pin_axial_power_from_statepoint(
    statepoint_path: str | Path,
    tally_summary: Mapping[str, Any],
) -> PinAxialPower:
    """Read pin_axial_fission_power from a run statepoint and normalize it to watts."""
    import openmc

    norm = tally_summary.get("normalization")
    if not isinstance(norm, Mapping) or norm.get("basis") != "thermal_power_W":
        raise PowerMappingError(
            "tally_summary normalization basis must be thermal_power_W to map power in watts."
        )
    scale = float(norm["power_scale_W_per_eV"])
    scale_std = float(norm.get("power_scale_std_dev_W_per_eV", 0.0))
    sp_path = Path(statepoint_path)
    geom_dir = sp_path.parent
    with openmc.StatePoint(str(sp_path)) as sp:
        try:
            t_axial = sp.get_tally(name="pin_axial_fission_power")
            t_cell = sp.get_tally(name="cell_fission_power")
        except (KeyError, ValueError) as exc:
            raise PowerMappingError(
                f"Statepoint {sp_path} does not contain the pin_axial_fission_power and "
                "cell_fission_power tallies."
            ) from exc
        kf = np.asarray(t_axial.mean[:, 0, 0], dtype=np.float64)
        kf_std = np.asarray(t_axial.std_dev[:, 0, 0], dtype=np.float64)
        cif = t_cell.find_filter(openmc.CellInstanceFilter)
        pairs = [(int(r[0]), int(r[1])) for r in cif.bins]
        mesh = t_axial.find_filter(openmc.MeshFilter).mesh
        z_edges = np.linspace(float(mesh.lower_left[2]), float(mesh.upper_right[2]), int(mesh.dimension[2]) + 1)
    n = len(pairs)
    nz = int(z_edges.size - 1)
    if kf.size != nz * n:
        raise PowerMappingError(
            f"pin_axial_fission_power has {kf.size} bins, expected {nz} x {n}."
        )
    p = (kf * scale).reshape((nz, n))
    p_std = np.sqrt((kf_std * scale) ** 2 + (kf * scale_std) ** 2, dtype=np.float64).reshape((nz, n))

    mats = openmc.Materials.from_xml(str(geom_dir / "materials.xml"))
    geom = openmc.Geometry.from_xml(path=str(geom_dir / "geometry.xml"), materials=mats)
    geom.determine_paths()
    cells = geom.get_all_cells()
    lats = geom.get_all_lattices()
    xs = np.empty(n, dtype=np.float64)
    ys = np.empty(n, dtype=np.float64)
    for k, (cid, inst) in enumerate(pairs):
        cell = cells.get(cid)
        if cell is None or inst >= len(cell.paths):
            raise PowerMappingError(f"Cannot resolve path for fuel instance cell {cid} instance {inst}.")
        xs[k], ys[k] = world_xy_from_path(cell.paths[inst], cells, lats)
    return PinAxialPower(
        cell_ids=tuple(c for c, _ in pairs),
        instances=tuple(i for _, i in pairs),
        x_cm=xs,
        y_cm=ys,
        zone_power_W=p,
        zone_power_std_W=p_std,
        z_edges_cm=tuple(float(v) for v in z_edges.tolist()),
        source="statepoint_pin_axial_fission_power",
    )


def _core_power(tally_summary: Mapping[str, Any]) -> float:
    norm = tally_summary.get("normalization")
    if not isinstance(norm, Mapping) or norm.get("basis") != "thermal_power_W":
        raise PowerMappingError(
            "tally_summary normalization basis must be thermal_power_W; power mapping in watts "
            "requires a declared core thermal power."
        )
    p = float(norm["thermal_power_W"])
    if not math.isfinite(p) or p <= 0.0:
        raise PowerMappingError(f"normalization.thermal_power_W must be positive, got {p}")
    return p


def margin_status(
    tally_summary: Mapping[str, Any],
    peaking_summary: Mapping[str, Any] | None = None,
    result_summary: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Propagate margin usability, verification, tier and entropy status from M3 outputs."""
    peaking = peaking_summary
    if peaking is None and isinstance(tally_summary.get("peaking_and_hot_pin"), Mapping):
        peaking = tally_summary["peaking_and_hot_pin"]
    verified: bool | None = None
    if "verified" in tally_summary:
        v = tally_summary["verified"]
        verified = bool(v["value"]) if isinstance(v, Mapping) else bool(v)
    source_converged: bool | None = None
    if result_summary is not None:
        rv = result_summary.get("verified")
        if isinstance(rv, Mapping) and "value" in rv:
            verified = bool(rv["value"]) if verified is None else (verified and bool(rv["value"]))
        se = result_summary.get("shannon_entropy")
        if isinstance(se, Mapping) and "source_converged" in se:
            source_converged = se["source_converged"]
    tier = tally_summary.get("accuracy_tier")
    flags: list[bool] = []
    reasons: list[str] = []
    if peaking is not None and "usable_for_final_margins" in peaking:
        flags.append(bool(peaking["usable_for_final_margins"]))
        reasons.append(str(peaking.get("margin_usability_reason", "")))
    if verified is not None:
        flags.append(verified)
        if not verified:
            reasons.append("NOT USABLE FOR FINAL MARGINS: run is Unverified.")
    if source_converged is not None:
        flags.append(source_converged is True)
        if source_converged is not True:
            reasons.append("NOT USABLE FOR FINAL MARGINS: Shannon entropy source is unconverged.")
    if not flags:
        usable = False
        reason = "NOT USABLE FOR FINAL MARGINS: M3 margin usability status is absent."
    else:
        usable = all(flags)
        reason = " ".join(r for r in reasons if r) if not usable else (
            reasons[0] if reasons and reasons[0] else "Run is usable for final margins."
        )
    warnings: list[str] = []
    for key in ("warnings", "tally_warnings"):
        w = tally_summary.get(key)
        if isinstance(w, list):
            warnings.extend(str(x) for x in w)
    if source_converged is False:
        warnings.append("unconverged_source")
    return {
        "usable_for_final_margins": usable,
        "margin_usability_reason": reason,
        "verified": verified,
        "accuracy_tier": str(tier) if tier is not None else None,
        "source_converged": source_converged,
        "tally_warnings": tuple(warnings),
    }


def _check_edges(mesh: THMesh, z_edges: Sequence[float]) -> None:
    a = np.asarray(mesh.axial_zone_edges_cm, dtype=np.float64)
    b = np.asarray(z_edges, dtype=np.float64)
    if a.shape != b.shape or not np.allclose(a, b, rtol=0.0, atol=1.0e-7):
        raise PowerMappingError(
            "TH mesh axial zone edges do not match the tally axial zone edges; build the mesh "
            "with axial_zone_edges_cm from the tally summary."
        )


def _relative_residual(value: float, reference: float) -> float:
    return abs(value - reference) / abs(reference)


def _check_conservation(label: str, value: float, p_core: float, tol: float) -> float:
    res = _relative_residual(value, p_core)
    if res > tol:
        raise PowerConservationError(
            f"Power conservation violated for {label}: {value:.9e} W vs core thermal power "
            f"{p_core:.9e} W, relative residual {res:.3e} exceeds tolerance {tol:.1e}."
        )
    return res


def _match_columns_to_instances(
    mesh: THMesh, pin: PinAxialPower
) -> dict[str, int]:
    cols = mesh.columns
    tol = 1.0e-4  # cm
    buckets: dict[tuple[int, int], list[int]] = {}
    for k in range(pin.x_cm.size):
        key = (round(pin.x_cm[k] / tol), round(pin.y_cm[k] / tol))
        buckets.setdefault(key, []).append(k)
    mapping: dict[str, int] = {}
    used: set[int] = set()
    for col in cols:
        key = (round(col.x_cm / tol), round(col.y_cm / tol))
        found = None
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for k in buckets.get((key[0] + dx, key[1] + dy), []):
                    if math.hypot(pin.x_cm[k] - col.x_cm, pin.y_cm[k] - col.y_cm) <= tol:
                        found = k
                        break
                if found is not None:
                    break
            if found is not None:
                break
        if found is None:
            raise PowerMappingError(
                f"TH channel {col.channel_id} at ({col.x_cm}, {col.y_cm}) cm has no matching "
                "pin-instance tally."
            )
        if found in used:
            raise PowerMappingError(f"Pin-instance tally {found} matched more than one TH channel.")
        used.add(found)
        mapping[col.channel_id] = found
    if len(used) != pin.x_cm.size:
        raise PowerMappingError(
            f"{pin.x_cm.size - len(used)} pin-instance tallies were not mapped to any TH channel "
            f"({len(cols)} TH channels, {pin.x_cm.size} tally instances)."
        )
    return mapping


def _hot_pin_reference(
    tally_summary: Mapping[str, Any], peaking_summary: Mapping[str, Any] | None
) -> Mapping[str, Any] | None:
    peaking = peaking_summary
    if peaking is None and isinstance(tally_summary.get("peaking_and_hot_pin"), Mapping):
        peaking = tally_summary["peaking_and_hot_pin"]
    if peaking is None:
        return None
    ref = peaking.get("hot_pin_axial_lhgr")
    return ref if isinstance(ref, Mapping) else None


def map_pin_power(
    mesh: THMesh,
    tally_summary: Mapping[str, Any],
    pin_axial: PinAxialPower,
    *,
    peaking_summary: Mapping[str, Any] | None = None,
    result_summary: Mapping[str, Any] | None = None,
    relative_tolerance: float = TALLY_NORMALIZATION_RELATIVE_TOLERANCE,
) -> MappedPowerField:
    """Map per-pin per-axial-zone power onto pin-lattice and block-core TH cells."""
    if mesh.geometry_type not in (PIN_LATTICE_SQUARE, PIN_LATTICE_HEXAGONAL, BLOCK_CORE):
        raise PowerMappingError(
            f"map_pin_power supports pin lattices and block cores, got {mesh.geometry_type}."
        )
    p_core = _core_power(tally_summary)
    _check_edges(mesh, pin_axial.z_edges_cm)
    pin_summary = tally_summary.get("pin_cell_fission_power")
    if not isinstance(pin_summary, Mapping):
        raise PowerMappingError("tally_summary is missing pin_cell_fission_power.")
    source_total = float(np.sum(pin_axial.zone_power_W))
    source_res = _check_conservation("pin_axial_fission_power sum", source_total, p_core, relative_tolerance)
    summary_total = float(pin_summary["total_power"])
    _check_conservation("pin_cell_fission_power.total_power", summary_total, p_core, relative_tolerance)
    per_instance = np.sum(pin_axial.zone_power_W, axis=0)
    summary_power = np.asarray(pin_summary["power"], dtype=np.float64)
    if summary_power.size != per_instance.size or not np.allclose(
        per_instance, summary_power, rtol=1.0e-9, atol=1.0e-9 * p_core / max(1, per_instance.size)
    ):
        raise PowerMappingError(
            "pin_axial_fission_power summed over axial zones does not reproduce "
            "pin_cell_fission_power.power; the statepoint and tally summary do not match."
        )

    match = _match_columns_to_instances(mesh, pin_axial)
    # peaking.py computes hot-pin q'(z) with dz_cm = (z_top - z_bottom) / axial_zones of the
    # tally axial mesh. Use the identical float64 expression so q'(z) is reproduced exactly.
    tally_dz_m = ((pin_axial.z_edges_cm[-1] - pin_axial.z_edges_cm[0]) / len(pin_axial.z_edges_cm[:-1])) / 100.0
    columns = mesh.column_by_id()
    out: list[MappedCellPower] = []
    for cell in mesh.cells:
        k = match[cell.channel_id]
        q = float(pin_axial.zone_power_W[cell.axial_zone, k])
        qs = float(pin_axial.zone_power_std_W[cell.axial_zone, k])
        col = columns[cell.channel_id]
        if not cell.is_fuel_zone and q != 0.0:
            raise PowerMappingError(
                f"Non-fuel axial zone {cell.axial_zone} of {cell.channel_id} carries tally power {q} W."
            )
        vol = cell.fuel_volume_m3
        q3 = q / vol if vol is not None and vol > 0.0 and cell.is_fuel_zone else (0.0 if q == 0.0 else None)
        q_prime = (q / tally_dz_m) / 1000.0
        q2 = q / cell.heated_area_m2 if cell.heated_area_m2 > 0.0 else None
        out.append(
            MappedCellPower(
                channel_id=cell.channel_id,
                radial_position=dict(cell.radial_position),
                axial_zone=cell.axial_zone,
                Q_W=q,
                Q_std_W=qs,
                q_triple_prime_W_m3=q3,
                q_prime_kW_m=q_prime,
                q_double_prime_W_m2=q2,
            )
        )
        del col
    mapped_sum = float(sum(c.Q_W for c in out))
    cons_res = _check_conservation("mapped 3D TH power sum", mapped_sum, p_core, relative_tolerance)

    # Hot pin: the pin with the largest integrated mapped power.
    totals = {cid: float(per_instance[k]) for cid, k in match.items()}
    hot_channel = max(totals, key=lambda c: totals[c])
    hot_cells = sorted((c for c in out if c.channel_id == hot_channel), key=lambda c: c.axial_zone)
    hot_q = tuple(c.q_prime_kW_m for c in hot_cells)
    k_hot = match[hot_channel]
    hot_std = tuple(
        (float(pin_axial.zone_power_std_W[c.axial_zone, k_hot]) / tally_dz_m) / 1000.0
        for c in hot_cells
    )
    ref = _hot_pin_reference(tally_summary, peaking_summary)
    ref_match: dict[str, Any] | None = None
    if ref is not None:
        ref_q = np.asarray(ref["q_prime"], dtype=np.float64)
        got = np.asarray(hot_q, dtype=np.float64)
        same_shape = ref_q.shape == got.shape
        exact = bool(same_shape and np.array_equal(ref_q, got))
        max_abs = float(np.max(np.abs(ref_q - got))) if same_shape else None
        ref_match = {
            "reference_source": ref.get("source"),
            "reference_unit": ref.get("unit"),
            "reference_hot_pin_id": ref.get("hot_pin_id"),
            "mapped_hot_pin_id": f"cell_{pin_axial.cell_ids[k_hot]}_inst_{pin_axial.instances[k_hot]}",
            "exact_match": exact,
            "max_abs_difference_kW_m": max_abs,
        }
        if ref.get("unit") == "kW/m" and not exact:
            raise PowerMappingError(
                "Mapped hot-pin q'(z) does not exactly reproduce peaking hot_pin_axial_lhgr: "
                f"max abs difference {max_abs} kW/m."
            )

    status = margin_status(tally_summary, peaking_summary, result_summary)
    return MappedPowerField(
        cells=tuple(out),
        core_thermal_power_W=p_core,
        mapped_power_sum_W=mapped_sum,
        conservation_relative_residual=cons_res,
        source_tally_power_W=source_total,
        source_tally_relative_residual=source_res,
        normalization_relative_tolerance=relative_tolerance,
        power_source=pin_axial.source,
        hot_channel_id=hot_channel,
        hot_pin_q_prime_kW_m=hot_q,
        hot_pin_q_prime_std_kW_m=hot_std,
        hot_pin_reference_match=ref_match,
        **status,
    )


def map_mesh_power(
    mesh: THMesh,
    tally_summary: Mapping[str, Any],
    *,
    peaking_summary: Mapping[str, Any] | None = None,
    result_summary: Mapping[str, Any] | None = None,
    relative_tolerance: float = TALLY_NORMALIZATION_RELATIVE_TOLERANCE,
) -> MappedPowerField:
    """Map mesh_3d_flux_heating fission power onto pebble-bed or concentric-ring TH cells."""
    if mesh.geometry_type not in (PEBBLE_BED, MOLTEN_SALT_CHANNEL):
        raise PowerMappingError(
            f"map_mesh_power supports pebble beds and concentric ring channels, got {mesh.geometry_type}."
        )
    p_core = _core_power(tally_summary)
    m3 = tally_summary.get("mesh_3d_flux_heating")
    if not isinstance(m3, Mapping):
        raise PowerMappingError("tally_summary is missing mesh_3d_flux_heating.")
    info = m3["mesh"]
    nx, ny, nz = (int(v) for v in info["dimension_xyz"])
    _check_edges(mesh, info["z_edges_cm"])
    power = np.asarray(m3["fission_power"]["mean"], dtype=np.float64).reshape((nz, ny, nx))
    std = np.asarray(m3["fission_power"]["std_dev"], dtype=np.float64).reshape((nz, ny, nx))
    source_total = float(np.sum(power))
    source_res = _check_conservation("mesh_3d_flux_heating fission power sum", source_total, p_core, relative_tolerance)

    xe = np.asarray(info["x_edges_cm"], dtype=np.float64)
    ye = np.asarray(info["y_edges_cm"], dtype=np.float64)
    xc = 0.5 * (xe[:-1] + xe[1:])
    yc = 0.5 * (ye[:-1] + ye[1:])
    xx, yy = np.meshgrid(xc, yc)
    rr = np.hypot(xx, yy)

    columns = mesh.column_by_id()
    assign: dict[str, np.ndarray] = {}
    if mesh.geometry_type == PEBBLE_BED:
        bed_r = max(float(c.radial_position["r_outer_cm"]) for c in mesh.columns)
        inside = rr <= bed_r
        for col in mesh.columns:
            r0 = float(col.radial_position["r_inner_cm"])
            r1 = float(col.radial_position["r_outer_cm"])
            assign[col.channel_id] = inside & (rr >= r0) & ((rr < r1) if r1 < bed_r else (rr <= r1 + 1e-12))
    else:
        outer_r = max(float(c.radial_position["r_outer_cm"]) for c in mesh.columns)
        for col in mesh.columns:
            r0 = float(col.radial_position["r_inner_cm"])
            r1 = float(col.radial_position["r_outer_cm"])
            assign[col.channel_id] = (rr >= r0) & ((rr < r1) if r1 < outer_r else (rr <= r1 + 1e-12))
    covered = np.zeros_like(rr, dtype=bool)
    for mask in assign.values():
        if np.any(covered & mask):
            raise PowerMappingError("TH radial zones overlap on the tally mesh.")
        covered |= mask
    outside_power = float(np.sum(power[:, ~covered]))
    if outside_power > relative_tolerance * p_core:
        raise PowerMappingError(
            f"{outside_power} W of mesh fission power lies outside the TH channels/bed and cannot "
            "be mapped without redistribution assumptions."
        )

    out: list[MappedCellPower] = []
    for cell in mesh.cells:
        mask = assign[cell.channel_id]
        q = float(np.sum(power[cell.axial_zone][mask]))
        qs = float(np.sqrt(np.sum(std[cell.axial_zone][mask] ** 2)))
        if not cell.is_fuel_zone and q > relative_tolerance * p_core:
            raise PowerMappingError(
                f"Non-fuel axial zone {cell.axial_zone} of {cell.channel_id} carries {q} W."
            )
        col = columns[cell.channel_id]
        vol = cell.heat_source_volume_m3
        q3 = q / vol if vol > 0.0 else None
        q_prime = (q / cell.dz_m) / 1000.0
        q2 = q / cell.heated_area_m2 if cell.heated_area_m2 > 0.0 else None
        out.append(
            MappedCellPower(
                channel_id=cell.channel_id,
                radial_position=dict(cell.radial_position),
                axial_zone=cell.axial_zone,
                Q_W=q,
                Q_std_W=qs,
                q_triple_prime_W_m3=q3,
                q_prime_kW_m=q_prime,
                q_double_prime_W_m2=q2,
            )
        )
        del col
    mapped_sum = float(sum(c.Q_W for c in out))
    cons_res = _check_conservation("mapped 3D TH power sum", mapped_sum, p_core, relative_tolerance)
    status = margin_status(tally_summary, peaking_summary, result_summary)
    return MappedPowerField(
        cells=tuple(out),
        core_thermal_power_W=p_core,
        mapped_power_sum_W=mapped_sum,
        conservation_relative_residual=cons_res,
        source_tally_power_W=source_total,
        source_tally_relative_residual=source_res,
        normalization_relative_tolerance=relative_tolerance,
        power_source="tally_summary.mesh_3d_flux_heating.fission_power",
        hot_channel_id=None,
        hot_pin_q_prime_kW_m=None,
        hot_pin_q_prime_std_kW_m=None,
        hot_pin_reference_match=None,
        **status,
    )


def map_power(
    mesh: THMesh,
    tally_summary: Mapping[str, Any],
    *,
    statepoint_path: str | Path | None = None,
    pin_axial: PinAxialPower | None = None,
    peaking_summary: Mapping[str, Any] | None = None,
    result_summary: Mapping[str, Any] | None = None,
) -> MappedPowerField:
    """Map M3 tally power onto the TH mesh for any supported geometry type."""
    if mesh.geometry_type in (PEBBLE_BED, MOLTEN_SALT_CHANNEL):
        return map_mesh_power(
            mesh, tally_summary, peaking_summary=peaking_summary, result_summary=result_summary
        )
    if pin_axial is None:
        if statepoint_path is None:
            raise PowerMappingError(
                "Per-pin per-axial-zone power requires the run statepoint (pin_axial_fission_power) "
                "or an explicit PinAxialPower field; tally_summary stores only the hot-pin axial "
                "profile. Axial power is never reconstructed from axial shapes."
            )
        pin_axial = load_pin_axial_power_from_statepoint(statepoint_path, tally_summary)
    return map_pin_power(
        mesh,
        tally_summary,
        pin_axial,
        peaking_summary=peaking_summary,
        result_summary=result_summary,
    )
