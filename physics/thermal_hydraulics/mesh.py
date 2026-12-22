"""Full-core 3D thermal-hydraulics mesh and channel map (M4-T03).

Maps every fuel pin or fuel channel and its associated coolant subchannel (or coolant
channel) of a validated design to 3D TH columns, then splits every column into axial
zones. Each 3D TH cell is indexed by (channel_id, radial_position, axial_zone).

Supported core geometry types:
- pin lattices, square and hexagonal (triangular), bare rods. Pin-centered subchannel:
  square A_flow = p^2 - pi r_o^2; hexagonal A_flow = (sqrt(3)/2) p^2 - pi r_o^2;
  P_heated = P_wetted = 2 pi r_o (bare rod outer clad surface); D_h = 4 A_flow / P_wetted.
- block cores: square or hexagonal block maps whose blocks hold placed pins (pins inside
  blocks, for example PWR/BWR assemblies) or placed channels (multiple channels in
  blocks, for example RBMK pressure tubes). Pin pitch is the minimum centre-to-centre
  distance between placed pin positions declared in the design. A pin inside an annular
  coolant tube uses an equal share of the tube flow area and wetted perimeter.
- pebble beds: axial/radial bed zones using the design target packing fraction
  (solid fraction; void fraction eps = 1 - packing fraction) and the pebble diameter from
  the pebble sub-part; superficial bed area A_bed = pi R_bed^2.
- molten-salt channels: annular or circular channels declared in concentric_rings
  designs (for example circulating fuel-salt annuli) with explicit D_h and flow area.

Axial zones: when the design declares axial_layers, the TH axial zones are uniform
subdivisions of the M3 tally axial mesh over the core bounding height (the same
linspace mesh used by physics/neutronics/tallies.py), and every tally zone must contain
fuel over its full height or over none of it. Otherwise axial_zones must be given
explicitly by the caller. Nothing is defaulted.

Channel positions are world (x, y) coordinates in the OpenMC model frame, so pin-instance
tallies can be matched to channels by position (see power_mapping.py).
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.geometry.archetypes.clipping import cell_outside_clip, parse_cylindrical_clip
from physics.geometry.shapes import AnnularShape, CircularShape
from physics.geometry.subparts import SubPart, SubPartKind, SubPartLibrary

CM_PER_M = 100.0

PIN_LATTICE_SQUARE = "pin_lattice_square"
PIN_LATTICE_HEXAGONAL = "pin_lattice_hexagonal"
BLOCK_CORE = "block_core"
PEBBLE_BED = "pebble_bed"
MOLTEN_SALT_CHANNEL = "molten_salt_channel"

FUEL_LAYER_FEATURES = frozenset({"enrichment_zone"})


class THMeshError(ValueError):
    """Raised when a design cannot be mapped to a 3D TH mesh without assumptions."""


@dataclass(frozen=True)
class THColumn:
    """One fuel pin, fuel channel or bed zone with its associated coolant region."""

    channel_id: str
    geometry_type: str
    radial_position: dict[str, Any]
    component_id: str
    x_cm: float
    y_cm: float
    coolant_region: str
    flow_area_m2: float
    wetted_perimeter_m: float
    heated_perimeter_m: float
    hydraulic_diameter_m: float
    fuel_cross_section_m2: float | None
    heat_source_cross_section_m2: float
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class THCell:
    """One 3D TH cell indexed by (channel_id, radial_position, axial_zone)."""

    channel_id: str
    radial_position: dict[str, Any]
    axial_zone: int
    geometry_type: str
    z_bottom_cm: float
    z_top_cm: float
    dz_m: float
    is_fuel_zone: bool
    flow_area_m2: float
    hydraulic_diameter_m: float
    heated_perimeter_m: float
    wetted_perimeter_m: float
    fuel_volume_m3: float | None
    heat_source_volume_m3: float
    heated_area_m2: float
    coolant_region: str

    @property
    def index(self) -> tuple[str, tuple[tuple[str, Any], ...], int]:
        return (self.channel_id, tuple(sorted(self.radial_position.items())), self.axial_zone)


@dataclass(frozen=True)
class THMesh:
    """Full-core 3D TH mesh."""

    archetype: str
    geometry_type: str
    columns: tuple[THColumn, ...]
    cells: tuple[THCell, ...]
    axial_zone_edges_cm: tuple[float, ...]
    axial_zone_is_fuel: tuple[bool, ...]
    axial_zone_source: str
    core_z_bounds_cm: tuple[float, float]
    notes: tuple[str, ...] = ()

    @property
    def axial_zone_count(self) -> int:
        return len(self.axial_zone_edges_cm) - 1

    def column_by_id(self) -> dict[str, THColumn]:
        return {c.channel_id: c for c in self.columns}


def design_sub_parts(design: Mapping[str, Any]) -> list[dict[str, Any]]:
    hierarchy = design.get("hierarchy")
    if isinstance(hierarchy, Mapping):
        return list(hierarchy.get("sub_parts", []))
    return list(design.get("sub_parts", []))


def design_library(design: Mapping[str, Any]) -> SubPartLibrary:
    lib = SubPartLibrary()
    for item in design_sub_parts(design):
        lib.add(SubPart.from_design_dict(item))
    return lib


def _descendants(part: SubPart, lib: SubPartLibrary) -> list[SubPart]:
    out: list[SubPart] = []
    stack = list(part.children)
    seen: set[str] = set()
    while stack:
        cid = stack.pop()
        if cid in seen:
            continue
        seen.add(cid)
        child = lib.require(cid)
        out.append(child)
        stack.extend(child.children)
    return out


def is_fuel_part(part: SubPart, lib: SubPartLibrary) -> bool:
    """A sub-part is fuel when it or a descendant is a fuel_pellet or has a fuel.* material."""
    for p in (part, *_descendants(part, lib)):
        if p.kind == SubPartKind.FUEL_PELLET:
            return True
        if p.material_id is not None and p.material_id.startswith("fuel."):
            return True
    return False


def _fuel_cross_section_cm2(part: SubPart, lib: SubPartLibrary) -> float | None:
    """Cross-sectional area of the fuel-bearing regions of a pin, pebble or channel."""
    candidates = [p for p in (part, *_descendants(part, lib)) if p.kind == SubPartKind.FUEL_PELLET]
    if not candidates:
        candidates = [
            p
            for p in (part, *_descendants(part, lib))
            if p.material_id is not None and p.material_id.startswith("fuel.")
        ]
    if not candidates:
        return None
    innermost = min(candidates, key=lambda p: p.shape.bounding_radius_cm())
    return float(innermost.shape.cross_sectional_area_cm2())


def _outer_radius_cm(part: SubPart) -> float:
    shape = part.shape
    if isinstance(shape, CircularShape | AnnularShape):
        return float(shape.outer_radius_cm)
    raise THMeshError(
        f"Sub-part {part.component_id!r} shape {shape.shape_kind!r} has no circular outer "
        "radius; the TH mesh supports circular and annular pins and channels."
    )


def _cm2_to_m2(a: float) -> float:
    return a / (CM_PER_M * CM_PER_M)


def _cm_to_m(x: float) -> float:
    return x / CM_PER_M


# --------------------------------------------------------------------------------------
# Axial zones
# --------------------------------------------------------------------------------------


def _design_axial_layers(design: Mapping[str, Any]) -> list[dict[str, Any]]:
    layers = design.get("axial_layers")
    if layers is None:
        hierarchy = design.get("hierarchy")
        if isinstance(hierarchy, Mapping):
            layers = hierarchy.get("axial_layers")
    return list(layers) if isinstance(layers, list) else []


def resolve_axial_zones(
    design: Mapping[str, Any],
    *,
    axial_zone_edges_cm: Sequence[float] | None,
    axial_zones: int | None,
) -> tuple[tuple[float, ...], tuple[bool, ...], str, tuple[float, float]]:
    config = design.get("archetype_config")
    if not isinstance(config, Mapping):
        raise THMeshError("Design snapshot is missing archetype_config.")
    height_key = "cylinder_height_cm" if design.get("archetype") == "pebble_bed" else "height_cm"
    if height_key not in config:
        raise THMeshError(f"archetype_config is missing {height_key}.")
    height = float(config[height_key])
    core_bounds = (-0.5 * height, 0.5 * height)

    if axial_zone_edges_cm is not None and axial_zones is not None:
        raise THMeshError("Give either axial_zone_edges_cm or axial_zones, not both.")

    layers = _design_axial_layers(design)
    if axial_zone_edges_cm is not None:
        edges = tuple(float(z) for z in axial_zone_edges_cm)
        if len(edges) < 2 or any(b <= a for a, b in itertools.pairwise(edges)):
            raise THMeshError("axial_zone_edges_cm must be strictly increasing with >= 2 edges.")
        source = "caller_axial_zone_edges_cm"
    else:
        if axial_zones is None:
            if not layers:
                raise THMeshError(
                    "Axial zones are not defined: the design declares no axial_layers and the "
                    "caller gave neither axial_zone_edges_cm (for example the M3 tally z edges) "
                    "nor axial_zones. Axial zones are never defaulted."
                )
            raise THMeshError(
                "axial_zones is required: pass the M3 tally axial zone count (10-20) or the "
                "tally z_edges_cm so the TH axial zones coincide with the tally axial zones."
            )
        n = int(axial_zones)
        if n < 1:
            raise THMeshError(f"axial_zones must be >= 1, got {axial_zones!r}")
        lo, hi = core_bounds
        edges = tuple(lo + (hi - lo) * i / n for i in range(n + 1))
        source = "uniform_subdivisions_of_core_height_matching_m3_tally_mesh"

    fuel_flags: list[bool] = []
    if layers:
        fuel_intervals = [
            (float(layer["z_bottom_cm"]), float(layer["z_top_cm"]))
            for layer in layers
            if layer.get("feature") in FUEL_LAYER_FEATURES
        ]
        if not fuel_intervals:
            raise THMeshError("axial_layers declares no enrichment_zone (active fuel) layer.")
        fuel_bottom = min(a for a, _ in fuel_intervals)
        fuel_top = max(b for _, b in fuel_intervals)
        if abs((fuel_top - fuel_bottom) - height) > 1.0e-9 * max(1.0, height):
            raise THMeshError(
                f"Active fuel height {fuel_top - fuel_bottom} cm in axial_layers does not equal "
                f"the core height {height} cm used by the M3 tally axial mesh; axial zones "
                "cannot be aligned without an assumption."
            )
        shift = -0.5 * height - fuel_bottom
        fuel_intervals = [(a + shift, b + shift) for a, b in fuel_intervals]
        tol = 1.0e-9 * max(1.0, height)
        for zb, zt in itertools.pairwise(edges):
            overlap = sum(
                max(0.0, min(zt, fb) - max(zb, fa)) for fa, fb in fuel_intervals
            )
            if overlap <= tol:
                fuel_flags.append(False)
            elif abs(overlap - (zt - zb)) <= tol:
                fuel_flags.append(True)
            else:
                raise THMeshError(
                    f"TH axial zone [{zb}, {zt}] cm partially overlaps the active fuel "
                    "layers; choose axial zones aligned with the declared axial_layers."
                )
    else:
        fuel_flags = [True] * (len(edges) - 1)
    return edges, tuple(fuel_flags), source, core_bounds


# --------------------------------------------------------------------------------------
# Lattice positions
# --------------------------------------------------------------------------------------


def _square_positions(grid: Sequence[Sequence[str]], pitch: float) -> list[tuple[int, int, str, float, float]]:
    nrows = len(grid)
    ncols = len(grid[0])
    llx = -0.5 * ncols * pitch
    lly = -0.5 * nrows * pitch
    out = []
    for r_idx, row in enumerate(grid):
        iy = nrows - 1 - r_idx
        for c_idx, cid in enumerate(row):
            x = llx + (c_idx + 0.5) * pitch
            y = lly + (iy + 0.5) * pitch
            out.append((r_idx, c_idx, cid, x, y))
    return out


def _hex_ring_positions(
    rings: Sequence[Sequence[str]], pitch: float, orientation: str
) -> list[tuple[int, int, int, str, float, float]]:
    """Hex lattice positions using the OpenMC HexLattice index conventions."""
    n_rings = len(rings)
    out = []
    for idx, ring in enumerate(rings):
        ring_no = n_rings - idx  # OpenMC outer ring number (1 = centre)
        for pos, cid in enumerate(ring):
            if ring_no == 1:
                alpha, y_or_x = 0, 0
            else:
                side = (ring_no - 1)
                leg = pos // side
                step = pos % side
                # OpenMC stores ring universes in a fixed order; compute axial coordinates
                # from the (x, alpha) / (alpha, y) basis used by HexLattice.
                corners = _hex_ring_corners(ring_no - 1, orientation)
                a, b = corners[leg]
                da, db = corners[(leg + 1) % 6]
                alpha = a + (da - a) * step // side
                y_or_x = b + (db - b) * step // side
            if orientation == "x":
                ix, ia = y_or_x, alpha
                x = (ix + 0.5 * ia) * pitch
                y = math.sqrt(0.75) * pitch * ia
                out.append((idx, pos, ring_no - 1, cid, x, y))
            else:
                ia, iy = alpha, y_or_x
                x = math.sqrt(0.75) * pitch * ia
                y = (0.5 * ia + iy) * pitch
                out.append((idx, pos, ring_no - 1, cid, x, y))
    return out


def _hex_ring_corners(r: int, orientation: str) -> list[tuple[int, int]]:
    """Return the six corner indices of ring radius r in traversal order.

    Orientation y uses (alpha, y); orientation x uses (x, alpha). The traversal follows
    OpenMC HexLattice._natural_indices ordering only in ring membership; the absolute
    position index order is resolved by matching coordinates, so any consistent starting
    corner is acceptable for geometry.
    """
    if orientation == "x":
        return [(r, 0), (0, r), (-r, r), (-r, 0), (0, -r), (r, -r)]
    return [(0, -r), (r, -r), (r, 0), (0, r), (-r, r), (-r, 0)]


def _min_pair_distance(points: Sequence[tuple[float, float]]) -> float | None:
    best: float | None = None
    for i in range(len(points)):
        for j in range(i + 1, len(points)):
            d = math.dist(points[i], points[j])
            if d > 0.0 and (best is None or d < best):
                best = d
    return best


def _square_subchannel(pitch_cm: float, r_outer_cm: float) -> tuple[float, float, float, float]:
    a_flow = pitch_cm * pitch_cm - math.pi * r_outer_cm * r_outer_cm
    perim = 2.0 * math.pi * r_outer_cm
    if a_flow <= 0.0:
        raise THMeshError("Pin outer radius leaves no coolant flow area in the square subchannel.")
    return a_flow, perim, perim, 4.0 * a_flow / perim


def _hex_subchannel(pitch_cm: float, r_outer_cm: float) -> tuple[float, float, float, float]:
    a_flow = (math.sqrt(3.0) / 2.0) * pitch_cm * pitch_cm - math.pi * r_outer_cm * r_outer_cm
    perim = 2.0 * math.pi * r_outer_cm
    if a_flow <= 0.0:
        raise THMeshError("Pin outer radius leaves no coolant flow area in the hexagonal subchannel.")
    return a_flow, perim, perim, 4.0 * a_flow / perim


def _pin_column(
    *,
    channel_id: str,
    geometry_type: str,
    radial_position: dict[str, Any],
    part: SubPart,
    lib: SubPartLibrary,
    x: float,
    y: float,
    subchannel: tuple[float, float, float, float],
    extra: dict[str, Any] | None = None,
) -> THColumn:
    a_flow, p_wet, p_heat, d_h = subchannel
    fuel = _fuel_cross_section_cm2(part, lib)
    return THColumn(
        channel_id=channel_id,
        geometry_type=geometry_type,
        radial_position=radial_position,
        component_id=part.component_id,
        x_cm=x,
        y_cm=y,
        coolant_region="pin_subchannel",
        flow_area_m2=_cm2_to_m2(a_flow),
        wetted_perimeter_m=_cm_to_m(p_wet),
        heated_perimeter_m=_cm_to_m(p_heat),
        hydraulic_diameter_m=_cm_to_m(d_h),
        fuel_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else None,
        heat_source_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else 0.0,
        extra=dict(extra or {}),
    )


# --------------------------------------------------------------------------------------
# Geometry builders
# --------------------------------------------------------------------------------------


def _build_pin_lattice(design: Mapping[str, Any], lib: SubPartLibrary) -> tuple[list[THColumn], list[str]]:
    archetype = str(design["archetype"])
    config = design["archetype_config"]
    pitch = float(config["pitch_cm"])
    columns: list[THColumn] = []
    notes: list[str] = []
    if archetype == "square_pin_lattice":
        gtype = PIN_LATTICE_SQUARE
        grid = config["map"]
        clip = parse_cylindrical_clip(dict(config))
        positions = []
        for r_idx, c_idx, cid, x, y in _square_positions(grid, pitch):
            if clip is not None and cell_outside_clip(
                r_idx, c_idx, len(grid), len(grid[0]), pitch, clip.radius_cm
            ):
                continue
            positions.append(({"row": r_idx, "column": c_idx}, cid, x, y))
        sub_fn = _square_subchannel
    else:
        gtype = PIN_LATTICE_HEXAGONAL
        rings = config["rings"]
        orientation = str(config.get("orientation", "y"))
        positions = [
            ({"ring_index": idx, "position": pos, "ring_number": rn, "orientation": orientation}, cid, x, y)
            for idx, pos, rn, cid, x, y in _hex_ring_positions(rings, pitch, orientation)
        ]
        sub_fn = _hex_subchannel
    skipped = 0
    for radial, cid, x, y in positions:
        if cid == "":
            continue
        part = lib.require(cid)
        if not is_fuel_part(part, lib):
            skipped += 1
            continue
        r_o = _outer_radius_cm(part)
        key = "_".join(f"{k}{v}" for k, v in radial.items() if k != "orientation")
        columns.append(
            _pin_column(
                channel_id=f"pin_{key}",
                geometry_type=gtype,
                radial_position=radial,
                part=part,
                lib=lib,
                x=x,
                y=y,
                subchannel=sub_fn(pitch, r_o),
                extra={"lattice_pitch_cm": pitch, "rod_surface": "bare"},
            )
        )
    if skipped:
        notes.append(f"{skipped} non-fuel lattice positions (control, guide or blank) are not TH fuel channels.")
    notes.append(
        "Pin subchannels are pin-centered unit cells of bare rods; wire-wrap geometry is not "
        "declared by the M2 pin lattice design format."
    )
    return columns, notes


def _block_positions(design: Mapping[str, Any]) -> list[tuple[dict[str, Any], str]]:
    archetype = str(design["archetype"])
    config = design["archetype_config"]
    pitch = float(config["block_pitch_cm"])
    out: list[tuple[dict[str, Any], str]] = []
    if archetype == "square_prismatic_block_core":
        grid = config["map"]
        clip = parse_cylindrical_clip(dict(config))
        for r_idx, c_idx, cid, x, y in _square_positions(grid, pitch):
            if clip is not None and cell_outside_clip(
                r_idx, c_idx, len(grid), len(grid[0]), pitch, clip.radius_cm
            ):
                continue
            out.append(({"row": r_idx, "column": c_idx, "x_cm": x, "y_cm": y}, cid))
    else:
        orientation = str(config.get("orientation", "y"))
        for idx, pos, rn, cid, x, y in _hex_ring_positions(config["rings"], pitch, orientation):
            out.append(
                (
                    {"ring_index": idx, "position": pos, "ring_number": rn, "x_cm": x, "y_cm": y},
                    cid,
                )
            )
    return out


def _build_block_core(design: Mapping[str, Any], lib: SubPartLibrary) -> tuple[list[THColumn], list[str]]:
    config = design["archetype_config"]
    block_channels: Mapping[str, list[dict[str, Any]]] = config.get("block_channels", {})
    block_walls: Mapping[str, dict[str, Any]] = config.get("block_walls", {})
    columns: list[THColumn] = []
    notes: list[str] = []
    blocks = _block_positions(design)
    cache: dict[str, list[THColumn]] = {}
    for radial, bid in blocks:
        if bid == "":
            continue
        block = lib.require(bid)
        placements = block_channels.get(bid)
        if not placements:
            if is_fuel_part(block, lib):
                raise THMeshError(
                    f"Block {bid!r} contains fuel but declares no block_channels placements."
                )
            continue
        if bid not in cache:
            cache[bid] = _block_template(bid, block, placements, block_walls.get(bid), lib, notes)
        bx = float(radial["x_cm"])
        by = float(radial["y_cm"])
        bkey = "_".join(
            f"{k}{v}" for k, v in radial.items() if k not in ("x_cm", "y_cm")
        )
        for tmpl in cache[bid]:
            rp = {k: v for k, v in radial.items() if k not in ("x_cm", "y_cm")}
            rp.update(tmpl.radial_position)
            columns.append(
                THColumn(
                    channel_id=f"block_{bkey}__{tmpl.channel_id}",
                    geometry_type=BLOCK_CORE,
                    radial_position=rp,
                    component_id=tmpl.component_id,
                    x_cm=bx + tmpl.x_cm,
                    y_cm=by + tmpl.y_cm,
                    coolant_region=tmpl.coolant_region,
                    flow_area_m2=tmpl.flow_area_m2,
                    wetted_perimeter_m=tmpl.wetted_perimeter_m,
                    heated_perimeter_m=tmpl.heated_perimeter_m,
                    hydraulic_diameter_m=tmpl.hydraulic_diameter_m,
                    fuel_cross_section_m2=tmpl.fuel_cross_section_m2,
                    heat_source_cross_section_m2=tmpl.heat_source_cross_section_m2,
                    extra={**tmpl.extra, "block_id": bid, "block_center_cm": [bx, by]},
                )
            )
    return columns, notes


def _inside_objects(
    tube: SubPart, tx: float, ty: float, placements: Sequence[dict[str, Any]], lib: SubPartLibrary
) -> list[tuple[SubPart, float, float]]:
    assert isinstance(tube.shape, AnnularShape)
    r_in = float(tube.shape.inner_radius_cm)
    found = []
    for p in placements:
        part = lib.require(p["component_id"])
        if part is tube:
            continue
        px = float(p.get("x_cm", 0.0))
        py = float(p.get("y_cm", 0.0))
        if part.component_id == tube.component_id and px == tx and py == ty:
            continue
        if math.hypot(px - tx, py - ty) + part.shape.bounding_radius_cm() <= r_in + 1.0e-9:
            found.append((part, px, py))
    return found


def _block_template(
    bid: str,
    block: SubPart,
    placements: Sequence[dict[str, Any]],
    wall: dict[str, Any] | None,
    lib: SubPartLibrary,
    notes: list[str],
) -> list[THColumn]:
    parts = [(lib.require(p["component_id"]), float(p.get("x_cm", 0.0)), float(p.get("y_cm", 0.0)), i)
             for i, p in enumerate(placements)]
    tubes = [
        (part, x, y, i)
        for part, x, y, i in parts
        if isinstance(part.shape, AnnularShape)
        and part.kind == SubPartKind.CHANNEL
        and any(
            is_fuel_part(o, lib)
            for o, _, _ in _inside_objects(part, x, y, placements, lib)
        )
    ]
    columns: list[THColumn] = []
    if tubes:
        for tube, tx, ty, ti in tubes:
            assert isinstance(tube.shape, AnnularShape)
            inside = _inside_objects(tube, tx, ty, placements, lib)
            r_in = float(tube.shape.inner_radius_cm)
            solid = sum(o.shape.cross_sectional_area_cm2() for o, _, _ in inside)
            a_flow = math.pi * r_in * r_in - solid
            p_wet = 2.0 * math.pi * r_in + sum(
                2.0 * math.pi * o.shape.bounding_radius_cm() for o, _, _ in inside
            )
            if a_flow <= 0.0:
                raise THMeshError(f"Coolant tube {tube.component_id!r} has no flow area.")
            d_h = 4.0 * a_flow / p_wet
            fuel_pins = [(o, x, y) for o, x, y in inside if is_fuel_part(o, lib)]
            n = len(fuel_pins)
            for k, (pin, px, py) in enumerate(fuel_pins):
                r_o = _outer_radius_cm(pin)
                fuel = _fuel_cross_section_cm2(pin, lib)
                columns.append(
                    THColumn(
                        channel_id=f"tube{ti}_pin{k}",
                        geometry_type=BLOCK_CORE,
                        radial_position={"placement": ti, "pin_in_tube": k},
                        component_id=pin.component_id,
                        x_cm=px,
                        y_cm=py,
                        coolant_region="coolant_tube_shared",
                        flow_area_m2=_cm2_to_m2(a_flow / n),
                        wetted_perimeter_m=_cm_to_m(p_wet / n),
                        heated_perimeter_m=_cm_to_m(2.0 * math.pi * r_o),
                        hydraulic_diameter_m=_cm_to_m(d_h),
                        fuel_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else None,
                        heat_source_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else 0.0,
                        extra={
                            "tube_component_id": tube.component_id,
                            "tube_flow_area_m2": _cm2_to_m2(a_flow),
                            "tube_wetted_perimeter_m": _cm_to_m(p_wet),
                            "fuel_pins_in_tube": n,
                            "flow_area_share": "equal share of tube flow area per fuel pin",
                        },
                    )
                )
        return columns

    fuel_pins = [(part, x, y, i) for part, x, y, i in parts if is_fuel_part(part, lib)]
    if fuel_pins:
        if any(part.kind != SubPartKind.PIN for part, _, _, _ in fuel_pins):
            # Fuel channels (for example compacts) placed in blocks are handled below.
            fuel_pins_only = [fp for fp in fuel_pins if fp[0].kind == SubPartKind.PIN]
        else:
            fuel_pins_only = fuel_pins
        if fuel_pins_only:
            pts = [(x, y) for _, x, y, _ in parts]
            pin_pitch = _min_pair_distance(pts)
            if pin_pitch is None:
                raise THMeshError(f"Block {bid!r} has a single placement; pin pitch is undefined.")
            if wall is not None:
                side = float(wall["inner_width_cm"])
                region_area = side * side
                region = "channel_box_interior"
            else:
                region_area = float(block.shape.cross_sectional_area_cm2())
                region = "block_interior"
            non_fuel_area = sum(
                part.shape.cross_sectional_area_cm2()
                for part, _, _, _ in parts
                if not is_fuel_part(part, lib)
            )
            pin_area = sum(math.pi * _outer_radius_cm(p) ** 2 for p, _, _, _ in fuel_pins_only)
            coolant_area = region_area - pin_area - non_fuel_area
            share = coolant_area / len(fuel_pins_only)
            arrangement = _arrangement([(x, y) for _, x, y, _ in parts], pin_pitch)
            for pin, px, py, i in fuel_pins_only:
                r_o = _outer_radius_cm(pin)
                unit = (
                    _square_subchannel(pin_pitch, r_o)
                    if arrangement == "square"
                    else _hex_subchannel(pin_pitch, r_o)
                )
                fuel = _fuel_cross_section_cm2(pin, lib)
                columns.append(
                    THColumn(
                        channel_id=f"pin{i}",
                        geometry_type=BLOCK_CORE,
                        radial_position={"placement": i},
                        component_id=pin.component_id,
                        x_cm=px,
                        y_cm=py,
                        coolant_region="pin_subchannel",
                        flow_area_m2=_cm2_to_m2(unit[0]),
                        wetted_perimeter_m=_cm_to_m(unit[2]),
                        heated_perimeter_m=_cm_to_m(unit[3 - 1]),
                        hydraulic_diameter_m=_cm_to_m(unit[3]),
                        fuel_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else None,
                        heat_source_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else 0.0,
                        extra={
                            "pin_pitch_cm": pin_pitch,
                            "pin_arrangement": arrangement,
                            "rod_surface": "bare",
                            "block_coolant_region": region,
                            "block_coolant_area_m2": _cm2_to_m2(coolant_area),
                            "block_average_flow_area_per_fuel_pin_m2": _cm2_to_m2(share),
                        },
                    )
                )
            return columns

    # Multiple channels in blocks: fuel channels and coolant channels.
    return _channel_block_template(bid, block, parts, lib)


def _arrangement(points: Sequence[tuple[float, float]], pitch: float) -> str:
    """Classify a placement pattern as square or hexagonal from nearest-neighbour angles."""
    tol = 1.0e-6 * max(1.0, pitch)
    angles: list[float] = []
    for i, p in enumerate(points):
        for j, q in enumerate(points):
            if i != j and abs(math.dist(p, q) - pitch) <= tol:
                angles.append(math.degrees(math.atan2(q[1] - p[1], q[0] - p[0])) % 180.0)
    if not angles:
        return "square"
    diffs = [min(abs(a - b), 180.0 - abs(a - b)) for a in angles for b in angles]
    if any(abs(d - 60.0) < 1.0 for d in diffs) and not any(abs(d - 90.0) < 1.0 for d in diffs):
        return "hexagonal"
    return "square"


def _channel_block_template(
    bid: str,
    block: SubPart,
    parts: Sequence[tuple[SubPart, float, float, int]],
    lib: SubPartLibrary,
) -> list[THColumn]:
    columns: list[THColumn] = []
    coolant_channels = [
        (part, x, y, i)
        for part, x, y, i in parts
        if not is_fuel_part(part, lib)
        and (part.kind in (SubPartKind.CHANNEL, SubPartKind.COOLANT_REGION))
    ]
    fuel_channels = [(part, x, y, i) for part, x, y, i in parts if is_fuel_part(part, lib)]
    if not fuel_channels:
        return columns
    pts = [(x, y) for _, x, y, _ in parts]
    pitch = _min_pair_distance(pts)
    for part, x, y, i in fuel_channels:
        fuel = _fuel_cross_section_cm2(part, lib)
        if isinstance(part.shape, AnnularShape) and part.interior_fill is not None:
            r_in = float(part.shape.inner_radius_cm)
            a_flow = math.pi * r_in * r_in
            p = 2.0 * math.pi * r_in
            columns.append(
                THColumn(
                    channel_id=f"channel{i}",
                    geometry_type=BLOCK_CORE,
                    radial_position={"placement": i},
                    component_id=part.component_id,
                    x_cm=x,
                    y_cm=y,
                    coolant_region="channel_bore",
                    flow_area_m2=_cm2_to_m2(a_flow),
                    wetted_perimeter_m=_cm_to_m(p),
                    heated_perimeter_m=_cm_to_m(p),
                    hydraulic_diameter_m=_cm_to_m(4.0 * a_flow / p),
                    fuel_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else None,
                    heat_source_cross_section_m2=_cm2_to_m2(part.shape.cross_sectional_area_cm2()),
                    extra={"channel_pitch_cm": pitch},
                )
            )
            continue
        if not coolant_channels:
            raise THMeshError(
                f"Block {bid!r} has fuel channels but no coolant channels or pins-inside-block "
                "coolant region that can be associated."
            )
        nearest = min(coolant_channels, key=lambda c: math.hypot(c[1] - x, c[2] - y))
        assoc = [
            fc
            for fc in fuel_channels
            if min(coolant_channels, key=lambda c: math.hypot(c[1] - fc[1], c[2] - fc[2]))[3]
            == nearest[3]
        ]
        cpart = nearest[0]
        if isinstance(cpart.shape, CircularShape):
            a = math.pi * float(cpart.shape.outer_radius_cm) ** 2
            p = 2.0 * math.pi * float(cpart.shape.outer_radius_cm)
        elif isinstance(cpart.shape, AnnularShape):
            a = math.pi * float(cpart.shape.inner_radius_cm) ** 2
            p = 2.0 * math.pi * float(cpart.shape.inner_radius_cm)
        else:
            raise THMeshError(
                f"Coolant channel {cpart.component_id!r} shape {cpart.shape.shape_kind!r} is not "
                "circular or annular."
            )
        n = len(assoc)
        columns.append(
            THColumn(
                channel_id=f"fuel_channel{i}",
                geometry_type=BLOCK_CORE,
                radial_position={"placement": i},
                component_id=part.component_id,
                x_cm=x,
                y_cm=y,
                coolant_region="associated_coolant_channel",
                flow_area_m2=_cm2_to_m2(a / n),
                wetted_perimeter_m=_cm_to_m(p / n),
                heated_perimeter_m=_cm_to_m(p / n),
                hydraulic_diameter_m=_cm_to_m(4.0 * a / p),
                fuel_cross_section_m2=_cm2_to_m2(fuel) if fuel is not None else None,
                heat_source_cross_section_m2=_cm2_to_m2(part.shape.cross_sectional_area_cm2()),
                extra={
                    "coolant_channel_component_id": cpart.component_id,
                    "coolant_channel_placement": nearest[3],
                    "fuel_channels_per_coolant_channel": n,
                    "channel_pitch_cm": pitch,
                },
            )
        )
    return columns


def _build_pebble_bed(
    design: Mapping[str, Any],
    lib: SubPartLibrary,
    radial_zone_edges_cm: Sequence[float] | None,
) -> tuple[list[THColumn], list[str]]:
    config = design["archetype_config"]
    r_bed = float(config["cylinder_radius_cm"])
    pf = float(config["target_packing_fraction"])
    pebble = lib.require(config["pebble_component_id"])
    d_p_cm = 2.0 * float(pebble.shape.bounding_radius_cm())
    eps = 1.0 - pf
    if radial_zone_edges_cm is None:
        edges = [0.0, r_bed]
        radial_source = "single_radial_zone_full_bed"
    else:
        edges = [float(v) for v in radial_zone_edges_cm]
        if (
            len(edges) < 2
            or edges[0] != 0.0
            or abs(edges[-1] - r_bed) > 1.0e-9 * r_bed
            or any(b <= a for a, b in itertools.pairwise(edges))
        ):
            raise THMeshError(
                "radial_zone_edges_cm must be strictly increasing from 0 to cylinder_radius_cm."
            )
        radial_source = "caller_radial_zone_edges_cm"
    a_bed_cm2 = math.pi * r_bed * r_bed
    columns: list[THColumn] = []
    for ir, (r0, r1) in enumerate(itertools.pairwise(edges)):
        zone_area = math.pi * (r1 * r1 - r0 * r0)
        columns.append(
            THColumn(
                channel_id=f"bed_radial_{ir}",
                geometry_type=PEBBLE_BED,
                radial_position={"radial_zone": ir, "r_inner_cm": r0, "r_outer_cm": r1},
                component_id=pebble.component_id,
                x_cm=0.0,
                y_cm=0.0,
                coolant_region="pebble_bed_void",
                flow_area_m2=_cm2_to_m2(zone_area * eps),
                wetted_perimeter_m=_cm_to_m(zone_area * pf * 6.0 / d_p_cm),
                heated_perimeter_m=_cm_to_m(zone_area * pf * 6.0 / d_p_cm),
                hydraulic_diameter_m=_cm_to_m(d_p_cm),
                fuel_cross_section_m2=None,
                heat_source_cross_section_m2=_cm2_to_m2(zone_area),
                extra={
                    "packing_fraction_solid": pf,
                    "void_fraction_eps": eps,
                    "pebble_diameter_cm": d_p_cm,
                    "bed_superficial_area_m2": _cm2_to_m2(a_bed_cm2),
                    "zone_superficial_area_m2": _cm2_to_m2(zone_area),
                    "radial_zone_source": radial_source,
                    "hydraulic_diameter_definition": "pebble diameter D_p (packed-bed length scale)",
                    "wetted_perimeter_definition": "pebble surface area per unit bed height, 6 (1 - eps) A_zone / D_p",
                    "heat_source_volume_basis": "bed_volume",
                },
            )
        )
    return columns, [
        "Pebble-bed heat source volume is the bed zone volume; q''' is bed-average volumetric power."
    ]


def _build_molten_salt_channels(
    design: Mapping[str, Any], lib: SubPartLibrary
) -> tuple[list[THColumn], list[str]]:
    config = design["archetype_config"]
    columns: list[THColumn] = []
    for ring in config["rings"]:
        cid = ring["component_id"]
        if cid == "":
            continue
        part = lib.require(cid)
        r_in = float(ring["inner_radius_cm"])
        r_out = float(ring["outer_radius_cm"])
        if r_out <= r_in:
            raise THMeshError(f"Ring {ring['ring_id']!r} outer radius must exceed inner radius.")
        a = math.pi * (r_out * r_out - r_in * r_in)
        p = 2.0 * math.pi * (r_out + r_in)
        fuel = is_fuel_part(part, lib)
        columns.append(
            THColumn(
                channel_id=f"ring_{ring['ring_id']}",
                geometry_type=MOLTEN_SALT_CHANNEL,
                radial_position={"ring_id": ring["ring_id"], "r_inner_cm": r_in, "r_outer_cm": r_out},
                component_id=cid,
                x_cm=0.0,
                y_cm=0.0,
                coolant_region="channel_interior",
                flow_area_m2=_cm2_to_m2(a),
                wetted_perimeter_m=_cm_to_m(p),
                heated_perimeter_m=_cm_to_m(p),
                hydraulic_diameter_m=_cm_to_m(2.0 * (r_out - r_in)),
                fuel_cross_section_m2=_cm2_to_m2(a) if fuel else None,
                heat_source_cross_section_m2=_cm2_to_m2(a),
                extra={
                    "fuel_bearing": fuel,
                    "heat_source_volume_basis": "channel_volume" if fuel else "no_internal_fuel",
                    "material_id": part.material_id,
                },
            )
        )
    return columns, [
        (
            "Concentric ring channels use D_h = 2 (r_outer - r_inner); internally heated fuel-salt "
        "channels report q''' over the channel volume."
        )
    ]


def geometry_type_for_design(design: Mapping[str, Any]) -> str:
    archetype = str(design.get("archetype"))
    if archetype == "square_pin_lattice":
        return PIN_LATTICE_SQUARE
    if archetype == "hexagonal_pin_lattice":
        return PIN_LATTICE_HEXAGONAL
    if archetype in ("square_prismatic_block_core", "hexagonal_prismatic_block_core"):
        return BLOCK_CORE
    if archetype == "pebble_bed":
        return PEBBLE_BED
    if archetype == "concentric_rings":
        return MOLTEN_SALT_CHANNEL
    raise THMeshError(f"Unsupported archetype {archetype!r} for the 3D TH mesh.")


def build_th_mesh(
    design: Mapping[str, Any],
    *,
    axial_zone_edges_cm: Sequence[float] | None = None,
    axial_zones: int | None = None,
    radial_zone_edges_cm: Sequence[float] | None = None,
) -> THMesh:
    """Build the full-core 3D TH mesh and channel map for a design snapshot."""
    lib = design_library(design)
    gtype = geometry_type_for_design(design)
    if gtype in (PIN_LATTICE_SQUARE, PIN_LATTICE_HEXAGONAL):
        columns, notes = _build_pin_lattice(design, lib)
    elif gtype == BLOCK_CORE:
        columns, notes = _build_block_core(design, lib)
    elif gtype == PEBBLE_BED:
        columns, notes = _build_pebble_bed(design, lib, radial_zone_edges_cm)
    else:
        columns, notes = _build_molten_salt_channels(design, lib)
    if not columns:
        raise THMeshError("No fuel pin, fuel channel or bed zone found in the design.")
    ids = [c.channel_id for c in columns]
    if len(set(ids)) != len(ids):
        raise THMeshError("Duplicate TH channel_id generated.")

    edges, fuel_flags, source, core_bounds = resolve_axial_zones(
        design, axial_zone_edges_cm=axial_zone_edges_cm, axial_zones=axial_zones
    )
    cells: list[THCell] = []
    for col in columns:
        for iz, (zb, zt) in enumerate(itertools.pairwise(edges)):
            dz_m = _cm_to_m(zt - zb)
            fuel_zone = fuel_flags[iz]
            fuel_vol = (
                col.fuel_cross_section_m2 * dz_m if col.fuel_cross_section_m2 is not None else None
            )
            cells.append(
                THCell(
                    channel_id=col.channel_id,
                    radial_position=dict(col.radial_position),
                    axial_zone=iz,
                    geometry_type=col.geometry_type,
                    z_bottom_cm=zb,
                    z_top_cm=zt,
                    dz_m=dz_m,
                    is_fuel_zone=fuel_zone,
                    flow_area_m2=col.flow_area_m2,
                    hydraulic_diameter_m=col.hydraulic_diameter_m,
                    heated_perimeter_m=col.heated_perimeter_m,
                    wetted_perimeter_m=col.wetted_perimeter_m,
                    fuel_volume_m3=fuel_vol,
                    heat_source_volume_m3=col.heat_source_cross_section_m2 * dz_m,
                    heated_area_m2=col.heated_perimeter_m * dz_m,
                    coolant_region=col.coolant_region,
                )
            )
    return THMesh(
        archetype=str(design.get("archetype")),
        geometry_type=gtype,
        columns=tuple(columns),
        cells=tuple(cells),
        axial_zone_edges_cm=edges,
        axial_zone_is_fuel=fuel_flags,
        axial_zone_source=source,
        core_z_bounds_cm=core_bounds,
        notes=tuple(notes),
    )
