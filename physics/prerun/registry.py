"""Ordered pre-run gate registry for existing M2 pre-run checks with extensible rule registration (M3-T05).

Runs blank-cell, geometry overlap / undefined-region, missing-material, and mandatory
S(alpha,beta) thermal scattering checks in a fixed deterministic order before any solver
job folder is created. Future rule modules can register through the single PreRunRule
interface without modifying existing rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from physics.geometry.archetypes import register_builtin_archetypes
from physics.geometry.archetypes.base import GeometryIssue
from physics.geometry.archetypes.clipping import check_lattice_radial_clipping
from physics.geometry.axial import AxialLayer, AxialStack
from physics.geometry.blank_cells import check_blank_cells_before_run
from physics.geometry.checks.overlap_rules import (
    check_block_channel_web_clearances,
    check_lattice_coolant_clearance,
    check_missing_materials,
)
from physics.geometry.radial import RadialLayerStack
from physics.geometry.radial.resolve import RadialStackResolveError, resolve_radial_stack
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import AnnularShape
from physics.geometry.subparts import SubPartLibrary
from physics.materials.catalog import MATERIALS_DIR, load_all_materials
from physics.materials.sab import MissingThermalScatteringError, resolve_sab_tables
from physics.neutronics.library import DEFAULT_MANIFEST_PATH, select_nuclear_data_library
from physics.neutronics.model_builder import (
    ModelBuildResult,
    build_full_core_openmc_model,
    collect_referenced_material_ids,
)

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class PreRunFinding:
    rule_id: str
    code: str
    severity: Severity
    message: str
    location: str
    suggested_fix: str | None = None
    source_basis: str | None = None


@dataclass(frozen=True)
class PreRunCheckContext:
    design_snapshot: dict[str, Any]
    subparts: SubPartLibrary
    archetype_id: str
    archetype_config: dict[str, Any]
    catalog_materials: dict[str, dict[str, Any]]
    available_material_ids: frozenset[str]
    available_sab_tables: frozenset[str]
    library_name: str
    axial_stack: AxialStack | None = None
    radial_stack: RadialLayerStack | None = None
    radial_resolve_error: RadialStackResolveError | None = None


class PreRunRule(Protocol):
    """Single extension interface for pre-run gate rule modules."""

    @property
    def rule_id(self) -> str: ...

    @property
    def order(self) -> int: ...

    def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]: ...


@dataclass(frozen=True)
class PreRunGateReport:
    run_blocked: bool
    executed_rule_ids: tuple[str, ...]
    findings: tuple[PreRunFinding, ...]
    error_count: int
    warning_count: int

    @property
    def ok(self) -> bool:
        return not self.run_blocked and len(self.findings) == 0


class PreRunBlockedError(RuntimeError):
    """Raised when one or more blocking pre-run findings prevent creating a solver job folder."""

    def __init__(self, report: PreRunGateReport) -> None:
        self.report = report
        codes = ", ".join(f.code for f in report.findings if f.severity == "error")
        super().__init__(
            f"Pre-run gate blocked run ({report.error_count} error(s): {codes}); no job folder created."
        )


def _from_geometry_issue(rule_id: str, issue: GeometryIssue) -> PreRunFinding:
    sev: Severity = "error" if issue.severity == "error" else "warning"
    return PreRunFinding(
        rule_id=rule_id,
        code=issue.code,
        severity=sev,
        message=issue.message,
        location=issue.location,
        suggested_fix=issue.suggested_fix,
        source_basis=issue.source_basis,
    )


class BlankCellRule:
    """Rule 1 (order 10): M2-T09 blank-cell check."""

    rule_id = "blank_cells"
    order = 10

    def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]:
        blank_report = check_blank_cells_before_run(ctx.archetype_id, ctx.archetype_config)
        if not blank_report.run_blocked:
            return []
        return [
            PreRunFinding(
                rule_id=self.rule_id,
                code="UNDEFINED_BLANK_CELLS",
                severity="error",
                message=blank_report.warning_message,
                location=", ".join(loc.index_label for loc in blank_report.locations),
                suggested_fix=blank_report.quick_fix_label,
                source_basis="Section 2.3 blank-cell rule",
            )
        ]


class GeometryOverlapAndRegionsRule:
    """Rule 2 (order 20): M2-T10 hierarchy, archetype, overlap, axial, radial, and clipping checks."""

    rule_id = "geometry_overlaps_and_regions"
    order = 20

    def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]:
        register_builtin_archetypes()
        issues: list[GeometryIssue] = []

        for err in ctx.subparts.validate_hierarchy():
            issues.append(GeometryIssue("HIERARCHY_ERROR", "error", err, "subparts"))

        arch = DEFAULT_REGISTRY.get(ctx.archetype_id)
        issues.extend(arch.validate_geometry(ctx.archetype_config, ctx.subparts))

        cfg = ctx.archetype_config
        if ctx.archetype_id == "square_pin_lattice" and isinstance(cfg.get("pitch_cm"), int | float):
            pitch = float(cfg["pitch_cm"])
            for row in cfg.get("map", []):
                for cid in row:
                    if cid and cid in ctx.subparts:
                        issues.extend(
                            check_lattice_coolant_clearance(
                                "square",
                                pitch,
                                ctx.subparts.require(cid).shape.bounding_radius_cm(),
                                cid,
                            )
                        )
                        break
        elif ctx.archetype_id == "hexagonal_pin_lattice" and isinstance(cfg.get("pitch_cm"), int | float):
            pitch = float(cfg["pitch_cm"])
            for ring in cfg.get("rings", []):
                for cid in ring:
                    if cid and cid in ctx.subparts:
                        issues.extend(
                            check_lattice_coolant_clearance(
                                "hexagonal",
                                pitch,
                                ctx.subparts.require(cid).shape.bounding_radius_cm(),
                                cid,
                            )
                        )
                        break
        elif ctx.archetype_id in ("square_prismatic_block_core", "hexagonal_prismatic_block_core"):
            b_shape = "square" if ctx.archetype_id == "square_prismatic_block_core" else "hexagonal"
            pitch = float(cfg.get("block_pitch_cm", 0.0))
            block_walls = cfg.get("block_walls", {})
            if pitch > 0.0:
                for bid, placements in cfg.get("block_channels", {}).items():
                    effective_span = pitch
                    wall = block_walls.get(bid)
                    if (
                        b_shape == "square"
                        and isinstance(wall, dict)
                        and isinstance(wall.get("inner_width_cm"), int | float)
                        and not isinstance(wall.get("inner_width_cm"), bool)
                        and float(wall["inner_width_cm"]) > 0.0
                    ):
                        effective_span = float(wall["inner_width_cm"])
                    issues.extend(
                        check_block_channel_web_clearances(
                            bid,
                            b_shape,
                            effective_span,
                            placements,
                            ctx.subparts,
                            orientation=cfg.get("orientation", "y"),
                        )
                    )
                    for idx, pl in enumerate(placements):
                        if pl.get("interior_fill") is not None:
                            ch_id = pl.get("component_id", "")
                            if ch_id in ctx.subparts and not isinstance(
                                ctx.subparts.require(ch_id).shape, AnnularShape
                            ):
                                issues.append(
                                    GeometryIssue(
                                        "INVALID_INTERIOR_FILL",
                                        "error",
                                        f"Block {bid!r} placement {ch_id!r}[{idx}] declares interior_fill on non-annular shape",
                                        f"{bid}.{ch_id}[{idx}]",
                                        suggested_fix="Remove interior_fill or use an annular channel shape",
                                        source_basis="M3-T01: interior_fill is valid only on annular channel sub-parts",
                                    )
                                )

        if ctx.axial_stack is not None:
            issues.extend(ctx.axial_stack.validate())
        if ctx.radial_resolve_error is not None:
            err = ctx.radial_resolve_error
            issues.append(
                GeometryIssue(
                    err.code.upper(),
                    "error",
                    err.message,
                    str(err.details.get("location", "radial_layers")),
                    suggested_fix=(
                        "Declare complete radial layers in hierarchy.radial_layers "
                        "(canonical) or a matching legacy radial_stack; do not leave "
                        "radii, materials, or conflicting dual declarations unresolved"
                    ),
                    source_basis="Section 2.3: geometry is checked before every run; invalid geometry blocks the run",
                )
            )
        if ctx.radial_stack is not None:
            issues.extend(ctx.radial_stack.validate())
            issues.extend(
                check_lattice_radial_clipping(
                    ctx.archetype_id,
                    cfg,
                    ctx.radial_stack,
                    set(ctx.available_material_ids),
                )
            )

        return [_from_geometry_issue(self.rule_id, i) for i in issues]


class MissingMaterialsRule:
    """Rule 3 (order 30): M2-T10 undefined/missing material references."""

    rule_id = "missing_materials"
    order = 30

    def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]:
        avail = set(ctx.available_material_ids)
        issues = check_missing_materials(ctx.subparts, avail, radial_stack=ctx.radial_stack)
        cfg = ctx.archetype_config
        for bid, wall in cfg.get("block_walls", {}).items():
            if isinstance(wall, dict):
                w_mat = wall.get("material_id")
                if isinstance(w_mat, str) and w_mat.strip() and w_mat not in avail:
                    issues.append(
                        GeometryIssue(
                            "MISSING_MATERIAL",
                            "error",
                            f"Block {bid!r} square-annulus wall references missing material {w_mat!r}",
                            f"block_walls.{bid}.material_id",
                            suggested_fix=f"Import material {w_mat!r} from an official catalog or select an existing material",
                            source_basis="Section 2.3 pre-run check: every referenced material must exist",
                        )
                    )
        for bid, placements in cfg.get("block_channels", {}).items():
            for idx, pl in enumerate(placements):
                pl_fill = pl.get("interior_fill")
                if isinstance(pl_fill, str) and pl_fill.strip() and pl_fill not in avail:
                    ch_id = pl.get("component_id", "")
                    issues.append(
                        GeometryIssue(
                            "MISSING_MATERIAL",
                            "error",
                            f"Block {bid!r} placement {ch_id!r}[{idx}] interior_fill references missing material {pl_fill!r}",
                            f"{bid}.{ch_id}[{idx}].interior_fill",
                            suggested_fix=f"Import material {pl_fill!r} from an official catalog or select an existing material",
                            source_basis="Section 2.3 pre-run check: every referenced material must exist",
                        )
                    )
        return [_from_geometry_issue(self.rule_id, i) for i in issues]


class ThermalScatteringSabRule:
    """Rule 4 (order 40): M2-T16 mandatory S(alpha,beta) table verification (no free-gas fallback)."""

    rule_id = "thermal_scattering_sab"
    order = 40

    def evaluate(self, ctx: PreRunCheckContext) -> list[PreRunFinding]:
        findings: list[PreRunFinding] = []
        referenced = collect_referenced_material_ids(
            ctx.subparts,
            ctx.archetype_config,
            radial_stack=ctx.radial_stack,
        )
        avail_sab = set(ctx.available_sab_tables)
        for mid in sorted(referenced):
            rec = ctx.catalog_materials.get(mid)
            if rec is None:
                continue
            try:
                resolve_sab_tables(rec, avail_sab, library_name=ctx.library_name)
            except MissingThermalScatteringError as exc:
                findings.append(
                    PreRunFinding(
                        rule_id=self.rule_id,
                        code="MISSING_THERMAL_SCATTERING",
                        severity="error",
                        message=str(exc),
                        location=f"material:{mid}",
                        suggested_fix=(
                            f"Select a nuclear data library containing {exc.missing_tables} "
                            f"(for example ENDF/B-VIII.0) or switch to a material supported by {ctx.library_name}"
                        ),
                        source_basis="Section 2.4: mandatory S(alpha,beta) thermal scattering, free-gas fallback forbidden",
                    )
                )
        return findings


class PreRunGateRegistry:
    """Deterministic, ordered registry of pre-run gate rules."""

    def __init__(self) -> None:
        self._rules: dict[str, PreRunRule] = {}

    def register(self, rule: PreRunRule) -> None:
        if rule.rule_id in self._rules:
            raise ValueError(f"Duplicate pre-run rule_id {rule.rule_id!r}")
        self._rules[rule.rule_id] = rule

    def _ordered_rules(self) -> list[PreRunRule]:
        return sorted(self._rules.values(), key=lambda r: (int(r.order), str(r.rule_id)))

    def registered_rule_ids(self) -> tuple[str, ...]:
        return tuple(r.rule_id for r in self._ordered_rules())

    def evaluate(self, ctx: PreRunCheckContext) -> PreRunGateReport:
        executed: list[str] = []
        findings: list[PreRunFinding] = []
        for rule in self._ordered_rules():
            executed.append(rule.rule_id)
            findings.extend(rule.evaluate(ctx))
        errors = sum(1 for f in findings if f.severity == "error")
        warnings = sum(1 for f in findings if f.severity == "warning")
        return PreRunGateReport(
            run_blocked=errors > 0,
            executed_rule_ids=tuple(executed),
            findings=tuple(findings),
            error_count=errors,
            warning_count=warnings,
        )


def build_default_prerun_registry() -> PreRunGateRegistry:
    """Return a PreRunGateRegistry containing ONLY the existing M2 pre-run checks in fixed order."""
    registry = PreRunGateRegistry()
    registry.register(BlankCellRule())
    registry.register(GeometryOverlapAndRegionsRule())
    registry.register(MissingMaterialsRule())
    registry.register(ThermalScatteringSabRule())
    return registry


def _parse_axial(snapshot: dict[str, Any]) -> AxialStack | None:
    raw = snapshot.get("axial_layers")
    if not isinstance(raw, list) or not raw:
        return None
    layers = tuple(
        AxialLayer(
            layer_id=item["layer_id"],
            feature=item["feature"],
            z_bottom_cm=float(item["z_bottom_cm"]),
            z_top_cm=float(item["z_top_cm"]),
            material_id=item.get("material_id"),
            enrichment_wt_pct=item.get("enrichment_wt_pct"),
        )
        for item in raw
    )
    return AxialStack(layers=layers)


def _parse_radial(
    snapshot: dict[str, Any],
) -> tuple[RadialLayerStack | None, RadialStackResolveError | None]:
    try:
        return resolve_radial_stack(snapshot), None
    except RadialStackResolveError as exc:
        return None, exc


def build_prerun_context(
    design_snapshot: dict[str, Any],
    *,
    library_name: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
) -> PreRunCheckContext:
    """Construct a fresh PreRunCheckContext from a design snapshot and disk assets."""
    catalog = load_all_materials(materials_dir)
    selection = select_nuclear_data_library(library_name=library_name, manifest_path=manifest_path)
    raw_parts = (
        design_snapshot["hierarchy"].get("sub_parts", [])
        if "hierarchy" in design_snapshot and isinstance(design_snapshot["hierarchy"], dict)
        else design_snapshot.get("sub_parts", [])
    )
    subparts = SubPartLibrary.from_design_dict({"hierarchy": {"sub_parts": raw_parts}})
    radial_stack, radial_resolve_error = _parse_radial(design_snapshot)
    return PreRunCheckContext(
        design_snapshot=design_snapshot,
        subparts=subparts,
        archetype_id=str(design_snapshot["archetype"]),
        archetype_config=dict(design_snapshot["archetype_config"]),
        catalog_materials=catalog,
        available_material_ids=frozenset(catalog.keys()),
        available_sab_tables=selection.available_sab_tables,
        library_name=selection.name,
        axial_stack=_parse_axial(design_snapshot),
        radial_stack=radial_stack,
        radial_resolve_error=radial_resolve_error,
    )


def run_prerun_gate(
    design_snapshot: dict[str, Any],
    *,
    registry: PreRunGateRegistry | None = None,
    library_name: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
) -> PreRunGateReport:
    """Evaluate all registered pre-run gate rules in fixed order."""
    reg = build_default_prerun_registry() if registry is None else registry
    ctx = build_prerun_context(
        design_snapshot,
        library_name=library_name,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
    )
    return reg.evaluate(ctx)


def launch_gated_openmc_model_build(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    run_id: str,
    *,
    registry: PreRunGateRegistry | None = None,
    library_name: str | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    **build_kwargs: Any,
) -> tuple[PreRunGateReport, ModelBuildResult]:
    """Run the ordered pre-run gate before creating a job folder; block with zero folder created."""
    report = run_prerun_gate(
        design_snapshot,
        registry=registry,
        library_name=library_name,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
    )
    if report.run_blocked:
        raise PreRunBlockedError(report)
    result = build_full_core_openmc_model(
        design_snapshot,
        jobs_root=jobs_root,
        run_id=run_id,
        library_name=library_name,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        **build_kwargs,
    )
    return report, result
