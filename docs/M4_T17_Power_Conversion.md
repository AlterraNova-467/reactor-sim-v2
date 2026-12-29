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

## 4. Heat sinks and balances

Multiple heat sinks are supported. Each sink declares `heat_sink_id`, `heat_sink_type`, `sink_temperature_K` and `sink_pressure_Pa`, plus an explicit split fraction or mass flow when more than one sink is used.

Mass balance and the first-law residual

`Q_in + W_in = Q_out + W_out + losses`

are checked against the numerical tolerance `BALANCE_RELATIVE_TOLERANCE = 1.0e-6`. That tolerance is a numerical setting, not a physics value.

## 5. Result payload

`solve_power_conversion` returns a payload suitable for M4-T19. When `output_path` is given, the same payload is written to `power_conversion_result.json`. The schema is `docs/schemas/power_conversion_result.schema.json`. `result_summary.power_conversion` accepts the M4-T16 bounds fields and the M4-T17 cycle fields.

Reported quantities include gross MWe, generator / pumping / compression / motor / auxiliary / transport losses, net MWe, thermal efficiency (net MWe / MWt), a component state table (P, T, h, s, mass flow, Q, W, dP), balance residuals, and propagated validity flags.

Thermal power is the calculated MWt. A user-supplied MWt override is rejected.

## 6. Numerical settings (not physics values)

| Setting | Value | Role |
| --- | --- | --- |
| `BALANCE_RELATIVE_TOLERANCE` | 1.0e-6 | Mass and energy balance closure |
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
