# Nuclear Engineer Gate 1 (M2-T19) and M2-T20 Sign-Off Record

Recorded by: Reactor Sim v2 Builder
Reviewer: Nuclear engineer (read-only physics and provenance review)
Date of sign-off: December 18, 2026
Branch: ticket/M2-T22 (based on ticket/M2-T20-g1, commit 59d51da)
Reviewed packages: /workspace/rsq-comms/materials-m2-review/ (70 material catalog and isotopics preset JSON files at commit f9a3b11, plus python_correlations/) and M2_T20_Geometry_Feasibility_Report.md (commit 59d51da)

## Verdict

APPROVED. Nuclear engineer granted the written Gate 1 (M2-T19) physics and provenance sign-off and the M2-T20 geometry feasibility sign-off on December 18, 2026. The earlier Gate 1 audit had returned CHANGES REQUESTED for three blocking physics bugs (B1, B2, B3), which were fixed on ticket/M2-T19 (commit f9a3b11) together with the FLiNaK, LBE, and U-234 alignments before this re-review.

## Verbatim written sign-off from Nuclear engineer (December 18, 2026)

> **APPROVED — Written Gate 1 (`M2-T19`) Physics & Provenance Sign-Off and `M2-T20` Geometry Feasibility Sign-Off granted.**
>
> Audited all three staged packages strictly read-only (zero files or `__pycache__` artifacts created/modified; `sha256sum -c SHA256SUMS.txt` 70/70 OK in `materials-m2-review/` and 3/3 OK in `python_correlations/` before and after):
>
> 1. **70 Material Catalog & Isotopics Preset JSONs (`M2-T19`, commit `f9a3b11`):**
>    - 70/70 Draft 2020-12 + `FormatChecker` valid (0 errors).
>    - **B1 verified:** `coolants/d2o.json`, `moderators/d2o.json`, `reflectors/d2o.json` use `"nuclide": "H2"` (`20.1133 wt%`).
>    - **B2 verified:** all 4 graphite files use lowercase `"c_Graphite_10p"` / `"c_Graphite_30p"` in both `.table` and `.provenance.value`.
>    - **B3 verified:** all 6 `h2o.json` / `d2o.json` files use `nominal_temp_K = 298.15 K`, matching CoolProp IAPWS-95 within `0.005%` (H2O) and `0.006%` (D2O).
>    - **Alignments verified:** `flinak.json` (ORNL/TM-2006/12 Table 4), `lbe.json` (OECD-NEA 2015 Eq. 2.30), and `fresh_enriched_u_correlation.json` (`[0.711, 20.0]` wt% verified LEU/HALEU range).
>    - Cleared to update `verified_by` to record Nuclear engineer's Gate 1 (`M2-T19`) sign-off and record sign-off in `docs/`.
>
> 2. **Python Correlation Registry (`density.py`, `thermophysical.py`, `sab.py`):**
>    - `density.py`: 45/45 unique `correlation_id`s across 67/67 materials registered; 201/201 `[T_min, T_nom, T_max]` evaluations finite, positive, monotonic; max `T_nom` deviation vs `nominal_density_g_cm3` is `0.1506%` (`co2_sco2.json`, all other 66 `<= 0.094%`); all 4 out-of-bounds policies verified.
>    - `thermophysical.py`: all 5 core M2 models (`UO2`, `Zircaloy-4`, `SS316`, CoolProp 4 fluids, `LBE`) verified across full T ranges with accurate SI units.
>    - `sab.py`: 11/11 unique ENDF/B-VIII.0 `S(alpha,beta)` tables (including secondary tables for `BeO`, `YH2`, `ZrH`) resolve cleanly and raise `MissingThermalScatteringError` when absent (no free-gas fallback).
>    - **Non-blocking M3/M4 watch items:** wire and stage remaining JSON `thermal_conductivity_model` / `specific_heat_model` / `viscosity_model` IDs before M4 T-H coupling uses them; add the remaining two `cp(T)` integral terms (`+1.25e-5/3*(T^3 - T_ref^3)` and `+4.56e5*(1/T - 1/T_ref)`) to `lbe_oecd_nea_2015_state` `h(T)` before M4 (~0.5% at 1100 K).
>
> 3. **`M2-T20` Geometry Feasibility (`M2_T20_Geometry_Feasibility_Report.md`, commit `59d51da`):**
>    - **APPROVED.** AP1000, RBMK-1000, and BWR/4 Mk1 fixtures are cleanly isolated (`user_visible: false`, unreachable from UI/Design Library), and the `G1` annular-channel overlap fix (`[r_in, r_out]` shell check, 0 overlap errors) is geometrically and physically sound.
>    - **Non-blocking M3/M4 geometry notes:** prioritize **G2** (`interior_fill` coolant inside RBMK annular pressure-tube bore) before running RBMK neutronics, followed by **G4/A2** (cylindrical clipping of rectangular lattices) and **B1/B4** (BWR bottom-entry blades and square-annulus channel box wall).
>
> Signed off by Nuclear engineer for Gate 1 (`M2-T19`) and `M2-T20`.

## Sign-off summary

| Item | Result |
|---|---|
| 70 material catalog and isotopics preset JSON files | 70/70 Draft 2020-12 + FormatChecker valid (0 errors) |
| materials-m2-review/ SHA-256 | 70/70 OK before and after the read-only audit |
| python_correlations/ SHA-256 | 3/3 OK before and after the read-only audit |
| B1 heavy water | Verified: coolants/d2o.json, moderators/d2o.json, reflectors/d2o.json use "nuclide": "H2" (20.1133 wt%) |
| B2 porous graphite S(alpha,beta) | Verified: all 4 graphite files use lowercase "c_Graphite_10p" / "c_Graphite_30p" in both .table and .provenance.value |
| B3 H2O and D2O nominal state | Verified: all 6 h2o.json / d2o.json files use nominal_temp_K = 298.15 K, matching CoolProp IAPWS-95 within 0.005% (H2O) and 0.006% (D2O) |
| FLiNaK alignment | Verified: flinak.json cites ORNL/TM-2006/12 Table 4 |
| LBE alignment | Verified: lbe.json cites OECD-NEA 2015 Eq. 2.30 |
| U-234 correlation range | Verified: fresh_enriched_u_correlation.json verified LEU/HALEU range [0.711, 20.0] wt% |
| density.py | 45/45 unique correlation_ids across 67/67 materials; 201/201 [T_min, T_nom, T_max] evaluations finite, positive, monotonic; max T_nom deviation 0.1506% (co2_sco2.json, all other 66 <= 0.094%); all 4 out-of-bounds policies verified |
| thermophysical.py | 5/5 core M2 models (UO2, Zircaloy-4, SS316, CoolProp 4 fluids, LBE) verified across full T ranges with accurate SI units |
| sab.py | 11/11 unique ENDF/B-VIII.0 S(alpha,beta) tables verified, raising MissingThermalScatteringError when absent (strict no-free-gas-fallback blocking) |
| M2-T20 geometry feasibility | APPROVED: AP1000, RBMK-1000, and BWR/4 Mk1 fixtures cleanly isolated (user_visible: false); G1 annular [r_in, r_out] overlap fix approved |

## Action taken after sign-off (M2-T22)

Nuclear engineer cleared the update of `verified_by` to record the Gate 1 (M2-T19) sign-off. On ticket/M2-T22 the top-level `verified_by` field of all 67 material catalog JSON files under data/materials/ (fuels 12, clad_structure 15, moderators 9, coolants 10, absorbers 9, reflectors 12) was changed from "Reactor Sim v2 Builder (source-verified against cited table; staged for Nuclear engineer M2-T19 sign-off)" to "Nuclear engineer (Gate 1 M2-T19 sign-off, 2026-12-18)". No other value in any record was changed. The 3 isotopics preset files carry property-level provenance without a top-level `verified_by` field and were left unchanged. The /workspace/rsq-comms/materials-m2-review/ package and its SHA256SUMS.txt were re-synced afterwards.

## Non-blocking M3/M4 watch items from Nuclear engineer

1. Wire and stage the remaining JSON `thermal_conductivity_model` / `specific_heat_model` / `viscosity_model` IDs in the Python correlation registry before M4 thermal-hydraulics coupling uses them.
2. Add the remaining two `cp(T)` integral terms (`+1.25e-5/3*(T^3 - T_ref^3)` and `+4.56e5*(1/T - 1/T_ref)`) to `lbe_oecd_nea_2015_state` `h(T)` before M4 (about 0.5% at 1100 K).
3. Geometry: prioritize G2 (`interior_fill` coolant inside the RBMK annular pressure-tube bore) before running RBMK neutronics, followed by G4/A2 (cylindrical clipping of rectangular lattices) and B1/B4 (BWR bottom-entry blades and square-annulus channel box wall).
