# Sources and Dependency Registry

Every external package, nuclear data library, material property, and thermal-hydraulics correlation used in Reactor Sim v2 is recorded here with its exact version and origin.

## Toolchain and Runtime Dependencies (Locked 2026-12-17)

- **OpenMC** 0.16.0 (conda-forge, locked in `physics/conda-lock-linux-64.txt`)
- **CoolProp** 8.1.0 (conda-forge, locked in `physics/conda-lock-linux-64.txt`)
- **Python** 3.13.18 (conda-forge, locked in `physics/conda-lock-linux-64.txt`)
- **pytest** 9.2.0, **jsonschema** 4.26.0, **ruff** 0.17.7 (conda-forge, locked in `physics/conda-lock-linux-64.txt`)
- **Rust / Cargo** 1.100.1 (rustup 1.29.3, `stable-x86_64-pc-windows-msvc`)
- **Tauri** 2.13.1 (`tauri-build` 2.8.1, `@tauri-apps/api` 2.13.0, locked in `src-tauri/Cargo.lock` and `frontend/package-lock.json`)
- **axum** 0.8.9, **tokio** 1.54.2, **serde** 1.0.230, **serde_json** 1.0.157 (crates.io, locked in `src-tauri/Cargo.lock`)
- **Node.js** 26.14.0 / **npm** 11.21.3
- **React** 19.3.1, **ReactDOM** 19.3.1, **Three.js** 0.172.0, **TypeScript** 5.9.3, **Vite** 6.4.6, **Tailwind CSS** 4.3.5, **Vitest** 3.2.7 (npm registry, locked in `frontend/package-lock.json`)
- **MSVC C++ Build Tools** 17.14.47 (`cl.exe` 14.44.35207) and **Windows SDK** 10.0.26100.0 (Microsoft Visual Studio Build Tools 2022)
- **WebView2 Runtime** 159.0.4402.55 (Microsoft Edge WebView2)

## Nuclear Data and Physics Libraries

Pending M2 cross-section verification and provenance registration.

## Material Catalogs and Thermal-Hydraulics Correlations

Pending M2 (materials) and M4 (thermal-hydraulics) Nuclear engineer sign-off.
