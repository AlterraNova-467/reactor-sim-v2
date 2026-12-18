"""Core Archetype Registry (Section 2.3).

Every v2.0 MVP archetype (and future MSR/fast/liquid-metal archetypes) plugs into
this registry via the CoreArchetype interface. Homogeneous cores are explicitly
forbidden and can never be registered or requested.
"""

from __future__ import annotations

from physics.geometry.archetypes.base import CoreArchetype

FORBIDDEN_ARCHETYPE_KEYWORDS = ("homogeneous", "homogenized", "homogenised")

MVP_ARCHETYPE_IDS: tuple[str, ...] = (
    "square_pin_lattice",
    "hexagonal_pin_lattice",
    "square_prismatic_block_core",
    "hexagonal_prismatic_block_core",
    "pebble_bed",
    "concentric_rings",
)


class HomogeneousCoreForbiddenError(ValueError):
    """Raised whenever a caller attempts to register or request a homogeneous core."""


class UnregisteredArchetypeError(KeyError):
    """Raised when an archetype id is not present in the Core Archetype Registry."""


def _assert_not_homogeneous(archetype_id: str) -> None:
    lowered = archetype_id.strip().lower()
    if any(kw in lowered for kw in FORBIDDEN_ARCHETYPE_KEYWORDS):
        raise HomogeneousCoreForbiddenError(
            f"Archetype {archetype_id!r} is forbidden: homogeneous cores are never offered "
            "in Reactor Sim v2 (Section 2.3)."
        )


class CoreArchetypeRegistry:
    """Registry mapping archetype_id -> CoreArchetype implementation."""

    def __init__(self) -> None:
        self._archetypes: dict[str, CoreArchetype] = {}

    def register(self, archetype: CoreArchetype) -> None:
        aid = archetype.archetype_id
        if not aid or not aid.strip():
            raise ValueError("archetype_id must be a non-empty string")
        _assert_not_homogeneous(aid)
        if any(kw in archetype.display_name.lower() for kw in FORBIDDEN_ARCHETYPE_KEYWORDS):
            raise HomogeneousCoreForbiddenError(
                f"Archetype display_name {archetype.display_name!r} references homogeneous cores "
                "(forbidden by Section 2.3)."
            )
        if aid in self._archetypes:
            raise ValueError(f"Archetype {aid!r} is already registered")
        self._archetypes[aid] = archetype

    def get(self, archetype_id: str) -> CoreArchetype:
        _assert_not_homogeneous(archetype_id)
        if archetype_id not in self._archetypes:
            raise UnregisteredArchetypeError(
                f"Archetype {archetype_id!r} is not registered. "
                f"Registered archetypes: {sorted(self._archetypes)}"
            )
        return self._archetypes[archetype_id]

    def list_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._archetypes))

    def __contains__(self, archetype_id: str) -> bool:
        return archetype_id in self._archetypes

    def __len__(self) -> int:
        return len(self._archetypes)


DEFAULT_REGISTRY = CoreArchetypeRegistry()
