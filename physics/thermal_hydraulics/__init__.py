"""Thermal-hydraulics package for Reactor Sim v2 (Milestone 4).

M4-T03 provides the full-core 3D TH mesh and channel map (mesh), power mapping from the
M3 tally summary and statepoint (power_mapping), and explicit TH design input checks
(inputs). No default TH design inputs are defined anywhere in this package.
"""

from physics.thermal_hydraulics.inputs import (
    CALCULATION_REQUIRED_INPUTS,
    MissingTHInputError,
    missing_th_inputs,
    require_emissivity,
    require_form_loss_coefficients,
    require_gap_fill_gas,
    require_natural_circulation_loop,
    require_surface_roughness_m,
    require_th_inputs,
)
from physics.thermal_hydraulics.mesh import (
    THCell,
    THColumn,
    THMesh,
    THMeshError,
    build_th_mesh,
    geometry_type_for_design,
)
from physics.thermal_hydraulics.power_mapping import (
    TALLY_NORMALIZATION_RELATIVE_TOLERANCE,
    MappedCellPower,
    MappedPowerField,
    PinAxialPower,
    PowerConservationError,
    PowerMappingError,
    load_pin_axial_power_from_statepoint,
    map_mesh_power,
    map_pin_power,
    map_power,
    margin_status,
)

__all__ = [
    "CALCULATION_REQUIRED_INPUTS",
    "TALLY_NORMALIZATION_RELATIVE_TOLERANCE",
    "MappedCellPower",
    "MappedPowerField",
    "MissingTHInputError",
    "PinAxialPower",
    "PowerConservationError",
    "PowerMappingError",
    "THCell",
    "THColumn",
    "THMesh",
    "THMeshError",
    "build_th_mesh",
    "geometry_type_for_design",
    "load_pin_axial_power_from_statepoint",
    "map_mesh_power",
    "map_pin_power",
    "map_power",
    "margin_status",
    "missing_th_inputs",
    "require_emissivity",
    "require_form_loss_coefficients",
    "require_gap_fill_gas",
    "require_natural_circulation_loop",
    "require_surface_roughness_m",
    "require_th_inputs",
]
