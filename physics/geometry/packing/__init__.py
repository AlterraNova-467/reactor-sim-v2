"""Pebble-bed random packing package (Section 2.3, M2-T08)."""

from physics.geometry.packing.pebble_packing import (
    PackingFractionRange,
    PebblePackingResult,
    compute_packing_fraction_range,
    pack_pebbles_in_cylinder,
)
from physics.geometry.packing.triso_packing import (
    TrisoPackingError,
    TrisoPackingResult,
    cubic_lattice_pitch_cm,
    pack_triso_in_cylinder,
    pack_triso_in_sphere,
)

__all__ = [
    "PackingFractionRange",
    "PebblePackingResult",
    "TrisoPackingError",
    "TrisoPackingResult",
    "compute_packing_fraction_range",
    "cubic_lattice_pitch_cm",
    "pack_pebbles_in_cylinder",
    "pack_triso_in_cylinder",
    "pack_triso_in_sphere",
]
