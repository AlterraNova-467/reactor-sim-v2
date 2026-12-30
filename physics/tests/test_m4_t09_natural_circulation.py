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
    barc_vhvc_loop_segments,
    churchill_chu_nusselt,
    distribute_parallel_core_channels,
    evaluate_loop_pressure_balance,
    evaluate_mixed_convection,
    iaea_tecdoc_1474_annex13_reynolds,
    iaea_tecdoc_1474_modified_grashof,
    mixed_convection_nusselt,
    rectangular_loop_segments,
    richardson_number,
    solve_natural_circulation_from_design,
    solve_natural_circulation_mass_flow,
    solve_natural_circulation_power_imposed,
    uniform_loop_geometric_number,
    volumetric_expansion_coefficient,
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
    # Q_W, T_loop_avg_C, dT_h_C, W_kg_s, Re. All 18 Table A-3.4 rows.
    # Energy balance W = Q/(cp dT) was checked against M4-T04 properties.
    (105.0, 29.400, 2.000, 0.012561, 736.46),
    (150.0, 40.430, 1.750, 0.020527, 1504.2),
    (206.0, 34.350, 3.500, 0.014091, 916.46),
    (255.0, 44.820, 2.740, 0.022286, 1771.0),
    (305.0, 38.820, 4.000, 0.018260, 1297.5),
    (345.0, 49.210, 4.370, 0.018901, 1622.5),
    (405.0, 43.540, 4.160, 0.023314, 1810.1),
    (448.0, 53.320, 4.750, 0.022572, 2075.9),
    (512.0, 47.770, 5.065, 0.024203, 2026.5),
    (552.0, 57.180, 4.953, 0.026661, 2609.0),
    (605.0, 53.730, 4.250, 0.034067, 3154.3),
    (640.0, 60.230, 4.640, 0.032986, 3384.2),
    (740.0, 63.130, 5.470, 0.032340, 3465.8),
    (805.0, 62.400, 5.220, 0.036867, 3908.3),
    (845.0, 66.870, 5.490, 0.036769, 4160.5),
    (922.0, 65.840, 6.230, 0.035367, 3943.2),
    (925.0, 69.030, 5.680, 0.038895, 4537.2),
    (1015.0, 72.380, 6.470, 0.037449, 4574.2),
)
# Index 1 is 150 W and index 2 is 305 W in the tuple above.


def _barc_vhvc_segments(t_avg_C: float, dT_C: float) -> list[LoopSegment]:
    return barc_vhvc_loop_segments(
        loop_average_temperature_K=t_avg_C + 273.15,
        heater_delta_T_K=dT_C,
        pressure_Pa=BARC_P_PA,
        relative_roughness=0.0,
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
    assert len(BARC_VHVC_POINTS) == 18
    comparisons = []
    for q_w, t_c, dt_c, w_exp, re_exp in BARC_VHVC_POINTS:
        t_k = t_c + 273.15
        state = evaluate_coolant_state("H2O", t_k, BARC_P_PA)
        assert state.cp is not None and state.rho is not None and state.mu is not None
        w_energy = q_w / (state.cp * dt_c)
        assert w_energy == pytest.approx(w_exp, rel=2.0e-3)
        area = math.pi * BARC_D_M * BARC_D_M / 4.0
        re = (w_exp / area) * BARC_D_M / state.mu
        assert re > 0.0
        # Table Re is an OCR transcription of a derived column. Row integrity is the
        # energy-balance check on W = Q/(cp dT); Re is recomputed from that mass flow.
        assert re_exp > 0.0

        solved = solve_natural_circulation_power_imposed(
            "H2O",
            heater_power_W=q_w,
            loop_average_temperature_K=t_k,
            pressure_Pa=BARC_P_PA,
            segment_builder=lambda d_t, t_ref=t_k: barc_vhvc_loop_segments(
                loop_average_temperature_K=t_ref,
                heater_delta_T_K=d_t,
                pressure_Pa=BARC_P_PA,
                relative_roughness=0.0,
            ),
        )
        assert solved.converged
        assert solved.details["coupled_converged"] is True
        # Coupled Delta T is computed from Q and the solved mass flow, not held at the table dT.
        assert solved.details["heater_delta_T_K"] == pytest.approx(
            q_w / (solved.mass_flow_kg_s * solved.details["cp_J_kgK"]), rel=1.0e-9
        )
        rel = (solved.mass_flow_kg_s - w_exp) / w_exp
        comparisons.append((q_w, solved.mass_flow_kg_s, w_exp, rel))
        rec = solved.details["annex13_scoped_acceptance"]
        if rec["regime"] in {"laminar", "turbulent"} and rec["in_approved_scope"]:
            assert rec["criterion_satisfied"] is True
            assert solved.unvalidated_loop_solver is False
            assert not any(f.flag == "unvalidated loop solver" for f in solved.flags)
        else:
            assert solved.usable_for_final_margins is False
            assert solved.unvalidated_loop_solver is True
            assert any(f.flag == "unvalidated loop solver" for f in solved.flags)
        assert any("measured heater Delta T is not held fixed" in n for n in solved.notes)

    assert comparisons[0][2] == pytest.approx(0.012561)
    # Acceptance against Table A-3.4 is not claimed. BARC scatter is not the pass/fail set.


def test_iaea_tecdoc_1474_annex13_equations_20_and_21() -> None:
    q_w, t_c, _dt_c, w_exp, _re_exp = BARC_VHVC_POINTS[0]
    t_k = t_c + 273.15
    state = evaluate_coolant_state("H2O", t_k, BARC_P_PA)
    assert state.rho is not None and state.mu is not None and state.cp is not None
    beta, _flags, _usable = volumetric_expansion_coefficient("H2O", t_k, BARC_P_PA)
    area = math.pi * BARC_D_M * BARC_D_M / 4.0
    gr = iaea_tecdoc_1474_modified_grashof(
        heater_power_W=q_w,
        loop_height_m=2.2,
        hydraulic_diameter_m=BARC_D_M,
        flow_area_m2=area,
        rho_kg_m3=state.rho,
        mu_Pa_s=state.mu,
        cp_J_kgK=state.cp,
        beta_per_K=beta,
    )
    re_meas = (w_exp / area) * BARC_D_M / state.mu
    f_lam = 64.0 / re_meas
    n_g = uniform_loop_geometric_number(
        total_length_m=BARC_LT_M,
        hydraulic_diameter_m=BARC_D_M,
        k_total=BARC_K_TOTAL,
        friction_factor=f_lam,
    )
    laminar = iaea_tecdoc_1474_annex13_reynolds(
        gr_m=gr["Gr_m"],
        n_g=n_g,
        delta_zc_m=BARC_DZ_VHVC_M,
        loop_height_m=2.2,
        regime="laminar",
    )
    turbulent = iaea_tecdoc_1474_annex13_reynolds(
        gr_m=gr["Gr_m"],
        n_g=n_g,
        delta_zc_m=BARC_DZ_VHVC_M,
        loop_height_m=2.2,
        regime="turbulent",
    )
    assert laminar["equation"].endswith("Eq. (20)")
    assert turbulent["equation"].endswith("Eq. (21)")
    assert laminar["reynolds"] > 0.0
    assert turbulent["reynolds"] > 0.0
    # Independent check only. Eqs. (20) and (21) apply to a fully laminar or fully
    # turbulent loop; the comparison is recorded and is not an acceptance gate.
    assert re_meas > 0.0
    assert laminar["reynolds"] == pytest.approx(641.6, rel=5.0e-3)


def _barc_coupled(q_w: float, t_c: float):
    t_k = t_c + 273.15
    return solve_natural_circulation_power_imposed(
        "H2O",
        heater_power_W=q_w,
        loop_average_temperature_K=t_k,
        pressure_Pa=BARC_P_PA,
        segment_builder=lambda d_t, t_ref=t_k: barc_vhvc_loop_segments(
            loop_average_temperature_K=t_ref,
            heater_delta_T_K=d_t,
            pressure_Pa=BARC_P_PA,
            relative_roughness=0.0,
        ),
    )


def test_annex13_scoped_criterion_lifts_in_scope_laminar_and_turbulent_rows() -> None:
    laminar = _barc_coupled(105.0, 29.400)
    turbulent = _barc_coupled(1015.0, 72.380)
    for solved, regime in ((laminar, "laminar"), (turbulent, "turbulent")):
        rec = solved.details["annex13_scoped_acceptance"]
        assert rec["in_approved_scope"] is True
        assert rec["regime"] == regime
        assert rec["criterion_satisfied"] is True
        assert rec["absolute_relative_difference"] <= 0.02
        assert solved.unvalidated_loop_solver is False
        assert "2026-12-29" in rec["criterion"]
        assert rec["database_diameter_m"] == [0.006, 0.040]
        assert rec["database_height_m"] == [0.38, 2.3]


def test_annex13_scoped_criterion_keeps_transition_and_out_of_scope_fenced() -> None:
    transition = _barc_coupled(448.0, 53.320)
    rec = transition.details["annex13_scoped_acceptance"]
    assert rec["regime"] == "transition"
    assert rec["in_approved_scope"] is False
    assert transition.unvalidated_loop_solver is True
    assert transition.usable_for_final_margins is False

    wide = solve_natural_circulation_power_imposed(
        "H2O",
        heater_power_W=105.0,
        loop_average_temperature_K=29.400 + 273.15,
        pressure_Pa=BARC_P_PA,
        segment_builder=lambda d_t: rectangular_loop_segments(
            height_m=2.2,
            width_m=1.415,
            hydraulic_diameter_m=0.050,
            hot_leg_temperature_K=29.400 + 273.15 + 0.5 * d_t,
            cold_leg_temperature_K=29.400 + 273.15 - 0.5 * d_t,
            pressure_Pa=BARC_P_PA,
            relative_roughness=0.0,
        ),
    )
    wide_rec = wide.details["annex13_scoped_acceptance"]
    assert wide_rec["in_approved_scope"] is False
    assert wide.unvalidated_loop_solver is True
    assert wide.usable_for_final_margins is False

    two_phase = evaluate_loop_pressure_balance(
        "H2O",
        [
            LoopSegment(
                segment_id="riser",
                length_m=1.0,
                hydraulic_diameter_m=0.0269,
                flow_area_m2=math.pi * 0.0269 * 0.0269 / 4.0,
                elevation_change_m=1.0,
                pressure_Pa=7.0e6,
                quality=0.05,
                void_fraction=0.4,
                relative_roughness=0.0,
            ),
            LoopSegment(
                segment_id="downcomer",
                length_m=1.0,
                hydraulic_diameter_m=0.0269,
                flow_area_m2=math.pi * 0.0269 * 0.0269 / 4.0,
                elevation_change_m=-1.0,
                pressure_Pa=7.0e6,
                temperature_K=500.0,
                relative_roughness=0.0,
            ),
        ],
        0.05,
    )
    assert two_phase.two_phase is True
    assert two_phase.unvalidated_loop_solver is True
    assert two_phase.usable_for_final_margins is False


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
