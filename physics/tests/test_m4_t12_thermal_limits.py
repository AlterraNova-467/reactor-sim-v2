"""M4-T12 tests: built-in cited 3-tier thermal limits and safety margins."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from physics.materials.catalog import load_material
from physics.thermal_hydraulics.chf import LimitSelectionError, select_thermal_limit
from physics.thermal_hydraulics.conduction import RadialConductionResult
from physics.thermal_hydraulics.coolant_properties import saturation_temperature_K
from physics.thermal_hydraulics.limits import (
    DEFAULT_ACTIVE_TIER,
    TIER_DBA,
    TIER_MELT,
    TIER_NORMAL,
    LimitOverrideError,
    compute_ratio_margin,
    compute_temperature_margin,
    evaluate_dnbr_mcpr_margin,
    evaluate_material_tier,
    hover_note_for_limit,
    list_data_gaps,
    list_th_materials,
    load_thermal_limits,
    margins_from_radial_conduction,
    material_limit_record,
    reject_limit_override,
    select_active_tier,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
LIMITS_PATH = REPO_ROOT / "data" / "thermal_hydraulics" / "limits" / "thermal_limits.json"

PCT_2200F_K = (2200.0 - 32.0) * 5.0 / 9.0 + 273.15


def test_default_active_tier_is_normal_operating() -> None:
    record = load_thermal_limits()
    assert record["default_active_tier"] == "normal_operating"
    assert DEFAULT_ACTIVE_TIER == TIER_NORMAL
    assert select_active_tier() == "normal_operating"
    assert select_active_tier(None) == "normal_operating"


def test_numeric_tier_and_unknown_tier_are_rejected() -> None:
    with pytest.raises(LimitSelectionError):
        select_active_tier(1477.59)
    with pytest.raises(LimitSelectionError):
        select_active_tier("severe_accident")


def test_user_override_on_builtin_material_is_rejected() -> None:
    with pytest.raises(LimitOverrideError):
        reject_limit_override("clad.zircaloy_4", 1500.0)
    with pytest.raises(LimitOverrideError):
        evaluate_material_tier(
            "clad.zircaloy_4",
            600.0,
            tier=TIER_DBA,
            allow_override=1500.0,
        )


def test_every_th_material_has_three_tiers_and_hover_citations() -> None:
    record = load_thermal_limits()
    assert record["read_only"] is True
    materials = list_th_materials()
    assert "fuel.uo2" in materials
    assert "clad.zircaloy_4" in materials
    assert "coolant.sodium" in materials
    for mid in materials:
        item = material_limit_record(mid)
        assert set(item["tiers"]) == {TIER_NORMAL, TIER_DBA, TIER_MELT}
        for tier in item["tiers"].values():
            if tier["status"] == "data_gap":
                assert tier["limits"] == []
                assert tier["reason"]
            for limit in tier["limits"]:
                note = hover_note_for_limit(limit)
                assert limit["source_citation"]
                assert limit["source_page_or_table"]
                assert note
                assert limit["read_only"] is True


def test_catalog_melting_points_are_reused_not_reinvented() -> None:
    for mid in list_th_materials():
        catalog = load_material(mid)
        melt = catalog.get("thermophysical_properties", {}).get("melting_point_K")
        limits = material_limit_record(mid)["tiers"][TIER_MELT]["limits"]
        melting = [lim for lim in limits if lim["kind"] in {"melting", "freezing", "liquidus"}]
        if melt is None:
            assert melting == []
            continue
        assert len(melting) == 1
        assert melting[0]["value_K"] == float(melt["value"])
        assert melt["source_citation"] in melting[0]["source_citation"]


def test_uo2_melting_matches_retrieved_tecdoc_1496() -> None:
    limits = material_limit_record("fuel.uo2")["tiers"][TIER_MELT]["limits"]
    melting = next(lim for lim in limits if lim["kind"] == "melting")
    assert melting["value_K"] == 3120.0
    assert "3120" in melting["retrieved_cross_check"]
    assert "fresh" in melting["applicability"]
    assert material_limit_record("fuel.uo2")["tiers"][TIER_NORMAL]["status"] == "data_gap"


def test_lwr_dba_pct_from_retrieved_10_cfr_50_46() -> None:
    for mid in ("clad.zircaloy_2", "clad.zircaloy_4", "clad.zirlo"):
        tier = material_limit_record(mid)["tiers"][TIER_DBA]
        assert tier["status"] == "available"
        limit = tier["limits"][0]
        assert limit["source_value"] == 2200.0
        assert limit["source_unit"] == "degF"
        assert limit["value_K"] == pytest.approx(PCT_2200F_K)
        assert "2200" in limit["source_page_or_table"]
        related = material_limit_record(mid)["related_criteria"]
        assert related[0]["value"] == 0.17
        assert "0.17" in related[0]["source_page_or_table"]
    m5 = material_limit_record("clad.m5")["tiers"][TIER_DBA]
    assert m5["status"] == "data_gap"
    assert m5["limits"] == []


def test_triso_uo2_kernel_limits_from_retrieved_tecdoc_1645() -> None:
    rec = material_limit_record("fuel.triso_uo2_kernel")
    normal = rec["tiers"][TIER_NORMAL]["limits"][0]
    dba = rec["tiers"][TIER_DBA]["limits"][0]
    assert normal["source_value"] == 1250.0
    assert normal["value_K"] == pytest.approx(1523.15)
    assert dba["source_value"] == 1600.0
    assert dba["value_K"] == pytest.approx(1873.15)
    uco = material_limit_record("fuel.triso_uco_kernel")
    assert uco["tiers"][TIER_NORMAL]["status"] == "data_gap"
    assert uco["tiers"][TIER_DBA]["status"] == "data_gap"


def test_missing_cited_limits_are_data_gaps() -> None:
    gaps = list_data_gaps()
    assert gaps
    uo2_normal = evaluate_material_tier("fuel.uo2", 1200.0)
    assert uo2_normal["active_tier"] == TIER_NORMAL
    assert uo2_normal["data_gaps"]
    assert uo2_normal["usable_for_final_margins"] is False
    assert uo2_normal["limits"] == []
    ss316 = material_limit_record("clad.ss316")["tiers"][TIER_NORMAL]
    assert ss316["status"] == "data_gap"
    assert "316H" in ss316["reason"]


def test_upper_bound_margin_difference_and_percentage() -> None:
    # Difference divided by the limit, Kelvin.
    margin = compute_temperature_margin(2808.0, 3120.0, bound="upper")
    assert margin["difference_K"] == pytest.approx(312.0)
    assert margin["percent_margin"] == pytest.approx(312.0 / 3120.0)
    assert margin["percent_definition"] == "difference divided by the limit"
    assert margin["meets_limit"] is True
    exceeded = compute_temperature_margin(3200.0, 3120.0, bound="upper")
    assert exceeded["difference_K"] == pytest.approx(-80.0)
    assert exceeded["percent_margin"] == pytest.approx(-80.0 / 3120.0)
    assert exceeded["meets_limit"] is False


def test_freezing_lower_bound_margin_uses_correct_sign() -> None:
    melt = material_limit_record("coolant.sodium")["tiers"][TIER_MELT]["limits"]
    freezing = next(lim for lim in melt if lim["kind"] == "freezing")
    assert freezing["bound"] == "lower"
    safe = compute_temperature_margin(400.0, freezing["value_K"], bound="lower")
    assert safe["difference_K"] == pytest.approx(400.0 - freezing["value_K"])
    assert safe["percent_margin"] == pytest.approx(
        (400.0 - freezing["value_K"]) / freezing["value_K"]
    )
    assert safe["meets_limit"] is True
    frozen = compute_temperature_margin(360.0, freezing["value_K"], bound="lower")
    assert frozen["difference_K"] < 0.0
    assert frozen["meets_limit"] is False
    evaluated = evaluate_material_tier("coolant.sodium", 400.0, tier=TIER_MELT)
    freeze_eval = next(item for item in evaluated["limits"] if item["kind"] == "freezing")
    assert freeze_eval["margin"]["difference_K"] == pytest.approx(400.0 - freezing["value_K"])


def test_dba_zircaloy_margin_example() -> None:
    result = evaluate_material_tier("clad.zircaloy_4", 1200.0, tier=TIER_DBA)
    assert result["usable_for_final_margins"] is True
    margin = result["limits"][0]["margin"]
    assert margin["difference_K"] == pytest.approx(PCT_2200F_K - 1200.0)
    assert margin["percent_margin"] == pytest.approx((PCT_2200F_K - 1200.0) / PCT_2200F_K)
    assert "2200" in result["limits"][0]["hover_note"]


def test_dnbr_mcpr_margins_reuse_m4_t11_selection() -> None:
    dnbr_limit = select_thermal_limit("LIMIT-DNBR-DEFAULT")
    result = evaluate_dnbr_mcpr_margin(1.56, "LIMIT-DNBR-DEFAULT")
    assert result["reuse"] == "physics.thermal_hydraulics.chf.select_thermal_limit"
    assert result["limit"] == dnbr_limit["limit"]
    expected = compute_ratio_margin(1.56, 1.30)
    assert result["margin"]["difference"] == pytest.approx(expected["difference"])
    assert result["margin"]["percent_margin"] == pytest.approx(expected["percent_margin"])
    with pytest.raises(LimitSelectionError):
        evaluate_dnbr_mcpr_margin(1.56, 1.30)


def test_margins_from_conduction_temperatures() -> None:
    conduction = RadialConductionResult(
        r_m=(0.0, 0.004),
        temp_K=(1400.0, 900.0),
        k_W_mK=(3.0, 3.0),
        fuel_center_K=1400.0,
        fuel_surface_K=900.0,
        clad_inner_K=700.0,
        clad_outer_K=620.0,
        gap_width_m=8.0e-5,
        gap=None,
        iterations=1,
        out_of_validity_range=False,
        flags=(),
        usable_for_final_margins=True,
    )
    result = margins_from_radial_conduction(
        conduction,
        fuel_material_id="fuel.uo2",
        clad_material_id="clad.zircaloy_4",
        tier=TIER_MELT,
    )
    assert result["fuel_center_K"] == 1400.0
    assert result["clad_temperature_K"] == 700.0
    fuel_margin = result["fuel"]["limits"][0]["margin"]
    assert fuel_margin["difference_K"] == pytest.approx(3120.0 - 1400.0)
    clad_margin = result["clad"]["limits"][0]["margin"]
    clad_melt = material_limit_record("clad.zircaloy_4")["tiers"][TIER_MELT]["limits"][0]
    assert clad_margin["difference_K"] == pytest.approx(clad_melt["value_K"] - 700.0)


def test_flibe_uf4_liquidus_is_a_lower_bound() -> None:
    limits = material_limit_record("fuel.flibe_uf4")["tiers"][TIER_MELT]["limits"]
    liquidus = next(lim for lim in limits if lim["kind"] == "liquidus")
    assert liquidus["bound"] == "lower"
    assert liquidus["value_K"] == 732.0
    safe = evaluate_material_tier("fuel.flibe_uf4", 800.0, tier=TIER_MELT)
    margin = safe["limits"][0]["margin"]
    assert margin["difference_K"] == pytest.approx(800.0 - 732.0)
    assert margin["percent_margin"] == pytest.approx((800.0 - 732.0) / 732.0)
    assert margin["meets_limit"] is True
    frozen = evaluate_material_tier("fuel.flibe_uf4", 700.0, tier=TIER_MELT)
    assert frozen["limits"][0]["margin"]["difference_K"] < 0.0
    assert frozen["limits"][0]["margin"]["meets_limit"] is False


def test_h2o_boiling_reuses_m4_t04_saturation_temperature() -> None:
    pressure_Pa = 101325.0
    t_sat = float(saturation_temperature_K("H2O", pressure_Pa).value)
    result = evaluate_material_tier(
        "coolant.h2o",
        t_sat - 10.0,
        tier=TIER_MELT,
        pressure_Pa=pressure_Pa,
    )
    boiling = next(item for item in result["limits"] if item["kind"] == "boiling")
    assert boiling["limit_K"] == pytest.approx(t_sat)
    assert boiling["margin"]["difference_K"] == pytest.approx(10.0)
    assert boiling["margin"]["percent_margin"] == pytest.approx(10.0 / t_sat)
    missing_p = evaluate_material_tier("coolant.h2o", 350.0, tier=TIER_MELT)
    assert missing_p["limits"][0]["status"] == "unavailable"
    assert missing_p["usable_for_final_margins"] is False


def test_nak78_boiling_estimate_is_not_usable_for_final_margins() -> None:
    result = evaluate_material_tier("coolant.nak_78", 500.0, tier=TIER_MELT)
    boiling = next(item for item in result["limits"] if item["kind"] == "boiling")
    assert boiling["estimate"] is True
    assert boiling["limit_K"] == pytest.approx(1058.15)
    assert result["usable_for_final_margins"] is False
    staged = material_limit_record("coolant.nak_78")["tiers"][TIER_MELT]["limits"]
    nak_boil = next(lim for lim in staged if lim["kind"] == "boiling")
    assert "never usable" in nak_boil["applicability"]


def test_triso_sic_melting_citation_incomplete_is_not_usable() -> None:
    result = evaluate_material_tier("fuel.triso_sic", 1000.0, tier=TIER_MELT)
    melting = next(item for item in result["limits"] if item["kind"] == "melting")
    assert melting["citation_incomplete"] is True
    assert result["usable_for_final_margins"] is False
    pyc = material_limit_record("fuel.triso_ipyc")["tiers"][TIER_MELT]["limits"][0]
    assert "PNNL-31427" in pyc["source_citation"]
    assert "density table" in pyc["source_page_or_table"]


def test_limits_json_is_the_staged_record() -> None:
    staged = json.loads(LIMITS_PATH.read_text(encoding="utf-8"))
    assert staged["record_type"] == "thermal_limits_3_tier"
    assert staged["ticket"] == "M4-T12"
    loaded = load_thermal_limits()
    assert loaded["record_id"] == staged["record_id"]
