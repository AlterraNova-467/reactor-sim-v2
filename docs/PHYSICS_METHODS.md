# Physics Methods

Ticket: M5-T04 (Track A, non-UI M6 engineering documentation)
Governing sources: Rev 5 Sections 1.7, 0.2, 0.6 and 4.2 M6; `AGENTS.md`
Implementation sources: committed `physics/**`, `SOURCES.md`, `docs/M4_Milestone_Report.md`, `docs/M4_Correlation_Approval_Record.md`, `docs/M2_Milestone_Report.md`, `docs/M3_Milestone_Report.md`, and `docs/M4_T*_*.md`
Date: 2026-12-30

This document records the M2-M4 physics methods that are implemented in the committed repository. Every citation below is taken from `SOURCES.md` or from the committed ticket documents named above. Values that those sources do not print are omitted. Approved fences, validity flags and deferred items are recorded in `docs/ASSUMPTIONS.md`.

Hard UI Gate: this document does not describe M5 UI pages. `USER_GUIDE.md` is pending Track B UI.

## 1. Scope and accuracy rules

Reactor Sim v2 computes neutronics with OpenMC 0.16.0 and thermal-hydraulics with cited correlations plus CoolProp 8.1.0. Precomputed lookup-table physics approximations are banned except for the approved 2006 Groeneveld CHF look-up table staged by M4-T01 (`data/thermal_hydraulics/groeneveld_2006_chf_lut.json`). Missing required physics data blocks a run. Out-of-range points are evaluated with the cited expression, flagged `out_of_validity_range`, and set `usable_for_final_margins = False` where applicable. Silent clamping is not used.

Internal units follow the nuclear-SI convention recorded in the ticket documents: temperatures in K, pressures in Pa at the thermal-hydraulics API boundary, and OpenMC geometry lengths in cm.

Every completed result carries an explicit `accuracy_tier`. The implemented identifiers are `screening` and `verification` (`physics/neutronics/accuracy_tier.py`, `docs/schemas/README.md`). A result is never silently upgraded.

## 2. M2 geometry, materials and nuclear data

M2 built the bottom-up core model, provenance-checked material catalogs, and checksum-verified nuclear data. Details are in `docs/M2_Milestone_Report.md`.

- Geometry archetypes: square and hexagonal pin lattices, square and hexagonal prismatic blocks, pebble-bed random packing, and concentric rings (`physics/geometry/archetypes/`). Homogeneous cores are forbidden.
- Blank cells stay void. Placeholder materials, including boric acid, are not inserted into the physics model.
- Pre-run geometry checks block invalid geometry. The software does not silently auto-adjust geometry (`physics/geometry/checks/overlap_rules.py`, `physics/prerun/registry.py`).
- Material catalogs live under `data/materials/` and were signed off in `docs/M2_T19_Nuclear_Engineer_Signoff.md`. Users cannot hand-define materials.
- Nuclear data: ENDF/B-VIII.0 is the primary library. ENDF/B-VII.1 is the second library. Both are recorded in `data/nuclear_data_manifest.json` and `SOURCES.md`. The libraries are stored outside Git.

OpenMC temperature treatment used by later neutronics and coupling runs is the approved setting from `docs/M4_Correlation_Approval_Record.md` item 19:

```python
settings.temperature = {
    "method": "interpolation",
    "multipole": True,
    "range": (250.0, 2500.0),
}
```

Implementation: `physics/coupling/temperature.py` and `physics/neutronics/model_builder.py`. Nearest-temperature lookup is not approved. Provenance records `temperature_method` and `wmp_active`.

- ENDF/B-VIII.0: continuous linear temperature interpolation. The official OpenMC HDF5 library has no WMP sublibrary, so `wmp_active` is false.
- ENDF/B-VII.1: windowed-multipole on-the-fly Doppler broadening when WMP files listed by the library are present. Missing WMP data raises; the runner does not fall back to nearest-temperature lookup.
- Photon transport (`photon_transport=True`): OpenMC 0.16.0 disallows `multipole: True` together with photon transport. Shielding runs set `multipole: False` and record `wmp_disabled_reason = openmc_disallows_multipole_with_photon_transport`.

## 3. M3 OpenMC 3D neutronics

M3 methods are implemented in `physics/neutronics/` and summarized in `docs/M3_Milestone_Report.md`. Solver: OpenMC 0.16.0. Primary library: ENDF/B-VIII.0.

### 3.1 Eigenvalue runs, entropy and 6-sigma

- Full-core 3D model builder writes `materials.xml`, `geometry.xml`, `settings.xml` and `tallies.xml` into the job folder (`physics/neutronics/model_builder.py`).
- Eigenvalue runner: `physics/neutronics/runner.py`. Live events, Pause/Resume checkpoints, Cancel, and error reporting follow the M3-T07 contract.
- Shannon entropy is computed on every eigenvalue run (`physics/neutronics/entropy.py`). The approved criterion is `shannon_entropy_stationarity_v1`. An unconverged source is flagged and blocks verification and final margins.
- 6-sigma criterion (`physics/neutronics/verification.py`): `6 * sigma_k <= 0.0005`. Standard and High runs attach an OpenMC `keff_trigger` of type `std_dev`. Reaching the maximum batch cap without meeting 6-sigma sets `verified.value = False`.
- Presets Quick, Standard and High, plus a custom-run toggle, use calibrated budgets in `data/calibration/preset_budgets.json` (`docs/M3_T21_Calibration_Report.md`). Runtime targets yield to the accuracy criterion.

### 3.2 Accuracy tiers

Implemented tiers (`physics/neutronics/accuracy_tier.py`):

| Tier | Rule |
| --- | --- |
| `screening` | Quick preset results, unless the run satisfies both Shannon entropy source convergence and the 6-sigma criterion |
| `verification` | Standard, High and Custom results only when the run is verified (converged source and `6 * sigma_k <= 0.0005`). Multi-run parents roll up to `verification` only when every child run is verified at `verification` |

The identifiers `draft`, `engineering` and `publication` are not implemented in committed code or in `docs/schemas/result_summary.schema.json`.

### 3.3 Flux and power tallies

`physics/neutronics/tallies.py` implements:

- Core-total normalization tallies (kappa-fission, fission, heating-local)
- Per-physical-pin-instance fission power
- Per-physical-pin-instance axial fission power for hot-pin `q'(z)` and 3D pin-axial `F_Q`
- Assembly / channel 2D fission power
- 3D regular-mesh flux and heating
- Radial and axial power profiles

Peaking factors `F_xy`, `F_dH`, `F_z` and 3D `F_Q` with 1-sigma uncertainties are in `physics/neutronics/peaking.py`. Flux energy spectrum group structures are in `physics/neutronics/spectrum.py`. Tally uncertainty thresholds are advisory warning flags (`docs/M3_T11_Tally_Uncertainty_Thresholds_Proposal.md`).

### 3.4 Reactivity coefficients

All six coefficients are computed by exact paired OpenMC runs (`physics/neutronics/coefficients.py`). Results are reported in `dk/k` with 1-sigma uncertainty. Sign convention: `delta_rho = rho(pert) - rho(ref) = (1/k_ref - 1/k_pert)`.

| Coefficient ID | Perturbation |
| --- | --- |
| `fuel_doppler` | Fuel temperature versus fuel temperature plus `delta_T_fuel_K` |
| `moderator_temperature` | Moderator temperature versus moderator temperature plus `delta_T_mod_K`, updating temperature, density and `S(alpha,beta)` interpolation |
| `coolant_void` | Nominal coolant versus increased void fraction, plus optional full-void worth |
| `reflector_worth` | Nominal reflector versus voided reflector |
| `control_worth` | All rods out versus all rods in, plus per-bank worth |
| `shutdown_margin` | All rods in with the highest-worth single control element stuck out (N-1); `SDM = (1 - k) / k` |

Soluble boron is not one of the six coefficient IDs. Boron concentration is a criticality-search and sensitivity-sweep parameter (`physics/neutronics/soluble_boron.py`, `physics/optimizers/criticality_search.py`). Natural boron B-10/B-11 atom fractions come from the OpenMC 0.16.0 natural abundance table.

The High preset automatically selects all six coefficients. Quick and Standard leave them unselected and remain selectable.

### 3.5 Control sweeps, criticality search and sensitivity sweeps

- Control curve sweeps from all rods out to all rods in, integral and differential worth, k-range bar, and N-1 shutdown-margin parity: `physics/neutronics/control_sweeps.py`. See `docs/M3_Milestone_Report.md`.
- Criticality search over enrichment, rod position, drum angle, core size and boron, by live OpenMC runs through `SerialJobQueue`: `physics/optimizers/criticality_search.py`. Default target k-eff = 1.000. Convergence tolerance is `max(0.001, 2 * sigma_k)`.
- Sensitivity sweeps over numeric design parameters: `physics/optimizers/sensitivity_sweep.py`. Default soft cap 25 points.
- Moderator-to-fuel and reflector sizing optimizers: `physics/optimizers/moderation_optimizer.py`, `physics/optimizers/reflector_optimizer.py`.
- Two-library k-eff sensitivity (ENDF/B-VIII.0 versus ENDF/B-VII.1): `physics/neutronics/library_sensitivity.py`. Both libraries are verified against `data/nuclear_data_manifest.json` before use.

### 3.6 Shielding and dose

`physics/neutronics/shielding.py` runs coupled neutron-photon transport with `settings.photon_transport = True` out to the external building. Dose-rate tallies are scored immediately outside the reactor pressure vessel, immediately outside the biological shield, and at the external building.

Flux-to-dose coefficients:

- Primary: ICRP Publication 116 (2010), AP geometry, `openmc.data.dose_coefficients(..., data_source='icrp116')`, staged in `data/shielding/flux_to_dose_coefficients.json`. Citation in `SOURCES.md`: ICRP Publication 116, Annals of the ICRP 40(2-5), 2010, doi:10.1016/j.icrp.2011.10.001, Annex A Table A.1 (photons) and Table A.5 (neutrons).
- Fallback: ICRP-74 (1996) AP, used only if ICRP-116 is unavailable.

ANSI flux-to-dose coefficients are not implemented in committed `physics/neutronics/shielding.py`.

Unit conversion recorded in `SOURCES.md`: `dose_rate [Sv/h] = flux [particles/(cm^2*s)] * coefficient [pSv*cm^2] * 1e-12 [Sv/pSv] * 3600 [s/h]`.

Photon-transport runs disable multipole as described in Section 2 and record `wmp_disabled_reason`.

## 4. M4 thermal-hydraulics

M4 implements full-core 3D thermal-hydraulics from the M4-T03 mesh through the M4-T13 solver. Correlation approval is recorded in `docs/M4_Correlation_Approval_Record.md`. Staged records are in `data/thermal_hydraulics/approved_correlations.json`.

The six coolant regimes simulated by the M4-T13 solver are:

| Regime | Coolants / path | Ticket document |
| --- | --- | --- |
| Water / LWR single-phase | H2O, D2O forced convection | `docs/M4_T05_Forced_Convection.md` |
| Liquid metal | Na, Pb, LBE, NaK-78 | `docs/M4_T06_Liquid_Metal.md` |
| Molten salt | FLiBe, FLiNaK; FLiBe-UF4 refused | `docs/M4_T07_Gas_and_Molten_Salt_Regimes.md` |
| Gas-cooled | He, CO2/sCO2; pebble-bed channels | `docs/M4_T07_Gas_and_Molten_Salt_Regimes.md` |
| Boiling two-phase | H2O boiling channels | `docs/M4_T08_Two_Phase_Boiling_Channels.md` |
| Natural / mixed circulation | Closed-loop buoyancy balance and mixed convection | `docs/M4_T09_Natural_and_Mixed_Circulation.md` |

### 4.1 Mesh, properties and thermophysical registry

- Full-core 3D TH mesh, channel map and OpenMC-to-TH power mapping: `physics/thermal_hydraulics/mesh.py`, `physics/thermal_hydraulics/power_mapping.py`, `docs/M4_T03_TH_Mesh_and_Power_Mapping.md`.
- Coolant properties for H2O, D2O, He, CO2/sCO2, Na, Pb, LBE, NaK-78, FLiBe and FLiNaK: `physics/thermal_hydraulics/coolant_properties.py`, `docs/M4_T04_Coolant_Properties.md`. H2O uses CoolProp 8.1.0 `IF97::Water` (IAPWS-IF97) as primary, with CoolProp `Water` (IAPWS-95) as cross-check and fallback (`SOURCES.md`).
- Thermophysical registry: `physics/materials/thermophysical_registry.py`, `docs/M4_T02_Thermophysical_Registry.md`. Unavailable models raise `SourceCoefficientsUnavailableError`. FLiBe-UF4 models stay `source_coefficients_unavailable`. Pure FLiBe values are not substituted. Hastelloy-N `hastelloy_n_ornl_k` and `hastelloy_n_ornl_cp` stay `source_coefficients_unavailable`.

### 4.2 Single-phase forced convection, liquid metal, gas and molten salt

Water / LWR (`docs/M4_T05_Forced_Convection.md`):

- H1 laminar Nusselt numbers, H2 Gnielinski (1976, Int. Chem. Eng. 16(2):359-368) as primary turbulent-pipe correlation, linear H1-H2 blending across `2300 < Re < 3000`, H3 Dittus-Boelter cross-check, H4 Weisman (1959, Nucl. Sci. Eng. 6(1):78-79) rod-bundle multiplier.
- Friction: F3 Churchill (1977), F4 Subbotin et al. (1972), Cheng-Todreas (1986) bare-rod bundle friction replacing Presser (1967), F8 Idelchik (1994) form losses.
- Parallel-channel equal-pressure-drop flow distribution.

Liquid metal (`docs/M4_T06_Liquid_Metal.md`):

- L1 Mikityuk (2009, Nucl. Eng. Des. 239(4):680-687)
- L2 Skupinski, Tortel and Vautrey (1965, Int. J. Heat Mass Transfer 8:937)
- L3 Seban and Shimazaki (1951, Trans. ASME 73:803)
- Cheng-Todreas wire-wrapped friction with Rehme (1973, Nucl. Technol. 17(1):15-23) cross-check

Gas and molten salt (`docs/M4_T07_Gas_and_Molten_Salt_Regimes.md`):

- Gas: H1/H2/H4 with CoolProp Helium and CarbonDioxide; variable-property correction `(T_b/T_w)^0.5` when `T_w/T_b > 1.2`; near-critical CO2 flag band. Jackson (2002) near-critical CO2 evaluation remains refused because the formula was not staged (`SOURCES.md`).
- Molten salt: H1/H2 with ORNL/TM-2006/12 FLiBe and FLiNaK properties; Sieder and Tate (1936, Ind. Eng. Chem. 28(12):1429-1435); Poppendiek adiabatic laminar internal generation `T_w - T_b = q''' R^2 / (16 k)`.
- Pebble beds: Wakao, KTA 3102.2, Gnielinski packed-bed, KTA 3102.3, Ergun (1952, Chem. Eng. Prog. 48(2):89-94). Reynolds number uses superficial velocity.

### 4.3 Boiling two-phase channels

`docs/M4_T08_Two_Phase_Boiling_Channels.md`. Implemented for H2O:

- Bergles and Rohsenow (1964, J. Heat Transfer 86(3):365-372) onset of nucleate boiling
- Thom et al. (1965, Proc. Inst. Mech. Eng. 180(3C):226-246) subcooled boiling
- Chen (1966, Ind. Eng. Chem. Process Des. Dev. 5(3):322-329) saturated boiling, CTF Theory Manual 4.4 form
- Saha-Zuber onset of significant void, RELAP5/CTF form; original 1974 ranges were not retrieved
- Chexal-Lellouche void fraction from EPRI NP-3989-SR Revision 1 (September 1986), approved for vertical LWR steam-water boiling channels
- Friedel (1979) two-phase friction from IAEA (2024) Sodium Coolant Handbook Eqs. (571)-(575)

D2O boiling heat transfer, D2O void fraction and D2O two-phase pressure drop are refused. HEM is not used for buoyancy. Non-vertical two-phase channels that use vertical-only correlations are flagged `out_of_validity_range` (`docs/M4_T13_Full_Core_3D_TH_Solver.md`).

### 4.4 Natural and mixed circulation

`docs/M4_T09_Natural_and_Mixed_Circulation.md`. Closed-loop residual balances buoyancy, pump head, friction, form losses and acceleration. Mixed convection uses `Ri = Gr / Re^2` with the approved Churchill (1977) combination.

Astra approved the IAEA-TECDOC-1474 Annex 13 scoped criterion on 29 December 2026 (`docs/M4_Correlation_Approval_Record.md` Section 9.2):

- Database: single-phase uniform-diameter loops, `D = 6-40 mm`, `H = 0.38-2.3 m`
- Regime: wholly laminar (every segment `Re <= 2300`) or wholly turbulent (every segment `Re >= 4000`)
- Check: coupled solver Reynolds number agrees with Annex 13 Eq. (20) or Eq. (21) within 2 percent
- Inside that scope, and when the solver satisfies the criterion, `unvalidated_loop_solver` is lifted
- Transition, two-phase, non-uniform-diameter, and out-of-database loops remain `unvalidated_loop_solver=True` and `not_usable_for_final_margins=True`

The 2 percent bound is the approved criterion. It is not a published Annex 13 or BARC tolerance. BARC/2001/E/034 Table A-3.4 scatter is reported separately and is not the pass/fail set.

### 4.5 Fuel-pin conduction and gap (M4-T10)

`docs/M4_T10_Radial_Conduction_and_Gap.md`. Radial fuel and clad conduction solves `(1/r) d/dr (r k dT/dr) + q''' = 0` by cell-centred finite volumes with temperature-, burnup- and porosity-dependent conductivity from the M4-T02 registry. Constant conductivity is not used in production solves.

Gap conductance follows CTF Theory Manual 4.4 Section 11.2: `h_gap = h_gas + h_contact + h_rad`. Gap width follows cited thermal expansion. Bonded metallic fuel uses bond conductivity directly. TRISO particles use spherical finite volumes through kernel, buffer, IPyC, SiC and OPyC. Missing gap fill-gas state blocks gap conductance (`physics/thermal_hydraulics/inputs.py`).

### 4.6 CHF, DNBR and MCPR (M4-T11)

`docs/M4_T11_CHF_DNBR_MCPR.md`. Implemented methods:

- 2006 Groeneveld look-up table, 24 pressures x 21 mass fluxes x 23 qualities = 11592 entries, trilinear interpolation, correction factors K1-K8. Primary literature: Groeneveld et al. (2007), Nuclear Engineering and Design 237(15):1909-1922. Complete table: Groeneveld (2019), NUREG/KM-0011 Appendix C. Interpolation reference: Feldman (2014), ANL/GTRI/TM-14/1.
- W-3 PWR cross-check from CTF Theory Manual 4.4 Eqs. (544)-(549), approved record C2-W3-TONG-1967, Tong (1967, J. Nucl. Energy 21(3):241-248). Leading coefficient 2.022 is the value printed in CTF Eq. (544).
- DNBR(z) and MDNBR on every pin. Channel CPR by bisection until minimum DNBR = 1. MCPR as the minimum channel CPR for BWR, RBMK and RBMK-1000.
- D2O CHF by approved fluid-to-fluid matching groups; D2O CHF is not usable for final margins.
- Built-in cited limits only. Free numeric entry is rejected. `LIMIT-DNBR-DEFAULT`: DNBR >= 1.30, warning below 1.50. `LIMIT-MCPR-DEFAULT`: MCPR >= 1.20, warning below 1.30. These MCPR numerals are Rev 5 defaults. GE BWR/4 two-loop safety limit MCPR 1.07 is kept separate.

Biasi and CISE-4 CHF correlations are not present in committed `physics/thermal_hydraulics/chf.py` or in `SOURCES.md`. They are not implemented methods in this repository.

### 4.7 Thermal limits and MWt bounds (M4-T12, M4-T16)

- Built-in cited 3-tier read-only thermal limits: `data/thermal_hydraulics/limits/thermal_limits.json`, `docs/M4_T12_Thermal_Limits_and_Margins.md`. Percent margin uses temperatures in Kelvin. Missing cited Normal Operating or DBA values are recorded as data gaps.
- Calculated `max_operating` and `max_safe` MWt bounds: `physics/power_conversion/mwt_bounds.py`, `physics/coupling/mwt_eval.py`, `docs/M4_T16_MWt_Bounds.md`. The user selects only `max_operating` or `max_safe` and coupling mode `one_way` (default) or `two_way`. Numeric MWt overrides are rejected.

### 4.8 Full-core 3D TH solver (M4-T13)

`physics/thermal_hydraulics/solver.py`, `docs/M4_T13_Full_Core_3D_TH_Solver.md`. `solve_full_core_th` distributes flow, solves every channel with the matching regime, optionally runs M4-T10 conduction, evaluates CHF/DNBR/MCPR on water channels, applies M4-T12 limits, and writes `th_summary`.

Gravity is configurable:

- `gravity_direction`: 3-component vector in core coordinates, default `(0, 0, -1)`
- `inclination_from_vertical_deg`: `[0, 180]`, default `0`
- optional per-channel inclination override

The hydrostatic scale is `-g_hat · channel_axis`. Horizontal two-phase flow-regime physics is not added.

Boiling-channel pressure drop includes two-phase acceleration from MIT OCW 22.06 Fall 2010 Eq. (2) and declared form losses from Eq. (5). Worker lifecycle: `physics/worker/th_runner.py`.

### 4.9 OpenMC-TH Picard coupling (M4-T14)

`physics/coupling/picard.py`, `docs/M4_T14_OpenMC_TH_Picard_Coupling.md`. Each iteration runs OpenMC, maps power, runs the M4-T13 solver, maps the 3D TH field onto OpenMC distributed-cell instances, and applies the approved temperature treatment.

Approved Picard criteria (`PICARD-CONVERGENCE-CRITERIA`):

| Criterion | Approved value |
| --- | --- |
| `epsilon_P` | `max(0.01, 2.0 * median_sigma_P_rel)`, hard ceiling 0.05 |
| `epsilon_T_fuel` | 5.0 K |
| `epsilon_T_coolant_clad` | 1.0 K |
| k-eff guard | `abs(k_n - k_(n-1)) <= max(2.0 * sqrt(s_n^2 + s_(n-1)^2), 2.0e-4)` |
| consecutive iterations | 2 |
| iteration cap | 15; hitting the cap sets Unverified |
| under-relaxation | `omega = 0.5` for boiling/high-void cores or sign-flip oscillation; `omega = 1.0` for single-phase cores |

Axial TH zones that are not separate OpenMC cells are recorded as `feedback_spatial_resolution = "per_instance_radial; axial_limited_to_existing_cell_discretization"`.

### 4.10 Decay heat (M4-T15)

`physics/thermal_hydraulics/decay_heat.py`, `docs/M4_T15_Decay_Heat.md`. Model ID `ans_5_1_2005`. Standard implemented: ANSI/ANS-5.1-2005. The 23-group tables are the public ANSI/ANS-5.1-2005 values reproduced in NRC Draft Regulatory Guide DG-3050 (ADAMS ML16139A215). G(t) for cooling time below 1e4 s is RELAP-7 Theory Manual INL/EXT-14-31366 Revision 3, Section 10.2, Equation (931).

This implementation is labeled 2005. No coefficient, function, model ID or result string is labeled as the later edition. ANSI/ANS-5.1-2014 additions (explicit Cs-134 treatment for cooling time at or above 1e4 s, and other-actinide terms) are not included. U-239/Np-239 constants, Gmax(t) and 2005 uncertainty tables are `source_coefficients_unavailable`.

### 4.11 Power conversion (M4-T17)

`physics/power_conversion/`, `docs/M4_T17_Power_Conversion.md`. The user selects the thermodynamic cycle first, then the working fluid. CoolProp 8.1.0 / IAPWS-IF97 real-fluid states are used. Missing efficiency, effectiveness, pinch, pressure drop, roughness, U or auxiliary load raises `MissingPowerConversionInputError`. Thermal power is the calculated MWt.

Supported cycles (`data/power_conversion/cycle_fluid_compatibility.json`):

| Cycle | Compatible working fluids |
| --- | --- |
| `rankine_steam` | H2O |
| `brayton_gas` | He, CO2 |
| `brayton_sco2_simple` | CO2 |
| `brayton_sco2_recuperated` | CO2 |
| `combined_indirect` | working fluid H2O, He or CO2; primary fluid any M4-T04 coolant except FLiBe-UF4 |

Approved component equations include isentropic turbine and pump/compressor enthalpy relations, recuperator effectiveness with pinch check, condenser/cooler energy balance, and Darcy-Weisbach pipe pressure drop with Churchill friction and Idelchik form losses. Balje n_s-d_s, ASME PTC 6, and Dostal, Driscoll and Hejzlar (2004, MIT-ANP-TR-100) scaling remain `source_coefficients_unavailable`.

### 4.12 CFD slot (M4-T18)

`docs/M4_T18_CFD_Ignore_Toggle_and_SolverAdapter.md`. v2.0 ships no 3D turbulent CFD solver. The reserved `SolverAdapter` registry stays empty. `cfd_ignore_toggle` defaults to `True` when omitted. Full CFD is reserved for later work.

### 4.13 Air Brayton working fluid (M5-T13)

M5-T13 adds Air to the gas Brayton path. Cycle properties use CoolProp 8.1.0 fluid name `Air` (pseudo-pure Helmholtz EOS). The runtime CoolProp citation key is `Lemmon-JPCRD-2000`. Implementation: `physics/power_conversion/air_properties.py` and `physics/power_conversion/properties.py`. Compatibility record: `data/power_conversion/cycle_fluid_compatibility.json`. Air is not added to Rankine, sCO2, combined/indirect, Combined Cycle or ORC paths.

### 4.14 ORC working fluids on the Rankine path (M5-T14)

M5-T14 adds CoolProp real-fluid ORC working fluids `R245fa`, `Toluene`, `Isopentane` and `n-Pentane` to `rankine_steam`. Implementation: `physics/power_conversion/orc.py` and `physics/power_conversion/properties.py`. Compatibility record: `data/power_conversion/cycle_fluid_compatibility.json`. Runtime CoolProp `BibTeX-EOS` keys: `Akasaka-JPCRD-2015-R245fa`, `Lemmon-JCED-2006` (Toluene and Isopentane) and `Thol-FPE-2019-alkanes-pentane`. Ideal-gas and constant-cp shortcuts are not used. ORC fluids are rejected for Brayton, sCO2 and combined/indirect paths. Combined Cycle is not built. Water Rankine results are unchanged. An optional ORC recuperator is not modeled. Cited thermal decomposition limits are `not_provided`; CoolProp `Tmax` is the high-temperature fence.

### 4.15 True Combined Cycle (M5-T15)

M5-T15 adds `combined_cycle`: Brayton topping, counterflow HRSG, Rankine bottoming. Implementation: `physics/power_conversion/combined_cycle.py`, with cycle dispatch in `physics/power_conversion/solver.py` and pair selection in `physics/power_conversion/selection.py`. The option is distinct from `combined_indirect`. Topping fluids are `He`, `CO2` and `Air`. Bottoming fluids are `H2O` and the M5-T14 ORC fluids. Both HRSG streams use CoolProp real-fluid properties. Pinch and approach are required cited inputs. The HRSG profile is discretized into economizer, evaporator and superheater zones, and the minimum temperature difference is checked along the whole profile. Pinch violation, temperature crossover, exhaust colder than the bottoming inlet, missing pinch or approach, and out-of-range states fail closed. Combined Cycle results are pending Nuclear engineer milestone review. The HRSG handbook citation is `verify upstream`.

## 5. Related documents

- `docs/ASSUMPTIONS.md`
- `docs/DEVELOPER_GUIDE.md`
- `SOURCES.md`
- `docs/M4_Correlation_Approval_Record.md`
- `docs/M2_Milestone_Report.md`
- `docs/M3_Milestone_Report.md`
- `docs/M4_Milestone_Report.md`
- `docs/ENVIRONMENT_LOCK.md`

## 6. M5-T29 radial-layer resolution

Radial layers used by pre-run, the OpenMC model builder, shielding, reactivity coefficients, coupling, and optimizers are resolved by `physics/geometry/radial/resolve.py`. `hierarchy.radial_layers` is canonical. A legacy `radial_stack` is accepted when hierarchy layers are absent. Hierarchy-only stacks take `core_outer_radius_cm` from `resolve_core_outer_radius_cm`. This ticket changes plumbing only; no physics correlation, material value, or nuclear-data setting is changed.
