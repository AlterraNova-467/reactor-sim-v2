"""M4-T02 thermophysical correlation registry and LBE enthalpy integral tests."""

from __future__ import annotations

import math

import pytest

from physics.materials.thermophysical import (
    THERMOPHYSICAL_REGISTRY,
    SourceCoefficientsUnavailableError,
    evaluate_thermophysical_model,
    get_thermophysical_model,
    lbe_oecd_nea_2015_state,
    uo2_thermal_conductivity_W_mK,
)
from physics.materials.thermophysical_registry import (
    CITED_TEMPERATURE_INDEPENDENT,
    PROPERTY_KINDS,
    catalog_model_usages,
)

# Explicit material parameters required by models shared across catalog materials.
MODEL_KWARGS: dict[str, dict[str, object]] = {
    "triso_buffer_k": {"rho_g_cm3": 1.05},
    "graphite_iaea_1154_k": {"grade": "ig110"},
    "zrh_simnad_1981_cp": {"h_zr_ratio": 1.6},
    "zrh_simnad_1981_k": {"h_zr_ratio": 1.6, "reference_density_g_cm3": 5.61},
}

UNAVAILABLE_IDS = frozenset(
    {
        "er2o3_crc_k",
        "eu2o3_crc_k",
        "flibe_uf4_ornl_cp",
        "flibe_uf4_ornl_k",
        "flibe_uf4_ornl_mu",
        "gd2o3_iaea_1496_k",
        "hafnium_iaea_1496_k",
        "hastelloy_n_ornl_cp",
        "hastelloy_n_ornl_k",
        "inconel_600_asme_cp",
        "inconel_600_asme_k",
        "lead_solid_tprc_k",
        "pyrex_corning_k",
        "rpv_steel_asme_cp",
        "tungsten_tprc_k",
        "zrb2_crc_k",
    }
)


def _in_range_point(model_id: str) -> tuple[float, float | None]:
    model = THERMOPHYSICAL_REGISTRY[model_id]
    assert model.valid_temp_range_K is not None
    lo, hi = model.valid_temp_range_K
    temp = 0.5 * (lo + hi)
    pressure = None
    if model.pressure_dependent:
        assert model.valid_pressure_range_MPa is not None
        plo, phi = model.valid_pressure_range_MPa
        pressure = 0.5 * (plo + min(phi, 20.0))
        if model_id.startswith(("coolprop_h2o", "coolprop_d2o")) and model_id.endswith("_cp"):
            # Stay in the compressed-liquid region so cp is finite and single-valued.
            temp = min(temp, 500.0)
            pressure = max(pressure, 10.0)
    return temp, pressure


def test_every_catalog_thermophysical_model_id_is_registered() -> None:
    usages = catalog_model_usages()
    assert len(usages) == 89
    kinds = {kind for records in usages.values() for kind in (r["property_kind"] for r in records)}
    assert kinds == set(PROPERTY_KINDS)
    for model_id in usages:
        assert model_id in THERMOPHYSICAL_REGISTRY, model_id
        model = get_thermophysical_model(model_id)
        assert model.citation
        assert model.source_page_or_table
        assert model.valid_temp_range_K is not None
        assert model.valid_temp_range_K[0] < model.valid_temp_range_K[1]


def test_implemented_models_evaluate_in_range() -> None:
    implemented = [m for m in THERMOPHYSICAL_REGISTRY.values() if m.implemented]
    assert len(implemented) == 73
    for model in implemented:
        temp, pressure = _in_range_point(model.model_id)
        if model.model_id == "graphite_iaea_1154_k":
            temp = 800.0  # inside the grade-specific IG-110 Fig. 2-10 range
        ev = evaluate_thermophysical_model(
            model.model_id, temp, pressure, **MODEL_KWARGS.get(model.model_id, {})
        )
        assert ev.value is not None, (model.model_id, ev.notes)
        assert math.isfinite(ev.value) and ev.value > 0.0, model.model_id
        assert ev.out_of_validity_range is False, (model.model_id, ev.flags)
        assert ev.usable_for_final_margins is True
        assert ev.unit == model.unit


def test_unimplemented_models_are_registered_and_blocked() -> None:
    blocked = [m for m in THERMOPHYSICAL_REGISTRY.values() if not m.implemented]
    assert {m.model_id for m in blocked} == UNAVAILABLE_IDS
    assert len(blocked) == 16
    for model in blocked:
        with pytest.raises(SourceCoefficientsUnavailableError, match=model.model_id):
            evaluate_thermophysical_model(model.model_id, 500.0)


def test_unknown_model_id_raises_key_error() -> None:
    with pytest.raises(KeyError, match="unknown_model_xyz"):
        evaluate_thermophysical_model("unknown_model_xyz", 500.0)
    with pytest.raises(KeyError, match="unknown_model_xyz"):
        get_thermophysical_model("unknown_model_xyz")


def test_out_of_range_evaluation_is_flagged() -> None:
    ev = evaluate_thermophysical_model("lbe_oecd_nea_2015_k", 1200.0)
    assert ev.out_of_validity_range is True
    assert ev.usable_for_final_margins is False
    assert ev.status == "out_of_validity_range"
    assert len(ev.flags) == 1
    flag = ev.flags[0].as_dict()
    assert flag["flag"] == "out_of_validity_range"
    assert flag["correlation"] == "lbe_oecd_nea_2015_k"
    assert flag["variable"] == "temperature_K"
    assert flag["value"] == 1200.0
    assert flag["valid_range"] == [400.0, 1100.0]
    # The cited expression is returned with the flag; it is not clamped to the boundary.
    assert ev.value == pytest.approx(3.284 + 1.617e-2 * 1200.0 - 2.305e-6 * 1200.0**2)


def test_out_of_range_pressure_is_flagged() -> None:
    ev = evaluate_thermophysical_model("coolprop_he_k", 600.0, 80.0)
    assert ev.out_of_validity_range is True
    assert ev.usable_for_final_margins is False
    assert any(f.variable == "pressure_MPa" and f.value == 80.0 for f in ev.flags)


def test_material_specific_range_is_applied() -> None:
    ev = evaluate_thermophysical_model(
        "uo2_iaea_1496_k_T_Bu_p", 2500.0, material_temp_range_K=(298.0, 2000.0)
    )
    assert ev.out_of_validity_range is True
    assert ev.usable_for_final_margins is False
    assert ev.flags[0].valid_range == (298.0, 2000.0)


def test_registry_uo2_matches_legacy_function() -> None:
    for temp in (400.0, 900.0, 1800.0):
        ev = evaluate_thermophysical_model(
            "uo2_iaea_1496_k_T_Bu_p", temp, burnup_MWd_kgU=30.0, irradiated=True
        )
        assert ev.value == pytest.approx(
            uo2_thermal_conductivity_W_mK(
                temp, burnup_MWd_kgU=30.0, porosity=0.05, irradiated=True
            ),
            rel=1e-12,
        )


def test_cited_reference_values() -> None:
    # Ag-In-Cd MATPRO Table 8-2: 59.0 W/(m*K) at 323 K.
    assert evaluate_thermophysical_model("ag_in_cd_matpro_k", 323.0).value == pytest.approx(
        59.0, abs=0.6
    )
    # Beryllium IAEA tutorial Table 4.11: cp 2.398 kJ/(kg*K), k 157 W/(m*K) at 293 K.
    assert evaluate_thermophysical_model("be_tprc_cp", 293.0).value == pytest.approx(
        2398.0, abs=1.0
    )
    assert evaluate_thermophysical_model("be_tprc_k", 293.0).value == pytest.approx(157.0, abs=0.5)
    # UC IAEA tutorial Table 2.36: cp 200 J/(kg*K) at 298 K.
    assert evaluate_thermophysical_model("uc_storms_cp", 298.0).value == pytest.approx(
        200.0, abs=1.0
    )
    # MOX ORNL/TM-2000/351 Table 4.3 (5 percent PuO2): cp 236.98 J/(kg*K) at 300 K.
    assert evaluate_thermophysical_model("mox_carbajo_2001_cp", 300.0).value == pytest.approx(
        236.98, rel=0.01
    )
    # MOX ORNL/TM-2000/351 Table 6.3 burnup 0 column, 95 percent TD: 3.91 W/(m*K) at 773 K.
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 773.0).value == pytest.approx(
        3.91, abs=0.01
    )
    # Sodium ANL-RE-95/2: cp about 1.383 kJ/(kg*K) at 371 K.
    assert evaluate_thermophysical_model("sodium_anl_re_95_2_cp", 371.0).value == pytest.approx(
        1383.0, abs=3.0
    )
    # FLiBe conductivity 1.0 W/(m*K) (ORNL-TM-2316 L2B).
    assert evaluate_thermophysical_model("flibe_ornl_2006_k", 900.0).value == pytest.approx(1.0)


def _cp_lbe(temp_K: float) -> float:
    return 164.8 - 3.94e-2 * temp_K + 1.25e-5 * temp_K**2 - 4.56e5 / temp_K**2


def _simpson(func, a: float, b: float, n: int = 20000) -> float:
    h = (b - a) / n
    total = func(a) + func(b)
    for i in range(1, n):
        total += func(a + i * h) * (4 if i % 2 else 2)
    return total * h / 3.0


def test_lbe_enthalpy_matches_integral_of_cp() -> None:
    for i in range(71):
        temp = 400.0 + 10.0 * i
        integral = _simpson(_cp_lbe, 398.0, temp)
        h = lbe_oecd_nea_2015_state(temp).enthalpy_J_kg
        assert abs(h - integral) / abs(integral) < 1.0e-6, temp


def test_lbe_enthalpy_derivative_equals_cp() -> None:
    step = 1.0e-3
    for temp in (400.0, 500.0, 800.0, 1100.0):
        hp = lbe_oecd_nea_2015_state(min(temp + step, 1100.0)).enthalpy_J_kg
        hm = lbe_oecd_nea_2015_state(max(temp - step, 400.0)).enthalpy_J_kg
        span = min(temp + step, 1100.0) - max(temp - step, 400.0)
        derivative = (hp - hm) / span
        assert derivative == pytest.approx(
            lbe_oecd_nea_2015_state(temp).specific_heat_J_kgK, rel=1e-6
        )


def test_lbe_enthalpy_before_after_reference_points() -> None:
    expected_after = {
        500.0: 15029.576856783922,
        800.0: 58057.07685678392,
        1100.0: 99525.12231132938,
    }
    for temp, value in expected_after.items():
        assert lbe_oecd_nea_2015_state(temp).enthalpy_J_kg == pytest.approx(value, rel=1e-12)


# --------------------------------------------------------------------------------------
# M4-T02 closeout: Nuclear engineer consultation verdicts (Dec 21, 2026)
# --------------------------------------------------------------------------------------
def test_closeout_counts_and_unavailable_ids_raise() -> None:
    implemented = [m for m in THERMOPHYSICAL_REGISTRY.values() if m.implemented]
    blocked = {m.model_id for m in THERMOPHYSICAL_REGISTRY.values() if not m.implemented}
    assert len(THERMOPHYSICAL_REGISTRY) == 89
    assert len(implemented) == 73
    assert blocked == UNAVAILABLE_IDS
    for model_id in sorted(UNAVAILABLE_IDS):
        with pytest.raises(SourceCoefficientsUnavailableError, match="source_coefficients_unavailable"):
            evaluate_thermophysical_model(model_id, 500.0)


def test_triso_buffer_conductivity_verification_points() -> None:
    for rho, expected in ((1.0, 0.5), (2.25, 4.0), (1.05, 0.5196)):
        ev = evaluate_thermophysical_model("triso_buffer_k", 600.0, rho_g_cm3=rho)
        assert ev.value == pytest.approx(expected, abs=5e-5)
        assert ev.out_of_validity_range is False
    missing = evaluate_thermophysical_model("triso_buffer_k", 600.0)
    assert missing.value is None
    assert missing.usable_for_final_margins is False
    assert any("rho_g_cm3" in note for note in missing.notes)
    outside = evaluate_thermophysical_model("triso_buffer_k", 600.0, rho_g_cm3=0.9)
    assert outside.out_of_validity_range is True


def test_u10zr_conductivity_and_specific_heat() -> None:
    c = 0.2248
    expected = 16.309 + 0.02713 * 600.0 - 46.27 * c + 22.985 * c**2
    assert evaluate_thermophysical_model("u10zr_kim_2014_k", 600.0).value == pytest.approx(
        expected, rel=1e-12
    )
    high = evaluate_thermophysical_model("u10zr_kim_2014_k", 1200.0)
    assert high.out_of_validity_range is True and high.usable_for_final_margins is False
    rich = evaluate_thermophysical_model("u10zr_kim_2014_k", 600.0, zr_atomic_fraction=0.75)
    assert rich.out_of_validity_range is True
    assert evaluate_thermophysical_model("u10zr_metallic_cp", 298.0).value == pytest.approx(
        128.33, abs=0.01
    )
    hot = evaluate_thermophysical_model("u10zr_metallic_cp", 900.0)
    assert hot.out_of_validity_range is True


def test_ht9_specific_heat_branches() -> None:
    assert evaluate_thermophysical_model("ht9_leibowitz_1988_cp", 298.0).value == pytest.approx(
        466.408, rel=1e-12
    )
    assert evaluate_thermophysical_model("ht9_leibowitz_1988_cp", 800.15).value == pytest.approx(
        550.0, rel=1e-12
    )
    assert evaluate_thermophysical_model("ht9_leibowitz_1988_cp", 873.0).value == pytest.approx(
        593.71, rel=1e-12
    )
    assert evaluate_thermophysical_model("ht9_leibowitz_1988_cp", 900.0).out_of_validity_range


def test_table_models_interpolate_without_extrapolation() -> None:
    assert evaluate_thermophysical_model("rpv_steel_asme_k", 300.0).value == pytest.approx(51.6)
    assert evaluate_thermophysical_model("rpv_steel_asme_k", 500.0).value == pytest.approx(48.75)
    low = evaluate_thermophysical_model("rpv_steel_asme_k", 295.0)
    assert low.value is None and low.out_of_validity_range is True
    assert evaluate_thermophysical_model("inconel_718_asme_k", 298.0).value == pytest.approx(11.45)
    assert evaluate_thermophysical_model("inconel_718_asme_k", 600.0).value == pytest.approx(16.2793, abs=1e-4)
    high = evaluate_thermophysical_model("inconel_718_asme_k", 1100.0)
    assert high.value is None and high.out_of_validity_range is True
    # Enthalpy slopes: (160100 - 127420)/75 and (205550 - 160100)/100.
    assert evaluate_thermophysical_model("inconel_718_asme_cp", 300.0).value == pytest.approx(
        435.73333, abs=1e-4
    )
    assert evaluate_thermophysical_model("inconel_718_asme_cp", 373.0).value == pytest.approx(454.5)
    assert evaluate_thermophysical_model("inconel_718_asme_cp", 1200.0).value == pytest.approx(
        (791700.0 - 523770.0) / 460.0, rel=1e-12
    )
    assert evaluate_thermophysical_model("beo_tprc_k", 373.0).value == pytest.approx(220.0)
    assert evaluate_thermophysical_model("beo_tprc_k", 673.0).value == pytest.approx(93.0)
    cold = evaluate_thermophysical_model("beo_tprc_k", 300.0)
    assert cold.value is None and cold.out_of_validity_range is True


def test_graphite_conductivity_by_grade_and_orientation() -> None:
    ig = evaluate_thermophysical_model("graphite_iaea_1154_k", 293.15, grade="ig110")
    assert ig.value == pytest.approx(124.33, abs=0.01)
    assert evaluate_thermophysical_model(
        "graphite_iaea_1154_k", 873.15, grade="ig110"
    ).value == pytest.approx(70.97, abs=0.01)
    par = evaluate_thermophysical_model(
        "graphite_iaea_1154_k", 293.15, grade="gr280", orientation="parallel"
    )
    perp = evaluate_thermophysical_model(
        "graphite_iaea_1154_k", 293.15, grade="gr280", orientation="perpendicular"
    )
    assert par.value == pytest.approx(103.0)
    assert perp.value == pytest.approx(89.0)
    hot = evaluate_thermophysical_model(
        "graphite_iaea_1154_k", 1500.0, grade="gr280", orientation="parallel"
    )
    assert hot.value is None and hot.out_of_validity_range is True
    missing = evaluate_thermophysical_model("graphite_iaea_1154_k", 500.0)
    assert missing.value is None and missing.usable_for_final_margins is False
    no_orientation = evaluate_thermophysical_model("graphite_iaea_1154_k", 500.0, grade="gr280")
    assert no_orientation.value is None


def test_zirconium_hydride_properties() -> None:
    cp300 = evaluate_thermophysical_model("zrh_simnad_1981_cp", 300.0, h_zr_ratio=1.6)
    assert cp300.value == pytest.approx(320.14, abs=0.01)
    ks = [
        evaluate_thermophysical_model(
            "zrh_simnad_1981_k", t, h_zr_ratio=1.6, reference_density_g_cm3=5.61
        ).value
        for t in (300.0, 400.0, 500.0, 600.0, 700.0, 800.0, 900.0, 1000.0)
    ]
    assert min(ks) == pytest.approx(12.6, abs=0.11)
    assert max(ks) == pytest.approx(14.8, abs=0.15)
    assert ks[2] == pytest.approx(14.6559, abs=1e-3)
    missing = evaluate_thermophysical_model("zrh_simnad_1981_k", 500.0)
    assert missing.value is None and missing.usable_for_final_margins is False
    hot = evaluate_thermophysical_model("zrh_simnad_1981_cp", 1100.0, h_zr_ratio=1.6)
    assert hot.out_of_validity_range is True


def test_mox_ornl_tm_2000_351() -> None:
    # Table 6.3: burnup 0 column and burnup 2 at% column, 95 percent TD.
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 673.0).value == pytest.approx(
        4.40, abs=0.01
    )
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 673.0).out_of_validity_range is True
    assert evaluate_thermophysical_model(
        "mox_carbajo_2001_k", 773.0, burnup_at_pct=2.0
    ).value == pytest.approx(2.82, abs=0.01)
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 1273.0).value == pytest.approx(
        2.52, abs=0.01
    )
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 2973.0).value == pytest.approx(
        2.85, abs=0.01
    )
    # Table 4.3 MOX (5 percent PuO2) cp x 1e-2 column.
    assert evaluate_thermophysical_model("mox_carbajo_2001_cp", 500.0).value == pytest.approx(
        282.53, rel=0.01
    )
    assert evaluate_thermophysical_model("mox_carbajo_2001_cp", 700.0).value == pytest.approx(
        301.81, rel=0.01
    )


def test_cited_temperature_independent_tags() -> None:
    for model_id in ("flibe_ornl_2006_k", "flibe_ornl_2006_cp", "triso_pyc_k"):
        assert CITED_TEMPERATURE_INDEPENDENT in THERMOPHYSICAL_REGISTRY[model_id].tags
        assert CITED_TEMPERATURE_INDEPENDENT in evaluate_thermophysical_model(model_id, 900.0).tags
    assert THERMOPHYSICAL_REGISTRY["sodium_anl_re_95_2_k"].tags == ()
