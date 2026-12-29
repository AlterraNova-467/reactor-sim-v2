"""M4-T11 tests: Groeneveld LUT CHF, W-3 cross-check, DNBR, MCPR and built-in limits."""

from __future__ import annotations

import math

import pytest

from physics.tests.test_m4_t05_forced_convection import (
    COSINE_SHAPE,
    _hex_pin_design,
    _power_field,
    _square_pin_design,
)
from physics.thermal_hydraulics import build_th_mesh
from physics.thermal_hydraulics.chf import (
    BUILTIN_LIMITS,
    LUT_ID,
    W3_ID,
    ChfInputError,
    LimitSelectionError,
    channel_cpr,
    core_mcpr,
    correction_k1,
    correction_k2,
    correction_k4,
    dnbr,
    evaluate_core_dnbr,
    evaluate_limit_status,
    evaluate_pin_dnbr,
    groeneveld_chf,
    load_groeneveld_lut,
    lookup_table_node_kW_m2,
    select_thermal_limit,
    trilinear_lut_chf_kW_m2,
    w3_chf,
    w3_uniform_chf_btu_hr_ft2,
)

FELDMAN_TRIADS = (
    (1.7, 8000.0, 0.0, 5795.2),
    (5.0, 5750.0, -0.15, 10847.5),
    (1.0, 0.0, -0.5, 8111.0),
    (210.0, 8000.0, 1.0, 0.0),
)


def test_lut_nodes_match_published_table_values() -> None:
    lut = load_groeneveld_lut()
    assert lut["raw_source_file"]["sha256"] == (
        "bd113fe78e43697200b7af69151dde4ce159e9b2b8be1f615f7e54778aa0e92c"
    )
    # NUREG/KM-0011 Appendix C, PDF page 108, first row: 100 kPa, G = 0.
    assert lookup_table_node_kW_m2(0.1, 0.0, -0.50) == 8111.0
    assert lookup_table_node_kW_m2(0.1, 0.0, -0.40) == 7252.0
    assert lookup_table_node_kW_m2(0.1, 50.0, -0.50) == 8317.0
    # Groeneveld et al. (2007) Appendix B cells recorded in M4-T01.
    assert lookup_table_node_kW_m2(1.0, 500.0, -0.30) == 8703.0
    assert lookup_table_node_kW_m2(0.3, 750.0, 0.60) == 656.0
    node, flags = trilinear_lut_chf_kW_m2(10.0, 2000.0, 0.0)
    assert flags == ()
    assert node == 4131.0


@pytest.mark.parametrize(("pressure_bar", "mass_flux", "quality", "published"), FELDMAN_TRIADS)
def test_feldman_2014_interpolated_examples(
    pressure_bar: float, mass_flux: float, quality: float, published: float
) -> None:
    value, flags = trilinear_lut_chf_kW_m2(pressure_bar / 10.0, mass_flux, quality)
    assert flags == ()
    assert value == pytest.approx(published, abs=1e-9)


def test_lut_outside_range_is_flagged_and_not_extrapolated() -> None:
    value, flags = trilinear_lut_chf_kW_m2(22.0, 1000.0, 0.0)
    assert value is None
    assert any(f.correlation == LUT_ID and f.variable == "pressure_MPa" for f in flags)
    result = groeneveld_chf(
        coolant_id="H2O",
        pressure_Pa=22.0e6,
        mass_flux_kg_m2_s=1000.0,
        quality=0.0,
        hydraulic_diameter_m=0.008,
        apply_k1=False,
    )
    assert result.chf_W_m2 is None
    assert result.out_of_validity_range
    assert not result.usable_for_final_margins


def test_k1_k2_k4_match_retrieved_ctf_forms() -> None:
    k1, flags = correction_k1(0.008)
    assert flags == ()
    assert k1 == pytest.approx(1.0)
    k1_large, flags_large = correction_k1(0.025)
    assert k1_large == pytest.approx(0.57)
    assert flags_large == ()
    k2 = correction_k2(0.0126, 0.0095, -0.10)
    assert k2 == pytest.approx(min(1.0, (0.5 + 2.0 * (0.0126 - 0.0095) / 0.0095) * math.exp(0.0)))
    k4 = correction_k4(0.008, 1.0, 0.0, 740.0, 36.0)
    assert k4 == pytest.approx(math.exp((0.008 / 1.0) * math.exp(0.0)))


def test_w3_reproduces_ctf_equation_544() -> None:
    q = w3_uniform_chf_btu_hr_ft2(
        pressure_psia=2250.0,
        mass_flux_lbm_hr_ft2=2.5e6,
        quality=0.0,
        heated_diameter_in=0.47,
        h_f_btu_lbm=700.0,
        h_in_btu_lbm=550.0,
    )
    p, g, x, d_h, dh = 2250.0, 2.5e6, 0.0, 0.47, 150.0
    expected = 1.0e6 * (
        ((2.022 - 0.0004302 * p) + (0.1722 - 0.0000984 * p) * math.exp((18.177 - 0.004129 * p) * x))
        * ((0.1484 - 1.596 * x + 0.1729 * x * abs(x)) * (g / 1.0e6) + 1.037)
        * (1.157 - 0.869 * x)
        * (0.2664 + 0.8357 * math.exp(-3.151 * d_h))
        * (0.8258 + 0.000794 * dh)
    )
    assert q == pytest.approx(expected, rel=1e-12)


def test_w3_outside_range_is_not_applicable() -> None:
    result = w3_chf(
        coolant_id="H2O",
        pressure_Pa=7.0e6,
        mass_flux_kg_m2_s=1500.0,
        quality=0.20,
        heated_diameter_m=0.012,
        hydraulic_diameter_m=0.012,
        heated_length_m=1.0,
        inlet_enthalpy_J_kg=1.2e6,
    )
    assert result.applicable is False
    assert result.chf_W_m2 is None
    assert result.out_of_validity_range
    assert any(f.correlation == W3_ID for f in result.flags)
    assert any("not applicable" in n for n in result.notes)


def test_w3_in_range_returns_chf() -> None:
    # 15.5 MPa is inside 800-2300 psia. G = 2500 kg/(m^2 s) is inside G/1e6 = 1-5.
    result = w3_chf(
        coolant_id="H2O",
        pressure_Pa=15.5e6,
        mass_flux_kg_m2_s=2500.0,
        quality=0.0,
        heated_diameter_m=0.012,
        hydraulic_diameter_m=0.010,
        heated_length_m=3.0,
        inlet_enthalpy_J_kg=1.3e6,
    )
    assert result.applicable is True
    assert result.chf_W_m2 is not None and result.chf_W_m2 > 0.0
    assert result.details["pressure_psia"] == pytest.approx(15.5e6 / 6894.757293168)


def test_dnbr_definition() -> None:
    assert dnbr(2.0e6, 1.0e6) == pytest.approx(2.0)
    assert dnbr(None, 1.0e6) is None
    assert dnbr(2.0e6, 0.0) is None


def test_default_limits_and_free_numeric_entry_rejected() -> None:
    dnbr_limit = select_thermal_limit("LIMIT-DNBR-DEFAULT")
    mcpr_limit = select_thermal_limit("LIMIT-MCPR-DEFAULT")
    assert dnbr_limit["limit"] == 1.30
    assert dnbr_limit["warning_below"] == 1.50
    assert mcpr_limit["limit"] == 1.20
    assert mcpr_limit["warning_below"] == 1.30
    assert "Rev 5 default" in mcpr_limit["citation"]
    ge = select_thermal_limit("LIMIT-MCPR-GE-BWR4-SL-TWO-LOOP")
    assert ge["limit"] == 1.07
    assert BUILTIN_LIMITS["LIMIT-DNBR-DEFAULT"]["limit"] == 1.30
    with pytest.raises(LimitSelectionError, match="free numeric"):
        select_thermal_limit(1.25)
    with pytest.raises(LimitSelectionError):
        select_thermal_limit("LIMIT-DNBR-MADE-UP")
    status = evaluate_limit_status(1.40, dnbr_limit)
    assert status["meets_limit"] is True
    assert status["warning"] is True
    status_ok = evaluate_limit_status(1.60, dnbr_limit)
    assert status_ok["status"] == "within_limit"
    status_low = evaluate_limit_status(1.20, dnbr_limit)
    assert status_low["status"] == "below_limit"


def test_pin_dnbr_and_mdnbr_on_every_pin() -> None:
    mesh = build_th_mesh(_square_pin_design(), axial_zones=8)
    power = _power_field(mesh, {c.channel_id: 40.0e3 for c in mesh.columns}, None)
    flows = {c.channel_id: 0.30 for c in mesh.columns}
    core = evaluate_core_dnbr(
        mesh,
        power,
        coolant_id="H2O",
        mass_flow_by_channel=flows,
        inlet_temperature_K=560.0,
        inlet_pressure_Pa=15.5e6,
        reactor_type="PWR",
    )
    assert len(core["pins"]) == len(mesh.columns)
    assert core["mdnbr"] is not None
    for pin in core["pins"]:
        assert len(pin["zones"]) == 8
        assert all("dnbr" in z for z in pin["zones"])
        assert pin["mdnbr"] is not None
        # W-3 heated length is the local length from the channel inlet. Zones
        # whose local length exceeds 144 in are reported not applicable.
        long_zones = [z for z in pin["zones"] if z["heated_length_m"] / 0.0254 > 144.0]
        assert long_zones
        assert all(z["w3_applicable"] is False for z in long_zones)
        assert all("w3" in z and "w3_dnbr" in z for z in pin["zones"])


def test_bwr_channel_cpr_and_mcpr() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=6)
    # First six entries of the M4-T05 cosine shape, used as a 6-zone axial profile.
    shape = COSINE_SHAPE[:6]
    power = _power_field(mesh, {c.channel_id: 80.0e3 for c in mesh.columns}, shape)
    flows = {c.channel_id: 0.25 for c in mesh.columns}
    channel_id = mesh.columns[0].channel_id
    cpr = channel_cpr(
        mesh,
        power,
        channel_id,
        coolant_id="H2O",
        mass_flow_kg_s=0.25,
        inlet_temperature_K=540.0,
        inlet_pressure_Pa=7.0e6,
        cpr_tolerance=1.0e-3,
        cpr_max_iterations=40,
        cpr_scale_max=20.0,
        reactor_type="BWR",
    )
    assert cpr["cpr"] is not None
    assert cpr["min_dnbr_at_cpr"] == pytest.approx(1.0, abs=2.0e-3)
    mcpr = core_mcpr(
        mesh,
        power,
        coolant_id="H2O",
        mass_flow_by_channel=flows,
        inlet_temperature_K=540.0,
        inlet_pressure_Pa=7.0e6,
        reactor_type="BWR",
        cpr_tolerance=1.0e-3,
        cpr_max_iterations=40,
        cpr_scale_max=20.0,
    )
    assert mcpr["mcpr"] is not None
    assert mcpr["mcpr"] == pytest.approx(min(ch["cpr"] for ch in mcpr["channels"]))
    pin = evaluate_pin_dnbr(
        mesh,
        power,
        channel_id,
        coolant_id="H2O",
        mass_flow_kg_s=0.25,
        inlet_temperature_K=540.0,
        inlet_pressure_Pa=7.0e6,
        reactor_type="BWR",
    )
    assert pin.mdnbr is not None


def test_missing_cpr_numerical_inputs_raise() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=4)
    power = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns})
    with pytest.raises(ChfInputError):
        channel_cpr(
            mesh,
            power,
            mesh.columns[0].channel_id,
            coolant_id="H2O",
            mass_flow_kg_s=0.25,
            inlet_temperature_K=540.0,
            inlet_pressure_Pa=7.0e6,
            cpr_tolerance=0.0,
            cpr_max_iterations=10,
            cpr_scale_max=5.0,
        )


def test_d2o_logs_fluid_scaling() -> None:
    result = groeneveld_chf(
        coolant_id="D2O",
        pressure_Pa=10.0e6,
        mass_flux_kg_m2_s=2000.0,
        quality=0.0,
        hydraulic_diameter_m=0.008,
    )
    assert result.details["fluid_scaling_applied"] is True
    assert "fluid_scaling_applied" in result.notes
    assert result.chf_W_m2 is not None
    assert result.usable_for_final_margins is False
