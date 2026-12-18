"""Unit tests for the Core Archetype Registry interface (M2-T03)."""

from __future__ import annotations

from typing import Any

import openmc
import pytest

from physics.geometry.archetypes.base import (
    CoreArchetype,
    GeometryIssue,
    ViewportPrimitive,
)
from physics.geometry.registry import (
    CoreArchetypeRegistry,
    HomogeneousCoreForbiddenError,
    UnregisteredArchetypeError,
)
from physics.geometry.subparts import SubPartLibrary


class _DemoHeterogeneousArchetype(CoreArchetype):
    archetype_id = "demo_heterogeneous_msr"
    display_name = "Demo Heterogeneous MSR Channel Core"

    def parameter_schema(self) -> dict[str, Any]:
        return {"type": "object", "required": ["pitch_cm"]}

    def validate_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[GeometryIssue]:
        return []

    def build_openmc_geometry(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> openmc.Geometry:
        sphere = openmc.Sphere(r=10.0, boundary_type="vacuum")
        cell = openmc.Cell(region=-sphere)
        return openmc.Geometry([cell])

    def viewport_primitives(
        self,
        config: dict[str, Any],
        subparts: SubPartLibrary,
    ) -> list[ViewportPrimitive]:
        return [
            ViewportPrimitive(
                primitive_id="demo_0",
                kind="cylinder",
                center_cm=(0.0, 0.0, 0.0),
                dimensions_cm={"radius_cm": 5.0, "height_cm": 10.0},
            )
        ]


class _ForbiddenHomogeneousArchetype(_DemoHeterogeneousArchetype):
    archetype_id = "homogeneous_core"
    display_name = "Homogeneous Core"


def test_registry_registers_and_resolves_interface() -> None:
    reg = CoreArchetypeRegistry()
    arch = _DemoHeterogeneousArchetype()
    reg.register(arch)
    assert "demo_heterogeneous_msr" in reg
    resolved = reg.get("demo_heterogeneous_msr")
    assert resolved is arch
    assert resolved.parameter_schema()["type"] == "object"
    assert resolved.validate_geometry({}, SubPartLibrary()) == []
    assert isinstance(resolved.build_openmc_geometry({}, SubPartLibrary(), {}), openmc.Geometry)
    assert len(resolved.viewport_primitives({}, SubPartLibrary())) == 1


def test_registry_forbids_homogeneous_cores() -> None:
    reg = CoreArchetypeRegistry()
    with pytest.raises(HomogeneousCoreForbiddenError):
        reg.register(_ForbiddenHomogeneousArchetype())
    with pytest.raises(HomogeneousCoreForbiddenError):
        reg.get("homogeneous")
    with pytest.raises(HomogeneousCoreForbiddenError):
        reg.get("homogenized_slab")


def test_registry_rejects_unregistered_and_duplicate_ids() -> None:
    reg = CoreArchetypeRegistry()
    with pytest.raises(UnregisteredArchetypeError):
        reg.get("nonexistent_archetype")

    arch = _DemoHeterogeneousArchetype()
    reg.register(arch)
    with pytest.raises(ValueError, match="already registered"):
        reg.register(arch)
