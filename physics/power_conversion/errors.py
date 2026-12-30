"""Blocking errors for M4-T17 power conversion."""

from __future__ import annotations

from collections.abc import Iterable


class PowerConversionError(ValueError):
    """Raised when a power-conversion calculation cannot proceed without inventing inputs."""


class CycleSelectionError(PowerConversionError):
    """Raised when the thermodynamic cycle or working fluid selection is invalid."""


class IncompatibleCycleFluidError(CycleSelectionError):
    """Raised when the working fluid is incompatible with the selected cycle."""


class MissingPowerConversionInputError(PowerConversionError):
    """Raised when a required efficiency, loss, or state input is absent."""

    def __init__(self, calculation: str, missing_fields: Iterable[str]) -> None:
        self.calculation = calculation
        self.missing_fields = tuple(missing_fields)
        listed = ", ".join(self.missing_fields)
        super().__init__(
            f"MissingPowerConversionInputError: calculation {calculation!r} is blocked "
            f"because required explicit inputs are missing: {listed}. "
            "Missing efficiencies, pressure drops, pinch values and losses are never defaulted."
        )


class EfficiencySourceUnavailableError(PowerConversionError):
    """Raised when a cited efficiency-scaling source cannot be evaluated."""


class CycleFluidOutOfRangeError(PowerConversionError):
    """Raised when a cycle-fluid state leaves a cited CoolProp validity fence."""

    def __init__(self, message: str, *, payload: dict[str, object] | None = None) -> None:
        self.payload = dict(payload or {})
        super().__init__(message)


class OrcConstraintError(PowerConversionError):
    """Raised when an ORC Rankine constraint is violated and the solve must stop."""

    def __init__(self, message: str, *, payload: dict[str, object] | None = None) -> None:
        self.payload = dict(payload or {})
        super().__init__(message)


class CoolPropUnavailableError(RuntimeError):
    """Raised when CoolProp 8.1.0 is required but cannot be imported."""


class CycleBalanceError(PowerConversionError):
    """Raised when mass or energy balances fail to close within the numerical tolerance."""


class SecondLawViolationError(PowerConversionError):
    """Raised when a heat exchanger temperature cross or impossible state is found."""

    def __init__(self, message: str, *, payload: dict[str, object] | None = None) -> None:
        self.payload = dict(payload or {})
        super().__init__(message)


class HeatCapacityLimitError(PowerConversionError):
    """Raised when a heat exchanger cannot transfer the requested heat within capacity limits."""
