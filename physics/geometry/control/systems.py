"""User-defined control systems and reference control states (Section 2.3, M2-T06).

Supports:
- individual_rods
- rod_cluster
- rotating_drum
- cruciform_blade
- burnable_poison_pins
- burnable_poison_coating
- combination

All control elements are defined by the user down to material and geometry.
Insertion positions are strictly bounded by core geometry. Control curve sweeps
(ARO -> ARI worth curves and N-1 shutdown margin) are executed in M3.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

import openmc

from physics.geometry.archetypes.base import GeometryIssue
from physics.geometry.subparts import SubPartLibrary


class ControlType(StrEnum):
    INDIVIDUAL_RODS = "individual_rods"
    ROD_CLUSTER = "rod_cluster"
    ROTATING_DRUM = "rotating_drum"
    CRUCIFORM_BLADE = "cruciform_blade"
    BURNABLE_POISON_PINS = "burnable_poison_pins"
    BURNABLE_POISON_COATING = "burnable_poison_coating"
    COMBINATION = "combination"


class ReferenceControlState(StrEnum):
    ARO = "ARO"
    ARI = "ARI"
    CRITICAL_SEARCH = "critical_search"
    USER_DEFINED_POSITION = "user_defined_position"


class InsertionDirection(StrEnum):
    TOP_ENTRY = "top_entry"
    BOTTOM_ENTRY = "bottom_entry"


@dataclass(frozen=True)
class ControlElementPlacement:
    component_id: str
    x_cm: float
    y_cm: float
    z_bottom_cm: float
    z_top_cm: float
    insertion_fraction: float = 0.0  # 0.0 = ARO (fully withdrawn), 1.0 = ARI (fully inserted)
    drum_angle_deg: float | None = None
    absorber_arc_deg: float | None = None
    blade_span_cm: float | None = None
    blade_thickness_cm: float | None = None
    coating_thickness_cm: float | None = None

    def __post_init__(self) -> None:
        if float(self.z_top_cm) <= float(self.z_bottom_cm):
            raise ValueError(
                f"Control placement {self.component_id!r}: z_top_cm ({self.z_top_cm}) must be > z_bottom_cm ({self.z_bottom_cm})"
            )
        if not (0.0 <= float(self.insertion_fraction) <= 1.0):
            raise ValueError(
                f"Control placement {self.component_id!r}: insertion_fraction must be in [0, 1], got {self.insertion_fraction!r}"
            )
        if self.drum_angle_deg is not None and not (0.0 <= float(self.drum_angle_deg) < 360.0):
            raise ValueError(f"drum_angle_deg must be in [0, 360), got {self.drum_angle_deg!r}")
        if self.absorber_arc_deg is not None and not (0.0 < float(self.absorber_arc_deg) < 360.0):
            raise ValueError(f"absorber_arc_deg must be in (0, 360), got {self.absorber_arc_deg!r}")
        if self.blade_span_cm is not None and float(self.blade_span_cm) <= 0.0:
            raise ValueError("blade_span_cm must be > 0 cm")
        if self.blade_thickness_cm is not None and float(self.blade_thickness_cm) <= 0.0:
            raise ValueError("blade_thickness_cm must be > 0 cm")
        if self.coating_thickness_cm is not None and float(self.coating_thickness_cm) <= 0.0:
            raise ValueError("coating_thickness_cm must be > 0 cm")

    def active_z_bounds(self, insertion_direction: InsertionDirection) -> tuple[float, float]:
        """Axial [z_low, z_high] of the inserted absorber segment for explicit top/bottom entry."""
        if not isinstance(insertion_direction, InsertionDirection):
            raise TypeError(
                f"Explicit InsertionDirection ('top_entry' or 'bottom_entry') is required, got {insertion_direction!r}"
            )
        length = float(self.z_top_cm) - float(self.z_bottom_cm)
        inserted_len = float(self.insertion_fraction) * length
        if insertion_direction == InsertionDirection.TOP_ENTRY:
            return (float(self.z_top_cm) - inserted_len, float(self.z_top_cm))
        return (float(self.z_bottom_cm), float(self.z_bottom_cm) + inserted_len)


@dataclass(frozen=True)
class ControlSystem:
    control_id: str
    control_type: ControlType
    component_ids: tuple[str, ...]
    reference_state: ReferenceControlState
    placements: tuple[ControlElementPlacement, ...]
    core_z_bottom_cm: float
    core_z_top_cm: float
    insertion_direction: InsertionDirection | None = None

    def __post_init__(self) -> None:
        if not self.control_id or not self.control_id.strip():
            raise ValueError("control_id must be non-empty")
        if float(self.core_z_top_cm) <= float(self.core_z_bottom_cm):
            raise ValueError("core_z_top_cm must be > core_z_bottom_cm")

    def validate(self, subparts: SubPartLibrary) -> list[GeometryIssue]:
        issues: list[GeometryIssue] = []
        if not self.component_ids:
            issues.append(GeometryIssue("EMPTY_CONTROL_COMPONENTS", "error", "ControlSystem requires component_ids", self.control_id))
        insertion_types = {
            ControlType.INDIVIDUAL_RODS,
            ControlType.ROD_CLUSTER,
            ControlType.CRUCIFORM_BLADE,
            ControlType.COMBINATION,
        }
        if self.control_type in insertion_types and self.insertion_direction is None:
            issues.append(
                GeometryIssue(
                    "MISSING_INSERTION_DIRECTION",
                    "error",
                    f"ControlSystem {self.control_id!r} ({self.control_type.value}) requires an explicit "
                    f"insertion_direction ('top_entry' or 'bottom_entry')",
                    self.control_id,
                    suggested_fix="Specify insertion_direction as InsertionDirection.TOP_ENTRY or InsertionDirection.BOTTOM_ENTRY",
                    source_basis="M3-T03 (B4): control insertion direction is a user-defined input, never a default",
                )
            )
        for cid in self.component_ids:
            if cid not in subparts:
                issues.append(
                    GeometryIssue("UNKNOWN_CONTROL_SUBPART", "error", f"Unknown control sub-part {cid!r}", self.control_id)
                )
        for idx, p in enumerate(self.placements):
            loc = f"{self.control_id}.placements[{idx}]"
            if p.component_id not in subparts:
                issues.append(
                    GeometryIssue("UNKNOWN_PLACEMENT_SUBPART", "error", f"Unknown placement sub-part {p.component_id!r}", loc)
                )
            if p.z_bottom_cm < self.core_z_bottom_cm or p.z_top_cm > self.core_z_top_cm:
                issues.append(
                    GeometryIssue(
                        "CONTROL_OUT_OF_AXIAL_BOUNDS",
                        "error",
                        f"Placement axial span [{p.z_bottom_cm}, {p.z_top_cm}] exceeds core bounds "
                        f"[{self.core_z_bottom_cm}, {self.core_z_top_cm}] cm",
                        loc,
                        suggested_fix=f"Clamp placement z bounds within [{self.core_z_bottom_cm}, {self.core_z_top_cm}] cm",
                    )
                )
            if self.control_type == ControlType.ROTATING_DRUM and (
                p.drum_angle_deg is None or p.absorber_arc_deg is None
            ):
                issues.append(
                    GeometryIssue(
                        "MISSING_DRUM_PARAMETERS",
                        "error",
                        "Rotating drum placement requires drum_angle_deg and absorber_arc_deg",
                        loc,
                    )
                )
            if self.control_type == ControlType.CRUCIFORM_BLADE and (
                p.blade_span_cm is None or p.blade_thickness_cm is None
            ):
                issues.append(
                    GeometryIssue(
                        "MISSING_BLADE_PARAMETERS",
                        "error",
                        "Cruciform blade placement requires blade_span_cm and blade_thickness_cm",
                        loc,
                    )
                )
            if self.control_type == ControlType.BURNABLE_POISON_COATING and p.coating_thickness_cm is None:
                issues.append(
                    GeometryIssue(
                        "MISSING_COATING_THICKNESS",
                        "error",
                        "Burnable poison coating requires coating_thickness_cm > 0",
                        loc,
                    )
                )
        return issues

    def build_openmc_cells(
        self,
        subparts: SubPartLibrary,
        materials: dict[str, openmc.Material],
    ) -> list[openmc.Cell]:
        """Build OpenMC Cells for each active control placement at its reference state."""
        issues = self.validate(subparts)
        if issues:
            raise ValueError("; ".join(i.message for i in issues))

        cells: list[openmc.Cell] = []
        for idx, p in enumerate(self.placements):
            part = subparts.require(p.component_id)
            mat = materials.get(part.material_id) if part.material_id is not None else None

            if self.control_type == ControlType.CRUCIFORM_BLADE:
                assert p.blade_span_cm is not None and p.blade_thickness_cm is not None
                assert self.insertion_direction is not None
                z_lo, z_hi = p.active_z_bounds(self.insertion_direction)
                if z_hi <= z_lo:
                    continue
                hs = 0.5 * float(p.blade_span_cm)
                ht = 0.5 * float(p.blade_thickness_cm)
                arm_x = (
                    +openmc.XPlane(x0=p.x_cm - hs)
                    & -openmc.XPlane(x0=p.x_cm + hs)
                    & +openmc.YPlane(y0=p.y_cm - ht)
                    & -openmc.YPlane(y0=p.y_cm + ht)
                )
                arm_y = (
                    +openmc.XPlane(x0=p.x_cm - ht)
                    & -openmc.XPlane(x0=p.x_cm + ht)
                    & +openmc.YPlane(y0=p.y_cm - hs)
                    & -openmc.YPlane(y0=p.y_cm + hs)
                )
                region = (arm_x | arm_y) & +openmc.ZPlane(z0=z_lo) & -openmc.ZPlane(z0=z_hi)
                cells.append(openmc.Cell(name=f"{self.control_id}_blade_{idx}", fill=mat, region=region))

            elif self.control_type == ControlType.ROTATING_DRUM:
                assert p.drum_angle_deg is not None and p.absorber_arc_deg is not None
                r_drum = part.shape.bounding_radius_cm()
                cyl = openmc.ZCylinder(x0=p.x_cm, y0=p.y_cm, r=r_drum)
                # Define absorber angular sector using two normal planes passing through (x_cm, y_cm)
                theta_start = math.radians(float(p.drum_angle_deg))
                theta_end = math.radians(float(p.drum_angle_deg) + float(p.absorber_arc_deg))
                p1 = openmc.Plane(
                    a=-math.sin(theta_start),
                    b=math.cos(theta_start),
                    c=0.0,
                    d=-math.sin(theta_start) * p.x_cm + math.cos(theta_start) * p.y_cm,
                )
                p2 = openmc.Plane(
                    a=math.sin(theta_end),
                    b=-math.cos(theta_end),
                    c=0.0,
                    d=math.sin(theta_end) * p.x_cm - math.cos(theta_end) * p.y_cm,
                )
                sector = (+p1 & +p2) if float(p.absorber_arc_deg) <= 180.0 else (+p1 | +p2)
                region = (
                    -cyl
                    & sector
                    & +openmc.ZPlane(z0=float(p.z_bottom_cm))
                    & -openmc.ZPlane(z0=float(p.z_top_cm))
                )
                cells.append(openmc.Cell(name=f"{self.control_id}_drum_{idx}", fill=mat, region=region))

            elif self.control_type == ControlType.BURNABLE_POISON_COATING:
                assert p.coating_thickness_cm is not None
                r_in = part.shape.bounding_radius_cm()
                r_out = r_in + float(p.coating_thickness_cm)
                c_in = openmc.ZCylinder(x0=p.x_cm, y0=p.y_cm, r=r_in)
                c_out = openmc.ZCylinder(x0=p.x_cm, y0=p.y_cm, r=r_out)
                region = (
                    +c_in
                    & -c_out
                    & +openmc.ZPlane(z0=float(p.z_bottom_cm))
                    & -openmc.ZPlane(z0=float(p.z_top_cm))
                )
                cells.append(openmc.Cell(name=f"{self.control_id}_coating_{idx}", fill=mat, region=region))

            else:
                # individual_rods, rod_cluster, burnable_poison_pins, combination
                z_lo, z_hi = (
                    (float(p.z_bottom_cm), float(p.z_top_cm))
                    if self.control_type == ControlType.BURNABLE_POISON_PINS
                    else p.active_z_bounds(self.insertion_direction)
                )
                if z_hi <= z_lo:
                    continue
                region = part.shape.build_openmc_region(center_xy=(p.x_cm, p.y_cm), z_bounds=(z_lo, z_hi))
                cells.append(openmc.Cell(name=f"{self.control_id}_elem_{idx}", fill=mat, region=region))

        return cells

    def to_design_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "control_id": self.control_id,
            "control_type": self.control_type.value,
            "component_ids": list(self.component_ids),
            "reference_state": self.reference_state.value,
        }
        if self.insertion_direction is not None:
            out["insertion_direction"] = self.insertion_direction.value
        return out
