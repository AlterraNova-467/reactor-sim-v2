# Assumptions, Range Fences and Deferred Items

Ticket: M5-T04 (Track A, non-UI M6 engineering documentation)
Governing sources: Rev 5 Sections 0.2, 0.5 and 4.2 M6; `AGENTS.md`
Implementation sources: committed `physics/**`, `SOURCES.md`, `docs/M4_Correlation_Approval_Record.md`, `docs/M4_Milestone_Report.md`, and `docs/M4_T*_*.md`
Date: 2026-12-30

This file records approved modeling assumptions, range fences, validity flags and deferred items. It does not invent values. When a cited source is unavailable, evaluation is refused or flagged as recorded below.

Hard UI Gate: `USER_GUIDE.md` is pending Track B UI and is not written here.

## 1. Global rules

- Zero placeholders. Missing required physics data, material properties or correlations block the run.
- Out-of-range handling (`docs/M4_Correlation_Approval_Record.md` item 2): evaluate with the cited expression, flag `out_of_validity_range` naming correlation, variable, value and cited range, and set `usable_for_final_margins = False` where applicable. No silent clamping.
- Unavailable coefficients: refuse evaluation. FLiBe-UF4 properties stay blocked. Pure FLiBe values are never substituted. Hastelloy-N stays `source_coefficients_unavailable` until ORNL-TM-871 table values can be verified (`docs/M4_T02_Thermophysical_Registry.md`).
- Blank cells stay void. Placeholder materials, including boric acid, are never inserted into the physics model.
- Geometry is checked before every run. Invalid geometry blocks the run. Silent auto-adjust is not used.
- `accuracy_tier` is `screening` or `verification`. Results are never silently upgraded (`physics/neutronics/accuracy_tier.py`).

## 2. M4-T09 natural-circulation loop solver

Source: `docs/M4_T09_Natural_and_Mixed_Circulation.md`, `docs/M4_Correlation_Approval_Record.md` Section 9.2. Astra formal approval: 29 December 2026.

Verified scope:

- Single-phase uniform-diameter loops inside the IAEA-TECDOC-1474 Annex 13 database
- `D = 6-40 mm`
- `H = 0.38-2.3 m`
- Wholly laminar (every segment `Re <= 2300`) or wholly turbulent (every segment `Re >= 4000`)
- Coupled solver Reynolds number agrees with Annex 13 Eq. (20) or Eq. (21) within 2 percent
- `N_G` from Eq. (23); friction factor is Churchill (1977) at the correlation Reynolds number, iterated to consistency

Inside that verified scope, and when the coupled solver satisfies the criterion, `unvalidated_loop_solver` is lifted.

Remain fenced with `unvalidated_loop_solver=True` and `not_usable_for_final_margins=True`:

- Transition-regime loops
- Two-phase natural circulation
- Non-uniform-diameter loops
- Loops outside `D = 6-40 mm` or `H = 0.38-2.3 m`

The 2 percent bound is the approved criterion. It is not a published Annex 13 or BARC tolerance. BARC/2001/E/034 Table A-3.4 scatter remains a recorded experimental comparison and is not the pass/fail set.

Additional recorded assumptions from the BARC comparison, used only for that logged check:

- Loop pressure logged as 101325 Pa because the source states only near-atmospheric
- Relative roughness logged as `eps/D = 0` because glass-tube roughness is not tabulated
- Fig. A-1.4 coordinates were not readable; heater and cooler placement uses the published `Delta zc` and is logged

Churchill and Chu (1975) and Churchill (1977) AIChE J. 23(1):10-16 original papers were not retrieved. Implemented expressions are labeled secondary transcriptions.

## 3. M4-T08 Chexal-Lellouche and boiling fences

Source: `docs/M4_T08_Two_Phase_Boiling_Channels.md`, `docs/M4_Correlation_Approval_Record.md` Section 9.1. Astra formal approval: 29 December 2026.

- Chexal-Lellouche implemented source: EPRI NP-3989-SR Revision 1 (September 1986)
- Approved for vertical LWR steam-water boiling channels
- The 1992 journal paper Nucl. Technol. 98:116-130 was not retrieved and is not claimed for the implemented equations
- After the 29 December 2026 sign-off, `approval_record_citation_mismatch_pending_signoff` is lifted for vertical LWR steam-water evaluations
- Every Chexal-Lellouche evaluation still cites EPRI NP-3989-SR Revision 1 (1986)
- Later RELAP5 modifications are not used

Remain fenced:

- D2O boiling heat transfer, D2O void fraction and D2O two-phase pressure drop are refused
- Saha-Zuber (1974) numeric validity ranges were not retrieved. Every OSV evaluation carries that unavailability and is not usable for final margins
- Chen original pressure range is 0.055-3.48 MPa. Pressures between 3.48 MPa and 7.0 MPa are evaluated and flagged `out_of_validity_range` against the original Chen range. Pressures above 7.0 MPa are `unverified_range_extension` and are not usable for final margins
- Subcooled flow quality after onset of significant void has no approved relation. Void fraction and Friedel pressure drop are refused in that region
- Non-vertical two-phase channels that use vertical-only correlations (Chexal-Lellouche void fraction, Churchill-Chu natural convection, and Groeneveld K7 at intermediate tilt) are flagged `out_of_validity_range` and are not usable for final margins (`docs/M4_T13_Full_Core_3D_TH_Solver.md`)
- Horizontal two-phase flow-regime physics is not added
- Countercurrent Chexal-Lellouche C3 requires the EPRI CCFL construction, which is not evaluated

## 4. M4-T15 decay heat

Source: `docs/M4_T15_Decay_Heat.md`, `docs/M4_Correlation_Approval_Record.md` Section 7. Owner decision: 28 December 2026.

- Implemented standard: ANSI/ANS-5.1-2005
- Model ID: `ans_5_1_2005`
- 23-group tables: ANSI/ANS-5.1-2005 as reproduced in NRC DG-3050, December 2016, ADAMS ML16139A215, Table 1
- Recoverable energy per fission: DG-3050 Table 2
- G(t) for `t < 1e4 s`: RELAP-7 Theory Manual, INL/EXT-14-31366 Revision 3, Section 10.2, Equation (931)
- The implementation is labeled 2005. No coefficient, function, model ID or result string is labeled as the later edition

Flagged missing 2014-standard additions:

- Explicit Cs-134 treatment for cooling time at or above 1e4 s
- Other-actinide terms used for long spent-fuel cooling

Results with cooling time at or above 1e4 s carry `later_standard_additions_not_included` and `usable_for_final_margins` False.

`source_coefficients_unavailable` (evaluation refuses):

- U-239 and Np-239 constants
- Gmax(t) for cooling time at or above 1e4 s
- Fission-product one-sigma uncertainty tables

Because those terms are unavailable, every result from this model sets `usable_for_final_margins` to False.

Non-LWR reactor types are evaluated and flagged `lwr_only_applicability`, with `usable_for_final_margins` False.

## 5. Other approved M4 fences

These items are recorded in `SOURCES.md` and the named ticket documents.

| Item | Fence | Source |
| --- | --- | --- |
| FLiBe-UF4 properties and Nusselt evaluation | Refused; pure FLiBe values are not substituted | `SOURCES.md`, `docs/M4_T07_Gas_and_Molten_Salt_Regimes.md` |
| Jackson (2002) near-critical CO2 | Evaluation refused; formula was not staged | `SOURCES.md` |
| Hastelloy-N conductivity and specific heat | `source_coefficients_unavailable` | `docs/M4_T02_Thermophysical_Registry.md` |
| D2O CHF fluid-to-fluid scaling | `usable_for_final_margins = False` | `docs/M4_T11_CHF_DNBR_MCPR.md` |
| Groeneveld quality above 0.9 | Evaluated with the staged table and flagged against the CTF 4.4 printed limit | `docs/M4_T11_CHF_DNBR_MCPR.md` |
| MCPR 1.20 / warning 1.30 | Rev 5 defaults, not a retrieved plant operating limit | `docs/M4_T11_CHF_DNBR_MCPR.md` |
| TRISO SiC catalog 3003 K | Citation incomplete; not usable for final margins | `docs/M4_T12_Thermal_Limits_and_Margins.md` |
| NaK-78 boiling estimate | Never usable for final margins | `SOURCES.md` |
| Fresh UO2 melting 3120 K | Labeled fresh fuel only | `docs/M4_T12_Thermal_Limits_and_Margins.md` |
| Missing Normal Operating / DBA temperature limits | Recorded as data gaps; no replacement limit is invented | `docs/M4_T12_Thermal_Limits_and_Margins.md`, `docs/M4_T16_MWt_Bounds.md` |
| Balje, ASME PTC 6, Dostal 2004 scaling | `source_coefficients_unavailable`; scaling evaluation refuses | `docs/M4_T17_Power_Conversion.md` |
| Picard axial feedback | Axial TH zones that are not separate OpenMC cells are averaged and flagged; not treated as a resolved 3D axial field | `docs/M4_T14_OpenMC_TH_Picard_Coupling.md` |
| Photon transport WMP | `multipole: False` with `wmp_disabled_reason` | `docs/M4_Milestone_Report.md`, `physics/coupling/temperature.py` |
| Material temperatures outside 250-2500 K | Flagged `out_of_validity_range`; not clamped | `docs/M4_T14_OpenMC_TH_Picard_Coupling.md` |

Flag names used by the thermal-hydraulics and coupling paths include `not_usable_for_final_margins` as the boolean field `usable_for_final_margins = False`, and `unvalidated_loop_solver`.

## 6. Neutronics assumptions recorded from M3

- Shannon entropy criterion: `shannon_entropy_stationarity_v1`, approved in M3-T22 (`docs/M3_Milestone_Report.md`, `docs/M3_T22_Review_Outcome.md`)
- 6-sigma criterion: `6 * sigma_k <= 0.0005`
- Production `source_rejection_fraction = 0.001` (`docs/M3_Milestone_Report.md`)
- Two-library sensitivity uses ENDF/B-VIII.0 and ENDF/B-VII.1 after manifest verification
- ICRP-116 (2010) AP is the primary flux-to-dose source; ICRP-74 (1996) AP is the documented fallback only if ICRP-116 is unavailable (`SOURCES.md`)
- M3-T25 weapons-limit enforcement remains `blocked_on_gate_4` (`docs/M3_Milestone_Report.md`, `docs/M4_Milestone_Report.md`)

## 7. Deferred to v2.1 / Later

These items are not implemented as v2.0 physics solvers.

| Item | Status | Source |
| --- | --- | --- |
| Burnup / depletion (`lifetime_vs_enrichment`) | Deferred. `physics/models/depletion_ready.py` is a depletion-ready data model only, strictly optional in v2.0 MVP, with zero placeholder physics values | `physics/models/depletion_ready.py`; Rev 5 Section 2.5 Later |
| Full CFD | Reserved `SolverAdapter` slot. v2.0 ships no 3D turbulent CFD solver. Registry stays empty. No placeholder solver is registered | `docs/M4_T18_CFD_Ignore_Toggle_and_SolverAdapter.md` |
| Transient kinetics | Not implemented in committed M2-M4 physics modules | committed `physics/**` inventory |
| PDF export | Not implemented as a v2.0 documentation product. Plot payloads expose PNG and SVG export formats | `docs/M4_T13_Full_Core_3D_TH_Solver.md`, `docs/M3_Milestone_Report.md` |
| `USER_GUIDE.md` | Pending Track B UI. Hard UI Gate remains active | this ticket; `docs/M4_Milestone_Report.md` |
| Relocation, swelling, creep and elastic deformation | Remain Later | `docs/M4_T10_Radial_Conduction_and_Gap.md` |
| Internal two-phase boiling pinch traverse | Deferred; heat-exchanger pinch is endpoint-only | `docs/M4_T17_Power_Conversion.md` |
| OpenMC nuclide-inventory decay heat for non-LWR / circulating-fuel cases | Named as later work in the M4 approval record item 18 | `docs/M4_Correlation_Approval_Record.md` |

## 8. Related documents

- `docs/PHYSICS_METHODS.md`
- `docs/DEVELOPER_GUIDE.md`
- `SOURCES.md`
- `docs/M4_Correlation_Approval_Record.md`
- `docs/M4_T08_Two_Phase_Boiling_Channels.md`
- `docs/M4_T09_Natural_and_Mixed_Circulation.md`
- `docs/M4_T15_Decay_Heat.md`

## 9. M5-T13 Air Brayton working fluid

Air is accepted only on `brayton_gas`. Combined Cycle and ORC paths remain Post-v2.0 and are not built. Air is not a Rankine or combined-indirect working fluid.

Air properties use CoolProp 8.1.0 `Air` (pseudo-pure Helmholtz EOS, BibTeX-EOS `Lemmon-JPCRD-2000`). Ideal-gas and constant-cp models are not used.

Range fence, queried from CoolProp 8.1.0 `Tmin`, `Tmax` and `pmax`: 59.75 K, 2000.0 K, 2000000000.0 Pa. States outside that fence fail closed with a structured `out_of_validity_range` error. States at or below the CoolProp two-phase/condensation boundary fail closed with a structured `below_condensation_boundary` error.

## 10. M5-T14 ORC Rankine working fluids

M5-T14 adds `R245fa`, `Toluene`, `Isopentane` and `n-Pentane` on the Rankine path only. Combined Cycle remains unbuilt (M5-T15). `combined_indirect` is unchanged. Air and He remain rejected for Rankine. ORC fluids are rejected for Brayton, sCO2 and combined/indirect paths.

The set is the common ORC working-fluid group spanning low-to-moderate source temperatures. No performance claim is recorded.

Properties use CoolProp 8.1.0 Helmholtz EOS backends of those exact names. Ideal-gas and constant-cp models are not used. EOS citation keys are the CoolProp `BibTeX-EOS` strings recorded in `SOURCES.md`.

Range fences are CoolProp `Tmin`, `Tmax` and `pmax`. Critical points are CoolProp `Tcrit` and `pcrit`. Boiler or evaporator pressure at or above `pcrit` fails closed. Supercritical ORC is not modeled. Out-of-range states and pinch or temperature-order violations fail closed with structured errors.

Cited thermal decomposition limits were not available and are recorded as `not_provided`. The CoolProp `Tmax` fence is used. An optional ORC recuperator is not modeled.

## 11. M5-T15 true Combined Cycle

M5-T15 adds `combined_cycle` as a cycle option distinct from `combined_indirect`. The alias `combined` still selects `combined_indirect`.

Reactor heat enters the Brayton topping loop only. Bottoming heat comes only from HRSG recovery of topping turbine exhaust. Topping fluids are `He`, `CO2` and `Air`. Bottoming fluids are `H2O` and the M5-T14 ORC fluids.

HRSG pinch and economizer approach are required cited user inputs. No default is supplied. A cited handbook default was not retrieved, so `efficiency_sources.json` is unchanged. The HRSG handbook citation is `verify upstream`.

The topping loop solved in this ticket is the existing closed Brayton set with the HRSG between the turbine and the cooler. Stack heat rejection is zero for that closed loop. Stack temperature is the HRSG gas outlet temperature.

HRSG pressure drops are required cited inputs. No new loss coefficient is introduced.

Combined Cycle results are pending Nuclear engineer milestone review and are not usable for final margins.

## 12. M5-T29 design schema and radial-layer reconciliation

Canonical radial layers live at `hierarchy.radial_layers`. Hidden feasibility fixtures may still declare a legacy top-level `radial_stack`. Consumers call `physics.geometry.radial.resolve_radial_stack`. Dual declarations that disagree fail closed.

Hierarchy-only designs do not store `core_outer_radius_cm`. The runtime stack derives that radius with `resolve_core_outer_radius_cm` from declared archetype geometry, including a cylindrical clip when one is declared. If the radius cannot be derived, the run is blocked. No default radius is supplied.

A radial layer missing `inner_radius_cm`, `outer_radius_cm`, or `material_id` is blocked at pre-run. Schema drafts may still omit those fields so an incomplete design can be saved.

`archetype_config`, sub-part `origin`, and sub-part `enrichment_wt_pct` are schema fields matching the builder. Design `schema_version` stays `1.0.0` because the additions are optional and existing files remain valid.
