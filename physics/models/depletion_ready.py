"""Depletion-ready data model and reserved SolverAdapter slot validators.

Strictly optional in v2.0 MVP (Section 2.5 Later). Contains zero placeholder
physics values and zero fake future solver stubs.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

DepletionChain = Literal["pwr", "sfr", "casl"]
ALLOWED_CHAINS: frozenset[str] = frozenset({"pwr", "sfr", "casl"})

# v2.0 ships no 3D turbulent CFD solver. An omitted per-run toggle therefore
# ignores the reserved CFD SolverAdapter slot so full-core 3D TH does not
# depend on CFD. This is a run-control default, not a physics value.
DEFAULT_CFD_IGNORE_TOGGLE = True

# Reserved SolverAdapter implementations registered in v2.0. The mapping stays
# empty: no placeholder, dummy, or stub CFD solver is inserted.
_RESERVED_SOLVER_ADAPTERS: dict[str, Any] = {}


@dataclass(frozen=True)
class BurnupStep:
    """Single depletion power-history step (SI power in W, duration in days)."""

    duration_days: float
    power_w: float

    def __post_init__(self) -> None:
        if isinstance(self.duration_days, bool) or self.duration_days <= 0.0:
            raise ValueError("duration_days must be a positive number")
        if isinstance(self.power_w, bool) or self.power_w < 0.0:
            raise ValueError("power_w must be a non-negative number")

    def to_dict(self) -> dict[str, float]:
        return {
            "duration_days": float(self.duration_days),
            "power_w": float(self.power_w),
        }


@dataclass(frozen=True)
class DepletionConfig:
    """Optional depletion-ready configuration slot for future burnup execution."""

    enabled: bool = False
    chain: DepletionChain | None = None
    burnup_steps: tuple[BurnupStep, ...] = ()
    track_nuclide_inventory: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise TypeError("enabled must be a boolean")
        if not isinstance(self.track_nuclide_inventory, bool):
            raise TypeError("track_nuclide_inventory must be a boolean")
        if self.chain is not None and self.chain not in ALLOWED_CHAINS:
            raise ValueError(f"unsupported depletion chain: {self.chain!r}")
        if self.enabled and self.chain is None:
            raise ValueError("depletion chain is required when depletion is enabled")

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "enabled": self.enabled,
            "track_nuclide_inventory": self.track_nuclide_inventory,
        }
        if self.chain is not None:
            out["chain"] = self.chain
        if self.burnup_steps:
            out["burnup_steps"] = [step.to_dict() for step in self.burnup_steps]
        return out


@dataclass(frozen=True)
class SolverAdapterSlot:
    """Reserved SolverAdapter slot configuration with per-run ignore toggle."""

    adapter_id: str
    ignore_for_run: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.adapter_id, str) or not self.adapter_id.strip():
            raise ValueError("adapter_id must be a non-empty string")
        if not isinstance(self.ignore_for_run, bool):
            raise TypeError("ignore_for_run must be a boolean")

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter_id": self.adapter_id,
            "ignore": self.ignore_for_run,
        }


def parse_depletion_config(raw: dict[str, Any] | None) -> DepletionConfig | None:
    """Parse and validate an optional depletion-ready block from a design document."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("depletion block must be an object")

    for k, v in raw.items():
        if v is None:
            raise ValueError(f"null placeholder not allowed for depletion.{k}")

    enabled = raw.get("enabled", False)
    chain = raw.get("chain")
    track_nuclide_inventory = raw.get("track_nuclide_inventory", False)

    raw_steps = raw.get("burnup_steps", [])
    if not isinstance(raw_steps, list):
        raise TypeError("burnup_steps must be a list")

    steps: list[BurnupStep] = []
    for idx, item in enumerate(raw_steps):
        if not isinstance(item, dict):
            raise TypeError(f"burnup_steps[{idx}] must be an object")
        if "duration_days" not in item or "power_w" not in item:
            raise ValueError(f"burnup_steps[{idx}] requires duration_days and power_w")
        if item["duration_days"] is None or item["power_w"] is None:
            raise ValueError(f"null placeholder not allowed in burnup_steps[{idx}]")
        steps.append(
            BurnupStep(
                duration_days=float(item["duration_days"]),
                power_w=float(item["power_w"]),
            )
        )

    return DepletionConfig(
        enabled=enabled,
        chain=chain,
        burnup_steps=tuple(steps),
        track_nuclide_inventory=track_nuclide_inventory,
    )


def parse_solver_adapter_slot(raw: dict[str, Any] | None) -> SolverAdapterSlot | None:
    """Parse and validate an optional reserved SolverAdapter slot block."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise TypeError("solver_adapter block must be an object")
    for k, v in raw.items():
        if v is None:
            raise ValueError(f"null placeholder not allowed for solver_adapter.{k}")
    if "adapter_id" not in raw:
        raise ValueError("solver_adapter requires adapter_id")

    ignore_flag = raw.get("ignore_for_run", raw.get("ignore", False))
    if not isinstance(ignore_flag, bool):
        raise TypeError("ignore_for_run must be a boolean")
    return SolverAdapterSlot(
        adapter_id=raw["adapter_id"],
        ignore_for_run=ignore_flag,
    )


def parse_cfd_ignore_toggle(raw: Any) -> bool:
    """Validate an explicit per-run CFD ignore toggle. Non-booleans are rejected."""
    if not isinstance(raw, bool):
        raise TypeError("cfd_ignore_toggle must be a boolean")
    return raw


def resolve_cfd_ignore_toggle(
    explicit: bool | None = None,
    design: Mapping[str, Any] | None = None,
) -> tuple[bool, str]:
    """Resolve the per-run CFD ignore toggle from worker inputs or the design.

    Precedence: explicit TH / worker input, then
    ``design.thermal_hydraulics.cfd_ignore_toggle``, then the v2.0 default
    ``True`` (reserved CFD slot ignored). Null placeholders are rejected.
    """
    if explicit is not None:
        return parse_cfd_ignore_toggle(explicit), "th_solve_inputs"
    if isinstance(design, Mapping):
        thermal_hydraulics = design.get("thermal_hydraulics")
        if isinstance(thermal_hydraulics, Mapping) and "cfd_ignore_toggle" in thermal_hydraulics:
            raw = thermal_hydraulics["cfd_ignore_toggle"]
            if raw is None:
                raise ValueError(
                    "null placeholder not allowed for thermal_hydraulics.cfd_ignore_toggle"
                )
            return (
                parse_cfd_ignore_toggle(raw),
                "design.thermal_hydraulics.cfd_ignore_toggle",
            )
    return DEFAULT_CFD_IGNORE_TOGGLE, "v2_default_reserved_cfd_slot_ignored"


def reserved_solver_adapter_ids() -> tuple[str, ...]:
    """Return adapter IDs registered in the reserved v2.0 SolverAdapter slot."""
    return tuple(sorted(_RESERVED_SOLVER_ADAPTERS))


def reserved_cfd_solver_registered() -> bool:
    """v2.0 ships no CFD solver; the reserved slot contains no CFD implementation."""
    return False


def reserved_slot_contains_placeholder_solver() -> bool:
    """The reserved slot holds the interface only; no placeholder solver is stored."""
    return bool(_RESERVED_SOLVER_ADAPTERS)
