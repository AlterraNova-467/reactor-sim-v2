"""Tests for M3-T10 Quick/Standard/High preset registry and custom-run toggle.

Since M3-T21 the shipped preset record carries measured budgets calibrated on BiggestBlackbox.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from physics.neutronics.presets import (
    DEFAULT_PRESET_CALIBRATION_PATH,
    RUNTIME_TARGETS_SECONDS,
    CustomRunInput,
    PresetCalibrationPendingError,
    resolve_preset,
    resolve_run_config,
    validate_custom_run,
)
from physics.neutronics.verification import ONE_SIGMA_KEFF_THRESHOLD


def test_shipped_presets_are_calibrated_from_m3_t21_measurements() -> None:
    assert DEFAULT_PRESET_CALIBRATION_PATH.exists()
    raw = json.loads(DEFAULT_PRESET_CALIBRATION_PATH.read_text(encoding="utf-8"))
    assert raw["calibration_status"] == "calibrated"
    assert raw["calibration_ticket"] == "M3-T21"
    assert raw["runtime_policy"] == "target_only_accuracy_wins"

    for name, expected_s in (("quick", 30), ("standard", 180), ("high", 900)):
        assert RUNTIME_TARGETS_SECONDS[name] == expected_s
        entry = raw["presets"][name]
        res = resolve_preset(name)
        assert res.status == "calibrated"
        assert res.budget is not None
        assert res.runtime_target_s == expected_s
        assert res.accuracy_wins is True
        assert res.budget.particles == entry["particles"] > 0
        assert res.budget.inactive_batches == entry["inactive_batches"]
        assert res.budget.active_batches == entry["active_batches"] > 0
        assert res.budget.measured_machine == "BiggestBlackbox"
        assert res.budget.calibration_run_id


def test_pending_preset_record_still_reports_calibration_pending(tmp_path: Path) -> None:
    cal_file = tmp_path / "preset_budgets.json"
    cal_file.write_text(
        json.dumps(
            {
                "calibration_status": "calibration_pending",
                "presets": {
                    "quick": {
                        "preset": "quick",
                        "status": "calibration_pending",
                        "runtime_target_s": 30,
                        "runtime_target_policy": "target_only_accuracy_wins",
                        "default_accuracy_tier": "screening",
                        "requires_six_sigma_trigger": False,
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    res = resolve_preset("quick", calibration_path=cal_file)
    assert res.status == "calibration_pending"
    assert res.budget is None
    assert "calibration is pending" in res.message.lower()
    with pytest.raises(PresetCalibrationPendingError) as exc_info:
        resolve_run_config("quick", calibration_path=cal_file)
    assert exc_info.value.status == "calibration_pending"


def test_calibrated_preset_record_resolves_with_m3_t21_provenance(tmp_path: Path) -> None:
    cal_file = tmp_path / "preset_budgets.json"
    cal_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "calibration_status": "calibrated",
                "calibration_ticket": "M3-T21",
                "target_machine": "BiggestBlackbox",
                "runtime_policy": "target_only_accuracy_wins",
                "presets": {
                    "quick": {
                        "preset": "quick",
                        "status": "calibrated",
                        "runtime_target_s": 30,
                        "runtime_target_policy": "target_only_accuracy_wins",
                        "default_accuracy_tier": "screening",
                        "requires_six_sigma_trigger": False,
                        "particles": 2000,
                        "inactive_batches": 15,
                        "active_batches": 35,
                        "calibration_run_id": "m3_t21_cal_quick_01",
                        "measured_machine": "BiggestBlackbox",
                    },
                    "standard": {
                        "preset": "standard",
                        "status": "calibrated",
                        "runtime_target_s": 180,
                        "runtime_target_policy": "target_only_accuracy_wins",
                        "default_accuracy_tier": "verification",
                        "requires_six_sigma_trigger": True,
                        "particles": 10000,
                        "inactive_batches": 30,
                        "active_batches": 70,
                        "max_batch_cap": 300,
                        "calibration_run_id": "m3_t21_cal_std_01",
                        "measured_machine": "BiggestBlackbox",
                    },
                    "high": {
                        "preset": "high",
                        "status": "calibration_pending",
                        "runtime_target_s": 900,
                        "runtime_target_policy": "target_only_accuracy_wins",
                        "default_accuracy_tier": "verification",
                        "requires_six_sigma_trigger": True,
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    std_cfg = resolve_run_config("standard", seed=77, calibration_path=cal_file)
    assert std_cfg.particles == 10000
    assert std_cfg.inactive == 30
    assert std_cfg.batches == 100
    assert std_cfg.keff_trigger_std_dev == ONE_SIGMA_KEFF_THRESHOLD
    assert std_cfg.trigger_max_batches == 300
    assert std_cfg.accuracy_tier == "verification"
    assert std_cfg.preset == "standard"

    with pytest.raises(PresetCalibrationPendingError):
        resolve_run_config("high", calibration_path=cal_file)


def test_custom_run_toggle_validates_explicit_inputs() -> None:
    cfg = resolve_run_config(
        "custom",
        custom_input=CustomRunInput(
            particles=500,
            inactive_batches=10,
            active_batches=40,
            seed=1234,
            max_batch_cap=100,
            spectrum_group_structure="CASMO-70",
            accuracy_tier="verification",
            enable_six_sigma_trigger=True,
        ),
    )
    assert cfg.preset == "custom"
    assert cfg.particles == 500
    assert cfg.inactive == 10
    assert cfg.batches == 50
    assert cfg.seed == 1234
    assert cfg.trigger_max_batches == 100
    assert cfg.keff_trigger_std_dev == ONE_SIGMA_KEFF_THRESHOLD

    with pytest.raises(ValueError):
        validate_custom_run(CustomRunInput(particles=0, inactive_batches=5, active_batches=10))
    with pytest.raises(ValueError):
        validate_custom_run(CustomRunInput(particles=100, inactive_batches=5, active_batches=0))
    with pytest.raises(ValueError):
        validate_custom_run(
            CustomRunInput(particles=100, inactive_batches=10, active_batches=20, max_batch_cap=15)
        )
    with pytest.raises(ValueError):
        validate_custom_run(
            CustomRunInput(
                particles=100,
                inactive_batches=5,
                active_batches=10,
                spectrum_group_structure="INVENTED-999",
            )
        )


def test_group_structure_list_matches_spectrum_supported_structures() -> None:
    from physics.neutronics.presets import VALID_SPECTRUM_GROUP_STRUCTURES
    from physics.neutronics.spectrum import SUPPORTED_GROUP_STRUCTURES

    assert VALID_SPECTRUM_GROUP_STRUCTURES == frozenset(SUPPORTED_GROUP_STRUCTURES)
    assert "ECCO-33" in VALID_SPECTRUM_GROUP_STRUCTURES
    for unsupported in ("CASMO-4", "CASMO-8", "CASMO-16", "CASMO-25", "CASMO-40", "WIMS-69"):
        assert unsupported not in VALID_SPECTRUM_GROUP_STRUCTURES
        with pytest.raises(ValueError):
            validate_custom_run(
                CustomRunInput(
                    particles=100,
                    inactive_batches=5,
                    active_batches=10,
                    spectrum_group_structure=unsupported,
                )
            )
    cfg = validate_custom_run(
        CustomRunInput(
            particles=100,
            inactive_batches=5,
            active_batches=10,
            spectrum_group_structure="ECCO-33",
        )
    )
    assert cfg.particles == 100


def test_standard_and_high_use_trigger_floor_and_no_default_timeout() -> None:
    from physics.neutronics.presets import MIN_ACTIVE_BATCHES_BEFORE_TRIGGER

    assert MIN_ACTIVE_BATCHES_BEFORE_TRIGGER == 500
    raw = json.loads(DEFAULT_PRESET_CALIBRATION_PATH.read_text(encoding="utf-8"))
    for name in ("standard", "high"):
        entry = raw["presets"][name]
        cfg = resolve_run_config(name)
        assert cfg.batches == entry["inactive_batches"] + 500 == 937
        assert cfg.batches < entry["inactive_batches"] + entry["active_batches"]
        assert cfg.trigger_max_batches == 16943
        assert cfg.keff_trigger_std_dev == ONE_SIGMA_KEFF_THRESHOLD
        assert cfg.timeout_s is None
        assert entry["min_active_batches_before_trigger"] == 500
        assert entry["nominal_expected_active_batches"] == 8253
    quick = resolve_run_config("quick")
    assert quick.timeout_s == 600.0
    assert quick.batches == raw["presets"]["quick"]["inactive_batches"] + raw["presets"]["quick"]["active_batches"]


def test_explicit_timeout_overrides_preset_default() -> None:
    assert resolve_run_config("standard", timeout_s=7200.0).timeout_s == 7200.0
    assert resolve_run_config("high", timeout_s=None).timeout_s is None
    assert resolve_run_config("quick", timeout_s=None).timeout_s is None
    assert resolve_run_config("quick", timeout_s=120.0).timeout_s == 120.0
    with pytest.raises(ValueError):
        resolve_run_config("standard", timeout_s=0.0)
    custom = CustomRunInput(particles=100, inactive_batches=5, active_batches=10)
    assert resolve_run_config("custom", custom_input=custom).timeout_s == 600.0
    assert resolve_run_config("custom", custom_input=custom, timeout_s=None).timeout_s is None
