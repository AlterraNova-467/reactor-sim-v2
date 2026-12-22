# M3-T11 Proposed Tally Uncertainty Thresholds (tally_uncertainty_thresholds_v1)

Status: approved_advisory_warning_flags_only (Nuclear engineer M3-T22 review and Nova final sign-off, recorded in M3-T23)

Sign-off record (M3-T22 / M3-T23):
- tally_uncertainty_thresholds_v1 (M3-T11): approved by Nuclear engineer and by Nova as advisory thresholds with explicit per-tally warning flags and badges. They are not enforced as a hard gate on verified.value, because peripheral low-power pins and tail spectrum bins can exceed 2 percent / 5 percent even on valid 6-sigma runs.
- shannon_entropy_stationarity_v1 (M3-T08): approved by Nuclear engineer in M3-T22 and given final sign-off by Nova.

Per Section 2.5 ("Calibration and tallies"), the builder proposes the following relative 1-sigma uncertainty targets for neutronics tallies in Reactor Sim v2. These are advisory targets stored in PROPOSED_TALLY_UNCERTAINTY_THRESHOLDS (physics/neutronics/tallies.py) and recorded in tally_summary.json; they are not enforced as a silent pass/fail gate until Nuclear engineer signs off in M3-T22.

| Tally quantity | Proposed max 1-sigma relative uncertainty (%) | Notes |
| --- | --- | --- |
| core_total_kappa_fission | 0.25% | Core-wide power normalization denominator (kappa-fission) |
| assembly_fission_power | 1.0% | Active fuel assemblies/channels (feeds F_xy) |
| axial_power_profile | 1.0% | 10-20 axial zones (feeds F_z) |
| radial_power_profile | 1.0% | Concentric radial rings |
| pin_or_cell_fission_power | 2.0% | Individual fuel pins/cells (feeds F_dH) |
| mesh_3d_flux_and_heating | 3.0% | Active fuel voxels in 3D (nx, ny, nz) mesh (feeds F_Q and 3D viewer) |
| flux_energy_spectrum | 5.0% | Populated energy groups in core flux spectrum |

## Normalization Basis

When the user supplies thermal_power_W (or thermal_power_MWth), OpenMC kappa-fission tallies (in eV / source_particle) are normalized using the exact 2019 SI definition 1 eV = 1.602176634e-19 J:

- E_fiss_J = core_kappa_fission_eV * 1.602176634e-19
- source_rate_n_per_s = thermal_power_W / E_fiss_J
- power_i [W] = source_rate_n_per_s * kappa_fission_i * 1.602176634e-19
- flux_i [n / (cm^2 * s)] = source_rate_n_per_s * flux_tally_i / voxel_volume_cm3

All values and propagated 1-sigma uncertainties are stored as full float64 in tally_summary.json.
