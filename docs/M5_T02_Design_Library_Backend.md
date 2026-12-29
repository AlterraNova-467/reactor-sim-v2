# M5-T02 Design Library, versioned JSON I/O, dirty hash, and disk-space backend

Ticket: M5-T02 (Track A, UI-free M5 backend)
Related rules: Rev 5 Sections 3.6, 0.4, 0.9, 4.2 M5

## 1. Scope

This ticket implements the Design Library backend only. It does not add M5 pages, React components, CSS, or layout.

The localhost API remains bound to `127.0.0.1:18420`. Tauri IPC commands return the same payloads.

## 2. Storage layout

User designs are stored under the Reactor Sim v2 app-data library directory:

| Platform | Default library root |
| --- | --- |
| Linux | `$XDG_DATA_HOME/reactor-sim-v2/library`, otherwise `$HOME/.local/share/reactor-sim-v2/library` |
| Windows | `%LOCALAPPDATA%\reactor-sim-v2\library`, otherwise `%APPDATA%\reactor-sim-v2\library` |

Override: `REACTOR_SIM_V2_LIBRARY_ROOT`.

Layout:

```text
<library_root>/
  user/<design_id>.json
  backups/<design_id>.<utc>.json
```

Example designs are read from `data/benchmarks/` under the repository root, or from `REACTOR_SIM_V2_EXAMPLE_DESIGNS_ROOT`. That directory is optional. An absent directory lists as empty. Example files are never written or deleted.

Hidden verification fixtures under `tests/fixtures/feasibility/` are never listed.

Paths containing Reactor Sim v1 identifiers are rejected. Design identifiers must match `docs/schemas/design.schema.json` (`^[A-Za-z0-9][A-Za-z0-9._-]*$`). Path traversal (`..`, `/`, `\`) is rejected.

## 3. Versioned JSON save and load

User saves write human-readable pretty-printed JSON with an explicit `schema_version` field. The current version written by this backend is `1.0.0`, matching the shipped design-schema record convention.

Writes are atomic: the backend writes `<design_id>.json.tmp`, syncs, then replaces the destination (`rename` on Unix, `MoveFileExW` with replace-existing on Windows). A partial write cannot replace a completed user design.

On save, the backend recomputes `content_hash` and stores that digest in the file.

## 4. Schema version check and migration

| File `schema_version` | Behavior |
| --- | --- |
| `1.0.0` | Current. Load and save are allowed. |
| `0.1.0` | Older supported. Load returns a migration preview. The file on disk is not mutated. |
| greater than `1.0.0` | Unsupported newer. File is preserved read-only. Load returns `unsupported_newer_schema_version`. Runs are blocked. |
| any other value | Rejected as `schema_invalid`. |

Migration preview fields:

- `requires_confirmation`: `true`
- `from_version`
- `to_version`
- `changes`: list of field actions
- `file_mutated`: `false` until confirm

`confirm_migrate` copies the original file into `backups/`, then writes the migrated `1.0.0` file. Migration does not invent missing required physics fields. If a required field is absent, confirm fails and the original file stays in place.

## 5. Canonical content hash and dirty state

`content_hash` is the lowercase SHA-256 hex digest of canonical JSON:

1. Remove the top-level `content_hash` field.
2. Recursively sort object keys.
3. Serialize compact JSON (key-order independent).
4. Hash the UTF-8 bytes.

`compute_design_hash` and `is_dirty` are exposed over HTTP and IPC so a later UI can prompt before close or overwrite without false positives from key order or pretty-print whitespace.

A design with no saved hash is reported dirty.

## 6. Pre-run disk-space check

Free space is inspected with `statvfs` on Linux and `GetDiskFreeSpaceExW` on Windows. Unit tests inject `FixedDiskSpaceProvider`.

Required run space:

1. Caller-supplied `required_bytes`, if present.
2. Otherwise the maximum of: measured Playbook P.7 job-folder skeleton size, the largest existing job folder under `jobs/`, and measured HDF5 bytes under `jobs/`.
3. High preset multiplies that per-job measurement by 7 (one eigenvalue folder plus the six reactivity-coefficient pairs required by Section 2.5). Quick, Standard, and custom use a multiplier of 1.

The result is marked `estimate: true` unless the caller supplied `required_bytes`. `estimate_basis` records the measurement used.

- `low_space_warning` is true when free space is below `warning_bytes` (caller-supplied, otherwise required bytes plus measured HDF5 bytes).
- Cleanup suggestions include compacting old statepoint HDF5 files when those files exist.
- `blocked` is true when free space is below required bytes. `POST /api/v1/runs` refuses to start in that case.

## 7. Example designs versus user designs

Example designs are read-only reference benchmarks. They are never writable and never presented as starter templates (`usable_as_starter_template: false`, Rev 5 Section 0.9).

Overwrite or delete of an example design returns HTTP 403 / IPC error `example_design_read_only`.

## 8. Localhost API

- `GET /api/v1/library/{kind}/designs` — `kind` is `user` or `example`
- `GET /api/v1/library/{kind}/designs/{design_id}`
- `PUT /api/v1/library/user/designs/{design_id}` — save user design
- `PUT /api/v1/library/example/designs/{design_id}` — 403
- `DELETE /api/v1/library/{kind}/designs/{design_id}`
- `POST /api/v1/library/user/designs/{design_id}/migrate/preview`
- `POST /api/v1/library/user/designs/{design_id}/migrate/confirm`
- `POST /api/v1/library/hash` — body `{ "design": { ... } }`
- `POST /api/v1/library/dirty` — body `{ "design", "saved_hash"?, "design_id"? }`
- `GET /api/v1/disk-space`
- `POST /api/v1/disk-space/pre-run-check` — body `{ preset?, required_bytes?, warning_bytes?, path? }`

Error body: `{ error, error_code, design_id?, kind?, schema_version?, details? }`.

## 9. Tauri IPC commands

- `list_designs(kind)`
- `get_design(kind, designId)`
- `save_design(kind, designId, design)`
- `delete_design(kind, designId)`
- `preview_migrate(designId)`
- `confirm_migrate(designId)`
- `compute_design_hash(design)`
- `is_dirty(design, savedHash?, designId?)`
- `get_disk_space()`
- `pre_run_disk_check(preset?, requiredBytes?, warningBytes?)`

## 10. Frontend client

`frontend/src/api/designLibraryClient.ts` provides typed helpers over HTTP or Tauri IPC. Unit tests live in `frontend/src/api/designLibraryClient.test.ts`. No UI components are included.

## 11. Verification

```text
cargo test --manifest-path src-tauri/Cargo.toml --locked
cargo clippy --manifest-path src-tauri/Cargo.toml --locked -- -D warnings
npm --prefix frontend test
npx --prefix frontend tsc --noEmit
```
