"""User-created containment and vessel-internals records (M5-T16).

These records live in hierarchy.plant_subparts. They are outside the core
lattice and outside hierarchy.radial_layers and radial_stack. Zero built-in
templates, presets, or default dimensions exist in this module.

Every present dimension is a cited object. The literal
``source to be identified`` is accepted, and the numeric value then stays
absent. Missing keys stay absent.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from physics.geometry.shapes import ShapeInterface, shape_from_dict

COMPONENT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
SOURCE_TO_BE_IDENTIFIED = "source to be identified"

PLANT_SHAPE_REQUIRED_KEYS: dict[str, tuple[str, ...]] = {
    "circular": ("outer_radius_cm",),
    "annular": ("inner_radius_cm", "outer_radius_cm"),
    "square": ("width_cm",),
    "plate": ("thickness_cm", "width_cm", "length_cm"),
    "hexagonal": ("flat_to_flat_cm",),
    "sphere": ("radius_cm",),
    "dome": ("sphere_radius_cm", "cap_height_cm"),
    "lightbulb": ("sphere_radius_cm", "cylinder_radius_cm", "cylinder_height_cm"),
    "torus": ("major_radius_cm", "minor_radius_cm"),
    "box": ("length_cm", "width_cm", "height_cm"),
}

SIGNED_PLACEMENT_KEYS = frozenset({"x_cm", "y_cm", "z_cm", "rotation_deg"})


class PlantSubPartKind(StrEnum):
    CONTAINMENT_SHELL = "containment_shell"
    SUPPRESSION_POOL = "suppression_pool"
    POOL = "pool"
    BUILDING = "building"
    JET_PUMP = "jet_pump"
    STEAM_SEPARATOR = "steam_separator"
    STEAM_DRYER = "steam_dryer"
    CIRCULATION_LOOP = "circulation_loop"
    CIRCULATION_PUMP = "circulation_pump"
    STEAM_GENERATOR_INTERNALS = "steam_generator_internals"
    DISTRIBUTION_HEADER = "distribution_header"


class MissingPlantDimensionError(ValueError):
    """Raised when a plant shape cannot be built because cited values are absent."""

    def __init__(self, component_id: str, missing: tuple[str, ...]) -> None:
        self.component_id = component_id
        self.missing = missing
        listed = ", ".join(missing)
        super().__init__(
            f"Plant sub-part {component_id!r} is missing dimension value(s): {listed}"
        )


def _require_non_empty_string(name: str, value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string, got {value!r}")
    return value


def parse_dimension_source(source: Any, path: str) -> dict[str, Any] | str:
    """Validate a per-value source object or the unidentified-source literal."""
    if source == SOURCE_TO_BE_IDENTIFIED:
        return SOURCE_TO_BE_IDENTIFIED
    if not isinstance(source, dict):
        raise TypeError(f"{path}: dimension source must be an object or {SOURCE_TO_BE_IDENTIFIED!r}")
    extra = sorted(set(source) - {"document", "identifier", "table_or_figure", "page"})
    if extra:
        raise ValueError(f"{path}: unknown source field(s) {extra}")
    document = _require_non_empty_string(f"{path}.document", source.get("document"))
    identifier = _require_non_empty_string(f"{path}.identifier", source.get("identifier"))
    parsed: dict[str, Any] = {"document": document, "identifier": identifier}
    for key in ("table_or_figure", "page"):
        if key in source:
            parsed[key] = _require_non_empty_string(f"{path}.{key}", source[key])
    return parsed


def parse_cited_dimension(
    record: Any,
    path: str,
    *,
    signed: bool = False,
) -> dict[str, Any]:
    """Parse one cited dimension. Bare numbers are rejected."""
    if not isinstance(record, dict):
        raise TypeError(f"{path}: dimension must be a cited object with a source, got {record!r}")
    extra = sorted(set(record) - {"value", "source"})
    if extra:
        raise ValueError(f"{path}: unknown dimension field(s) {extra}")
    if "source" not in record:
        raise ValueError(f"{path}: dimension is missing a source object")
    source = parse_dimension_source(record["source"], f"{path}.source")
    parsed: dict[str, Any] = {"source": source}
    if source == SOURCE_TO_BE_IDENTIFIED:
        if "value" in record:
            raise ValueError(
                f"{path}: value must stay absent when source is {SOURCE_TO_BE_IDENTIFIED!r}"
            )
        return parsed
    if "value" not in record:
        raise ValueError(f"{path}: cited dimension is missing value")
    value = record["value"]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError(f"{path}.value must be a finite number, got {value!r}")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{path}.value must be a finite number, got {value!r}")
    if not signed and number <= 0.0:
        raise ValueError(f"{path}.value must be > 0, got {value!r}")
    parsed["value"] = number
    return parsed


def cited_numeric_value(record: dict[str, Any] | None) -> float | None:
    """Return the numeric value, or None when the dimension is absent or unidentified."""
    if record is None:
        return None
    if record.get("source") == SOURCE_TO_BE_IDENTIFIED:
        return None
    if "value" not in record:
        return None
    return float(record["value"])


def parse_plant_geometry(geometry: Any, path: str = "geometry") -> dict[str, Any]:
    if geometry is None:
        return {}
    if not isinstance(geometry, dict):
        raise TypeError(f"{path} must be an object of cited dimensions")
    parsed: dict[str, Any] = {}
    for key, raw in geometry.items():
        if key == "orientation":
            if raw not in ("x", "y"):
                raise ValueError(f"{path}.orientation must be 'x' or 'y', got {raw!r}")
            parsed[key] = raw
            continue
        parsed[key] = parse_cited_dimension(raw, f"{path}.{key}", signed=False)
    return parsed


def parse_plant_placement(placement: Any, path: str = "placement") -> dict[str, Any]:
    if placement is None:
        return {}
    if not isinstance(placement, dict):
        raise TypeError(f"{path} must be an object of cited placement coordinates")
    extra = sorted(set(placement) - SIGNED_PLACEMENT_KEYS)
    if extra:
        raise ValueError(f"{path}: unknown placement field(s) {extra}")
    parsed: dict[str, Any] = {}
    for key, raw in placement.items():
        parsed[key] = parse_cited_dimension(raw, f"{path}.{key}", signed=True)
    return parsed


def resolved_numeric_geometry(geometry: dict[str, Any]) -> dict[str, Any]:
    """Return only dimensions whose cited numeric values are present."""
    resolved: dict[str, Any] = {}
    for key, record in geometry.items():
        if key == "orientation":
            resolved[key] = record
            continue
        value = cited_numeric_value(record if isinstance(record, dict) else None)
        if value is not None:
            resolved[key] = value
    return resolved


def missing_shape_dimensions(shape: str, geometry: dict[str, Any]) -> tuple[str, ...]:
    required = PLANT_SHAPE_REQUIRED_KEYS.get(shape)
    if required is None:
        raise ValueError(f"Unsupported plant shape {shape!r}")
    numeric = resolved_numeric_geometry(geometry)
    return tuple(key for key in required if key not in numeric)


@dataclass(frozen=True)
class PlantSubPart:
    """One user-created containment or vessel-internals record."""

    component_id: str
    name: str
    kind: PlantSubPartKind
    plant_role: str
    shape: str
    geometry: dict[str, Any] = field(default_factory=dict)
    placement: dict[str, Any] = field(default_factory=dict)
    material_id: str | None = None
    children: tuple[str, ...] = ()
    origin: str | None = None

    def __post_init__(self) -> None:
        if not self.component_id or not COMPONENT_ID_RE.match(self.component_id):
            raise ValueError(f"Invalid component_id {self.component_id!r}")
        if not self.name or not self.name.strip():
            raise ValueError("Plant sub-part name must be a non-empty string")
        _require_non_empty_string("plant_role", self.plant_role)
        if self.shape not in PLANT_SHAPE_REQUIRED_KEYS:
            raise ValueError(f"Unsupported plant shape {self.shape!r}")
        if self.kind == PlantSubPartKind.SUPPRESSION_POOL and self.plant_role.strip().lower() in {
            "irwst",
            "in-containment refueling water storage tank",
        }:
            raise ValueError(
                "IRWST is a pool equivalent and must use kind 'pool', not 'suppression_pool'"
            )
        if self.material_id is not None and not self.material_id.strip():
            raise ValueError("material_id, when provided, must be non-empty (omit for void)")
        if self.origin is not None:
            _require_non_empty_string("origin", self.origin)

    def missing_dimensions(self) -> tuple[str, ...]:
        return missing_shape_dimensions(self.shape, self.geometry)

    def resolved_shape(self) -> ShapeInterface:
        missing = self.missing_dimensions()
        if missing:
            raise MissingPlantDimensionError(self.component_id, missing)
        numeric = resolved_numeric_geometry(self.geometry)
        return shape_from_dict(self.shape, numeric)

    def to_design_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "component_id": self.component_id,
            "name": self.name,
            "kind": self.kind.value,
            "plant_role": self.plant_role,
            "shape": self.shape,
        }
        if self.geometry:
            out["geometry"] = self.geometry
        if self.placement:
            out["placement"] = self.placement
        if self.material_id is not None:
            out["material_id"] = self.material_id
        if self.children:
            out["children"] = list(self.children)
        if self.origin is not None:
            out["origin"] = self.origin
        return out

    @classmethod
    def from_design_dict(cls, data: dict[str, Any]) -> PlantSubPart:
        extra = sorted(
            set(data)
            - {
                "component_id",
                "name",
                "kind",
                "plant_role",
                "shape",
                "geometry",
                "placement",
                "material_id",
                "children",
                "origin",
            }
        )
        if extra:
            raise ValueError(f"Unknown plant sub-part field(s) {extra}")
        return cls(
            component_id=data["component_id"],
            name=data["name"],
            kind=PlantSubPartKind(data["kind"]),
            plant_role=data["plant_role"],
            shape=data["shape"],
            geometry=parse_plant_geometry(data.get("geometry")),
            placement=parse_plant_placement(data.get("placement")),
            material_id=data.get("material_id"),
            children=tuple(data.get("children", ())),
            origin=data.get("origin"),
        )


class PlantSubPartLibrary:
    """Container for user-created plant sub-parts. Always starts empty."""

    def __init__(self, parts: tuple[PlantSubPart, ...] | list[PlantSubPart] = ()) -> None:
        self._parts: dict[str, PlantSubPart] = {}
        for part in parts:
            self.add(part)

    def __len__(self) -> int:
        return len(self._parts)

    def add(self, part: PlantSubPart) -> None:
        if part.component_id in self._parts:
            raise ValueError(f"Duplicate plant sub-part component_id {part.component_id!r}")
        self._parts[part.component_id] = part

    def get(self, component_id: str) -> PlantSubPart | None:
        return self._parts.get(component_id)

    def require(self, component_id: str) -> PlantSubPart:
        part = self._parts.get(component_id)
        if part is None:
            raise KeyError(f"Unknown user-created plant sub-part {component_id!r}")
        return part

    def all_parts(self) -> tuple[PlantSubPart, ...]:
        return tuple(self._parts.values())

    @classmethod
    def from_design_dict(cls, design: dict[str, Any]) -> PlantSubPartLibrary:
        hierarchy = design.get("hierarchy", {})
        raw_parts = hierarchy.get("plant_subparts", []) if isinstance(hierarchy, dict) else []
        lib = cls()
        if raw_parts is None:
            return lib
        if not isinstance(raw_parts, list):
            raise TypeError("hierarchy.plant_subparts must be an array")
        for item in raw_parts:
            lib.add(PlantSubPart.from_design_dict(item))
        return lib
