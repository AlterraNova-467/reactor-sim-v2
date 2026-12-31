"""Design parameter access for sensitivity sweeps and optimizer toggles (M3-T18).

A sweep parameter is addressed either by a structured dot-path into the design snapshot
(e.g. "archetype_config.pitch_cm", "radial_stack.layers[0].outer_radius_cm",
"sub_parts[component_id=pin.fuel].geometry.outer_radius_cm") or by a named shortcut.
Every application works on a deep copy of the design snapshot.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from typing import Any

from physics.geometry.control import ControlType
from physics.neutronics.coefficients import ControlBankSpec, set_control_system_insertion
from physics.optimizers.criticality_search import (
    CriticalitySearchConfig,
    SearchParameterSpec,
    apply_search_point,
)
from physics.optimizers.evaluation import OptimizerInputError, RunOverrides, f64, require_finite

PARAMETER_SHORTCUTS: tuple[str, ...] = (
    "enrichment_wt_pct",
    "pitch_cm",
    "fuel_radius_cm",
    "active_height_cm",
    "reflector_thickness_cm",
    "boron_ppm",
    "rod_position",
    "drum_angle_deg",
    "temperature_K",
)

SHORTCUT_UNITS: dict[str, str] = {
    "enrichment_wt_pct": "wt%",
    "pitch_cm": "cm",
    "fuel_radius_cm": "cm",
    "active_height_cm": "cm",
    "reflector_thickness_cm": "cm",
    "boron_ppm": "ppm_wt",
    "rod_position": "insertion_fraction",
    "drum_angle_deg": "deg",
    "temperature_K": "K",
}

_TOKEN_RE = re.compile(r"([^.\[\]]+)|\[([^\]]+)\]")


@dataclass(frozen=True)
class ParameterRef:
    """Structured parameter specification.

    path: dot-path into the design snapshot, or
    shortcut: one of PARAMETER_SHORTCUTS.
    component_ids: restrict fuel_radius_cm to these fuel sub-parts (default: all fuel pellets).
    layer_ids: restrict reflector_thickness_cm to these reflector layers (default: all).
    material_ids: restrict temperature_K or boron_ppm to these materials.
    control_banks: banks moved by rod_position / drum_angle_deg.
    """

    path: str | None = None
    shortcut: str | None = None
    component_ids: tuple[str, ...] = ()
    layer_ids: tuple[str, ...] = ()
    material_ids: tuple[str, ...] = ()
    control_banks: tuple[ControlBankSpec, ...] = ()
    unit: str | None = None

    @property
    def key(self) -> str:
        if self.shortcut is not None:
            suffix = ""
            if self.material_ids and self.shortcut in ("temperature_K", "boron_ppm"):
                suffix = ":" + ",".join(self.material_ids)
            if self.layer_ids and self.shortcut == "reflector_thickness_cm":
                suffix = ":" + ",".join(self.layer_ids)
            return f"{self.shortcut}{suffix}"
        return str(self.path)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"key": self.key}
        if self.shortcut is not None:
            out["shortcut"] = self.shortcut
        if self.path is not None:
            out["path"] = self.path
        if self.component_ids:
            out["component_ids"] = list(self.component_ids)
        if self.layer_ids:
            out["layer_ids"] = list(self.layer_ids)
        if self.material_ids:
            out["material_ids"] = list(self.material_ids)
        if self.control_banks:
            out["control_bank_ids"] = [b.bank_id for b in self.control_banks]
        if self.unit is not None:
            out["unit"] = self.unit
        elif self.shortcut is not None:
            out["unit"] = SHORTCUT_UNITS[self.shortcut]
        return out


def coerce_parameter_ref(spec: ParameterRef | str | dict[str, Any]) -> ParameterRef:
    if isinstance(spec, ParameterRef):
        ref = spec
    elif isinstance(spec, str):
        ref = ParameterRef(shortcut=spec) if spec in PARAMETER_SHORTCUTS else ParameterRef(path=spec)
    elif isinstance(spec, dict):
        banks = tuple(spec.get("control_banks", ()) or ())
        ref = ParameterRef(
            path=spec.get("path"),
            shortcut=spec.get("shortcut"),
            component_ids=tuple(spec.get("component_ids", ()) or ()),
            layer_ids=tuple(spec.get("layer_ids", ()) or ()),
            material_ids=tuple(spec.get("material_ids", ()) or ()),
            control_banks=banks,
            unit=spec.get("unit"),
        )
    else:
        raise OptimizerInputError(
            "invalid_parameter_spec", f"Unsupported parameter specification {spec!r}.", {}
        )
    if (ref.path is None) == (ref.shortcut is None):
        raise OptimizerInputError(
            "invalid_parameter_spec",
            "A parameter specification needs exactly one of 'path' or 'shortcut'.",
            {"path": ref.path, "shortcut": ref.shortcut},
        )
    if ref.shortcut is not None and ref.shortcut not in PARAMETER_SHORTCUTS:
        raise OptimizerInputError(
            "unknown_parameter_shortcut",
            f"Unknown shortcut {ref.shortcut!r}; expected one of {list(PARAMETER_SHORTCUTS)}.",
            {"shortcut": ref.shortcut},
        )
    if ref.path is not None and (not isinstance(ref.path, str) or not ref.path.strip()):
        raise OptimizerInputError("invalid_parameter_path", "Parameter path must be non-empty.", {})
    return ref


def parse_path(path: str) -> list[str | int | tuple[str, str]]:
    tokens: list[str | int | tuple[str, str]] = []
    pos = 0
    for m in _TOKEN_RE.finditer(path):
        if m.start() != pos and path[pos : m.start()] not in (".",):
            raise OptimizerInputError(
                "invalid_parameter_path", f"Cannot parse parameter path {path!r}.", {"path": path}
            )
        pos = m.end()
        if m.group(1) is not None:
            tokens.append(m.group(1))
        else:
            inner = m.group(2).strip()
            if inner.isdigit():
                tokens.append(int(inner))
            elif "=" in inner:
                k, v = inner.split("=", 1)
                tokens.append((k.strip(), v.strip().strip("'\"")))
            else:
                raise OptimizerInputError(
                    "invalid_parameter_path",
                    f"Bracket selector [{inner}] in {path!r} must be an index or key=value.",
                    {"path": path},
                )
    if not tokens or pos != len(path):
        raise OptimizerInputError(
            "invalid_parameter_path", f"Cannot parse parameter path {path!r}.", {"path": path}
        )
    return tokens


def _resolve_child(node: Any, tok: str | int | tuple[str, str], path: str) -> Any:
    if isinstance(tok, int):
        if not isinstance(node, list) or not (0 <= tok < len(node)):
            raise OptimizerInputError(
                "parameter_path_not_found", f"Index [{tok}] not found in path {path!r}.",
                {"path": path},
            )
        return node[tok]
    if isinstance(tok, tuple):
        if not isinstance(node, list):
            raise OptimizerInputError(
                "parameter_path_not_found",
                f"Selector [{tok[0]}={tok[1]}] requires a list in path {path!r}.",
                {"path": path},
            )
        matches = [x for x in node if isinstance(x, dict) and str(x.get(tok[0])) == tok[1]]
        if len(matches) != 1:
            raise OptimizerInputError(
                "parameter_path_not_found",
                f"Selector [{tok[0]}={tok[1]}] matched {len(matches)} entries in path {path!r}.",
                {"path": path, "matches": len(matches)},
            )
        return matches[0]
    if isinstance(node, dict) and tok in node:
        return node[tok]
    raise OptimizerInputError(
        "parameter_path_not_found", f"Key {tok!r} not found in path {path!r}.", {"path": path}
    )


def _subparts_key(design: dict[str, Any]) -> tuple[Any, str] | None:
    if isinstance(design.get("hierarchy"), dict):
        return design["hierarchy"], "sub_parts"
    if "sub_parts" in design:
        return design, "sub_parts"
    return None


def _canonicalize_radial_path(design: dict[str, Any], path: str) -> str:
    """Map legacy radial_stack paths onto hierarchy.radial_layers when that is canonical."""
    from physics.geometry.radial.resolve import radial_layer_source

    if radial_layer_source(design) != "hierarchy":
        return path
    if path == "radial_stack.layers" or path.startswith("radial_stack.layers"):
        return "hierarchy.radial_layers" + path[len("radial_stack.layers") :]
    return path


def get_path_value(design: dict[str, Any], path: str) -> Any:
    path = _canonicalize_radial_path(design, path)
    node: Any = design
    for tok in parse_path(path):
        node = _resolve_child(node, tok, path)
    return node


def set_path_value(design: dict[str, Any], path: str, value: float) -> None:
    path = _canonicalize_radial_path(design, path)
    tokens = parse_path(path)
    node: Any = design
    for tok in tokens[:-1]:
        node = _resolve_child(node, tok, path)
    last = tokens[-1]
    current = _resolve_child(node, last, path)
    if not is_number(current):
        raise OptimizerInputError(
            "parameter_not_numeric",
            f"Parameter {path!r} is not numeric (current value {current!r}).",
            {"path": path},
        )
    if isinstance(last, tuple):
        target = _resolve_child(node, last, path)
        raise OptimizerInputError(  # pragma: no cover - selectors always address list items
            "invalid_parameter_path", f"Cannot assign through selector to {target!r}.", {}
        )
    node[last] = f64(value)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------------------------------------------------------------- geometry helpers


def pitch_key(design: dict[str, Any]) -> str:
    cfg = design.get("archetype_config", {})
    if "pitch_cm" in cfg:
        return "pitch_cm"
    if "block_pitch_cm" in cfg:
        return "block_pitch_cm"
    raise OptimizerInputError(
        "pitch_not_available",
        "Design archetype_config has neither pitch_cm nor block_pitch_cm.",
        {"archetype": design.get("archetype")},
    )


def lattice_positions(design: dict[str, Any]) -> list[str]:
    cfg = design.get("archetype_config", {})
    out: list[str] = []
    if isinstance(cfg.get("map"), list):
        for row in cfg["map"]:
            out.extend(str(c) for c in row)
    elif isinstance(cfg.get("rings"), list):
        for ring in cfg["rings"]:
            if isinstance(ring, list):
                out.extend(str(c) for c in ring)
    return out


def _bounding_radius(part: dict[str, Any]) -> float:
    g = part.get("geometry", {}) or {}
    shape = part.get("shape")
    if shape == "circular":
        return float(g["outer_radius_cm"])
    if shape == "annular":
        return float(g["outer_radius_cm"])
    if shape == "hexagonal":
        return _hex_corner(g)
    if shape == "square":
        return float(g["width_cm"]) / 2.0**0.5
    raise OptimizerInputError(
        "unsupported_shape", f"Cannot compute bounding radius for shape {shape!r}.", {"shape": shape}
    )


def _hex_corner(g: dict[str, Any]) -> float:
    # Corner radius of a hexagon = flat-to-flat / sqrt(3).
    return float(g["flat_to_flat_cm"]) / 3.0**0.5


def _cross_section_area(part: dict[str, Any]) -> float:
    import math

    g = part.get("geometry", {}) or {}
    shape = part.get("shape")
    if shape == "circular":
        return math.pi * float(g["outer_radius_cm"]) ** 2
    if shape == "annular":
        return math.pi * (float(g["outer_radius_cm"]) ** 2 - float(g["inner_radius_cm"]) ** 2)
    if shape == "hexagonal":
        f = float(g["flat_to_flat_cm"])
        return 3.0**0.5 / 2.0 * f * f
    if shape == "square":
        return float(g["width_cm"]) ** 2
    raise OptimizerInputError(
        "unsupported_shape", f"Cannot compute area for shape {shape!r}.", {"shape": shape}
    )


@dataclass
class PinGeometry:
    component_id: str
    fuel_parts: list[dict[str, Any]]
    outer_radius_cm: float
    fuel_area_cm2: float
    pin_part: dict[str, Any]
    children: list[dict[str, Any]] = field(default_factory=list)


def _parts_by_id(design: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(p.get("component_id")): p for p in subparts_of(design)}


def subparts_of(design: dict[str, Any]) -> list[dict[str, Any]]:
    if isinstance(design.get("hierarchy"), dict):
        return list(design["hierarchy"].get("sub_parts", []))
    return list(design.get("sub_parts", []))


def _is_fuel(part: dict[str, Any]) -> bool:
    return part.get("kind") == "fuel_pellet" or str(part.get("material_id") or "").startswith("fuel.")


def pin_geometry(design: dict[str, Any], component_id: str) -> PinGeometry | None:
    parts = _parts_by_id(design)
    part = parts.get(component_id)
    if part is None:
        return None
    children = [parts[c] for c in part.get("children", []) or [] if c in parts]
    if children:
        fuel = [c for c in children if _is_fuel(c)]
        outer = max([_bounding_radius(c) for c in children] + [_bounding_radius(part)])
    else:
        fuel = [part] if _is_fuel(part) else []
        outer = _bounding_radius(part)
    if not fuel:
        return None
    return PinGeometry(
        component_id=component_id,
        fuel_parts=fuel,
        outer_radius_cm=outer,
        fuel_area_cm2=sum(_cross_section_area(f) for f in fuel),
        pin_part=part,
        children=children,
    )


def fuel_pin_ids(design: dict[str, Any], component_ids: tuple[str, ...] = ()) -> list[str]:
    ids: list[str] = []
    for cid in lattice_positions(design):
        if not cid:
            continue
        if component_ids and cid not in component_ids:
            continue
        if cid not in ids and pin_geometry(design, cid) is not None:
            ids.append(cid)
    return ids


def max_pin_outer_radius_cm(design: dict[str, Any]) -> float:
    radii = []
    for cid in {c for c in lattice_positions(design) if c}:
        parts = _parts_by_id(design)
        part = parts.get(cid)
        if part is None:
            continue
        children = [parts[c] for c in part.get("children", []) or [] if c in parts]
        radii.append(max([_bounding_radius(c) for c in children] + [_bounding_radius(part)]))
    if not radii:
        raise OptimizerInputError("no_lattice_pins", "Design lattice contains no pins.", {})
    return max(radii)


def moderator_to_fuel_ratio(design: dict[str, Any]) -> dict[str, float]:
    """Geometric V_mod / V_fuel of the lattice from the design snapshot.

    Unit cell area is pitch^2 (square lattice) or sqrt(3)/2 * pitch^2 (hexagonal lattice).
    V_fuel sums fuel cross-sections of every occupied fuel position; V_moderator is the
    lattice area of all occupied positions minus the outer cross-section of every pin in
    those positions (coolant/moderator outside the pin outer surface). Axial height cancels.
    """
    import math

    arch = str(design.get("archetype", ""))
    pk = pitch_key(design)
    pitch = float(design["archetype_config"][pk])
    if arch.startswith("hexagonal"):
        cell_area = math.sqrt(3.0) / 2.0 * pitch * pitch
        lattice = "hexagonal"
    elif arch.startswith("square"):
        cell_area = pitch * pitch
        lattice = "square"
    else:
        raise OptimizerInputError(
            "moderation_ratio_unsupported_archetype",
            f"Moderator-to-fuel ratio is defined for pin lattices; archetype {arch!r} unsupported.",
            {"archetype": arch},
        )
    parts = _parts_by_id(design)
    n_cells = 0
    fuel_area = 0.0
    pin_area = 0.0
    for cid in lattice_positions(design):
        if not cid:
            continue
        pg = pin_geometry(design, cid)
        if pg is None:
            continue
        n_cells += 1
        fuel_area += pg.fuel_area_cm2
        part = parts[cid]
        children = [parts[c] for c in part.get("children", []) or [] if c in parts]
        outer = max([_bounding_radius(c) for c in children] + [_bounding_radius(part)])
        pin_area += math.pi * outer * outer if part.get("shape") in ("circular", "annular") or children else _cross_section_area(part)
    if n_cells == 0 or fuel_area <= 0.0:
        raise OptimizerInputError("no_fuel_pins", "Design lattice contains no fuel pins.", {})
    mod_area = n_cells * cell_area - pin_area
    return {
        "lattice": lattice,
        "pitch_cm": f64(pitch),
        "unit_cell_area_cm2": f64(cell_area),
        "fuel_positions": n_cells,
        "fuel_area_cm2": f64(fuel_area),
        "pin_outer_area_cm2": f64(pin_area),
        "moderator_area_cm2": f64(mod_area),
        "v_mod_to_v_fuel": f64(mod_area / fuel_area),
    }


def _shift_radius(part: dict[str, Any], delta: float) -> None:
    g = part.setdefault("geometry", {})
    if "outer_radius_cm" in g:
        g["outer_radius_cm"] = f64(float(g["outer_radius_cm"]) + delta)
    if "inner_radius_cm" in g:
        g["inner_radius_cm"] = f64(float(g["inner_radius_cm"]) + delta)


def set_fuel_radius(
    design: dict[str, Any], new_radius_cm: float, component_ids: tuple[str, ...] = ()
) -> None:
    """Set fuel pellet outer radius, shifting surrounding gap/clad/pin shells by the same delta.

    Keeps gap thickness and clad thickness constant. Requires 2 * r_outer < pitch for every pin.
    """
    r_new = require_finite("fuel_radius_cm", new_radius_cm)
    if r_new <= 0.0:
        raise OptimizerInputError(
            "invalid_fuel_radius", f"fuel radius must be > 0 cm, got {r_new}.", {}
        )
    ids = fuel_pin_ids(design, component_ids)
    if not ids:
        raise OptimizerInputError("no_fuel_pins", "No fuel pins found to vary fuel radius.", {})
    for cid in ids:
        pg = pin_geometry(design, cid)
        assert pg is not None
        pellet = pg.fuel_parts[0]
        if pellet.get("shape") != "circular":
            raise OptimizerInputError(
                "unsupported_fuel_shape",
                f"Fuel radius variation requires a circular fuel pellet, got {pellet.get('shape')!r}.",
                {"component_id": pellet.get("component_id")},
            )
        r_old = float(pellet["geometry"]["outer_radius_cm"])
        delta = r_new - r_old
        pellet["geometry"]["outer_radius_cm"] = f64(r_new)
        for child in pg.children:
            if child is pellet:
                continue
            if _bounding_radius(child) > r_old:
                _shift_radius(child, delta)
        if pg.pin_part is not pellet and _bounding_radius(pg.pin_part) > r_old:
            _shift_radius(pg.pin_part, delta)
    pitch = float(design["archetype_config"][pitch_key(design)])
    r_outer = max_pin_outer_radius_cm(design)
    if not (2.0 * r_outer < pitch):
        raise OptimizerInputError(
            "pin_clearance_violation",
            f"Pin outer diameter {2.0 * r_outer} cm must be smaller than pitch {pitch} cm.",
            {"pin_outer_radius_cm": r_outer, "pitch_cm": pitch},
        )


def current_fuel_radius(design: dict[str, Any], component_ids: tuple[str, ...] = ()) -> float:
    ids = fuel_pin_ids(design, component_ids)
    if not ids:
        raise OptimizerInputError("no_fuel_pins", "No fuel pins found.", {})
    pg = pin_geometry(design, ids[0])
    assert pg is not None
    return float(pg.fuel_parts[0]["geometry"]["outer_radius_cm"])


def set_pitch(design: dict[str, Any], new_pitch_cm: float) -> None:
    p = require_finite("pitch_cm", new_pitch_cm)
    r_outer = max_pin_outer_radius_cm(design)
    if not (p > 2.0 * r_outer):
        raise OptimizerInputError(
            "pin_clearance_violation",
            f"Pitch {p} cm must exceed the pin outer diameter {2.0 * r_outer} cm.",
            {"pitch_cm": p, "pin_outer_radius_cm": r_outer},
        )
    design["archetype_config"][pitch_key(design)] = f64(p)


def reflector_layers(design: dict[str, Any], layer_ids: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    from physics.geometry.radial.resolve import RadialStackResolveError, mutable_radial_layers

    try:
        stack_layers = mutable_radial_layers(design)
    except RadialStackResolveError as exc:
        raise OptimizerInputError(
            "no_radial_reflector", "Design has no radial layers.", {"code": exc.code}
        ) from exc
    if not stack_layers:
        raise OptimizerInputError(
            "no_radial_reflector", "Design has no radial layers.", {}
        )
    layers = [
        layer
        for layer in stack_layers
        if layer.get("role") == "reflector" and (not layer_ids or layer.get("layer_id") in layer_ids)
    ]
    if not layers:
        raise OptimizerInputError(
            "no_radial_reflector", "Design radial layers have no reflector layer.",
            {"layer_ids": list(layer_ids)},
        )
    return layers


def reflector_thickness_cm(design: dict[str, Any], layer_ids: tuple[str, ...] = ()) -> float:
    layer = reflector_layers(design, layer_ids)[0]
    return f64(float(layer["outer_radius_cm"]) - float(layer["inner_radius_cm"]))


def set_reflector_thickness(
    design: dict[str, Any], thickness_cm: float, layer_ids: tuple[str, ...] = ()
) -> tuple[str, ...]:
    """Set radial reflector thickness; returns reflector layer ids to void when thickness is 0.

    Layers outside the reflector are translated radially by the thickness change so the
    radial stack stays contiguous.
    """
    t = require_finite("reflector_thickness_cm", thickness_cm)
    if t < 0.0:
        raise OptimizerInputError(
            "invalid_reflector_thickness", f"Reflector thickness must be >= 0 cm, got {t}.", {}
        )
    from physics.geometry.radial.resolve import (
        mutable_radial_layers,
        sync_legacy_radial_stack_from_hierarchy,
    )

    targets = reflector_layers(design, layer_ids)
    stack_layers = mutable_radial_layers(design)
    void_ids: list[str] = []
    for layer in targets:
        inner = float(layer["inner_radius_cm"])
        old_outer = float(layer["outer_radius_cm"])
        if t == 0.0:
            void_ids.append(str(layer["layer_id"]))
            continue
        delta = (inner + t) - old_outer
        layer["outer_radius_cm"] = f64(inner + t)
        for other in stack_layers:
            if other is layer:
                continue
            if float(other["inner_radius_cm"]) >= old_outer - 1e-9:
                other["inner_radius_cm"] = f64(float(other["inner_radius_cm"]) + delta)
                other["outer_radius_cm"] = f64(float(other["outer_radius_cm"]) + delta)
    sync_legacy_radial_stack_from_hierarchy(design)
    return tuple(void_ids)


def _set_enrichment(design: dict[str, Any], wt_pct: float) -> None:
    touched = False
    for part in subparts_of(design):
        if part.get("enrichment_wt_pct") is not None or str(part.get("material_id") or "").startswith(
            "fuel."
        ):
            part["enrichment_wt_pct"] = f64(wt_pct)
            touched = True
    for layer in design.get("axial_layers", []) or []:
        if layer.get("enrichment_wt_pct") is not None:
            layer["enrichment_wt_pct"] = f64(wt_pct)
            touched = True
    if not touched:
        raise OptimizerInputError(
            "no_fuel_enrichment_target", "No fuel sub-part found to set enrichment_wt_pct.", {}
        )


def _default_coolant_ids(design: dict[str, Any]) -> tuple[str, ...]:
    mid = design.get("archetype_config", {}).get("coolant_material_id")
    return (str(mid),) if isinstance(mid, str) and mid else ()


def read_parameter(design: dict[str, Any], ref: ParameterRef) -> float | None:
    if ref.path is not None:
        v = get_path_value(design, ref.path)
        if not is_number(v):
            raise OptimizerInputError(
                "parameter_not_numeric", f"Parameter {ref.path!r} is not numeric.", {"path": ref.path}
            )
        return f64(v)
    s = ref.shortcut
    cfg = design.get("archetype_config", {})
    if s == "enrichment_wt_pct":
        for p in subparts_of(design):
            if p.get("enrichment_wt_pct") is not None:
                return f64(p["enrichment_wt_pct"])
        return None
    if s == "pitch_cm":
        return f64(cfg[pitch_key(design)])
    if s == "fuel_radius_cm":
        return f64(current_fuel_radius(design, ref.component_ids))
    if s == "active_height_cm":
        return f64(cfg["height_cm"])
    if s == "reflector_thickness_cm":
        return reflector_thickness_cm(design, ref.layer_ids)
    return None


def apply_parameter(design_snapshot: dict[str, Any], ref: ParameterRef, value: float) -> RunOverrides:
    """Return a derived design copy and run overrides with the parameter set to value."""
    v = require_finite(ref.key, value)
    design = copy.deepcopy(design_snapshot)
    overrides: dict[str, Any] = {}
    if ref.path is not None:
        set_path_value(design, ref.path, v)
        return RunOverrides(design, overrides)
    s = ref.shortcut
    if s == "enrichment_wt_pct":
        if not (0.0 < v <= 99.0):
            raise OptimizerInputError(
                "enrichment_out_of_range", f"Enrichment must be in (0, 99] wt%, got {v}.", {}
            )
        _set_enrichment(design, v)
    elif s == "pitch_cm":
        set_pitch(design, v)
    elif s == "fuel_radius_cm":
        set_fuel_radius(design, v, ref.component_ids)
    elif s == "active_height_cm":
        if v <= 0.0:
            raise OptimizerInputError("invalid_active_height", f"Active height must be > 0, got {v}.", {})
        design["archetype_config"]["height_cm"] = f64(v)
    elif s == "reflector_thickness_cm":
        void_ids = set_reflector_thickness(design, v, ref.layer_ids)
        if void_ids:
            overrides["void_radial_layer_ids"] = void_ids
    elif s == "boron_ppm":
        if v < 0.0:
            raise OptimizerInputError("invalid_boron", f"Boron ppm must be >= 0, got {v}.", {})
        overrides["soluble_boron_ppm"] = f64(v)
        overrides["soluble_boron_material_ids"] = tuple(ref.material_ids) or _default_coolant_ids(
            design_snapshot
        )
    elif s in ("rod_position", "drum_angle_deg"):
        if not ref.control_banks:
            raise OptimizerInputError(
                "control_banks_required", f"Shortcut {s!r} requires control_banks.", {}
            )
        if s == "rod_position" and not (0.0 <= v <= 1.0):
            raise OptimizerInputError(
                "rod_position_out_of_range", f"Rod insertion fraction must be in [0, 1], got {v}.", {}
            )
        if s == "drum_angle_deg" and not (0.0 <= v <= 180.0):
            raise OptimizerInputError(
                "drum_angle_out_of_range", f"Drum angle must be in [0, 180] deg, got {v}.", {}
            )
        name = "rod_position" if s == "rod_position" else "drum_angle"
        specs = tuple(
            SearchParameterSpec(name, 0.0, 1.0 if name == "rod_position" else 180.0, control_banks=b_tuple)
            for b_tuple in (tuple(ref.control_banks),)
        )
        _, _, controls = apply_search_point(
            design_snapshot, CriticalitySearchConfig(parameters=specs), {name: v}
        )
        overrides["control_systems"] = tuple(controls)
    elif s == "temperature_K":
        if v <= 0.0:
            raise OptimizerInputError("invalid_temperature", f"Temperature must be > 0 K, got {v}.", {})
        mids = tuple(ref.material_ids) or _default_coolant_ids(design_snapshot)
        if not mids:
            raise OptimizerInputError(
                "temperature_material_required", "temperature_K needs material_ids.", {}
            )
        overrides["temperature_overrides_K"] = {m: f64(v) for m in mids}
    else:  # pragma: no cover - guarded by coerce_parameter_ref
        raise OptimizerInputError("unknown_parameter_shortcut", f"Unknown shortcut {s!r}.", {})
    return RunOverrides(design, overrides)


def control_type_of(bank: ControlBankSpec) -> ControlType:
    return bank.control_system.control_type


__all__ = [
    "PARAMETER_SHORTCUTS",
    "ParameterRef",
    "apply_parameter",
    "coerce_parameter_ref",
    "get_path_value",
    "moderator_to_fuel_ratio",
    "read_parameter",
    "set_control_system_insertion",
]
