# M4-T04 Coolant Properties

Ticket: M4-T04 (Coolant properties for all 10 coolants with validity handling)
Branch: ticket/M4-T04, branched from ticket/M4-T02-closeout at e63f685
Inputs: docs/M4_Correlation_Approval_Record.md, data/thermal_hydraulics/approved_correlations.json (M4-T01), physics/materials/thermophysical_registry.py and physics/materials/thermophysical.py (M4-T02), physics/materials/density.py (M2-T14), data/materials/coolants/*.json

## 1. Module and API

Module: physics/thermal_hydraulics/coolant_properties.py. Key symbols are re-exported from physics/thermal_hydraulics/__init__.py.

| Function | Purpose |
| --- | --- |
| evaluate_coolant_state(coolant_id, temp_K, pressure_Pa) | rho [kg/m^3], k [W/(m*K)], cp [J/(kg*K)], mu [Pa*s], h [J/kg], Pr = cp*mu/k at (T, P) |
| coolant_property(coolant_id, name, temp_K, pressure_Pa) | one property as CoolantPropertyValue |
| T_from_h(coolant_id, h_J_kg, pressure_Pa) | inverse T(h, P) for axial enthalpy integration in M4-T05..M4-T08 |
| saturation_properties(coolant_id, pressure_Pa) | H2O and D2O: T_sat, P_sat(T_sat), h_f, h_g, h_fg, rho_f, rho_g, mu_f, mu_g, k_f, k_g, cp_f, cp_g, sigma |
| saturation_temperature_K(coolant_id, pressure_Pa), saturation_pressure_Pa(coolant_id, temp_K) | T_sat(P) and P_sat(T) for H2O and D2O |
| water_backend_cross_check(temp_K, pressure_Pa), water_saturation_backend_cross_check(pressure_Pa) | IF97::Water vs Water (IAPWS-95) comparison |
| coolant_validity_ranges(coolant_id) | catalog and approved-record validity ranges |
| resolve_coolant_id(coolant_id) | canonical ID; accepts catalog IDs such as coolant.sodium and aliases such as sCO2 |

Pressure is in Pa at the API boundary. Every result carries property_backends (backend or model ID per property), backend, phase, flags, out_of_validity_range, usable_for_final_margins, notes and an as_dict() serialization. Flags reuse the M4-T02 ValidityFlag (flag, correlation, variable, value, valid_range).

Coolant IDs: H2O, D2O, He, CO2 (aliases sCO2, CO2/sCO2), Na, Pb, LBE, NaK-78, FLiBe, FLiNaK. Unknown IDs raise UnknownCoolantError.

## 2. Backends and sources

| Coolant | rho | k, cp, mu | h | Approved record |
| --- | --- | --- | --- | --- |
| H2O | IF97::Water primary, Water fallback | IF97::Water primary, Water fallback | IF97::Water primary, Water fallback | PROP-H2O-IF97 |
| D2O | CoolProp HeavyWater | CoolProp HeavyWater | CoolProp HeavyWater | PROP-D2O-COOLPROP |
| He | CoolProp Helium | CoolProp Helium | CoolProp Helium | PROP-HE-COOLPROP |
| CO2/sCO2 | CoolProp CarbonDioxide (Span-Wagner) | CoolProp CarbonDioxide | CoolProp CarbonDioxide | PROP-CO2-COOLPROP |
| Na | density.py sodium_anl_re_95_2_liquid | registry sodium_anl_re_95_2_k/cp/mu | analytic integral of sodium_anl_re_95_2_cp | PROP-NA-FINK-1995 |
| Pb | density.py lead_oecd_nea_2015_liquid | registry lead_oecd_nea_2015_k/cp/mu | analytic integral of lead_oecd_nea_2015_cp | PROP-PB-OECD-NEA-2015 |
| LBE | density.py lbe_oecd_nea_2015_liquid | registry lbe_oecd_nea_2015_k/cp/mu | thermophysical.lbe_oecd_nea_2015_state inside 400-1100 K, same integral terms outside | PROP-LBE-OECD-NEA-2015-ENTHALPY |
| NaK-78 | density.py nak78_foust_1972_liquid | registry nak78_foust_1972_k/cp/mu | analytic integral of nak78_foust_1972_cp | PROP-NAK78-FOUST-1972 |
| FLiBe | density.py flibe_ornl_2006_liquid | registry flibe_ornl_2006_k/cp/mu | analytic integral of flibe_ornl_2006_cp | PROP-FLIBE-ORNL-2006 |
| FLiNaK | density.py flinak_ornl_2006_liquid | registry flinak_ornl_2006_k/cp/mu | analytic integral of flinak_ornl_2006_cp | PROP-FLINAK-ORNL-2006 |

H2O follows approval record item 1: IF97::Water is primary and CoolProp Water (IAPWS-95) is the cross-check and the fallback for any property IF97::Water cannot evaluate at the requested state. The backend actually used is recorded per property. In CoolProp 8.1.0, IF97::Water supplies rho, h, cp, k and mu, and supplies surface tension on the saturation line, so the fallback is exercised only where IF97::Water rejects the state (for example pressures below its lower pressure limit). The fallback never hides an out-of-range state: catalog range flags still apply.

Liquid-metal and molten-salt k, cp and mu come from the M4-T02 registry through evaluate_thermophysical_model, and densities from the M2 density registry, so each cited formula has a single source of truth. flibe_ornl_2006_k (1.0 W/(m*K)) and flibe_ornl_2006_cp (0.577 cal/(g*degC)) keep the M4-T02 cited_temperature_independent tag, which is propagated to the state tags. The sodium density guard in density.py (tau clamped to at least 1e-9) is never used: at or above the 2503.7 K critical temperature the density is returned as None with a flag.

### Enthalpy reference temperatures

h(T) - h(T_ref) is the analytic integral of the registered cited cp(T):

| Coolant | T_ref [K] | Basis |
| --- | --- | --- |
| Na | 370.98 | cited melting point, sodium.json |
| Pb | 600.6 | cited melting point, lead.json |
| LBE | 398.0 | OECD-NEA 2015 Eq. 2.55 T_M,0, fixed in M4-T02 |
| NaK-78 | 260.5 | cited melting point, nak_78.json |
| FLiBe | 732.0 | cited melting point, flibe.json |
| FLiNaK | 727.0 | cited melting point, flinak.json |

Only enthalpy differences matter for channel energy balances, so the choice of T_ref is a documented convention. T_from_h uses the same reference. Unit tests verify dh/dT = cp(T) by central differences and compare h against Simpson integration of the registry cp(T).

CoolProp enthalpies (H2O, D2O, He, CO2) use the CoolProp reference states.

### T_from_h

- CoolProp coolants: bisection on the forward h(T, P) of the primary backend (CoolProp's own (H, P) flash for IF97::Water deviates by up to about 0.02 K, so it is not used). Below the critical pressure the liquid and vapor branches are searched separately, and an enthalpy between h_f and h_g returns T_sat(P) with phase two_phase and usable_for_final_margins False.
- Liquid metals and salts: bisection on the analytic h(T) over [150, 6000] K, where h(T) is monotonic.
- If no temperature reproduces the enthalpy, temp_K is None with an out_of_validity_range domain flag.

## 3. Validity handling

The approved out-of-range rule (proposal Section 1, RULE-OUT-OF-VALIDITY-RANGE) is applied without clamping or silent extrapolation:

1. Coolant-level catalog ranges of T and P (data/materials/coolants/*.json), which match the approved records.
2. Per-property cited ranges from the M4-T02 registry (for example NaK-78 k 423.15-953.15 K and cp 336.35-1058 K, lead k and cp to 1300 K, lead mu 601-1473 K) and catalog pressure ranges.
3. Freezing bounds: T below the cited melting point (Na 370.98 K, Pb 600.6 K, LBE 398.0 K, NaK-78 260.5 K, FLiBe 732.0 K, FLiNaK 727.0 K).
4. Boiling bound: T above the cited normal boiling point where the catalog records one (Na 1154.7 K at 0.101325 MPa).
5. Backend domain errors: if a CoolProp call or cited expression cannot be evaluated, that property is None and a flag records the backend error. No fallback guess is substituted.
6. Two-phase saturation states at (T, P) for H2O, D2O and CO2: single-phase properties are undefined, so values are None and the state is flagged; saturation_properties returns the saturated liquid and vapor values.

Any flag sets out_of_validity_range True and usable_for_final_margins False on the affected property and on the state. Out-of-range correlation values are the cited expression evaluated at the requested point (M4-T02 convention), returned together with the flags.

CO2 states report the approved near-critical band (CO2-NEAR-CRITICAL-FLAG-BAND: 0.95 P_c to 1.5 P_c and within 30 K of the pseudocritical temperature, taken as the cp maximum at the given pressure) in the state info for M4-T07. The band applies to constant-property Gnielinski, not to the CoolProp property values, so it does not flag the properties.

## 4. FLiBe-UF4

FLiBe-UF4 is recognized but refused: evaluate_coolant_state, T_from_h and saturation_properties raise SourceCoefficientsUnavailableError because flibe_uf4_ornl_cp, flibe_uf4_ornl_k and flibe_uf4_ornl_mu are source_coefficients_unavailable (Nuclear engineer M4-T02 consultation). Pure FLiBe values are never substituted.

## 5. Reference-point comparisons (unit tests)

| Case | Comparison |
| --- | --- |
| H2O IAPWS-IF97 verification points (region 1: 300 K/3 MPa, 300 K/80 MPa, 500 K/3 MPa; region 2: 300 K/0.0035 MPa, 700 K/0.0035 MPa, 700 K/30 MPa) | v, h, cp match the published verification values within relative 1e-8 |
| H2O PWR 15.5 MPa, 580 K | rho 711.872 kg/m^3; IF97 vs Water relative differences below 0.1 % for rho, h, cp, k, mu |
| H2O BWR 7.0 MPa saturation | T_sat 558.980 K, h_f 1267.437 kJ/kg, h_g 2772.569 kJ/kg, rho_f 739.724 kg/m^3, rho_g 36.524 kg/m^3, sigma 0.017633 N/m |
| H2O 0.101325 MPa | T_sat 373.1243 K, h_fg about 2256.4 kJ/kg |
| D2O 10 MPa saturation | T_sat 583.172 K, h_f 1348.384 kJ/kg, h_g 2528.072 kJ/kg; normal boiling point between 374 and 375 K |
| He 900 K, 7 MPa | rho and cp within 1 % of ideal monatomic helium |
| Na 673.15 K | rho 857.73 kg/m^3, k 69.471 W/(m*K) |
| LBE, Na, Pb, NaK-78, FLiBe, FLiNaK | rho, k, cp, mu identical to the density and thermophysical registries; FLiBe cp 2414.168 J/(kg*K), k 1.0 W/(m*K) |

## 6. Verification

- Targeted: pytest physics/tests -k "coolant_properties or th_properties"
- Full: pytest -q
- python data/schema_validator.py
- ruff check physics tests data

Results are recorded in the M4-T04 END log entry in the comms agent.log.
