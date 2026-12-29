# M4-T12 Thermal Limits and Margins

Ticket: M4-T12 (built-in cited read-only 3-tier thermal limits per material and safety margins with difference and percentage)
Branch: cursor/m4-t12-thermal-limits-95f3
Inputs: docs/M4_Correlation_Approval_Record.md item 17; approved record THERMAL-LIMITS-3-TIER; M4-T10 radial conduction temperatures; M4-T11 built-in DNBR/MCPR limit selection; M2 catalog melting points; M4-T04 saturation temperature; M4-T06 liquid-metal boiling points.
Related rules: Rev 5 Sections 2.6 and 0.2, NN-32.

## 1. Scope

M4-T12 adds:

- `data/thermal_hydraulics/limits/thermal_limits.json` with Normal Operating, Design-Basis Accident and Melting/Boiling/Freezing records for every TH fuel, clad and coolant in the catalog, including `fuel.flibe_uf4`.
- `physics/thermal_hydraulics/limits.py`, re-exported from `physics/thermal_hydraulics/__init__.py`.
- Schema `docs/schemas/thermal_limits.schema.json` and semantic checks in `data/schema_validator.py`.

Existing modules are reused and not reimplemented:

- Catalog melting points from `physics.materials.catalog.load_material`.
- M4-T10 `RadialConductionResult` fuel-center and clad temperatures.
- M4-T11 `chf.select_thermal_limit` and `evaluate_limit_status` for DNBR and MCPR.
- M4-T04 `saturation_temperature_K` for H2O and D2O boiling.
- M4-T06 `CITED_BOILING_POINTS` for Pb, LBE and NaK-78.

Normal Operating is the default active tier. Built-in limits are read-only. A user override on a built-in material is rejected. Free numeric tier entry is rejected.

`SOURCES.md` is outside the M4-T12 allowed-file list and was not edited. Provenance is recorded here and in the staged limits JSON.

## 2. Margin definition

Percent margin is difference divided by the limit. Temperatures are in Kelvin. A positive margin means the evaluated value is on the safe side of the limit.

| Bound | Difference | Percent margin |
| --- | --- | --- |
| Upper (melting, boiling, PCT, fuel-temperature ceiling) | `T_limit - T_value` | `(T_limit - T_value) / T_limit` |
| Lower (freezing, liquidus) | `T_value - T_limit` | `(T_value - T_limit) / T_limit` |
| DNBR and MCPR (lower bounds) | `value - limit` | `(value - limit) / limit` |

The approved record formula `(T_limit - T_val) / T_limit` is the upper-bound form. Freezing and liquidus use the lower-bound sign so a temperature above the freezing point reports a positive margin.

## 3. Retrieved sources

| Source | Retrieved | Used values |
| --- | --- | --- |
| NRC 10 CFR 50.46, `https://www.nrc.gov/reading-rm/doc-collections/cfr/part050/part050-0046` | 2026-12-28 | 2200 deg F PCT in (b)(1); 0.17 oxidation in (b)(2); applicability (a)(1)(i) zircaloy or ZIRLO |
| IAEA-TECDOC-1496, `https://www-pub.iaea.org/mtcd/publications/pdf/te_1496_web.pdf` | 2026-12-28 | UO2 Tm = 3120 +/- 30 K, Section 6.1.1.12; Zircaloy-4 MATPRO solidus intercept 2098 K, Section 6.2.1.3 |
| IAEA-TECDOC-1645 | 2026-12-28 | 1250 deg C highest normal operating fuel temperature; 1600 deg C accident fuel temperature |
| NUREG/CR-6844 Vol. 1 | 2026-12-28 | Current TRISO designs keep fuel temperature from exceeding 1600 deg C |
| OECD-NEA (2015) NEA No. 7268 | 2026-12-28 | Pb boiling 2021 K and LBE boiling 1927 K reused from M4-T06; Chapter 1 corrosion statement above 773 K is not a Normal Operating limit |
| ANL-21/27 (OSTI 1804300) and Messner IAEA 2022 slides | 2026-12-28 | ASME Division 5 discussion for 316H/304H/800H. The ASME code itself was not retrieved. Catalog SS316 and SS304 are not H grades |
| M2 catalog `melting_point_K` | catalog records | Melting, solidus or liquidus values already signed off in M2 |
| M4-T06 `CITED_BOILING_POINTS` | existing module | Pb 2021 K, LBE 1927 K, NaK-78 785 deg C estimate |
| M4-T04 `saturation_temperature_K` | existing module | H2O and D2O boiling at the local pressure |

Conversion used for 10 CFR 50.46(b)(1): `T_K = (2200 - 32) * 5/9 + 273.15 = 1477.5944444444444 K`.
Conversion used for TRISO: `1250 deg C = 1523.15 K` and `1600 deg C = 1873.15 K`.

## 4. Limit table

Status `available` means every cited limit for that tier is present. Status `partial` means at least one cited limit is present and at least one cited phase-change value is missing. Status `data_gap` means no cited numeric limit was retrieved for that tier.

### 4.1 Fuels

| Material | Normal Operating | Design-Basis Accident | Melting / boiling / freezing |
| --- | --- | --- | --- |
| fuel.uo2 | data gap | data gap | melting 3120.0 K upper; IAEA-TECDOC-1496 Section 6.1.1.12; fresh fuel only; catalog uo2.json |
| fuel.mox | data gap | data gap | melting 3023.0 K upper; Carbajo et al. (2001) Section 2 Eq. 1; catalog mox.json |
| fuel.u10zr | data gap | data gap | melting 1405.0 K upper; Hofman, Walters and Bauer (1997) Table 1; catalog u10zr.json |
| fuel.uc | data gap | data gap | melting 2780.0 K upper; Storms (1967) Chapter XI; catalog uc.json |
| fuel.un | data gap | data gap | melting 3035.0 K upper; Hayes, Thomas and Peddicord (1990) Part I Table 1; catalog un.json |
| fuel.triso_uo2_kernel | 1523.15 K upper; IAEA-TECDOC-1645, 1250 deg C | 1873.15 K upper; IAEA-TECDOC-1645 and NUREG/CR-6844, 1600 deg C | melting 3120.0 K upper; IAEA-TECDOC-1496 Section 6.1.1.12; fresh fuel only; catalog triso_uo2_kernel.json |
| fuel.triso_uco_kernel | data gap | data gap | melting 2720.0 K upper; IAEA-TECDOC-1674 Section 2.2; catalog triso_uco_kernel.json |
| fuel.triso_buffer_pyc | data gap | data gap | melting 3800.0 K upper; PNNL-31427 Sections 3.2.3 and 3.3.3; Savvatimskiy (2003) original not retrieved |
| fuel.triso_ipyc | data gap | data gap | melting 3800.0 K upper; PNNL-31427 Sections 3.2.3 and 3.3.3; Savvatimskiy (2003) original not retrieved |
| fuel.triso_sic | data gap | data gap | catalog 3003.0 K; citation incomplete; not usable for final margins |
| fuel.triso_opyc | data gap | data gap | melting 3800.0 K upper; PNNL-31427 Sections 3.2.3 and 3.3.3; Savvatimskiy (2003) original not retrieved |
| fuel.flibe_uf4 | data gap | data gap | liquidus 732.0 K lower; Cantor et al. ORNL-TM-2316 Table 2.1; catalog flibe_uf4.json |

### 4.2 Clad and structure

| Material | Normal Operating | Design-Basis Accident | Melting / boiling / freezing |
| --- | --- | --- | --- |
| clad.zircaloy_2 | data gap | PCT 1477.5944444444444 K upper; 10 CFR 50.46(b)(1) 2200 deg F | melting 2098.0 K upper; IAEA-TECDOC-1496 Section 6.2.1; catalog zircaloy_2.json |
| clad.zircaloy_4 | data gap | PCT 1477.5944444444444 K upper; 10 CFR 50.46(b)(1) 2200 deg F | melting 2098.0 K upper; IAEA-TECDOC-1496 Section 6.2.1; catalog zircaloy_4.json |
| clad.zirlo | data gap | PCT 1477.5944444444444 K upper; 10 CFR 50.46(b)(1) 2200 deg F | melting 2098.0 K upper; NUREG/CR-7024 Section 2; catalog zirlo.json |
| clad.m5 | data gap | data gap; M5 is not named in retrieved 10 CFR 50.46(a)(1)(i) | melting 2110.0 K upper; ASTM STP 1354 Section 2; catalog m5.json |
| clad.ht9 | data gap | data gap | melting 1700.0 K upper; catalog ht9.json |
| clad.hastelloy_n | data gap | data gap | melting 1573.0 K upper; ORNL-4541 solidus; catalog hastelloy_n.json |
| clad.ss304 | data gap | data gap | melting 1673.0 K upper; ASME BPVC II-D Table TCD Group J; catalog ss304.json |
| clad.ss304l | data gap | data gap | melting 1673.0 K upper; ASME BPVC II-D Table TCD Group J; catalog ss304l.json |
| clad.ss316 | data gap | data gap | melting 1648.0 K upper; ASME BPVC II-D Table TCD Group K; catalog ss316.json |
| clad.ss316l | data gap | data gap | melting 1648.0 K upper; ASME BPVC II-D Table TCD Group K; catalog ss316l.json |
| clad.inconel_600 | data gap | data gap | melting 1627.0 K upper; ASME BPVC II-D Table TCD / TE-4; catalog inconel_600.json |
| clad.inconel_718 | data gap | data gap | melting 1533.0 K upper; ASME BPVC II-D Table TCD / TE-4; catalog inconel_718.json |
| clad.sa508_gr3 | data gap | data gap | melting 1783.0 K upper; catalog sa508_gr3.json |
| clad.sa533b_cl1 | data gap | data gap | melting 1783.0 K upper; catalog sa533b_cl1.json |
| clad.sic_sic | data gap | data gap | melting 3003.0 K upper; Snead et al. (2007) Section 3.1; catalog sic_sic.json |

Related cited DBA criterion, not a temperature tier: 10 CFR 50.46(b)(2) maximum cladding oxidation 0.17 for zircaloy_2, zircaloy_4 and zirlo.

### 4.3 Coolants

| Material | Normal Operating | Design-Basis Accident | Melting / boiling / freezing |
| --- | --- | --- | --- |
| coolant.h2o | data gap | data gap | partial: boiling is M4-T04 saturation temperature; freezing is a data gap |
| coolant.d2o | data gap | data gap | partial: boiling is M4-T04 saturation temperature; freezing is a data gap |
| coolant.helium | data gap | data gap | data gap; catalog has no melting or boiling point |
| coolant.co2_sco2 | data gap | data gap | data gap; catalog has no melting or boiling point |
| coolant.sodium | data gap | data gap | freezing 370.98 K lower; boiling 1154.7 K upper; Fink and Leibowitz (1995) Table 1 |
| coolant.lead | data gap | data gap | freezing 600.6 K lower; boiling 2021.0 K upper; OECD-NEA 7268 Chapter 2 Eqs. (2.1) and (2.7) |
| coolant.lbe | data gap | data gap | freezing 398.0 K lower; boiling 1927.0 K upper; OECD-NEA 7268 Chapter 2 Eqs. (2.1) and (2.9) |
| coolant.nak_78 | data gap | data gap | freezing 260.5 K lower; boiling 1058.15 K upper estimate; Foust (1972) Chapter 1; estimate never usable for final margins |
| coolant.flibe | data gap | data gap | freezing 732.0 K lower; Williams, Toth and Clarno (2006) Table 3 |
| coolant.flinak | data gap | data gap | freezing 727.0 K lower; Williams, Toth and Clarno (2006) Table 3 |

Each stored limit carries `source_citation`, `source_page_or_table` and `hover_note`.

## 5. Margin examples

UO2 melting at 2808.0 K against 3120.0 K:

- difference = 3120.0 - 2808.0 = 312.0 K
- percent_margin = 312.0 / 3120.0

Zircaloy-4 DBA at 1200.0 K against 1477.5944444444444 K:

- difference = 1477.5944444444444 - 1200.0 K
- percent_margin = difference / 1477.5944444444444

Sodium freezing at 400.0 K against 370.98 K:

- difference = 400.0 - 370.98 = 29.02 K
- percent_margin = 29.02 / 370.98

FLiBe-UF4 liquidus at 800.0 K against 732.0 K:

- difference = 800.0 - 732.0 = 68.0 K
- percent_margin = 68.0 / 732.0

DNBR 1.56 against LIMIT-DNBR-DEFAULT 1.30, reused from M4-T11:

- difference = 1.56 - 1.30 = 0.26
- percent_margin = 0.26 / 1.30

## 6. Data gaps

The staged record lists 73 data-gap or partial entries. Principal gaps:

- Normal Operating limits were not retrieved for any TH material except fuel.triso_uo2_kernel.
- Design-Basis Accident temperature limits were retrieved only for clad.zircaloy_2, clad.zircaloy_4, clad.zirlo and fuel.triso_uo2_kernel.
- IAEA-TECDOC-1496 does not print a burnup-adjusted UO2 Normal Operating melting temperature. The melting tier uses the recommended fresh UO2 value 3120 K and labels it fresh fuel only.
- IAEA-TECDOC-1496 does not print the approval-record Zircaloy waterside-corrosion figures of about 620-650 K outer or 700 K peak. Those figures are not used.
- OECD-NEA 7268 Chapter 1 states a high steel corrosion rate above 773 K. That statement is not a 773-823 K Normal Operating limit.
- ASME BPVC Section III Division 5 was not retrieved. Retrieved secondary sources discuss 316H, 304H and 800H. Catalog SS316, SS304, HT-9 and Hastelloy-N are not assigned those Division 5 values.
- 10 CFR 50.46 names zircaloy or ZIRLO. M5 is a data gap for the DBA tier.
- TRISO UO2 1250 deg C and 1600 deg C limits are not applied to the UCO kernel or to coating layers.
- H2O and D2O freezing points were not retrieved. Helium and CO2/sCO2 catalog records have no melting or boiling point.
- IAEA-TECDOC-1674 Table 2-1 is a density table and is not a melting citation. TRISO buffer, IPyC and OPyC melting 3800 K is cited to retrieved PNNL-31427 Sections 3.2.3 and 3.3.3, which cite Savvatimskiy (2003). The Savvatimskiy original was not retrieved.
- TRISO SiC catalog melting 3003 K remains citation incomplete. Retrieved PNNL-31427 Section 3.4.3 prints Haynes (2011) SiC melting 3103 K, which is not the catalog 3003 K. The Snead et al. (2007) page for 3003 K was not retrieved. The SiC melting limit is not usable for final margins.
- NaK-78 boiling 785 deg C is a Foust (1972) estimate and is never usable for final margins.
- Catalog files under data/materials remain outside this ticket and were not edited.

## 7. Tests

```text
pytest physics/tests -k "thermal_limits or margins"
python data/schema_validator.py
ruff check physics tests data
```

On this implementation VM:

- `physics/tests/test_m4_t12_thermal_limits.py`: 18 passed.
- Ticket keyword command: 20 passed, 1 error. The keyword `margins` also selects three existing tests. `test_power_mapping_propagates_not_usable_for_final_margins` errors because ENDF/B-VIII.0 `cross_sections.xml` is absent on this VM. The other two selected tests passed.
- `python data/schema_validator.py`: provenance scan passed, including `data/thermal_hydraulics/limits/thermal_limits.json`.
- `ruff check physics tests data`: all checks passed.
