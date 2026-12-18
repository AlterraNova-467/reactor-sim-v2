"""Mathematical overlap rules and pre-run geometry checks (Sections 0.2 and 2.3, M2-T10)."""

from physics.geometry.checks.overlap_rules import (
    PreRunGeometryReport,
    check_block_channel_web_clearances,
    check_concentric_pin_rules,
    check_lattice_coolant_clearance,
    check_missing_materials,
    run_prerun_geometry_checks,
)

__all__ = [
    "PreRunGeometryReport",
    "check_block_channel_web_clearances",
    "check_concentric_pin_rules",
    "check_lattice_coolant_clearance",
    "check_missing_materials",
    "run_prerun_geometry_checks",
]
