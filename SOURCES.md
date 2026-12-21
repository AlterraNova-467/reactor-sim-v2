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

Registered in M2-T17 after Nova's Gate 3 approval of Option B (ENDF/B-VIII.0 + ENDF/B-VII.1). Full provenance is recorded in `data/nuclear_data_manifest.json` and checked by `data/nuclear_data/verify_manifest.py`. The libraries are stored outside Git in `/home/drewm/reactor_sim_v2_data/nuclear_data/`.

| Library | Role | Official download URL | Archive | Archive bytes | Archive SHA-256 | Extracted directory | Extracted size (du -sb) | Extracted files | cross_sections.xml SHA-256 |
|---|---|---|---|---|---|---|---|---|---|
| ENDF/B-VIII.0 | Primary | https://anl.box.com/shared/static/uhbxlrx7hvxqw27psymfbhi7bx7s6u6a.xz | endfb80.tar.xz | 3,383,607,420 | 200cc6b97aa8cacc3f70ebc169bb91cf39381875fc80fb91ec5d84292da9b970 | endfb-viii.0-hdf5 | 13,673,683,196 bytes | 691 | ba7f6d5a371b5a8de8157356f8ef5d1c17cb0ed60accccfbc3075f46ae13f489 |
| ENDF/B-VII.1 | Second library | https://anl.box.com/shared/static/9igk353zpy8fn9ttvtrqgzvw1vtejoz6.xz | endfb71.tar.xz | 1,697,275,216 | 5bc4b62a602d569e3a801c3499f03378192e83623c3eb39500804178706781f9 | endfb-vii.1-hdf5 | 6,242,481,673 bytes | 968 | 2789cb61537a56a14b555ca97f439ed14896bd6db9bfe6460e066db3c96843db |

- Both archives were downloaded from the official OpenMC data library index (ANL Box static endpoints) on 2026-12-18, passed the xz integrity test and archive SHA-256 recording, were extracted, and were loaded with OpenMC 0.16.0 openmc.data.DataLibrary.from_xml with 0 missing referenced files.
- Both .tar.xz archives were deleted after extraction and verification, reclaiming 5,080,882,636 bytes (4.73 GiB).
- ENDF/B-VIII.0 contains 556 neutron nuclides, 100 photon files, and 34 thermal scattering tables, including c_Graphite_10p and c_Graphite_30p. ENDF/B-VII.1 contains 423 neutron nuclides, 100 photon files, 21 thermal scattering tables, and 423 windowed multipole files; c_O_in_D2O, c_H_in_YH2, and c_Y_in_YH2 are absent from ENDF/B-VII.1.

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

## M2-T13 Moderators, Coolants, Absorbers, and Reflectors Catalog Sources
- PNNL-15870 Rev. 2 (Detwiler et al., 2021): Material #392 (H2O), #391 (D2O), #69 (Graphite), #408 (Zr5H8), #25 (Be), #27 (BeO), #317 (Na), #165 (He), #65 (CO2), #189 (Pb), #42 (B4C), #156 (Pyrex), #55 (Cd), #369 (W), #407 (Zr).
- CoolProp 8.1.0 (Bell et al., 2014): IAPWS-IF97/IAPWS-95 Water, HeavyWater, Helium, and Span-Wagner CO2 equations of state.
- IAEA-TECDOC-1154 (2000): IG-110 (1.77 g/cm^3) and GR-280 (1.67 g/cm^3) nuclear graphite.
- Simnad (1981, Nucl. Eng. Des. 64:403-422): ZrH1.6 and ZrH1.8 properties.
- Shivprasad et al. (2020, J. Alloys Compd. 826:153955) and ORNL/TM-2020/1629: YH2 moderator.
- Fink and Leibowitz (1995, ANL-RE-95/2): Liquid sodium properties.
- OECD-NEA (2015, NEA No. 7268): Liquid Pb and LBE (44.5Pb-55.5Bi wt%) properties.
- Foust (1972, Sodium-NaK Engineering Handbook, Vol. 1): NaK-78 eutectic properties.
- Williams, Toth, and Clarno (2006, ORNL/TM-2006/12): FLiBe and FLiNaK molten salts.
- NUREG/CR-6150 (MATPRO Section 4.13): Ag-In-Cd (80-15-5 wt%).
- IAEA-TECDOC-1496 (2006): Section 6.1.3 (Gd2O3/(U,Gd)O2) and Section 6.3.1 (Hafnium, p. 296-306).
- CRC Handbook of Chemistry and Physics (102nd Ed., Section 4): Gd2O3, ZrB2, Er2O3, Eu2O3.

## M2-T20 Pre-M2 Geometry Feasibility Check Sources
- Westinghouse AP1000 Design Control Document, Tier 2, Chapter 4, Rev. 14 (NRC ADAMS ML063060046): Table 4.1-1, Table 4.3-1, Figure 4.2-1.
- VEGP 3&4 UFSAR Chapter 4 (NRC ADAMS ML17172A268): Figure 4.2-1 assembly pitch, Figure 4.3-1 first core loading arrangement.
- AP1000 DCD Tier 2 figures (NRC ADAMS ML11221A079): Figure 2-2 reactor vessel dimensions.
- IAEA INSAG-7, Annex II, Design Features of the Soviet RBMK-1000/Chernobyl-4 Reactor (INIS 18002704): Sections 2.1, 2.1.1-2.1.5, Table 2.1.
- NUREG/CR-6736 (PNNL-13694): Table 2.1 RBMK-1000 core elements, Table 3.1 pin ring radii.
- OECD-NEA BWR Turbine Trip Benchmark Volume I, NEA/NSC/DOC(2001)1 Rev. 1 (2001): Section 2.2, Figure 2.2.1, Tables 2.2.1 and 2.2.2.1, control blade data.
- EPRI NP-563, Core Design and Operating Data for Cycles 1 and 2 of Peach Bottom 2 (June 1978): Tables 1, 3, 11, 12.
- NRC MELCOR Peach Bottom model documentation (NRC ADAMS ML12208A448): RPV inner diameter and wall thickness.

## M3-T20 Flux-to-Dose Conversion Coefficients
- ICRP Publication 116, Conversion Coefficients for Radiological Protection Quantities for External Radiation Exposures, Annals of the ICRP 40(2-5), 2010, doi:10.1016/j.icrp.2011.10.001 (including corrigendum values): Annex A Table A.1 (photons, effective dose per fluence, AP geometry) and Table A.5 (neutrons, effective dose per fluence, AP geometry). Values exported from OpenMC 0.16.0 openmc.data.dose_coefficients(particle, geometry='AP', data_source='icrp116') into data/shielding/flux_to_dose_coefficients.json (68 neutron points, 55 photon points; energies in eV, coefficients in pSv*cm^2). ICRP-74 (1996) AP is the documented fallback only if ICRP-116 is unavailable.
- Unit conversion used by physics/neutronics/shielding.py: dose_rate [Sv/h] = flux [particles/(cm^2*s)] * coefficient [pSv*cm^2] * 1e-12 [Sv/pSv] * 3600 [s/h]; 1 Sv/h = 1000 mSv/h; 1 mSv/h = 100 mrem/h.
