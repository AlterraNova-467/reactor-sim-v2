"""Power conversion, calculated MWt bounds (M4-T16) and MWt-to-MWe cycles (M4-T17)."""

from physics.coupling.mwt_eval import (
    COUPLING_ONE_WAY,
    COUPLING_TWO_WAY,
    DEFAULT_COUPLING_MODE,
)
from physics.power_conversion.combined_cycle import solve_combined_cycle
from physics.power_conversion.errors import (
    CoolPropUnavailableError,
    CycleBalanceError,
    CycleSelectionError,
    EfficiencySourceUnavailableError,
    IncompatibleCycleFluidError,
    MissingPowerConversionInputError,
    PowerConversionError,
    SecondLawViolationError,
)
from physics.power_conversion.mwt_bounds import (
    MWT_BOUNDS_ID,
    MWT_SELECTION_OPERATING,
    MWT_SELECTION_SAFE,
    MWtBoundError,
    MWtOverrideError,
    MWtSelectionError,
    calculate_mwt_bounds,
    reject_user_mwt_override,
    select_coupling_mode,
    select_mwt_bound,
    select_mwt_mode,
)
from physics.power_conversion.selection import (
    select_combined_cycle_fluids,
    select_cycle_and_fluid,
    select_thermodynamic_cycle,
    select_working_fluid,
    supported_cycles,
)
from physics.power_conversion.solver import (
    BALANCE_RELATIVE_TOLERANCE,
    RESULT_FILENAME,
    solve_power_conversion,
)

__all__ = [
    "BALANCE_RELATIVE_TOLERANCE",
    "COUPLING_ONE_WAY",
    "COUPLING_TWO_WAY",
    "DEFAULT_COUPLING_MODE",
    "MWT_BOUNDS_ID",
    "MWT_SELECTION_OPERATING",
    "MWT_SELECTION_SAFE",
    "RESULT_FILENAME",
    "CoolPropUnavailableError",
    "CycleBalanceError",
    "CycleSelectionError",
    "EfficiencySourceUnavailableError",
    "IncompatibleCycleFluidError",
    "MWtBoundError",
    "MWtOverrideError",
    "MWtSelectionError",
    "MissingPowerConversionInputError",
    "PowerConversionError",
    "SecondLawViolationError",
    "calculate_mwt_bounds",
    "reject_user_mwt_override",
    "select_combined_cycle_fluids",
    "select_coupling_mode",
    "select_cycle_and_fluid",
    "select_mwt_bound",
    "select_mwt_mode",
    "select_thermodynamic_cycle",
    "select_working_fluid",
    "solve_combined_cycle",
    "solve_power_conversion",
    "supported_cycles",
]
