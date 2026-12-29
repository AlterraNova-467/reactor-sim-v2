# M4-T11 CHF, DNBR and MCPR

Ticket: M4-T11 (CHF, DNBR and BWR MCPR from the 2006 Groeneveld look-up table plus the W-3 PWR cross-check, with built-in cited limit selections)
Branch: cursor/m4-t11-chf-dnbr-mcpr-9b08
Inputs: docs/M4_Correlation_Approval_Record.md items 10 and 11; approved records C1-GROENEVELD-2006-LUT, C1-D2O-FLUID-SCALING, C1-RBMK-MCPR-PRIMARY, C2-W3-TONG-1967, C3-DNBR-MCPR-DEFINITIONS, LIMIT-DNBR-DEFAULT and LIMIT-MCPR-DEFAULT; M4-T03 mesh and power mapping; M4-T04 saturation and enthalpy; M4-T05 channel geometry; M4-T08 equilibrium quality.
Related rules: Rev 5 Section 2.6, NN-31

## 1. Scope

M4-T11 adds `physics/thermal_hydraulics/chf.py`, re-exported from `physics/thermal_hydraulics/__init__.py`:

- 2006 Groeneveld look-up table CHF by trilinear interpolation, multiplied by approved correction factors K1-K8.
- D2O CHF by the approved fluid-to-fluid matching groups, with `fluid_scaling_applied` logged.
- DNBR(z) and MDNBR on every pin from the M4-T03 mesh and mapped power.
- Channel CPR by increasing channel power at fixed inlet until minimum DNBR = 1, and MCPR as the minimum channel CPR for BWR-type conditions.
- W-3 CHF and DNBR as the PWR cross-check inside the cited W-3 range, reported not applicable outside that range.
- Built-in cited thermal-limit selection. Free numeric entry is rejected.

Existing M4-T05, M4-T08 and M4-T10 modules are reused. Table values are read from the M4-T01 staged file and are not typed in this module.

## 2. Look-up table provenance

The 2006 table was already staged by M4-T01. This ticket re-verified the staged copy and did not rewrite table values.

| Item | Value |
| --- | --- |
| Staged JSON | `data/thermal_hydraulics/groeneveld_2006_chf_lut.json` |
| Raw source file | `data/thermal_hydraulics/groeneveld_2006_chf_lut_source_2006LUTdata.txt` |
| Raw source URL | `https://raw.githubusercontent.com/greenwoodms06/2006_Groeneveld_CriticalHeatFlux_LUT/d1748d83e0f0e284265804612eb6c9ed50f7543f/2006LUTdata.txt` |
| Raw SHA-256 | `bd113fe78e43697200b7af69151dde4ce159e9b2b8be1f615f7e54778aa0e92c` |
| Raw size | 54218 bytes |
| Retrieval date of the staged file | 2026-12-21 (M4-T01) |
| Re-download check | 2026-12-28: re-downloaded `2006LUTdata.txt`; SHA-256 matched the staged file |
| Published table | Groeneveld et al. (2007), Nucl. Eng. Des. 237(15):1909-1922; complete 24-pressure table in Groeneveld (2019), NUREG/KM-0011 Appendix C |
| NUREG/KM-0011 PDF | `https://www.nrc.gov/docs/ML1902/ML19029B306.pdf`, SHA-256 `de22ad2cde0e4162a6f40d0de5fdafabec46947548bd77b6fc8b61d0dc2ae5e8` |
| Dimensions | 24 pressures x 21 mass fluxes x 23 qualities = 11592 entries, CHF in kW/m^2 |
| Interpolation | Trilinear in pressure, mass flux and quality. No extrapolation. |

`SOURCES.md` is outside the M4-T11 allowed-file list and was not edited. Provenance for this ticket is recorded here and in the staged M4-T01 table record.

## 3. Table node and interpolation verification

Published nodes reproduced exactly by `lookup_table_node_kW_m2`:

| Pressure | Mass flux | Quality | CHF (kW/m^2) | Source |
| --- | --- | --- | --- | --- |
| 0.1 MPa | 0 | -0.50 | 8111 | NUREG/KM-0011 Appendix C, PDF page 108, first row; Groeneveld et al. (2007) Appendix B |
| 0.1 MPa | 0 | -0.40 | 7252 | NUREG/KM-0011 Appendix C, PDF page 108, first row |
| 0.1 MPa | 50 | -0.50 | 8317 | NUREG/KM-0011 Appendix C, PDF page 108 |
| 1.0 MPa | 500 | -0.30 | 8703 | Groeneveld et al. (2007) Appendix B cell recorded in M4-T01 |
| 0.3 MPa | 750 | 0.60 | 656 | Groeneveld et al. (2007) Appendix B cell recorded in M4-T01 |
| 10 MPa | 2000 | 0.00 | 4131 | Staged-table node; trilinear look-up at the node returns the same value |

Feldman (2014) ANL/GTRI/TM-14/1 Figure 1 interpolated examples, reproduced by `trilinear_lut_chf_kW_m2` to 1e-9 kW/m^2:

| Pressure | Mass flux | Quality | Published CHF (kW/m^2) |
| --- | --- | --- | --- |
| 1.7 bar | 8000 | 0.0 | 5795.2 |
| 5.0 bar | 5750 | -0.15 | 10847.5 |
| 1.0 bar | 0 | -0.5 | 8111.0 |
| 210 bar | 8000 | 1.0 | 0.0 |

A request at 22 MPa returns no CHF, sets `out_of_validity_range`, and sets `usable_for_final_margins = False`. The table is not extrapolated.

## 4. CHF methods

### 4.1 Groeneveld 2006 LUT

`CHF = CHF_LUT(P, G, X) * K1 * K2 * K3 * K4 * K5 * K6 * K7 * K8`.

Approved table limits used here: 0.1-21 MPa, 0-8000 kg/(m^2 s), quality -0.5 to 1.0. CTF Theory Manual 4.4 prints a Groeneveld quality range xe = -0.5 to 0.9. Qualities above 0.9 are evaluated with the staged table and flagged against that CTF printed limit.

Correction factors follow the retrieved CTF Theory Manual Version 4.4, ORNL/SPR-2023/3125, Section 12.9.5, Eqs. (562)-(570), page images of document pages 170-172:

| Factor | Form used |
| --- | --- |
| K1 | `(0.008/D_h)^0.5` for D_h below 0.025 m; 0.57 for D_h >= 0.025 m. D_h outside 0.003-0.025 m is flagged. |
| K2 | `min(1, (0.5 + 2 delta/D_rod) exp(-X_lim^(1/3)/2))` with `delta = pitch - D_rod` and `X_lim` limited to [0, 1] |
| K3 | `1 + A exp(-0.1 L_sp/D_h)`, `A = 1.5 k_loss^0.5 (G/1000)^0.2` |
| K4 | `exp((D_h/L) exp(2 alpha_HEM))` for L/D_h > 5, otherwise 1 |
| K5 | 1 for quality <= 0; `q_local / q_BLA` for quality > 0 |
| K6 | 1 for quality <= 0; `q_avg / q_max` when both fluxes are supplied |
| K7 | 1 for vertical upward flow; CTF Eqs. (569a)-(569b) otherwise |
| K8 | 1 for upward flow; downward-flow replacement of the table CHF from CTF Eqs. (570a)-(570b) |

K5 is implemented as printed in CTF Eq. (567), IAEA-TECDOC-1203 Table 3.3 and the Tanase thesis (`q_loc/q_BLA`). K3 and K4 are applied independently when their inputs are present. CTF stores a 15-pressure table and silently resets out-of-range arguments to the boundary; this implementation uses the approved 24-pressure table and does not clamp.

Unused factors equal 1. Missing required inputs for a requested factor raise `ChfInputError`.

### 4.2 D2O fluid-to-fluid scaling

Approved matching groups: `P/P_c`, `X_e`, and `G*(D/(rho_l*sigma))^0.5`, with CoolProp HeavyWater and Water critical pressures and M4-T04 saturation properties. The equivalent water state is looked up in the water table. CHF is then converted by the boiling-number match

`CHF_D2O = CHF_H2O * (G_D2O/G_H2O) * (h_fg_D2O/h_fg_H2O)`

from the retrieved KIT review "Review on critical heat flux in water cooled reactors", Section 4.1. The approved record lists the matching groups and does not print this CHF conversion, so D2O results set `usable_for_final_margins = False`.

### 4.3 W-3 PWR cross-check

W-3 uses CTF Section 12.9.3 Eqs. (544)-(549), which is the form named on approved record C2-W3-TONG-1967. Evaluation is in the printed English units, with exact SI conversions at the boundary (same constants as `gap.py`). Cold-wall factor Eq. (545) is applied. Tong F-factor Eqs. (548)-(549) is applied on pin profiles. Tong F axial distance is measured from the channel inlet because the M4-T03 mesh stores z relative to the core midplane.

Cited W-3 range: 800-2300 psia, `G/1e6` = 1-5 lbm/(hr ft^2), heated diameter 0.2-0.7 in, quality -0.15 to 0.15, heated length 10-144 in. Outside that range the cross-check is reported not applicable, with `out_of_validity_range` flags. No extrapolation.

Tong (1967), J. Nucl. Energy 21(3):241-248, was not retrieved. Tong (1972) TID-25887 was retrieved; its OCR prints 2.002 where CTF and the approved record print 2.022. The implemented leading coefficient 2.022 is the value printed in CTF Eq. (544).

### 4.4 DNBR, CPR and MCPR

`DNBR(z) = q''_CHF(z) / q''_local(z)`. MDNBR is the minimum over axial zones and pins. Local quality comes from the M4-T04 inlet enthalpy, mapped zone power and M4-T08 `equilibrium_quality`. Surface heat flux is mapped zone power divided by heated area.

Channel CPR is found by bisection on channel power at fixed inlet until minimum DNBR = 1. The caller must declare `cpr_tolerance`, `cpr_max_iterations` and `cpr_scale_max`. MCPR is the minimum channel CPR and is computed for reactor types BWR, RBMK and RBMK-1000. For RBMK, MCPR is the primary dryout metric and local DNBR is secondary with K2 and K3 when those inputs are supplied.

## 5. Built-in limits

Limits change only by selecting a built-in identifier. A numeric argument raises `LimitSelectionError`.

| Identifier | Limit | Warning | Citation status |
| --- | --- | --- | --- |
| `LIMIT-DNBR-DEFAULT` | DNBR >= 1.30 | below 1.50 | Cited: Tong (1967) W-3 95/95; NUREG-0800 SRP Section 4.4 Rev. 1 page 4.4-2 typical minimum DNBR 1.30 using W-3; Rev 5 Section 2.6 for the 1.50 warning |
| `LIMIT-MCPR-DEFAULT` | MCPR >= 1.20 | below 1.30 | Rev 5 defaults: Reactor Sim v2 Rev 5 Section 2.6 MCPR >= 1.20 with warning below 1.30. These numerals are Rev 5 defaults, not a retrieved plant operating limit. |
| `LIMIT-MCPR-GE-BWR4-SL-TWO-LOOP` | MCPR >= 1.07 | none | Cited GE BWR/4 two-loop safety limit, kept separate: NUREG-1433 Vol. 1 Rev. 4 SL 2.1.1.2 |

The 1.50 and 1.30 warning levels are tagged as Rev 5 engineering warning levels.

## 6. Fixture results

These fixtures use M4-T05 test helpers and AP1000 cited pin dimensions. They are verification cases, not starter designs.

PWR square lattice, 9 pins, 8 axial zones, 40 kW/pin, 0.30 kg/s per pin, inlet 560 K, 15.5 MPa:

- Core MDNBR = 14.411 on `pin_row0_column0`, axial zone 7.
- Pin 0 DNBR falls from 16.999 at zone 0 to 14.411 at zone 7.
- W-3 is not applicable on every zone because local equilibrium quality is between -0.366 and -0.245, outside the W-3 quality range -0.15 to 0.15. Zones 6 and 7 are also outside the W-3 heated-length limit of 144 in.
- Default DNBR limit status: within_limit.

BWR-type hex lattice, 7 pins, 6 axial zones, 80 kW/pin with the first six M4-T05 cosine-shape entries, 0.25 kg/s per pin, inlet 540 K, 7.0 MPa:

- Pin MDNBR = 3.111 at axial zone 5.
- Channel CPR = 1.890 after 12 iterations, with minimum DNBR = 0.999 at the CPR power.
- Core MCPR = 1.890.
- Default MCPR limit status: within_limit.

Direct W-3 evaluation at 15.5 MPa, 2500 kg/(m^2 s), quality 0, heated diameter 0.012 m, hydraulic diameter 0.010 m, heated length 3.0 m, inlet enthalpy 1.3e6 J/kg returns CHF = 2.093e6 W/m^2. The same correlation at quality 0.20 is not applicable.

D2O look-up at 10 MPa, 2000 kg/(m^2 s), quality 0, D_h = 0.008 m logs `fluid_scaling_applied` and returns a CHF that is not usable for final margins.

## 7. Tests

```text
pytest physics/tests -k "chf or dnbr or mcpr or groeneveld or w3"
```

Result on this environment: 27 passed, 702 deselected.

`ruff check physics tests data` passed after the M4-T11 export was added to `physics/thermal_hydraulics/__init__.py`. Two pre-existing sort findings in that file (`gap` versus `gas_regime`, and `FriedelResult` versus `FuelSaltGenerationResult`) were corrected in the same export edit so the required ruff check is clean.

Schemas were not edited, so `python data/schema_validator.py` was not required.

## 8. Deviations / Unavailable

- Tong (1967) original paper was not retrieved. W-3 uses the approved CTF 4.4 form. The leading coefficient 2.022 is the value printed in CTF Eq. (544).
- Groeneveld et al. (2007) journal PDF was not retrieved. Table values come from the M4-T01 staged transcription, re-checked against the raw file checksum and NUREG/KM-0011 Appendix C nodes.
- D2O CHF conversion after the approved matching groups uses the KIT boiling-number match. That conversion is not printed on the approved record, so D2O CHF is not usable for final margins.
- MCPR 1.20 and warning 1.30 are labeled Rev 5 defaults. The cited GE BWR/4 two-loop safety limit 1.07 is kept separate.
- Tong F-factor integration starts at the first zone with equilibrium quality >= 0. That onset location is a Tong ONB approximation. Bergles-Rohsenow ONB needs wall temperature and is not coupled in this ticket. If no zone reaches quality 0, F = 1.
- Qualities above the CTF 4.4 printed Groeneveld limit of 0.9 are flagged.
- Groeneveld low-flow correction for 0 < G < 100 kg/(m^2 s) is not in the approved CTF K1-K8 set used here and is not applied.
- K6 is applied only when the caller supplies both average and maximum heat flux.
- Spacer K3 is applied only when spacer loss coefficient and elevations are supplied. The M4-T03 mesh does not carry spacer data.
- CPR numerical controls are caller-declared. No default iteration tolerance is defined.
- `SOURCES.md` was not edited because it is outside the allowed-file list.
