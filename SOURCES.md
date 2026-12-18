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

## M2-T11 Baseline Fuels Catalog Sources
- PNNL-15870 Rev. 2 (Detwiler et al., 2021): Material #372 (UO2), Material #375 (UN), Material #370 (UC), Material #386 (MOX).
- IAEA-TECDOC-1496 (2006): Sections 6.1.1 (UO2) and 6.1.2 (irradiated UO2 conductivity).
- Hayes, Thomas, and Peddicord (1990, J. Nucl. Mater. 171:262-308): UN thermophysical properties.
- Storms (1967, The Refractory Carbides): UC thermophysical properties.
- Hofman, Walters, and Bauer (1997, Prog. Nucl. Energy 31(1-2):83-110) and Kim et al. (2014, J. Nucl. Mater. 445:272-280): U-10Zr metallic fuel.
- IAEA-TECDOC-1674 (2012) and INL/EXT-10-18097 (AGR-1): TRISO UO2/UCO kernels and Buffer/IPyC/SiC/OPyC layers.
- Carbajo et al. (2001, J. Nucl. Mater. 299(3):181-198): MOX thermophysical properties.
- Cantor et al. (1968, ORNL-TM-2316) and ORNL-4541 (1971): FLiBe-UF4 molten-salt fuel.

## M2-T12 Baseline Clad and Structure Catalog Sources
- PNNL-15870 Rev. 2 (Detwiler et al., 2021): Material #406 (Zircaloy-4), #405 (Zircaloy-2), #331 (SS304), #332 (SS304L), #333 (SS316), #334 (SS316L), #325 (HT-9), #170 (Inconel 718), #168 (Inconel 600), #312 (SiC).
- ASTM B350/B353/B811, NUREG/CR-7024 (Geelhood et al., 2011), and Mardon et al. (2000, ASTM STP 1354): Zircaloy-2/4, ZIRLO, M5.
- ASTM A240/A312 and ASME BPVC Section II Parts A, B, and D: SS304/304L, SS316/316L, SA-508 Gr. 3 Cl. 1, SA-533 Type B Cl. 1, Inconel 718/600, Hastelloy-N (SB-575 UNS N10003).
- Leibowitz and Blomquist (1988, Int. J. Thermophys. 9:873-883): HT-9 thermophysical properties.
- Snead et al. (2007, J. Nucl. Mater. 371:329-377): CVI SiC/SiC composite.
