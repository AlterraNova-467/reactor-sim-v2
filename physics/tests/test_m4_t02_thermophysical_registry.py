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
from physics.materials.thermophysical_registry import PROPERTY_KINDS, catalog_model_usages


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
    assert len(implemented) >= 62
    for model in implemented:
        temp, pressure = _in_range_point(model.model_id)
        ev = evaluate_thermophysical_model(model.model_id, temp, pressure)
        assert ev.value is not None, (model.model_id, ev.notes)
        assert math.isfinite(ev.value) and ev.value > 0.0, model.model_id
        assert ev.out_of_validity_range is False, (model.model_id, ev.flags)
        assert ev.usable_for_final_margins is True
        assert ev.unit == model.unit


def test_unimplemented_models_are_registered_and_blocked() -> None:
    blocked = [m for m in THERMOPHYSICAL_REGISTRY.values() if not m.implemented]
    assert blocked, "expected explicit unavailable records for unverified sources"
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
    # MOX IAEA tutorial Table 2.27: cp 240 J/(kg*K) at 298 K; k 7.82 W/(m*K) at 95 percent density, 298 K.
    assert evaluate_thermophysical_model("mox_carbajo_2001_cp", 298.0).value == pytest.approx(
        240.0, abs=1.0
    )
    assert evaluate_thermophysical_model("mox_carbajo_2001_k", 573.0).value == pytest.approx(
        4.84, abs=0.02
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
