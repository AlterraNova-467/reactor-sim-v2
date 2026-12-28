"""Thermal-hydraulics package for Reactor Sim v2 (Milestone 4).

M4-T03 provides the full-core 3D TH mesh and channel map (mesh), power mapping from the
M3 tally summary and statepoint (power_mapping), and explicit TH design input checks
(inputs). No default TH design inputs are defined anywhere in this package.
M4-T04 adds coolant property evaluation for all 10 coolants with explicit validity
handling (coolant_properties).
M4-T10 adds radial fuel and clad conduction with temperature-, burnup- and
porosity-dependent conductivity and an explicit fuel-clad gap conductance model
(conduction, gap).
"""

from physics.thermal_hydraulics.conduction import (
    RadialConductionResult,
    analytic_cylinder_temperature_K,
    solve_pin_radial_conduction,
    solve_triso_multilayer_conduction,
    solve_verification_cylinder_constant_k,
)
from physics.thermal_hydraulics.coolant_properties import (
    BLOCKED_COOLANTS,
    H2O_CROSS_CHECK_BACKEND,
    H2O_PRIMARY_BACKEND,
    SUPPORTED_COOLANTS,
    CoolantPropertyValue,
    CoolantState,
    SaturationNotApplicableError,
    SaturationState,
    T_from_h,
    TemperatureFromEnthalpy,
    UnknownCoolantError,
    coolant_property,
    coolant_validity_ranges,
    enthalpy_reference_temperature_K,
    evaluate_coolant_state,
    resolve_coolant_id,
    saturation_pressure_Pa,
    saturation_properties,
    saturation_temperature_K,
    water_backend_cross_check,
    water_saturation_backend_cross_check,
)
from physics.thermal_hydraulics.gap import (
    GapConductanceResult,
    evaluate_gap_conductance,
    meyer_hardness_zircaloy_Pa,
)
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
    "BLOCKED_COOLANTS",
    "CALCULATION_REQUIRED_INPUTS",
    "H2O_CROSS_CHECK_BACKEND",
    "H2O_PRIMARY_BACKEND",
    "SUPPORTED_COOLANTS",
    "TALLY_NORMALIZATION_RELATIVE_TOLERANCE",
    "CoolantPropertyValue",
    "CoolantState",
    "GapConductanceResult",
    "MappedCellPower",
    "MappedPowerField",
    "MissingTHInputError",
    "PinAxialPower",
    "PowerConservationError",
    "PowerMappingError",
    "RadialConductionResult",
    "SaturationNotApplicableError",
    "SaturationState",
    "THCell",
    "THColumn",
    "THMesh",
    "THMeshError",
    "T_from_h",
    "TemperatureFromEnthalpy",
    "UnknownCoolantError",
    "analytic_cylinder_temperature_K",
    "build_th_mesh",
    "coolant_property",
    "coolant_validity_ranges",
    "enthalpy_reference_temperature_K",
    "evaluate_coolant_state",
    "evaluate_gap_conductance",
    "geometry_type_for_design",
    "load_pin_axial_power_from_statepoint",
    "map_mesh_power",
    "map_pin_power",
    "map_power",
    "margin_status",
    "meyer_hardness_zircaloy_Pa",
    "missing_th_inputs",
    "require_emissivity",
    "require_form_loss_coefficients",
    "require_gap_fill_gas",
    "require_natural_circulation_loop",
    "require_surface_roughness_m",
    "require_th_inputs",
    "resolve_coolant_id",
    "saturation_pressure_Pa",
    "saturation_properties",
    "saturation_temperature_K",
    "solve_pin_radial_conduction",
    "solve_triso_multilayer_conduction",
    "solve_verification_cylinder_constant_k",
    "water_backend_cross_check",
    "water_saturation_backend_cross_check",
]
