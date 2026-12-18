"""Peaking factors (F_xy, F_dH, F_z, true 3D F_Q) and hot-pin q'(z) handoff (M3-T13).

Computes full float64 peaking factors with exact first-order correlated 1-sigma uncertainty
propagation from tally standard deviations, identifies hot-assembly / hot-pin / hot-voxel
coordinates, exports the 3D hot-pin axial linear heat generation rate q'(z) in kW/m for
M4 thermal-hydraulics handoff, and marks runs flagged unconverged or Unverified as not
usable for final margins (Section 2.5).

When per-physical-pin-instance tallies (CellInstanceFilter + axial Z-zone MeshFilter) are
present in tally_summary["pin_cell_fission_power"], F_dH, F_Q, and hot-pin q'(z) are
computed over all true individual physical fuel pin instances (e.g. 41,448 pins in AP1000).
Otherwise, falls back to the 3D regular mesh columns.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np


@dataclass(frozen=True)
class PeakingFactorEstimate:
    """One peaking factor with propagated 1-sigma uncertainty and peak bin index."""

    value: float
    std_dev: float
    peak_flat_index: int
    active_bin_count: int
    unit: str = "dimensionless"

    def to_result_summary_dict(self) -> dict[str, Any]:
        return {
            "value": float(self.value),
            "std_dev": float(self.std_dev),
            "unit": self.unit,
        }


def compute_peaking_factor(
    values: np.ndarray,
    std_devs: np.ndarray,
    *,
    exclude_zeros: bool = True,
) -> PeakingFactorEstimate:
    """Compute F = max(x_i) / mean(x_i) with exact first-order correlated uncertainty.

    When exclude_zeros=True (for spatial meshes with non-fuel reflector/water bins), only
    bins with x_i > 0 are included in the active fuel mean. When exclude_zeros=False (for
    CellInstanceFilter tallies over physical fuel pin instances where every bin is fuel),
    all N fuel bins are included in the mean so F = N * x_m / S.

    For bins x_1..x_N with S = sum(x_i) and peak index m:
      F = N * x_m / S
      dF/dx_m = N * (S - x_m) / S^2
      dF/dx_j = -N * x_m / S^2  (j != m)
      sigma_F = sqrt( (dF/dx_m * s_m)^2 + sum_{j != m} (dF/dx_j * s_j)^2 )
    """
    flat_v = np.asarray(values, dtype=np.float64).ravel()
    flat_s = np.asarray(std_devs, dtype=np.float64).ravel()
    if flat_v.shape != flat_s.shape:
        raise ValueError(f"values shape {flat_v.shape} != std_devs shape {flat_s.shape}")

    if exclude_zeros:
        active_idx = np.flatnonzero(flat_v > 0.0)
        n_active = int(active_idx.size)
        if n_active == 0:
            raise ValueError("Cannot compute peaking factor: no positive active fuel bins found.")
        active_v = flat_v[active_idx]
        active_s = flat_s[active_idx]
        rel_peak = int(np.argmax(active_v))
        peak_flat = int(active_idx[rel_peak])
    else:
        n_active = int(flat_v.size)
        if n_active == 0 or float(np.sum(flat_v)) <= 0.0:
            raise ValueError("Cannot compute peaking factor: no positive fuel power found.")
        active_v = flat_v
        active_s = flat_s
        rel_peak = int(np.argmax(active_v))
        peak_flat = rel_peak

    x_m = float(active_v[rel_peak])
    s_sum = float(np.sum(active_v))
    f_val = float(n_active * x_m / s_sum)

    if n_active == 1:
        f_std = 0.0
    else:
        df_dxm = n_active * (s_sum - x_m) / (s_sum * s_sum)
        df_dxj = -n_active * x_m / (s_sum * s_sum)
        s_m = float(active_s[rel_peak])
        sum_all_s2 = float(np.sum(active_s * active_s))
        sum_other_s2 = max(0.0, sum_all_s2 - s_m * s_m)
        var = (df_dxm * s_m) ** 2 + (df_dxj * df_dxj) * sum_other_s2
        f_std = float(np.sqrt(max(0.0, var)))

    return PeakingFactorEstimate(
        value=f_val,
        std_dev=f_std,
        peak_flat_index=peak_flat,
        active_bin_count=n_active,
    )


def _xy_cm_to_grid_index(
    xy_cm: list[float],
    x_centers: np.ndarray,
    y_centers: np.ndarray,
) -> list[int]:
    ix = int(np.argmin(np.abs(x_centers - float(xy_cm[0]))))
    iy = int(np.argmin(np.abs(y_centers - float(xy_cm[1]))))
    return [ix, iy]


def compute_peaking_and_hot_pin_profile(
    tally_summary: dict[str, Any],
    *,
    verified: bool,
    source_converged: bool | None,
) -> dict[str, Any]:
    """Compute F_xy, F_dH, F_z, true 3D F_Q, and hot-pin axial q'(z) from tally_summary."""
    if "assembly_fission_power" not in tally_summary:
        raise KeyError("tally_summary missing 'assembly_fission_power' required for F_xy")
    if "axial_power_profile" not in tally_summary:
        raise KeyError("tally_summary missing 'axial_power_profile' required for F_z")
    if "mesh_3d_flux_heating" not in tally_summary:
        raise KeyError("tally_summary missing 'mesh_3d_flux_heating' required for F_dH, F_Q, and q'(z)")

    # 1. F_xy (assembly/channel radial peaking)
    asm = tally_summary["assembly_fission_power"]
    asm_p = np.asarray(asm["power"], dtype=np.float64)
    asm_s = np.asarray(asm["std_dev"], dtype=np.float64)
    asm_x_centers = np.asarray(asm["x_centers_cm"], dtype=np.float64)
    asm_y_centers = np.asarray(asm["y_centers_cm"], dtype=np.float64)
    _ny_a, nx_a = asm_p.shape
    f_xy = compute_peaking_factor(asm_p, asm_s, exclude_zeros=True)
    iy_a, ix_a = divmod(f_xy.peak_flat_index, nx_a)
    hot_asm_xy_cm = [float(asm_x_centers[ix_a]), float(asm_y_centers[iy_a])]

    # 2. F_z (core-wide axial peaking)
    ax = tally_summary["axial_power_profile"]
    ax_p = np.asarray(ax["power"], dtype=np.float64)
    ax_s = np.asarray(ax["std_dev"], dtype=np.float64)
    f_z = compute_peaking_factor(ax_p, ax_s, exclude_zeros=True)
    iz_ax_peak = int(f_z.peak_flat_index)
    peak_z_ax_cm = float(ax["z_centers_cm"][iz_ax_peak])

    # 3. 3D mesh metadata (used as fallback or for grid coordinates)
    m3 = tally_summary["mesh_3d_flux_heating"]
    mesh_info = m3["mesh"]
    nx3, ny3, nz3 = (
        int(mesh_info["dimension_xyz"][0]),
        int(mesh_info["dimension_xyz"][1]),
        int(mesh_info["dimension_xyz"][2]),
    )
    x_edges = np.asarray(mesh_info["x_edges_cm"], dtype=np.float64)
    y_edges = np.asarray(mesh_info["y_edges_cm"], dtype=np.float64)
    z_edges_m3 = np.asarray(mesh_info["z_edges_cm"], dtype=np.float64)
    x_centers = 0.5 * (x_edges[:-1] + x_edges[1:])
    y_centers = 0.5 * (y_edges[:-1] + y_edges[1:])
    z_centers_m3 = 0.5 * (z_edges_m3[:-1] + z_edges_m3[1:])

    norm = tally_summary.get("normalization", {})
    is_watts = norm.get("basis") == "thermal_power_W"

    # 4. Primary path: true per-physical-pin-instance F_dH, hot-pin q'(z), and 3D F_Q
    pin_data = tally_summary.get("pin_cell_fission_power")
    use_pin_instances = (
        isinstance(pin_data, dict)
        and pin_data.get("filter_type") == "cell_instance"
        and isinstance(pin_data.get("power"), list)
        and len(pin_data["power"]) > 0
        and isinstance(pin_data.get("hot_pin_instance"), dict)
        and isinstance(pin_data.get("hot_pin_axial_power"), dict)
    )

    hot_pin_cell_id: int | None = None
    hot_pin_instance_num: int | None = None
    f_q_extra: dict[str, Any] = {}

    if use_pin_instances:
        assert isinstance(pin_data, dict)
        pin_p = np.asarray(pin_data["power"], dtype=np.float64)
        pin_s = np.asarray(pin_data["std_dev"], dtype=np.float64)
        f_dh = compute_peaking_factor(pin_p, pin_s, exclude_zeros=False)

        hot_meta = pin_data["hot_pin_instance"]
        hot_pin_id = str(hot_meta["pin_id"])
        hot_pin_cell_id = int(hot_meta["cell_id"])
        hot_pin_instance_num = int(hot_meta["instance"])
        hot_pin_xy_cm = [float(hot_meta["center_xy_cm"][0]), float(hot_meta["center_xy_cm"][1])]
        hot_pin_index_xy = _xy_cm_to_grid_index(hot_pin_xy_cm, asm_x_centers, asm_y_centers)

        hap = pin_data["hot_pin_axial_power"]
        nz_pin = int(hap["axial_zones"])
        dz_cm = float(hap["dz_cm"])
        dz_m = dz_cm / 100.0
        z_edges = np.asarray(hap["z_edges_cm"], dtype=np.float64)
        z_centers = np.asarray(hap["z_centers_cm"], dtype=np.float64)
        hot_z_pow = np.asarray(hap["zone_power"], dtype=np.float64)
        hot_z_std = np.asarray(hap["zone_power_std_dev"], dtype=np.float64)
        lhgr_source = "pin_instance_axial_tally"
        power_unit_raw = str(pin_data["unit"])

        # True 3D F_Q over all physical pin-instance axial segments
        p3d_peak = pin_data.get("pin_3d_peak")
        if isinstance(p3d_peak, dict):
            f_q = PeakingFactorEstimate(
                value=float(p3d_peak["value"]),
                std_dev=float(p3d_peak["std_dev"]),
                peak_flat_index=int(p3d_peak["instance_index"]),
                active_bin_count=int(p3d_peak["active_bin_count"]),
            )
            q_xyz = [
                float(p3d_peak["center_xyz_cm"][0]),
                float(p3d_peak["center_xyz_cm"][1]),
                float(p3d_peak["center_xyz_cm"][2]),
            ]
            q_xy_idx = _xy_cm_to_grid_index(q_xyz[:2], asm_x_centers, asm_y_centers)
            hot_voxel_index_xyz = [q_xy_idx[0], q_xy_idx[1], int(p3d_peak["z_index"])]
            hot_voxel_xyz_cm = q_xyz
            f_q_extra = {
                "hot_pin_id": str(p3d_peak["pin_id"]),
                "hot_pin_cell_id": int(p3d_peak["cell_id"]),
                "hot_pin_instance": int(p3d_peak["instance"]),
            }
        else:
            p3d = np.asarray(m3["fission_power"]["mean"], dtype=np.float64).reshape((nz3, ny3, nx3))
            s3d = np.asarray(m3["fission_power"]["std_dev"], dtype=np.float64).reshape((nz3, ny3, nx3))
            f_q = compute_peaking_factor(p3d, s3d, exclude_zeros=True)
            iz_q, rem_q = divmod(f_q.peak_flat_index, ny3 * nx3)
            iy_q, ix_q = divmod(rem_q, nx3)
            hot_voxel_index_xyz = [int(ix_q), int(iy_q), int(iz_q)]
            hot_voxel_xyz_cm = [
                float(x_centers[ix_q]),
                float(y_centers[iy_q]),
                float(z_centers_m3[iz_q]),
            ]
    else:
        # Fallback path when pin-instance tally is not present (e.g. mesh-only synthetic inputs)
        nz_pin = nz3
        dz_cm = float((z_edges_m3[-1] - z_edges_m3[0]) / nz3)
        dz_m = dz_cm / 100.0
        z_edges = z_edges_m3
        z_centers = z_centers_m3

        p3d = np.asarray(m3["fission_power"]["mean"], dtype=np.float64).reshape((nz3, ny3, nx3))
        s3d = np.asarray(m3["fission_power"]["std_dev"], dtype=np.float64).reshape((nz3, ny3, nx3))

        f_q = compute_peaking_factor(p3d, s3d, exclude_zeros=True)
        iz_q, rem_q = divmod(f_q.peak_flat_index, ny3 * nx3)
        iy_q, ix_q = divmod(rem_q, nx3)
        hot_voxel_index_xyz = [int(ix_q), int(iy_q), int(iz_q)]
        hot_voxel_xyz_cm = [
            float(x_centers[ix_q]),
            float(y_centers[iy_q]),
            float(z_centers_m3[iz_q]),
        ]

        col_p = np.sum(p3d, axis=0, dtype=np.float64)
        col_s = np.sqrt(np.sum(s3d**2, axis=0, dtype=np.float64), dtype=np.float64)
        f_dh = compute_peaking_factor(col_p, col_s, exclude_zeros=True)
        iy_hot, ix_hot = divmod(f_dh.peak_flat_index, nx3)
        hot_pin_id = f"col_x{ix_hot}_y{iy_hot}"
        hot_pin_index_xy = [int(ix_hot), int(iy_hot)]
        hot_pin_xy_cm = [float(x_centers[ix_hot]), float(y_centers[iy_hot])]
        hot_z_pow = p3d[:, iy_hot, ix_hot]
        hot_z_std = s3d[:, iy_hot, ix_hot]
        lhgr_source = "mesh_3d_column_fallback"
        power_unit_raw = str(m3["fission_power"]["unit"])

    if is_watts:
        q_prime = (hot_z_pow / dz_m) / 1000.0  # kW/m
        q_prime_std = (hot_z_std / dz_m) / 1000.0
        lhgr_unit = "kW/m"
        power_unit = "W"
    else:
        q_prime = hot_z_pow / dz_m
        q_prime_std = hot_z_std / dz_m
        lhgr_unit = "eV/(source*m)"
        power_unit = power_unit_raw

    peak_iz_hot = int(np.argmax(q_prime))

    # Usability for final margins (Section 2.5: unconverged or Unverified blocked)
    usable = bool(verified) and (source_converged is True)
    if usable:
        usability_reason = "Run is verified and Shannon entropy source converged; usable for final margins."
    elif source_converged is not True:
        usability_reason = (
            "NOT USABLE FOR FINAL MARGINS: Shannon entropy source is unconverged "
            "(Section 2.5 hard block)."
        )
    else:
        usability_reason = (
            "NOT USABLE FOR FINAL MARGINS: run is Unverified (6*sigma_k > 0.0005 or screening tier)."
        )

    f_dh_dict: dict[str, Any] = {
        **f_dh.to_result_summary_dict(),
        "active_bin_count": f_dh.active_bin_count,
        "hot_pin_id": hot_pin_id,
        "hot_pin_index_xy": hot_pin_index_xy,
        "hot_pin_center_cm": hot_pin_xy_cm,
    }
    lhgr_dict: dict[str, Any] = {
        "hot_pin_id": hot_pin_id,
        "hot_pin_index_xy": hot_pin_index_xy,
        "hot_pin_center_cm": hot_pin_xy_cm,
        "source": lhgr_source,
        "unit": lhgr_unit,
        "power_unit": power_unit,
        "axial_zones": nz_pin,
        "dz_cm": dz_cm,
        "z_edges_cm": [float(v) for v in z_edges.tolist()],
        "z_centers_cm": [float(v) for v in z_centers.tolist()],
        "q_prime": [float(v) for v in q_prime.tolist()],
        "q_prime_std_dev": [float(v) for v in q_prime_std.tolist()],
        "zone_power": [float(v) for v in hot_z_pow.tolist()],
        "zone_power_std_dev": [float(v) for v in hot_z_std.tolist()],
        "total_hot_pin_power": float(np.sum(hot_z_pow)),
        "peak_lhgr": float(q_prime[peak_iz_hot]),
        "peak_lhgr_std_dev": float(q_prime_std[peak_iz_hot]),
        "peak_z_center_cm": float(z_centers[peak_iz_hot]),
    }
    if hot_pin_cell_id is not None and hot_pin_instance_num is not None:
        f_dh_dict["hot_pin_cell_id"] = hot_pin_cell_id
        f_dh_dict["hot_pin_instance"] = hot_pin_instance_num
        lhgr_dict["hot_pin_cell_id"] = hot_pin_cell_id
        lhgr_dict["hot_pin_instance"] = hot_pin_instance_num

    return {
        "usable_for_final_margins": usable,
        "margin_usability_reason": usability_reason,
        "uncertainty_method": "first_order_correlated_ratio_propagation",
        "factors": {
            "F_xy": {
                **f_xy.to_result_summary_dict(),
                "active_bin_count": f_xy.active_bin_count,
                "hot_assembly_index_xy": [int(ix_a), int(iy_a)],
                "hot_assembly_center_cm": hot_asm_xy_cm,
            },
            "F_dH": f_dh_dict,
            "F_z": {
                **f_z.to_result_summary_dict(),
                "active_bin_count": f_z.active_bin_count,
                "peak_axial_zone_index": iz_ax_peak,
                "peak_z_center_cm": peak_z_ax_cm,
            },
            "F_Q": {
                **f_q.to_result_summary_dict(),
                "active_bin_count": f_q.active_bin_count,
                "hot_voxel_index_xyz": hot_voxel_index_xyz,
                "hot_voxel_center_cm": hot_voxel_xyz_cm,
                **f_q_extra,
            },
        },
        "result_summary_peaking_factors": {
            "F_xy": f_xy.to_result_summary_dict(),
            "F_dH": f_dh.to_result_summary_dict(),
            "F_z": f_z.to_result_summary_dict(),
            "F_Q": f_q.to_result_summary_dict(),
        },
        "hot_pin_axial_lhgr": lhgr_dict,
    }
