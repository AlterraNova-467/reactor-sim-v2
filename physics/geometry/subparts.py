"""Bottom-up modular sub-part model (Sections 0.9 and 2.3).

Every sub-part is created by the user in their design file. Zero built-in,
pre-defined, or template sub-parts exist anywhere in this module.

Containment and vessel-internals records are not stored in hierarchy.sub_parts.
They live in hierarchy.plant_subparts and are loaded by
physics.geometry.plant_subparts. SubPartLibrary continues to read only
hierarchy.sub_parts, so core OpenMC geometry export is unchanged.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from physics.geometry.shapes import AnnularShape, ShapeInterface, shape_from_dict

COMPONENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")

# Keys that represent coordinates/positions or angles rather than positive lengths.
SIGNED_COORDINATE_KEYS = frozenset(
    {
        "x_cm",
        "y_cm",
        "z_cm",
        "x0_cm",
        "y0_cm",
        "z0_cm",
        "z_bottom_cm",
        "z_top_cm",
        "rotation_deg",
        "angle_deg",
        "seed",
    }
)


class SubPartKind(StrEnum):
    FUEL_PELLET = "fuel_pellet"
    PIN = "pin"
    CHANNEL = "channel"
    BLOCK = "block"
    ROD = "rod"
    MODERATOR_ELEMENT = "moderator_element"
    COOLANT_REGION = "coolant_region"
    CONTROL_ELEMENT = "control_element"
    REFLECTOR_ELEMENT = "reflector_element"
    VESSEL_ELEMENT = "vessel_element"
    SHIELD_ELEMENT = "shield_element"
    STRUCTURAL_ELEMENT = "structural_element"
    OTHER_USER_DEFINED = "other_user_defined"


class CoolantConfiguration(StrEnum):
    MULTIPLE_CHANNELS_IN_BLOCKS = "multiple_channels_in_blocks"
    FLOW_AROUND_PINS = "flow_around_pins"
    PINS_INSIDE_BLOCKS = "pins_inside_blocks"
    POOL_TYPE = "pool_type"
    MOLTEN_SALT_CHANNEL = "molten_salt_channel"
    LIQUID_METAL_CHANNEL = "liquid_metal_channel"
    MIXED = "mixed"


def validate_positive_geometry_params(geometry: dict[str, Any], path: str = "geometry") -> list[str]:
    """Return errors for any non-positive numeric geometry parameter (M2-T02).

    Coordinate offsets (x_cm, y_cm, z_bottom_cm, z_top_cm, etc.) may be signed;
    all physical dimensions (radii, widths, thicknesses, lengths, pitches) must be > 0.
    """
    errors: list[str] = []

    def walk(node: Any, cur_path: str, key_name: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, f"{cur_path}/{k}", k)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                walk(item, f"{cur_path}/{idx}", key_name)
        elif isinstance(node, int | float) and not isinstance(node, bool):
            val = float(node)
            if not math.isfinite(val):
                errors.append(f"{cur_path}: non-finite numeric parameter {node!r}")
            elif key_name not in SIGNED_COORDINATE_KEYS and val <= 0.0:
                errors.append(f"{cur_path}: geometric dimension must be > 0, got {node!r}")

    walk(geometry, path)
    return errors


@dataclass(frozen=True)
class SubPart:
    """One user-defined sub-part in the bottom-up modular hierarchy."""

    component_id: str
    name: str
    kind: SubPartKind
    shape: ShapeInterface
    material_id: str | None = None
    interior_fill: str | None = None
    children: tuple[str, ...] = ()
    axial_features: tuple[dict[str, Any], ...] = ()
    coolant_config: CoolantConfiguration | None = None
    enrichment_wt_pct: float | None = None
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.component_id or not COMPONENT_ID_RE.match(self.component_id):
            raise ValueError(f"Invalid component_id {self.component_id!r}")
        if not self.name or not self.name.strip():
            raise ValueError("Sub-part name must be a non-empty string")
        self.shape.validate()
        if self.material_id is not None and not self.material_id.strip():
            raise ValueError("material_id, when provided, must be non-empty (omit for void)")
        if self.interior_fill is not None:
            if not isinstance(self.interior_fill, str) or not self.interior_fill.strip():
                raise ValueError("interior_fill, when provided, must be a non-empty material_id")
            if not isinstance(self.shape, AnnularShape):
                raise ValueError(
                    f"interior_fill is only supported on annular shapes, got {self.shape.shape_kind!r} "
                    f"on sub-part {self.component_id!r}"
                )
        if self.enrichment_wt_pct is not None and (
            isinstance(self.enrichment_wt_pct, bool)
            or not (0.0 <= float(self.enrichment_wt_pct) <= 100.0)
        ):
                raise ValueError(
                    f"enrichment_wt_pct must be in [0, 100] wt%, got {self.enrichment_wt_pct!r}"
                )
        for feat in self.axial_features:
            if float(feat["z_top_cm"]) <= float(feat["z_bottom_cm"]):
                raise ValueError(
                    f"Axial feature {feat.get('feature')!r} on {self.component_id!r}: "
                    f"z_top_cm ({feat['z_top_cm']}) must be > z_bottom_cm ({feat['z_bottom_cm']})"
                )

    @property
    def is_void(self) -> bool:
        return self.material_id is None and not self.children

    def to_design_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "component_id": self.component_id,
            "name": self.name,
            "kind": self.kind.value,
            "shape": self.shape.shape_kind,
            "geometry": self.shape.to_dict(),
        }
        if self.material_id is not None:
            out["material_id"] = self.material_id
        if self.interior_fill is not None:
            out["interior_fill"] = self.interior_fill
        if self.children:
            out["children"] = list(self.children)
        if self.axial_features:
            out["axial_features"] = list(self.axial_features)
        return out

    @classmethod
    def from_design_dict(cls, data: dict[str, Any]) -> SubPart:
        geom = data.get("geometry")
        if not isinstance(geom, dict):
            raise TypeError(f"Component {data.get('component_id')!r} missing geometry dict")
        geom_errors = validate_positive_geometry_params(geom)
        if geom_errors:
            raise ValueError("; ".join(geom_errors))
        shape = shape_from_dict(data["shape"], geom)
        return cls(
            component_id=data["component_id"],
            name=data["name"],
            kind=SubPartKind(data["kind"]),
            shape=shape,
            material_id=data.get("material_id"),
            interior_fill=data.get("interior_fill"),
            children=tuple(data.get("children", ())),
            axial_features=tuple(data.get("axial_features", ())),
        )


class SubPartLibrary:
    """Container for user-defined sub-parts only. Always starts empty (Section 0.9)."""

    def __init__(self, sub_parts: tuple[SubPart, ...] | list[SubPart] = ()) -> None:
        self._parts: dict[str, SubPart] = {}
        for part in sub_parts:
            self.add(part)

    def __len__(self) -> int:
        return len(self._parts)

    def __contains__(self, component_id: str) -> bool:
        return component_id in self._parts

    def add(self, part: SubPart) -> None:
        if part.component_id in self._parts:
            raise ValueError(f"Duplicate sub-part component_id {part.component_id!r}")
        self._parts[part.component_id] = part

    def get(self, component_id: str) -> SubPart | None:
        return self._parts.get(component_id)

    def require(self, component_id: str) -> SubPart:
        part = self._parts.get(component_id)
        if part is None:
            raise KeyError(f"Unknown user-defined sub-part {component_id!r}")
        return part

    def all_parts(self) -> tuple[SubPart, ...]:
        return tuple(self._parts.values())

    def validate_hierarchy(self) -> list[str]:
        """Validate child references and check for circular containment cycles."""
        errors: list[str] = []
        for part in self._parts.values():
            for child_id in part.children:
                if child_id not in self._parts:
                    errors.append(
                        f"Sub-part {part.component_id!r} references missing child {child_id!r}"
                    )

        # Cycle detection via 3-color DFS
        visiting: set[str] = set()
        visited: set[str] = set()

        def dfs(cid: str, stack: list[str]) -> None:
            if cid in visiting:
                cycle = " -> ".join([*stack, cid])
                errors.append(f"Circular sub-part containment detected: {cycle}")
                return
            if cid in visited or cid not in self._parts:
                return
            visiting.add(cid)
            for child_id in self._parts[cid].children:
                dfs(child_id, [*stack, cid])
            visiting.remove(cid)
            visited.add(cid)

        for cid in self._parts:
            if cid not in visited:
                dfs(cid, [])
        return errors

    @classmethod
    def from_design_dict(cls, design: dict[str, Any]) -> SubPartLibrary:
        hierarchy = design.get("hierarchy", {})
        raw_parts = hierarchy.get("sub_parts", [])
        lib = cls()
        for item in raw_parts:
            lib.add(SubPart.from_design_dict(item))
        return lib
