"""Explicit mathematical overlap rules and pre-run geometry checks (Sections 0.2, 2.3, M2-T10).

Replaces v1's fixed 0.05 cm guard with explicit, first-principles mathematical rules:
1. Concentric pin ordering & fuel-clad gap:
   - Strict non-overlap: 0 < r_fuel <= r_clad_in < r_clad_out.
   - Differential thermal expansion clearance (when alpha_fuel, alpha_clad, delta_T provided):
     g_required = max(0, r_fuel * alpha_fuel * dT_fuel - r_clad_in * alpha_clad * dT_clad).
   - Minimum clad thickness:
     - Geometric minimum: t_clad = r_clad_out - r_clad_in > 0.
     - Mechanical hoop-stress minimum (Barlow/Lame thin-wall formula, ASME BPVC Sec. III NB-3324.1)
       when pressure differential delta_P_MPa and allowable stress S_m_MPa are provided:
       t_min = |delta_P_MPa| * r_clad_in / S_m_MPa.
2. Lattice pin-to-pin coolant clearance & hydraulic diameter:
   - Strict non-overlap: pitch_cm - 2 * r_pin_out > 0.
   - Exact flow area and hydraulic diameter D_h = 4 * A_flow / P_wetted > 0:
     - Square lattice: A_flow = P^2 - pi * r^2
     - Hexagonal lattice: A_flow = (sqrt(3) / 2) * P^2 - pi * r^2
3. Prismatic block channel-to-channel web thickness & channel-to-boundary clearance:
   - Pairwise web: w_ij = sqrt((x_i - x_j)^2 + (y_i - y_j)^2) - (r_i + r_j) > 0.
   - Square block boundary clearance: |x_i| + r_i < W / 2 and |y_i| + r_i < W / 2.
   - Hexagonal block boundary clearance (all 6 apothem normals):
     |x_i * cos(theta_k) + y_i * sin(theta_k)| + r_i < F / 2.
4. Pre-run checks cover overlaps, undefined regions (blank cells, axial gaps, empty sub-parts),
   and missing materials. Violations allow editing with warnings, block runs until fixed,
   show suggested fixes, and NEVER silently auto-adjust user inputs.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from physics.geometry.archetypes.base import GeometryIssue
from physics.geometry.archetypes.clipping import check_lattice_radial_clipping
from physics.geometry.axial import AxialStack
from physics.geometry.blank_cells import check_blank_cells_before_run
from physics.geometry.radial import RadialLayerStack
from physics.geometry.registry import DEFAULT_REGISTRY
from physics.geometry.shapes import AnnularShape
from physics.geometry.subparts import SubPartLibrary


@dataclass(frozen=True)
class PreRunGeometryReport:
    run_blocked: bool
    issues: tuple[GeometryIssue, ...]
    overlap_count: int
    undefined_region_count: int
    missing_material_count: int

    @property
    def ok(self) -> bool:
        return not self.run_blocked and len(self.issues) == 0


def check_concentric_pin_rules(
    pin_id: str,
    fuel_outer_radius_cm: float,
    clad_inner_radius_cm: float,
    clad_outer_radius_cm: float,
    *,
    delta_pressure_mpa: float | None = None,
    allowable_stress_mpa: float | None = None,
    alpha_fuel_per_k: float | None = None,
    alpha_clad_per_k: float | None = None,
    delta_t_fuel_k: float | None = None,
    delta_t_clad_k: float | None = None,
) -> list[GeometryIssue]:
    """Check fuel-clad gap and clad wall thickness using exact mathematical rules."""
    issues: list[GeometryIssue] = []
    r_f = float(fuel_outer_radius_cm)
    r_ci = float(clad_inner_radius_cm)
    r_co = float(clad_outer_radius_cm)

    if r_f <= 0.0:
        issues.append(
            GeometryIssue(
                "OVERLAP_INVALID_FUEL_RADIUS",
                "error",
                f"Pin {pin_id!r}: fuel_outer_radius_cm ({r_f}) must be > 0 cm",
                pin_id,
                suggested_fix="Set fuel_outer_radius_cm > 0 cm",
                source_basis="Euclidean geometry: r_fuel > 0",
            )
        )

    gap_cm = r_ci - r_f
    if gap_cm < 0.0:
        issues.append(
            GeometryIssue(
                "OVERLAP_FUEL_CLAD",
                "error",
                f"Pin {pin_id!r}: fuel outer radius ({r_f:.6f} cm) overlaps clad inner radius "
                f"({r_ci:.6f} cm) by {-gap_cm:.6f} cm",
                pin_id,
                suggested_fix=f"Increase clad_inner_radius_cm to at least {r_f:.6f} cm or reduce fuel_outer_radius_cm",
                source_basis="Strict Euclidean non-overlap: r_clad_in - r_fuel >= 0",
            )
        )
    elif (
        alpha_fuel_per_k is not None
        and alpha_clad_per_k is not None
        and delta_t_fuel_k is not None
        and delta_t_clad_k is not None
    ):
        required_gap = max(
            0.0,
            r_f * float(alpha_fuel_per_k) * float(delta_t_fuel_k)
            - r_ci * float(alpha_clad_per_k) * float(delta_t_clad_k),
        )
        if gap_cm < required_gap:
            issues.append(
                GeometryIssue(
                    "OVERLAP_THERMAL_GAP_CLOSURE",
                    "error",
                    f"Pin {pin_id!r}: cold fuel-clad gap ({gap_cm:.6f} cm) is smaller than "
                    f"differential thermal expansion requirement ({required_gap:.6f} cm)",
                    pin_id,
                    suggested_fix=f"Increase cold radial gap to at least {required_gap:.6f} cm",
                    source_basis="First-principles linear differential thermal expansion: g >= r_f*alpha_f*dT_f - r_ci*alpha_c*dT_c",
                )
            )

    t_clad = r_co - r_ci
    if t_clad <= 0.0:
        issues.append(
            GeometryIssue(
                "OVERLAP_CLAD_THICKNESS",
                "error",
                f"Pin {pin_id!r}: clad_outer_radius_cm ({r_co:.6f} cm) must exceed "
                f"clad_inner_radius_cm ({r_ci:.6f} cm)",
                pin_id,
                suggested_fix=f"Increase clad_outer_radius_cm above {r_ci:.6f} cm",
                source_basis="Euclidean shell non-degeneracy: r_clad_out - r_clad_in > 0",
            )
        )
    elif delta_pressure_mpa is not None and allowable_stress_mpa is not None:
        if float(allowable_stress_mpa) <= 0.0:
            raise ValueError("allowable_stress_mpa must be > 0 MPa")
        t_min_hoop = abs(float(delta_pressure_mpa)) * r_ci / float(allowable_stress_mpa)
        if t_clad < t_min_hoop:
            issues.append(
                GeometryIssue(
                    "OVERLAP_CLAD_MIN_HOOP_THICKNESS",
                    "error",
                    f"Pin {pin_id!r}: clad wall thickness ({t_clad:.6f} cm) is below "
                    f"hoop-stress minimum ({t_min_hoop:.6f} cm) for |dP|={abs(float(delta_pressure_mpa))} MPa, "
                    f"S_m={float(allowable_stress_mpa)} MPa",
                    pin_id,
                    suggested_fix=f"Increase clad_outer_radius_cm to at least {r_ci + t_min_hoop:.6f} cm",
                    source_basis="ASME BPVC Section III NB-3324.1 thin-wall cylindrical hoop stress: t_min = |dP| * r_i / S_m",
                )
            )
    return issues


def check_lattice_coolant_clearance(
    lattice_type: str,
    pitch_cm: float,
    pin_outer_radius_cm: float,
    location: str = "lattice",
) -> list[GeometryIssue]:
    """Check pin-to-pin coolant clearance and positive hydraulic diameter (exact geometry)."""
    issues: list[GeometryIssue] = []
    pitch = float(pitch_cm)
    r_pin = float(pin_outer_radius_cm)
    clearance = pitch - 2.0 * r_pin
    if clearance <= 0.0:
        issues.append(
            GeometryIssue(
                "OVERLAP_LATTICE_PIN_CONTACT",
                "error",
                f"{location}: pin diameter ({2.0 * r_pin:.6f} cm) meets or exceeds lattice pitch "
                f"({pitch:.6f} cm); coolant clearance is {clearance:.6f} cm",
                location,
                suggested_fix=f"Increase pitch_cm strictly above {2.0 * r_pin:.6f} cm or reduce pin radius below {0.5 * pitch:.6f} cm",
                source_basis="Exact lattice geometry: P - 2*r_pin > 0",
            )
        )
        return issues

    if lattice_type == "square":
        flow_area = pitch**2 - math.pi * (r_pin**2)
    elif lattice_type == "hexagonal":
        flow_area = (math.sqrt(3.0) / 2.0) * (pitch**2) - math.pi * (r_pin**2)
    else:
        raise ValueError(f"Unsupported lattice_type {lattice_type!r}")

    wetted_perimeter = 2.0 * math.pi * r_pin
    hydraulic_diameter = 4.0 * flow_area / wetted_perimeter
    if flow_area <= 0.0 or hydraulic_diameter <= 0.0:
        issues.append(
            GeometryIssue(
                "OVERLAP_ZERO_HYDRAULIC_DIAMETER",
                "error",
                f"{location}: non-positive coolant flow area ({flow_area:.6f} cm^2) or hydraulic diameter",
                location,
                suggested_fix="Increase lattice pitch_cm or reduce pin outer radius",
                source_basis="Hydraulic diameter definition: D_h = 4 * A_flow / P_wetted > 0",
            )
        )
    return issues


def _radial_extent(shape: Any) -> tuple[float, float, bool]:
    """Return (inner_radius_cm, outer_radius_cm, is_annular_shell) for a channel sub-part shape.

    An annular shell occupies only [inner_radius_cm, outer_radius_cm]; every other shape is
    treated as a solid disk [0, bounding_radius_cm].
    """
    if isinstance(shape, AnnularShape):
        return float(shape.inner_radius_cm), float(shape.outer_radius_cm), True
    return 0.0, float(shape.bounding_radius_cm()), False


def annular_shells_overlap(
    center_distance_cm: float,
    a_inner_cm: float,
    a_outer_cm: float,
    b_inner_cm: float,
    b_outer_cm: float,
) -> bool:
    """Exact overlap test for two circular regions given by radial intervals [r_in, r_out].

    A solid disk is the interval [0, r_out]. Two such regions overlap when their outer disks
    meet (d <= r_out_a + r_out_b) and neither lies entirely inside the bore of the other
    (d + r_out_b > r_in_a and d + r_out_a > r_in_b). Boundary contact, as for nested
    concentric shells that share a radius, is not an overlap.
    """
    d = float(center_distance_cm)
    if d > a_outer_cm + b_outer_cm:
        return False
    if a_inner_cm > 0.0 and d + b_outer_cm <= a_inner_cm:
        return False
    return not (b_inner_cm > 0.0 and d + a_outer_cm <= b_inner_cm)


def check_block_channel_web_clearances(
    block_id: str,
    block_shape: str,
    block_span_cm: float,
    channels: list[dict[str, Any]],
    subparts: SubPartLibrary,
    orientation: str = "y",
) -> list[GeometryIssue]:
    """Check pairwise channel-to-channel web thickness and channel-to-block-edge clearance."""
    issues: list[GeometryIssue] = []
    half_span = 0.5 * float(block_span_cm)

    resolved: list[tuple[str, float, float, float, float, bool]] = []
    for idx, ch in enumerate(channels):
        cid = ch["component_id"]
        if cid not in subparts:
            continue
        r_in, r, annular = _radial_extent(subparts.require(cid).shape)
        x = float(ch.get("x_cm", 0.0))
        y = float(ch.get("y_cm", 0.0))
        resolved.append((f"{cid}[{idx}]", x, y, r, r_in, annular))

        if block_shape == "square":
            if abs(x) + r >= half_span or abs(y) + r >= half_span:
                issues.append(
                    GeometryIssue(
                        "OVERLAP_CHANNEL_EXCEEDS_BLOCK",
                        "error",
                        f"Block {block_id!r}: channel {cid!r} at ({x}, {y}) with r={r:.4f} cm "
                        f"crosses square block boundary (half-width={half_span:.4f} cm)",
                        f"{block_id}.{cid}[{idx}]",
                        suggested_fix=f"Move channel inward so |x|+r < {half_span:.4f} cm and |y|+r < {half_span:.4f} cm",
                        source_basis="Exact square boundary clearance: |x|+r < W/2 and |y|+r < W/2",
                    )
                )
        elif block_shape == "hexagonal":
            base_angles = (0.0, 60.0, 120.0) if orientation == "y" else (30.0, 90.0, 150.0)
            for deg in base_angles:
                th = math.radians(deg)
                proj = abs(x * math.cos(th) + y * math.sin(th)) + r
                if proj >= half_span:
                    issues.append(
                        GeometryIssue(
                            "OVERLAP_CHANNEL_EXCEEDS_HEX_BLOCK",
                            "error",
                            f"Block {block_id!r}: channel {cid!r} at ({x}, {y}) with r={r:.4f} cm "
                            f"crosses hexagonal block apothem ({half_span:.4f} cm)",
                            f"{block_id}.{cid}[{idx}]",
                            suggested_fix=f"Move channel inward so apothem projection + r < {half_span:.4f} cm",
                            source_basis="Exact hexagonal apothem clearance: |x*cos(theta)+y*sin(theta)| + r < F/2",
                        )
                    )
                    break

    for i in range(len(resolved)):
        name_i, xi, yi, ri, ri_in, ann_i = resolved[i]
        for j in range(i + 1, len(resolved)):
            name_j, xj, yj, rj, rj_in, ann_j = resolved[j]
            dist = math.hypot(xi - xj, yi - yj)
            web = dist - (ri + rj)
            if ann_i or ann_j:
                # Annular shells are checked on their true [r_in, r_out] radial intervals, so a
                # component lying wholly inside the bore of an annulus is not an overlap.
                overlaps = annular_shells_overlap(dist, ri_in, ri, rj_in, rj)
            else:
                overlaps = web <= 0.0
            if overlaps:
                issues.append(
                    GeometryIssue(
                        "OVERLAP_BLOCK_CHANNELS",
                        "error",
                        f"Block {block_id!r}: channels {name_i} and {name_j} overlap "
                        f"(center distance {dist:.4f} cm; radial intervals "
                        f"[{ri_in:.4f}, {ri:.4f}] and [{rj_in:.4f}, {rj:.4f}] cm)",
                        f"{block_id}:{name_i}<->{name_j}",
                        suggested_fix=f"Separate channel centers by more than {ri + rj:.4f} cm or reduce channel radii",
                        source_basis="Exact Euclidean circle clearance: sqrt((x1-x2)^2+(y1-y2)^2) - (r1+r2) > 0",
                    )
                )
    return issues


def check_missing_materials(
    subparts: SubPartLibrary,
    available_material_ids: set[str],
    radial_stack: RadialLayerStack | None = None,
) -> list[GeometryIssue]:
    """Verify every non-container sub-part and radial layer references an existing material."""
    issues: list[GeometryIssue] = []
    for part in subparts.all_parts():
        if part.is_void:
            issues.append(
                GeometryIssue(
                    "UNDEFINED_SUBPART_MATERIAL",
                    "error",
                    f"Sub-part {part.component_id!r} has no material_id and no children (undefined region)",
                    part.component_id,
                    suggested_fix=f"Assign a catalog material_id to {part.component_id!r}",
                    source_basis="Section 0.2 & 2.3: undefined regions and missing materials always block runs",
                )
            )
        elif part.material_id is not None and part.material_id not in available_material_ids:
            issues.append(
                GeometryIssue(
                    "MISSING_MATERIAL",
                    "error",
                    f"Sub-part {part.component_id!r} references missing material {part.material_id!r}",
                    part.component_id,
                    suggested_fix=f"Import material {part.material_id!r} from an official catalog or select an existing material",
                    source_basis="Section 2.3 pre-run check: every referenced material must exist",
                )
            )
        if part.interior_fill is not None and part.interior_fill not in available_material_ids:
            issues.append(
                GeometryIssue(
                    "MISSING_MATERIAL",
                    "error",
                    f"Sub-part {part.component_id!r} interior_fill references missing material {part.interior_fill!r}",
                    f"{part.component_id}.interior_fill",
                    suggested_fix=f"Import material {part.interior_fill!r} from an official catalog or select an existing material",
                    source_basis="Section 2.3 pre-run check: every referenced material must exist",
                )
            )
    if radial_stack is not None:
        for layer in radial_stack.layers:
            if layer.material_id is None:
                issues.append(
                    GeometryIssue(
                        "UNDEFINED_RADIAL_MATERIAL",
                        "error",
                        f"Radial layer {layer.layer_id!r} has no assigned material_id",
                        layer.layer_id,
                        suggested_fix=f"Assign a material_id to radial layer {layer.layer_id!r}",
                        source_basis="Section 2.3 pre-run check: undefined radial layer material",
                    )
                )
            elif layer.material_id not in available_material_ids:
                issues.append(
                    GeometryIssue(
                        "MISSING_RADIAL_MATERIAL",
                        "error",
                        f"Radial layer {layer.layer_id!r} references missing material {layer.material_id!r}",
                        layer.layer_id,
                        suggested_fix=f"Import material {layer.material_id!r} or select an available material",
                        source_basis="Section 2.3 pre-run check: missing radial material",
                    )
                )
    return issues


def run_prerun_geometry_checks(
    archetype_id: str,
    config: dict[str, Any],
    subparts: SubPartLibrary,
    available_material_ids: set[str],
    *,
    axial_stack: AxialStack | None = None,
    radial_stack: RadialLayerStack | None = None,
) -> PreRunGeometryReport:
    """Comprehensive pre-run geometry gate: overlaps, undefined regions, and missing materials.

    Never mutates config or subparts (no silent auto-adjust, Section 2.3).
    """
    issues: list[GeometryIssue] = []

    for err in subparts.validate_hierarchy():
        issues.append(GeometryIssue("HIERARCHY_ERROR", "error", err, "subparts"))

    arch = DEFAULT_REGISTRY.get(archetype_id)
    issues.extend(arch.validate_geometry(config, subparts))

    blank_report = check_blank_cells_before_run(archetype_id, config)
    if blank_report.run_blocked:
        issues.append(
            GeometryIssue(
                "UNDEFINED_BLANK_CELLS",
                "error",
                blank_report.warning_message,
                ", ".join(loc.index_label for loc in blank_report.locations),
                suggested_fix=blank_report.quick_fix_label,
                source_basis="Section 2.3 blank-cell rule",
            )
        )

    if archetype_id == "square_pin_lattice" and isinstance(config.get("pitch_cm"), int | float):
        pitch = float(config["pitch_cm"])
        for row in config.get("map", []):
            for cid in row:
                if cid and cid in subparts:
                    issues.extend(
                        check_lattice_coolant_clearance(
                            "square", pitch, subparts.require(cid).shape.bounding_radius_cm(), cid
                        )
                    )
                    break
    elif archetype_id == "hexagonal_pin_lattice" and isinstance(config.get("pitch_cm"), int | float):
        pitch = float(config["pitch_cm"])
        for ring in config.get("rings", []):
            for cid in ring:
                if cid and cid in subparts:
                    issues.extend(
                        check_lattice_coolant_clearance(
                            "hexagonal", pitch, subparts.require(cid).shape.bounding_radius_cm(), cid
                        )
                    )
                    break
    elif archetype_id in ("square_prismatic_block_core", "hexagonal_prismatic_block_core"):
        b_shape = "square" if archetype_id == "square_prismatic_block_core" else "hexagonal"
        pitch = float(config.get("block_pitch_cm", 0.0))
        block_walls = config.get("block_walls", {})
        for bid, wall in block_walls.items():
            if isinstance(wall, dict):
                w_mat = wall.get("material_id")
                if isinstance(w_mat, str) and w_mat.strip() and w_mat not in available_material_ids:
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
        if pitch > 0.0:
            for bid, placements in config.get("block_channels", {}).items():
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
                        subparts,
                        orientation=config.get("orientation", "y"),
                    )
                )
                for idx, pl in enumerate(placements):
                    pl_fill = pl.get("interior_fill")
                    if pl_fill is not None:
                        ch_id = pl.get("component_id", "")
                        if ch_id in subparts and not isinstance(subparts.require(ch_id).shape, AnnularShape):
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
                        if pl_fill not in available_material_ids:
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

    if axial_stack is not None:
        issues.extend(axial_stack.validate())
    if radial_stack is not None:
        issues.extend(radial_stack.validate())
        issues.extend(
            check_lattice_radial_clipping(
                archetype_id,
                config,
                radial_stack,
                available_material_ids,
            )
        )

    issues.extend(check_missing_materials(subparts, available_material_ids, radial_stack=radial_stack))

    overlap_count = sum(1 for i in issues if "OVERLAP" in i.code or "EXCEEDS_PITCH" in i.code)
    undefined_count = sum(
        1 for i in issues if "UNDEFINED" in i.code or "GAP" in i.code or "BLANK" in i.code
    )
    missing_mat_count = sum(1 for i in issues if "MISSING_" in i.code and "MATERIAL" in i.code)
    run_blocked = any(i.severity == "error" for i in issues)

    return PreRunGeometryReport(
        run_blocked=run_blocked,
        issues=tuple(issues),
        overlap_count=overlap_count,
        undefined_region_count=undefined_count,
        missing_material_count=missing_mat_count,
    )
