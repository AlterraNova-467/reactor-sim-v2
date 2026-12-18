"""Ordered pre-run gate registry (M3-T05)."""

from physics.prerun.registry import (
    BlankCellRule,
    GeometryOverlapAndRegionsRule,
    MissingMaterialsRule,
    PreRunBlockedError,
    PreRunCheckContext,
    PreRunFinding,
    PreRunGateRegistry,
    PreRunGateReport,
    PreRunRule,
    ThermalScatteringSabRule,
    build_default_prerun_registry,
    build_prerun_context,
    launch_gated_openmc_model_build,
    run_prerun_gate,
)

__all__ = [
    "BlankCellRule",
    "GeometryOverlapAndRegionsRule",
    "MissingMaterialsRule",
    "PreRunBlockedError",
    "PreRunCheckContext",
    "PreRunFinding",
    "PreRunGateRegistry",
    "PreRunGateReport",
    "PreRunRule",
    "ThermalScatteringSabRule",
    "build_default_prerun_registry",
    "build_prerun_context",
    "launch_gated_openmc_model_build",
    "run_prerun_gate",
]
