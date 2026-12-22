"""Tests for M3-T21 measured preset calibration record, derived budgets, and calibration helpers."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from physics.neutronics import calibration
from physics.neutronics.presets import resolve_preset, resolve_run_config
from physics.neutronics.verification import ONE_SIGMA_KEFF_THRESHOLD

RECORD_PATH = calibration.PRESET_BUDGETS_PATH


@pytest.fixture(scope="module")
def record() -> dict:
    return json.loads(RECORD_PATH.read_text(encoding="utf-8"))


def test_record_is_calibrated_with_provenance(record: dict) -> None:
    assert record["calibration_status"] == "calibrated"
    assert record["status"] == "calibrated"
    assert record["target_machine"] == "BiggestBlackbox"
    for key in ("source_citation", "source_page_or_table", "verified_by", "measured_at_utc"):
        assert isinstance(record[key], str) and record[key].strip()
    hw = record["hardware_profile"]
    assert hw["cpu_model"]
    assert hw["openmp_threads_used"] >= 1
    assert hw["wsl_logical_cpus"] >= 1
    assert record["measurements"], "calibration record must contain measured runs"
    fixtures = {m["fixture"] for m in record["measurements"]}
    assert fixtures == {"AP1000", "BWR/4 Mk1", "RBMK-1000"}


def test_measurements_have_consistent_statistics(record: dict) -> None:
    for m in record["measurements"]:
        assert m["active_batches"] == m["completed_batches"] - m["inactive_batches"]
        assert m["active_histories"] == m["particles"] * m["active_batches"]
        assert m["six_sigma_k"] == pytest.approx(6.0 * m["sigma_k"], rel=1e-12)
        assert m["c_stat"] == pytest.approx(
            m["sigma_k"] * math.sqrt(m["active_histories"]), rel=1e-9
        )
        assert m["wall_clock_runtime_s"] > 0.0
        assert m["peak_rss_openmc_mib"] > 0.0
        assert m["particles_per_second_active"] > 0.0


def test_design_c_stat_uses_worst_measured_run_with_margin(record: dict) -> None:
    d = record["derived_scaling"]
    worst = max(d["c_stat_by_run"].values())
    assert d["worst_c_stat"] == pytest.approx(worst, rel=1e-12)
    assert d["safety_margin_factor"] > 1.0
    assert d["design_c_stat"] == pytest.approx(worst * d["safety_margin_factor"], rel=1e-12)


def test_standard_and_high_budgets_meet_six_sigma_from_design_c_stat(record: dict) -> None:
    design_c = record["derived_scaling"]["design_c_stat"]
    std = record["presets"]["standard"]
    high = record["presets"]["high"]
    sigma_limit = 0.0005 / 6.0
    # M3-T23: High per-run budget aligned to the Standard 1-sigma limit (6*sigma_k <= 0.0005).
    for entry, limit in ((std, sigma_limit), (high, sigma_limit)):
        histories = entry["particles"] * entry["active_batches"]
        predicted_sigma = design_c / math.sqrt(histories)
        assert predicted_sigma <= limit * (1.0 + 1e-12)
        assert entry["max_batch_cap"] >= entry["inactive_batches"] + entry["active_batches"]
    assert high["sigma_limit"] == pytest.approx(sigma_limit, rel=1e-15)
    assert std["sigma_limit"] == pytest.approx(sigma_limit, rel=1e-15)
    assert high["active_batches"] == std["active_batches"] == 8253
    assert high["max_batch_cap"] == std["max_batch_cap"] == 16943
    assert high["includes_six_reactivity_coefficients"] is True
    assert high["runtime_target_exceeded"] is True and high["accuracy_wins"] is True
    for entry in (std, high):
        assert entry["min_active_batches_before_trigger"] == 500
        assert entry["nominal_expected_active_batches"] == 8253
        assert entry["settings_batches_floor"] == 937


def test_flagged_presets_keep_accuracy_budgets_and_expose_flags(record: dict) -> None:
    for name in ("quick", "standard", "high"):
        entry = record["presets"][name]
        res = resolve_preset(name)
        assert res.runtime_target_exceeded == bool(entry.get("runtime_target_exceeded", False))
        if res.runtime_target_exceeded:
            assert res.accuracy_wins is True
            assert "accuracy wins" in res.message
        measured = entry.get("measured_runtime_s_by_fixture") or entry["predicted_runtime_s_by_fixture"]
        exceeds = max(measured.values()) > entry["runtime_target_s"]
        assert res.runtime_target_exceeded == exceeds


def test_quick_validation_runs_converged_entropy_and_quick_stays_screening(record: dict) -> None:
    quick = record["presets"]["quick"]
    validations = [
        m
        for m in record["measurements"]
        if m["measurement_group"] == "quick_validation_5000_particles_126_inactive_430_batches"
    ]
    assert len(validations) == 3
    for m in validations:
        assert m["particles"] == quick["particles"]
        assert m["inactive_batches"] == quick["inactive_batches"]
        assert m["completed_batches"] == quick["total_batches"]
        assert m["entropy_converged"] is True
    cfg = resolve_run_config("quick")
    assert cfg.accuracy_tier == "screening"
    assert cfg.preset == "quick"
    assert cfg.particles == quick["particles"]
    assert cfg.inactive == quick["inactive_batches"]
    assert cfg.batches == quick["inactive_batches"] + quick["active_batches"]
    assert cfg.keff_trigger_std_dev is None


def test_standard_and_high_configs_use_trigger_and_cap(record: dict) -> None:
    for name in ("standard", "high"):
        entry = record["presets"][name]
        cfg = resolve_run_config(name, seed=3)
        assert cfg.preset == name
        assert cfg.accuracy_tier == "verification"
        assert cfg.particles == entry["particles"]
        assert cfg.inactive == entry["inactive_batches"]
        assert cfg.batches == entry["inactive_batches"] + entry["min_active_batches_before_trigger"]
        assert cfg.keff_trigger_std_dev == ONE_SIGMA_KEFF_THRESHOLD
        assert cfg.trigger_max_batches == entry["max_batch_cap"]
        assert cfg.timeout_s is None
        assert cfg.seed == 3


def test_stable_ranges_requires_minimum_span() -> None:
    counts = [5, 6, 7, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 30]
    assert calibration.stable_ranges(counts, span=10) == [(10, 19)]
    assert calibration.stable_ranges(counts, span=3) == [(5, 7), (10, 19)]


def test_required_active_histories_scaling() -> None:
    assert calibration.required_active_histories(1.0, 0.001) == 1_000_000
    assert calibration.required_active_histories(1.0, 0.0005) == 4_000_000


def test_predict_runtime_model() -> None:
    assert calibration.predict_runtime_s(2.0, 0.5, 10, 4) == pytest.approx(22.0)


def test_source_rejection_fraction_written(tmp_path: Path) -> None:
    settings = tmp_path / "settings.xml"
    settings.write_text("<settings>\n  <batches>10</batches>\n</settings>\n", encoding="utf-8")
    calibration.apply_source_rejection_fraction(tmp_path)
    text = settings.read_text(encoding="utf-8")
    assert "<source_rejection_fraction>0.001</source_rejection_fraction>" in text
    calibration.apply_source_rejection_fraction(tmp_path)
    assert settings.read_text(encoding="utf-8").count("source_rejection_fraction>") == 2


def test_derive_preset_budgets_aligns_high_with_standard_sigma_limit() -> None:
    import inspect

    src = inspect.getsource(calibration.derive_preset_budgets)
    assert "high_sigma_limit = sigma_limit\n" in src
    assert "sigma_limit / 2.0" not in src
    assert calibration.MIN_ACTIVE_BATCHES_BEFORE_TRIGGER == 500
