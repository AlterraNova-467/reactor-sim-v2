"""Core archetypes package behind the Core Archetype Registry (Section 2.3)."""

from physics.geometry.archetypes.base import (
    CoreArchetype,
    GeometryIssue,
    ViewportPrimitive,
)
from physics.geometry.archetypes.concentric_rings import ConcentricRingsArchetype
from physics.geometry.archetypes.hexagonal_pin_lattice import HexagonalPinLatticeArchetype
from physics.geometry.archetypes.hexagonal_prismatic_block import HexagonalPrismaticBlockArchetype
from physics.geometry.archetypes.pebble_bed import PebbleBedArchetype
from physics.geometry.archetypes.square_pin_lattice import SquarePinLatticeArchetype
from physics.geometry.archetypes.square_prismatic_block import SquarePrismaticBlockArchetype
from physics.geometry.registry import DEFAULT_REGISTRY


def register_builtin_archetypes() -> None:
    """Register all 6 heterogeneous v2.0 MVP archetypes in DEFAULT_REGISTRY."""
    for arch in (
        SquarePinLatticeArchetype(),
        HexagonalPinLatticeArchetype(),
        SquarePrismaticBlockArchetype(),
        HexagonalPrismaticBlockArchetype(),
        PebbleBedArchetype(),
        ConcentricRingsArchetype(),
    ):
        if arch.archetype_id not in DEFAULT_REGISTRY:
            DEFAULT_REGISTRY.register(arch)


register_builtin_archetypes()

__all__ = [
    "ConcentricRingsArchetype",
    "CoreArchetype",
    "GeometryIssue",
    "HexagonalPinLatticeArchetype",
    "HexagonalPrismaticBlockArchetype",
    "PebbleBedArchetype",
    "SquarePinLatticeArchetype",
    "SquarePrismaticBlockArchetype",
    "ViewportPrimitive",
    "register_builtin_archetypes",
]
