"""Resolve design radial layers from the canonical hierarchy or a legacy stack.

Canonical storage is ``hierarchy.radial_layers`` (design.schema.json). A top-level
``radial_stack`` remains accepted so hidden feasibility fixtures keep working.
When both are present they must agree; disagreement fails closed.

Hierarchy-only designs do not store ``core_outer_radius_cm``. That runtime value
is derived with ``resolve_core_outer_radius_cm`` from the declared archetype
geometry. A missing derivation is an error; no fallback radius is invented.
"""

from __future__ import annotations

from typing import Any, Literal

from physics.geometry.extent import CoreExtentError, resolve_core_outer_radius_cm
from physics.geometry.radial.layers import RadialLayer, RadialLayerRole, RadialLayerStack

RadialLayerSource = Literal["hierarchy", "radial_stack"]

# Same geometric coincidence tolerance already used by RadialLayerStack.validate.
_RADIUS_AGREE_TOL_CM = 1.0e-6


class RadialStackResolveError(ValueError):
    """Structured fail-closed error while resolving radial layers from a design."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


def _hierarchy_dict(design: dict[str, Any]) -> dict[str, Any] | None:
    hierarchy = design.get("hierarchy")
    return hierarchy if isinstance(hierarchy, dict) else None


def hierarchy_radial_layer_dicts(design: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Return hierarchy.radial_layers when that canonical list is present and non-empty."""
    hierarchy = _hierarchy_dict(design)
    if hierarchy is None:
        return None
    raw = hierarchy.get("radial_layers")
    if raw is None:
        return None
    if not isinstance(raw, list):
        raise RadialStackResolveError(
            "radial_layers_invalid",
            "hierarchy.radial_layers must be an array of radial layer objects.",
            {"location": "hierarchy.radial_layers"},
        )
    if not raw:
        return None
    layers: list[dict[str, Any]] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, dict):
            raise RadialStackResolveError(
                "radial_layers_invalid",
                f"hierarchy.radial_layers[{idx}] must be an object.",
                {"location": f"hierarchy.radial_layers[{idx}]"},
            )
        layers.append(item)
    return layers


def legacy_radial_stack_dict(design: dict[str, Any]) -> dict[str, Any] | None:
    """Return a top-level radial_stack object when present."""
    raw = design.get("radial_stack")
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise RadialStackResolveError(
            "radial_stack_invalid",
            "Legacy radial_stack must be an object with core_outer_radius_cm and layers.",
            {"location": "radial_stack"},
        )
    return raw


def radial_layer_source(design: dict[str, Any]) -> RadialLayerSource | None:
    """Return the canonical write location for radial layers, or None if undeclared."""
    hierarchy_layers = hierarchy_radial_layer_dicts(design)
    legacy = legacy_radial_stack_dict(design)
    if hierarchy_layers is not None:
        return "hierarchy"
    if legacy is not None:
        return "radial_stack"
    return None


def mutable_radial_layer_lists(design: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """Return every declared radial-layer list that optimizers must keep in sync.

    Hierarchy is canonical. When a legacy radial_stack is also present, both lists
    are returned so a write cannot leave the two declarations disagreeing.
    """
    lists: list[list[dict[str, Any]]] = []
    hierarchy_layers = hierarchy_radial_layer_dicts(design)
    if hierarchy_layers is not None:
        lists.append(hierarchy_layers)
    legacy = legacy_radial_stack_dict(design)
    if legacy is not None:
        raw_layers = legacy.get("layers")
        if raw_layers is None:
            raw_layers = []
            legacy["layers"] = raw_layers
        if not isinstance(raw_layers, list):
            raise RadialStackResolveError(
                "radial_stack_invalid",
                "radial_stack.layers must be an array.",
                {"location": "radial_stack.layers"},
            )
        lists.append(raw_layers)
    return lists


def mutable_radial_layers(design: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the canonical mutable radial-layer list, creating none."""
    lists = mutable_radial_layer_lists(design)
    if not lists:
        raise RadialStackResolveError(
            "radial_layers_missing",
            "Design declares neither hierarchy.radial_layers nor a legacy radial_stack.",
            {},
        )
    return lists[0]


def _require_layer_number(item: dict[str, Any], key: str, location: str) -> float:
    if key not in item or item[key] is None:
        raise RadialStackResolveError(
            "radial_layer_radius_missing",
            f"Radial layer at {location} is missing {key}; radii and thickness are required.",
            {"location": location, "field": key, "layer_id": item.get("layer_id")},
        )
    value = item[key]
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise RadialStackResolveError(
            "radial_layer_radius_invalid",
            f"Radial layer at {location} field {key} must be a finite number in cm.",
            {"location": location, "field": key, "value": value},
        )
    return float(value)


def parse_radial_layer(item: dict[str, Any], location: str) -> RadialLayer:
    """Parse one radial layer; missing radii fail closed."""
    layer_id = item.get("layer_id")
    role = item.get("role")
    if not isinstance(layer_id, str) or not layer_id.strip():
        raise RadialStackResolveError(
            "radial_layer_id_missing",
            f"Radial layer at {location} is missing layer_id.",
            {"location": location},
        )
    if not isinstance(role, str) or not role.strip():
        raise RadialStackResolveError(
            "radial_layer_role_missing",
            f"Radial layer {layer_id!r} is missing role.",
            {"location": location, "layer_id": layer_id},
        )
    inner = _require_layer_number(item, "inner_radius_cm", location)
    outer = _require_layer_number(item, "outer_radius_cm", location)
    material_id = item.get("material_id")
    if material_id is not None and (not isinstance(material_id, str) or not material_id.strip()):
        raise RadialStackResolveError(
            "radial_layer_material_invalid",
            f"Radial layer {layer_id!r} material_id must be a non-empty string when present.",
            {"location": location, "layer_id": layer_id},
        )
    try:
        return RadialLayer(
            layer_id=layer_id,
            role=RadialLayerRole(role),
            inner_radius_cm=inner,
            outer_radius_cm=outer,
            material_id=material_id,
        )
    except ValueError as exc:
        raise RadialStackResolveError(
            "radial_layer_invalid",
            str(exc),
            {"location": location, "layer_id": layer_id},
        ) from exc


def _parse_layer_list(items: list[dict[str, Any]], location_prefix: str) -> tuple[RadialLayer, ...]:
    return tuple(
        parse_radial_layer(item, f"{location_prefix}[{idx}]") for idx, item in enumerate(items)
    )


def _legacy_core_outer_radius_cm(stack: dict[str, Any]) -> float:
    if "core_outer_radius_cm" not in stack or stack["core_outer_radius_cm"] is None:
        raise RadialStackResolveError(
            "core_outer_radius_missing",
            "Legacy radial_stack is missing core_outer_radius_cm.",
            {"location": "radial_stack.core_outer_radius_cm"},
        )
    value = stack["core_outer_radius_cm"]
    if isinstance(value, bool) or not isinstance(value, int | float) or float(value) <= 0.0:
        raise RadialStackResolveError(
            "core_outer_radius_invalid",
            f"radial_stack.core_outer_radius_cm must be > 0 cm, got {value!r}.",
            {"location": "radial_stack.core_outer_radius_cm", "value": value},
        )
    return float(value)


def derive_hierarchy_core_outer_radius_cm(design: dict[str, Any]) -> float:
    """Derive core_outer_radius_cm for a hierarchy-only radial declaration."""
    archetype_id = design.get("archetype")
    config = design.get("archetype_config")
    if not isinstance(archetype_id, str) or not archetype_id.strip():
        raise RadialStackResolveError(
            "core_outer_radius_underivable",
            "Cannot derive core_outer_radius_cm: design archetype is missing.",
            {"location": "archetype"},
        )
    if not isinstance(config, dict):
        raise RadialStackResolveError(
            "core_outer_radius_underivable",
            "Cannot derive core_outer_radius_cm: archetype_config is missing.",
            {"location": "archetype_config"},
        )
    try:
        return float(resolve_core_outer_radius_cm(archetype_id, config))
    except (CoreExtentError, KeyError, TypeError, ValueError) as exc:
        raise RadialStackResolveError(
            "core_outer_radius_underivable",
            f"Cannot derive core_outer_radius_cm from declared geometry: {exc}",
            {"location": "archetype_config", "archetype": archetype_id},
        ) from exc


def _layers_agree(left: tuple[RadialLayer, ...], right: tuple[RadialLayer, ...]) -> bool:
    if len(left) != len(right):
        return False
    for a, b in zip(left, right, strict=True):
        if a.layer_id != b.layer_id or a.role != b.role:
            return False
        if abs(float(a.inner_radius_cm) - float(b.inner_radius_cm)) > _RADIUS_AGREE_TOL_CM:
            return False
        if abs(float(a.outer_radius_cm) - float(b.outer_radius_cm)) > _RADIUS_AGREE_TOL_CM:
            return False
        if (a.material_id or None) != (b.material_id or None):
            return False
    return True


def resolve_radial_stack(design_snapshot: dict[str, Any]) -> RadialLayerStack | None:
    """Return the runtime radial stack, or None when no radial layers are declared.

    ``hierarchy.radial_layers`` is canonical. A legacy top-level ``radial_stack`` is
    accepted when hierarchy layers are absent. If both are present and disagree,
    this function fails closed.
    """
    hierarchy_items = hierarchy_radial_layer_dicts(design_snapshot)
    legacy = legacy_radial_stack_dict(design_snapshot)

    hierarchy_layers: tuple[RadialLayer, ...] | None = None
    if hierarchy_items is not None:
        hierarchy_layers = _parse_layer_list(hierarchy_items, "hierarchy.radial_layers")

    legacy_layers: tuple[RadialLayer, ...] | None = None
    legacy_radius: float | None = None
    if legacy is not None:
        raw_layers = legacy.get("layers", [])
        if raw_layers is None:
            raw_layers = []
        if not isinstance(raw_layers, list):
            raise RadialStackResolveError(
                "radial_stack_invalid",
                "radial_stack.layers must be an array.",
                {"location": "radial_stack.layers"},
            )
        parsed_legacy_items: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_layers):
            if not isinstance(item, dict):
                raise RadialStackResolveError(
                    "radial_stack_invalid",
                    f"radial_stack.layers[{idx}] must be an object.",
                    {"location": f"radial_stack.layers[{idx}]"},
                )
            parsed_legacy_items.append(item)
        if parsed_legacy_items or "core_outer_radius_cm" in legacy:
            legacy_layers = _parse_layer_list(parsed_legacy_items, "radial_stack.layers")
            legacy_radius = _legacy_core_outer_radius_cm(legacy)

    if hierarchy_layers is None and legacy_layers is None:
        return None

    if hierarchy_layers is not None and legacy_layers is not None:
        derived = derive_hierarchy_core_outer_radius_cm(design_snapshot)
        radius_agrees = (
            legacy_radius is not None
            and abs(float(derived) - float(legacy_radius)) <= _RADIUS_AGREE_TOL_CM
        )
        if not _layers_agree(hierarchy_layers, legacy_layers) or not radius_agrees:
            raise RadialStackResolveError(
                "radial_layers_conflict",
                "hierarchy.radial_layers and legacy radial_stack disagree; refusing to choose one.",
                {
                    "hierarchy_layer_ids": [layer.layer_id for layer in hierarchy_layers],
                    "radial_stack_layer_ids": [layer.layer_id for layer in legacy_layers],
                    "derived_core_outer_radius_cm": derived,
                    "radial_stack_core_outer_radius_cm": legacy_radius,
                },
            )
        return RadialLayerStack(core_outer_radius_cm=derived, layers=hierarchy_layers)

    if hierarchy_layers is not None:
        return RadialLayerStack(
            core_outer_radius_cm=derive_hierarchy_core_outer_radius_cm(design_snapshot),
            layers=hierarchy_layers,
        )

    assert legacy_layers is not None and legacy_radius is not None
    return RadialLayerStack(core_outer_radius_cm=legacy_radius, layers=legacy_layers)


def sync_legacy_radial_stack_from_hierarchy(design: dict[str, Any]) -> None:
    """Copy canonical hierarchy layer fields onto a co-declared legacy radial_stack."""
    hierarchy_layers = hierarchy_radial_layer_dicts(design)
    legacy = legacy_radial_stack_dict(design)
    if hierarchy_layers is None or legacy is None:
        return
    raw_layers = legacy.get("layers")
    if not isinstance(raw_layers, list) or raw_layers is hierarchy_layers:
        legacy["layers"] = hierarchy_layers
        return
    by_id = {
        str(layer.get("layer_id")): layer
        for layer in raw_layers
        if isinstance(layer, dict) and layer.get("layer_id") is not None
    }
    synced: list[dict[str, Any]] = []
    for layer in hierarchy_layers:
        layer_id = str(layer.get("layer_id"))
        target = by_id.get(layer_id)
        if target is None or target is layer:
            synced.append(layer)
            continue
        for key in ("role", "inner_radius_cm", "outer_radius_cm", "material_id"):
            if key in layer:
                target[key] = layer[key]
            elif key in target:
                del target[key]
        synced.append(target)
    legacy["layers"] = synced
