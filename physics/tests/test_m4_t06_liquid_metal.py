"""M4-T06 tests: liquid-metal heat transfer and flow for Na, Pb, LBE and NaK-78."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from physics.thermal_hydraulics import (
    MissingTHInputError,
    build_th_mesh,
    solve_channel_liquid_metal,
)
from physics.thermal_hydraulics.coolant_properties import evaluate_coolant_state
from physics.thermal_hydraulics.liquid_metal import (
    L1_ID,
    L2_ID,
    L3_ID,
    LiquidMetalInputError,
    check_liquid_metal_limits,
    hexagonal_bundle_subchannel_counts,
    liquid_metal_boiling_point,
    liquid_metal_bundle_nusselt,
    liquid_metal_melting_point,
    liquid_metal_nusselt,
    liquid_metal_tube_nusselt,
    mikityuk_bundle_nusselt,
    peclet_number,
    rehme_wire_wrap_friction_factor,
    seban_shimazaki_tube_nusselt,
    skupinski_tube_nusselt,
    upgraded_cheng_todreas_regime_boundaries,
    upgraded_cheng_todreas_wire_wrap_friction_factor,
    wire_wrap_geometry,
)
from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"

# Cited melting and normal boiling points used by the limit checks.
MELTING_K = {"Na": 370.98, "Pb": 600.6, "LBE": 398.0, "NaK-78": 260.5}
BOILING_K = {"Na": 1154.7, "Pb": 2021.0, "LBE": 1927.0, "NaK-78": 785.0 + 273.15}

# Handbook Nusselt values: cited IAEA (2024) / OECD-NEA formulae evaluated at the
# stated Peclet numbers. IAEA Fig. 36 compares bundle correlations at P/D = 1.17.
MIKITYUK_PD_117 = {
    30.0: 5.898252,
    100.0: 6.366871,
    400.0: 7.846472,
    1000.0: 10.157827,
    2000.0: 13.378407,
    5000.0: 21.359705,
}
SKUPINSKI_NU = {
    58.0: 5.351529,
    100.0: 5.654011,
    400.0: 7.444674,
    1000.0: 10.419790,
    5000.0: 26.014341,
    13100.0: 51.826194,
}
SEBAN_NU = {
    100.0: 5.995268,
    400.0: 8.017088,
    1000.0: 11.279716,
    5000.0: 27.757053,
    20000.0: 73.986483,
}

CLAD_KW = {
    "clad_conductivity_model_id": "ht9_leibowitz_1988_k",
    "clad_inner_radius_m": 0.0041783,
    "clad_outer_radius_m": 0.0047498,
}
LOSSES = [
    {"location": "inlet", "K": 0.5, "citation": "test cited inlet loss"},
    {"location": "outlet", "K": 1.0, "citation": "test cited outlet loss"},
]
NOMINAL_T_P = {
    "Na": (673.15, 0.2e6),
    "Pb": (773.15, 0.5e6),
    "LBE": (673.15, 0.5e6),
    "NaK-78": (673.15, 0.2e6),
}


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES_DIR / name).read_text(encoding="utf-8"))


def _pin_parts(prefix: str, r_fuel: float, r_gap: float, r_clad: float) -> list[dict[str, Any]]:
    return [
        {
            "component_id": f"{prefix}.pellet",
            "name": "pellet",
            "kind": "fuel_pellet",
            "shape": "circular",
            "geometry": {"outer_radius_cm": r_fuel},
            "material_id": "fuel.uo2",
        },
        {
            "component_id": f"{prefix}.gap",
            "name": "gap",
            "kind": "other_user_defined",
            "shape": "annular",
            "geometry": {"inner_radius_cm": r_fuel, "outer_radius_cm": r_gap},
            "material_id": "coolant.helium",
        },
        {
            "component_id": f"{prefix}.clad",
            "name": "clad",
            "kind": "pin",
            "shape": "annular",
            "geometry": {"inner_radius_cm": r_gap, "outer_radius_cm": r_clad},
            "material_id": "clad.ht9",
        },
        {
            "component_id": f"{prefix}.rod",
            "name": "rod",
            "kind": "pin",
            "shape": "circular",
            "geometry": {"outer_radius_cm": r_clad},
            "material_id": "coolant.sodium",
            "children": [f"{prefix}.pellet", f"{prefix}.gap", f"{prefix}.clad"],
        },
    ]


def _ap1000_dims() -> tuple[float, float, float, float, float]:
    ap = _load("ap1000_feasibility.json")
    parts = {p["component_id"]: p for p in ap["sub_parts"]}
    return (
        parts["ap.pellet"]["geometry"]["outer_radius_cm"],
        parts["ap.gap"]["geometry"]["outer_radius_cm"],
        parts["ap.clad"]["geometry"]["outer_radius_cm"],
        ap["cited_dimensions"]["rod_pitch_cm"],
        ap["cited_dimensions"]["active_fuel_height_cm"],
    )


def _hex_pin_design(pitch_cm: float | None = None) -> dict[str, Any]:
    r_fuel, r_gap, r_clad, pitch, height = _ap1000_dims()
    return {
        "archetype": "hexagonal_pin_lattice",
        "sub_parts": _pin_parts("lm", r_fuel, r_gap, r_clad),
        "archetype_config": {
            "pitch_cm": pitch if pitch_cm is None else pitch_cm,
            "height_cm": height,
            "rings": [["lm.rod"] * 6, ["lm.rod"]],
            "orientation": "y",
            "coolant_material_id": "coolant.sodium",
        },
    }


def _power_field(mesh: Any, per_channel_W: dict[str, float], usable: bool = True) -> MappedPowerField:
    cells = []
    for c in mesh.cells:
        n = sum(1 for x in mesh.cells if x.channel_id == c.channel_id)
        q = per_channel_W[c.channel_id] / n
        cells.append(
            MappedCellPower(
                c.channel_id,
                dict(c.radial_position),
                c.axial_zone,
                q,
                0.0,
                None,
                q / c.dz_m / 1000.0,
                q / c.heated_area_m2 if c.heated_area_m2 > 0 else None,
            )
        )
    total = sum(x.Q_W for x in cells)
    return MappedPowerField(
        cells=tuple(cells),
        core_thermal_power_W=total,
        mapped_power_sum_W=total,
        conservation_relative_residual=0.0,
        source_tally_power_W=total,
        source_tally_relative_residual=0.0,
        normalization_relative_tolerance=1e-6,
        power_source="analytic test power field",
        usable_for_final_margins=usable,
        margin_usability_reason="test field" if usable else "test field marked not usable",
        verified=True,
        accuracy_tier="screening",
        source_converged=True,
        tally_warnings=(),
        hot_channel_id=None,
        hot_pin_q_prime_kW_m=None,
        hot_pin_q_prime_std_kW_m=None,
        hot_pin_reference_match=None,
    )


# --------------------------------------------------------------------------------------
# Handbook Nusselt values
# --------------------------------------------------------------------------------------


def test_peclet_is_reynolds_times_prandtl() -> None:
    assert peclet_number(2.0e4, 0.005) == pytest.approx(100.0)


@pytest.mark.parametrize(("pe", "nu_handbook"), list(MIKITYUK_PD_117.items()))
def test_mikityuk_handbook_nusselt_at_pd_117(pe: float, nu_handbook: float) -> None:
    computed = mikityuk_bundle_nusselt(pe, 1.17)
    expected = 0.047 * (1.0 - math.exp(-3.8 * (1.17 - 1.0))) * (pe**0.77 + 250.0)
    assert computed == pytest.approx(expected, rel=1e-12)
    assert computed == pytest.approx(nu_handbook, rel=5e-6)
    result = liquid_metal_bundle_nusselt(1.17, peclet=pe, lattice_type="triangular")
    assert result.nusselt == pytest.approx(nu_handbook, rel=5e-6)
    assert result.correlation_id == L1_ID
    assert result.usable_for_final_margins
    assert not result.out_of_validity_range


@pytest.mark.parametrize("pd", (1.10, 1.17, 1.50, 1.95))
def test_mikityuk_formula_matches_iaea_eq_203(pd: float) -> None:
    pe = 1000.0
    expected = 0.047 * (1.0 - math.exp(-3.8 * (pd - 1.0))) * (pe**0.77 + 250.0)
    assert mikityuk_bundle_nusselt(pe, pd) == pytest.approx(expected, rel=1e-12)
    assert liquid_metal_bundle_nusselt(pd, peclet=pe).usable_for_final_margins


@pytest.mark.parametrize(("pe", "nu_handbook"), list(SKUPINSKI_NU.items()))
def test_skupinski_handbook_nusselt(pe: float, nu_handbook: float) -> None:
    computed = skupinski_tube_nusselt(pe)
    expected = 4.82 + 0.0185 * pe**0.827
    assert computed == pytest.approx(expected, rel=1e-12)
    assert computed == pytest.approx(nu_handbook, rel=5e-6)


def test_skupinski_intercept_matches_iaea_minimum_4_82() -> None:
    # IAEA (2024) Section 6 notes that the Skupinski minimum Nusselt number is 4.82.
    assert skupinski_tube_nusselt(1.0e-12) == pytest.approx(4.82, abs=1e-9)


@pytest.mark.parametrize(("pe", "nu_handbook"), list(SEBAN_NU.items()))
def test_seban_shimazaki_handbook_nusselt(pe: float, nu_handbook: float) -> None:
    computed = seban_shimazaki_tube_nusselt(pe)
    expected = 5.0 + 0.025 * pe**0.8
    assert computed == pytest.approx(expected, rel=1e-12)
    assert computed == pytest.approx(nu_handbook, rel=5e-6)


def test_tube_nusselt_uses_skupinski_primary_and_seban_cross_check() -> None:
    result = liquid_metal_tube_nusselt(peclet=400.0, reynolds=8.0e4, prandtl=0.005)
    assert result.correlation_id == L2_ID
    assert result.nusselt == pytest.approx(SKUPINSKI_NU[400.0], rel=5e-6)
    assert result.cross_check_correlation_id == L3_ID
    assert result.cross_check_nusselt == pytest.approx(SEBAN_NU[400.0], rel=5e-6)
    assert result.usable_for_final_margins


def test_nusselt_dispatch_bundle_and_tube() -> None:
    bundle = liquid_metal_nusselt("rod_bundle", peclet=400.0, pitch_over_diameter=1.17)
    tube = liquid_metal_nusselt("tube", peclet=400.0, reynolds=8.0e4, prandtl=0.005)
    assert bundle.correlation_id == L1_ID
    assert tube.correlation_id == L2_ID
    with pytest.raises(LiquidMetalInputError):
        liquid_metal_nusselt("rod_bundle", peclet=400.0)
    with pytest.raises(LiquidMetalInputError):
        liquid_metal_nusselt("annulus", peclet=400.0)


# --------------------------------------------------------------------------------------
# Validity flags: Peclet and P/D
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("pe", "pd", "variable"),
    [
        (29.0, 1.17, "Pe"),
        (5001.0, 1.17, "Pe"),
        (400.0, 1.09, "P_over_D"),
        (400.0, 1.96, "P_over_D"),
    ],
)
def test_mikityuk_out_of_range_flagged_without_silent_extrapolation(
    pe: float, pd: float, variable: str
) -> None:
    result = liquid_metal_bundle_nusselt(pd, peclet=pe)
    expected = mikityuk_bundle_nusselt(pe, pd)
    assert result.nusselt == pytest.approx(expected, rel=1e-12)
    assert result.out_of_validity_range
    assert not result.usable_for_final_margins
    assert any(f.variable == variable and f.correlation == L1_ID for f in result.flags)
    if pe < 30.0:
        assert any("no laminar liquid-metal bundle limit is approved" in n for n in result.notes)


@pytest.mark.parametrize(
    ("pe", "re", "pr", "variable"),
    [
        (57.0, 2.0e4, 0.00285, "Pe"),
        (1.32e4, 2.0e5, 0.066, "Pe"),
        (400.0, 9.0e3, 400.0 / 9.0e3, "Re"),
        (400.0, 2.0e3, 0.2, "Pr"),
    ],
)
def test_skupinski_out_of_range_flagged(pe: float, re: float, pr: float, variable: str) -> None:
    result = liquid_metal_tube_nusselt(peclet=pe, reynolds=re, prandtl=pr)
    assert result.nusselt == pytest.approx(skupinski_tube_nusselt(pe), rel=1e-12)
    assert result.out_of_validity_range
    assert not result.usable_for_final_margins
    assert any(f.variable == variable for f in result.flags)


def test_square_and_hexagonal_lattices_use_the_same_mikityuk_formula() -> None:
    tri = liquid_metal_bundle_nusselt(1.17, peclet=400.0, lattice_type="triangular")
    sq = liquid_metal_bundle_nusselt(1.17, peclet=400.0, lattice_type="square")
    hex_ = liquid_metal_bundle_nusselt(1.17, peclet=400.0, lattice_type="hexagonal")
    assert tri.nusselt == sq.nusselt == hex_.nusselt
    assert hex_.lattice_type == "triangular"


# --------------------------------------------------------------------------------------
# Freezing and boiling limits
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("coolant", ("Na", "Pb", "LBE", "NaK-78"))
def test_cited_melting_and_boiling_points(coolant: str) -> None:
    melt = liquid_metal_melting_point(coolant)
    boil = liquid_metal_boiling_point(coolant)
    assert melt["value_K"] == pytest.approx(MELTING_K[coolant])
    assert boil["value_K"] == pytest.approx(BOILING_K[coolant])
    assert melt["source_citation"]
    assert boil["source_citation"]


@pytest.mark.parametrize("coolant", ("Na", "Pb", "LBE", "NaK-78"))
def test_freezing_flag_below_cited_melting_point(coolant: str) -> None:
    t_melt = MELTING_K[coolant]
    cold = check_liquid_metal_limits(coolant, {"T_b": t_melt - 1.0})
    edge = check_liquid_metal_limits(coolant, {"T_b": t_melt})
    assert cold.freezing_risk
    assert not cold.usable_for_final_margins
    assert any(f.flag == "freezing_risk" for f in cold.limit_flags)
    assert any(f.flag == "below_melting_point" for f in cold.limit_flags)
    assert not edge.freezing_risk
    assert edge.usable_for_final_margins


@pytest.mark.parametrize("coolant", ("Na", "Pb", "LBE", "NaK-78"))
def test_boiling_flag_above_cited_boiling_point(coolant: str) -> None:
    t_boil = BOILING_K[coolant]
    hot = check_liquid_metal_limits(coolant, {"T_co": t_boil + 1.0})
    edge = check_liquid_metal_limits(coolant, {"T_co": t_boil})
    assert hot.boiling_risk
    assert not hot.usable_for_final_margins
    assert any(f.flag == "boiling_risk" for f in hot.limit_flags)
    assert any(f.flag == "above_boiling_point" for f in hot.limit_flags)
    assert not edge.boiling_risk
    assert edge.usable_for_final_margins


def test_non_liquid_metal_coolant_rejected() -> None:
    with pytest.raises(LiquidMetalInputError):
        liquid_metal_melting_point("H2O")
    with pytest.raises(LiquidMetalInputError):
        check_liquid_metal_limits("FLiBe", {"T_b": 800.0})


# --------------------------------------------------------------------------------------
# Wire-wrapped bundle friction
# --------------------------------------------------------------------------------------


WIRE = {
    "rod_diameter_m": 0.00655,
    "rod_pitch_m": 0.00766,
    "wire_diameter_m": 0.00100,
    "wire_lead_length_m": 0.20,
    "duct_to_rod_gap_m": 0.00111,
    "n_rods": 19,
}


def test_hexagonal_bundle_counts() -> None:
    assert hexagonal_bundle_subchannel_counts(7) == (1, 6, 6, 6)
    assert hexagonal_bundle_subchannel_counts(19) == (2, 24, 12, 6)
    assert hexagonal_bundle_subchannel_counts(37) == (3, 54, 18, 6)
    with pytest.raises(LiquidMetalInputError):
        hexagonal_bundle_subchannel_counts(8)


def test_uctd_regime_boundaries_match_2018_upgrade() -> None:
    pd = WIRE["rod_pitch_m"] / WIRE["rod_diameter_m"]
    re_bl, re_bt = upgraded_cheng_todreas_regime_boundaries(pd)
    assert re_bl == pytest.approx(320.0 * 10.0 ** (pd - 1.0))
    assert re_bt == pytest.approx(10000.0 * 10.0 ** (0.7 * (pd - 1.0)))


def test_uctd_wire_drag_and_sweeping_constants() -> None:
    re = 2.0e4
    result = upgraded_cheng_todreas_wire_wrap_friction_factor(re, **WIRE)
    hd = WIRE["wire_lead_length_m"] / WIRE["rod_diameter_m"]
    dw_d = WIRE["wire_diameter_m"] / WIRE["rod_diameter_m"]
    wd_t = (19.56 - 98.71 * dw_d + 303.47 * dw_d**2) * hd ** (-0.541)
    ws_t = -11.0 * math.log10(hd) + 19.0
    assert result.parameters["W_dT"] == pytest.approx(wd_t)
    assert result.parameters["W_dL"] == pytest.approx(1.4 * wd_t)
    assert result.parameters["W_sT"] == pytest.approx(ws_t)
    assert result.parameters["W_sL"] == pytest.approx(ws_t)
    assert result.friction_factor is not None and result.friction_factor > 0.0
    assert result.regime == "turbulent"
    assert result.usable_for_final_margins


def test_uctd_laminar_and_transition_regimes() -> None:
    pd = WIRE["rod_pitch_m"] / WIRE["rod_diameter_m"]
    re_bl, re_bt = upgraded_cheng_todreas_regime_boundaries(pd)
    lam = upgraded_cheng_todreas_wire_wrap_friction_factor(re_bl * 0.5, **WIRE)
    trans = upgraded_cheng_todreas_wire_wrap_friction_factor(0.5 * (re_bl + re_bt), **WIRE)
    turb = upgraded_cheng_todreas_wire_wrap_friction_factor(re_bt * 1.1, **WIRE)
    assert lam.regime == "laminar"
    assert trans.regime == "transition"
    assert turb.regime == "turbulent"
    assert lam.friction_factor > trans.friction_factor > 0.0
    assert turb.friction_factor > 0.0


def test_uctd_out_of_range_flagged() -> None:
    low_re = upgraded_cheng_todreas_wire_wrap_friction_factor(20.0, **WIRE)
    assert low_re.out_of_validity_range
    assert not low_re.usable_for_final_margins
    wide = dict(WIRE)
    wide["rod_pitch_m"] = 1.50 * WIRE["rod_diameter_m"]
    wide_pd = upgraded_cheng_todreas_wire_wrap_friction_factor(2.0e4, **wide)
    assert any(f.variable == "P_over_D" for f in wide_pd.flags)


def test_rehme_cross_check_positive_and_range() -> None:
    result = rehme_wire_wrap_friction_factor(2.0e4, **WIRE)
    assert result.friction_factor is not None and result.friction_factor > 0.0
    assert result.usable_for_final_margins
    low = rehme_wire_wrap_friction_factor(500.0, **WIRE)
    assert low.out_of_validity_range
    geo = wire_wrap_geometry(**WIRE)
    assert geo.bundle_hydraulic_diameter_m > 0.0
    assert geo.n_rings == 2


def test_wire_wrap_geometry_requires_pitch_at_least_rod_plus_wire() -> None:
    bad = dict(WIRE)
    bad["rod_pitch_m"] = WIRE["rod_diameter_m"]
    with pytest.raises(LiquidMetalInputError):
        wire_wrap_geometry(**bad)


# --------------------------------------------------------------------------------------
# Axial channel solver
# --------------------------------------------------------------------------------------


def _solve_hex(
    coolant: str,
    *,
    mass_flow: float = 0.25,
    power_W: float = 8.0e3,
    inlet_T: float | None = None,
    form_losses: list[dict[str, Any]] | None = LOSSES,
    geometry: str = "rod_bundle",
    friction_geometry: str | None = None,
    pitch_cm: float | None = None,
    usable_power: bool = True,
    wire_wrap: dict[str, Any] | None = None,
) -> Any:
    t_in, p_in = NOMINAL_T_P[coolant]
    if inlet_T is not None:
        t_in = inlet_T
    mesh = build_th_mesh(_hex_pin_design(pitch_cm=pitch_cm), axial_zones=8)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: power_W for c in mesh.columns}, usable=usable_power)
    kwargs: dict[str, Any] = dict(CLAD_KW)
    if form_losses is not None:
        kwargs["form_losses"] = form_losses
    if friction_geometry is not None:
        kwargs["friction_geometry"] = friction_geometry
    if wire_wrap is not None:
        kwargs["wire_wrap"] = wire_wrap
    if geometry == "tube":
        kwargs["geometry"] = "tube"
        kwargs["friction_geometry"] = friction_geometry or "pipe"
        kwargs["relative_roughness"] = 0.0
    return solve_channel_liquid_metal(
        mesh,
        pf,
        cid,
        coolant_id=coolant,
        mass_flow_kg_s=mass_flow,
        inlet_temperature_K=t_in,
        inlet_pressure_Pa=p_in,
        **kwargs,
    )


@pytest.mark.parametrize("coolant", ("Na", "Pb", "LBE", "NaK-78"))
def test_axial_channel_energy_conservation_and_bundle_nusselt(coolant: str) -> None:
    res = _solve_hex(coolant)
    q_sum = sum(c.Q_W for c in res.cells)
    assert res.mass_flow_kg_s * res.enthalpy_rise_J_kg == pytest.approx(q_sum, rel=1e-12)
    assert res.energy_balance_relative_residual < 1e-12
    assert res.outlet_temperature_K > res.inlet_temperature_K
    assert not res.freezing_risk
    assert not res.boiling_risk
    for c in res.cells:
        assert c.nusselt_correlation_id == L1_ID
        assert c.peclet is not None and 30.0 <= c.peclet <= 5000.0
        assert c.T_clad_outer_K > c.T_bulk_K
        assert c.T_clad_inner_K > c.T_clad_outer_K
        assert c.T_clad_outer_K == pytest.approx(
            c.T_bulk_K + c.heat_flux_W_m2 / c.heat_transfer_coefficient_W_m2K
        )
    if res.flags:
        # Property-range flags from M4-T04 may appear; they must be explicit.
        assert all(f.flag == "out_of_validity_range" for f in res.flags)
    else:
        assert res.usable_for_final_margins, res.margin_usability_reasons
    dp = res.pressure_drop
    assert dp is not None
    assert dp.dP_total_Pa == pytest.approx(dp.dP_fric_Pa + dp.dP_form_Pa + dp.dP_grav_Pa + dp.dP_acc_Pa)


def test_tube_channel_uses_skupinski() -> None:
    res = _solve_hex("Na", geometry="tube", mass_flow=0.40, power_W=6.0e3)
    assert res.geometry == "tube"
    for c in res.cells:
        if c.nusselt is not None:
            assert c.nusselt_correlation_id == L2_ID
            assert c.cross_check_nusselt is not None


def test_channel_freezing_flag_propagates() -> None:
    res = _solve_hex("Na", inlet_T=360.0, form_losses=None)
    assert res.freezing_risk
    assert not res.usable_for_final_margins
    assert any(f.flag == "freezing_risk" for f in res.limit_flags)


def test_channel_boiling_flag_when_clad_exceeds_sodium_boiling() -> None:
    # High heat flux and low flow drive T_co above the cited Na boiling point 1154.7 K.
    res = _solve_hex("Na", mass_flow=0.02, power_W=8.0e4, form_losses=None)
    assert res.boiling_risk
    assert not res.usable_for_final_margins
    assert any(f.flag == "boiling_risk" for f in res.limit_flags)


def test_channel_out_of_peclet_range_flagged() -> None:
    res = _solve_hex("Na", mass_flow=0.005, power_W=1.0e3, form_losses=None)
    assert any(f.variable == "Pe" for f in res.flags)
    assert not res.usable_for_final_margins
    # Value is still the Mikityuk expression at the computed Pe; nothing is clamped.
    cell = next(c for c in res.cells if c.peclet is not None)
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=8)
    geo_pd = None
    from physics.thermal_hydraulics.forced_convection import channel_geometry_from_mesh

    geo_pd = channel_geometry_from_mesh(mesh, mesh.columns[0].channel_id)["pitch_over_diameter"]
    assert cell.nusselt == pytest.approx(mikityuk_bundle_nusselt(cell.peclet, geo_pd), rel=1e-9)


def test_channel_p_over_d_outside_mikityuk_flagged() -> None:
    # Tight pitch: P/D near 1.05, below Mikityuk 1.1.
    _, _, r_clad, _, _ = _ap1000_dims()
    pitch_cm = 2.0 * r_clad * 1.05
    res = _solve_hex("Na", pitch_cm=pitch_cm, form_losses=None)
    assert any(f.variable == "P_over_D" for f in res.flags)
    assert not res.usable_for_final_margins


def test_missing_form_losses_skips_pressure_drop_without_defaulting() -> None:
    res = _solve_hex("Na", form_losses=None)
    assert res.pressure_drop is None
    assert any("form_loss_coefficients not supplied" in n for n in res.notes)


def test_pipe_friction_requires_relative_roughness() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=4)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 4.0e3 for c in mesh.columns})
    with pytest.raises(MissingTHInputError):
        solve_channel_liquid_metal(
            mesh,
            pf,
            cid,
            coolant_id="Na",
            mass_flow_kg_s=0.25,
            inlet_temperature_K=673.15,
            inlet_pressure_Pa=0.2e6,
            geometry="tube",
            friction_geometry="pipe",
            form_losses=LOSSES,
            **CLAD_KW,
        )


def test_wire_wrapped_channel_pressure_drop() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=6)
    cid = mesh.columns[0].channel_id
    col = mesh.column_by_id()[cid]
    d_rod = col.heated_perimeter_m / math.pi
    pitch = float(col.extra.get("lattice_pitch_cm", col.extra.get("pin_pitch_cm"))) / 100.0
    wire = {
        "rod_diameter_m": d_rod,
        "rod_pitch_m": max(pitch, d_rod + 0.001),
        "wire_diameter_m": 0.001,
        "wire_lead_length_m": 0.20,
        "duct_to_rod_gap_m": 0.001,
        "n_rods": 19,
    }
    pf = _power_field(mesh, {c.channel_id: 6.0e3 for c in mesh.columns})
    res = solve_channel_liquid_metal(
        mesh,
        pf,
        cid,
        coolant_id="Na",
        mass_flow_kg_s=0.25,
        inlet_temperature_K=673.15,
        inlet_pressure_Pa=0.2e6,
        friction_geometry="wire_wrapped_bundle",
        wire_wrap=wire,
        form_losses=LOSSES,
        **CLAD_KW,
    )
    assert res.friction_geometry == "wire_wrapped_bundle"
    assert res.pressure_drop is not None
    assert res.pressure_drop.dP_fric_Pa > 0.0


def test_wire_wrap_missing_inputs_raise() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=4)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 4.0e3 for c in mesh.columns})
    with pytest.raises(MissingTHInputError):
        solve_channel_liquid_metal(
            mesh,
            pf,
            cid,
            coolant_id="Na",
            mass_flow_kg_s=0.25,
            inlet_temperature_K=673.15,
            inlet_pressure_Pa=0.2e6,
            friction_geometry="wire_wrapped_bundle",
            form_losses=LOSSES,
            **CLAD_KW,
        )


def test_power_mapping_unusable_propagates() -> None:
    res = _solve_hex("Na", usable_power=False, form_losses=None)
    assert not res.usable_for_final_margins
    assert any("power mapping not usable" in r for r in res.margin_usability_reasons)


def test_sodium_properties_used_from_m4_t04() -> None:
    state = evaluate_coolant_state("Na", 673.15, 0.2e6)
    assert state.Pr is not None and state.Pr < 0.1
    res = _solve_hex("Na", form_losses=None)
    cell = res.cells[0]
    assert cell.prandtl == pytest.approx(state.Pr, rel=0.05)
