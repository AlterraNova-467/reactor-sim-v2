# Reactor Sim v2 - Milestone 4 (M4) Milestone Report

- **Date:** December 29, 2026 (5:45 PM ET)
- **Prepared by:** V2 Build Foreman
- **Repository:** `https://github.com/AlterraNova-467/reactor-sim-v2`
- **Verified `main` HEAD:** `98315271a09e973a5b1a9638aa47a74f87bc81ab`
- **Milestone scope:** Thermal-Hydraulics, OpenMC-TH Picard Coupling, Decay Heat, MWt Bounds, Power Conversion, CFD Slot, Localhost API/IPC Exposure, Batched Physics Audit (M4-T20), Review Fixes (M4-T21), and Exit Check (M4-T22)
- **Status:** M4-T22 exit check passed on `main`. Ready for Nova milestone sign-off. Hard UI gate remains active (holding before any M5 UI/frontend tickets).

---

## 1. Completed Tickets & Merged Commits

All M4 implementation, review, and polish tickets (M4-T01 through M4-T21, plus M4-T04a) are complete and merged to `main`:

| Ticket | PR | `main` Commit | Summary |
|---|---|---|---|
| M4-T01 - M4-T04 | pre-PR / base | base `main` | Correlation approval record (`docs/M4_Correlation_Approval_Record.md`), thermophysical registry, TH mesh & power mapping, coolant properties |
| M4-T05 | #5 | `123abf7` | Forced convection correlations |
| M4-T06 | #1 | `9d01451` | Liquid metal heat transfer & friction correlations |
| M4-T07 | #7 | `9c44248` | Gas and molten salt regimes |
| M4-T08 | #6 | `81f8b3d` | Two-phase boiling channels |
| M4-T09 | #8 | `eaab1d6` | Natural and mixed circulation loop solver |
| M4-T10 | #4 | `7b902bb` | Radial fuel/gap/clad conduction |
| M4-T11 | #9 | `9115e55` | 2006 Groeneveld CHF LUT, W-3, DNBR/MCPR |
| M4-T04a | #10 | `9a8cadd` | `_LATTICE_TOKEN_RE` fix for block-core world coordinates + regression test |
| M4-T12 | #11 | `a183111` | Built-in cited 3-tier read-only thermal limits and margins + `AGENTS.md` monkeypatch rule |
| M4-T13 | #12 | `ad9901f` | Full-core 3D TH solver across all 6 regimes + configurable gravity direction vector / inclination angle |
| M4-T14 | #13 | `47563a5` | OpenMC <-> 3D TH Picard coupling with OpenMC 0.16 distributed-cell feedback, approval tolerances, and `multipole: False` for `photon_transport=True` |
| M4-T15 | #3 | `d6cad8f` | Decay heat using public ANSI/ANS-5.1-2005 23-group tables (NRC DG-3050), explicitly labeled 2005 with 2014 additions flagged missing |
| M4-T16 | #15 | `37ef873` | Calculated `max_operating` and `max_safe` MWt bounds (`one_way` default / `two_way` Picard, numeric overrides rejected) |
| M4-T17 | #16 | `1a7c378` | MWt-to-MWe power conversion (Rankine, Brayton gas/sCO2, combined/indirect, CoolProp 8.1.0, zero default efficiencies, multiple heat sinks) |
| M4-T18 | #14 | `cd96997` | Per-run `cfd_ignore_toggle` and reserved `SolverAdapter` slot (no placeholder solver) |
| M4-T19 | #17 | `6a513e8` | Pure Rust + TypeScript localhost API and Tauri IPC wiring for M4 results/plots and cancel-discard list (no M5 UI pages) |
| M4-T20 | audit | `/workspace/rsq-comms/M4_T20_Physics_Audit_Report.md` | Read-only Nuclear engineer batched physics audit of all 14 merged tickets + M4-T17 addendum |
| M4-T21b | #18 | `dbcf5c6` | Applied all 11 M4-T17 addendum fixes (multi-heater split enforcement, cycle closure, Carnot bound, cited moisture limit, IHX primary heat capacity, saturated-liquid classification, recuperated pipe placement, multi-sink splitter, docs) |
| M4-T21a | #19 | `9831527` | Applied all M4-T20 TH, natural circulation, limits, decay-heat, and `SOURCES.md` review fixes (coupled power-imposed BARC 18-row solve + IAEA-TECDOC-1474 Annex 13 Eqs. 20/21, boiling acceleration & form-loss dP, Chexal-Lellouche 1986 relabel + flag, Chen >7 MPa flag, Poppendiek `1/16`, MCPR Rev 5 labels, TRISO PyC PNNL-31427, decay-heat `1e4 s` cutoffs, consolidated `SOURCES.md`) |

---

## 2. M4-T22 Exit Check Results (on `main` @ `98315271`)

All M4-T22 commands were run cleanly against fresh clones of `main` (`98315271a09e973a5b1a9638aa47a74f87bc81ab`) on BiggestBlackbox without modifying `/mnt/c/Users/drewm/Projects/Reactor Sim v2`:

| Check | Result | Details |
|---|---|---|
| `cargo test --manifest-path src-tauri/Cargo.toml --locked` | **PASS** | 45 passed, 0 failed, 0 ignored |
| `cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings` | **PASS** | 0 warnings |
| `npm --prefix frontend run build` (`tsc --noEmit && vite build`) | **PASS** | Built cleanly in 1.28s |
| `npm --prefix frontend test` (`vitest run`) | **PASS** | 7 test files, 32 passed, 0 failed |
| `wsl pytest tests physics/tests -n 8` (`nice -n 10`, OpenMC 0.16.0, CoolProp 8.1.0, ENDF/B-VIII.0) | **PASS** | **1051 passed, 1 skipped, 0 failed** in 10m13s (1 skip is cargo-in-WSL check; Rust tests verified natively on Windows above) |
| `wsl ruff check physics tests data` | **PASS** | All checks passed |
| `wsl python data/schema_validator.py` | **PASS** | 79 JSON files scanned; every record carries provenance metadata |
| `wsl python data/nuclear_data/verify_manifest.py` | **PASS** | Manifest verified cleanly |
| Emoji scan (`.py`, `.rs`, `.ts`, `.tsx`, `.json`, `.md`, `.toml`, `.css`, `.html`) | **PASS** | 0 hits |
| Starter templates scan (`*starter*`) | **PASS** | 0 files |
| Reactor Sim v1 code reference scan (`.py`, `.rs`, `.ts`, `.tsx`) | **PASS** | 0 references |

---

## 3. Gate Sign-Offs & Approved Substitutions

- **M4-T01 Correlation Approval:** Recorded in `docs/M4_Correlation_Approval_Record.md` (21-item `M4_TH_Correlations_Proposal.md` with Nuclear engineer's 17 fixes).
- **OpenMC Temperature Method:** Approved `settings.temperature = {'method': 'interpolation', 'multipole': True, 'range': (250.0, 2500.0)}` on ENDF/B-VIII.0; photon/shielding runs set `multipole: False` with explicit `wmp_disabled_reason` in provenance (OpenMC 0.16.0 disallows `multipole: True` with `photon_transport=True`).
- **M4-T15 Decay Heat Reference:** Approved public ANSI/ANS-5.1-2005 23-group tables (NRC DG-3050) as the v2.0 substitute for ANSI/ANS-5.1-2014; labeled explicitly as 2005 with 2014 additions flagged missing.
- **M4-T20 Physics Audit:** Completed read-only by Nuclear engineer (`/workspace/rsq-comms/M4_T20_Physics_Audit_Report.md`, 378 lines including M4-T17 addendum). All P0/P1/P2 fixes applied and verified in M4-T21a (#19) and M4-T21b (#18).

---

## 4. Held Items & Open Issues

1. **Hard UI Gate (Active):** Per Astra's Dec 29 10:59 AM ET directive via Nova, no M5 UI or frontend layout/styling/flow tickets will start until Astra finishes design with V2 UI Designer and V2 UX Designer and gives an explicit green light through Nova.
2. **M3-T25 Hold Status:** M3-T25 remains deferred / blocked on Gate 4 until after v2.0 MVP, per Astra's Dec 28 decision. M3 is treated as closed for v2.0.
3. **M4-T09 Natural-Circulation Loop Solver (`unvalidated_loop_solver=True`):** PR #19 replaced the fixed-Delta-T formulation with the coupled power-imposed steady-state solve on the published BARC/2001/E/034 VHVC full-loop geometry (18 Table A-3.4 rows) plus IAEA-TECDOC-1474 Annex 13 Eqs. (20)/(21) independent check, without tuning K or driving height. The solver intentionally remains flagged `unvalidated_loop_solver=True` and `not_usable_for_final_margins=True` until Nuclear engineer defines and signs off on a post-M4 acceptance criterion.
4. **Fenced Unavailable Primary Sources (Tracked transparently in code & `SOURCES.md`):**
   - Chexal-Lellouche (1992) paper (implemented against EPRI NP-3989-SR Rev. 1, 1986; evaluations carry `approval_record_citation_mismatch_pending_signoff`).
   - Saha-Zuber (1974) validity ranges, Chen 7.0-15.5 MPa printed page (flagged `unverified_range_extension` above 7.0 MPa), Groeneveld et al. (2007) PDF, Savvatimskiy (2003) original, Snead SiC 3003 K page, Jackson (2002), ANSI/ANS-5.1-2005 U-239/Np-239 & 2005 uncertainties, and unreadable BARC Fig. A-1.4 coordinates (published `Delta zc` used and logged).
5. **Repo Docs Commit (Optional / Pending Nova Approval):** This report is staged at `/workspace/rsq-comms/M4_Milestone_Report.md` and `C:\Users\drewm\Projects\Reactor_Sim_v2_Comms\M4_Milestone_Report.md`. Once Nova approves M4 closeout, we can open a tiny doc-only PR to commit `docs/M4_Milestone_Report.md`, `docs/M4_T20_Review_Outcome.md`, and `CHANGELOG.md` to `main`.

---

## 5. Usage Snapshot

- **Plan:** Super (reset Dec 29, 2026 10:25 AM ET; resets Mon Jan 4, 2027 3:40 PM ET)
- **Weekly usage after PR #18, PR #19, and M4-T22 exit check:** **15.6%** (`$3.24` additional credits remaining)
- **Updated in:** `C:\Users\drewm\Projects\Reactor_Sim_v2_Comms\ticket_estimates.json`
