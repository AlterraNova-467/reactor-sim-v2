"""Base interface for all core archetypes in the Core Archetype Registry (Section 2.3).

Each archetype implements one common interface:
- parameter_schema(): JSON-Schema dict describing user-supplied archetype parameters
- validate_geometry(): geometric validation rules returning structured diagnostics
- build_openmc_geometry(): constructs a 3D heterogeneous openmc.Geometry from user sub-parts
- viewport_primitives(): returns 2D/3D viewport render descriptors (no homogenization)
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import openmc

from physics.geometry.subparts import SubPartLibrary


@dataclass(frozen=True)
class GeometryIssue:
    code: str
    severity: str  # "error" or "warning"
    message: str
    location: str = ""
    suggested_fix: str = ""
    source_basis: str = ""


@dataclass(frozen=True)
class ViewportPrimitive:
    """Renderer-agnostic 2D/3D viewport descriptor for an archetype element."""

    primitive_id: str
    kind: str  # "cylinder", "annulus", "box", "hex_prism", "sphere", "blank_cell"
    center_cm: tuple[float, float, float]
    dimensions_cm: dict[str, float]
    material_id: str | None = None
    is_blank_cell: bool = False
    label: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)


class CoreArchetype(ABC):
    """Single interface implemented by every registered reactor core archetype."""

    archetype_id: str
    display_name: str

    @abstractmethod
    def parameter_schema(self) -> dict[str, Any]:
        """JSON Schema describing required/optional user parameters for this archetype."""

    @abstractmethod
    def validate_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[GeometryIssue]:
        """Validate archetype parameters and sub-part references. Empty list means valid."""

    @abstractmethod
    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        """Build a full 3D heterogeneous OpenMC geometry from user-defined sub-parts only."""

    @abstractmethod
    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        """Produce 2D/3D viewport descriptors, including blank-cell indicators."""
