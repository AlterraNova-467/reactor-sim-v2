# Reactor Sim v2 - M2 Milestone Report (Materials Catalog, Nuclear Data & Core Geometry Builder)

Prepared by: Reactor Sim v2 Builder
Supervisor: Nova
Physics and provenance reviewer: Nuclear engineer
Source of truth: /workspace/rsq-builder-spec/Reactor_Sim_v2_Builders_Instructions.pdf (Rev 5 / Builder-Ready)
Date: December 18, 2026
Branch: ticket/M2-T22 (based on ticket/M2-T20-g1, commit 59d51da)
Base: main at e73b184 (Milestone 1 exit record), untouched

## 1. Executive summary

Milestone 2 is implemented on sequential local ticket branches on BiggestBlackbox. The M2 exit check verification suite passes with 0 failures (Section 3). Nuclear engineer granted the written Gate 1 (M2-T19) physics and provenance sign-off and the M2-T20 geometry feasibility sign-off on December 18, 2026; both are recorded in docs/M2_T19_Nuclear_Engineer_Signoff.md, and the top-level verified_by of all 67 material catalog JSON files now records that sign-off.

Two gates remain open, so M2 is not yet merged:
- Gate 4 (M2-T21 weapons-limit proposal): approved by Nova (Sections 1-7 with Nova's answers on Q1-Q4); awaiting Astra's final sign-off.
- Gate 5 (merge): awaiting Nova's approval to fast-forward main to ticket/M2-T22 and push origin/main.

No merge to main and no git push were performed. main and origin/main remain at e73b1848fdcac50cc706693061de61ae43dbe27b.

## 2. Ticket, branch, and commit table (M2-T01 through M2-T22)

History is linear: git log --oneline e73b184..HEAD lists 21 M2 commits before the M2-T22 commit, and every ticket branch tip is an ancestor of ticket/M2-T22.

| Ticket | Branch | Commit | Scope | Status |
|---|---|---|---|---|
| M2-T01 | ticket/M2-T01 | 8e3f1d0 | Close M1 schema and validator watch items W1-W4; job folder listing builder | done |
| M2-T02 | ticket/M2-T02 | 9eedfb4 | Bottom-up modular sub-part model and shared shape interface | done |
| M2-T03 | ticket/M2-T03 | 16db261 | Core Archetype Registry interface; homogeneous cores forbidden | done |
| M2-T04 | ticket/M2-T04 | 724c567 | Square/hex pin lattice and prismatic block archetypes | done |
| M2-T05 | ticket/M2-T05 | 9f3eba1 | Axial features and contiguous OpenMC axial stack | done |
| M2-T06 | ticket/M2-T06 | 895a10e | User-defined control systems and reference control states | done |
| M2-T07 | ticket/M2-T07 | ac5602b | Radial layers out to external building with shielding tally hooks | done |
| M2-T08 | ticket/M2-T08 | 7d34276 | Pebble-bed random packing and concentric rings archetype | done |
| M2-T09 | ticket/M2-T09 | 0191317 | Blank-cell handling, core growth regression, hatch UI | done |
| M2-T10 | ticket/M2-T10 | 0fae1f7 | Mathematical overlap rules and pre-run geometry checks | done |
| M2-T11 | ticket/M2-T11 | f3a1cb8 | Provenance-verified baseline fuels catalog (12 records) | done |
| M2-T12 | ticket/M2-T12 | 8f15fd4 | Provenance-verified clad and structure catalog (15 records) | done |
| M2-T13 | ticket/M2-T13 | f6c7d53 | Provenance-verified moderator, coolant, absorber, reflector catalogs (40 records) | done |
| M2-T14 | ticket/M2-T14 | eb430a1 | Density and thermophysical correlations with validity bounds | done |
| M2-T15 | ticket/M2-T15 | fb2fb10 | Isotopics editor, sum-to-100% validation, cited presets | done |
| M2-T16 | ticket/M2-T16 | 11a7bfc | Automatic S(alpha,beta) attachment and official-library material import | done |
| M2-T18 | ticket/M2-T18 | 71f4ce4 | Automated provenance scan over all shipped catalogs; no-template checks | done |
| M2-T20 | ticket/M2-T20 | ca83dd9 | Pre-M2 geometry feasibility fixtures, tests, and report (AP1000, RBMK-1000, BWR/4 Mk1) | done |
| M2-T17 | ticket/M2-T17 | 4191dfe | Checksum-verified nuclear data manifest for ENDF/B-VIII.0 and ENDF/B-VII.1 | done |
| M2-T19 | ticket/M2-T19 | f9a3b11 | Gate 1 blocking fixes B1-B3 and FLiNaK/LBE/U-234 alignments; Nuclear engineer sign-off | done |
| M2-T20 (G1) | ticket/M2-T20-g1 | 59d51da | Annular block channels checked on true [r_in, r_out] shells; RBMK-1000 has 0 overlap errors | done |
| M2-T21 | (review document only) | none | Non-enrichment weapons-limit proposal, /workspace/rsq-comms/M2_T21_Weapons_Limit_Proposal.md | in_review (awaiting Astra Gate 4 sign-off) |
| M2-T22 | ticket/M2-T22 | branch tip (hash reported in the M2-T22 closeout) | Sign-off record, verified_by update, M2 exit check, milestone report | in_review (awaiting Gate 5 merge approval) |

The commit order differs from ticket numbering because M2-T17 (nuclear data download) completed after M2-T18 and M2-T20.

## 3. M2 exit check verification suite (ticket/M2-T22)

Windows cargo and npm results were produced on Windows against a byte-identical export of the ticket/M2-T22 working tree (all 230 tracked and new files compared with cmp, 0 mismatches), placed at C:\Users\drewm\Projects\rsv2_m2t22_verify. This avoided switching the main Windows checkout, which is on ticket/M2-T18; WSL git reports 87 modified files there, but they are CRLF line-ending noise only (Windows Git with core.autocrlf=true reports that checkout clean, and git diff --ignore-cr-at-eol is empty).

| Check | Command | Result |
|---|---|---|
| Rust tests (Windows) | cargo test --locked -j 2 | PASS, exit 0: 29 passed, 0 failed (lib 0, bin 0, ipc_roundtrip 2, job_folder 3, lifecycle 3, localhost_api 2, path_translation 5, pause_resume 2, resources 3, shutdown_terminates_workers 1, solver_adapter 1, solver_runner 3, wakelock 1, watchdog 1, worker_restart 2, doc-tests 0) |
| Rust lint (Windows) | cargo clippy --locked -j 2 --lib --bins -- -D warnings | PASS, exit 0: 0 warnings |
| Frontend build (Windows) | npm --prefix frontend run build | PASS, exit 0: tsc --noEmit clean, vite build succeeded (40 modules; chunk-size advisory only) |
| Frontend tests (Windows) | npm --prefix frontend test | PASS, exit 0: Vitest 2 files, 10 passed, 0 failed |
| Python lint (WSL) | ruff check physics tests data | PASS, exit 0: All checks passed |
| Schema and provenance scan (WSL) | python data/schema_validator.py | PASS, exit 0: 71/71 JSON files scanned (70 material catalog and isotopics preset files plus data/nuclear_data_manifest.json); provenance scan passed |
| Nuclear data manifest (WSL) | python data/nuclear_data/verify_manifest.py | PASS, exit 0: Manifest verified cleanly |
| Python tests (WSL) | python -m pytest tests physics/tests | PASS, exit 0: 285 passed, 1 skipped, 0 failed |
| Zero-emoji scan | Code point scan of 225 text files (230 tracked and new files, 5 binary skipped) | PASS: 0 emoji hits |
| Zero-v1-reference scan | git grep for the v1 project name (spaced and underscored forms) and the v1 environment path | PASS: 0 references to the v1 project name; 1 documented isolation note in docs/ENVIRONMENT_LOCK.md line 43 stating the pre-existing v1 environment was not modified or reused; no v1 code, data, or environment is used |
| Review package parity | sha256sum -c SHA256SUMS.txt in /workspace/rsq-comms/materials-m2-review/ and byte comparison with data/materials/** | PASS: 70/70 OK, 70/70 parity; python_correlations/ 3/3 OK |

## 4. Gate status (Gate 1 through Gate 5)

| Gate | Requirement | Status |
|---|---|---|
| Gate 1 | Nuclear engineer read-only material catalog sign-off before catalogs merge to main (M2-T19) | SIGNED OFF by Nuclear engineer on December 18, 2026, after B1-B3 fixes and alignments in f9a3b11; recorded in docs/M2_T19_Nuclear_Engineer_Signoff.md; verified_by updated in all 67 material catalog files |
| Gate 2 | Missing physics data gate: stop and report any value not taken from the named sources | VERIFIED: 71/71 JSON files pass the schema and provenance scan with 0 placeholders; Nuclear engineer confirmed 0 placeholders and 0 missing page/table references |
| Gate 3 | Network gate: report nuclear data sources, versions, and sizes to Nova before download (M2-T17) | COMPLETE: Nova approved Option B, ENDF/B-VIII.0 (3.15 GiB) + ENDF/B-VII.1 (1.58 GiB); downloaded, checksum verified, extracted, loaded with OpenMC 0.16.0, tarballs deleted; recorded in data/nuclear_data_manifest.json (4191dfe); verify_manifest.py exit 0 |
| Gate 4 | Weapons-limit proposal approved by Nova and Astra before M2 closes (M2-T21) | APPROVED BY NOVA (Sections 1-7, with answers Q1-Q4); AWAITING ASTRA'S FINAL SIGN-OFF |
| Gate 5 | Merge to main only after automated tests pass and Nova approves | AWAITING NOVA MERGE APPROVAL to fast-forward main to ticket/M2-T22 and push origin/main |

M2-T20 geometry feasibility was also signed off by Nuclear engineer (AP1000, RBMK-1000, and BWR/4 Mk1 fixtures cleanly isolated; G1 annular [r_in, r_out] overlap fix approved).

## 5. M2-T22 changes

- Added docs/M2_T19_Nuclear_Engineer_Signoff.md with Nuclear engineer's verbatim written sign-off.
- Changed the top-level verified_by of all 67 material catalog JSON files under data/materials/ from "Reactor Sim v2 Builder (source-verified against cited table; staged for Nuclear engineer M2-T19 sign-off)" to "Nuclear engineer (Gate 1 M2-T19 sign-off, 2026-12-18)". material.schema.json requires verified_by to be a non-empty string without placeholder tokens, which the new value satisfies. No other record value changed. The 3 isotopics preset files have no top-level verified_by and are unchanged.
- Re-synced /workspace/rsq-comms/materials-m2-review/ and regenerated SHA256SUMS.txt (70/70 parity).
- Added the CHANGELOG.md entry [M2-T22] - 2026-12-18.
- Added this report as docs/M2_Milestone_Report.md.

## 6. Non-blocking M3/M4 watch items from Nuclear engineer

1. Wire and stage the remaining JSON thermal_conductivity_model / specific_heat_model / viscosity_model IDs in the Python correlation registry before M4 thermal-hydraulics coupling uses them.
2. Add the remaining two cp(T) integral terms (+1.25e-5/3*(T^3 - T_ref^3) and +4.56e5*(1/T - 1/T_ref)) to lbe_oecd_nea_2015_state h(T) before M4 (about 0.5% at 1100 K).
3. Geometry: prioritize G2 (interior_fill coolant inside the RBMK annular pressure-tube bore) before running RBMK neutronics, followed by G4/A2 (cylindrical clipping of rectangular lattices) and B1/B4 (BWR bottom-entry blades and square-annulus channel box wall). The RBMK-1000 fixture also still reports 2 RADIAL_LAYER_GAP warnings, which do not block it.

## 7. Open items before M2 closes

- Astra's final Gate 4 sign-off on the M2-T21 weapons-limit proposal; implementation of the approved limits follows that approval.
- Nova's Gate 5 approval to fast-forward main to ticket/M2-T22 and push origin/main.
