"""Quick, Standard, and High preset registry and custom-run toggle (M3-T10).

Section 2.5 and 4.2 M3:
- Preset budgets (particles, inactive batches, active batches, max batch cap) must come ONLY
  from measured calibration runs on BiggestBlackbox (M3-T21).
- M3-T21 recorded the measured budgets on BiggestBlackbox; the shipped record is 'calibrated'.
  A preset whose record is still 'calibration_pending' has no numeric budgets and selecting it
  cleanly reports 'calibration_pending' (zero invented defaults anywhere).
- Presets that cannot meet both their runtime target and the accuracy criterion keep the full
  accuracy-meeting budget and expose runtime_target_exceeded = True with accuracy_wins = True.
- Custom runs remain immediately available with explicit user-entered particles, inactive and
  active batches, seed, optional max batch cap, and spectrum group structure.
- Runtime targets (Quick 30 s, Standard 3 min / 180 s, High 15 min / 900 s) are recorded as
  targets only and accuracy wins.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, cast

from physics.neutronics.runner import EigenvalueRunConfig
from physics.neutronics.spectrum import SUPPORTED_GROUP_STRUCTURES
from physics.neutronics.verification import (
    ONE_SIGMA_KEFF_THRESHOLD,
    AccuracyTier,
    PresetName,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PRESET_CALIBRATION_PATH = REPO_ROOT / "data" / "calibration" / "preset_budgets.json"

CalibratedPresetName = Literal["quick", "standard", "high"]
PresetStatus = Literal["calibration_pending", "calibrated"]

RUNTIME_TARGETS_SECONDS: dict[CalibratedPresetName, int] = {
    "quick": 30,
    "standard": 180,
    "high": 900,
}

# Single source of truth: physics.neutronics.spectrum.SUPPORTED_GROUP_STRUCTURES (M3-T23, M3-T22 Item 3).
# The name VALID_SPECTRUM_GROUP_STRUCTURES is kept as an alias for existing imports.
VALID_SPECTRUM_GROUP_STRUCTURES: frozenset[str] = frozenset(SUPPORTED_GROUP_STRUCTURES)

# Standard and High verification presets: minimum active batches run before OpenMC checks the
# keff std-dev trigger. settings.batches is this floor plus the inactive batches, so the trigger
# can stop the run early once sigma_k <= 8.333e-5; trigger_max_batches stays the calibrated cap
# (M3-T23, M3-T22 Item 12).
MIN_ACTIVE_BATCHES_BEFORE_TRIGGER: int = 500

# Presets whose calibrated verification runs have no wall-clock timeout by default.
NO_DEFAULT_TIMEOUT_PRESETS: frozenset[str] = frozenset({"standard", "high"})
DEFAULT_RUN_TIMEOUT_S: float = 600.0
_TIMEOUT_UNSET: Any = object()


class PresetCalibrationPendingError(RuntimeError):
    """Raised when a user launches a preset whose M3-T21 measured calibration is pending."""

    def __init__(self, preset: str, message: str) -> None:
        super().__init__(message)
        self.preset = preset
        self.status: PresetStatus = "calibration_pending"


@dataclass(frozen=True)
class CalibratedPresetBudget:
    """Measured particle and batch budget derived strictly from M3-T21 calibration runs."""

    preset: CalibratedPresetName
    particles: int
    inactive_batches: int
    active_batches: int
    max_batch_cap: int | None
    calibration_run_id: str
    measured_machine: str


@dataclass(frozen=True)
class PresetResolution:
    """Result of looking up a named preset in the calibration record."""

    preset: CalibratedPresetName
    status: PresetStatus
    runtime_target_s: int
    accuracy_wins: bool
    default_accuracy_tier: AccuracyTier
    requires_six_sigma_trigger: bool
    budget: CalibratedPresetBudget | None
    message: str
    runtime_target_exceeded: bool = False


@dataclass(frozen=True)
class CustomRunInput:
    """Explicit user-entered settings for the custom-run toggle (M3-T10)."""

    particles: int
    inactive_batches: int
    active_batches: int
    seed: int = 1
    max_batch_cap: int | None = None
    spectrum_group_structure: str | None = None
    library_name: str | None = None
    accuracy_tier: AccuracyTier = "screening"
    enable_six_sigma_trigger: bool = False
    threads: int | None = None


def load_preset_calibration_record(
    calibration_path: Path = DEFAULT_PRESET_CALIBRATION_PATH,
) -> dict[str, Any]:
    """Load the preset calibration JSON record from disk."""
    path = Path(calibration_path)
    if not path.exists():
        raise FileNotFoundError(f"Preset calibration record not found: {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "presets" not in data:
        raise ValueError(f"Invalid preset calibration record format in {path}")
    return data


def resolve_preset(
    preset: CalibratedPresetName,
    *,
    calibration_path: Path = DEFAULT_PRESET_CALIBRATION_PATH,
) -> PresetResolution:
    """Inspect a named preset (quick, standard, high) without ever inventing numeric budgets."""
    if preset not in RUNTIME_TARGETS_SECONDS:
        raise ValueError(f"Unknown preset {preset!r}; expected one of {sorted(RUNTIME_TARGETS_SECONDS)}")

    record = load_preset_calibration_record(calibration_path)
    entry = record["presets"].get(preset)
    if not isinstance(entry, dict):
        raise TypeError(f"Preset {preset!r} missing or malformed in calibration record {calibration_path}")

    status = str(entry.get("status", "calibration_pending"))
    runtime_target_s = int(entry.get("runtime_target_s", RUNTIME_TARGETS_SECONDS[preset]))
    accuracy_wins = entry.get("runtime_target_policy") == "target_only_accuracy_wins"
    default_tier: AccuracyTier = (
        "verification" if entry.get("default_accuracy_tier") == "verification" else "screening"
    )
    requires_trigger = bool(entry.get("requires_six_sigma_trigger", preset in ("standard", "high")))

    if status == "calibration_pending":
        forbidden_numeric = [
            k for k in ("particles", "inactive_batches", "active_batches", "max_batch_cap") if k in entry
        ]
        if forbidden_numeric:
            raise ValueError(
                f"Preset {preset!r} is calibration_pending but contains forbidden numeric fields: {forbidden_numeric}"
            )
        return PresetResolution(
            preset=preset,
            status="calibration_pending",
            runtime_target_s=runtime_target_s,
            accuracy_wins=accuracy_wins,
            default_accuracy_tier=default_tier,
            requires_six_sigma_trigger=requires_trigger,
            budget=None,
            message=(
                f"Preset '{preset}' calibration is pending (M3-T21 measured runs on BiggestBlackbox "
                f"have not been recorded yet). Use the custom-run toggle to specify explicit "
                f"particles and batches."
            ),
        )

    if status != "calibrated":
        raise ValueError(f"Unsupported preset status {status!r} for preset {preset!r}")

    # Validate calibrated budget and provenance
    particles = int(entry["particles"])
    inactive = int(entry["inactive_batches"])
    active = int(entry["active_batches"])
    max_cap_raw = entry.get("max_batch_cap")
    max_cap = int(max_cap_raw) if max_cap_raw is not None else None
    cal_run_id = str(entry.get("calibration_run_id", "")).strip()
    measured_machine = str(entry.get("measured_machine", "")).strip()

    if particles <= 0 or inactive < 0 or active <= 0:
        raise ValueError(f"Invalid calibrated budget values for preset {preset!r}")
    if not cal_run_id or not measured_machine:
        raise ValueError(
            f"Calibrated preset {preset!r} must cite calibration_run_id and measured_machine from M3-T21"
        )
    if requires_trigger and (max_cap is None or max_cap < inactive + active):
        raise ValueError(
            f"Calibrated preset {preset!r} requires max_batch_cap >= inactive_batches + active_batches"
        )

    runtime_target_exceeded = bool(entry.get("runtime_target_exceeded", False))
    if runtime_target_exceeded and not accuracy_wins:
        raise ValueError(
            f"Calibrated preset {preset!r} is flagged runtime_target_exceeded but the record does not "
            "apply the target_only_accuracy_wins policy"
        )

    budget = CalibratedPresetBudget(
        preset=preset,
        particles=particles,
        inactive_batches=inactive,
        active_batches=active,
        max_batch_cap=max_cap,
        calibration_run_id=cal_run_id,
        measured_machine=measured_machine,
    )
    return PresetResolution(
        preset=preset,
        status="calibrated",
        runtime_target_s=runtime_target_s,
        accuracy_wins=accuracy_wins,
        default_accuracy_tier=default_tier,
        requires_six_sigma_trigger=requires_trigger,
        budget=budget,
        message=(
            f"Preset '{preset}' calibrated from M3-T21 run {cal_run_id} on {measured_machine}"
            + (
                "; runtime target exceeded, accuracy wins: the full accuracy-meeting budget is kept"
                if runtime_target_exceeded
                else ""
            )
        ),
        runtime_target_exceeded=runtime_target_exceeded,
    )


def validate_custom_run(custom: CustomRunInput) -> EigenvalueRunConfig:
    """Validate explicit user-entered custom-run fields and build an EigenvalueRunConfig."""
    if not isinstance(custom.particles, int) or isinstance(custom.particles, bool) or custom.particles < 1:
        raise ValueError(f"custom.particles must be a positive integer, got {custom.particles!r}")
    if (
        not isinstance(custom.inactive_batches, int)
        or isinstance(custom.inactive_batches, bool)
        or custom.inactive_batches < 0
    ):
        raise ValueError(
            f"custom.inactive_batches must be a non-negative integer, got {custom.inactive_batches!r}"
        )
    if (
        not isinstance(custom.active_batches, int)
        or isinstance(custom.active_batches, bool)
        or custom.active_batches < 1
    ):
        raise ValueError(f"custom.active_batches must be a positive integer, got {custom.active_batches!r}")
    if not isinstance(custom.seed, int) or isinstance(custom.seed, bool) or custom.seed < 0:
        raise ValueError(f"custom.seed must be a non-negative integer, got {custom.seed!r}")

    total_batches = custom.inactive_batches + custom.active_batches
    if custom.max_batch_cap is not None and (
        not isinstance(custom.max_batch_cap, int)
        or isinstance(custom.max_batch_cap, bool)
        or custom.max_batch_cap < total_batches
    ):
        raise ValueError(
            f"custom.max_batch_cap ({custom.max_batch_cap!r}) must be an integer >= "
            f"inactive_batches + active_batches ({total_batches})"
        )

    if (
        custom.spectrum_group_structure is not None
        and custom.spectrum_group_structure not in VALID_SPECTRUM_GROUP_STRUCTURES
    ):
        raise ValueError(
            f"Unsupported spectrum_group_structure {custom.spectrum_group_structure!r}; "
            f"expected one of {sorted(VALID_SPECTRUM_GROUP_STRUCTURES)}"
        )

    use_trigger = custom.enable_six_sigma_trigger or (custom.max_batch_cap is not None)
    if use_trigger and custom.max_batch_cap is None:
        raise ValueError(
            "enable_six_sigma_trigger=True requires an explicit max_batch_cap so every run terminates"
        )

    return EigenvalueRunConfig(
        batches=total_batches,
        inactive=custom.inactive_batches,
        particles=custom.particles,
        seed=custom.seed,
        library_name=custom.library_name,
        accuracy_tier=custom.accuracy_tier,
        preset="custom",
        threads=custom.threads,
        keff_trigger_std_dev=ONE_SIGMA_KEFF_THRESHOLD if use_trigger else None,
        trigger_max_batches=custom.max_batch_cap if use_trigger else None,
    )


def resolve_run_config(
    preset: PresetName,
    *,
    custom_input: CustomRunInput | None = None,
    seed: int = 1,
    library_name: str | None = None,
    threads: int | None = None,
    calibration_path: Path = DEFAULT_PRESET_CALIBRATION_PATH,
    timeout_s: float | None = _TIMEOUT_UNSET,
) -> EigenvalueRunConfig:
    """Resolve either a calibrated preset or an explicit custom run into an EigenvalueRunConfig.

    timeout_s: wall-clock limit for the OpenMC process. The default 600.0 s applies to Quick and
    custom runs. Calibrated Standard and High verification runs default to no timeout (None),
    because their predicted runtimes exceed 10 minutes; passing timeout_s explicitly overrides
    the default for any preset (M3-T23).
    """
    timeout_explicit = timeout_s is not _TIMEOUT_UNSET
    if timeout_explicit and timeout_s is not None and not (float(cast(float, timeout_s)) > 0.0):
        raise ValueError(f"timeout_s must be positive or None (no timeout), got {timeout_s!r}")
    explicit_timeout: float | None = cast("float | None", timeout_s) if timeout_explicit else DEFAULT_RUN_TIMEOUT_S
    if preset == "custom":
        if custom_input is None:
            raise ValueError("preset='custom' requires an explicit CustomRunInput")
        custom_cfg = validate_custom_run(custom_input)
        if timeout_explicit:
            custom_cfg = replace(custom_cfg, timeout_s=explicit_timeout)
        return custom_cfg

    resolution = resolve_preset(preset, calibration_path=calibration_path)
    if resolution.status == "calibration_pending" or resolution.budget is None:
        raise PresetCalibrationPendingError(preset, resolution.message)

    b = resolution.budget
    if resolution.requires_six_sigma_trigger:
        # settings.batches is the minimum batch count before OpenMC checks keff_trigger, so use a
        # floor of inactive + MIN_ACTIVE_BATCHES_BEFORE_TRIGGER (never above the nominal budget).
        floor_active = min(b.active_batches, MIN_ACTIVE_BATCHES_BEFORE_TRIGGER)
        total_batches = b.inactive_batches + floor_active
    else:
        total_batches = b.inactive_batches + b.active_batches

    if timeout_explicit:
        effective_timeout = explicit_timeout
    elif preset in NO_DEFAULT_TIMEOUT_PRESETS:
        effective_timeout = None
    else:
        effective_timeout = DEFAULT_RUN_TIMEOUT_S
    return EigenvalueRunConfig(
        batches=total_batches,
        inactive=b.inactive_batches,
        particles=b.particles,
        seed=seed,
        library_name=library_name,
        accuracy_tier=resolution.default_accuracy_tier,
        preset=preset,
        threads=threads,
        keff_trigger_std_dev=ONE_SIGMA_KEFF_THRESHOLD if resolution.requires_six_sigma_trigger else None,
        trigger_max_batches=b.max_batch_cap if resolution.requires_six_sigma_trigger else None,
        timeout_s=effective_timeout,
    )
