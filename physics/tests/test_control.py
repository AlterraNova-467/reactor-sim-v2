"""Unit tests for control systems and reference control states (M2-T06)."""

from __future__ import annotations

import openmc
import pytest

from physics.geometry import CircularShape, SubPart, SubPartKind, SubPartLibrary
from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)


def _control_lib_and_mats() -> tuple[SubPartLibrary, dict[str, openmc.Material]]:
    m_abs = openmc.Material(name="test_b4c")
    m_abs.add_element("B", 4.0)
    m_abs.add_element("C", 1.0)
    m_abs.set_density("g/cm3", 2.5)

    rod = SubPart("ctrl_rod", "Control Rod", SubPartKind.CONTROL_ELEMENT, CircularShape(0.45), material_id="m_abs")
    drum = SubPart("ctrl_drum", "Control Drum", SubPartKind.CONTROL_ELEMENT, CircularShape(6.0), material_id="m_abs")
    blade = SubPart("ctrl_blade", "Cruciform Blade", SubPartKind.CONTROL_ELEMENT, CircularShape(1.0), material_id="m_abs")
    ifba = SubPart("ifba_coat", "IFBA Coating", SubPartKind.CONTROL_ELEMENT, CircularShape(0.41), material_id="m_abs")
    return SubPartLibrary([rod, drum, blade, ifba]), {"m_abs": m_abs}


def test_rod_cluster_aro_and_ari_and_reference_state() -> None:
    lib, mats = _control_lib_and_mats()
    cluster_aro = ControlSystem(
        control_id="bank_a",
        control_type=ControlType.ROD_CLUSTER,
        component_ids=("ctrl_rod",),
        reference_state=ReferenceControlState.ARO,
        placements=(
            ControlElementPlacement("ctrl_rod", -1.26, 0.0, 0.0, 366.0, insertion_fraction=0.0),
            ControlElementPlacement("ctrl_rod", 1.26, 0.0, 0.0, 366.0, insertion_fraction=0.0),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=366.0,
        insertion_direction=InsertionDirection.TOP_ENTRY,
    )
    assert cluster_aro.validate(lib) == []
    assert cluster_aro.to_design_dict()["reference_state"] == "ARO"
    assert cluster_aro.build_openmc_cells(lib, mats) == []

    cluster_ari = ControlSystem(
        control_id="bank_a_ari",
        control_type=ControlType.ROD_CLUSTER,
        component_ids=("ctrl_rod",),
        reference_state=ReferenceControlState.ARI,
        placements=(
            ControlElementPlacement("ctrl_rod", -1.26, 0.0, 0.0, 366.0, insertion_fraction=1.0),
            ControlElementPlacement("ctrl_rod", 1.26, 0.0, 0.0, 366.0, insertion_fraction=1.0),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=366.0,
        insertion_direction=InsertionDirection.TOP_ENTRY,
    )
    cells = cluster_ari.build_openmc_cells(lib, mats)
    assert len(cells) == 2


def test_rotating_drum_cruciform_blade_and_burnable_poison_coating() -> None:
    lib, mats = _control_lib_and_mats()
    drum_sys = ControlSystem(
        control_id="drum_bank",
        control_type=ControlType.ROTATING_DRUM,
        component_ids=("ctrl_drum",),
        reference_state=ReferenceControlState.USER_DEFINED_POSITION,
        placements=(
            ControlElementPlacement(
                "ctrl_drum", 30.0, 0.0, 0.0, 100.0, drum_angle_deg=45.0, absorber_arc_deg=120.0
            ),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=100.0,
    )
    assert len(drum_sys.build_openmc_cells(lib, mats)) == 1

    blade_sys = ControlSystem(
        control_id="bwr_blade",
        control_type=ControlType.CRUCIFORM_BLADE,
        component_ids=("ctrl_blade",),
        reference_state=ReferenceControlState.CRITICAL_SEARCH,
        placements=(
            ControlElementPlacement(
                "ctrl_blade", 0.0, 0.0, 0.0, 366.0, insertion_fraction=0.5, blade_span_cm=24.0, blade_thickness_cm=0.8
            ),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=366.0,
        insertion_direction=InsertionDirection.TOP_ENTRY,
    )
    assert len(blade_sys.build_openmc_cells(lib, mats)) == 1

    coating_sys = ControlSystem(
        control_id="ifba",
        control_type=ControlType.BURNABLE_POISON_COATING,
        component_ids=("ifba_coat",),
        reference_state=ReferenceControlState.ARO,
        placements=(
            ControlElementPlacement("ifba_coat", 0.0, 0.0, 0.0, 366.0, coating_thickness_cm=0.001),
        ),
        core_z_bottom_cm=0.0,
        core_z_top_cm=366.0,
        insertion_direction=InsertionDirection.TOP_ENTRY,
    )
    assert len(coating_sys.build_openmc_cells(lib, mats)) == 1


def test_control_bounds_and_validation_errors() -> None:
    lib, _ = _control_lib_and_mats()
    with pytest.raises(ValueError, match="insertion_fraction"):
        ControlElementPlacement("ctrl_rod", 0.0, 0.0, 0.0, 100.0, insertion_fraction=1.2)

    oob = ControlSystem(
        control_id="oob_bank",
        control_type=ControlType.INDIVIDUAL_RODS,
        component_ids=("ctrl_rod",),
        reference_state=ReferenceControlState.ARI,
        placements=(ControlElementPlacement("ctrl_rod", 0.0, 0.0, -10.0, 120.0, insertion_fraction=1.0),),
        core_z_bottom_cm=0.0,
        core_z_top_cm=100.0,
        insertion_direction=InsertionDirection.TOP_ENTRY,
    )
    issues = oob.validate(lib)
    assert any(i.code == "CONTROL_OUT_OF_AXIAL_BOUNDS" for i in issues)
