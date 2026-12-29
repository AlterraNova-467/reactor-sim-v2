"""M4-T15: ANSI/ANS-5.1-2005 decay heat from NRC DG-3050 Table 1."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from physics.materials.thermophysical_registry import SourceCoefficientsUnavailableError
from physics.thermal_hydraulics.decay_heat import (
    MODEL_ID,
    MissingDecayHeatInputError,
    evaluate_decay_heat_uncertainty,
    evaluate_fission_product_decay_heat,
    evaluate_u239_np239_decay_heat,
    finite_irradiation_decay_heat_MeV,
    load_decay_heat_data,
    neutron_capture_factor_G,
    pulse_decay_heat_MeV_per_s,
    recoverable_energy_MeV,
    required_cooling_time_s,
)

DATA_PATH = REPO_ROOT / "data" / "thermal_hydraulics" / "ans_5_1_2005_decay_heat.json"

# DG-3050 Table 1, page 9, first and last groups, checked against the page image.
FIRST_LAST = {
    "U-235": ((5.2800e-04, 2.7216e00), (9.4678e-17, 2.0503e-14)),
    "Pu-239": ((1.6540e-01, 8.9246e00), (1.9884e-16, 3.1544e-14)),
    "U-238": ((3.9368e-01, 4.3427e00), (4.1058e-16, 6.4229e-14)),
    "Pu-241": ((3.0934e-01, 2.9049e00), (1.3076e-16, 8.3639e-15)),
}

# DG-3050 Appendix A Tables A.2 and A.3. Si printed values are multiplied by 1e3
# because 3886 W/kgU * 0.9231 = 3587.3 W/kgU and the table prints 3.5873.
C64_CYCLES = (
    (273.0, 1402.0, {"U-235": 3.5873e3, "Pu-239": 0.0649e3, "U-238": 0.2325e3, "Pu-241": 0.0013e3}),
    (533.0, 869.0, {"U-235": 20.415e3, "Pu-239": 6.9339e3, "U-238": 1.9866e3, "Pu-241": 0.4188e3}),
    (433.0, 371.0, {"U-235": 13.333e3, "Pu-239": 11.813e3, "U-238": 2.3027e3, "Pu-241": 2.2145e3}),
    (339.0, 0.0, {"U-235": 8.8656e3, "Pu-239": 13.498e3, "U-238": 2.4439e3, "Pu-241": 3.5704e3}),
)
PUBLISHED_TOTALS = {"U-235": 0.7772, "Pu-239": 0.5130, "U-238": 0.1029, "Pu-241": 0.1123}


def test_model_id_and_twenty_three_groups():
    data = load_decay_heat_data()
    assert data["model_id"] == MODEL_ID == "ans_5_1_2005"
    assert "2005" in data["source_citation"]
    assert "2014" not in json.dumps(data)
    for nuclide, (first, last) in FIRST_LAST.items():
        rows = data["groups"][nuclide]
        assert len(rows) == 23
        assert rows[0]["alpha"] == first[0]
        assert rows[0]["lambda_per_s"] == first[1]
        assert rows[22]["alpha"] == last[0]
        assert rows[22]["lambda_per_s"] == last[1]


def test_recoverable_energies_match_dg3050_table_2():
    assert recoverable_energy_MeV("U-235") == 202.2
    assert recoverable_energy_MeV("U-238") == 205.5
    assert recoverable_energy_MeV("Pu-239") == 211.2
    assert recoverable_energy_MeV("Pu-241") == 213.7


def test_pulse_at_zero_is_sum_of_alphas():
    data = load_decay_heat_data()
    for nuclide in data["nuclides"]:
        expected = sum(row["alpha"] for row in data["groups"][nuclide])
        assert pulse_decay_heat_MeV_per_s(nuclide, 0.0) == pytest.approx(expected)


def test_dg3050_appendix_a_fission_product_check_values():
    day = load_decay_heat_data()["seconds_per_day"]["value"]
    cooling = 1633.0 * day
    totals = {n: 0.0 for n in PUBLISHED_TOTALS}
    for duration_days, offset_days, specific_power in C64_CYCLES:
        irradiation = duration_days * day
        t_k = cooling + offset_days * day
        for nuclide, s_i in specific_power.items():
            f_mev = finite_irradiation_decay_heat_MeV(nuclide, t_k, irradiation)
            totals[nuclide] += (s_i / recoverable_energy_MeV(nuclide)) * f_mev
    for nuclide, published in PUBLISHED_TOTALS.items():
        assert totals[nuclide] == pytest.approx(published, abs=5.0e-5)
    assert sum(totals.values()) == pytest.approx(1.5054, abs=2.0e-4)


def test_capture_factor_matches_relap7_equation_inside_limits():
    # Direct evaluation of RELAP-7 Eq. (931); the manual publishes the equation, not a numeric check.
    t, operating, psi = 100.0, 1.0e7, 2.0
    expected = 1.0 + (3.24e-6 + 5.23e-10 * t) * (operating ** 0.4) * psi
    result = neutron_capture_factor_G(t, operating, psi)
    assert result["G"] == pytest.approx(expected)
    assert result["usable_for_final_margins"] is True


def test_later_additions_flag_at_1e4_s():
    result = evaluate_fission_product_decay_heat(
        irradiation_history=_simple_history(),
        cooling_time_s=1.0e4,
        reactor_type="LWR",
        apply_capture_correction=False,
    )
    assert result["usable_for_final_margins"] is False
    assert any(flag["flag"] == "later_standard_additions_not_included" for flag in result["flags"])


def test_capture_factor_refuses_at_and_above_1e4_s():
    result = neutron_capture_factor_G(1.0e4, 1.0e7, 2.0)
    assert result["G"] is None
    assert result["usable_for_final_margins"] is False
    assert result["flags"][0]["flag"] == "out_of_validity_range"


def test_missing_fission_fractions_raise_and_are_not_defaulted():
    history = [{"duration_s": 100.0, "power_W": 1.0e6}]
    with pytest.raises(MissingDecayHeatInputError, match="fission_fractions"):
        evaluate_fission_product_decay_heat(
            irradiation_history=history,
            cooling_time_s=10.0,
            reactor_type="LWR",
            apply_capture_correction=False,
        )


def test_missing_history_raises():
    with pytest.raises(MissingDecayHeatInputError, match="irradiation_history"):
        evaluate_fission_product_decay_heat(
            irradiation_history=None,
            cooling_time_s=10.0,
            reactor_type="LWR",
            apply_capture_correction=False,
        )


def _simple_history():
    return [
        {
            "duration_s": 1.0e6,
            "power_W": 1.0e6,
            "fission_fractions": {"U-235": 0.7, "U-238": 0.1, "Pu-239": 0.15, "Pu-241": 0.05},
        }
    ]


def test_long_cooling_is_flagged_and_not_usable_for_final_margins():
    result = evaluate_fission_product_decay_heat(
        irradiation_history=_simple_history(),
        cooling_time_s=2.0e4,
        reactor_type="LWR",
        apply_capture_correction=False,
    )
    assert result["model_id"] == "ans_5_1_2005"
    assert result["usable_for_final_margins"] is False
    assert any(flag["flag"] == "later_standard_additions_not_included" for flag in result["flags"])
    assert result["u239_np239"]["status"] == "source_coefficients_unavailable"
    assert result["uncertainty"]["status"] == "source_coefficients_unavailable"


def test_non_lwr_is_flagged():
    result = evaluate_fission_product_decay_heat(
        irradiation_history=_simple_history(),
        cooling_time_s=100.0,
        reactor_type="MSR",
        apply_capture_correction=False,
    )
    assert any(flag["flag"] == "lwr_only_applicability" for flag in result["flags"])
    assert result["usable_for_final_margins"] is False


def test_actinide_and_uncertainty_evaluations_refuse():
    with pytest.raises(SourceCoefficientsUnavailableError):
        evaluate_u239_np239_decay_heat()
    with pytest.raises(SourceCoefficientsUnavailableError):
        evaluate_decay_heat_uncertainty()


def test_required_cooling_time_reaches_capability():
    history = _simple_history()
    capability = 2.0e4
    result = required_cooling_time_s(
        irradiation_history=history,
        cooling_capability_W=capability,
        reactor_type="LWR",
        apply_capture_correction=False,
        search_upper_s=1.0e8,
    )
    assert result["cooling_time_s"] is not None
    assert result["decay_heat_W"] <= capability
    assert result["usable_for_final_margins"] is False
    just_before = evaluate_fission_product_decay_heat(
        irradiation_history=history,
        cooling_time_s=max(result["cooling_time_s"] - 1.0, 0.0),
        reactor_type="LWR",
        apply_capture_correction=False,
    )
    if result["cooling_time_s"] > 1.0:
        assert just_before["fission_product_decay_heat_W"] > capability


def test_data_file_records_unavailable_items():
    data = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    for key in (
        "u239_np239_constants",
        "gmax_t_greater_than_1e4_s",
        "fission_product_uncertainty",
    ):
        assert data["unavailable"][key]["status"] == "source_coefficients_unavailable"
