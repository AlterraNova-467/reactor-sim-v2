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

## M4-T01 Approved Thermal-Hydraulics Correlation Records and 2006 Groeneveld CHF Look-Up Table

Approval: Nuclear engineer read-only pre-M4 thermal-hydraulics correlations sign-off (December 21, 2026, main at 9371728) on M4_TH_Correlations_Proposal.md (SHA-256 df3648b0fb2141e9a1c0aaed50bb183c2a0492cc57097788c4fffaa6edc1eab2): 4 items approved, 17 approved with changes, 0 rejected. Astra approvals relayed by Nova on December 21, 2026. Recorded in docs/M4_Correlation_Approval_Record.md; staged records in data/thermal_hydraulics/approved_correlations.json.

### 2006 Groeneveld CHF look-up table (24 pressures)
- Primary literature: Groeneveld, D.C., Shan, J.Q., Vasic, A.Z., Leung, L.K.H., Durmayaz, A., Yang, J., Cheng, S.C. and Tanase, A. (2007), The 2006 CHF look-up table, Nuclear Engineering and Design 237(15):1909-1922, doi:10.1016/j.nucengdes.2007.02.014, Appendix B (pages 1917-1920, 15 printed pressure blocks).
- Complete table: Groeneveld, D.C. (2019), Critical Heat Flux Data Used to Generate the 2006 Groeneveld Lookup Tables, NUREG/KM-0011, U.S. NRC, January 2019, Appendix C, Complete 2006 Critical Heat Flux Lookup Table (https://www.nrc.gov/docs/ML1902/ML19029B306.pdf; direct download returned HTTP 403, retrieved from the Internet Archive snapshot https://web.archive.org/web/20250202144857id_/https://www.nrc.gov/docs/ML1902/ML19029B306.pdf; document SHA-256 de22ad2cde0e4162a6f40d0de5fdafabec46947548bd77b6fc8b61d0dc2ae5e8).
- Interpolation reference: Feldman, E.E. (2014), Computer Spreadsheet Representation of the Groeneveld Et Al. 2006 Critical Heat Flux Look-Up Table, ANL/GTRI/TM-14/1, Figure 1 (doi:10.2172/1159036).
- Numeric source (Nova and Astra approved public download): 2006LUTdata.txt from the MIT-licensed repository https://github.com/greenwoodms06/2006_Groeneveld_CriticalHeatFlux_LUT, file commit d1748d83e0f0e284265804612eb6c9ed50f7543f, URL https://raw.githubusercontent.com/greenwoodms06/2006_Groeneveld_CriticalHeatFlux_LUT/d1748d83e0f0e284265804612eb6c9ed50f7543f/2006LUTdata.txt. License: MIT License, Copyright (c) 2016 greenwom. Downloaded 2026-12-21.
- Raw file stored as data/thermal_hydraulics/groeneveld_2006_chf_lut_source_2006LUTdata.txt: 54218 bytes, SHA-256 bd113fe78e43697200b7af69151dde4ce159e9b2b8be1f615f7e54778aa0e92c. Converted to data/thermal_hydraulics/groeneveld_2006_chf_lut.json (24 pressures x 21 mass fluxes x 23 qualities = 11592 entries, CHF in kW/m^2).
- Cross-verification: 7245 of 7245 cells of the 15 pressure blocks printed in Groeneveld et al. (2007) Appendix B match; 11592 of 11592 cells of NUREG/KM-0011 Appendix C match across all 24 pressures; Feldman (2014) Figure 1 triads reproduced by trilinear interpolation: (1.7 bar, 8000, 0) 5795.2, (5 bar, 5750, -0.15) 10847.5, (1 bar, 0, -0.5) 8111, (210 bar, 8000, 1) 0 kW/m^2.

### Correlation sources recorded in the M4 approval
- Coolant properties: CoolProp 8.1.0 IF97::Water (IAPWS-IF97) primary for H2O with CoolProp Water (IAPWS-95) cross-check and fallback; CoolProp HeavyWater, Helium, CarbonDioxide; Fink and Leibowitz (1995, ANL-RE-95/2); OECD-NEA (2015, NEA No. 7268) Pb and LBE; Foust (1972) NaK-78; Williams, Toth and Clarno (2006, ORNL/TM-2006/12) FLiBe and FLiNaK; Cantor et al. (1968, ORNL-TM-2316) FLiBe-UF4.
- Single-phase heat transfer: Gnielinski (1976, Int. Chem. Eng. 16(2):359-368); Dittus and Boelter (1930) as given in IAEA (2024) Sodium Coolant Handbook (IAEAL 24-01660) Section 3.2.1.1 Eq. (49); Weisman (1959, Nucl. Sci. Eng. 6(1):78-79); Kays, Crawford and Weigand, Convective Heat and Mass Transfer (laminar tube solutions).
- Liquid metals: Mikityuk (2009, Nucl. Eng. Des. 239(4):680-687); Skupinski, Tortel and Vautrey (1965, Int. J. Heat Mass Transfer 8:937); Seban and Shimazaki (1951, Trans. ASME 73:803).
- Friction and form losses: Churchill (1977, Chemical Engineering 84(24):91-92); Colebrook (1939); Subbotin et al. (1972) as given in IAEA (2024) Section 4.1.3.2; Cheng and Todreas (1986, Nucl. Eng. Des. 92(2):227-251) and Todreas and Kazimi, Nuclear Systems Vol. I, Chapter 9; Rehme (1973, Nucl. Technol. 17(1):15-23); Idelchik (1994, Handbook of Hydraulic Resistance, 3rd ed.). Presser (1967) is recorded as replaced.
- Gas and molten salt: Jackson (2002) supercritical CO2 heat transfer; Sieder and Tate (1936, Ind. Eng. Chem. 28(12):1429-1435); Poppendiek (1954, Chem. Eng. Prog. Symp. Ser. 50(11):93-104); Sparrow and Siegel (1958).
- Natural and mixed circulation: Churchill and Chu (1975, Int. J. Heat Mass Transfer 18:1323-1329); Churchill (1977, AIChE J. 23(1):10-16).
- Boiling: Bergles and Rohsenow (1964, J. Heat Transfer 86(3):365-372); Thom et al. (1965, Proc. Inst. Mech. Eng. 180(3C):226-246); Chen (1966, Ind. Eng. Chem. Process Des. Dev. 5(3):322-329); Salko et al. (2023, CTF Theory Manual Version 4.4, ORNL/SPR-2023/3125) Sections 11.2, 12.7.3, 12.7.4 and 12.9.3.
- CHF and limits: Tong (1967, J. Nucl. Energy 21(3):241-248) W-3; Ahmad (1973, Int. J. Heat Mass Transfer 16:641-662) fluid-to-fluid scaling; NRC NUREG-0800 Standard Review Plan Section 4.4; GE BWR Technical Specifications OLMCPR.
- Two-phase flow: Friedel (1979); Chexal and Lellouche (1992, Nucl. Technol. 98:116-130); Dix (1971); Saha and Zuber (1974).
- Thermal limits: NRC 10 CFR 50.46(b)(1); IAEA-TECDOC-1496 (2006); ASME BPVC Section III Division 5; OECD-NEA (2015, NEA No. 7268); IAEA-TECDOC-1645; NUREG/CR-6844.
- Decay heat: ANSI/ANS-5.1-2014 (R2023) with erratum; constants deferred to M4-T15.
- Pebble beds: KTA 3102.2 and KTA 3102.3; Wakao et al.; Ergun (1952, Chem. Eng. Prog. 48(2):89-94); Yuan et al., ANL/OSTI 2997217.
- Power conversion: Balje n_s-d_s diagrams; ASME PTC 6; Dostal, Driscoll and Hejzlar (2004, MIT-ANP-TR-100).

## M4 consolidated sources, M4-T02 through M4-T18, with M4-T20 audit notes

This section appends the M4 ticket sources. Earlier SOURCES.md entries are unchanged.

### M4-T02 thermophysical registry
- Registry and blocked-model record: docs/M4_T02_Thermophysical_Registry.md.
- FLiBe-UF4 models flibe_uf4_ornl_cp, flibe_uf4_ornl_k and flibe_uf4_ornl_mu stay source_coefficients_unavailable. Pure FLiBe values are not substituted.
- Hastelloy-N hastelloy_n_ornl_k and hastelloy_n_ornl_cp stay source_coefficients_unavailable until ORNL-TM-871 table values are retrieved and verified.

### M4-T03 through M4-T07
- M4-T03 mesh, channel map and power mapping: docs/M4_T03_TH_Mesh_and_Power_Mapping.md.
- M4-T04 coolant properties: CoolProp 8.1.0 IF97::Water, Water, HeavyWater, Helium and CarbonDioxide, plus the cited liquid-metal and molten-salt correlations already listed above. docs/M4_T04_Coolant_Properties.md.
- M4-T05 forced convection and friction: Gnielinski (1976), Churchill (1977), Cheng-Todreas (1986), Idelchik form losses. docs/M4_T05_Forced_Convection.md.
- M4-T06 liquid metals: Mikityuk (2009), Skupinski et al. (1965), Seban and Shimazaki (1951), OECD-NEA (2015) Pb and LBE boiling, Foust (1972) NaK-78 boiling estimate. docs/M4_T06_Liquid_Metal.md.
- M4-T07 gas, molten salt and pebble beds: docs/M4_T07_Gas_and_Molten_Salt_Regimes.md. Jackson (2002) near-critical CO2 evaluation remains refused because the formula was not staged. FLiBe-UF4 channel evaluation remains refused. Poppendiek (1954) adiabatic laminar internal generation uses T_w - T_b = q''' R^2 / (16 k).

### M4-T08 two-phase boiling
- Bergles and Rohsenow (1964); Thom et al. (1965); Chen (1966); CTF Theory Manual 4.4.
- Chen original pressure range 0.055-3.48 MPa. The approval-record 7-15.5 MPa extension printed page was not verified. Pressures above 7.0 MPa are unverified_range_extension and are not usable for final margins.
- Saha and Zuber (1974) original paper and numeric validity ranges were not retrieved. Ranges remain explicitly missing.
- Chexal-Lellouche implemented source: EPRI NP-3989-SR Revision 1 (September 1986). The approval-record citation Chexal and Lellouche (1992), Nucl. Technol. 98:116-130, was not retrieved. Evaluations carry approval_record_citation_mismatch_pending_signoff.
- Friedel (1979) two-phase friction from IAEA (2024) Sodium Coolant Handbook Eqs. (571)-(575).
- D2O boiling heat transfer, D2O void fraction and D2O two-phase pressure drop remain refused.
- docs/M4_T08_Two_Phase_Boiling_Channels.md.

### M4-T09 natural and mixed circulation
- Churchill and Chu (1975) and Churchill (1977) AIChE J. 23(1):10-16 are secondary transcriptions; the original papers were not retrieved.
- BARC/2001/E/034 VHVC benchmark: D = 26.9 mm, H = 2.2 m, Lt = 7.23 m, Delta zc = 0.9025 m, heater 0.735 m, cooler 0.800 m, K_total = 4.8. Pressure logged as 101325 Pa. Relative roughness logged as eps/D = 0. Fig. A-1.4 coordinates were not readable.
- Coupled power-imposed solve: Delta T = Q / (m_dot cp). All 18 Table A-3.4 rows. Loop solver remains unvalidated_loop_solver and not usable for final margins. K and driving height are not tuned.
- Independent check: IAEA-TECDOC-1474 Annex 13 Eqs. (20) and (21), retrieved and verified from the PDF. Nomenclature Gr_m = D^3 rho^2 beta g Delta T_r / mu^2, Delta T_r = Q_h H / (A mu Cp).
- docs/M4_T09_Natural_and_Mixed_Circulation.md.

### M4-T10 through M4-T12
- M4-T10 radial conduction and gap: CTF Theory Manual 4.4 Section 11.2. docs/M4_T10_Radial_Conduction_and_Gap.md.
- M4-T11 CHF: 2006 Groeneveld look-up table staged by M4-T01; Groeneveld et al. (2007) journal PDF was not retrieved. CTF 4.4 prints quality xe = -0.5 to 0.9; qualities above 0.9 are flagged. W-3 leading coefficient 2.022 is CTF Eq. (544). Tong ONB location is approximated by the first zone with equilibrium quality >= 0. MCPR 1.20 / warning 1.30 are Rev 5 defaults. GE BWR/4 two-loop safety limit MCPR 1.07 is kept separate. D2O CHF remains not usable for final margins. docs/M4_T11_CHF_DNBR_MCPR.md.
- M4-T12 limits: 10 CFR 50.46(b)(1); IAEA-TECDOC-1496 fresh UO2 melting 3120 K, labeled fresh fuel only; IAEA-TECDOC-1645 and NUREG/CR-6844 TRISO limits. TRISO PyC/buffer melting 3800 K cited to PNNL-31427 (June 2021) Sections 3.2.3 and 3.3.3; Savvatimskiy (2003) original not retrieved. IAEA-TECDOC-1674 Table 2-1 is a density table and is not the melting citation. TRISO SiC catalog 3003 K citation is incomplete and not usable for final margins. NaK-78 boiling estimate is never usable for final margins. docs/M4_T12_Thermal_Limits_and_Margins.md.

### M4-T13 through M4-T16 and M4-T18
- M4-T13 full-core 3D TH solver. Boiling acceleration uses MIT OCW 22.06 Fall 2010 Eq. (2). Two-phase form loss uses Eq. (5) with the inlet-zone mixture density. docs/M4_T13_Full_Core_3D_TH_Solver.md.
- M4-T14 Picard coupling: docs/M4_T14_OpenMC_TH_Picard_Coupling.md. OpenMC temperature settings interpolation / multipole / range (250, 2500) K.
- M4-T15 decay heat: ANSI/ANS-5.1-2005 tables in NRC DG-3050; G(t) from RELAP-7 Eq. (931) for t < 1e4 s. Cutoffs aligned at t >= 1e4 s. U-239/Np-239, G_max and 2005 uncertainties remain source_coefficients_unavailable. docs/M4_T15_Decay_Heat.md.
- M4-T16 MWt bounds: docs/M4_T16_MWt_Bounds.md.
- M4-T18 CFD ignore toggle: docs/M4_T18_CFD_Ignore_Toggle_and_SolverAdapter.md.

### M4-T17 power conversion
- docs/M4_T17_Power_Conversion.md. This M4-T21a ticket does not edit physics/power_conversion or docs/M4_T17_*.
- Balje n_s-d_s diagrams: source_coefficients_unavailable. Scaling evaluation refuses.
- ASME PTC 6: source_coefficients_unavailable. Scaling evaluation refuses.
- Dostal, Driscoll and Hejzlar (2004), MIT-ANP-TR-100: source_coefficients_unavailable. Scaling evaluation refuses.

### M4-T20 Nuclear engineer audit notes applied in M4-T21a
- Natural circulation: coupled Delta T = Q / (m_dot cp); full VHVC geometry; IAEA-TECDOC-1474 Annex 13 independent check; unvalidated loop solver retained.
- Boiling pressure drop: two-phase acceleration and declared form losses are no longer silently zero.
- Chexal-Lellouche labeled 1986 EPRI with approval-record citation mismatch pending sign-off.
- Chen extension above 7.0 MPa unverified; Saha-Zuber ranges still missing; D2O boiling refused.
- Poppendiek 1/16 factor confirmed; FLiBe-UF4 and near-critical CO2 remain refused.
- MCPR defaults, W-3 2.022, CTF quality 0.9, Groeneveld 2007 PDF not retrieved, Tong ONB approximation, D2O CHF unusable.
- TRISO melting citations, NaK boiling estimate, fresh-fuel UO2 3120 K.
- Decay-heat 1e4 s cutoffs aligned; ANS-5.1-2005 gaps remain refused.

## M5-T13 Air as a Brayton working fluid

- CoolProp 8.1.0 fluid name `Air`, pseudo-pure Helmholtz EOS. Runtime citation key from `CoolProp.CoolProp.get_fluid_param_string('Air', 'BibTeX-EOS')`: `Lemmon-JPCRD-2000`.
- CoolProp Air documentation expansion of that key: Eric W. Lemmon, Richard T. Jacobsen, Steven G. Penoncello, and Daniel G. Friend. Thermodynamic Properties of Air and Mixtures of Nitrogen, Argon, and Oxygen from 60 to 2000 K at Pressures to 2000 MPa. J. Phys. Chem. Ref. Data, 29(3):331-385, 2000. doi:10.1063/1.1285884.
- CoolProp 8.1.0 `AbstractState('HEOS', 'Air')` limits queried at implementation: `Tmin() = 59.75` K, `Tmax() = 2000.0` K, `pmax() = 2000000000.0` Pa.
- Compatibility record: `data/power_conversion/cycle_fluid_compatibility.json` `working_fluid_records.Air`. Implementation: `physics/power_conversion/air_properties.py`.

## M5-T14 ORC working fluids for Rankine

CoolProp 8.1.0 Helmholtz EOS backends. Citation keys are the exact runtime strings from `CoolProp.CoolProp.get_fluid_param_string(name, 'BibTeX-EOS')`. Expansions below are the matching entries in CoolProp 8.1.0 `CoolProp/CoolPropBibTeXLibrary.bib`. Validity ranges and critical points are CoolProp `AbstractState('HEOS', name)` `Tmin()`, `Tmax()`, `pmax()`, `T_critical()` and `p_critical()` queried at implementation. Compatibility records: `data/power_conversion/cycle_fluid_compatibility.json` `working_fluid_records`. Implementation: `physics/power_conversion/orc.py`.

- `R245fa`: BibTeX-EOS `Akasaka-JPCRD-2015-R245fa`. CoolPropBibTeXLibrary.bib: Ryo Akasaka, Yong Zhou and Eric W. Lemmon. A Fundamental Equation of State for 1,1,1,3,3-Pentafluoropropane (R-245fa). J. Phys. Chem. Ref. Data, 44:013104, 2015. doi:10.1063/1.4913493. CoolProp limits: `Tmin() = 171.05` K, `Tmax() = 440.0` K, `pmax() = 200000000.0` Pa, `T_critical() = 427.00998969559254` K, `p_critical() = 3650995.024128124` Pa.
- `Toluene`: BibTeX-EOS `Lemmon-JCED-2006`. CoolPropBibTeXLibrary.bib: E.W. Lemmon and R. Span. Short Fundamental Equations of State for 20 Industrial Fluids. J. Chem. Eng. Data, 51:785-850, 2006. doi:10.1021/je050186n. CoolProp limits: `Tmin() = 178.0` K, `Tmax() = 700.0` K, `pmax() = 500000000.0` Pa, `T_critical() = 591.7490789362913` K, `p_critical() = 4126346.9485955853` Pa.
- `Isopentane`: BibTeX-EOS `Lemmon-JCED-2006`. CoolPropBibTeXLibrary.bib: E.W. Lemmon and R. Span. Short Fundamental Equations of State for 20 Industrial Fluids. J. Chem. Eng. Data, 51:785-850, 2006. doi:10.1021/je050186n. CoolProp limits: `Tmin() = 112.65` K, `Tmax() = 500.0` K, `pmax() = 1000000000.0` Pa, `T_critical() = 460.3497947114459` K, `p_critical() = 3378217.2241799296` Pa.
- `n-Pentane`: BibTeX-EOS `Thol-FPE-2019-alkanes-pentane`. CoolPropBibTeXLibrary.bib: M. Thol, T. Uhde, E.W. Lemmon and R. Span. Fundamental Equations of State for Hydrocarbons. Part I. n-Pentane. Fluid Phase Equilib., 2019. Volume, pages and DOI are absent from that BibTeX record and remain `verify upstream`. CoolProp limits: `Tmin() = 143.47` K, `Tmax() = 650.0` K, `pmax() = 780000000.0` Pa, `T_critical() = 469.69999987111663` K, `p_critical() = 3367518.9836068754` Pa.
- Thermal decomposition limits: `not_provided`. No cited decomposition temperature was retrieved. CoolProp `Tmax` is the implemented high-temperature fence.

## M5-T15 true Combined Cycle

- Cycle option `combined_cycle` reuses CoolProp 8.1.0 real-fluid backends already recorded for He, CO2, Air, H2O (IAPWS-IF97) and the M5-T14 ORC fluids. Implementation: `physics/power_conversion/combined_cycle.py`. Compatibility record: `data/power_conversion/cycle_fluid_compatibility.json` `cycles.combined_cycle`.
- Topping component models reuse the existing M4-T17 Brayton evaluators. Bottoming component models reuse the existing M4-T17 Rankine evaluators.
- HRSG energy balance is a counterflow enthalpy balance on those CoolProp states. Ideal-gas and constant-cp shortcuts are not used.
- Pinch-point temperature difference and economizer approach are required cited user inputs. No default pinch or approach was taken from a handbook. `data/power_conversion/efficiency_sources.json` is unchanged.
- HRSG handbook method citation: `verify upstream`.
- Combined Cycle results are pending Nuclear engineer milestone review.

## M5-T17 Containment and vessel-internals dimension sources

Confirmed only after the PDF was opened and the cited section, table, or figure was read. Quoted dimensions and the confirmation record are in `docs/M5_T17_Containment_Dimension_Sources.md`. Existing M2-T20 source lines above are unchanged.

- NRC BWR/4 Technology Manual, Part 2 of 4 (R-104B), NRC ADAMS ML022830833: Table 4.1-1 Mark I containment typical specifications; Section 4.1.2 drywell gap, vent pipes, vent header, and downcomers.
- Browns Ferry UFSAR Amendment 27, Section 5.2, NRC ADAMS ML18022A236: drywell, torus, vent, and downcomer dimensions.
- Browns Ferry UFSAR Amendment 27, Table 5.2-1, NRC ADAMS ML18022A237: drywell free volume, suppression-chamber free volume, pool water volume, and vent submergence.
- Browns Ferry UFSAR Amendment 27, Table 3.3-1, NRC ADAMS ML18022A155: jet-pump throat diameter and steam-separator dimensions. Steam-dryer weight is listed; dryer geometric dimensions were not found.
- Browns Ferry UFSAR Amendment 27, Table 4.3-1a, NRC ADAMS ML18022A205: recirculation-loop pipe sizes and jet-pump dimensions.
- Browns Ferry UFSAR Amendment 28, Chapter 4, NRC ADAMS ML19298B510: Table 4.2-2 and Table 4.3-1 recirculation and jet-pump dimensions.
- Browns Ferry UFSAR Amendment 29, Table 14.12-1, NRC ADAMS ML21286A570: drywell free volume, downcomer submergence, pool volume, and wetwell air volume.
- Rev 2 Design Data Base for Application of Revised DBA Source Term to TVA Browns Ferry, NRC ADAMS ML20129D737: Items 3.1 through 3.4 and Item 7.5, read from page images.
- Peach Bottom UFSAR Revision 28, Chapter 5, NRC ADAMS ML21109A107: Section 5.2.3.2, Section 5.2.3.3, and Table 5.2.1.
- Peach Bottom UFSAR Revision 28, Appendix M, NRC ADAMS ML23062A428: Table M.3.1 drywell and suppression-chamber design data.
- GE BWR/4 Advanced Technology Chapter 6.2, NRC ADAMS ML14140A181: Table 6.2-1 Mark I column labeled BFNP.
- AP1000 DCD Rev. 19 Tier 2 Section 3.8, NRC ADAMS ML11171A431: containment-vessel diameter, height, wall thickness, and equipment-hatch inside diameter.
- AP1000 DCD Rev. 18 Tier 2 Section 3.8, NRC ADAMS ML103480517: containment-vessel diameter, height, and wall thickness.
- AP1000 DCD Rev. 19 Appendix 3H, NRC ADAMS ML11171A441: cylindrical shield-wall outside radius and thickness.
- AP1000 DCD Rev. 19 Section 6.2, NRC ADAMS ML11171A458: Table 6.2.1.1-2 net free volume.
- AP1000 DCD Rev. 19 Section 6.3, NRC ADAMS ML11171A459: Table 6.3-2 IRWST minimum water volume.
- AP1000 DCD Rev. 19 Section 5.1, NRC ADAMS ML11171A450: reactor-coolant-pump count and loop piping inside diameters.
- AP1000 DCD Rev. 19 Section 5.4, NRC ADAMS ML11171A454: Table 5.4-1 reactor-coolant-pump dimensions and Table 5.4-7 loop-piping dimensions.
- AP1000 DCD Rev. 19 Section 5.3, NRC ADAMS ML11171A453: Table 5.3-5 reactor-vessel dimensions.
- AP1000 DCD Rev. 19 Section 4.1, NRC ADAMS ML11171A443: Table 4.1-1 core barrel ID/OD.
- WCAP-16652-NP Rev. 0, NRC ADAMS ML063060046: Table 4.1-1 core barrel ID/OD. The opened PDF title is the WCAP technical report. No containment dimension was confirmed in this accession.
- VEGP 3 and 4 UFSAR Revision 6 Chapter 4, NRC ADAMS ML17172A268: Table 4.1-1 core barrel ID/OD. No containment dimension was confirmed in this accession.
- AP1000 training figures, NRC ADAMS ML11221A079: Figure 2-2 reactor vessel dimensions, read from the figure image.
- NUREG-1793 Chapter 3, NRC ADAMS ML033290034: containment height and free volume, shield-building height, IRWST minimum water height and volume, reactor-coolant-pump height, steam-generator dimensions, and reactor-vessel height.
- NUREG-1793 Chapter 6, NRC ADAMS ML033290054: containment diameter, wall thickness, and net free volume.
- NUREG-1250, NRC ADAMS ML071690245: reactor cavity, reactor-building overall dimensions, steam-collector dimensions, and main-pump header and pipe dimensions, read from page images.
- Soviet Report on the Chernobyl Accident, NRC ADAMS ML15365A567: steam-separator dimensions, circulation-loop pipe sizes, and accident-localization pool water volume, air volume, and water-layer thickness, read from page images.
- Design Features of Soviet RBMK-1000/Chernobyl-4 Reactor, NRC ADAMS ML20202G309: reactor-pit cross-section and depth, and inlet and outlet pigtail dimensions, read from page images.
- IAEA Safety Series No. 75-INSAG-7, opened IAEA PDF: Annex II FIG. II-2 building-section labels and Table II-II equipment counts and nominal bores, read from page images. Allowed for RBMK-1000 by the 30 December 2026 scope decision.
- The Accident at the Chernobyl Nuclear Power Plant and Its Consequences, Part II, Annexes 2 and 7, August 1986 draft working document for the IAEA Experts Meeting: opened public PDF copy. Section 2.1.4 shroud and shield dimensions, Section 2.2 loop dimensions, printed page -52- separator dimensions, and Section 2.10.2.4 pool dimensions, read from page images. The official INIS PDF URL returned HTTP 404. Allowed for RBMK-1000 by the 30 December 2026 scope decision.

## M5-T21 Building-layer dose sources

- PNNL-15870 Rev. 2, Detwiler, McConn, Grimes, Upton, and Engel, April 2021, Compendium of Material Composition Data for Radiation Transport Modeling. Opened PDF. Material #109, Concrete, Regulatory Concrete (developed for U.S. NRC), document pages 93-94. Density and elemental weight fractions were read from the page image. A catalog record was not shipped because the entry does not state temperature, pressure range, or a density correlation, and those fields are required by `docs/schemas/material.schema.json`. Those fields are `source to be identified`.
- Peach Bottom Atomic Power Station Subsequent License Renewal Application Supplement No. 4, NRC ADAMS ML19077A253, March 18, 2019. Opened and read. Sacrificial shield wall inside diameter 24 feet and thickness 27 inches. Used for the BWR/4 feasibility fixture biological-shield radial layer.
- Peach Bottom UFSAR Revision 27, Chapter 12, NRC ADAMS ML19114A159, Section 12.3.4.2. Opened and read. Sacrificial shield approximately 2 ft 3 in thick. Drywell biological shield more than 8 ft of concrete. The drywell shield radii were not confirmed.
