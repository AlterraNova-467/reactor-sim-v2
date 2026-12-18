"""Blank-cell handling, pre-run blocking, and core growth (Sections 0.9 and 2.3, M2-T09).

Rules enforced:
- Blank cells remain empty string ("") in the design file and void (fill=None) in OpenMC.
- Boric acid or any other placeholder material is NEVER inserted.
- Pre-run check warns the user and blocks the run with a quick-fix action whenever
  any blank/void cell remains.
- Core growth:
  - A blank core grown repeatedly stays uniformly void ("").
  - A patterned core grown extends the existing pattern seamlessly into new cells.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class BlankCellLocation:
    index_label: str
    row: int | None = None
    col: int | None = None
    ring: int | None = None
    position: int | None = None


@dataclass(frozen=True)
class BlankCellReport:
    blank_count: int
    locations: tuple[BlankCellLocation, ...]
    run_blocked: bool
    warning_message: str
    quick_fix_label: str


def find_blank_cells_square(grid: list[list[str]]) -> list[BlankCellLocation]:
    found: list[BlankCellLocation] = []
    for r_idx, row in enumerate(grid):
        for c_idx, cell in enumerate(row):
            if cell == "":
                found.append(
                    BlankCellLocation(index_label=f"map[{r_idx}][{c_idx}]", row=r_idx, col=c_idx)
                )
    return found


def find_blank_cells_hex(rings: list[list[str]]) -> list[BlankCellLocation]:
    found: list[BlankCellLocation] = []
    for r_idx, ring in enumerate(rings):
        for pos, cell in enumerate(ring):
            if cell == "":
                found.append(
                    BlankCellLocation(
                        index_label=f"rings[{r_idx}][{pos}]", ring=r_idx, position=pos
                    )
                )
    return found


def find_blank_cells_concentric(rings: list[dict[str, Any]]) -> list[BlankCellLocation]:
    found: list[BlankCellLocation] = []
    for idx, ring in enumerate(rings):
        if ring.get("component_id", "") == "":
            found.append(
                BlankCellLocation(
                    index_label=f"rings[{idx}]({ring.get('ring_id', idx)})", ring=idx
                )
            )
    return found


def check_blank_cells_before_run(
    archetype_id: str,
    config: dict[str, Any],
) -> BlankCellReport:
    """Pre-run blank-cell check: warns and blocks run with a quick-fix if any blank cell exists."""
    locations: list[BlankCellLocation] = []
    if archetype_id in ("square_pin_lattice", "square_prismatic_block_core"):
        grid = config.get("map", [])
        if isinstance(grid, list):
            locations = find_blank_cells_square(grid)
    elif archetype_id in ("hexagonal_pin_lattice", "hexagonal_prismatic_block_core"):
        rings = config.get("rings", [])
        if isinstance(rings, list):
            locations = find_blank_cells_hex(rings)
    elif archetype_id == "concentric_rings":
        rings = config.get("rings", [])
        if isinstance(rings, list):
            locations = find_blank_cells_concentric(rings)

    count = len(locations)
    if count > 0:
        return BlankCellReport(
            blank_count=count,
            locations=tuple(locations),
            run_blocked=True,
            warning_message=(
                f"{count} blank cell(s) have not been filled and remain void. "
                "Assign a user-defined sub-part to every blank cell before running."
            ),
            quick_fix_label=f"Fill {count} blank cell(s) with user sub-part",
        )
    return BlankCellReport(
        blank_count=0,
        locations=(),
        run_blocked=False,
        warning_message="",
        quick_fix_label="",
    )


def grow_square_core(
    grid: list[list[str]],
    add_rows: int = 1,
    add_cols: int = 1,
) -> list[list[str]]:
    """Grow a square lattice/block core map by add_rows and add_cols.

    - A uniformly blank core stays uniformly void ("").
    - A patterned core extends its existing pattern seamlessly via periodic tiling.
    """
    if not grid or not grid[0]:
        raise ValueError("Cannot grow an empty square core map")
    if add_rows < 0 or add_cols < 0:
        raise ValueError("add_rows and add_cols must be >= 0")

    orig_rows = len(grid)
    orig_cols = len(grid[0])
    new_rows = orig_rows + add_rows
    new_cols = orig_cols + add_cols

    is_uniformly_blank = all(cell == "" for row in grid for cell in row)
    if is_uniformly_blank:
        return [["" for _ in range(new_cols)] for _ in range(new_rows)]

    grown: list[list[str]] = []
    for r in range(new_rows):
        row_out: list[str] = []
        for c in range(new_cols):
            if r < orig_rows and c < orig_cols:
                row_out.append(grid[r][c])
            else:
                row_out.append(grid[r % orig_rows][c % orig_cols])
        grown.append(row_out)
    return grown


def grow_hex_core(
    rings: list[list[str]],
    add_rings: int = 1,
) -> list[list[str]]:
    """Grow a hexagonal lattice/block core by prepending add_rings outer rings.

    OpenMC HexLattice lists rings from outermost (index 0) to center (index -1).
    - A uniformly blank hex core stays uniformly void ("").
    - A patterned hex core extends the outermost ring pattern seamlessly.
    """
    if not rings:
        raise ValueError("Cannot grow an empty hex core")
    if add_rings < 0:
        raise ValueError("add_rings must be >= 0")

    current = [list(ring) for ring in rings]
    is_uniformly_blank = all(cell == "" for ring in current for cell in ring)

    for _ in range(add_rings):
        new_ring_index = len(current)  # ring index 0 is center (1), index k has 6*k entries
        new_len = 1 if new_ring_index == 0 else 6 * new_ring_index
        if is_uniformly_blank:
            new_ring = [""] * new_len
        else:
            template_ring = current[0]
            new_ring = [template_ring[i % len(template_ring)] for i in range(new_len)]
        current.insert(0, new_ring)
    return current
