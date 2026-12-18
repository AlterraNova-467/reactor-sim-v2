# Reactor Sim v2 Backend IPC and Localhost API

The Rust backend in `src-tauri/` exposes both Tauri IPC commands for the desktop frontend and a mirror localhost-only HTTP/WebSocket API bound strictly to `127.0.0.1:18420` (zero external message-queue daemons).

## Tauri IPC Commands

- `health_check`: Returns `{ status, service, version, api_bind }`.
- `backend_info`: Returns `{ service, version, api_bind, jobs_root, repo_root, worker_mode, platform }`.
- `start_worker_probe(run_id?)`: Creates a per-run job folder under `jobs/<run_id>/` and launches the Python physics worker in `probe` mode.
- `get_run_status(run_id)`: Returns the current `RunRecord` for `run_id`.

## Localhost REST and WebSocket API (`127.0.0.1:18420`)

- `GET /api/v1/health`: Health readiness check.
- `GET /api/v1/info`: Backend runtime metadata.
- `POST /api/v1/runs`: Body `{ "mode": "probe", "run_id"?: "..." }`. Creates the job folder and starts the Python physics worker; returns `201 Created` with `RunRecord`.
- `GET /api/v1/runs/:run_id`: Returns `200 OK` with `RunRecord` or `404 Not Found`.
- `WS /api/v1/runs/:run_id/events`: Streams structured JSON-lines events from `events.jsonl` as WebSocket text frames until `complete` or `error`.
