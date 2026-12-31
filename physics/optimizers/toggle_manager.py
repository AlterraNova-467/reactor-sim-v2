"""Optimizer toggle reactivity (M3-T18).

With a toggle enabled, the optimizer re-runs and updates its assigned design parameter
whenever upstream design inputs change (detected by an input fingerprint that excludes the
assigned parameter itself). With the toggle disabled the user's manual value is untouched.
A canceled or failed pass is marked failed and never overwrites the assigned value.
Automatic re-run scheduling and convergence-guard rules are Later scope.
"""

from __future__ import annotations

import copy
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from physics.optimizers.parameters import (
    OptimizerInputError,
    ParameterRef,
    _resolve_child,
    apply_parameter,
    coerce_parameter_ref,
    get_path_value,
    parse_path,
    read_parameter,
)

OPTIMIZER_TOGGLES: tuple[str, ...] = (
    "moderation_ratio",
    "reflector_thickness",
    "criticality_search",
)

OptimizerRunner = Callable[[dict[str, Any]], Any]


def _strip(design: dict[str, Any], ref: ParameterRef) -> dict[str, Any]:
    d = copy.deepcopy(design)
    if ref.path is not None:
        

        try:
            get_path_value(d, ref.path)
            tokens = parse_path(ref.path)
            node: Any = d
            for tok in tokens[:-1]:
                node = _resolve_child(node, tok, ref.path)
            last = tokens[-1]
            if isinstance(last, (str, int)) and not isinstance(last, tuple):
                node[last] = None
        except OptimizerInputError:
            return d
        return d
    s = ref.shortcut
    cfg = d.get("archetype_config", {})
    parts = (
        d["hierarchy"].get("sub_parts", []) if isinstance(d.get("hierarchy"), dict) else d.get("sub_parts", [])
    )
    if s == "fuel_radius_cm":
        for p in parts:
            if p.get("kind") == "fuel_pellet" and "outer_radius_cm" in p.get("geometry", {}):
                p["geometry"]["outer_radius_cm"] = None
    elif s == "pitch_cm":
        for k in ("pitch_cm", "block_pitch_cm"):
            if k in cfg:
                cfg[k] = None
    elif s == "reflector_thickness_cm":
        from physics.geometry.radial.resolve import (
            RadialStackResolveError,
            mutable_radial_layer_lists,
        )

        try:
            layer_lists = mutable_radial_layer_lists(d)
        except RadialStackResolveError:
            layer_lists = []
        for layers in layer_lists:
            for layer in layers:
                if isinstance(layer, dict) and layer.get("role") == "reflector":
                    layer["outer_radius_cm"] = None
    elif s == "enrichment_wt_pct":
        for p in parts:
            if "enrichment_wt_pct" in p:
                p["enrichment_wt_pct"] = None
    elif s == "active_height_cm" and "height_cm" in cfg:
        cfg["height_cm"] = None
    return d


def input_fingerprint(design: dict[str, Any], assigned: ParameterRef, extra: Any = None) -> str:
    stripped = _strip(design, assigned)
    blob = json.dumps({"design": stripped, "extra": extra}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


@dataclass
class ToggleState:
    name: str
    assigned_parameter: ParameterRef
    enabled: bool = False
    last_fingerprint: str | None = None
    last_pass_status: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class ToggleOutcome:
    toggle: str
    action: str
    pass_status: str | None
    assigned_value_before: float | None
    assigned_value_after: float | None
    design: dict[str, Any]
    optimizer_result: Any = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "toggle": self.toggle,
            "action": self.action,
            "pass_status": self.pass_status,
            "assigned_value_before": self.assigned_value_before,
            "assigned_value_after": self.assigned_value_after,
            "stale_value_written": False
            if self.pass_status == "failed"
            else self.assigned_value_after != self.assigned_value_before
            and self.action != "updated",
        }


def _pass_ok(result: Any) -> tuple[bool, str]:
    status = getattr(result, "status", None)
    payload = getattr(result, "payload", {}) or {}
    if status in ("completed", "converged") and not payload.get("canceled", False):
        return True, str(status)
    return False, str(status)


def _optimized_design(result: Any, design: dict[str, Any], ref: ParameterRef) -> dict[str, Any] | None:
    od = getattr(result, "optimized_design", None)
    if od is not None:
        return copy.deepcopy(od)
    applied = getattr(result, "applied_design", None)
    if applied is not None:
        return copy.deepcopy(applied)
    payload = getattr(result, "payload", {}) or {}
    val = payload.get("optimized_value")
    if val is None and isinstance(payload.get("converged_values"), dict):
        cv = payload["converged_values"]
        val = cv.get(ref.key)
    if val is None:
        return None
    return apply_parameter(design, ref, float(val)).design


class OptimizerToggleController:
    """Holds optimizer toggles and applies toggle reactivity to a design."""

    def __init__(self) -> None:
        self._toggles: dict[str, ToggleState] = {}

    def register(
        self,
        name: str,
        assigned_parameter: ParameterRef | str | dict[str, Any],
        *,
        enabled: bool = False,
    ) -> ToggleState:
        if name not in OPTIMIZER_TOGGLES:
            raise ValueError(f"Unknown optimizer toggle {name!r}; expected {list(OPTIMIZER_TOGGLES)}")
        state = ToggleState(name, coerce_parameter_ref(assigned_parameter), bool(enabled))
        self._toggles[name] = state
        return state

    def set_enabled(self, name: str, enabled: bool) -> None:
        self._toggles[name].enabled = bool(enabled)

    def state(self, name: str) -> ToggleState:
        return self._toggles[name]

    def update(
        self,
        name: str,
        design: dict[str, Any],
        runner: OptimizerRunner,
        *,
        extra_inputs: Any = None,
        force: bool = False,
    ) -> ToggleOutcome:
        """Apply toggle reactivity. The caller's design is never mutated; outcome.design is a copy."""
        st = self._toggles[name]
        ref = st.assigned_parameter
        before = read_parameter(design, ref)
        current = copy.deepcopy(design)
        if not st.enabled:
            outcome = ToggleOutcome(name, "disabled_manual_value_kept", st.last_pass_status, before, before, current)
            st.history.append(outcome.to_dict())
            return outcome
        fp = input_fingerprint(design, ref, extra_inputs)
        if not force and fp == st.last_fingerprint:
            outcome = ToggleOutcome(name, "unchanged_inputs", st.last_pass_status, before, before, current)
            st.history.append(outcome.to_dict())
            return outcome
        try:
            result = runner(copy.deepcopy(design))
            ok, status = _pass_ok(result)
        except (RuntimeError, ValueError, OSError) as exc:  # failed pass must not write a stale value
            result = None
            ok, status = False, f"failed: {type(exc).__name__}"
        if not ok:
            st.last_pass_status = "failed"
            outcome = ToggleOutcome(name, "pass_failed_value_kept", "failed", before, before, current, result)
            outcome.pass_status = "failed"
            rec = outcome.to_dict()
            rec["failure_status"] = status
            st.history.append(rec)
            return outcome
        new_design = _optimized_design(result, design, ref)
        if new_design is None:
            st.last_pass_status = "failed"
            outcome = ToggleOutcome(name, "pass_failed_value_kept", "failed", before, before, current, result)
            st.history.append(outcome.to_dict())
            return outcome
        after = read_parameter(new_design, ref)
        st.last_pass_status = status
        st.last_fingerprint = input_fingerprint(new_design, ref, extra_inputs)
        outcome = ToggleOutcome(name, "updated", status, before, after, new_design, result)
        st.history.append(outcome.to_dict())
        return outcome
