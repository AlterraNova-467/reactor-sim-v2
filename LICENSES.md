# Third-Party Licenses

Reactor Sim v2 is licensed under the MIT License (`Copyright (c) 2026 Astra`). All third-party dependencies and nuclear data libraries are tracked below for license compatibility.

| Component | Version | License | Compatibility | Source |
|---|---|---|---|---|
| Reactor Sim v2 | 0.1.0 | MIT | Project root | Local |
| OpenMC | 0.16.0 | MIT | Compatible | conda-forge |
| CoolProp | 8.1.0 | MIT | Compatible | conda-forge |
| Python | 3.13.18 | PSF-2.0 | Compatible | conda-forge |
| pytest | 9.2.0 | MIT | Compatible | conda-forge |
| jsonschema | 4.26.0 | MIT | Compatible | conda-forge |
| ruff | 0.17.7 | MIT | Compatible | conda-forge |
| Rust / Cargo | 1.100.1 | MIT OR Apache-2.0 | Compatible | rust-lang.org |
| Tauri / tauri-build / @tauri-apps/api | 2.13.1 / 2.8.1 / 2.13.0 | MIT OR Apache-2.0 | Compatible | crates.io / npm |
| axum | 0.8.9 | MIT | Compatible | crates.io |
| tokio | 1.54.2 | MIT | Compatible | crates.io |
| serde / serde_json | 1.0.230 / 1.0.157 | MIT OR Apache-2.0 | Compatible | crates.io |
| React / ReactDOM | 19.3.1 | MIT | Compatible | npm |
| Three.js | 0.172.0 | MIT | Compatible | npm |
| TypeScript | 5.9.3 | Apache-2.0 | Compatible | npm |
| Vite | 6.4.6 | MIT | Compatible | npm |
| Tailwind CSS | 4.3.5 | MIT | Compatible | npm |
| Vitest | 3.2.7 | MIT | Compatible | npm |

## Nuclear Data Libraries (M2-T17)

| Library | Version | License | Compatibility | Source |
|---|---|---|---|---|
| ENDF/B-VIII.0 evaluated nuclear data | ENDF/B-VIII.0 | Public domain (US DOE / NNDC, Brookhaven National Laboratory) | Compatible | Official OpenMC HDF5 library, ANL Box |
| ENDF/B-VII.1 evaluated nuclear data | ENDF/B-VII.1 | Public domain (US DOE / NNDC, Brookhaven National Laboratory) | Compatible | Official OpenMC HDF5 library, ANL Box |
| OpenMC HDF5 processed library packaging (both libraries) | NJOY 2016.68 processing | MIT | Compatible | openmc-dev/data |

The nuclear data files are stored outside the repository in `/home/drewm/reactor_sim_v2_data/nuclear_data/` and are not redistributed with Reactor Sim v2.
