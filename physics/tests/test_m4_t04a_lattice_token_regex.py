"""M4-T04a: Regression tests for OpenMC lattice tokens in tally instance paths."""

from __future__ import annotations

import importlib
import re
import sys
import types

import pytest

# OpenMC path tokens use lattice indices in parentheses, e.g. l269(6,0), as produced by
# Geometry.determine_paths() on nested block-core lattices (see docs/M4_T03_TH_Mesh_and_Power_Mapping.md
# and physics/thermal_hydraulics/power_mapping.py _LATTICE_TOKEN_RE).

_BROKEN_LATTICE_TOKEN_RE = re.compile(r"^l(d+)(([^)]+))$")
_SAMPLE_LATTICE_TOKEN = "l269(6,0)"


def _import_tallies_module():
    """Load tallies without executing physics.neutronics.__init__ (OpenMC not required on this VM)."""

    def stub_openmc() -> None:
        openmc = types.ModuleType("openmc")
        for name in (
            "RectLattice",
            "HexLattice",
            "Cell",
            "Geometry",
            "Lattice",
            "Material",
            "Tallies",
            "MeshFilter",
            "RegularMesh",
            "CellInstanceFilter",
            "Settings",
            "StatePoint",
            "Filter",
            "FissionEnergyScore",
            "EnergyFilter",
            "ParticleFilter",
        ):
            setattr(openmc, name, type(name, (), {}))
        mgxs = types.ModuleType("openmc.mgxs")
        mgxs.GROUP_STRUCTURES = {"CASMO-70": {"energy_eV": [1.0, 2.0]}}
        sys.modules["openmc"] = openmc
        sys.modules["openmc.mgxs"] = mgxs

    stub_openmc()
    sys.modules.setdefault("physics", types.ModuleType("physics"))
    neu = types.ModuleType("physics.neutronics")
    neu.__path__ = ["physics/neutronics"]
    sys.modules["physics.neutronics"] = neu
    return importlib.import_module("physics.neutronics.tallies")


def test_lattice_token_regex_matches_openmc_determine_paths_form() -> None:
    tallies = _import_tallies_module()
    m = tallies._LATTICE_TOKEN_RE.match(_SAMPLE_LATTICE_TOKEN)
    assert m is not None
    assert m.group(1) == "269"
    assert m.group(2) == "6,0"


def test_broken_lattice_token_regex_did_not_match_openmc_form() -> None:
    """Documents M4-T04a root cause: missing backslashes and wrong capture groups."""

    assert _BROKEN_LATTICE_TOKEN_RE.match(_SAMPLE_LATTICE_TOKEN) is None


def test_resolve_instance_xy_cm_applies_rect_lattice_world_offset() -> None:
    tallies = _import_tallies_module()
    lat = tallies.openmc.RectLattice()
    lat.lower_left = (10.0, 20.0, 0.0)
    lat.pitch = (5.0, 5.0)
    lattices = {269: lat}
    cells: dict = {}
    path = "l269(1,2)"

    x, y = tallies._resolve_instance_xy_cm(path, cells, lattices)

    assert x == pytest.approx(10.0 + (1 + 0.5) * 5.0)
    assert y == pytest.approx(20.0 + (2 + 0.5) * 5.0)