# AGENTS.md — Reactor Sim v2 standing rules

Standing rules and owner intent for every coding agent on Reactor Sim v2
(Tauri + Rust + React/TypeScript/Three.js, Python/OpenMC).

## 1. Purpose and precedence

- The governing document is the Rev 5 Builder's Instructions and Technical Specification
  (Builder-Ready, December 17, 2026). Every requirement in that document is binding.
- This file summarizes Rev 5 and owner intent. It never overrides Rev 5. If this file and
  Rev 5 disagree, follow Rev 5, stop, and flag the conflict.
- Conflict priority when requirements compete (Section 0.1, NN-06):
  1. Physics accuracy
  2. Feature breadth
  3. Run speed
  4. Data safety
  5. UI polish
- Runtime targets (Quick 30 s, Standard 3 min, High 15 min) yield to full-core 3D physics,
  6 coefficient pairs, control sweeps, fresh reloads, and the 6-sigma accuracy criterion
  (Section 1.5). Physics accuracy wins.
- MUST / MUST NOT are binding. PREFER yields only to a higher-ranked requirement.
  [NON-NEGOTIABLE] rules are never relaxed, traded away, or deferred (Section 0.10).
- When the spec does not cover something, or requirements conflict, stop and ask.
  List every related item at once. Never move on without approval
  (Sections 0.5, NN-07, NN-41, NN-55).

## 2. Rev 5 non-negotiables (distilled)

Paraphrase is from Rev 5. Section numbers are the source of the rule.

### 2.1 Zero placeholders and provenance (Section 0.2)

- The software may NEVER use placeholder values. Every number or assumption MUST be
  calculated locally with official engineering mathematics, software, or data (NN-01).
- Calculations MUST use first principles. An official engineering estimate is allowed only
  when a full calculation would take a significant time or give poor accuracy. Linear or
  proportional shortcuts are banned. Every estimate MUST be marked as an estimate (NN-02).
- Zero hardcoded placeholders, fake stubs, or sample data shown as real. If required
  physics data is missing, stop, flag the gap, and ask (NN-37).
- Never use arbitrary constants anywhere (NN-21).
- Every material property record MUST carry: value, unit, temperature and pressure range,
  source citation, page or table reference, and date added.
- Automated pytest provenance scan fails the build if any shipped built-in material or
  constant lacks provenance metadata (`source` or `computed_by`) (NN-12).
- Undefined values, placeholders, or defaults ALWAYS block a run (NN-10). Uncited-but-
  explicitly-valued user or experimental inputs are permitted with a prominent warning
  badge and an `Unverified/Extrapolated` provenance tag (NN-11).

### 2.2 Ask instead of guessing (Section 0.5)

- When the spec does not cover something, stop and ask. Keep ASSUMPTIONS.md if needed.
- When unsure about a physics detail, material property, or behavior, ask before writing
  the related code. Unrelated work may continue while waiting (NN-55).
- Physics disagreements: present options; the decision is recorded in DECISIONS.md (NN-56).
- Every external dependency, data file, and correlation added is listed with its reason
  and source in SOURCES.md.

### 2.3 Isolation, network, and local-only operation (Sections 0.3, 0.4)

- The installed app MUST NOT contact the network, except for user-initiated external
  cloud compute or external user servers (NN-03, NN-04).
- Approved build/install-time network uses only: installer downloading pinned
  dependencies and WSL/OpenMC packages; fresh download and SHA-256 verification of
  official OpenMC nuclear data libraries; pushing local Git commits to the private
  backup remote. Anything else needs approval first.
- No telemetry, update checks, or external API calls.
- v2 is fully isolated from v1: separate root, fresh downloads, own port, environments,
  and builds, zero shared state or imports. Not a single reference or read to v1
  (NN-16, NN-42, NN-49).

### 2.4 Physics, materials, and thermal-hydraulics

- Nuclear-SI units by default; one clean internal unit system; convert only at the edges
  (Sections 2.1, NN-08, NN-09).
- Always check geometry before every run. On invalid geometry, block the run and offer a
  corrected geometry or a manual fix. No silent auto-adjust
  (Sections 2.3, NN-13, NN-14, NN-22).
- Blank cells stay void. Placeholder materials (including boric acid) are NEVER inserted
  into the physics model (Section 2.3).
- Users cannot hand-define materials; they may download or import materials from official
  libraries. Every material field is mandatory and has a source, reason, or supporting
  calculation (Sections 2.4, NN-23, NN-24).
- Precomputed lookup-table physics approximations are banned; OpenMC or cited
  correlations compute results live (Section 2.5, NN-44).
- Every required physics result must be physically accurate. Every result states which
  accuracy tier produced it (NN-28, NN-47).
- Full-core 3D thermal-hydraulics from the start. All 6 coolant regimes simulated
  simultaneously. Correlations approved before implementation
  (Sections 2.6, NN-29, NN-30, NN-45).
- CHF, DNBR, and BWR MCPR from the 2006 Groeneveld table plus W-3. Safety limits editable
  only by selecting built-in cited limits (NN-31). Built-in cited 3-tier thermal limits
  are read-only (NN-32).
- Radial fuel and clad conduction is temperature-, burnup-, and porosity-dependent with
  an explicit gap conductance model. Constant conductivity is banned (NN-46).
- Compute and plot Shannon entropy on every eigenvalue run; flag an unconverged source
  and block verification and final margins (NN-26). All 6 reactivity coefficients by
  paired OpenMC runs in dk/k with 1-sigma uncertainty (NN-27).

### 2.5 Stack, process, UI language, and no templates

- React + TypeScript + Vite (Tailwind CSS, Three.js) in a Tauri (Rust) desktop shell.
  Streamlit is banned (Section 1.1, NN-15).
- Closing the app closes every related process, worker, and run. Done means done
  (Section 0.8, NN-18). Background processes stay in the background (NN-17).
- No emojis. No marketing language or common nuclear buzzwords. Engineering terms.
  Terminology internally consistent (Section 0.6, NN-05, NN-34).
- Zero templates anywhere in the user workflow. The user creates every sub-part
  (Section 0.9). Verification benchmarks are test fixtures, never starter templates.
- Builder debug and automated-test designs stay hidden from the user (NN-35).
- Build in 6 sequential milestones (M1 to M6). Each ends in a working, unit-tested build
  (NN-51). v2.0 MVP includes everything marked v2.0 MVP (NN-50).

### 2.6 Hard stop gates (Playbook P.4)

STOP the affected work and report. Never guess, never invent a value, never continue
past a gate without approval.

- Any missing physics data, material property, or correlation.
- Any network download not listed in Section 0.3.
- Material catalog sign-off before M2 closes; correlation sign-off before M4 correlations
  are coded or locked.
- Any blocked build, repeating test failure, or ambiguity the spec does not answer.

## 3. Owner intent and taste (Astra)

These standing owner rules sit under Rev 5 and add no physics requirements beyond it.

- Zero fabricated numbers, constants, citations, or handbook values.
- Every correlation and constant carries exact provenance: citation, page/table/equation,
  validity range, and date added.
- When source data is unavailable: refuse evaluation, mark the item unavailable, stop,
  and ask. Do not guess a plausible substitute. Repo pattern: FLiBe-UF4 properties stay
  blocked and pure FLiBe values are never substituted; Hastelloy-N stays
  `source_coefficients_unavailable` until ORNL-TM-871 table values can be verified
  (`docs/M4_T02_Thermophysical_Registry.md`).
- Out-of-range handling (approved M4 rule in `docs/M4_Correlation_Approval_Record.md`
  item 2 and `RULE-OUT-OF-VALIDITY-RANGE`): evaluate with the cited expression, flag
  `out_of_validity_range` naming correlation, variable, value, and cited range, and set
  `usable_for_final_margins = False` where applicable. No silent clamping. No
  extrapolation presented as a final result. If the cited expression cannot be evaluated,
  `value` is None and the flag remains.
- Strict ticket-scope compliance: no unrequested refactors, no scope creep, one ticket
  per branch. Change only the files the ticket allows.
- M5 UI should feel like SOLIDWORKS: a solid slab of aluminum. Dense, precise,
  engineering-tool feel. Neutral light/steel palette, compact tactile buttons, massive
  unobstructed viewport, left Feature Tree, top ribbon, collapsible right inspector.
  Zero generic gradients or glow cards (Section 3.1).
- Locked UI screens: compare each headless screenshot side by side with its locked export before opening the PR, and list every remaining difference with its reason.

## 4. Workflow rules

### 4.1 Tickets and branches

- One ticket per branch. Existing ticket branches in this repo use `ticket/<TicketID>`
  (for example `ticket/M4-T04`). Cloud-agent branches use the prefix required by the
  current run.
- Implement only the ticket Goal and Allowed Files. Related rules from Rev 5 govern
  the work.
- Update docs and `CHANGELOG.md` in the same commit as each change (Section 4.4).
- Merge to main only after automated tests pass and the supervisor approves
  (Playbook P.8, Section 1.7).
- Commit and push cleanly before stopping.

### 4.2 Automated checks (run from the repository root)

`physics/pyproject.toml` sets `testpaths = ["../tests"]`, so `pytest` alone does not
collect `physics/tests`. Pass both paths explicitly.

```text
pytest tests physics/tests
ruff check physics tests data
python data/schema_validator.py
python data/nuclear_data/verify_manifest.py
cargo test --locked
cargo clippy --locked -- -D warnings
npm --prefix frontend run build
npm --prefix frontend test
```

Every ticket must pass the checks that apply to the files it touches. Milestone exit
checks run the full list (see M4-T22 in the M4 Ticket Plan).

### 4.3 OpenMC tickets and approved temperature settings

- OpenMC tickets run on the owner's WSL worker.
- Approved OpenMC temperature settings (Astra, recorded in
  `docs/M4_Correlation_Approval_Record.md` items 19 and 3.4):

```python
settings.temperature = {
    "method": "interpolation",
    "multipole": True,
    "range": (250.0, 2500.0),
}
```

  This uses full WMP on-the-fly Doppler broadening on ENDF/B-VII.1 and continuous
  linear temperature interpolation (never nearest-temperature lookup) on ENDF/B-VIII.0.
  Log `wmp_active` and `temperature_method` in provenance.

## 5. GOOD vs BAD code examples (Python)

Numbers in these examples are illustrative. Cited values and ranges are taken from this
repository (`data/thermal_hydraulics/approved_correlations.json`,
`physics/materials/thermophysical_registry.py`,
`physics/thermal_hydraulics/coolant_properties.py`,
`physics/thermal_hydraulics/inputs.py`). Do not copy a BAD snippet into production code.

### 5.1 Correlation with citation, validity range, and out-of-range flag

GOOD — cited Gnielinski (1976) primary turbulent-pipe Nusselt number
(`H2-GNIELINSKI-1976`). Validity `3000 <= Re <= 5e6` and `0.5 <= Pr <= 2000` is the
approved record. Out-of-range points are evaluated with the cited expression and flagged.

```python
# GOOD: citation, validity range, explicit flag. Illustrative evaluation of
# approved record H2-GNIELINSKI-1976 (Gnielinski, 1976, Int. Chem. Eng. 16(2):359-368).
import math

def gnielinski_nu(Re: float, Pr: float, f: float) -> dict:
    nu = (f / 8.0) * (Re - 1000.0) * Pr / (
        1.0 + 12.7 * math.sqrt(f / 8.0) * (Pr ** (2.0 / 3.0) - 1.0)
    )
    flags = []
    if not (3000.0 <= Re <= 5.0e6):
        flags.append({"flag": "out_of_validity_range", "variable": "Re",
                      "value": Re, "valid_range": (3000.0, 5.0e6)})
    if not (0.5 <= Pr <= 2000.0):
        flags.append({"flag": "out_of_validity_range", "variable": "Pr",
                      "value": Pr, "valid_range": (0.5, 2000.0)})
    return {
        "Nu": nu,
        "citation": "Gnielinski (1976), Int. Chem. Eng. 16(2):359-368",
        "out_of_validity_range": bool(flags),
        "flags": flags,
        "usable_for_final_margins": not flags,
    }
```

BAD — magic-number formula, silent clamp, result treated as final.

```python
# BAD: uncited coefficients C, A, B; silent clamp to RE_LO/RE_HI; no flag.
def nusselt_bad(Re, Pr):
    Re = min(max(Re, RE_LO), RE_HI)
    return C * Re**A * Pr**B
```

### 5.2 Unavailable coefficients: refuse evaluation

GOOD — registered but unverified models raise and stop. Matches
`evaluate_thermophysical_model` (`physics/materials/thermophysical_registry.py`).

```python
# GOOD: refuse evaluation when cited coefficients cannot be verified.
# hastelloy_n_ornl_k stays source_coefficients_unavailable because ORNL-TM-871
# table values could not be retrieved and verified.
from physics.materials.thermophysical_registry import evaluate_thermophysical_model

def hastelloy_n_conductivity_W_mK(temp_K: float):
    # Raises SourceCoefficientsUnavailableError while the model is blocked.
    return evaluate_thermophysical_model("hastelloy_n_ornl_k", temp_K)
```

BAD — substitute a plausible guessed value so the caller can continue.

```python
# BAD: invented stand-in for a blocked Hastelloy-N model.
def hastelloy_n_k_bad(temp_K):
    return K_GUESS_0 + K_GUESS_1 * temp_K
```

### 5.3 Missing required inputs: block, do not default

GOOD — a dependent TH calculation raises `MissingTHInputError` listing every missing
field. Nothing is defaulted (`physics/thermal_hydraulics/inputs.py`).

```python
# GOOD: missing gap fill-gas state blocks gap conductance.
from physics.thermal_hydraulics.inputs import require_gap_fill_gas

def gap_conductance(design: dict):
    gap = require_gap_fill_gas(design)  # raises MissingTHInputError if absent
    return cited_gap_model(gap)
```

BAD — invent a fill-gas state so the solver can run.

```python
# BAD: defaulted gap fill-gas presented as a design input.
def gap_conductance_bad(design):
    gap = design.get("gap_fill_gas") or DEFAULT_GAP_FILL_GAS
    return cited_gap_model(gap)
```

## 6. Corrections log

Each PR review correction appends a new dated rule line here. Existing content is never
deleted, only appended or amended.

- (none yet)
- Generated diagrams and previews: every boundary is labeled, and no label overlaps another label or symbol in any selectable combination; test all combinations, not just the default. Dev and screenshot scripts live outside frontend/src.
- v2.0 UI targets one viewport, 1536x900 (Astra's 1920x1200 display at 125%, maximized); layout and screenshot checks run at that size only, other sizes must not break outright, and multi-breakpoint responsive work is Post-v2.0.
- Workspace navigation (Sub-parts / Assembly / Simulate) appears exactly once, in the T05 shell toolbar; page ribbons hold only page actions or sub-tabs.
- Gated or disabled buttons: lock icon sits before the label with a gap and never overlaps text; reuse the shared gated-button style.
- M5-T07 Run Setup: keep Run Quality (never Preset), compact top-right run controls, T43 pre-run gate, and empty `--` readouts when a backend value is absent. Do not ship mockup plant names or fabricated physics numbers. Run Setup choices stay in app memory only (OQ-4).
- (2026-12-31) M5-T07 review: Run stays gated while `POST /api/v1/runs` starts only the worker environment probe. Check Environment may call that probe and must report only stage and status. Reuse the shared Step 8 gated-button component; do not add a new gated-button component.
- (2026-12-31) M5-T44: Run starts `mode: "eigenvalue"` with the selected Run Quality. Check Environment stays on `mode: "probe"`. Pause, Resume, and Cancel apply only to an active eigenvalue run. Max Operating, Net Output, and Thermal Margin stay `--` until later tickets compute them.
- (2026-12-31) M5-T44 review: Live batch k-eff is OpenMC's running mean of generation k, or generation k-effective before Average k is printed. The final headline k-eff comes only from `result_summary.json` (`sp.keff`, the combined estimator). Label the live value as a live estimate of the named estimator.
- (2026-12-31) M5-T41: 3D field endpoints copy `mesh_3d_flux_heating` and any existing temperature records from the job folder. Missing fields stay unavailable with a reason. Do not zero-fill, resample, interpolate, or map temperature records onto 3D positions while OQ-7 is open.
