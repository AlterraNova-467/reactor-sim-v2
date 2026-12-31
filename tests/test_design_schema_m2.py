"""Design schema tests for M2-T02 bottom-up modular sub-parts."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from data import schema_validator as sv
from physics.geometry import CircularShape, SubPart, SubPartKind, TrisoChannelShape


def test_design_schema_accepts_user_defined_subparts() -> None:
    pellet = SubPart(
        component_id="pellet_1",
        name="User Pellet",
        kind=SubPartKind.FUEL_PELLET,
        shape=CircularShape(outer_radius_cm=0.4096),
        material_id="fuel_uo2",
    )
    triso = SubPart(
        component_id="triso_compact_1",
        name="User TRISO Compact",
        kind=SubPartKind.CHANNEL,
        shape=TrisoChannelShape(
            kernel_radius_cm=0.02125,
            buffer_thickness_cm=0.01,
            ipyc_thickness_cm=0.004,
            sic_thickness_cm=0.0035,
            opyc_thickness_cm=0.004,
            compact_radius_cm=0.6225,
        ),
        material_id="fuel_triso",
    )
    design = {
        "schema_version": "1.0.0",
        "design_id": "user-design-subpart-test",
        "name": "User Modular Design",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {
            "sub_parts": [
                {**pellet.to_design_dict(), "origin": "user_defined", "enrichment_wt_pct": 4.5},
                {**triso.to_design_dict(), "origin": "user_defined"},
            ],
            "pellets": ["pellet_1"],
            "channels": ["triso_compact_1"],
        },
        "archetype_config": {
            "pitch_cm": 1.26,
            "height_cm": 20.0,
            "map": [["pellet_1"]],
        },
        "materials": {"references": []},
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0" * 64,
    }
    errors = sv.schema_errors("design.schema.json", design)
    assert errors == []


def test_design_schema_accepts_optional_plant_subparts_without_changing_core() -> None:
    pellet = SubPart(
        component_id="pellet_1",
        name="User Pellet",
        kind=SubPartKind.FUEL_PELLET,
        shape=CircularShape(outer_radius_cm=0.4096),
        material_id="fuel_uo2",
    )
    design = {
        "schema_version": "1.0.0",
        "design_id": "user-design-plant-subpart-test",
        "name": "User Modular Design",
        "units": "nuclear-si",
        "archetype": "square_pin_lattice",
        "hierarchy": {
            "sub_parts": [pellet.to_design_dict()],
            "pellets": ["pellet_1"],
            "plant_subparts": [
                {
                    "component_id": "user-irwst",
                    "name": "User IRWST record",
                    "kind": "pool",
                    "plant_role": "irwst",
                    "shape": "box",
                    "geometry": {
                        "length_cm": {"source": "source to be identified"},
                        "width_cm": {"source": "source to be identified"},
                        "height_cm": {"source": "source to be identified"},
                    },
                    "origin": "user_defined",
                }
            ],
        },
        "materials": {"references": []},
        "thermal_hydraulics": {},
        "power_conversion": {},
        "content_hash": "0" * 64,
    }
    errors = sv.schema_errors("design.schema.json", design)
    assert errors == []
    design["hierarchy"]["sub_parts"][0]["kind"] = "containment_shell"
    assert sv.schema_errors("design.schema.json", design)
