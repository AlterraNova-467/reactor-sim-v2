"""OpenMC 3D neutronics model builder, eigenvalue runner, and solver controls (Milestone 3)."""

from physics.neutronics.entropy import (
    PROPOSED_SHANNON_ENTROPY_CRITERION,
    ShannonEntropyAssessment,
    ShannonEntropyCriterion,
    evaluate_shannon_entropy_convergence,
)
from physics.neutronics.library import NuclearDataSelection, select_nuclear_data_library
from physics.neutronics.materials_builder import BuiltMaterialRecord, build_openmc_material
from physics.neutronics.model_builder import (
    ModelBuildResult,
    build_full_core_openmc_model,
    collect_referenced_material_ids,
)
from physics.neutronics.presets import (
    DEFAULT_PRESET_CALIBRATION_PATH,
    RUNTIME_TARGETS_SECONDS,
    VALID_SPECTRUM_GROUP_STRUCTURES,
    CalibratedPresetBudget,
    CustomRunInput,
    PresetCalibrationPendingError,
    PresetResolution,
    load_preset_calibration_record,
    resolve_preset,
    resolve_run_config,
    validate_custom_run,
)
from physics.neutronics.runner import (
    EigenvalueRunConfig,
    EigenvalueRunResult,
    WakeLockGuard,
    classify_openmc_failure,
    run_openmc_eigenvalue,
)
from physics.neutronics.verification import (
    ONE_SIGMA_KEFF_THRESHOLD,
    SIX_SIGMA_KEFF_LIMIT,
    TriggerSettings,
    VerificationAssessment,
    build_keff_trigger_settings,
    evaluate_verification,
    format_keff_display,
    supported_keff_decimal_places,
)

__all__ = [
    "DEFAULT_PRESET_CALIBRATION_PATH",
    "ONE_SIGMA_KEFF_THRESHOLD",
    "PROPOSED_SHANNON_ENTROPY_CRITERION",
    "RUNTIME_TARGETS_SECONDS",
    "SIX_SIGMA_KEFF_LIMIT",
    "VALID_SPECTRUM_GROUP_STRUCTURES",
    "BuiltMaterialRecord",
    "CalibratedPresetBudget",
    "CustomRunInput",
    "EigenvalueRunConfig",
    "EigenvalueRunResult",
    "ModelBuildResult",
    "NuclearDataSelection",
    "PresetCalibrationPendingError",
    "PresetResolution",
    "ShannonEntropyAssessment",
    "ShannonEntropyCriterion",
    "TriggerSettings",
    "VerificationAssessment",
    "WakeLockGuard",
    "build_full_core_openmc_model",
    "build_keff_trigger_settings",
    "build_openmc_material",
    "classify_openmc_failure",
    "collect_referenced_material_ids",
    "evaluate_shannon_entropy_convergence",
    "evaluate_verification",
    "format_keff_display",
    "load_preset_calibration_record",
    "resolve_preset",
    "resolve_run_config",
    "run_openmc_eigenvalue",
    "select_nuclear_data_library",
    "supported_keff_decimal_places",
    "validate_custom_run",
]
