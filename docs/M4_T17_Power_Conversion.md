# M4-T17 Power Conversion (MWt to MWe)

Ticket: M4-T17 (MWt to MWe power conversion with user-selected cycle and working fluid)
Inputs: M4-T16 calculated MWt; M4-T04 coolant properties; M4-T05 Churchill friction and Idelchik form losses; M4-T08 Friedel two-phase friction; CoolProp 8.1.0; approved record `POWER-CONVERSION-COMPONENTS`
Related rules: Rev 5 Sections 2.7, 0.2, 4.2 M4, AC-10

## 1. Scope

M4-T17 adds:

- `physics/power_conversion/selection.py` — cycle first, then working fluid
- `physics/power_conversion/properties.py` — CoolProp / IAPWS-IF97 real-fluid states
- `physics/power_conversion/components.py` — turbine, pump, compressor, heater, condenser, cooler, recuperator, IHX, pipe, generator, splitter, mixer
- `physics/power_conversion/solver.py` — closed-cycle solve, net MWe, balances
- `physics/power_conversion/inputs.py` — missing efficiency and loss blocking
- `data/power_conversion/cycle_fluid_compatibility.json`
- `data/power_conversion/efficiency_sources.json`
- Schema `docs/schemas/power_conversion_result.schema.json`
- Result filename `power_conversion_result.json` for M4-T19 API/IPC exposure

Existing modules are reused and not reimplemented:

- M4-T04 `evaluate_coolant_state`, `T_from_h`, `saturation_properties`
- M4-T05 `churchill_friction_factor`, `friction_pressure_drop_Pa`, `form_loss_pressure_drop_Pa`
- M4-T08 `friedel_two_phase_multiplier` for two-phase H2O pipes
- M4-T16 `reject_user_mwt_override`

## 2. Selection order

1. The user selects `thermodynamic_cycle`.
2. The user then selects `working_fluid`.
3. The pair is checked against `data/power_conversion/cycle_fluid_compatibility.json`. Incompatible pairs are rejected.

Supported cycles:

| Cycle | Compatible working fluids |
| --- | --- |
| `rankine_steam` | H2O |
| `brayton_gas` | He, CO2 |
| `brayton_sco2_simple` | CO2 |
| `brayton_sco2_recuperated` | CO2 |
| `combined_indirect` | working fluid H2O, He or CO2; primary fluid any M4-T04 coolant except FLiBe-UF4 |

## 3. Component models

Approved equations:

- Turbine: `h_out = h_in - eta_t * (h_in - h_out,s)`
- Pump/compressor: `h_out = h_in + (h_out,s - h_in) / eta_p`
- Recuperator: `Q = effectiveness * Q_max` with pinch check `T_hot(x) >= T_cold(x) + dT_pinch`
- Condenser/cooler: `Q_reject = m * (h_in - h_out)`
- Pipe: Darcy-Weisbach with F3 Churchill and F8 Idelchik; heat loss `U * A * dT_lm`
- Net electric power: generator output minus pump/compressor electrical work minus auxiliary power

No default efficiency, effectiveness, pinch, pressure drop, roughness, U or auxiliary load is supplied. A missing value raises `MissingPowerConversionInputError`.

Balje n_s-d_s, ASME PTC 6 and Dostal 2004 MIT-ANP-TR-100 scaling remain `source_coefficients_unavailable` because those tables were not retrieved and verified. Explicit cited design inputs remain permitted. Uncited explicit inputs require the `Unverified/Extrapolated` tag.

## 4. Heat sinks, heat input and balances

A single heater, steam generator, boiler or intermediate heat exchanger receives the calculated `thermal_power_W`. More than one heat-input component requires an explicit cited `heat_fraction` or `heat_input_W` on each of those components. The split must sum to `thermal_power_W` within `BALANCE_RELATIVE_TOLERANCE`. The solver always asserts that the total heat input equals the calculated `thermal_power_W` within that tolerance. A second heater without an explicit split is refused; `thermal_power_W` is never applied in full to every heater.

Multiple heat sinks are supported only when a splitter is declared. Each sink declares `heat_sink_id`, `heat_sink_type`, `sink_temperature_K` and `sink_pressure_Pa`, plus an explicit split fraction or mass flow when more than one sink is used. Declaring more than one heat sink without a splitter is refused.

The energy residual

`Q_in + W_in = Q_out + W_out + losses`

is checked against the relative numerical tolerance `BALANCE_RELATIVE_TOLERANCE = 1.0e-6`. Mass balance is checked against the absolute numerical tolerance `1.0e-6 kg/s`. Those tolerances are numerical settings, not physics values.

Thermodynamic cycle closure is checked explicitly: the outlet of the final cycle component must match the inlet of the first component in pressure and in enthalpy and temperature within the same relative numerical tolerance.

The Carnot upper bound `eta_carnot = 1 - T_sink_min_K / T_source_max_K` is computed from the minimum declared sink temperature and the maximum evaluated cycle or primary-source temperature. A result with `eta_th >= eta_carnot` is refused.

An optional cited `minimum_exhaust_quality` or `maximum_exhaust_moisture` may be supplied. No default moisture limit is applied. If neither limit is supplied, the result records `no_moisture_limit_supplied`. If a supplied limit is violated, the result is flagged `out_of_validity_range` and `usable_for_final_margins` is False.

Saturated-liquid (`quality = 0`) and saturated-vapour (`quality = 1`) `(h, P)` states are classified from saturation properties. They are valid Rankine pump-inlet and condenser-outlet states. Interior two-phase states keep a computed quality.

Recuperator maximum heat transfer uses pinch-limited end temperatures: the cold stream cannot leave above `T_hot_in - pinch` and the hot stream cannot leave below `T_cold_in + pinch`. Recuperated-cycle pipes are evaluated at their declared positions in the component list.

Intermediate-heat-exchanger transferable heat accounts for both the primary heat-capacity rate `m_primary * (h_primary_in - h_primary_min)` and the secondary capacity. A primary flow that cannot deliver the requested heat raises a capacity-limit error. Undelivered reactor heat is reported as `undelivered_reactor_heat_W`. Heat-exchanger pinch checking is endpoint-only: counterflow endpoint temperature differences are checked. Internal two-phase boiling pinch checking is deferred. A boiling steam-generator pinch check is recorded as endpoint-only in provenance.

## 5. Result payload

`solve_power_conversion` returns a payload suitable for M4-T19. When `output_path` is given, the same payload is written to `power_conversion_result.json`. The schema is `docs/schemas/power_conversion_result.schema.json`. `result_summary.power_conversion` accepts the M4-T16 bounds fields and the M4-T17 cycle fields.

Reported quantities include gross MWe, generator / pumping / compression / motor / auxiliary / transport losses, net MWe, thermal efficiency (net MWe / MWt), a component state table (P, T, h, s, mass flow, Q, W, dP), balance residuals, and propagated validity flags.

Thermal power is the calculated MWt. A user-supplied MWt override is rejected.

## 6. Numerical settings (not physics values)

| Setting | Value | Role |
| --- | --- | --- |
| `BALANCE_RELATIVE_TOLERANCE` | 1.0e-6 | Relative energy-balance, heat-split and cycle-closure tolerance |
| `MASS_BALANCE_ABSOLUTE_TOLERANCE_KG_S` | 1.0e-6 | Absolute mass-balance closure, kg/s |
| `SATURATION_BOUNDARY_RELATIVE_TOLERANCE` | 1.0e-8 | Saturated-liquid / saturated-vapour enthalpy match |
| `RECUPERATOR_PINCH_SEGMENTS` | 32 | Recuperator pinch traverse |
| `PIPE_HEAT_LOSS_MAX_ITERATIONS` | 40 | Pipe U A LMTD iteration cap |
| `PIPE_HEAT_LOSS_RELATIVE_TOLERANCE` | 1.0e-8 | Pipe heat-loss iteration stop |
| recuperated enthalpy tolerance | 1.0e-6 | Recuperator cold-outlet bisection stop |
| recuperated bisection cap | 48 | Recuperator fixed-point iteration cap |

## 7. Tests

```text
pytest physics/tests -k "power_conversion or cycle"
ruff check physics tests data
```

## 8. Deviations / Unavailable

- Balje n_s-d_s diagram values were not retrieved. Scaling evaluation refuses.
- ASME PTC 6 was not retrieved. Scaling evaluation refuses.
- Dostal, Driscoll and Hejzlar (2004) MIT-ANP-TR-100 tables were not retrieved. Scaling evaluation refuses.
- Two-phase pipe pressure drop is implemented for H2O with M4-T08 Friedel. D2O two-phase pipe flow is refused.
- Correlation-fluid entropy (Na, Pb, LBE, NaK-78, FLiBe, FLiNaK) is not evaluated; those fluids are primary-side only on `combined_indirect`.
- `SOURCES.md` is outside the allowed-file list and was not edited.
- Recuperated-cycle iteration and combined/indirect IHX use the declared component set; a missing required component blocks the solve.
- Internal two-phase boiling pinch traverse inside a steam generator or IHX is deferred. Pinch is checked at the heat-exchanger endpoints only.
- `docs/schemas/design.schema.json` is outside the M4-T21b allowed-file list. New optional inputs `heat_fraction`, `heat_input_W`, `minimum_exhaust_quality` and `maximum_exhaust_moisture` are accepted by the solver and are not yet listed on the design schema.
- `SOURCES.md` and `docs/M4_Correlation_Approval_Record.md` were not edited.
- M4-T21 follow-up: `docs/schemas/design.schema.json` now lists optional cited `heat_fraction` and `heat_input_W` on power-conversion components and optional cited `minimum_exhaust_quality` and `maximum_exhaust_moisture` on `power_conversion`.
- Cycle-closure mismatches are reported as thermodynamic cycle closure failures before the energy-balance check.
- An `(h, P)` state 1 J/kg below saturated-liquid `h_f` is classified as liquid.
- The combined-indirect path refuses a secondary reheater or additional heater with an unsupported-reheater message.

## 9. M5-T13 Air as a Brayton working fluid

M5-T13 adds Air to the `brayton_gas` path only. Rankine, sCO2, combined/indirect, Combined Cycle and ORC paths are unchanged. Air is not added as an M4-T04 reactor coolant.

Air states use CoolProp 8.1.0 fluid name `Air`, the pseudo-pure Helmholtz EOS. Ideal-gas and constant-cp shortcuts are not used. The EOS citation recorded from CoolProp runtime metadata is `CoolProp.CoolProp.get_fluid_param_string('Air', 'BibTeX-EOS')` = `Lemmon-JPCRD-2000`. CoolProp Air documentation expands that key as: Eric W. Lemmon, Richard T. Jacobsen, Steven G. Penoncello, and Daniel G. Friend. Thermodynamic Properties of Air and Mixtures of Nitrogen, Argon, and Oxygen from 60 to 2000 K at Pressures to 2000 MPa. J. Phys. Chem. Ref. Data, 29(3):331-385, 2000. doi:10.1063/1.1285884.

CoolProp 8.1.0 `AbstractState('HEOS', 'Air')` reports `Tmin() = 59.75` K, `Tmax() = 2000.0` K and `pmax() = 2000000000.0` Pa. A cycle state outside that fence, or at or below the CoolProp two-phase/condensation boundary, is refused with `CycleFluidOutOfRangeError` and a structured payload. He and CO2 property evaluation is unchanged.

`docs/schemas/design.schema.json` already accepts `working_fluid` as a free string selected after `thermodynamic_cycle`; Air is not added as a schema enum because the Brayton working fluid is not enumerated there.

## 10. M5-T14 ORC working fluids on the Rankine path

M5-T14 adds Organic Rankine Cycle working fluids to the existing `rankine_steam` path. Combined Cycle remains a separate ticket (M5-T15) and is not built. `combined_indirect` behavior is unchanged. ORC fluids are accepted for Rankine only and are rejected for Brayton, sCO2 and combined/indirect paths. Air remains rejected for Rankine. Water Rankine results are unchanged.

The fluid set is `R245fa`, `Toluene`, `Isopentane` and `n-Pentane`, using those exact CoolProp 8.1.0 fluid names. These four fluids are common ORC working fluids spanning low-to-moderate source temperatures. This ticket does not claim cycle efficiency, power output or other performance figures for any of them.

States use the same CoolProp real-fluid property layer already used for water, He, CO2 and Air. Ideal-gas and constant-cp shortcuts are not used. Implementation: `physics/power_conversion/orc.py` with routing in `physics/power_conversion/properties.py`.

EOS citations are the CoolProp runtime keys from `CoolProp.CoolProp.get_fluid_param_string(name, 'BibTeX-EOS')`:

| CoolProp fluid name | BibTeX-EOS |
| --- | --- |
| `R245fa` | `Akasaka-JPCRD-2015-R245fa` |
| `Toluene` | `Lemmon-JCED-2006` |
| `Isopentane` | `Lemmon-JCED-2006` |
| `n-Pentane` | `Thol-FPE-2019-alkanes-pentane` |

CoolProp `CoolPropBibTeXLibrary.bib` expansions of those keys are recorded in `SOURCES.md` and in `data/power_conversion/cycle_fluid_compatibility.json`. The n-Pentane BibTeX record in that library has no volume, pages or DOI; those fields remain `verify upstream`.

Validity ranges and critical points are the CoolProp `Tmin`, `Tmax`, `pmax`, `Tcrit` and `pcrit` values queried at implementation and stored on each compatibility record. A state outside `Tmin`/`Tmax`/`pmax` is refused with `CycleFluidOutOfRangeError` and a structured payload.

Boiler or evaporator pressure at or above CoolProp `pcrit` is refused with `OrcConstraintError`. Supercritical ORC is not modeled. Pinch and Rankine temperature-order violations fail closed with a structured error.

Dry or isentropic turbine exhaust is evaluated from the actual CoolProp state. Superheated vapour has no two-phase quality. A water moisture limit is not applied blindly. An optional cited `minimum_exhaust_quality` or `maximum_exhaust_moisture` is checked only when the actual turbine-exit state has a defined quality.

No cited thermal decomposition temperature was available. Each fluid records `thermal_decomposition_limit.status = not_provided`. The CoolProp `Tmax` fence is the high-temperature bound.

An optional ORC recuperator is not modeled. The existing recuperated solver path is the sCO2 Brayton order compressor -> recuperator -> heater -> turbine -> cooler. That order does not fit the Rankine order pump -> boiler -> turbine -> condenser without a separate Rankine recuperator solver. A recuperator declared on an ORC Rankine design is refused.

`docs/schemas/design.schema.json` already accepts `working_fluid` as a free string, so the Rankine working-fluid field is not enumerated and the schema is unchanged.

`efficiency_sources.json` is unchanged. No new efficiency source was retrieved.

## 11. M5-T15 true Combined Cycle

M5-T15 adds a new cycle option `combined_cycle`. It is distinct from `combined_indirect`. The alias `combined` continues to select `combined_indirect`. Existing Rankine, Brayton, sCO2, Air, ORC and `combined_indirect` results are unchanged.

Reactor heat enters the Brayton topping loop only. The Rankine bottoming loop is driven only by heat recovered from topping turbine exhaust in a counterflow heat-recovery steam generator (HRSG). Implementation: `physics/power_conversion/combined_cycle.py`. Selection requires `thermodynamic_cycle`, then `topping_fluid`, then `bottoming_fluid`.

Topping fluids are the gas Brayton fluids `He`, `CO2` and `Air`. Bottoming fluids are `H2O` and the M5-T14 ORC fluids `R245fa`, `Toluene`, `Isopentane` and `n-Pentane`. An ORC fluid is rejected as a topping fluid. Air is rejected as a bottoming fluid. `combined_indirect` still rejects Air and ORC fluids.

The topping loop reuses the existing closed Brayton component set: compressor, heater, turbine and cooler. The HRSG is inserted after the topping turbine and before the topping cooler. The bottoming loop reuses the existing Rankine pump, turbine and condenser. Both streams use CoolProp real-fluid properties. Ideal-gas and constant-cp shortcuts are not used. Water uses the existing IAPWS-IF97 path.

HRSG pinch-point temperature difference and economizer approach temperature are required cited inputs. No default pinch or approach is supplied. `efficiency_sources.json` is unchanged because no cited default was retrieved. HRSG gas-side and fluid-side pressure drops are required cited inputs and reuse the existing declared pressure-drop convention. No loss coefficient is invented.

The HRSG is discretized into economizer, evaporator and superheater zones. The pinch traverse uses 32 segments per zone, matching the existing recuperator numerical setting `RECUPERATOR_PINCH_SEGMENTS`. The minimum gas-to-fluid temperature difference is checked along the whole profile. A pinch violation, a temperature crossover, exhaust colder than the bottoming inlet, or an infeasible approach fails closed with a structured error. Out-of-range CoolProp states fail closed with `CycleFluidOutOfRangeError`.

Reported Combined Cycle quantities include topping net work, bottoming net work, HRSG duty, stack temperature, overall thermal efficiency (combined net work divided by reactor heat) and the per-loop efficiencies. The closed topping loop rejects residual heat in the topping cooler. Stack heat rejection is zero for that closed loop; stack temperature is the HRSG gas outlet temperature. The first-law check is reactor heat = combined net work + topping cooler rejection + stack rejection + bottoming condenser rejection.

Combined Cycle results carry `pending_nuclear_engineer_milestone_review` and `usable_for_final_margins = False`. The HRSG pinch and approach handbook citation is `verify upstream`.
