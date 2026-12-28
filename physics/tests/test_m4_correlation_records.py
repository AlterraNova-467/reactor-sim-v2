"""M4-T01 tests: approved thermal-hydraulics correlation records, schema and provenance,
required Nuclear engineer review fixes, and the 2006 Groeneveld CHF look-up table."""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data import schema_validator

TH_DIR = REPO_ROOT / "data" / "thermal_hydraulics"
CORRELATIONS_PATH = TH_DIR / "approved_correlations.json"
LUT_PATH = TH_DIR / "groeneveld_2006_chf_lut.json"
RAW_LUT_PATH = TH_DIR / "groeneveld_2006_chf_lut_source_2006LUTdata.txt"
RAW_LUT_SHA256 = "bd113fe78e43697200b7af69151dde4ce159e9b2b8be1f615f7e54778aa0e92c"
PROPOSAL_SHA256 = "df3648b0fb2141e9a1c0aaed50bb183c2a0492cc57097788c4fffaa6edc1eab2"

EXPECTED_PRESSURES = [0.1, 0.3, 0.5] + [float(p) for p in range(1, 22)]
EXPECTED_MASS_FLUXES = [
    0, 50, 100, 300, 500, 750, 1000, 1500, 2000, 2500, 3000,
    3500, 4000, 4500, 5000, 5500, 6000, 6500, 7000, 7500, 8000,
]
EXPECTED_QUALITIES = [
    -0.50, -0.40, -0.30, -0.20, -0.15, -0.10, -0.05, 0.00, 0.05, 0.10, 0.15, 0.20,
    0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.60, 0.70, 0.80, 0.90, 1.00,
]


@pytest.fixture(scope="module")
def correlations() -> dict:
    return json.loads(CORRELATIONS_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def by_id(correlations: dict) -> dict:
    return {record["correlation_id"]: record for record in correlations["correlations"]}


@pytest.fixture(scope="module")
def lut() -> dict:
    return json.loads(LUT_PATH.read_text(encoding="utf-8"))


def trilinear(lut: dict, pressure_mpa: float, mass_flux: float, quality: float) -> float:
    """Trilinear linear interpolation on the tabulated grid (no extrapolation)."""
    axes = [lut["pressures_MPa"], lut["mass_fluxes_kg_m2_s"], lut["qualities"]]
    values = np.asarray(lut["chf_kW_m2"], dtype=float)
    point = [pressure_mpa, mass_flux, quality]
    lower: list[int] = []
    upper: list[int] = []
    frac: list[float] = []
    for axis, value in zip(axes, point, strict=True):
        axis_arr = np.asarray(axis, dtype=float)
        if value < axis_arr[0] or value > axis_arr[-1]:
            raise ValueError("point outside table limits")
        if value == axis_arr[-1]:
            i0 = len(axis_arr) - 1
            lower.append(i0)
            upper.append(i0)
            frac.append(0.0)
            continue
        i0 = int(np.searchsorted(axis_arr, value, side="right") - 1)
        lower.append(i0)
        upper.append(i0 + 1)
        frac.append((value - axis_arr[i0]) / (axis_arr[i0 + 1] - axis_arr[i0]))
    result = 0.0
    for ip, wp in ((lower[0], 1.0 - frac[0]), (upper[0], frac[0])):
        for ig, wg in ((lower[1], 1.0 - frac[1]), (upper[1], frac[1])):
            for ix, wx in ((lower[2], 1.0 - frac[2]), (upper[2], frac[2])):
                result += wp * wg * wx * values[ip, ig, ix]
    return result


# --- schema and provenance -----------------------------------------------------------------


def test_correlation_record_schema_valid(correlations: dict) -> None:
    assert schema_validator.schema_errors("th_correlation_record.schema.json", correlations) == []


def test_groeneveld_lut_schema_valid(lut: dict) -> None:
    assert schema_validator.schema_errors("groeneveld_2006_chf_lut.schema.json", lut) == []


def test_provenance_scan_passes_for_thermal_hydraulics_records() -> None:
    report = schema_validator.scan_data_tree(TH_DIR)
    assert len(report.scanned_files) >= 2
    assert report.failures == {}
    for path in (CORRELATIONS_PATH, LUT_PATH):
        record = json.loads(path.read_text(encoding="utf-8"))
        assert schema_validator.record_kind(path, record) == "thermal_hydraulics"
        assert schema_validator.validate_record(path, record) == []
        assert record["source_citation"].strip()
        assert record["source_page_or_table"].strip()


def test_validator_rejects_correlation_record_missing_provenance(correlations: dict) -> None:
    broken = json.loads(json.dumps(correlations))
    del broken["source_page_or_table"]
    assert schema_validator.validate_record(CORRELATIONS_PATH, broken)
    broken = json.loads(json.dumps(correlations))
    broken["correlations"][0]["source_citation"] = ""
    assert schema_validator.validate_record(CORRELATIONS_PATH, broken)


def test_validator_rejects_groeneveld_lut_with_wrong_dimensions(lut: dict) -> None:
    broken = json.loads(json.dumps(lut))
    broken["chf_kW_m2"] = broken["chf_kW_m2"][:15]
    assert schema_validator.validate_record(LUT_PATH, broken)


def test_correlation_record_absence_of_placeholders(correlations: dict, lut: dict) -> None:
    for record in (correlations, lut):
        assert schema_validator.find_null_paths(record) == []
        assert schema_validator.placeholder_and_status_errors(record) == []
    text = CORRELATIONS_PATH.read_text(encoding="utf-8") + LUT_PATH.read_text(encoding="utf-8")
    assert not re.search(r"\b(TBD|TODO|FIXME|PLACEHOLDER)\b", text, re.IGNORECASE)


def test_every_checklist_item_has_records_and_required_fields(correlations: dict, by_id: dict) -> None:
    assert len(by_id) == len(correlations["correlations"])
    items = {record["checklist_item"] for record in correlations["correlations"]}
    assert items == set(range(1, 22))
    for record in correlations["correlations"]:
        for key in (
            "formula_reference",
            "outside_range_behavior",
            "source_citation",
            "source_page_or_table",
        ):
            assert record[key].strip(), (record["correlation_id"], key)
        assert record["approval_date"] == "2026-12-21"
        assert record["date_added"] == "2026-12-21"
    assert correlations["proposal_sha256"] == PROPOSAL_SHA256
    summary = correlations["review_summary"]
    assert (summary["approved"], summary["approved_with_changes"], summary["rejected"]) == (4, 17, 0)
    assert summary["approved_items"] == [2, 12, 14, 15]


# --- required Nuclear engineer review fixes ------------------------------------------------


def test_required_review_fixes_are_recorded(by_id: dict) -> None:
    assert by_id["PROP-H2O-IF97"]["parameters"]["primary_backend"] == "IF97::Water"
    lbe = by_id["PROP-LBE-OECD-NEA-2015-ENTHALPY"]["parameters"]["missing_terms_to_add"]
    assert lbe == ["(1.25e-5/3.0)*(T^3 - 398.0^3)", "4.56e5*(1.0/T - 1.0/398.0)"]

    rule = by_id["RULE-OUT-OF-VALIDITY-RANGE"]["parameters"]
    assert rule["flag_name"] == "out_of_validity_range"
    assert rule["silent_extrapolation_allowed"] is False

    h2 = by_id["H2-GNIELINSKI-1976"]
    assert h2["transition_blending"]["region"] == "2300 < Re < 3000"
    h3_re = [r for r in by_id["H3-DITTUS-BOELTER-1930"]["validity_ranges"] if r["variable"] == "Re"]
    assert h3_re[0]["min"] == 1e4
    weisman = by_id["H4-WEISMAN-1959-BUNDLE"]["parameters"]
    assert weisman["square"] == {"slope": 0.042, "intercept": -0.024, "P_over_D_min": 1.1, "P_over_D_max": 1.3}
    assert weisman["triangular"] == {"slope": 0.026, "intercept": -0.006, "P_over_D_min": 1.1, "P_over_D_max": 1.5}

    assert by_id["F3-CHURCHILL-1977"]["parameters"]["churchill_A_coefficient"] == 2.457
    assert by_id["F5-PRESSER-1967"]["status"] == "replaced"
    f5 = by_id["F5-BARE-ROD-BUNDLE-TURBULENT"]
    assert "Cheng-Todreas" in f5["formula_reference"]
    assert f5["parameters"]["replaces"].startswith("Presser (1967)")
    assert "Cheng-Todreas" in by_id["F6-CHENG-TODREAS-1986-WIRE-WRAP"]["name"]
    assert by_id["F6-REHME-1973-WIRE-WRAP"]["role"] == "cross_check"

    co2 = by_id["CO2-NEAR-CRITICAL-FLAG-BAND"]["parameters"]
    assert co2["band_pressure_MPa"] == [7.01, 11.07]
    assert co2["pseudocritical_temperature_half_width_K"] == 30
    assert by_id["GAS-VARIABLE-PROPERTY-CORRECTION"]["parameters"]["correction"] == "(T_b / T_w)^0.5"

    thom = by_id["B2-THOM-1965-SUBCOOLED"]
    assert thom["parameters"]["dT_divisor_K"] == 22.65
    assert "22.65" in thom["formula_reference"]
    assert "722" not in thom["formula_reference"]
    b3_p = by_id["B3-CHEN-1966-SATURATED"]["validity_ranges"][0]
    assert (b3_p["min"], b3_p["max"]) == (0.055, 3.48)

    mixed = by_id["MC-CHURCHILL-1977-COMBINATION"]["parameters"]
    assert mixed["forced_Ri_upper"] == 0.1
    assert mixed["natural_Ri_lower"] == 10.0
    assert mixed["combination_exponent_n"] == 3

    groeneveld = by_id["C1-GROENEVELD-2006-LUT"]["parameters"]
    assert (groeneveld["pressures"], groeneveld["mass_fluxes"], groeneveld["qualities"]) == (24, 21, 23)
    assert groeneveld["entries"] == 11592
    assert by_id["C1-D2O-FLUID-SCALING"]["parameters"]["log_flag"] == "fluid_scaling_applied"
    assert by_id["C1-RBMK-MCPR-PRIMARY"]["parameters"]["primary_metric"] == "MCPR"
    assert by_id["LIMIT-DNBR-DEFAULT"]["parameters"] == {
        "limit": 1.30, "warning_below": 1.50, "warning_level_tag": "Rev 5 engineering warning level"
    }
    assert by_id["LIMIT-MCPR-DEFAULT"]["parameters"]["limit"] == 1.20
    assert by_id["TP-CHEXAL-LELLOUCHE-1992-VOID"]["parameters"]["HEM_allowed_for_BWR_RBMK_buoyancy"] is False
    assert by_id["GAP-CONDUCTANCE-CTF"]["parameters"]["default_inputs_allowed"] is False

    picard = by_id["PICARD-CONVERGENCE-CRITERIA"]["parameters"]
    assert picard["epsilon_P_floor"] == 0.01
    assert picard["epsilon_P_hard_ceiling"] == 0.05
    assert picard["epsilon_T_fuel_K"] == 5.0
    assert picard["epsilon_T_coolant_clad_K"] == 1.0
    assert picard["k_eff_floor"] == 2.0e-4
    assert picard["iteration_cap"] == 15
    assert picard["under_relaxation_omega_boiling_or_oscillation"] == 0.5

    limits = by_id["THERMAL-LIMITS-3-TIER"]["parameters"]
    assert limits["lwr_dba_clad_limit_K"] == 1477.59
    assert limits["margin_temperature_unit"] == "K"

    decay = by_id["DECAY-HEAT-ANS-5-1-2005"]
    assert decay["parameters"]["constants_staged"] is True
    assert decay["parameters"]["model_id"] == "ans_5_1_2005"
    assert decay["parameters"]["fission_fraction_nuclides"] == ["U-235", "U-238", "Pu-239", "Pu-241"]

    wmp = by_id["WMP-TEMPERATURE-TREATMENT"]["parameters"]
    assert wmp["method"] == "interpolation"
    assert wmp["multipole"] is True
    assert wmp["range_K"] == [250.0, 2500.0]
    assert wmp["nearest_temperature_allowed"] is False
    assert wmp["provenance_fields"] == ["wmp_active", "temperature_method"]

    assert by_id["POWER-CONVERSION-COMPONENTS"]["parameters"]["default_efficiencies_allowed"] is False
    pebble = by_id["F7-KTA-3102-3-PEBBLE-BED-PRESSURE-DROP"]
    assert "rho * u_s^2 / (2 * D_p)" in pebble["formula_reference"]
    assert "superficial" in by_id["P1-WAKAO-PEBBLE-BED"]["parameters"]["Re_definition"]


# --- 2006 Groeneveld CHF look-up table -----------------------------------------------------


def test_groeneveld_lut_dimensions_and_axes(lut: dict) -> None:
    assert lut["pressures_MPa"] == EXPECTED_PRESSURES
    assert lut["mass_fluxes_kg_m2_s"] == EXPECTED_MASS_FLUXES
    assert lut["qualities"] == EXPECTED_QUALITIES
    values = lut["chf_kW_m2"]
    assert len(values) == 24
    assert all(len(block) == 21 for block in values)
    assert all(len(row) == 23 for block in values for row in block)
    assert sum(len(row) for block in values for row in block) == 11592
    assert lut["dimensions"] == {"pressures": 24, "mass_fluxes": 21, "qualities": 23, "entries": 11592}


def test_groeneveld_lut_matches_raw_source_file_and_sha256(lut: dict) -> None:
    raw = RAW_LUT_PATH.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == RAW_LUT_SHA256
    assert lut["raw_source_file"]["sha256"] == RAW_LUT_SHA256
    table = np.loadtxt(RAW_LUT_PATH)
    assert table.shape == (504, 23)
    assert np.array_equal(table.reshape(24, 21, 23), np.asarray(lut["chf_kW_m2"], dtype=float))


def test_groeneveld_lut_known_published_cells(lut: dict) -> None:
    values = np.asarray(lut["chf_kW_m2"])
    p = lut["pressures_MPa"]
    g = lut["mass_fluxes_kg_m2_s"]
    x = lut["qualities"]
    # Groeneveld et al. (2007) Appendix B: 100 kPa block corners.
    assert values[p.index(0.1), g.index(0), x.index(-0.50)] == 8111
    assert values[p.index(0.1), g.index(8000), x.index(-0.50)] == 44338
    # Cells corrected in the source repository after comparison with the paper.
    assert values[p.index(1.0), g.index(500), x.index(-0.30)] == 8703
    assert values[p.index(0.3), g.index(750), x.index(0.60)] == 656
    # Repository regression case: 10 MPa, G = 2000 kg/(m^2 s), X = 0.
    assert values[p.index(10.0), g.index(2000), x.index(0.00)] == 4131
    # Every tabulated value at X = 1.00 is zero except none; quality 1 rows end at 0.
    assert np.all(values[:, :, x.index(1.00)] == 0)


@pytest.mark.parametrize(
    ("pressure_bar", "mass_flux", "quality", "published_chf"),
    [
        (1.7, 8000.0, 0.0, 5795.2),
        (5.0, 5750.0, -0.15, 10847.5),
        (1.0, 0.0, -0.5, 8111.0),
        (210.0, 8000.0, 1.0, 0.0),
    ],
)
def test_groeneveld_lut_feldman_2014_verification_triads(
    lut: dict, pressure_bar: float, mass_flux: float, quality: float, published_chf: float
) -> None:
    computed = trilinear(lut, pressure_bar / 10.0, mass_flux, quality)
    assert computed == pytest.approx(published_chf, abs=1e-9)
    recorded = lut["cross_verification"]["feldman_2014_figure_1"]["triads"]
    match = [
        t for t in recorded
        if (t["pressure_bar"], t["mass_flux_kg_m2_s"], t["quality"]) == (pressure_bar, mass_flux, quality)
    ]
    assert len(match) == 1
    assert match[0]["published_chf_kW_m2"] == published_chf


def test_groeneveld_lut_rejects_extrapolation(lut: dict) -> None:
    with pytest.raises(ValueError):
        trilinear(lut, 22.0, 1000.0, 0.0)
