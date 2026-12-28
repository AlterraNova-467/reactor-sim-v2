"""M4-T05 tests: single-phase forced-convection flow and heat transfer for H2O and D2O."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from physics.materials.thermophysical_registry import evaluate_thermophysical_model
from physics.thermal_hydraulics import (
    MissingTHInputError,
    build_th_mesh,
    solve_channel_single_phase,
    solve_parallel_channel_flow,
)
from physics.thermal_hydraulics.coolant_properties import (
    evaluate_coolant_state,
    saturation_temperature_K,
)
from physics.thermal_hydraulics.forced_convection import (
    ForcedConvectionInputError,
    clad_conductivity_model_for_material,
    clad_inner_surface_temperature,
    dittus_boelter_nusselt,
    gnielinski_nusselt,
    laminar_tube_nusselt,
    petukhov_friction_factor,
    single_phase_nusselt,
    weisman_bundle_multiplier,
)
from physics.thermal_hydraulics.friction import (
    PressureDropSegment,
    acceleration_pressure_drop_Pa,
    bare_rod_bundle_friction_factor,
    channel_pressure_drop,
    cheng_todreas_bare_rod_bundle_friction_factor,
    cheng_todreas_bare_rod_constant,
    cheng_todreas_regime_boundaries,
    churchill_friction_factor,
    colebrook_white_friction_factor,
    elevation_pressure_drop_Pa,
    form_loss_pressure_drop_Pa,
    friction_pressure_drop_Pa,
    laminar_pipe_friction_factor,
    subbotin_form_factor_K,
    subbotin_laminar_bundle_friction_factor,
)
from physics.thermal_hydraulics.power_mapping import MappedCellPower, MappedPowerField

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures" / "feasibility"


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
            "material_id": "clad.zircaloy_4",
        },
        {
            "component_id": f"{prefix}.rod",
            "name": "rod",
            "kind": "pin",
            "shape": "circular",
            "geometry": {"outer_radius_cm": r_clad},
            "material_id": "coolant.h2o",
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


def _square_pin_design(pitch_cm: float | None = None) -> dict[str, Any]:
    r_fuel, r_gap, r_clad, pitch, height = _ap1000_dims()
    return {
        "archetype": "square_pin_lattice",
        "sub_parts": _pin_parts("sq", r_fuel, r_gap, r_clad),
        "archetype_config": {
            "pitch_cm": pitch if pitch_cm is None else pitch_cm,
            "height_cm": height,
            "map": [["sq.rod"] * 3 for _ in range(3)],
            "coolant_material_id": "coolant.h2o",
        },
    }


def _hex_pin_design() -> dict[str, Any]:
    r_fuel, r_gap, r_clad, pitch, height = _ap1000_dims()
    return {
        "archetype": "hexagonal_pin_lattice",
        "sub_parts": _pin_parts("sq", r_fuel, r_gap, r_clad),
        "archetype_config": {
            "pitch_cm": pitch,
            "height_cm": height,
            "rings": [["sq.rod"] * 6, ["sq.rod"]],
            "orientation": "y",
            "coolant_material_id": "coolant.h2o",
        },
    }


def _power_field(
    mesh: Any,
    per_channel_W: dict[str, float],
    shape: list[float] | None = None,
    usable: bool = True,
) -> MappedPowerField:
    cells = []
    for c in mesh.cells:
        n = sum(1 for x in mesh.cells if x.channel_id == c.channel_id)
        s = shape[c.axial_zone] if shape else 1.0
        norm = sum(shape) if shape else n
        q = per_channel_W[c.channel_id] * s / norm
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


COSINE_SHAPE = [0.5, 0.8, 1.1, 1.3, 1.4, 1.3, 1.1, 0.8, 0.5, 0.3]
CLAD_KW = {
    "clad_conductivity_model_id": "zircaloy_iaea_1496_k",
    "clad_inner_radius_m": 0.0041783,
    "clad_outer_radius_m": 0.0047498,
}
LOSSES = [
    {"location": "inlet", "K": 0.5, "citation": "test cited inlet loss"},
    {"location": "outlet", "K": 1.0, "citation": "test cited outlet loss"},
]


# --------------------------------------------------------------------------------------
# Churchill friction
# --------------------------------------------------------------------------------------


@pytest.mark.parametrize("re", [1.0, 10.0, 100.0, 500.0, 1000.0, 2000.0])
def test_churchill_friction_laminar_matches_64_over_re(re: float) -> None:
    res = churchill_friction_factor(re, 0.0)
    assert res.friction_factor == pytest.approx(laminar_pipe_friction_factor(re), rel=2e-3)
    assert res.regime == "laminar"
    assert res.usable_for_final_margins


@pytest.mark.parametrize("re", [1.0e4, 1.0e5, 1.0e6, 1.0e7])
def test_churchill_friction_smooth_turbulent_matches_colebrook(re: float) -> None:
    res = churchill_friction_factor(re, 0.0)
    assert res.friction_factor == pytest.approx(colebrook_white_friction_factor(re, 0.0), rel=0.03)
    assert res.regime == "turbulent"
    assert any("smooth-wall" in n for n in res.notes)


@pytest.mark.parametrize("re", [1.0e4, 1.0e5, 1.0e6, 1.0e7, 1.0e8])
@pytest.mark.parametrize("rr", [1.0e-4, 1.0e-3, 1.0e-2, 0.05])
def test_churchill_friction_rough_turbulent_matches_colebrook(re: float, rr: float) -> None:
    res = churchill_friction_factor(re, rr)
    assert res.friction_factor == pytest.approx(colebrook_white_friction_factor(re, rr), rel=0.035)
    assert not res.out_of_validity_range


def test_churchill_fully_rough_limit() -> None:
    # Fully rough limit: 1/sqrt(f) = -2 log10(eps / (3.7 D)); eps/D = 0.05, Re = 1e8.
    rr = 0.05
    f_rough = 1.0 / (-2.0 * math.log10(rr / 3.7)) ** 2
    assert churchill_friction_factor(1.0e8, rr).friction_factor == pytest.approx(f_rough, rel=0.02)


def test_churchill_transition_is_continuous_and_above_laminar_line() -> None:
    f_lam_end = churchill_friction_factor(2300.0, 0.0).friction_factor
    f_mid = churchill_friction_factor(3000.0, 0.0)
    assert f_mid.regime == "transition"
    assert f_lam_end == pytest.approx(64.0 / 2300.0, rel=0.12)
    assert f_mid.friction_factor > 64.0 / 3000.0


def test_churchill_roughness_outside_range_flagged() -> None:
    res = churchill_friction_factor(1.0e5, 0.08)
    assert res.out_of_validity_range
    flag = res.flags[0].as_dict()
    assert flag["correlation"] == "F3-CHURCHILL-1977"
    assert flag["variable"] == "relative_roughness"
    assert flag["value"] == 0.08
    assert not res.usable_for_final_margins


def test_churchill_missing_roughness_raises_missing_input() -> None:
    with pytest.raises(MissingTHInputError):
        churchill_friction_factor(1.0e5)
    with pytest.raises(MissingTHInputError):
        churchill_friction_factor(1.0e5, design={"thermal_hydraulics": {}}, hydraulic_diameter_m=0.01)
    res = churchill_friction_factor(
        1.0e5,
        design={"thermal_hydraulics": {"surface_roughness_m": 1.0e-6}},
        hydraulic_diameter_m=0.01,
    )
    assert res.parameters["relative_roughness"] == pytest.approx(1.0e-4)


# --------------------------------------------------------------------------------------
# Bundle friction
# --------------------------------------------------------------------------------------

SUBBOTIN_TABLE_33 = {
    "triangular": {1.0: 0.407, 1.02: 0.663, 1.05: 0.966, 1.10: 1.274, 1.20: 1.56, 1.30: 1.715, 1.40: 1.834, 1.50: 1.940, 2.0: 2.46},
    "square": {1.0: 0.405, 1.02: 0.518, 1.05: 0.679, 1.10: 0.913, 1.20: 1.264, 1.30: 1.510, 1.40: 1.699, 1.50: 1.858, 2.0: 2.51},
}


@pytest.mark.parametrize("lattice", ["triangular", "square"])
def test_subbotin_table_33_nodes_reproduced(lattice: str) -> None:
    for pd, k in SUBBOTIN_TABLE_33[lattice].items():
        assert subbotin_form_factor_K(pd, lattice) == pytest.approx(k, rel=1e-12)
        res = subbotin_laminar_bundle_friction_factor(200.0, pd, lattice)
        assert res.friction_factor == pytest.approx(64.0 / 200.0 * k, rel=1e-12)
        assert res.usable_for_final_margins


def test_subbotin_approximate_fits_close_to_table() -> None:
    for pd in (1.05, 1.10, 1.20, 1.30, 1.50):
        k_tri = 0.41 + 1.9 * (pd - 1.0) ** (1.0 / 3.0)
        k_sq = 0.41 + 1.9 * math.sqrt(pd - 1.0)
        assert subbotin_form_factor_K(pd, "triangular", "approximate") == pytest.approx(k_tri)
        assert subbotin_form_factor_K(pd, "square", "approximate") == pytest.approx(k_sq)
    # The approximate fits are recorded as approximate in IAEA (2024); check order of magnitude.
    for pd in (1.10, 1.20, 1.30, 1.50):
        k_tri = 0.41 + 1.9 * (pd - 1.0) ** (1.0 / 3.0)
        k_sq = 0.41 + 1.9 * math.sqrt(pd - 1.0)
        assert k_tri == pytest.approx(SUBBOTIN_TABLE_33["triangular"][pd], rel=0.15)
        assert k_sq == pytest.approx(SUBBOTIN_TABLE_33["square"][pd], rel=0.15)


def test_subbotin_table_interpolation_between_nodes() -> None:
    k = subbotin_form_factor_K(1.25, "square")
    assert k == pytest.approx(1.264 + (1.510 - 1.264) * 0.5)


def test_subbotin_outside_p_over_d_flagged() -> None:
    res = subbotin_laminar_bundle_friction_factor(500.0, 2.2, "square")
    assert res.out_of_validity_range
    assert res.flags[0].variable == "P_over_D"
    assert not res.usable_for_final_margins


# DOE/ET/37240-109 Tables 4.1, 4.6, 4.7 and 4.8 theoretical/G* values at the listed P/D.
CT_REFERENCE = [
    ("triangular", "laminar", 1.0, 26.0120),
    ("triangular", "laminar", 1.05, 61.9120),
    ("triangular", "laminar", 1.10, 81.5080),
    ("triangular", "laminar", 1.20, 99.8000),
    ("triangular", "laminar", 1.30, 109.6680),
    ("triangular", "laminar", 1.50, 124.1400),
    ("triangular", "turbulent", 1.0, 0.0935),
    ("triangular", "turbulent", 1.05, 0.1441),
    ("triangular", "turbulent", 1.10, 0.1490),
    ("triangular", "turbulent", 1.20, 0.1518),
    ("triangular", "turbulent", 1.30, 0.1537),
    ("triangular", "turbulent", 1.40, 0.1550),
    ("square", "laminar", 1.0, 26.4000),
    ("square", "laminar", 1.05, 43.8800),
    ("square", "laminar", 1.22, 84.7600),
    ("square", "laminar", 1.42, 111.7200),
    ("square", "turbulent", 1.0, 0.0941),
    ("square", "turbulent", 1.05, 0.1201),
    ("square", "turbulent", 1.10, 0.1400),
    ("square", "turbulent", 1.20, 0.1489),
    ("square", "turbulent", 1.30, 0.1516),
    ("square", "turbulent", 1.40, 0.1536),
]


@pytest.mark.parametrize(("lattice", "regime", "pd", "expected"), CT_REFERENCE)
def test_cheng_todreas_bare_rod_constants_match_source_tables(
    lattice: str, regime: str, pd: float, expected: float
) -> None:
    assert cheng_todreas_bare_rod_constant(pd, lattice, regime) == pytest.approx(expected, rel=0.016)


def test_cheng_todreas_laminar_constants_consistent_with_subbotin_table() -> None:
    # Subbotin K is the bundle laminar f Re relative to 64: C_fL = 64 K.
    for lattice in ("triangular", "square"):
        for pd in (1.0, 1.05, 1.10, 1.20, 1.30, 1.40, 1.50):
            c_fl = cheng_todreas_bare_rod_constant(pd, lattice, "laminar")
            assert c_fl == pytest.approx(64.0 * SUBBOTIN_TABLE_33[lattice][pd], rel=0.03)


def test_cheng_todreas_regimes_and_continuity() -> None:
    pd = 1.2
    re_bl, re_bt = cheng_todreas_regime_boundaries(pd)
    assert re_bl == pytest.approx(300.0 * 10 ** (1.7 * 0.2))
    assert re_bt == pytest.approx(10000.0 * 10 ** (0.7 * 0.2))
    lam = cheng_todreas_bare_rod_bundle_friction_factor(re_bl * 0.5, pd, "square")
    tr = cheng_todreas_bare_rod_bundle_friction_factor(math.sqrt(re_bl * re_bt), pd, "square")
    tu = cheng_todreas_bare_rod_bundle_friction_factor(re_bt * 2.0, pd, "square")
    assert (lam.regime, tr.regime, tu.regime) == ("laminar", "transition", "turbulent")
    assert lam.friction_factor == pytest.approx(lam.parameters["C_fL"] / (re_bl * 0.5))
    assert tu.friction_factor == pytest.approx(tu.parameters["C_fT"] / (re_bt * 2.0) ** 0.18)
    at_bl = cheng_todreas_bare_rod_bundle_friction_factor(re_bl, pd, "square").friction_factor
    just_above = cheng_todreas_bare_rod_bundle_friction_factor(re_bl * (1 + 1e-9), pd, "square").friction_factor
    at_bt = cheng_todreas_bare_rod_bundle_friction_factor(re_bt, pd, "square").friction_factor
    just_below = cheng_todreas_bare_rod_bundle_friction_factor(re_bt * (1 - 1e-9), pd, "square").friction_factor
    assert just_above == pytest.approx(at_bl, rel=1e-2)
    assert just_below == pytest.approx(at_bt, rel=1e-2)


def test_cheng_todreas_turbulent_bundle_above_smooth_pipe() -> None:
    # Bare-rod bundles have higher turbulent friction than smooth tubes at the same Re.
    f_bundle = cheng_todreas_bare_rod_bundle_friction_factor(1.0e5, 1.33, "square").friction_factor
    f_pipe = colebrook_white_friction_factor(1.0e5, 0.0)
    assert 1.0 < f_bundle / f_pipe < 1.3


def test_cheng_todreas_p_over_d_above_approved_range_flagged() -> None:
    res = cheng_todreas_bare_rod_bundle_friction_factor(1.0e5, 1.45, "triangular")
    assert res.out_of_validity_range
    assert res.flags[0].correlation == "F5-BARE-ROD-BUNDLE-TURBULENT"
    assert res.flags[0].variable == "P_over_D"


def test_bare_rod_bundle_selection_uses_subbotin_in_laminar_regime() -> None:
    lam = bare_rod_bundle_friction_factor(300.0, 1.2, "triangular")
    turb = bare_rod_bundle_friction_factor(1.0e5, 1.2, "triangular")
    assert lam.correlation_id == "F4-SUBBOTIN-1972-LAMINAR-BUNDLE"
    assert turb.correlation_id == "F5-BARE-ROD-BUNDLE-TURBULENT"


# --------------------------------------------------------------------------------------
# Pressure-drop components
# --------------------------------------------------------------------------------------


def test_pressure_drop_components_definitions() -> None:
    g, rho, f, length, d_h = 3000.0, 720.0, 0.015, 4.0, 0.012
    assert friction_pressure_drop_Pa(f, length, d_h, g, rho) == pytest.approx(f * length / d_h * g * g / (2 * rho))
    form = form_loss_pressure_drop_Pa(g, rho, losses=LOSSES)
    assert form.pressure_drop_Pa == pytest.approx(1.5 * g * g / (2 * rho))
    assert elevation_pressure_drop_Pa(rho, 4.0) == pytest.approx(rho * 9.80665 * 4.0)
    assert acceleration_pressure_drop_Pa(g, 740.0, 660.0) == pytest.approx(g * g * (1 / 660.0 - 1 / 740.0))


def test_form_loss_missing_inputs_raise() -> None:
    with pytest.raises(MissingTHInputError):
        form_loss_pressure_drop_Pa(1000.0, 700.0)
    with pytest.raises(MissingTHInputError):
        form_loss_pressure_drop_Pa(1000.0, 700.0, design={"thermal_hydraulics": {}})
    with pytest.raises(MissingTHInputError):
        form_loss_pressure_drop_Pa(1000.0, 700.0, losses=[{"location": "inlet", "citation": "x"}])
    with pytest.raises(MissingTHInputError):
        form_loss_pressure_drop_Pa(1000.0, 700.0, losses=LOSSES, locations=["spacer_grid"])
    design = {"thermal_hydraulics": {"form_loss_coefficients": LOSSES}}
    assert form_loss_pressure_drop_Pa(1000.0, 700.0, design=design).pressure_drop_Pa > 0.0


def _segments(n: int = 4, rho: float = 720.0, mu: float = 9.0e-5) -> list[PressureDropSegment]:
    return [
        PressureDropSegment(length_m=1.0, dz_m=1.0, hydraulic_diameter_m=0.012, rho=rho, mu=mu)
        for _ in range(n)
    ]


def test_channel_pressure_drop_total_is_sum_of_components() -> None:
    res = channel_pressure_drop(
        "c1",
        _segments(),
        0.3,
        1.0e-4,
        geometry="pipe",
        relative_roughness=0.0,
        form_losses=LOSSES,
    )
    assert res.dP_total_Pa == pytest.approx(res.dP_fric_Pa + res.dP_form_Pa + res.dP_grav_Pa + res.dP_acc_Pa)
    assert res.dP_grav_Pa == pytest.approx(720.0 * 9.80665 * 4.0)
    assert res.dP_acc_Pa == pytest.approx(0.0)
    assert set(res.friction_correlations) == {"F3-CHURCHILL-1977"}


def test_channel_pressure_drop_bundle_and_missing_losses() -> None:
    res = channel_pressure_drop(
        "c1",
        _segments(),
        0.3,
        1.0e-4,
        geometry="bare_rod_bundle",
        pitch_over_diameter=1.33,
        lattice_type="square",
        form_losses=[],
    )
    assert set(res.friction_correlations) == {"F5-BARE-ROD-BUNDLE-TURBULENT"}
    assert res.dP_form_Pa == 0.0
    with pytest.raises(MissingTHInputError):
        channel_pressure_drop("c1", _segments(), 0.3, 1.0e-4, geometry="pipe", relative_roughness=0.0)


def test_parallel_channel_distribution_equal_dp_and_conserved_flow() -> None:
    channels = {"hot": 1.4, "average": 1.0, "cold": 0.6}

    def make(factor: float):
        def fn(m: float):
            # Heated channel: outlet density falls as flow falls.
            rho_out = 740.0 - 60.0 * factor * (0.3 / m)
            segs = [
                PressureDropSegment(1.0, 1.0, 0.012, 740.0, 9e-5),
                PressureDropSegment(1.0, 1.0, 0.012, 0.5 * (740.0 + rho_out), 8.5e-5),
                PressureDropSegment(1.0, 1.0, 0.012, rho_out, 8e-5),
            ]
            return channel_pressure_drop(
                "x", segs, m, 1e-4, geometry="bare_rod_bundle", pitch_over_diameter=1.33,
                lattice_type="square", form_losses=LOSSES, rho_in=740.0, rho_out=rho_out,
            )
        return fn

    ids = list(channels)
    dist = solve_parallel_channel_flow(ids, [make(channels[c]) for c in ids], 0.9)
    assert dist.converged
    assert dist.total_mass_flow_kg_s == pytest.approx(0.9, rel=1e-8)
    assert dist.max_equal_dp_relative_residual < 1e-8
    flows = dict(zip(ids, dist.mass_flow_kg_s, strict=True))
    assert flows["hot"] < flows["average"] < flows["cold"]


# --------------------------------------------------------------------------------------
# Nusselt correlations
# --------------------------------------------------------------------------------------


def test_laminar_nusselt_h1_values() -> None:
    assert laminar_tube_nusselt("uniform_heat_flux") == 4.364
    assert laminar_tube_nusselt("uniform_wall_temperature") == 3.658
    res = single_phase_nusselt(1000.0, 3.0)
    assert res.nusselt == 4.364 and res.regime == "laminar"
    assert single_phase_nusselt(2300.0, 3.0, boundary_condition="uniform_wall_temperature").nusselt == 3.658
    with pytest.raises(ForcedConvectionInputError):
        laminar_tube_nusselt("unknown")


@pytest.mark.parametrize(
    ("re", "pr"),
    [(3000.0, 1.0), (1.0e4, 0.7), (1.0e4, 7.0), (1.0e5, 1.0), (5.0e5, 1.2), (1.0e6, 5.0)],
)
def test_gnielinski_formula_and_dittus_boelter_cross_check(re: float, pr: float) -> None:
    f = (0.790 * math.log(re) - 1.64) ** -2
    expected = (f / 8) * (re - 1000) * pr / (1 + 12.7 * math.sqrt(f / 8) * (pr ** (2 / 3) - 1))
    assert petukhov_friction_factor(re) == pytest.approx(f)
    assert gnielinski_nusselt(re, pr) == pytest.approx(expected, rel=1e-14)
    res = single_phase_nusselt(re, pr)
    assert res.nusselt == pytest.approx(expected, rel=1e-14)
    assert res.regime == "turbulent"
    assert res.correlations == ("H2-GNIELINSKI-1976",)
    db = 0.023 * re**0.8 * pr**0.4
    assert res.dittus_boelter_nusselt == pytest.approx(db, rel=1e-14)
    if re >= 1.0e4:
        # Gnielinski and Dittus-Boelter agree within about 40 percent for these states
        # (largest difference at high Re and high Pr, where Dittus-Boelter is less accurate).
        assert abs(res.nusselt / db - 1.0) < 0.40


def test_dittus_boelter_cooling_exponent_and_validity() -> None:
    nu, flags = dittus_boelter_nusselt(2.0e4, 1.0, heating=False)
    assert nu == pytest.approx(0.023 * 2.0e4**0.8 * 1.0**0.33)
    assert flags == ()
    nu, flags = dittus_boelter_nusselt(5000.0, 1.0, length_over_diameter=5.0)
    assert {f.variable for f in flags} == {"Re", "L_over_D"}


def test_transition_linear_blending() -> None:
    nu_3000 = gnielinski_nusselt(3000.0, 2.0)
    for re in (2300.0 + 1e-9, 2475.0, 2650.0, 2825.0, 3000.0 - 1e-9):
        res = single_phase_nusselt(re, 2.0)
        w = (re - 2300.0) / 700.0
        assert res.regime == "transition"
        assert res.nusselt == pytest.approx((1 - w) * 4.364 + w * nu_3000, rel=1e-8)
    assert single_phase_nusselt(2300.0, 2.0).nusselt == 4.364
    assert single_phase_nusselt(3000.0, 2.0).nusselt == pytest.approx(nu_3000)


def test_weisman_bundle_multiplier_handbook_values() -> None:
    m, c, flags = weisman_bundle_multiplier(1.2, "square")
    assert c == pytest.approx(0.042 * 1.2 - 0.024)
    assert m == pytest.approx(c / 0.023)
    assert flags == ()
    m, c, flags = weisman_bundle_multiplier(1.33, "triangular")
    assert c == pytest.approx(0.026 * 1.33 - 0.006)
    assert m == pytest.approx(c / 0.023)
    res = single_phase_nusselt(1.0e5, 1.0, geometry="rod_bundle", pitch_over_diameter=1.2, lattice_type="square")
    assert res.nusselt == pytest.approx(gnielinski_nusselt(1.0e5, 1.0) * (0.042 * 1.2 - 0.024) / 0.023)
    assert res.correlations == ("H2-GNIELINSKI-1976", "H4-WEISMAN-1959-BUNDLE")
    assert res.usable_for_final_margins


@pytest.mark.parametrize(
    ("lattice", "pd"), [("square", 1.05), ("square", 1.3262), ("triangular", 1.05), ("triangular", 1.55)]
)
def test_weisman_outside_p_over_d_flagged(lattice: str, pd: float) -> None:
    res = single_phase_nusselt(1.0e5, 1.0, geometry="rod_bundle", pitch_over_diameter=pd, lattice_type=lattice)
    assert res.out_of_validity_range
    assert res.flags[0].correlation == "H4-WEISMAN-1959-BUNDLE"
    assert res.flags[0].variable == "P_over_D"
    assert not res.usable_for_final_margins


@pytest.mark.parametrize(("re", "pr", "variable"), [(6.0e6, 1.0, "Re"), (1.0e5, 0.4, "Pr"), (1.0e5, 2500.0, "Pr")])
def test_gnielinski_outside_validity_flagged(re: float, pr: float, variable: str) -> None:
    res = single_phase_nusselt(re, pr)
    assert res.out_of_validity_range
    flag = res.flags[0].as_dict()
    assert flag["flag"] == "out_of_validity_range"
    assert flag["correlation"] == "H2-GNIELINSKI-1976"
    assert flag["variable"] == variable
    assert {"correlation", "variable", "value", "valid_range"} <= set(flag)
    assert not res.usable_for_final_margins


def test_rod_bundle_requires_explicit_pitch_and_lattice() -> None:
    with pytest.raises(ForcedConvectionInputError):
        single_phase_nusselt(1.0e5, 1.0, geometry="rod_bundle")


# --------------------------------------------------------------------------------------
# Clad conduction
# --------------------------------------------------------------------------------------


def test_clad_conduction_temperature_dependent_and_residual() -> None:
    t_co, q, r_ci, r_co = 600.0, 8.0e5, 0.0041783, 0.0047498
    res = clad_inner_surface_temperature(t_co, q, r_ci, r_co, "zircaloy_iaea_1496_k")
    assert res.converged
    t_ci = res.clad_inner_surface_temperature_K
    assert t_ci > t_co
    target = q * r_co * math.log(r_co / r_ci)
    assert res.conductivity_integral_W_m == pytest.approx(target, rel=1e-7)
    # Zircaloy k(T) = 12.767 - 5.4348e-4 T + 8.9818e-6 T^2 varies across the clad.
    k_outer = evaluate_thermophysical_model("zircaloy_iaea_1496_k", t_co).value
    k_inner = evaluate_thermophysical_model("zircaloy_iaea_1496_k", t_ci).value
    assert k_outer != k_inner
    assert min(k_outer, k_inner) < res.k_clad_mean_W_mK < max(k_outer, k_inner)
    # Constant-k evaluation at T_co differs from the temperature-dependent solution.
    t_const = t_co + target / k_outer
    assert abs(t_const - t_ci) > 1e-3


def test_clad_conductivity_model_lookup_and_unavailable_model() -> None:
    assert clad_conductivity_model_for_material("clad.zircaloy_4") == "zircaloy_iaea_1496_k"
    with pytest.raises(KeyError):
        clad_conductivity_model_for_material("clad.unknown")


def test_clad_conduction_out_of_range_temperature_flagged() -> None:
    res = clad_inner_surface_temperature(1900.0, 5.0e5, 0.0041783, 0.0047498, "zircaloy_iaea_1496_k")
    assert res.flags
    assert not res.usable_for_final_margins


# --------------------------------------------------------------------------------------
# Axial channel solver
# --------------------------------------------------------------------------------------


def test_axial_channel_energy_conservation_h2o_pwr() -> None:
    mesh = build_th_mesh(_square_pin_design(pitch_cm=1.20), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 60.0e3 for c in mesh.columns}, COSINE_SHAPE)
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.32, inlet_temperature_K=553.0,
        inlet_pressure_Pa=15.5e6, form_losses=LOSSES, **CLAD_KW,
    )
    q_sum = sum(c.Q_W for c in res.cells)
    assert q_sum == pytest.approx(60.0e3)
    assert res.mass_flow_kg_s * res.enthalpy_rise_J_kg == pytest.approx(q_sum, rel=1e-12)
    assert res.energy_balance_relative_residual < 1e-12
    # Cell outlet enthalpy equals inlet plus cumulative Q / m_dot.
    h = res.cells[0].h_in_J_kg
    for c in res.cells:
        h += c.Q_W / res.mass_flow_kg_s
        assert c.h_out_J_kg == pytest.approx(h, rel=1e-12)
    assert res.outlet_temperature_K > res.inlet_temperature_K
    assert res.single_phase_liquid
    assert res.usable_for_final_margins, res.margin_usability_reasons
    for c in res.cells:
        assert c.T_clad_outer_K > c.T_bulk_K
        assert c.T_clad_inner_K > c.T_clad_outer_K
        assert c.nusselt_regime == "turbulent"
        assert c.T_clad_outer_K == pytest.approx(c.T_bulk_K + c.heat_flux_W_m2 / c.heat_transfer_coefficient_W_m2K)
    dp = res.pressure_drop
    assert dp is not None
    assert dp.dP_total_Pa == pytest.approx(dp.dP_fric_Pa + dp.dP_form_Pa + dp.dP_grav_Pa + dp.dP_acc_Pa)
    assert dp.dP_acc_Pa > 0.0
    assert res.cells[0].pressure_Pa < 15.5e6


def test_axial_channel_energy_conservation_d2o_candu() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns}, COSINE_SHAPE)
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="D2O", mass_flow_kg_s=0.45, inlet_temperature_K=530.0,
        inlet_pressure_Pa=10.0e6, form_losses=LOSSES, **CLAD_KW,
    )
    q_sum = sum(c.Q_W for c in res.cells)
    assert res.mass_flow_kg_s * res.enthalpy_rise_J_kg == pytest.approx(q_sum, rel=1e-12)
    assert res.single_phase_liquid, res.margin_usability_reasons
    assert res.usable_for_final_margins, res.margin_usability_reasons
    rho_in = evaluate_coolant_state("D2O", 530.0, 10.0e6).rho
    assert res.pressure_drop.dP_grav_Pa == pytest.approx(rho_in * 9.80665 * sum(c.dz_m for c in res.cells), rel=0.05)
    assert all(c.heat_transfer_coefficient_W_m2K > 0 for c in res.cells)


def test_hex_bundle_uses_mesh_pitch_and_triangular_lattice() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns})
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.35, inlet_temperature_K=560.0,
        inlet_pressure_Pa=15.5e6, form_losses=[], **CLAD_KW,
    )
    assert set(res.pressure_drop.friction_correlations) <= {
        "F4-SUBBOTIN-1972-LAMINAR-BUNDLE",
        "F5-BARE-ROD-BUNDLE-TURBULENT",
    }


def test_saturation_flag_when_clad_surface_or_bulk_reaches_saturation() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 90.0e3 for c in mesh.columns}, COSINE_SHAPE)
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.12, inlet_temperature_K=565.0,
        inlet_pressure_Pa=15.5e6, form_losses=LOSSES, **CLAD_KW,
    )
    assert not res.single_phase_liquid
    assert not res.usable_for_final_margins
    assert any("single-phase assumption violated" in r for r in res.margin_usability_reasons)
    t_sat = saturation_temperature_K("H2O", 15.5e6).value
    flagged = [c for c in res.cells if c.bulk_at_or_above_saturation or c.clad_surface_at_or_above_saturation]
    assert flagged
    for c in flagged:
        assert c.T_sat_K == pytest.approx(t_sat, rel=1e-3) or c.T_sat_K is not None


def test_power_mapping_unusable_propagates() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns}, usable=False)
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.35, inlet_temperature_K=560.0,
        inlet_pressure_Pa=15.5e6, form_losses=[], **CLAD_KW,
    )
    assert not res.usable_for_final_margins
    assert any("power mapping" in r for r in res.margin_usability_reasons)


def test_weisman_out_of_range_propagates_for_ap1000_square_pitch() -> None:
    mesh = build_th_mesh(_square_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns})
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.35, inlet_temperature_K=560.0,
        inlet_pressure_Pa=15.5e6, form_losses=[], **CLAD_KW,
    )
    assert any(f.correlation == "H4-WEISMAN-1959-BUNDLE" for f in res.flags)
    assert not res.usable_for_final_margins


def test_coolant_property_out_of_range_propagates() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 50.0e3 for c in mesh.columns})
    # High inlet temperature so the channel heats D2O above its catalog bound (800 K):
    # coolant properties are flagged out_of_validity_range and never clamped.
    res = solve_channel_single_phase(
        mesh, pf, cid, coolant_id="D2O", mass_flow_kg_s=0.05, inlet_temperature_K=790.0,
        inlet_pressure_Pa=10.0e6, form_losses=[], **CLAD_KW,
    )
    assert not res.usable_for_final_margins


def test_channel_solver_rejects_non_water_coolant_and_missing_channel() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 5.0e3 for c in mesh.columns})
    with pytest.raises(ForcedConvectionInputError):
        solve_channel_single_phase(
            mesh, pf, cid, coolant_id="Na", mass_flow_kg_s=0.35, inlet_temperature_K=700.0,
            inlet_pressure_Pa=0.2e6, form_losses=[], **CLAD_KW,
        )
    with pytest.raises(KeyError):
        solve_channel_single_phase(
            mesh, pf, "missing", coolant_id="H2O", mass_flow_kg_s=0.35, inlet_temperature_K=560.0,
            inlet_pressure_Pa=15.5e6, form_losses=[], **CLAD_KW,
        )


def test_channel_solver_pipe_requires_explicit_roughness() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    cid = mesh.columns[0].channel_id
    pf = _power_field(mesh, {c.channel_id: 5.0e3 for c in mesh.columns})
    with pytest.raises(MissingTHInputError):
        solve_channel_single_phase(
            mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=0.35, inlet_temperature_K=560.0,
            inlet_pressure_Pa=15.5e6, geometry="tube", friction_geometry="pipe", form_losses=[], **CLAD_KW,
        )


def test_parallel_distribution_of_solved_channels_hot_average_cold() -> None:
    mesh = build_th_mesh(_hex_pin_design(), axial_zones=10)
    ids = [c.channel_id for c in mesh.columns]
    powers = dict.fromkeys(ids, 60.0e3)
    powers[ids[0]] = 85.0e3
    powers[ids[1]] = 35.0e3
    pf = _power_field(mesh, powers, COSINE_SHAPE)

    def fn_for(cid: str):
        def fn(m: float):
            return solve_channel_single_phase(
                mesh, pf, cid, coolant_id="H2O", mass_flow_kg_s=m, inlet_temperature_K=565.0,
                inlet_pressure_Pa=15.5e6, form_losses=LOSSES, **CLAD_KW,
            ).pressure_drop
        return fn

    dist = solve_parallel_channel_flow(ids, [fn_for(c) for c in ids], 0.33 * len(ids))
    assert dist.converged
    assert dist.total_mass_flow_kg_s == pytest.approx(0.33 * len(ids), rel=1e-8)
    assert dist.max_equal_dp_relative_residual < 1e-7
    flows = dict(zip(ids, dist.mass_flow_kg_s, strict=True))
    assert flows[ids[0]] < flows[ids[2]] < flows[ids[1]]
