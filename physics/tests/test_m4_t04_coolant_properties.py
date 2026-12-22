"""M4-T04 coolant property evaluation tests (all 10 coolants, validity handling)."""

from __future__ import annotations

import math

import pytest

import physics.thermal_hydraulics as th
from physics.materials.density import CORRELATION_REGISTRY
from physics.materials.thermophysical import (
    SourceCoefficientsUnavailableError,
    lbe_oecd_nea_2015_state,
)
from physics.materials.thermophysical_registry import (
    CITED_TEMPERATURE_INDEPENDENT,
    evaluate_thermophysical_model,
)
from physics.thermal_hydraulics import coolant_properties as cpmod
from physics.thermal_hydraulics.coolant_properties import (
    SUPPORTED_COOLANTS,
    SaturationNotApplicableError,
    T_from_h,
    UnknownCoolantError,
    coolant_property,
    enthalpy_reference_temperature_K,
    evaluate_coolant_state,
    resolve_coolant_id,
    saturation_pressure_Pa,
    saturation_properties,
    saturation_temperature_K,
    water_backend_cross_check,
    water_saturation_backend_cross_check,
)

MPA = 1.0e6
PROPS = ("rho", "k", "cp", "mu", "h", "Pr")

# Representative operating states inside every cited validity range.
NOMINAL_STATES = {
    "H2O": (580.0, 15.5 * MPA),  # PWR primary conditions
    "D2O": (560.0, 10.0 * MPA),  # CANDU-type pressurized heavy water
    "He": (900.0, 7.0 * MPA),  # HTGR helium
    "CO2": (350.0, 20.0 * MPA),  # sCO2
    "Na": (673.15, 0.2 * MPA),  # SFR sodium
    "Pb": (773.15, 0.5 * MPA),  # LFR lead
    "LBE": (673.15, 0.5 * MPA),  # LBE-cooled fast reactor
    "NaK-78": (673.15, 0.2 * MPA),
    "FLiBe": (873.15, 0.2 * MPA),  # MSR / FHR coolant salt
    "FLiNaK": (873.15, 0.2 * MPA),
}


def test_supported_coolants_are_the_ten_section_2_4_coolants() -> None:
    assert SUPPORTED_COOLANTS == ("H2O", "D2O", "He", "CO2", "Na", "Pb", "LBE", "NaK-78", "FLiBe", "FLiNaK")
    assert th.SUPPORTED_COOLANTS == SUPPORTED_COOLANTS
    assert resolve_coolant_id("coolant.sodium") == "Na"
    assert resolve_coolant_id("sCO2") == "CO2"
    assert resolve_coolant_id("helium") == "He"
    with pytest.raises(UnknownCoolantError):
        evaluate_coolant_state("Unobtainium", 500.0, 1.0 * MPA)


@pytest.mark.parametrize("coolant", SUPPORTED_COOLANTS)
def test_all_properties_available_and_usable_at_nominal_states(coolant: str) -> None:
    temp_K, pressure_Pa = NOMINAL_STATES[coolant]
    state = evaluate_coolant_state(coolant, temp_K, pressure_Pa)
    assert state.coolant_id == coolant
    assert not state.out_of_validity_range, [f.as_dict() for f in state.flags]
    assert state.usable_for_final_margins
    for name in PROPS:
        prop = state.properties[name]
        assert prop.value is not None, name
        assert math.isfinite(prop.value), name
        assert prop.usable_for_final_margins, name
        assert state.property_backends[name] == prop.backend
        assert coolant_property(coolant, name, temp_K, pressure_Pa).value == prop.value
    assert state.rho > 0.0 and state.k > 0.0 and state.cp > 0.0 and state.mu > 0.0
    assert state.Pr == pytest.approx(state.cp * state.mu / state.k, rel=1e-14)
    assert th.evaluate_coolant_state(coolant, temp_K, pressure_Pa).rho == state.rho
    d = state.as_dict()
    assert set(d["property_backends"]) == set(PROPS)


# --------------------------------------------------------------------------------------
# H2O: IAPWS-IF97 verification points and backend recording
# --------------------------------------------------------------------------------------
# IAPWS Revised Release on the IAPWS Industrial Formulation 1997, Tables 5 (region 1) and
# 15 (region 2): (T [K], p [MPa], v [m^3/kg], h [kJ/kg], cp [kJ/(kg*K)]).
IF97_VERIFICATION = (
    (300.0, 3.0, 0.100215168e-2, 0.115331273e3, 0.417301218e1),
    (300.0, 80.0, 0.971180894e-3, 0.184142828e3, 0.401008987e1),
    (500.0, 3.0, 0.120241800e-2, 0.975542239e3, 0.465580682e1),
    (300.0, 0.0035, 0.394913866e2, 0.254991145e4, 0.191300162e1),
    (700.0, 0.0035, 0.923015898e2, 0.333568375e4, 0.208141274e1),
    (700.0, 30.0, 0.542946619e-2, 0.263149474e4, 0.103505092e2),
)


@pytest.mark.parametrize(("temp_K", "p_MPa", "v", "h_kJ", "cp_kJ"), IF97_VERIFICATION)
def test_h2o_matches_iapws_if97_verification_points(
    temp_K: float, p_MPa: float, v: float, h_kJ: float, cp_kJ: float
) -> None:
    state = evaluate_coolant_state("H2O", temp_K, p_MPa * MPA)
    assert 1.0 / state.rho == pytest.approx(v, rel=1e-8)
    assert state.h / 1.0e3 == pytest.approx(h_kJ, rel=1e-8)
    assert state.cp / 1.0e3 == pytest.approx(cp_kJ, rel=1e-8)
    assert set(state.property_backends.values()) == {"IF97::Water"}
    assert state.backend == "IF97::Water"


def test_h2o_pwr_state_backend_recording() -> None:
    state = evaluate_coolant_state("H2O", 580.0, 15.5 * MPA)
    assert state.phase == "liquid"
    for name in PROPS:
        assert state.property_backends[name] == "IF97::Water"
    # Cross-check against CoolProp Water (IAPWS-95) stays well below 0.1 %.
    check = water_backend_cross_check(580.0, 15.5 * MPA)
    for name in ("rho", "h", "cp", "k", "mu"):
        rel = check["properties"][name]["relative_difference"]
        assert rel is not None and abs(rel) < 1.0e-3, (name, rel)
    assert state.rho == pytest.approx(711.872, rel=1e-5)


def test_h2o_falls_back_to_water_backend_when_if97_cannot_evaluate() -> None:
    # 500 Pa is below the IF97::Water pressure range; the approved fallback is CoolProp Water.
    state = evaluate_coolant_state("H2O", 300.0, 500.0)
    for name in ("rho", "h", "cp", "k", "mu", "Pr"):
        assert state.property_backends[name] == "Water", name
    assert any("fallback backend Water" in n for n in state.properties["rho"].notes)
    # 500 Pa is also below the catalog pressure range, so the state is flagged.
    assert state.out_of_validity_range
    assert not state.usable_for_final_margins
    assert any(f.variable == "pressure_Pa" for f in state.flags)


def test_h2o_backend_failure_returns_none_with_domain_flag() -> None:
    state = evaluate_coolant_state("H2O", 270.0, 1.0 * MPA)
    assert state.phase is None
    for name in PROPS:
        assert state.properties[name].value is None
    assert state.out_of_validity_range and not state.usable_for_final_margins
    assert any("backend domain" in str(f.valid_range) for f in state.flags)
    for f in state.flags:
        assert f.flag == "out_of_validity_range"
        assert f.correlation and f.variable


def test_h2o_two_phase_state_at_saturation_is_flagged_not_guessed() -> None:
    t_sat = saturation_temperature_K("H2O", 7.0 * MPA).value
    assert t_sat == pytest.approx(558.98, abs=0.01)
    state = evaluate_coolant_state("H2O", t_sat, 7.0 * MPA)
    assert state.phase == "two_phase"
    assert state.h is None
    assert state.out_of_validity_range and not state.usable_for_final_margins


# --------------------------------------------------------------------------------------
# Saturation properties H2O and D2O
# --------------------------------------------------------------------------------------
def test_h2o_bwr_saturation_properties_at_7_mpa() -> None:
    sat = saturation_properties("H2O", 7.0 * MPA)
    assert sat.usable_for_final_margins and not sat.out_of_validity_range
    assert sat.backend == "IF97::Water"
    assert set(sat.property_backends.values()) == {"IF97::Water"}
    v = sat.value
    assert v("T_sat") == pytest.approx(558.980, abs=1e-3)
    assert v("P_sat") == pytest.approx(7.0 * MPA, rel=1e-9)
    assert v("h_f") == pytest.approx(1267.437e3, rel=1e-6)
    assert v("h_g") == pytest.approx(2772.569e3, rel=1e-6)
    assert v("h_fg") == pytest.approx(v("h_g") - v("h_f"), rel=1e-14)
    assert v("rho_f") == pytest.approx(739.724, rel=1e-5)
    assert v("rho_g") == pytest.approx(36.524, rel=1e-4)
    assert v("sigma") == pytest.approx(0.017633, rel=1e-4)
    for name in ("mu_f", "mu_g", "k_f", "cp_f"):
        assert v(name) is not None and v(name) > 0.0


def test_h2o_saturation_at_atmospheric_pressure() -> None:
    # 0.101325 MPa: normal boiling point 373.1243 K (IAPWS).
    t_sat = saturation_temperature_K("H2O", 101325.0)
    assert t_sat.value == pytest.approx(373.1243, abs=1e-3)
    p_sat = saturation_pressure_Pa("H2O", 373.1243)
    assert p_sat.value == pytest.approx(101325.0, rel=1e-5)
    sat = saturation_properties("H2O", 101325.0)
    assert sat.value("h_fg") == pytest.approx(2256.4e3, rel=2e-4)


def test_h2o_saturation_backend_cross_check() -> None:
    check = water_saturation_backend_cross_check(7.0 * MPA)
    for name in ("T_sat", "h_f", "h_g", "rho_f", "rho_g", "mu_f", "k_f", "cp_f"):
        rel = check["properties"][name]["relative_difference"]
        assert rel is not None and abs(rel) < 1.0e-3, (name, rel)
    # Surface tension formulations differ slightly more between IF97 and IAPWS-95.
    rel_sigma = check["properties"]["sigma"]["relative_difference"]
    assert rel_sigma is not None and abs(rel_sigma) < 2.0e-2


def test_d2o_saturation_properties() -> None:
    sat = saturation_properties("D2O", 10.0 * MPA)
    assert sat.backend == "HeavyWater"
    assert set(sat.property_backends.values()) == {"HeavyWater"}
    assert sat.usable_for_final_margins
    v = sat.value
    assert v("T_sat") == pytest.approx(583.172, abs=1e-3)
    assert v("h_f") == pytest.approx(1348.384e3, rel=1e-6)
    assert v("h_g") == pytest.approx(2528.072e3, rel=1e-6)
    assert v("h_fg") == pytest.approx(v("h_g") - v("h_f"), rel=1e-14)
    assert 0.0 < v("sigma") < 0.1
    # D2O normal boiling point is slightly above that of H2O (about 374.55 K).
    assert 374.0 < saturation_temperature_K("D2O", 101325.0).value < 375.0


def test_saturation_above_critical_pressure_returns_none_and_flags() -> None:
    sat = saturation_properties("H2O", 23.0 * MPA)
    assert not sat.usable_for_final_margins and sat.out_of_validity_range
    assert sat.value("T_sat") is None and sat.value("h_fg") is None and sat.value("sigma") is None
    assert all(f.flag == "out_of_validity_range" for f in sat.flags)


@pytest.mark.parametrize("coolant", ("He", "CO2", "Na", "Pb", "LBE", "NaK-78", "FLiBe", "FLiNaK"))
def test_saturation_not_applicable_for_other_coolants(coolant: str) -> None:
    with pytest.raises(SaturationNotApplicableError):
        saturation_properties(coolant, 1.0 * MPA)


# --------------------------------------------------------------------------------------
# D2O, He, CO2 CoolProp backends
# --------------------------------------------------------------------------------------
def test_d2o_he_co2_backends_recorded() -> None:
    assert set(evaluate_coolant_state("D2O", 560.0, 10.0 * MPA).property_backends.values()) == {"HeavyWater"}
    assert set(evaluate_coolant_state("He", 900.0, 7.0 * MPA).property_backends.values()) == {"Helium"}
    assert set(evaluate_coolant_state("CO2", 350.0, 20.0 * MPA).property_backends.values()) == {"CarbonDioxide"}


def test_helium_behaves_as_ideal_monatomic_gas_reference() -> None:
    # Ideal monatomic helium: rho = p M / (R T) with M = 4.002602 g/mol, R = 8.314462618 J/(mol K);
    # cp = 5/2 R / M = 5193 J/(kg K). Real helium at 900 K, 7 MPa is within 1 %.
    state = evaluate_coolant_state("He", 900.0, 7.0 * MPA)
    rho_ideal = 7.0 * MPA * 4.002602e-3 / (8.314462618 * 900.0)
    cp_ideal = 2.5 * 8.314462618 / 4.002602e-3
    assert state.rho == pytest.approx(rho_ideal, rel=1.0e-2)
    assert state.cp == pytest.approx(cp_ideal, rel=1.0e-2)


def test_d2o_candu_state_is_subcooled_liquid() -> None:
    state = evaluate_coolant_state("D2O", 560.0, 10.0 * MPA)
    assert state.phase == "liquid"
    assert state.info["subcooled_liquid"] is True
    assert state.info["T_sat_at_P_K"] > 560.0
    assert state.rho == pytest.approx(819.767, rel=1e-5)


def test_co2_near_critical_band_is_reported_as_information() -> None:
    state = evaluate_coolant_state("CO2", 308.0, 8.0 * MPA)
    info = state.info
    assert info["in_near_critical_pressure_band"] is True
    assert info["pseudocritical_temperature_K"] == pytest.approx(307.8, abs=0.3)
    assert info["in_near_critical_band"] is True
    # Property values are valid CoolProp values; the band flags heat transfer (M4-T07), not properties.
    assert state.usable_for_final_margins
    assert state.cp > 10000.0
    far = evaluate_coolant_state("CO2", 350.0, 20.0 * MPA)
    assert far.info["in_near_critical_band"] is False


# --------------------------------------------------------------------------------------
# Liquid metals and molten salts: single source of truth, enthalpy integrals
# --------------------------------------------------------------------------------------
LIQUID_MODELS = {
    "Na": ("sodium_anl_re_95_2_liquid", "sodium_anl_re_95_2_k", "sodium_anl_re_95_2_cp", "sodium_anl_re_95_2_mu"),
    "Pb": ("lead_oecd_nea_2015_liquid", "lead_oecd_nea_2015_k", "lead_oecd_nea_2015_cp", "lead_oecd_nea_2015_mu"),
    "LBE": ("lbe_oecd_nea_2015_liquid", "lbe_oecd_nea_2015_k", "lbe_oecd_nea_2015_cp", "lbe_oecd_nea_2015_mu"),
    "NaK-78": ("nak78_foust_1972_liquid", "nak78_foust_1972_k", "nak78_foust_1972_cp", "nak78_foust_1972_mu"),
    "FLiBe": ("flibe_ornl_2006_liquid", "flibe_ornl_2006_k", "flibe_ornl_2006_cp", "flibe_ornl_2006_mu"),
    "FLiNaK": ("flinak_ornl_2006_liquid", "flinak_ornl_2006_k", "flinak_ornl_2006_cp", "flinak_ornl_2006_mu"),
}


@pytest.mark.parametrize("coolant", tuple(LIQUID_MODELS))
def test_liquid_metal_and_salt_properties_reuse_registries(coolant: str) -> None:
    temp_K, pressure_Pa = NOMINAL_STATES[coolant]
    state = evaluate_coolant_state(coolant, temp_K, pressure_Pa)
    dens, k_id, cp_id, mu_id = LIQUID_MODELS[coolant]
    assert state.rho == pytest.approx(
        CORRELATION_REGISTRY[dens].evaluator(temp_K, pressure_Pa / MPA) * 1000.0, rel=1e-14
    )
    assert state.k == evaluate_thermophysical_model(k_id, temp_K, pressure_Pa / MPA).value
    assert state.cp == evaluate_thermophysical_model(cp_id, temp_K, pressure_Pa / MPA).value
    assert state.mu == evaluate_thermophysical_model(mu_id, temp_K, pressure_Pa / MPA).value
    assert state.property_backends["k"] == k_id


def test_liquid_reference_values() -> None:
    na = evaluate_coolant_state("Na", 673.15, 0.2 * MPA)
    assert na.rho == pytest.approx(857.73, rel=1e-4)
    assert na.k == pytest.approx(69.471, rel=1e-4)
    lbe = evaluate_coolant_state("LBE", 673.15, 0.5 * MPA)
    assert lbe.rho == pytest.approx(10194.617, rel=1e-6)
    flibe = evaluate_coolant_state("FLiBe", 873.15, 0.2 * MPA)
    assert flibe.k == 1.0
    assert flibe.cp == pytest.approx(0.577 * 4.184 * 1000.0, rel=1e-14)
    assert CITED_TEMPERATURE_INDEPENDENT in flibe.tags
    assert flibe.rho == pytest.approx(2413.0 - 0.488 * 873.15, rel=1e-12)
    flinak = evaluate_coolant_state("FLiNaK", 873.15, 0.2 * MPA)
    assert flinak.rho == pytest.approx(2092.0, rel=1e-9)


def test_lbe_enthalpy_reuses_m4_t02_state_function() -> None:
    for temp_K in (400.0, 550.0, 800.0, 1100.0):
        state = evaluate_coolant_state("LBE", temp_K, 0.5 * MPA)
        assert state.h == lbe_oecd_nea_2015_state(temp_K).enthalpy_J_kg
        assert state.property_backends["h"] == "physics.materials.thermophysical.lbe_oecd_nea_2015_state"
    assert enthalpy_reference_temperature_K("LBE") == 398.0


@pytest.mark.parametrize(
    ("coolant", "t_ref"),
    (("Na", 370.98), ("Pb", 600.6), ("LBE", 398.0), ("NaK-78", 260.5), ("FLiBe", 732.0), ("FLiNaK", 727.0)),
)
def test_enthalpy_reference_temperature_and_zero_at_reference(coolant: str, t_ref: float) -> None:
    assert enthalpy_reference_temperature_K(coolant) == t_ref
    state = evaluate_coolant_state(coolant, t_ref, 0.2 * MPA)
    assert state.h == pytest.approx(0.0, abs=1e-9)
    assert state.info["enthalpy_reference_T_K"] == t_ref


@pytest.mark.parametrize("coolant", tuple(LIQUID_MODELS))
@pytest.mark.parametrize("fraction", (0.1, 0.5, 0.9))
def test_dh_dt_equals_cp_for_liquid_metals_and_salts(coolant: str, fraction: float) -> None:
    ranges = {
        "Na": (371.0, 1154.7),
        "Pb": (600.6, 1300.0),
        "LBE": (400.0, 1100.0),
        "NaK-78": (423.15, 953.15),
        "FLiBe": (732.0, 1273.0),
        "FLiNaK": (727.0, 1273.0),
    }
    lo, hi = ranges[coolant]
    temp_K = lo + fraction * (hi - lo)
    dt = 1.0e-3
    hp = evaluate_coolant_state(coolant, temp_K + dt, 0.2 * MPA).h
    hm = evaluate_coolant_state(coolant, temp_K - dt, 0.2 * MPA).h
    cp = evaluate_coolant_state(coolant, temp_K, 0.2 * MPA).cp
    assert (hp - hm) / (2.0 * dt) == pytest.approx(cp, rel=1e-7)


def _simpson(f, a: float, b: float, n: int = 2000) -> float:
    h = (b - a) / n
    total = f(a) + f(b)
    for i in range(1, n):
        total += f(a + i * h) * (4.0 if i % 2 else 2.0)
    return total * h / 3.0


@pytest.mark.parametrize("coolant", tuple(LIQUID_MODELS))
def test_enthalpy_matches_numerical_integral_of_registry_cp(coolant: str) -> None:
    temp_K, pressure_Pa = NOMINAL_STATES[coolant]
    t_ref = enthalpy_reference_temperature_K(coolant)
    cp_id = LIQUID_MODELS[coolant][2]
    numeric = _simpson(
        lambda t: evaluate_thermophysical_model(cp_id, t, pressure_Pa / MPA).value, t_ref, temp_K
    )
    assert evaluate_coolant_state(coolant, temp_K, pressure_Pa).h == pytest.approx(numeric, rel=1e-9)


# --------------------------------------------------------------------------------------
# Inverse T(h, P)
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize("coolant", SUPPORTED_COOLANTS)
@pytest.mark.parametrize("delta", (-40.0, 0.0, 40.0))
def test_t_from_h_round_trip(coolant: str, delta: float) -> None:
    temp_K, pressure_Pa = NOMINAL_STATES[coolant]
    state = evaluate_coolant_state(coolant, temp_K + delta, pressure_Pa)
    assert state.h is not None
    inv = T_from_h(coolant, state.h, pressure_Pa)
    assert inv.temp_K == pytest.approx(temp_K + delta, abs=1e-6)
    assert inv.usable_for_final_margins
    assert th.T_from_h(coolant, state.h, pressure_Pa).temp_K == inv.temp_K


def test_t_from_h_two_phase_returns_saturation_temperature() -> None:
    sat = saturation_properties("H2O", 7.0 * MPA)
    h_mid = 0.5 * (sat.value("h_f") + sat.value("h_g"))
    inv = T_from_h("H2O", h_mid, 7.0 * MPA)
    assert inv.temp_K == pytest.approx(sat.value("T_sat"), rel=1e-12)
    assert inv.phase == "two_phase"
    assert not inv.usable_for_final_margins


def test_t_from_h_steam_and_liquid_branches() -> None:
    steam = evaluate_coolant_state("H2O", 600.0, 7.0 * MPA)
    assert steam.phase == "gas"
    assert T_from_h("H2O", steam.h, 7.0 * MPA).temp_K == pytest.approx(600.0, abs=1e-6)
    liquid = evaluate_coolant_state("H2O", 500.0, 7.0 * MPA)
    assert T_from_h("H2O", liquid.h, 7.0 * MPA).temp_K == pytest.approx(500.0, abs=1e-6)


def test_t_from_h_outside_domain_returns_none_and_flags() -> None:
    inv = T_from_h("He", -1.0e9, 7.0 * MPA)
    assert inv.temp_K is None
    assert inv.out_of_validity_range and not inv.usable_for_final_margins


# --------------------------------------------------------------------------------------
# Out-of-validity-range handling
# --------------------------------------------------------------------------------------
OUT_OF_RANGE_CASES = (
    ("H2O", 270.0, 1.0 * MPA, "temperature_K"),
    ("H2O", 1100.0, 10.0 * MPA, "temperature_K"),
    ("H2O", 580.0, 60.0 * MPA, "pressure_Pa"),
    ("D2O", 270.0, 1.0 * MPA, "temperature_K"),
    ("D2O", 810.0, 10.0 * MPA, "temperature_K"),
    ("He", 90.0, 7.0 * MPA, "temperature_K"),
    ("He", 900.0, 60.0 * MPA, "pressure_Pa"),
    ("CO2", 215.0, 1.0 * MPA, "temperature_K"),
    ("CO2", 1550.0, 1.0 * MPA, "temperature_K"),
    ("Na", 360.0, 0.2 * MPA, "below cited melting point"),
    ("Na", 1160.0, 0.2 * MPA, "above cited normal boiling point"),
    ("Na", 800.0, 6.0 * MPA, "pressure"),
    ("Pb", 590.0, 0.5 * MPA, "below cited melting point"),
    ("Pb", 1400.0, 0.5 * MPA, "temperature_K"),
    ("LBE", 395.0, 0.5 * MPA, "below cited melting point"),
    ("LBE", 1150.0, 0.5 * MPA, "temperature_K"),
    ("NaK-78", 250.0, 0.2 * MPA, "below cited melting point"),
    ("NaK-78", 300.0, 0.2 * MPA, "temperature_K"),
    ("NaK-78", 1100.0, 0.2 * MPA, "temperature_K"),
    ("FLiBe", 700.0, 0.2 * MPA, "below cited melting point"),
    ("FLiBe", 1300.0, 0.2 * MPA, "temperature_K"),
    ("FLiNaK", 720.0, 0.2 * MPA, "below cited melting point"),
    ("FLiNaK", 1300.0, 0.2 * MPA, "temperature_K"),
)


@pytest.mark.parametrize(("coolant", "temp_K", "pressure_Pa", "variable_hint"), OUT_OF_RANGE_CASES)
def test_out_of_validity_range_is_flagged_explicitly(
    coolant: str, temp_K: float, pressure_Pa: float, variable_hint: str
) -> None:
    state = evaluate_coolant_state(coolant, temp_K, pressure_Pa)
    assert state.out_of_validity_range
    assert not state.usable_for_final_margins
    assert state.flags
    assert any(variable_hint in f.variable for f in state.flags), [f.as_dict() for f in state.flags]
    for f in state.flags:
        d = f.as_dict()
        assert d["flag"] == "out_of_validity_range"
        assert {"correlation", "variable", "value", "valid_range"} <= set(d)
        assert d["correlation"]
    assert any(not p.usable_for_final_margins for p in state.properties.values())


def test_out_of_range_correlation_values_are_not_clamped() -> None:
    # Below the melting point the cited liquid expressions are evaluated at the requested T
    # (returned with flags), never clamped to the range boundary.
    cold = evaluate_coolant_state("Na", 360.0, 0.2 * MPA)
    edge = evaluate_coolant_state("Na", 371.0, 0.2 * MPA)
    expected_k = evaluate_thermophysical_model("sodium_anl_re_95_2_k", 360.0, 0.2).value
    assert cold.k == expected_k
    assert cold.k != edge.k
    assert cold.phase == "below_melting_point"


def test_nak78_property_specific_ranges_are_flagged() -> None:
    state = evaluate_coolant_state("NaK-78", 300.0, 0.2 * MPA)
    assert not state.properties["k"].usable_for_final_margins
    assert not state.properties["cp"].usable_for_final_margins
    assert state.properties["mu"].usable_for_final_margins
    assert state.properties["rho"].usable_for_final_margins
    assert not state.properties["Pr"].usable_for_final_margins


# --------------------------------------------------------------------------------------
# FLiBe-UF4 refusal
# --------------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ("FLiBe-UF4", "flibe_uf4", "fuel.flibe_uf4"))
def test_flibe_uf4_is_refused_and_never_uses_pure_flibe(name: str) -> None:
    with pytest.raises(SourceCoefficientsUnavailableError, match="source_coefficients_unavailable"):
        evaluate_coolant_state(name, 900.0, 0.2 * MPA)
    with pytest.raises(SourceCoefficientsUnavailableError):
        T_from_h(name, 1.0e5, 0.2 * MPA)
    with pytest.raises(SourceCoefficientsUnavailableError):
        saturation_properties(name, 0.2 * MPA)


def test_invalid_inputs_raise() -> None:
    with pytest.raises(ValueError):
        evaluate_coolant_state("H2O", -1.0, 1.0 * MPA)
    with pytest.raises(ValueError):
        evaluate_coolant_state("H2O", 500.0, 0.0)
    with pytest.raises(ValueError):
        coolant_property("H2O", "sigma", 500.0, 1.0 * MPA)
    assert cpmod.H2O_PRIMARY_BACKEND == "IF97::Water"
