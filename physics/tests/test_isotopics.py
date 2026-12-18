"""Tests for M2-T15 isotopics editor, sum-to-100%, wt% enrichment up to >=90%, and presets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from physics.materials.isotopics import (
    IsotopicVector,
    fresh_enriched_uranium_wt_pct,
    import_burned_fuel_isotopics_csv,
    import_burned_fuel_isotopics_json,
    load_isotopic_preset,
)


def test_isotopics_sum_to_100_validation_and_basis_conversion() -> None:
    vec = IsotopicVector(basis="wt%", fractions={"U235": 4.95, "U238": 95.05})
    at_vec = vec.to_basis("at%")
    assert at_vec.basis == "at%"
    assert sum(at_vec.fractions.values()) == pytest.approx(100.0, abs=1e-6)
    roundtrip = at_vec.to_basis("wt%")
    assert roundtrip.fractions["U235"] == pytest.approx(4.95, abs=1e-6)

    with pytest.raises(ValueError, match="sums to"):
        IsotopicVector(basis="wt%", fractions={"U235": 5.0, "U238": 94.0})


def test_isotopics_fresh_enriched_u_up_to_90_plus_wt_pct() -> None:
    leu = fresh_enriched_uranium_wt_pct(4.5)
    assert leu.basis == "wt%"
    assert leu.fractions["U235"] == pytest.approx(4.5)
    assert leu.fractions["U234"] == pytest.approx(0.0089 * 4.5)
    assert sum(leu.fractions.values()) == pytest.approx(100.0, abs=1e-6)

    heu = fresh_enriched_uranium_wt_pct(93.0)
    assert heu.fractions["U235"] == pytest.approx(93.0)
    assert sum(heu.fractions.values()) == pytest.approx(100.0, abs=1e-6)


def test_isotopics_mox_pu_presets_from_pnnl_15870_rev2() -> None:
    power_pu = load_isotopic_preset("mox_pu_power_grade")
    assert power_pu.basis == "wt%"
    assert power_pu.fractions["Pu239"] == pytest.approx(62.38)
    assert sum(power_pu.fractions.values()) == pytest.approx(100.0, abs=1e-6)

    fuel_pu = load_isotopic_preset("mox_pu_fuel_grade")
    assert fuel_pu.fractions["Pu239"] == pytest.approx(86.10)
    assert sum(fuel_pu.fractions.values()) == pytest.approx(100.0, abs=1e-6)


def test_isotopics_burned_fuel_csv_and_json_import(tmp_path: Path) -> None:
    csv_text = "nuclide,fraction,basis\nU235,1.2,wt%\nU238,97.6,wt%\nPu239,0.8,wt%\nPu240,0.4,wt%\n"
    vec_csv = import_burned_fuel_isotopics_csv(csv_text)
    assert vec_csv.basis == "wt%"
    assert vec_csv.fractions["Pu239"] == pytest.approx(0.8)

    mixed_csv = "nuclide,fraction,basis\nU235,50.0,wt%\nU238,50.0,at%\n"
    with pytest.raises(ValueError, match="single basis"):
        import_burned_fuel_isotopics_csv(mixed_csv)

    json_file = tmp_path / "burned.json"
    json_file.write_text(
        json.dumps({"isotopics": {"basis": "at%", "fractions": {"U235": 1.0, "U238": 99.0}}}),
        encoding="utf-8",
    )
    vec_json = import_burned_fuel_isotopics_json(json_file)
    assert vec_json.basis == "at%"
    assert vec_json.fractions["U235"] == pytest.approx(1.0)
