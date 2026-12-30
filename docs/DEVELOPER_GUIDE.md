# Developer Guide

Ticket: M5-T04 (Track A, non-UI M6 engineering documentation)
Governing sources: Rev 5 Sections 1.7, 0.6 and 4.2 M6; `AGENTS.md`
Date: 2026-12-30

This guide describes the Reactor Sim v2 monorepo, the locked toolchain, and the local build and test commands. It does not add M5 UI pages. `USER_GUIDE.md` is pending Track B UI.

## 1. Monorepo layout

| Path | Role |
| --- | --- |
| `src-tauri/` | Tauri v2 desktop shell and Rust backend. Localhost HTTP/WebSocket API on `127.0.0.1:18420`. |
| `frontend/` | React, TypeScript, Vite, Tailwind CSS and Three.js. Hard UI Gate: M5 UI tickets wait for Track B. |
| `physics/` | Python physics worker: OpenMC 0.16.0, CoolProp 8.1.0, geometry, neutronics, thermal-hydraulics, coupling and power conversion. |
| `data/` | Provenance-checked material catalogs, thermal-hydraulics correlations, nuclear-data manifest, calibration budgets and schemas inputs. |
| `docs/` | Environment lock, JSON schemas (`docs/schemas/`), milestone reports, ticket records, and this engineering documentation set. |
| `installer/` | Windows NSIS/WiX packaging helpers, WSL2/OpenMC bootstrap scripts, and nuclear-data fetch/verify scripts. |
| `tests/` | Repository-level unit, integration, schema, provenance and packaging tests. |
| `physics/tests/` | Physics-worker tests. `physics/pyproject.toml` sets `testpaths = ["../tests"]`, so `pytest` alone does not collect `physics/tests`. |

Root files used by developers:

- `AGENTS.md`: standing rules and owner intent
- `SOURCES.md`: dependency, nuclear-data and correlation registry
- `LICENSE` and `LICENSES.md`: project MIT license and third-party license audit
- `CHANGELOG.md`: ticket history
- `README.md`: short architecture summary
- `docs/ENVIRONMENT_LOCK.md`: locked toolchain versions verified on 2026-12-17
- `docs/PHYSICS_METHODS.md`: implemented M2-M4 physics methods
- `docs/ASSUMPTIONS.md`: approved fences, flags and deferred items
- `docs/API.md`: localhost API and Tauri IPC
- `docs/JOB_LAYOUT.md`: per-run job folder layout
- `docs/M6_Packaging_Prep.md`: Windows bundler and WSL2 bootstrap record

## 2. Architecture: Windows host, WSL2 physics, no required native Windows Python

The locked owner host is Windows 11 plus WSL2 Ubuntu (`docs/ENVIRONMENT_LOCK.md`).

- Desktop shell, Rust backend, Node.js frontend build and Windows packaging run on Windows (`src-tauri/`, `frontend/`).
- OpenMC, CoolProp and the Python physics worker run in the dedicated WSL environment `/home/drewm/miniforge3/envs/reactor_sim_v2`.
- The Tauri worker launches `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python` through `wsl.exe` (`src-tauri/src/solver_runner/mod.rs`, `src-tauri/src/solver_runner/wsl2.rs`).
- Windows does not need a native CPython install for physics runs. Native Python resolution exists for non-WSL hosts and rejects Microsoft Store stub interpreters (`src-tauri/src/solver_runner/mod.rs`).
- Host paths are translated to `/mnt/<drive>/...` for the WSL worker (`src-tauri/src/solver_runner/path_translation.rs`).
- Closing the app closes related processes, workers and runs (`src-tauri/src/shutdown.rs`).
- The installed application is local-only. The localhost API binds to loopback port `18420`. No telemetry, update checks or external API calls are part of runtime operation (`docs/M6_Packaging_Prep.md`).

v2 is isolated from any earlier project tree: separate root, environment, port and nuclear-data store. `docs/ENVIRONMENT_LOCK.md` records that the pre-existing environment `/home/drewm/miniforge3/envs/openmc` was not modified or reused.

Nuclear data are stored outside Git in `/home/drewm/reactor_sim_v2_data/nuclear_data/` on the lock host (`SOURCES.md`). Manifest verification: `python data/nuclear_data/verify_manifest.py`.

## 3. Locked toolchain

Exact versions are recorded in `docs/ENVIRONMENT_LOCK.md` and `SOURCES.md`.

| Component | Locked version | Lock / record |
| --- | --- | --- |
| OpenMC | 0.16.0 | `physics/conda-lock-linux-64.txt`, `physics/pyproject.toml` |
| CoolProp | 8.1.0 | `physics/conda-lock-linux-64.txt`, `physics/pyproject.toml` |
| Python | 3.13.18 | `physics/conda-lock-linux-64.txt`, `physics/requirements.lock` |
| Rust / Cargo | 1.100.1 | `src-tauri/Cargo.lock` |
| Node.js / npm | 26.14.0 / 11.21.3 | `frontend/package-lock.json` |
| Tauri | 2.13.1 crate / 2.13.0 `@tauri-apps/api` | `src-tauri/Cargo.lock`, `frontend/package-lock.json` |
| pytest / jsonschema / ruff | 9.2.0 / 4.26.0 / 0.17.7 | `docs/ENVIRONMENT_LOCK.md` |

Do not upgrade these pins in a documentation ticket.

## 4. Local build and test commands

Run from the repository root unless a command already names a subdirectory.

### 4.1 Windows (Rust and frontend)

```text
cargo test --locked
cargo clippy --locked -- -D warnings
npm --prefix frontend run build
npm --prefix frontend test
```

Equivalent Rust invocations used in milestone reports:

```text
cargo test --manifest-path src-tauri/Cargo.toml --locked
cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings
```

`npm --prefix frontend run build` runs `tsc --noEmit && vite build`. `npm --prefix frontend test` runs `vitest run`.

Windows packaging commands, after a frontend production build exists, are recorded in `docs/M6_Packaging_Prep.md`:

```text
npm --prefix frontend run build
npm --prefix frontend exec tauri build
```

### 4.2 WSL2 (Python, schema and nuclear-data checks)

Activate the locked environment, then:

```text
pytest tests physics/tests
ruff check physics tests data
python data/schema_validator.py
python data/nuclear_data/verify_manifest.py
```

Milestone reports also record `wsl pytest tests physics/tests` and `wsl ruff check physics tests data` when the commands are launched from Windows.

OpenMC tickets and live OpenMC tests run on the owner's WSL worker. Live tests that need nuclear data require `OPENMC_CROSS_SECTIONS` to point at the verified library.

### 4.3 Checks required by this documentation ticket

```text
ruff check physics tests data
```

Also scan tracked text for emoji code points before commit. This ticket does not modify `physics/**`, `tests/**` or `data/**`.

## 5. Engineering standards

Follow Rev 5 and `AGENTS.md`. Binding points for developers:

- Physics accuracy ranks above feature breadth, run speed, data safety and UI polish.
- Zero placeholders, fake stubs or sample data shown as real.
- Every shipped built-in material or constant carries provenance (`source` or `computed_by`). `python data/schema_validator.py` fails the build if provenance is missing.
- Ask instead of guessing when the spec does not cover a physics detail, material property or behavior.
- No network use at runtime except user-initiated external cloud compute or external user servers.
- Approved install-time network uses are listed in Rev 5 Section 0.3 and `docs/M6_Packaging_Prep.md`.
- No emojis. Engineering terms. Zero starter templates in the user workflow.
- One ticket per branch. Change only the files the ticket allows.
- Merge to main only after automated tests pass and the supervisor approves.

Approved OpenMC temperature settings (`docs/M4_Correlation_Approval_Record.md` items 19 and 3.4):

```python
settings.temperature = {
    "method": "interpolation",
    "multipole": True,
    "range": (250.0, 2500.0),
}
```

Log `wmp_active` and `temperature_method` in provenance. Photon-transport runs set `multipole: False` and record `wmp_disabled_reason`.

## 6. Job folders and APIs

Each run owns `jobs/<run_id>/` as described in `docs/JOB_LAYOUT.md`. Structured telemetry comes from `events.jsonl`. `worker.log` is diagnostic only.

Localhost API and Tauri IPC commands are listed in `docs/API.md`. M4 result payloads are described in `docs/M4_T19_Localhost_API_and_Tauri_IPC.md`. Design Library backend storage is described in `docs/M5_T02_Design_Library_Backend.md`.

## 7. Related documents

- `AGENTS.md`
- `docs/ENVIRONMENT_LOCK.md`
- `docs/PHYSICS_METHODS.md`
- `docs/ASSUMPTIONS.md`
- `LICENSES.md`
- `SOURCES.md`
- `docs/M6_Packaging_Prep.md`
