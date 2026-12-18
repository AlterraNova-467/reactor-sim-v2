"""Tests for M3-T16: control curve sweeps ARO to ARI, worth curves, k-range bar, N-1 SDM parity."""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.neutronics.coefficients import (
    CoefficientSuiteConfig,
    ControlBankSpec,
    compute_paired_reactivity,
    run_reactivity_coefficients_suite,
)
from physics.neutronics.control_sweeps import (
    ControlSweepConfig,
    capture_nominal_control_state,
    compute_differential_worth,
    compute_k_range_bar,
    drum_angle_for_fraction,
    export_worth_curve_plot_data,
    export_worth_curve_png,
    export_worth_curve_svg,
    generate_sweep_positions,
    run_control_curve_sweep,
    validate_control_sweep_result_schema,
)
from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.tests.test_reactivity_coefficients import _build_compact_bwr_core_with_reflector
from physics.worker.job_folder import JobFolder
from physics.worker.queue import SerialJobQueue


def _rod_bank(
    bank_id: str,
    control_type: ControlType,
    direction: InsertionDirection,
    reference_state: ReferenceControlState,
    insertion_fraction: float,
    n_placements: int = 2,
) -> ControlBankSpec:
    return ControlBankSpec(
        bank_id=bank_id,
        control_system=ControlSystem(
            control_id=bank_id,
            control_type=control_type,
            component_ids=("ctrl.bwr_blade",),
            reference_state=reference_state,
            placements=tuple(
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=1.5 * i,
                    y_cm=0.0,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=insertion_fraction,
                )
                for i in range(n_placements)
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
            insertion_direction=direction,
        ),
    )


def _drum_bank(reference_state: ReferenceControlState = ReferenceControlState.ARO, angle: float = 0.0) -> ControlBankSpec:
    frac = angle / 180.0
    return ControlBankSpec(
        bank_id="drum_bank",
        control_system=ControlSystem(
            control_id="drum_bank",
            control_type=ControlType.ROTATING_DRUM,
            component_ids=("ctrl.bwr_blade",),
            reference_state=reference_state,
            placements=(
                ControlElementPlacement(
                    component_id="ctrl.bwr_blade",
                    x_cm=4.5,
                    y_cm=0.0,
                    z_bottom_cm=-20.0,
                    z_top_cm=20.0,
                    insertion_fraction=frac,
                    drum_angle_deg=angle,
                    absorber_arc_deg=120.0,
                ),
            ),
            core_z_bottom_cm=-20.0,
            core_z_top_cm=20.0,
        ),
    )


def _synthetic_executor(k_fn: Any, tier: str = "screening", verified: bool = False) -> Any:
    def executor(
        _snap: dict[str, Any],
        _jobs_root: Path,
        run_id: str,
        cfg: EigenvalueRunConfig,
        folder: JobFolder,
    ) -> tuple[EigenvalueRunResult, dict[str, Any]]:
        k_val, s_val = k_fn(run_id.split("__", 1)[1], cfg)
        summary = {
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": tier,
            "verified": {"value": verified, "reason": "synthetic orchestration test"},
            "keff": {"mean": k_val, "std_dev": s_val},
        }
        folder.result_summary_path.write_text(json.dumps(summary), encoding="utf-8")
        res = EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=folder.root,
            accuracy_tier="verification" if tier == "verification" else "screening",
            verified=verified,
            verified_reason="synthetic orchestration test",
            wake_lock_released=True,
            keff_mean=k_val,
            keff_std_dev=s_val,
        )
        return res, summary

    return executor


def test_sweep_control_positions_generation_aro_to_ari() -> None:
    assert generate_sweep_positions(n_steps=5) == (0.0, 0.25, 0.5, 0.75, 1.0)
    assert generate_sweep_positions(n_steps=2) == (0.0, 1.0)
    assert generate_sweep_positions(positions=[0.0, 0.3, 1.0]) == (0.0, 0.3, 1.0)
    with pytest.raises(ValueError):
        generate_sweep_positions(n_steps=1)
    with pytest.raises(ValueError):
        generate_sweep_positions(positions=[0.1, 1.0])
    with pytest.raises(ValueError):
        generate_sweep_positions(positions=[0.0, 0.5, 0.4, 1.0])
    with pytest.raises(ValueError):
        generate_sweep_positions()
    with pytest.raises(ValueError):
        generate_sweep_positions(n_steps=3, positions=[0.0, 1.0])
    with pytest.raises(ValueError):
        ControlSweepConfig()


def test_sweep_control_directions_and_nominal_reference_state_recorded() -> None:
    rods = _rod_bank("top_rods", ControlType.INDIVIDUAL_RODS, InsertionDirection.TOP_ENTRY, ReferenceControlState.ARO, 0.0)
    cluster = _rod_bank(
        "top_cluster", ControlType.ROD_CLUSTER, InsertionDirection.TOP_ENTRY, ReferenceControlState.CRITICAL_SEARCH, 0.4
    )
    _design, bwr = _build_compact_bwr_core_with_reflector()
    drum = _drum_bank(ReferenceControlState.USER_DEFINED_POSITION, 45.0)

    nominal = capture_nominal_control_state((rods, cluster, *bwr, drum))
    by_id = {b["bank_id"]: b for b in nominal["banks"]}
    assert by_id["top_rods"]["insertion_direction"] == "top_entry"
    assert by_id["top_cluster"]["reference_state"] == "critical_search"
    assert by_id["top_cluster"]["placements"][0]["insertion_fraction"] == pytest.approx(0.4)
    assert by_id["bwr_bank_a"]["insertion_direction"] == "bottom_entry"
    assert by_id["bwr_bank_a"]["reference_state"] == "ARO"
    assert by_id["drum_bank"]["insertion_direction"] == "rotating_drum"
    assert by_id["drum_bank"]["reference_state"] == "user_defined_position"
    assert by_id["drum_bank"]["placements"][0]["drum_angle_deg"] == pytest.approx(45.0)

    # Drum angle axis spans 0..180 deg across the sweep fractions
    angles = [drum_angle_for_fraction(drum, f) for f in generate_sweep_positions(n_steps=5)]
    assert angles == pytest.approx([0.0, 45.0, 90.0, 135.0, 180.0])

    # Insertion direction is preserved by the sweep step helper and drives the absorber z-bounds
    from physics.neutronics.coefficients import set_control_system_insertion

    half_top = set_control_system_insertion(rods, 0.5)
    half_bottom = set_control_system_insertion(bwr[0], 0.5)
    assert half_top.insertion_direction == InsertionDirection.TOP_ENTRY
    assert half_bottom.insertion_direction == InsertionDirection.BOTTOM_ENTRY
    top_bounds = half_top.placements[0].active_z_bounds(InsertionDirection.TOP_ENTRY)
    bot_bounds = half_bottom.placements[0].active_z_bounds(InsertionDirection.BOTTOM_ENTRY)
    assert top_bounds == pytest.approx((0.0, 20.0))
    assert bot_bounds == pytest.approx((-20.0, 0.0))
    half_drum = set_control_system_insertion(drum, 0.5)
    assert half_drum.placements[0].drum_angle_deg == pytest.approx(90.0)


def test_worth_curve_and_k_range_bar_math() -> None:
    # Integral worth equals the M3-T15 paired reactivity between the ARO reference and the step
    paired = compute_paired_reactivity(
        coefficient="x",
        ref_run_id="a",
        pert_run_id="b",
        k_ref=1.05,
        sigma_ref=0.0004,
        k_pert=0.98,
        sigma_pert=0.0005,
        unit="dk/k",
        perturbation_description="test",
    )
    bar = compute_k_range_bar(
        aro_run_id="a", ari_run_id="b", k_eff_aro=1.05, sigma_k_eff_aro=0.0004, k_eff_ari=0.98, sigma_k_eff_ari=0.0005
    )
    assert bar["span_delta_k"] == pytest.approx(1.05 - 0.98)
    assert bar["sigma_span_delta_k"] == pytest.approx(math.hypot(0.0004, 0.0005))
    assert -bar["span_dk_over_k"] == pytest.approx(paired.dk_over_k)
    assert bar["span_delta_rho_pcm"] == pytest.approx((1 / 0.98 - 1 / 1.05) * 1e5)
    assert bar["sigma_span_delta_rho"] == pytest.approx(math.hypot(0.0005 / 0.98**2, 0.0004 / 1.05**2))
    assert bar["k_low"] == pytest.approx(0.98) and bar["k_high"] == pytest.approx(1.05)
    assert bar["criticality_bracketed"] is True
    not_bracketed = compute_k_range_bar(
        aro_run_id="a", ari_run_id="b", k_eff_aro=1.20, sigma_k_eff_aro=0.001, k_eff_ari=1.05, sigma_k_eff_ari=0.001
    )
    assert not_bracketed["criticality_bracketed"] is False

    # Differential worth: dk/k relative to ARO per unit position, shared-ARO covariance included
    d = compute_differential_worth(
        k_prev=1.02, sigma_prev=0.0003, k_curr=0.99, sigma_curr=0.0004, k_aro=1.05, sigma_aro=0.0002, x_prev=0.25, x_curr=0.5
    )
    dx = 0.25
    assert d["differential_worth_dk_over_k_per_unit"] == pytest.approx(((0.99 - 1.02) / 1.05) / dx)
    exp_sigma = math.sqrt((0.0004 / 1.05) ** 2 + (0.0003 / 1.05) ** 2 + (((0.99 - 1.02) * 0.0002) / 1.05**2) ** 2) / dx
    assert d["sigma_differential_worth_dk_over_k_per_unit"] == pytest.approx(exp_sigma)
    assert d["differential_worth_delta_rho_per_unit"] == pytest.approx((1 / 1.02 - 1 / 0.99) / dx)
    assert d["sigma_differential_worth_delta_rho_per_unit"] == pytest.approx(
        math.hypot(0.0003 / 1.02**2, 0.0004 / 0.99**2) / dx
    )
    assert d["differential_worth_dk_over_k_pcm_per_unit"] == pytest.approx(
        d["differential_worth_dk_over_k_per_unit"] * 1e5
    )
    with pytest.raises(ValueError):
        compute_differential_worth(
            k_prev=1.0, sigma_prev=0.0, k_curr=1.0, sigma_curr=0.0, k_aro=1.0, sigma_aro=0.0, x_prev=0.5, x_curr=0.5
        )


def _bwr_synth_k(suffix: str, _cfg: EigenvalueRunConfig) -> tuple[float, float]:
    table = {
        "control_aro": (1.0600, 0.00010),
        "control_ari": (0.9100, 0.00010),
        "sweep_ganged_0250000": (1.0350, 0.00010),
        "sweep_ganged_0500000": (0.9950, 0.00010),
        "sweep_ganged_0750000": (0.9500, 0.00010),
        "sweep_bank_0_0250000": (1.0450, 0.00010),
        "sweep_bank_0_0500000": (1.0200, 0.00010),
        "sweep_bank_0_0750000": (0.9850, 0.00010),
        "sweep_bank_0_1000000": (0.9500, 0.00010),
        "sweep_bank_1_0250000": (1.0550, 0.00010),
        "sweep_bank_1_0500000": (1.0450, 0.00010),
        "sweep_bank_1_0750000": (1.0300, 0.00010),
        "sweep_bank_1_1000000": (1.0150, 0.00010),
        "nominal_control_state": (1.0100, 0.00010),
        "shutdown_n_minus_1_0": (0.9650, 0.00010),
        "shutdown_n_minus_1_1": (0.9350, 0.00010),
        "shutdown_n_minus_1_2": (0.9280, 0.00010),
    }
    return table[suffix]


def test_sweep_control_orchestration_nominal_state_worth_curves_and_n_minus_1_parity(tmp_path: Path) -> None:
    design, banks = _build_compact_bwr_core_with_reflector()
    # Design reference control state: bank_a at a user-defined partial insertion (distinct from ARO / ARI)
    banks = (
        replace(
            banks[0],
            control_system=replace(
                banks[0].control_system,
                reference_state=ReferenceControlState.USER_DEFINED_POSITION,
                placements=tuple(replace(p, insertion_fraction=0.5) for p in banks[0].control_system.placements),
            ),
        ),
        banks[1],
    )

    sweep = run_control_curve_sweep(
        design,
        tmp_path / "sweep_jobs",
        "sweep_orch",
        EigenvalueRunConfig(batches=6, inactive=2, particles=50, preset="quick", accuracy_tier="screening"),
        banks,
        ControlSweepConfig(n_steps=5),
        child_executor=_synthetic_executor(_bwr_synth_k),
        skip_prerun_gate=True,
    )
    payload = json.loads(sweep.result_path.read_text(encoding="utf-8"))
    validate_control_sweep_result_schema(payload)

    manifest = json.loads((tmp_path / "sweep_jobs" / "sweep_orch" / "multi_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "sweep"

    # 5 ganged + 4 per bank_a + 4 per bank_b + 1 nominal + 3 N-1 = 17 unique child runs
    assert len(payload["child_run_ids"]) == 17
    assert payload["execution_order"] == payload["child_run_ids"]

    nominal = payload["nominal_control_state"]
    assert nominal["run_id"] == "sweep_orch__nominal_control_state"
    assert nominal["run_reused_from_sweep_endpoint"] is False
    assert nominal["k_eff"] == pytest.approx(1.0100)
    nom_banks = {b["bank_id"]: b for b in nominal["banks"]}
    assert nom_banks["bwr_bank_a"]["reference_state"] == "user_defined_position"
    assert nom_banks["bwr_bank_a"]["placements"][0]["insertion_fraction"] == pytest.approx(0.5)
    assert payload["sweep_endpoints"]["aro"]["k_eff"] == pytest.approx(1.0600)
    assert payload["sweep_endpoints"]["ari"]["k_eff"] == pytest.approx(0.9100)

    curves = {c["curve_id"]: c for c in payload["worth_curves"]}
    assert set(curves) == {"ganged", "bank:bwr_bank_a", "bank:bwr_bank_b"}
    ganged = curves["ganged"]
    assert ganged["insertion_directions"] == {"bwr_bank_a": "bottom_entry", "bwr_bank_b": "bottom_entry"}
    assert [p["insertion_fraction"] for p in ganged["points"]] == pytest.approx([0.0, 0.25, 0.5, 0.75, 1.0])
    assert ganged["points"][0]["integral_worth_dk_over_k"] == 0.0
    assert "differential_worth_from_previous" not in ganged["points"][0]
    p2 = ganged["points"][2]
    assert p2["integral_worth_dk_over_k"] == pytest.approx((0.9950 - 1.0600) / 1.0600)
    assert p2["sigma_integral_worth_dk_over_k"] == pytest.approx(
        math.hypot(0.0001 / 1.0600, 0.9950 * 0.0001 / 1.0600**2)
    )
    assert p2["integral_worth_delta_rho_pcm"] == pytest.approx((1 / 1.0600 - 1 / 0.9950) * 1e5)
    d2 = p2["differential_worth_from_previous"]
    assert d2["differential_worth_dk_over_k_per_unit"] == pytest.approx(((0.9950 - 1.0350) / 1.0600) / 0.25)
    assert d2["position_midpoint"] == pytest.approx(0.375)
    bank_a_end = curves["bank:bwr_bank_a"]["points"][-1]
    assert bank_a_end["k_eff"] == pytest.approx(0.9500)
    assert {bp["bank_id"]: bp["insertion_fraction"] for bp in bank_a_end["bank_positions"]} == {
        "bwr_bank_a": 1.0,
        "bwr_bank_b": 0.0,
    }

    bar = payload["k_range_bar"]
    assert bar["k_eff_aro"] == pytest.approx(1.0600) and bar["k_eff_ari"] == pytest.approx(0.9100)
    assert bar["criticality_bracketed"] is True
    assert bar["span_delta_k"] == pytest.approx(0.15)

    assert payload["accuracy_tier"] == "screening"
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])

    # Exact N-1 shutdown margin parity with the M3-T15 coefficient suite on identical child results
    suite = run_reactivity_coefficients_suite(
        design,
        tmp_path / "coeff_jobs",
        "coeff_sdm",
        EigenvalueRunConfig(batches=6, inactive=2, particles=50, preset="quick", accuracy_tier="screening"),
        CoefficientSuiteConfig(shutdown_margin=True, control_banks=banks),
        child_executor=_synthetic_executor(_bwr_synth_k),
        skip_prerun_gate=True,
    )
    sdm15 = suite.payload["coefficients"]["shutdown_margin"]
    sdm16 = payload["shutdown_margin"]
    assert sdm16["stuck_bank_id"] == sdm15["stuck_bank_id"] == "bwr_bank_a"
    assert sdm16["stuck_element_index"] == sdm15["stuck_element_index"] == 0
    strip = lambda d: {k: v for k, v in d.items() if not k.endswith("run_id")}
    a16 = strip(sdm16)
    a15 = strip(sdm15)
    a16["stuck_rod_worth_vs_ari"] = strip(a16["stuck_rod_worth_vs_ari"])
    a15["stuck_rod_worth_vs_ari"] = strip(a15["stuck_rod_worth_vs_ari"])
    a16["candidate_evaluations"] = [strip(c) for c in a16["candidate_evaluations"]]
    a15["candidate_evaluations"] = [strip(c) for c in a15["candidate_evaluations"]]
    assert a16 == a15

    # Plot data and real SVG / PNG exports
    plot_data = json.loads(sweep.plot_data_path.read_text(encoding="utf-8"))
    assert [c["curve_id"] for c in plot_data["curves"]] == ["ganged", "bank:bwr_bank_a", "bank:bwr_bank_b"]
    assert len(plot_data["curves"][0]["integral_worth"]["points"]) == 5
    assert len(plot_data["curves"][0]["differential_worth"]["points"]) == 4
    svg = sweep.svg_path.read_text(encoding="utf-8")
    assert "<svg" in svg and "</svg>" in svg and sweep.svg_path.stat().st_size > 1000
    png = sweep.png_path.read_bytes()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 1000

    # Schema rejects a silent upgrade to verification tier
    illegal = json.loads(json.dumps(payload))
    illegal["accuracy_tier"] = "verification"
    with pytest.raises(ValueError, match="schema validation"):
        validate_control_sweep_result_schema(illegal)


def test_sweep_control_drum_axis_and_nominal_endpoint_reuse(tmp_path: Path) -> None:
    design, _banks = _build_compact_bwr_core_with_reflector()
    drum = _drum_bank(ReferenceControlState.ARO, 0.0)

    def k_fn(suffix: str, _cfg: EigenvalueRunConfig) -> tuple[float, float]:
        table = {
            "control_aro": (1.0400, 0.0002),
            "control_ari": (0.9700, 0.0002),
            "sweep_ganged_0500000": (1.0050, 0.0002),
            "shutdown_n_minus_1_0": (1.0010, 0.0002),
        }
        return table[suffix]

    res = run_control_curve_sweep(
        design,
        tmp_path / "drum_jobs",
        "drum_sweep",
        EigenvalueRunConfig(batches=6, inactive=2, particles=50, preset="quick", accuracy_tier="screening"),
        (drum,),
        ControlSweepConfig(positions=(0.0, 0.5, 1.0)),
        child_executor=_synthetic_executor(k_fn),
        skip_prerun_gate=True,
    )
    payload = res.payload
    validate_control_sweep_result_schema(payload)
    # Single drum bank: per-bank sweep reuses ganged runs; nominal ARO reuses the ARO endpoint; plus one N-1
    assert payload["child_run_ids"] == [
        "drum_sweep__control_aro",
        "drum_sweep__sweep_ganged_0500000",
        "drum_sweep__control_ari",
        "drum_sweep__shutdown_n_minus_1_0",
    ]
    assert payload["nominal_control_state"]["run_reused_from_sweep_endpoint"] is True
    assert payload["nominal_control_state"]["matches_aro_endpoint"] is True
    for curve in payload["worth_curves"]:
        assert curve["position_axis"] == "drum_angle_deg"
        assert [p["position"] for p in curve["points"]] == pytest.approx([0.0, 90.0, 180.0])
        d = curve["points"][1]["differential_worth_from_previous"]
        assert d["delta_position"] == pytest.approx(90.0)
        assert d["differential_worth_dk_over_k_per_unit"] == pytest.approx(((1.0050 - 1.0400) / 1.0400) / 90.0)
    plot_data = export_worth_curve_plot_data(payload, "ganged")
    assert plot_data["curves"][0]["x_axis"]["label"] == "Drum angle (deg)"
    svg_path = export_worth_curve_svg(plot_data, tmp_path / "drum.svg")
    png_path = export_worth_curve_png(plot_data, tmp_path / "drum.png")
    assert "<svg" in svg_path.read_text(encoding="utf-8")
    assert png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"



def test_live_openmc_sweep_control_via_serial_job_queue(tmp_path: Path) -> None:
    """Live OpenMC 0.16.0 control sweep (bottom-entry BWR blades) through SerialJobQueue, schema-valid."""
    design, banks = _build_compact_bwr_core_with_reflector()
    jobs_root = tmp_path / "jobs"
    queue = SerialJobQueue(jobs_root)
    base_cfg = EigenvalueRunConfig(
        batches=6, inactive=2, particles=100, seed=42, preset="quick", accuracy_tier="screening", threads=2
    )

    result = run_control_curve_sweep(
        design,
        jobs_root,
        "live_bwr_control_sweep",
        base_cfg,
        banks,
        ControlSweepConfig(
            n_steps=3,
            shutdown_margin_candidates=(("bwr_bank_a", 0), ("bwr_bank_b", 0)),
        ),
        queue=queue,
    )
    payload = json.loads(result.result_path.read_text(encoding="utf-8"))
    validate_control_sweep_result_schema(payload)
    manifest = json.loads((jobs_root / "live_bwr_control_sweep" / "multi_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "sweep"
    assert payload["execution_order"] == payload["child_run_ids"]

    for rid in payload["child_run_ids"]:
        assert list((jobs_root / rid / "openmc_xml").glob("statepoint.*.h5")), f"Missing statepoint for {rid}"

    # Bottom-entry blades: half insertion occupies the lower half of the core in the executed geometry
    half_xml = jobs_root / "live_bwr_control_sweep__sweep_ganged_0500000" / "openmc_xml" / "geometry.xml"
    root = ET.parse(half_xml).getroot()
    blade_cells = [c for c in root.iter("cell") if "_blade_" in c.attrib.get("name", "")]
    assert blade_cells
    z_planes = {s.attrib["id"]: float(s.attrib["coeffs"]) for s in root.iter("surface") if s.attrib.get("type") == "z-plane"}
    for cell in blade_cells:
        lower = [
            z_planes[tok] for tok in cell.attrib["region"].split() if not tok.startswith("-") and tok in z_planes
        ]
        upper = [
            z_planes[tok.lstrip("-")] for tok in cell.attrib["region"].split() if tok.startswith("-") and tok[1:] in z_planes
        ]
        # Intersection of half-spaces: absorber occupies [max(lower bounds), min(upper bounds)]
        assert max(lower) == pytest.approx(-20.0)
        assert min(upper) == pytest.approx(0.0)

    ganged = next(c for c in payload["worth_curves"] if c["curve_id"] == "ganged")
    ks = [p["k_eff"] for p in ganged["points"]]
    assert all(math.isfinite(k) and k > 0 for k in ks)
    assert ks[-1] < ks[0], f"ARI k_eff {ks[-1]} should be below ARO k_eff {ks[0]}"
    assert ganged["points"][-1]["integral_worth_dk_over_k"] < 0.0
    for p in ganged["points"][1:]:
        assert p["sigma_k_eff"] > 0.0
        assert math.isfinite(p["differential_worth_from_previous"]["differential_worth_dk_over_k_per_unit"])

    bar = payload["k_range_bar"]
    assert bar["k_eff_aro"] == pytest.approx(ks[0]) and bar["k_eff_ari"] == pytest.approx(ks[-1])
    assert bar["span_delta_k"] == pytest.approx(ks[0] - ks[-1])

    # Live N-1 parity: same M3-T15 suite with identical seed and statistics
    suite = run_reactivity_coefficients_suite(
        design,
        tmp_path / "coeff_jobs",
        "live_bwr_coeff_sdm",
        base_cfg,
        CoefficientSuiteConfig(
            shutdown_margin=True,
            control_banks=banks,
            shutdown_margin_candidates=(("bwr_bank_a", 0), ("bwr_bank_b", 0)),
        ),
    )
    sdm15 = suite.payload["coefficients"]["shutdown_margin"]
    sdm16 = payload["shutdown_margin"]
    for key in (
        "k_eff_ari",
        "k_eff_ari_n_minus_1",
        "stuck_bank_id",
        "stuck_element_index",
        "stuck_element_insertion_direction",
        "shutdown_margin_dk_over_k",
        "sigma_shutdown_margin_dk_over_k",
        "shutdown_margin_pcm",
    ):
        if isinstance(sdm15[key], float):
            # OpenMC thread reductions are not bit-reproducible across separate runs; agree to 1e-12 relative
            assert sdm16[key] == pytest.approx(sdm15[key], rel=1e-12, abs=0.0), key
        else:
            assert sdm16[key] == sdm15[key], key

    assert result.svg_path.read_text(encoding="utf-8").count("<svg") == 1
    assert result.png_path.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert payload["accuracy_tier"] == "screening"
    assert len(payload["child_accuracy_tiers"]) == len(payload["child_run_ids"])
    assert np.float64(bar["k_low"]) <= np.float64(bar["k_high"])
