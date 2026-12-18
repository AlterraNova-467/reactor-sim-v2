"""Peaking factors (F_xy, F_dH, F_z, true 3D F_Q) and hot-pin q'(z) handoff (M3-T13).

Computes full float64 peaking factors with exact first-order correlated 1-sigma uncertainty
propagation from tally standard deviations, identifies hot-assembly / hot-pin / hot-voxel
coordinates, exports the 3D hot-pin axial linear heat generation rate q'(z) in kW/m for
M4 thermal-hydraulics handoff, and marks runs flagged unconverged or Unverified as not
usable for final margins (Section 2.5).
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
) -> PeakingFactorEstimate:
    """Compute F = max(x_i) / mean(x_i > 0) with exact first-order correlated uncertainty.

    For active bins x_1..x_N with S = sum(x_i) and peak index m:
      F = N * x_m / S
      dF/dx_m = N * (S - x_m) / S^2
      dF/dx_j = -N * x_m / S^2  (j != m)
      sigma_F = sqrt( (dF/dx_m * s_m)^2 + sum_{j != m} (dF/dx_j * s_j)^2 )
    """
    flat_v = np.asarray(values, dtype=np.float64).ravel()
    flat_s = np.asarray(std_devs, dtype=np.float64).ravel()
    if flat_v.shape != flat_s.shape:
        raise ValueError(f"values shape {flat_v.shape} != std_devs shape {flat_s.shape}")

    active_idx = np.flatnonzero(flat_v > 0.0)
    n_active = int(active_idx.size)
    if n_active == 0:
        raise ValueError("Cannot compute peaking factor: no positive active fuel bins found.")

    active_v = flat_v[active_idx]
    active_s = flat_s[active_idx]
    rel_peak = int(np.argmax(active_v))
    peak_flat = int(active_idx[rel_peak])

    x_m = float(active_v[rel_peak])
    s_sum = float(np.sum(active_v))
    f_val = float(n_active * x_m / s_sum)

    if n_active == 1:
        f_std = 0.0
    else:
        df_dxm = n_active * (s_sum - x_m) / (s_sum * s_sum)
        df_dxj = -n_active * x_m / (s_sum * s_sum)
        var = (df_dxm * float(active_s[rel_peak])) ** 2
        other_s = np.delete(active_s, rel_peak)
        var += float(np.sum((df_dxj * other_s) ** 2))
        f_std = float(np.sqrt(max(0.0, var)))

    return PeakingFactorEstimate(
        value=f_val,
        std_dev=f_std,
        peak_flat_index=peak_flat,
        active_bin_count=n_active,
    )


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
    _ny_a, nx_a = asm_p.shape
    f_xy = compute_peaking_factor(asm_p, asm_s)
    iy_a, ix_a = divmod(f_xy.peak_flat_index, nx_a)
    hot_asm_xy_cm = [float(asm["x_centers_cm"][ix_a]), float(asm["y_centers_cm"][iy_a])]

    # 2. F_z (core-wide axial peaking)
    ax = tally_summary["axial_power_profile"]
    ax_p = np.asarray(ax["power"], dtype=np.float64)
    ax_s = np.asarray(ax["std_dev"], dtype=np.float64)
    f_z = compute_peaking_factor(ax_p, ax_s)
    iz_ax_peak = int(f_z.peak_flat_index)
    peak_z_ax_cm = float(ax["z_centers_cm"][iz_ax_peak])

    # 3. 3D mesh -> F_dH (hot-pin/channel enthalpy rise) and true 3D F_Q
    m3 = tally_summary["mesh_3d_flux_heating"]
    mesh_info = m3["mesh"]
    nx3, ny3, nz3 = (int(mesh_info["dimension_xyz"][0]), int(mesh_info["dimension_xyz"][1]), int(mesh_info["dimension_xyz"][2]))
    x_edges = np.asarray(mesh_info["x_edges_cm"], dtype=np.float64)
    y_edges = np.asarray(mesh_info["y_edges_cm"], dtype=np.float64)
    z_edges = np.asarray(mesh_info["z_edges_cm"], dtype=np.float64)
    x_centers = 0.5 * (x_edges[:-1] + x_edges[1:])
    y_centers = 0.5 * (y_edges[:-1] + y_edges[1:])
    z_centers = 0.5 * (z_edges[:-1] + z_edges[1:])
    dz_cm = float((z_edges[-1] - z_edges[0]) / nz3)
    dz_m = dz_cm / 100.0

    # OpenMC RegularMesh index order: x fastest, then y, then z -> reshape (nz, ny, nx)
    p3d = np.asarray(m3["fission_power"]["mean"], dtype=np.float64).reshape((nz3, ny3, nx3))
    s3d = np.asarray(m3["fission_power"]["std_dev"], dtype=np.float64).reshape((nz3, ny3, nx3))

    # F_Q: true 3D peaking over active voxels
    f_q = compute_peaking_factor(p3d, s3d)
    iz_q, rem_q = divmod(f_q.peak_flat_index, ny3 * nx3)
    iy_q, ix_q = divmod(rem_q, nx3)
    hot_voxel_xyz_cm = [
        float(x_centers[ix_q]),
        float(y_centers[iy_q]),
        float(z_centers[iz_q]),
    ]

    # F_dH: axially integrated pin/channel columns P_col(iy, ix) = sum_iz P_3d(iz, iy, ix)
    col_p = np.sum(p3d, axis=0, dtype=np.float64)
    col_s = np.sqrt(np.sum(s3d**2, axis=0, dtype=np.float64), dtype=np.float64)
    f_dh = compute_peaking_factor(col_p, col_s)
    iy_hot, ix_hot = divmod(f_dh.peak_flat_index, nx3)
    hot_pin_id = f"col_x{ix_hot}_y{iy_hot}"
    hot_pin_xy_cm = [float(x_centers[ix_hot]), float(y_centers[iy_hot])]

    # Exact 3D hot-pin axial power profile q'(z) for M4 thermal-hydraulics handoff
    hot_z_pow = p3d[:, iy_hot, ix_hot]
    hot_z_std = s3d[:, iy_hot, ix_hot]

    norm = tally_summary.get("normalization", {})
    is_watts = norm.get("basis") == "thermal_power_W"
    if is_watts:
        q_prime = (hot_z_pow / dz_m) / 1000.0  # kW/m
        q_prime_std = (hot_z_std / dz_m) / 1000.0
        lhgr_unit = "kW/m"
        power_unit = "W"
    else:
        q_prime = hot_z_pow / dz_m
        q_prime_std = hot_z_std / dz_m
        lhgr_unit = "eV/(source*m)"
        power_unit = str(m3["fission_power"]["unit"])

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
            "F_dH": {
                **f_dh.to_result_summary_dict(),
                "active_bin_count": f_dh.active_bin_count,
                "hot_pin_id": hot_pin_id,
                "hot_pin_index_xy": [int(ix_hot), int(iy_hot)],
                "hot_pin_center_cm": hot_pin_xy_cm,
            },
            "F_z": {
                **f_z.to_result_summary_dict(),
                "active_bin_count": f_z.active_bin_count,
                "peak_axial_zone_index": iz_ax_peak,
                "peak_z_center_cm": peak_z_ax_cm,
            },
            "F_Q": {
                **f_q.to_result_summary_dict(),
                "active_bin_count": f_q.active_bin_count,
                "hot_voxel_index_xyz": [int(ix_q), int(iy_q), int(iz_q)],
                "hot_voxel_center_cm": hot_voxel_xyz_cm,
            },
        },
        "result_summary_peaking_factors": {
            "F_xy": f_xy.to_result_summary_dict(),
            "F_dH": f_dh.to_result_summary_dict(),
            "F_z": f_z.to_result_summary_dict(),
            "F_Q": f_q.to_result_summary_dict(),
        },
        "hot_pin_axial_lhgr": {
            "hot_pin_id": hot_pin_id,
            "hot_pin_index_xy": [int(ix_hot), int(iy_hot)],
            "hot_pin_center_cm": hot_pin_xy_cm,
            "unit": lhgr_unit,
            "power_unit": power_unit,
            "axial_zones": nz3,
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
        },
    }
