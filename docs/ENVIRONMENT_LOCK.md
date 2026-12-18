# Reactor Sim v2 Environment Lock

Locked on **2026-12-17** on build host `BiggestBlackbox` (Windows 11 + WSL2 Ubuntu).
All versions below were directly verified from installed toolchains and committed lockfiles.

## Required 7 Core Toolchain Versions

| Tool | Exact Verified Version | Location / Environment | Lockfile | Verification Command |
|---|---|---|---|---|
| OpenMC | 0.16.0 | WSL `/home/drewm/miniforge3/envs/reactor_sim_v2` | `physics/conda-lock-linux-64.txt`, `physics/pyproject.toml` | `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python -c "import openmc; print(openmc.__version__)"` |
| Python | 3.13.18 | WSL `/home/drewm/miniforge3/envs/reactor_sim_v2` | `physics/conda-lock-linux-64.txt`, `physics/requirements.lock` | `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python --version` |
| Rust | 1.100.1 (rustc 1.100.1, cargo 1.100.1, rustup 1.29.3) | Windows `x86_64-pc-windows-msvc` | `src-tauri/Cargo.lock` | `rustc --version && cargo --version` |
| Node.js | 26.14.0 | Windows system Node.js | `frontend/package-lock.json` | `node --version` |
| Tauri | 2.13.1 (Rust crate) / 2.13.0 (@tauri-apps/api) | Windows `src-tauri/` and `frontend/` | `src-tauri/Cargo.lock`, `frontend/package-lock.json` | `cargo metadata --locked --format-version 1` |
| Three.js | 0.172.0 | `frontend/node_modules/three` | `frontend/package-lock.json` | `node -p "require('./frontend/node_modules/three/package.json').version"` |
| CoolProp | 8.1.0 | WSL `/home/drewm/miniforge3/envs/reactor_sim_v2` | `physics/conda-lock-linux-64.txt`, `physics/requirements.lock` | `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python -c "import CoolProp; print(CoolProp.__version__)"` |

## Supporting Build, Runtime, and Test Tooling

| Component | Exact Verified Version | Notes |
|---|---|---|
| npm | 11.21.3 | JavaScript package manager (`frontend/package-lock.json`) |
| Visual Studio 2022 Build Tools | 17.14.47 | MSVC C++ Build Tools (`cl.exe` 14.44.35207) |
| Windows 10/11 SDK | 10.0.26100.0 | Installed with VCTools workload |
| Microsoft Edge WebView2 Runtime | 159.0.4402.55 | Required by Tauri v2 desktop window |
| React / ReactDOM | 19.3.1 | Frontend UI framework |
| TypeScript | 5.9.3 | Frontend type system |
| Vite | 6.4.6 | Frontend build tool |
| Tailwind CSS | 4.3.5 | Frontend styling |
| Vitest | 3.2.7 | Frontend unit test runner |
| axum | 0.8.9 | Localhost HTTP/WebSocket API (port 18420) |
| tokio | 1.54.2 | Async runtime for Rust backend |
| serde / serde_json | 1.0.230 / 1.0.157 | JSON serialization |
| pytest | 9.2.0 | Python test runner in `reactor_sim_v2` |
| jsonschema | 4.26.0 | JSON Schema validation in `reactor_sim_v2` |
| ruff | 0.17.7 | Python linter and formatter in `reactor_sim_v2` |
| mamba | 2.9.0 | WSL conda-forge environment solver |
| Git | 2.56.1.windows.1 | Local version control |

## Isolation Verification

- Dedicated WSL physics environment: `/home/drewm/miniforge3/envs/reactor_sim_v2`
- Pre-existing v1 environment (`/home/drewm/miniforge3/envs/openmc`) was not modified or reused.
- Localhost API port reserved for Reactor Sim v2: `18420` (loopback only).
