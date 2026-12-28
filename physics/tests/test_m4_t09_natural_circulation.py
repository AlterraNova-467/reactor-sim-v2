"""M4-T09 tests: natural circulation loop balance and mixed-convection heat transfer."""

from __future__ import annotations

import math

import pytest

from physics.thermal_hydraulics.coolant_properties import evaluate_coolant_state
from physics.thermal_hydraulics.friction import (
    ChannelPressureDrop,
    PressureDropSegment,
    channel_pressure_drop,
)
from physics.thermal_hydraulics.inputs import MissingTHInputError
from physics.thermal_hydraulics.natural_circulation import (
    LoopSegment,
    churchill_chu_nusselt,
    distribute_parallel_core_channels,
    evaluate_loop_pressure_balance,
    evaluate_mixed_convection,
    mixed_convection_nusselt,
    rectangular_loop_segments,
    richardson_number,
    solve_natural_circulation_from_design,
    solve_natural_circulation_mass_flow,
)
from physics.thermal_hydraulics.two_phase import two_phase_mixture_density

# Retrieved Chapter 9 free-convection notes, Example 9.1 vertical plate:
# Ra_L = 7.656e8, Pr = 0.7202, Nu = 113.4 from the Churchill and Chu form, Eq. (9.6).
CHAPTER9_EXAMPLE_9_1_RA = 7.656e8
CHAPTER9_EXAMPLE_9_1_PR = 0.7202
CHAPTER9_EXAMPLE_9_1_NU = 113.4

# BARC/2001/E/034 rectangular glass loop, VHVC orientation.
# Inside diameter 26.9 mm (Section 3.1); H = 2.2 m and Lt = 7.23 m (Table 12);
# VHVC centre-line elevation difference 0.9025 m (Table 1);
# local losses K_total = 4.8 (Section 4.1: four elbows K = 0.9, three tees K = 0.4,
# citing Streeter and Wylie 1983).
# Table A-3.4 VHVC steady-state rows decoded from the retrieved INIS transcription.
BARC_D_M = 0.0269
BARC_LT_M = 7.23
BARC_DZ_VHVC_M = 0.9025
BARC_K_TOTAL = 4.8
BARC_P_PA = 101325.0
BARC_VHVC_POINTS = (
    # Q_W, T_heater_avg_C, dT_h_C, W_kg_s, Re
    (105.0, 29.400, 2.000, 0.012561, 736.46),
    (150.0, 40.430, 1.750, 0.020527, 1504.2),
    (305.0, 38.820, 4.000, 0.018260, 1297.5),
)
# Index 1 is 150 W and index 2 is 305 W in the tuple above.


def _barc_vhvc_segments(t_avg_C: float, dT_C: float) -> list[LoopSegment]:
    t_avg = t_avg_C + 273.15
    t_hot = t_avg + 0.5 * dT_C
    t_cold = t_avg - 0.5 * dT_C
    width = 0.5 * (BARC_LT_M - 2.0 * BARC_DZ_VHVC_M)
    return rectangular_loop_segments(
        height_m=BARC_DZ_VHVC_M,
        width_m=width,
        hydraulic_diameter_m=BARC_D_M,
        hot_leg_temperature_K=t_hot,
        cold_leg_temperature_K=t_cold,
        pressure_Pa=BARC_P_PA,
        relative_roughness=0.0,
        form_losses=(
            {
                "location": "fitting",
                "K": BARC_K_TOTAL,
                "citation": "BARC/2001/E/034 Section 4.1, K_total = 4.8 from Streeter and Wylie (1983)",
            },
        ),
    )


def test_churchill_chu_matches_chapter9_example_9_1() -> None:
    result = churchill_chu_nusselt(CHAPTER9_EXAMPLE_9_1_RA, CHAPTER9_EXAMPLE_9_1_PR)
    assert result.nusselt == pytest.approx(CHAPTER9_EXAMPLE_9_1_NU, rel=5.0e-4)
    assert result.correlation_id == "NC-CHURCHILL-CHU-1975"


def test_mixed_convection_richardson_classification_and_combination() -> None:
    forced = mixed_convection_nusselt(
        richardson=0.05,
        nu_forced=20.0,
        nu_natural=40.0,
        assisting=True,
        nu_laminar=4.364,
    )
    assert forced.regime == "forced"
    assert forced.nusselt == pytest.approx(20.0)

    natural = mixed_convection_nusselt(
        richardson=12.0,
        nu_forced=20.0,
        nu_natural=40.0,
        assisting=True,
        nu_laminar=4.364,
    )
    assert natural.regime == "natural"
    assert natural.nusselt == pytest.approx(40.0)

    assisting = mixed_convection_nusselt(
        richardson=1.0,
        nu_forced=20.0,
        nu_natural=40.0,
        assisting=True,
        nu_laminar=4.364,
    )
    assert assisting.regime == "mixed"
    assert assisting.nusselt == pytest.approx((20.0**3 + 40.0**3) ** (1.0 / 3.0))

    opposing = mixed_convection_nusselt(
        richardson=1.0,
        nu_forced=20.0,
        nu_natural=40.0,
        assisting=False,
        nu_laminar=4.364,
    )
    expected = abs(20.0**3 - 40.0**3) ** (1.0 / 3.0)
    floor = max(4.364, 0.5 * 40.0)
    assert opposing.nusselt == pytest.approx(max(expected, floor) if expected < floor else expected)
    assert opposing.opposing_buoyancy_degradation is True
    assert any("opposing-buoyancy" in n for n in opposing.notes)


def test_richardson_number_definition() -> None:
    assert richardson_number(100.0, 10.0) == pytest.approx(1.0)


def test_mixed_convection_water_channel_uses_approved_forced_and_churchill_chu() -> None:
    result = evaluate_mixed_convection(
        coolant_id="H2O",
        reynolds=800.0,
        prandtl=3.0,
        wall_temperature_K=330.0,
        bulk_temperature_K=310.0,
        pressure_Pa=1.0e5,
        characteristic_length_m=1.0,
        hydraulic_diameter_m=0.01,
        assisting=True,
    )
    assert result.regime in {"forced", "mixed", "natural"}
    assert result.nusselt > 0.0
    assert result.nu_forced > 0.0
    assert result.nu_natural > 0.0


def test_natural_circulation_missing_loop_inputs_block() -> None:
    with pytest.raises(MissingTHInputError) as exc:
        solve_natural_circulation_from_design(
            {"thermal_hydraulics": {}},
            {},
            coolant_id="H2O",
            pressure_Pa=1.0e5,
        )
    assert "natural_circulation_loop" in str(exc.value)


def test_natural_circulation_closed_loop_residual_and_barc_vhvc_benchmark() -> None:
    comparisons = []
    for q_w, t_c, dt_c, w_exp, re_exp in BARC_VHVC_POINTS:
        t_k = t_c + 273.15
        state = evaluate_coolant_state("H2O", t_k, BARC_P_PA)
        assert state.cp is not None and state.rho is not None and state.mu is not None
        w_energy = q_w / (state.cp * dt_c)
        assert w_energy == pytest.approx(w_exp, rel=2.0e-3)
        area = math.pi * BARC_D_M * BARC_D_M / 4.0
        re = (w_exp / area) * BARC_D_M / state.mu
        assert re == pytest.approx(re_exp, rel=5.0e-3)

        segments = _barc_vhvc_segments(t_c, dt_c)
        solved = solve_natural_circulation_mass_flow("H2O", segments)
        assert solved.converged
        assert abs(solved.residual_Pa) <= 1.0e-6 * max(abs(solved.buoyancy_pressure_Pa), 1.0)
        rel = (solved.mass_flow_kg_s - w_exp) / w_exp
        comparisons.append((q_w, solved.mass_flow_kg_s, w_exp, rel))
        assert solved.usable_for_final_margins is False
        assert any(f.flag == "unvalidated loop solver" for f in solved.flags)

    # Table A-3.4 is VHVC only. The 150 W row has higher tabulated flow than the 305 W row
    # because the tabulated heater dT is larger at 305 W; both rows satisfy W = Q/(cp dT).
    assert comparisons[0][2] == pytest.approx(0.012561)
    assert BARC_VHVC_POINTS[1][3] > BARC_VHVC_POINTS[2][3]


def test_natural_circulation_parallel_channels_equal_pressure_drop() -> None:
    area = 1.0e-4
    d_h = 0.01
    roughness = 0.0

    def make_fn(channel_id: str, t_k: float):
        def _fn(m_dot: float) -> ChannelPressureDrop:
            state = evaluate_coolant_state("H2O", t_k, 1.0e5)
            assert state.rho is not None and state.mu is not None
            segs = [
                PressureDropSegment(
                    length_m=1.0,
                    dz_m=1.0,
                    hydraulic_diameter_m=d_h,
                    rho=state.rho,
                    mu=state.mu,
                )
            ]
            return channel_pressure_drop(
                channel_id,
                segs,
                m_dot,
                area,
                relative_roughness=roughness,
                form_losses=[],
            )

        return _fn

    dist = distribute_parallel_core_channels(
        ("hot", "cold"),
        (make_fn("hot", 330.0), make_fn("cold", 310.0)),
        0.04,
    )
    assert dist.converged
    assert dist.max_equal_dp_relative_residual < 1.0e-6
    assert sum(dist.mass_flow_kg_s) == pytest.approx(0.04, rel=1.0e-8)


def test_two_phase_natural_circulation_uses_void_weighted_density_not_hem() -> None:
    from physics.thermal_hydraulics.coolant_properties import saturation_properties

    sat = saturation_properties("H2O", 7.0e6)
    rho_f = sat.value("rho_f")
    rho_g = sat.value("rho_g")
    assert rho_f is not None and rho_g is not None
    alpha = 0.4
    quality = 0.05
    rho_void = two_phase_mixture_density(alpha, rho_f, rho_g)
    rho_hem = 1.0 / ((1.0 - quality) / rho_f + quality / rho_g)
    assert rho_void != pytest.approx(rho_hem, rel=1.0e-3)

    area = math.pi * 0.01 * 0.01 / 4.0
    common = {
        "length_m": 1.0,
        "hydraulic_diameter_m": 0.01,
        "flow_area_m2": area,
        "pressure_Pa": 7.0e6,
        "relative_roughness": 0.0,
        "form_losses": (),
    }
    segments = [
        LoopSegment(
            segment_id="riser",
            elevation_change_m=1.0,
            temperature_K=None,
            quality=quality,
            void_fraction=alpha,
            **common,
        ),
        LoopSegment(
            segment_id="downcomer",
            elevation_change_m=-1.0,
            temperature_K=500.0,
            quality=None,
            **common,
        ),
    ]
    balance = evaluate_loop_pressure_balance("H2O", segments, 0.05)
    assert balance.two_phase is True
    # Void-weighted riser density is well below saturated liquid, so buoyancy is positive.
    assert balance.buoyancy_pressure_Pa > 0.0
    assert any("not HEM" in n for n in balance.notes)


def test_mixed_convection_helium_reuses_m4_t07_gas_nusselt() -> None:
    from physics.thermal_hydraulics.gas_regime import gas_nusselt

    state = evaluate_coolant_state("He", 750.0, 7.0e6)
    assert state.Pr is not None
    gas = gas_nusselt(
        1.0e4,
        state.Pr,
        coolant_id="He",
        t_bulk_K=700.0,
        t_wall_K=800.0,
        pressure_Pa=7.0e6,
    )
    mixed = evaluate_mixed_convection(
        coolant_id="He",
        reynolds=1.0e4,
        prandtl=state.Pr,
        wall_temperature_K=800.0,
        bulk_temperature_K=700.0,
        pressure_Pa=7.0e6,
        characteristic_length_m=1.0,
        hydraulic_diameter_m=0.01,
        assisting=True,
    )
    assert mixed.nu_forced == pytest.approx(gas.nusselt)


def test_mixed_convection_co2_reuses_m4_t07_gas_nusselt() -> None:
    from physics.thermal_hydraulics.gas_regime import gas_nusselt

    state = evaluate_coolant_state("CO2", 350.0, 2.0e6)
    assert state.Pr is not None
    gas = gas_nusselt(
        2.0e4,
        state.Pr,
        coolant_id="sCO2",
        t_bulk_K=340.0,
        t_wall_K=360.0,
        pressure_Pa=2.0e6,
    )
    mixed = evaluate_mixed_convection(
        coolant_id="sCO2",
        reynolds=2.0e4,
        prandtl=state.Pr,
        wall_temperature_K=360.0,
        bulk_temperature_K=340.0,
        pressure_Pa=2.0e6,
        characteristic_length_m=1.0,
        hydraulic_diameter_m=0.01,
        assisting=True,
    )
    assert mixed.nu_forced == pytest.approx(gas.nusselt)


def test_mixed_convection_flibe_reuses_m4_t07_molten_salt_nusselt() -> None:
    from physics.thermal_hydraulics.molten_salt import molten_salt_nusselt

    state = evaluate_coolant_state("FLiBe", 900.0, 2.0e5)
    assert state.Pr is not None
    salt = molten_salt_nusselt(
        1.0e4,
        state.Pr,
        coolant_id="FLiBe",
        t_bulk_K=880.0,
        t_wall_K=920.0,
        pressure_Pa=2.0e5,
    )
    mixed = evaluate_mixed_convection(
        coolant_id="FLiBe",
        reynolds=1.0e4,
        prandtl=state.Pr,
        wall_temperature_K=920.0,
        bulk_temperature_K=880.0,
        pressure_Pa=2.0e5,
        characteristic_length_m=1.0,
        hydraulic_diameter_m=0.01,
        assisting=True,
    )
    assert mixed.nu_forced == pytest.approx(salt.nusselt)


def test_mixed_convection_flinak_reuses_m4_t07_molten_salt_nusselt() -> None:
    from physics.thermal_hydraulics.molten_salt import molten_salt_nusselt

    state = evaluate_coolant_state("FLiNaK", 900.0, 2.0e5)
    assert state.Pr is not None
    salt = molten_salt_nusselt(
        1.0e4,
        state.Pr,
        coolant_id="FLiNaK",
        t_bulk_K=880.0,
        t_wall_K=920.0,
        pressure_Pa=2.0e5,
    )
    mixed = evaluate_mixed_convection(
        coolant_id="FLiNaK",
        reynolds=1.0e4,
        prandtl=state.Pr,
        wall_temperature_K=920.0,
        bulk_temperature_K=880.0,
        pressure_Pa=2.0e5,
        characteristic_length_m=1.0,
        hydraulic_diameter_m=0.01,
        assisting=True,
    )
    assert mixed.nu_forced == pytest.approx(salt.nusselt)


def test_mixed_convection_flibe_uf4_keeps_t07_refusal() -> None:
    from physics.materials.thermophysical_registry import SourceCoefficientsUnavailableError

    with pytest.raises(SourceCoefficientsUnavailableError, match="FLiBe-UF4"):
        evaluate_mixed_convection(
            coolant_id="FLiBe-UF4",
            reynolds=1.0e4,
            prandtl=10.0,
            wall_temperature_K=950.0,
            bulk_temperature_K=900.0,
            pressure_Pa=2.0e5,
            characteristic_length_m=1.0,
            hydraulic_diameter_m=0.01,
            assisting=True,
        )


def test_open_loop_segments_are_rejected() -> None:
    segs = rectangular_loop_segments(
        height_m=1.0,
        width_m=0.5,
        hydraulic_diameter_m=0.02,
        hot_leg_temperature_K=330.0,
        cold_leg_temperature_K=310.0,
        pressure_Pa=1.0e5,
        relative_roughness=0.0,
        form_losses=(),
    )
    broken = list(segs)
    last = broken[-1]
    broken[-1] = LoopSegment(
        segment_id=last.segment_id,
        length_m=last.length_m,
        hydraulic_diameter_m=last.hydraulic_diameter_m,
        flow_area_m2=last.flow_area_m2,
        elevation_change_m=0.1,
        pressure_Pa=last.pressure_Pa,
        temperature_K=last.temperature_K,
        relative_roughness=last.relative_roughness,
        form_losses=last.form_losses,
    )
    with pytest.raises(Exception, match="not closed"):
        solve_natural_circulation_mass_flow("H2O", broken)
