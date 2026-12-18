"""Ordered, non-overlapping user-defined radial layers out to the external building (M2-T07).

Roles match design.schema.json:
- reflector
- core_barrel
- downcomer
- pressure_vessel
- thermal_shield
- biological_shield
- building_structure
- user_defined

Each layer constructs an identifiable annular OpenMC Cell bounded by shared
ZCylinders so M5 neutron/photon flux and dose-rate tallies attach directly
without geometry rework.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import openmc

from physics.geometry.archetypes.base import GeometryIssue


class RadialLayerRole(StrEnum):
    REFLECTOR = "reflector"
    CORE_BARREL = "core_barrel"
    DOWNCOMER = "downcomer"
    PRESSURE_VESSEL = "pressure_vessel"
    THERMAL_SHIELD = "thermal_shield"
    BIOLOGICAL_SHIELD = "biological_shield"
    BUILDING_STRUCTURE = "building_structure"
    USER_DEFINED = "user_defined"


@dataclass(frozen=True)
class RadialLayer:
    layer_id: str
    role: RadialLayerRole
    inner_radius_cm: float
    outer_radius_cm: float
    material_id: str | None = None

    def __post_init__(self) -> None:
        if not self.layer_id or not self.layer_id.strip():
            raise ValueError("RadialLayer layer_id must be non-empty")
        r_in = float(self.inner_radius_cm)
        r_out = float(self.outer_radius_cm)
        if not (math.isfinite(r_in) and math.isfinite(r_out)):
            raise ValueError("RadialLayer radii must be finite numbers in cm")
        if r_in < 0.0:
            raise ValueError(f"RadialLayer {self.layer_id!r}: inner_radius_cm must be >= 0, got {r_in}")
        if r_out <= r_in:
            raise ValueError(
                f"RadialLayer {self.layer_id!r}: outer_radius_cm ({r_out}) must be > inner_radius_cm ({r_in})"
            )

    @property
    def thickness_cm(self) -> float:
        return float(self.outer_radius_cm) - float(self.inner_radius_cm)

    def to_design_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "layer_id": self.layer_id,
            "role": self.role.value,
            "inner_radius_cm": float(self.inner_radius_cm),
            "outer_radius_cm": float(self.outer_radius_cm),
        }
        if self.material_id is not None:
            out["material_id"] = self.material_id
        return out


@dataclass(frozen=True)
class RadialLayerStack:
    core_outer_radius_cm: float
    layers: tuple[RadialLayer, ...]
    tolerance_cm: float = 1e-6

    def __post_init__(self) -> None:
        if float(self.core_outer_radius_cm) <= 0.0:
            raise ValueError("core_outer_radius_cm must be > 0 cm")

    @property
    def outermost_radius_cm(self) -> float:
        if not self.layers:
            return float(self.core_outer_radius_cm)
        return max(layer.outer_radius_cm for layer in self.layers)

    def validate(self) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        seen: set[str] = set()
        for layer in self.layers:
            if layer.layer_id in seen:
                issues.append(
                    GeometryIssue("DUPLICATE_RADIAL_LAYER", "error", f"Duplicate radial layer_id {layer.layer_id!r}", layer.layer_id)
                )
            seen.add(layer.layer_id)

        if not self.layers:
            return issues

        # Layers must be provided in strictly increasing radial order without overlap
        if self.layers[0].inner_radius_cm < self.core_outer_radius_cm - self.tolerance_cm:
            issues.append(
                GeometryIssue(
                    "RADIAL_OVERLAP_WITH_CORE",
                    "error",
                    f"Innermost radial layer {self.layers[0].layer_id!r} starts at {self.layers[0].inner_radius_cm} cm "
                    f"inside core outer radius {self.core_outer_radius_cm} cm",
                    self.layers[0].layer_id,
                    suggested_fix=f"Set {self.layers[0].layer_id}.inner_radius_cm >= {self.core_outer_radius_cm} cm",
                )
            )

        for prev, cur in itertools.pairwise(self.layers):
            if cur.inner_radius_cm < prev.outer_radius_cm - self.tolerance_cm:
                issues.append(
                    GeometryIssue(
                        "RADIAL_LAYER_OVERLAP",
                        "error",
                        f"Radial overlap between {prev.layer_id!r} (r_out={prev.outer_radius_cm} cm) "
                        f"and {cur.layer_id!r} (r_in={cur.inner_radius_cm} cm)",
                        f"{prev.layer_id}->{cur.layer_id}",
                        suggested_fix=f"Set {cur.layer_id}.inner_radius_cm >= {prev.outer_radius_cm} cm",
                    )
                )
            elif cur.inner_radius_cm > prev.outer_radius_cm + self.tolerance_cm:
                issues.append(
                    GeometryIssue(
                        "RADIAL_LAYER_GAP",
                        "warning",
                        f"Unfilled radial gap ({cur.inner_radius_cm - prev.outer_radius_cm:.4f} cm) between "
                        f"{prev.layer_id!r} and {cur.layer_id!r}",
                        f"{prev.layer_id}->{cur.layer_id}",
                        suggested_fix=f"Close gap by setting {cur.layer_id}.inner_radius_cm = {prev.outer_radius_cm} cm or add an explicit layer",
                    )
                )
        return issues

    def build_openmc_radial_cells(
        self,
        z_bottom_cm: float,
        z_top_cm: float,
        materials: dict[str, openmc.Material],
        outer_boundary_type: str = "vacuum",
    ) -> dict[str, openmc.Cell]:
        """Build ordered annular OpenMC cells keyed by layer_id (ready for M5 shielding/dose tallies)."""
        errors = [i for i in self.validate() if i.severity == "error"]
        if errors:
            raise ValueError("; ".join(e.message for e in errors))
        if float(z_top_cm) <= float(z_bottom_cm):
            raise ValueError("z_top_cm must be > z_bottom_cm")

        z_bot = openmc.ZPlane(z0=float(z_bottom_cm), boundary_type=outer_boundary_type)
        z_top = openmc.ZPlane(z0=float(z_top_cm), boundary_type=outer_boundary_type)
        axial_band = +z_bot & -z_top

        cells: dict[str, openmc.Cell] = {}
        for idx, layer in enumerate(self.layers):
            is_outermost = idx == len(self.layers) - 1
            c_in = openmc.ZCylinder(r=float(layer.inner_radius_cm))
            c_out = openmc.ZCylinder(
                r=float(layer.outer_radius_cm),
                boundary_type=outer_boundary_type if is_outermost else "transmission",
            )
            mat = materials.get(layer.material_id) if layer.material_id is not None else None
            cells[layer.layer_id] = openmc.Cell(
                name=f"radial_{layer.role.value}_{layer.layer_id}",
                fill=mat,
                region=+c_in & -c_out & axial_band,
            )
        return cells

    def tally_radial_bins_cm(self) -> list[float]:
        """Return monotonic radial bin edges (cm) out to the external building for M5 flux/dose heatmaps."""
        edges = [0.0, float(self.core_outer_radius_cm)]
        for layer in self.layers:
            if layer.inner_radius_cm > edges[-1] + self.tolerance_cm:
                edges.append(float(layer.inner_radius_cm))
            edges.append(float(layer.outer_radius_cm))
        return edges
