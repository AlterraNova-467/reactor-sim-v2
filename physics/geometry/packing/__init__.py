"""Pebble-bed random packing package (Section 2.3, M2-T08)."""

from physics.geometry.packing.pebble_packing import (
    PackingFractionRange,
    PebblePackingResult,
    compute_packing_fraction_range,
    pack_pebbles_in_cylinder,
)

__all__ = [
    "PackingFractionRange",
    "PebblePackingResult",
    "compute_packing_fraction_range",
    "pack_pebbles_in_cylinder",
]
