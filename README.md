# Reactor Sim v2

Desktop nuclear reactor neutronics and thermal-hydraulics design application.

## Architecture

- **Desktop Shell & Backend (`src-tauri/`)**: Tauri v2 with Rust backend serving a localhost-only HTTP/WebSocket API on port `18420`.
- **Frontend (`frontend/`)**: React, TypeScript, Vite, Tailwind CSS, and Three.js 3D core viewer.
- **Physics Worker (`physics/`)**: Python worker driving OpenMC (>= 0.16.0) and CoolProp in an isolated solver environment.
- **Data (`data/`)**: Provenance-checked material catalogs, thermal-hydraulics correlations, and verification benchmarks.
- **Tests (`tests/`)**: Unit, integration, and end-to-end verification suites.
- **Installer (`installer/`)**: Offline single-click Windows packaging configuration.
- **Documentation (`docs/`)**: Environment locks, JSON schemas (`docs/schemas/`), and engineering specifications.

## License

MIT License. Copyright (c) 2026 Astra. See `LICENSE` and `LICENSES.md`.
