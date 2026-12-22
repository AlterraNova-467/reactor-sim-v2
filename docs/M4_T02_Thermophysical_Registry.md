# M4-T02 Thermophysical Correlation Registry

Ticket M4-T02 wires every thermal_conductivity_model, specific_heat_model and viscosity_model ID referenced by data/materials/**/*.json into physics/materials/thermophysical_registry.py, re-exported from physics/materials/thermophysical.py.

## Registry behavior

- 89 unique catalog model IDs are registered: 62 evaluate a cited formula or table, and 27 are registered as source_coefficients_unavailable.
- An unknown model ID raises KeyError naming the ID.
- A registered but unavailable model raises SourceCoefficientsUnavailableError. No constants are invented for these IDs.
- Out-of-range rule (approved M4 proposal Section 1): the cited expression is evaluated at the requested point and returned together with an explicit out_of_validity_range flag carrying correlation, variable, value and valid_range. usable_for_final_margins is False. Values are not clamped and tables are not extrapolated past their endpoints; if the cited expression cannot be evaluated, value is None and the flag remains.
- The validity temperature range of each model is the intersection of every catalog record range that references it and the source validity range where the source states one. evaluate_thermophysical_model accepts material_temp_range_K so a caller can apply a narrower catalog record range, for example the TRISO UO2 kernel record [298, 2000] K.
- Legacy M2 functions keep their existing raising behavior so existing tests are unchanged.

## Implemented models (62)

| Model ID | Property | Unit | Validity T (K) | Formula or basis |
|---|---|---|---|---|
| ag_in_cd_matpro_cp | specific_heat | J/(kg*K) | [293.0, 1073.0] | MATPRO Ag-In-Cd specific heat |
| ag_in_cd_matpro_k | thermal_conductivity | W/(m*K) | [300.0, 1073.0] | MATPRO Ag-In-Cd conductivity |
| b4c_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | MATPRO B4C specific heat |
| b4c_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | MATPRO B4C conductivity |
| be_tprc_cp | specific_heat | J/(kg*K) | [293.0, 1560.0] | cp = 1000 * (2.1097 + 0.985e-3*T) |
| be_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 1560.0] | lambda = 202.5 - 0.1723*T + 5.467e-5*T**2 (IAEA tutorial Eq. 4.9) |
| beo_tprc_cp | specific_heat | J/(kg*K) | [298.0, 2300.0] | BeO cp two-branch equation (IAEA tutorial) |
| cadmium_crc_k | thermal_conductivity | W/(m*K) | [293.0, 594.0] | linear interpolation of MATPRO cadmium conductivity table, solid |
| coolprop_co2_cp | specific_heat | J/(kg*K) | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(C) for CarbonDioxide |
| coolprop_co2_k | thermal_conductivity | W/(m*K) | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(L) for CarbonDioxide |
| coolprop_co2_mu | viscosity | Pa*s | [220.0, 1500.0] | CoolProp 8.1.0 PropsSI(V) for CarbonDioxide |
| coolprop_d2o_cp | specific_heat | J/(kg*K) | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(C) for HeavyWater |
| coolprop_d2o_k | thermal_conductivity | W/(m*K) | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(L) for HeavyWater |
| coolprop_d2o_mu | viscosity | Pa*s | [276.97, 800.0] | CoolProp 8.1.0 PropsSI(V) for HeavyWater |
| coolprop_h2o_cp | specific_heat | J/(kg*K) | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(C) for Water |
| coolprop_h2o_k | thermal_conductivity | W/(m*K) | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(L) for Water |
| coolprop_h2o_mu | viscosity | Pa*s | [273.16, 1073.15] | CoolProp 8.1.0 PropsSI(V) for Water |
| coolprop_he_cp | specific_heat | J/(kg*K) | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(C) for Helium |
| coolprop_he_k | thermal_conductivity | W/(m*K) | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(L) for Helium |
| coolprop_he_mu | viscosity | Pa*s | [100.0, 2000.0] | CoolProp 8.1.0 PropsSI(V) for Helium |
| flibe_ornl_2006_cp | specific_heat | J/(kg*K) | [732.0, 1273.0] | 0.577 cal/(g*degC) (ORNL/TM-2006/12 Table 7) |
| flibe_ornl_2006_k | thermal_conductivity | W/(m*K) | [732.0, 1273.0] | 1.0 W/(m*K) (ORNL-TM-2316 L2B, temperature dependence neglected as first approximation) |
| flibe_ornl_2006_mu | viscosity | Pa*s | [732.0, 1273.0] | 0.116*exp(3755/T) cP |
| flinak_ornl_2006_cp | specific_heat | J/(kg*K) | [727.0, 1273.0] | (0.2333 + 2.54e-4*T) cal/(g*degC) |
| flinak_ornl_2006_k | thermal_conductivity | W/(m*K) | [727.0, 1273.0] | Ignatiev-Khoklov Eq. (6) with M = 41.3 g/mol |
| flinak_ornl_2006_mu | viscosity | Pa*s | [727.0, 1273.0] | 0.04*exp(4170/T) cP |
| graphite_iaea_1154_cp | specific_heat | J/(kg*K) | [298.0, 3000.0] | graphite cp MATPROP equations (IAEA tutorial Eqs. 4.2 and 4.3) |
| hafnium_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 6.3.1.2 Eq. (7) divided by 178.4 g/mol |
| ht9_leibowitz_1988_k | thermal_conductivity | W/(m*K) | [293.0, 1100.0] | Eq. (6) to 1027 K, Eq. (7) above 1050 K (Leibowitz and Blomquist 1988) |
| lbe_oecd_nea_2015_cp | specific_heat | J/(kg*K) | [400.0, 1100.0] | OECD-NEA Eq. (2.51) |
| lbe_oecd_nea_2015_k | thermal_conductivity | W/(m*K) | [400.0, 1100.0] | lambda = 3.284 + 1.617e-2*T - 2.305e-6*T**2 |
| lbe_oecd_nea_2015_mu | viscosity | Pa*s | [400.0, 1100.0] | mu = 4.94e-4*exp(754.1/T) |
| lead_oecd_nea_2015_cp | specific_heat | J/(kg*K) | [600.6, 1300.0] | cp = 176.2 - 4.923e-2*T + 1.544e-5*T**2 - 1.524e6/T**2 |
| lead_oecd_nea_2015_k | thermal_conductivity | W/(m*K) | [600.6, 1300.0] | lambda = 9.2 + 0.011*T |
| lead_oecd_nea_2015_mu | viscosity | Pa*s | [601.0, 1473.0] | eta = 4.55e-4*exp(1069/T) |
| mox_carbajo_2001_cp | specific_heat | J/(kg*K) | [298.0, 1800.0] | molar-fraction weighted UO2 and PuO2 heat capacities |
| mox_carbajo_2001_k | thermal_conductivity | W/(m*K) | [500.0, 3000.0] | IAEA 2008 tutorial Eqs. (2.62)-(2.64) |
| nak78_foust_1972_cp | specific_heat | J/(kg*K) | [336.35, 1058.0] | Foust Eq. (1.59) converted to SI |
| nak78_foust_1972_k | thermal_conductivity | W/(m*K) | [423.15, 953.15] | Foust Eq. (1.53) converted to SI |
| nak78_foust_1972_mu | viscosity | Pa*s | [260.5, 1058.0] | Foust Eqs. (1.18) and (1.19) with catalog NaK-78 density |
| sic_snead_2007_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | cp = 925.65 + 0.3772*T - 7.9259e-5*T**2 - 3.1946e7/T**2 |
| sic_snead_2007_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | k = 1 / (-0.0003 + 1.05e-5*T) |
| sodium_anl_re_95_2_cp | specific_heat | J/(kg*K) | [371.0, 1500.0] | dH/dT of ANL-RE-95/2 liquid sodium enthalpy |
| sodium_anl_re_95_2_k | thermal_conductivity | W/(m*K) | [371.0, 1500.0] | ANL-RE-95/2 sodium conductivity |
| sodium_anl_re_95_2_mu | viscosity | Pa*s | [371.0, 1500.0] | ln eta = -6.4406 - 0.3958*ln T + 556.835/T |
| ss304_asme_cp | specific_heat | J/(kg*K) | [300.0, 1673.0] | cp = 326 + 0.298*T - 9.56e-5*T**2 (MATPRO) |
| ss304_asme_k | thermal_conductivity | W/(m*K) | [300.0, 1671.0] | lambda = 7.58 + 0.0189*T (MATPRO) |
| ss316_asme_cp | specific_heat | J/(kg*K) | [293.0, 1648.0] | cp = 462 + 0.134*T |
| ss316_asme_k | thermal_conductivity | W/(m*K) | [293.0, 1648.0] | lambda = 9.248 + 0.01571*T |
| triso_pyc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | PARFUME PyC conductivity 4.0 W/(m*K) |
| triso_uco_k | thermal_conductivity | W/(m*K) | [298.0, 2000.0] | PARFUME kernel conductivity |
| uc_storms_cp | specific_heat | J/(kg*K) | [298.0, 2300.0] | 1000 * (0.2397 - 5.068e-6*T + 1.7604e-8*T**2 - 3488.1/T**2) |
| uc_storms_k | thermal_conductivity | W/(m*K) | [323.15, 2300.0] | UC conductivity in deg C with porosity factor (1-P)/(1+P) |
| un_hayes_1990_cp | specific_heat | J/(kg*K) | [298.0, 2600.0] | Hayes UN cp Einstein form |
| un_hayes_1990_k | thermal_conductivity | W/(m*K) | [298.0, 1923.0] | k = 1.864*exp(-2.14*P)*T**0.361 |
| uo2_iaea_1496_cp | specific_heat | J/(kg*K) | [298.15, 3120.0] | IAEA-TECDOC-1496 6.1.1.1 Eq. (2) divided by 270.0277 g/mol |
| uo2_iaea_1496_k_T_Bu_p | thermal_conductivity | W/(m*K) | [298.0, 2000.0] | IAEA-TECDOC-1496 6.1.1.7 Fink (2000) with Maxwell-Eucken porosity and 6.1.2 Lucuta burnup factors |
| yh2_shivprasad_2020_cp | specific_heat | J/(kg*K) | [298.0, 773.0] | cp = 34.44 + 4.26e-2*T - 1.32e6/T**2 J/(mol*K) |
| yh2_shivprasad_2020_k | thermal_conductivity | W/(m*K) | [298.0, 773.0] | k = 1 / (6.50e-3 + 2.61e-5*T) |
| zircaloy_iaea_1496_cp | specific_heat | J/(kg*K) | [293.0, 2000.0] | IAEA-TECDOC-1496 6.2.1.1 alpha, transition and beta equations |
| zircaloy_iaea_1496_k | thermal_conductivity | W/(m*K) | [300.0, 1800.0] | lambda = 12.767 - 5.4348e-4*T + 8.9818e-6*T**2 |
| zirconium_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | lambda = 8.8527 + 7.0820e-3*T + 2.5329e-6*T**2 + 2.9918e3/T |

## Registered but blocked: cited coefficients not verified (27)

| Model ID | Property | Unit | Validity T (K) | Formula or basis |
|---|---|---|---|---|
| beo_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 2300.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| er2o3_crc_k | thermal_conductivity | W/(m*K) | [293.0, 1800.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| eu2o3_crc_k | thermal_conductivity | W/(m*K) | [293.0, 1800.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| flibe_uf4_ornl_cp | specific_heat | J/(kg*K) | [732.0, 1200.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| flibe_uf4_ornl_k | thermal_conductivity | W/(m*K) | [732.0, 1200.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| flibe_uf4_ornl_mu | viscosity | Pa*s | [732.0, 1200.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| gd2o3_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| graphite_iaea_1154_k | thermal_conductivity | W/(m*K) | [293.0, 3000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| hafnium_iaea_1496_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| hastelloy_n_ornl_cp | specific_heat | J/(kg*K) | [293.0, 1200.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| hastelloy_n_ornl_k | thermal_conductivity | W/(m*K) | [293.0, 1200.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| ht9_leibowitz_1988_cp | specific_heat | J/(kg*K) | [293.0, 1100.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| inconel_600_asme_cp | specific_heat | J/(kg*K) | [293.0, 1273.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| inconel_600_asme_k | thermal_conductivity | W/(m*K) | [293.0, 1273.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| inconel_718_asme_cp | specific_heat | J/(kg*K) | [293.0, 1273.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| inconel_718_asme_k | thermal_conductivity | W/(m*K) | [293.0, 1273.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| lead_solid_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 600.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| pyrex_corning_k | thermal_conductivity | W/(m*K) | [293.0, 800.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| rpv_steel_asme_cp | specific_heat | J/(kg*K) | [293.0, 973.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| rpv_steel_asme_k | thermal_conductivity | W/(m*K) | [293.0, 973.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| triso_buffer_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| tungsten_tprc_k | thermal_conductivity | W/(m*K) | [293.0, 3000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| u10zr_kim_2014_k | thermal_conductivity | W/(m*K) | [298.0, 1173.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| u10zr_metallic_cp | specific_heat | J/(kg*K) | [298.0, 1300.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| zrb2_crc_k | thermal_conductivity | W/(m*K) | [293.0, 2000.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| zrh_simnad_1981_cp | specific_heat | J/(kg*K) | [293.0, 1100.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |
| zrh_simnad_1981_k | thermal_conductivity | W/(m*K) | [293.0, 1100.0] | source coefficients not verified from an available authoritative source; evaluation blocked rather than using invented constants |

Reasons:

- CRC Handbook, TPRC and ASME BPVC tables (er2o3_crc_k, eu2o3_crc_k, pyrex_corning_k, zrb2_crc_k, lead_solid_tprc_k, tungsten_tprc_k, rpv_steel_asme_k, rpv_steel_asme_cp, inconel_600_asme_k, inconel_600_asme_cp, inconel_718_asme_k, inconel_718_asme_cp, hastelloy_n_ornl_k, hastelloy_n_ornl_cp) are not available as verified numeric tables in the sources gathered for this ticket.
- beo_tprc_k: BeO conductivity is tabulated in the IAEA 2008 tutorial, but no equation was verified.
- graphite_iaea_1154_k: IAEA-TECDOC-1154 gives room-temperature conductivity only; no temperature-dependent correlation was verified.
- gd2o3_iaea_1496_k: the cited IAEA-TECDOC-1496 Section 6.1.3.2 covers (U,Gd)O2, not pure Gd2O3.
- hafnium_iaea_1496_k: no hafnium conductivity equation was found in the cited section.
- ht9_leibowitz_1988_cp: Leibowitz and Blomquist (1988) reports conductivity and expansion, not specific heat.
- flibe_uf4_ornl_k, flibe_uf4_ornl_cp, flibe_uf4_ornl_mu: the catalog fuel salt is LiF-BeF2-UF4 (66-33-1); the ORNL-TM-2316 property tables cover other compositions, and no composition-specific equation was verified.
- triso_buffer_k: the PARFUME buffer equation as printed gives zero conductivity at theoretical density, which contradicts its own text that the conductivity is 4 W/(m*K) there; it was not coded until the equation is confirmed.
- u10zr_kim_2014_k: the Kim et al. (2014) equation was not obtained; the Ogata equation in the FCRD handbook is a different correlation.
- u10zr_metallic_cp: FCRD handbook Eq. 27 is for U-9 wt% Zr and its printed unit is inconsistent with its magnitude.
- zrh_simnad_1981_k, zrh_simnad_1981_cp: Simnad (1981) was not obtained; a secondary citation gives a U-ZrH1.6 conductivity equation, which is not the catalog ZrH material.

## Source notes for implemented models

- Several catalog citations point to sources that were not the ones used for coefficients (B4C cites IAEA-TECDOC-1496 Section 6.3, which covers hafnium; cadmium cites CRC; graphite cp cites IAEA-TECDOC-1154; Be cp cites TPRC; UC cp cites Storms; MOX cites Carbajo et al. 2001). The coefficient source actually used is recorded in each model's citation note.
- be_tprc_cp uses 2.1097 + 0.985e-3*T kJ/(kg*K). The printed Eq. (4.8) inverse term does not reproduce Table 4.11; the table matches the linear expression.
- uc_storms_cp multiplies Eq. (2.81) by 1000 because Table 2.36 shows about 200 J/(kg*K) at 298 K while the equation is printed in J/(kg*K).
- MOX correlations are the IAEA 2008 tutorial correlations for the reference composition (U0.8Pu0.2)O2. The catalog MOX composition is about 4.7 mol% PuO2, so the composition basis needs Nuclear engineer review.
- FLiBe conductivity and specific heat are cited constants (temperature dependence neglected by the sources). Conductivity being constant is in tension with the NN-46 non-constant conductivity rule and needs review.
- triso_pyc_k is the cited PARFUME constant 4.0 W/(m*K), also in tension with NN-46.

## LBE enthalpy correction

lbe_oecd_nea_2015_state h(T) now includes +(1.25e-5/3)*(T**3 - 398.0**3) + 4.56e5*(1/T - 1/398.0), the integrals of the T**2 and -1/T**2 terms of cp(T) (OECD-NEA 2015 Eq. 2.51), referenced to T_M,0 = 398.0 K (Eq. 2.55). The exact coefficient 1.25e-5/3 is used rather than the handbook's rounded 4.167e-6, so dh/dT equals cp(T).

| T (K) | Integral of cp from 398 K (J/kg) | h before (J/kg) | h after (J/kg) | Relative error before | Relative error after |
|---|---|---|---|---|---|
| 500 | 15029.576857 | 15005.158800 | 15029.576857 | 1.62e-3 | 2.8e-15 |
| 800 | 58057.076857 | 56762.158800 | 58057.076857 | 2.23e-2 | 1.1e-14 |
| 1100 | 99525.122311 | 94973.158800 | 99525.122311 | 4.57e-2 | 1.3e-15 |

## Housekeeping

data/calibration/preset_budgets.json accuracy_criterion.shannon_entropy_criterion_review_status changed from proposed_for_m3_t22_review to approved_by_nuclear_engineer_and_nova_2026_12_21, as approved by Nova. No test referenced the old string.
