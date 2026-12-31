"""Tests for M3-T20: coupled neutron-photon shielding, dose rates, and radiation heatmap data."""

from __future__ import annotations

import copy
import itertools
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from physics.neutronics import (
    FLUX_TO_DOSE_PATH,
    ShieldingError,
    ShieldingTallyConfig,
    combine_neutron_photon,
    dose_rate_sv_per_h,
    dose_rate_units,
    inspect_radial_cells,
    load_flux_to_dose_coefficients,
    resolve_dose_locations,
    run_shielding_dose,
    scale_with_source_rate,
    validate_shielding_dose_result_schema,
)
from physics.neutronics.model_builder import build_full_core_openmc_model
from physics.neutronics.runner import EigenvalueRunConfig
from physics.neutronics.shielding import apply_shielding_tallies
from physics.tests.test_reactivity_coefficients import _build_compact_bwr_core_with_reflector
from physics.worker.queue import SerialJobQueue

REPO_ROOT = Path(__file__).resolve().parents[2]


def _shielded_core() -> dict[str, Any]:
    """Compact core plus reflector, SA-508 pressure vessel, lead biological shield, SS304 building."""
    design, _ = _build_compact_bwr_core_with_reflector()
    n = 6
    design["archetype_config"]["map"] = [["pin.fuel"] * n for _ in range(n)]
    r_clip = 6.4
    design["archetype_config"]["cylindrical_clip"]["radius_cm"] = r_clip
    design["archetype_config"]["height_cm"] = 30.0
    design["radial_stack"]["core_outer_radius_cm"] = r_clip
    design["radial_stack"]["layers"] = [
        {
            "layer_id": "water_reflector",
            "role": "reflector",
            "inner_radius_cm": r_clip,
            "outer_radius_cm": 10.4,
            "material_id": "reflector.h2o",
        },
        {
            "layer_id": "rpv",
            "role": "pressure_vessel",
            "inner_radius_cm": 10.4,
            "outer_radius_cm": 13.4,
            "material_id": "clad.sa508_gr3",
        },
        {
            "layer_id": "bio_shield",
            "role": "biological_shield",
            "inner_radius_cm": 13.4,
            "outer_radius_cm": 23.4,
            "material_id": "reflector.lead",
        },
        {
            "layer_id": "building",
            "role": "building_structure",
            "inner_radius_cm": 23.4,
            "outer_radius_cm": 28.4,
            "material_id": "clad.ss304",
        },
    ]
    design["sub_parts"] = [p for p in design["sub_parts"] if p["component_id"] != "ctrl.bwr_blade"]
    return design


# ------------------------------------------------------------------ flux-to-dose record


def test_dose_coefficient_record_integrity_and_provenance() -> None:
    record = json.loads(FLUX_TO_DOSE_PATH.read_text(encoding="utf-8"))
    for key in ("source_citation", "source_page_or_table", "verified_by", "data_source", "geometry"):
        assert isinstance(record[key], str) and record[key].strip(), key
    assert record["data_source"] == "icrp116"
    assert record["geometry"] == "AP"
    assert record["dose_quantity"] == "effective"
    assert "ICRP Publication 116" in record["source_citation"]
    assert "M3-T22" in record["verified_by"]
    assert record["openmc_provenance"]["openmc_version"] == "0.16.0"
    for particle in ("neutron", "photon"):
        block = record[particle]
        assert block["energy_unit"] == "eV"
        assert block["coefficient_unit"] == "pSv*cm^2"
        assert len(block["energy_eV"]) == len(block["coefficient_pSv_cm2"]) == block["point_count"]
        assert all(b > a for a, b in itertools.pairwise(block["energy_eV"]))
        assert all(c > 0.0 for c in block["coefficient_pSv_cm2"])
    sources = (REPO_ROOT / "SOURCES.md").read_text(encoding="utf-8")
    assert "ICRP Publication 116" in sources and "flux_to_dose_coefficients.json" in sources


def test_dose_coefficient_record_matches_openmc_icrp116_ap_exactly() -> None:
    import openmc
    import openmc.data

    assert openmc.__version__ == "0.16.0"
    coeffs = load_flux_to_dose_coefficients()
    assert coeffs.data_source == "icrp116"
    assert coeffs.fallback_used is False
    assert coeffs.matches_openmc_exactly is True
    for particle in ("neutron", "photon"):
        e, c = openmc.data.dose_coefficients(particle, geometry="AP", data_source="icrp116")
        assert np.array_equal(coeffs.energy_eV[particle], np.asarray(e, dtype=np.float64))
        assert np.array_equal(coeffs.coefficient_pSv_cm2[particle], np.asarray(c, dtype=np.float64))
    prov = coeffs.provenance()
    assert prov["publication"] == "ICRP Publication 116 (2010)"
    assert prov["geometry"] == "AP"
    assert len(prov["record_sha256"]) == 64


def test_dose_coefficient_record_tamper_is_rejected(tmp_path: Path) -> None:
    record = json.loads(FLUX_TO_DOSE_PATH.read_text(encoding="utf-8"))
    record["photon"]["coefficient_pSv_cm2"][0] *= 1.01
    bad = tmp_path / "flux_to_dose_coefficients.json"
    bad.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ShieldingError) as exc:
        load_flux_to_dose_coefficients(bad)
    assert exc.value.code == "flux_to_dose_record_mismatch"


# ------------------------------------------------------------------ units and uncertainty


def test_dose_unit_conversion_psv_to_sv_msv_mrem() -> None:
    # 1e12 pSv/s = 1 Sv/s = 3600 Sv/h
    assert float(dose_rate_sv_per_h(1.0e12)) == pytest.approx(3600.0, rel=1e-15)
    # flux 1 particle/(cm^2*s) with coefficient 1 pSv*cm^2 -> 1 pSv/s -> 3.6e-9 Sv/h
    sv = float(dose_rate_sv_per_h(1.0 * 1.0))
    assert sv == pytest.approx(3.6e-9, rel=1e-12)
    units = dose_rate_units(sv, sv / 10.0)
    assert units["mSv_per_h"] == pytest.approx(3.6e-6, rel=1e-12)
    assert units["mrem_per_h"] == pytest.approx(3.6e-4, rel=1e-12)
    assert units["mrem_per_h"] == pytest.approx(100.0 * units["mSv_per_h"], rel=1e-15)
    assert units["std_dev_mrem_per_h"] == pytest.approx(3.6e-5, rel=1e-12)


def test_dose_source_rate_scaling_and_uncertainty_propagation() -> None:
    x, sx = scale_with_source_rate(20.0, 2.0, 10.0, 1000.0, 100.0)
    assert float(x) == pytest.approx(2000.0)
    # A = 2 +/- 0.2, S = 1000 +/- 100 -> sigma = sqrt((0.2*1000)^2 + (2*100)^2)
    assert float(sx) == pytest.approx(math.sqrt(200.0**2 + 200.0**2))
    assert x.dtype == np.float64 and sx.dtype == np.float64
    with pytest.raises(ShieldingError):
        scale_with_source_rate(1.0, 0.1, 0.0, 1.0, 0.0)


def test_dose_neutron_photon_quadrature_sum() -> None:
    tot, stot = combine_neutron_photon(3.0, 0.3, 4.0, 0.4)
    assert float(tot) == pytest.approx(7.0)
    assert float(stot) == pytest.approx(0.5)
    units = dose_rate_units(float(tot), float(stot))
    assert units["std_dev_Sv_per_h"] == pytest.approx(0.5)


# ------------------------------------------------------------------ radial geometry


def test_shield_radial_geometry_and_dose_tally_locations(tmp_path: Path) -> None:
    design = _shielded_core()
    res = build_full_core_openmc_model(design, tmp_path / "jobs", "geom_probe", batches=4, inactive=1, particles=20)
    cells = inspect_radial_cells(res.geometry_xml, res.materials_xml)
    roles = [c.role for c in cells]
    assert roles == ["reflector", "pressure_vessel", "biological_shield", "building_structure"]
    assert cells[-1].outer_boundary_type == "vacuum"
    locs = resolve_dose_locations(cells)
    assert locs["outside_vessel"].role == "biological_shield"
    assert locs["outside_vessel"].inner_radius_cm == pytest.approx(13.4)
    assert locs["outside_shield"].role == "building_structure"
    assert locs["outside_shield"].inner_radius_cm == pytest.approx(23.4)
    assert locs["external_building"].outer_radius_cm == pytest.approx(28.4)
    for c in cells:
        assert c.volume_cm3 == pytest.approx(math.pi * (c.outer_radius_cm**2 - c.inner_radius_cm**2) * 30.0)


def test_shield_geometry_without_building_outside_shield_is_rejected(tmp_path: Path) -> None:
    design = _shielded_core()
    design["radial_stack"]["layers"] = design["radial_stack"]["layers"][:-1]
    res = build_full_core_openmc_model(design, tmp_path / "jobs", "geom_nobuilding", batches=4, inactive=1, particles=20)
    cells = inspect_radial_cells(res.geometry_xml, res.materials_xml)
    with pytest.raises(ShieldingError) as exc:
        resolve_dose_locations(cells)
    assert exc.value.code == "outside_shield_region_missing"


def test_shield_tally_layout_enables_photon_transport_and_dose_filters(tmp_path: Path) -> None:
    import openmc

    design = _shielded_core()
    res = build_full_core_openmc_model(design, tmp_path / "jobs", "layout_probe", batches=4, inactive=1, particles=20)
    layout = apply_shielding_tallies(res.openmc_xml_dir, design, ShieldingTallyConfig(thermal_power_W=1.0e6))
    settings = (res.openmc_xml_dir / "settings.xml").read_text(encoding="utf-8")
    assert "<photon_transport>true</photon_transport>" in settings
    tallies = (res.openmc_xml_dir / "tallies.xml").read_text(encoding="utf-8")
    assert 'type="energyfunction"' in tallies
    assert 'type="particle"' in tallies
    assert 'type="cylindrical"' in tallies
    assert set(layout["locations"]) == {"outside_vessel", "outside_shield", "external_building"}
    edges = layout["heatmap"]["r_edges_cm"]
    assert edges[0] == 0.0 and edges[-1] == pytest.approx(28.4)
    for boundary in (6.4, 10.4, 13.4, 23.4, 28.4):
        assert any(abs(e - boundary) < 1e-9 for e in edges), boundary
    assert all(b > a for a, b in itertools.pairwise(edges))
    loaded = openmc.Tallies.from_xml(str(res.tallies_xml))
    names = {t.name for t in loaded}
    assert "shielding_heatmap_photon_dose" in names
    assert "shielding_outside_vessel_neutron_dose" in names


def test_shield_config_rejects_non_positive_thermal_power() -> None:
    with pytest.raises(ShieldingError):
        ShieldingTallyConfig(thermal_power_W=0.0).validate()
    with pytest.raises(ShieldingError):
        run_shielding_dose({}, Path("unused"), "x", EigenvalueRunConfig(batches=4, inactive=1, particles=10), ShieldingTallyConfig(thermal_power_W=1.0))


def test_shielding_schema_rejects_nulls_and_missing_locations() -> None:
    import jsonschema

    payload = {
        "schema_version": "1.0.0",
        "run_id": "r",
        "child_run_id": "r__coupled_ngamma",
        "ticket": "M3-T20",
        "transport_mode": "coupled_neutron_photon",
        "photon_transport": True,
        "dose_readout_label": "cylindrical approximation at the building boundary, operating source",
        "source_state": "operating",
        "source_model": "operating_fission",
        "status": "completed",
        "nuclear_data_provenance": {
            "library_id": "ENDF/B-VIII.0",
            "cross_sections_path": "/x/cross_sections.xml",
            "cross_sections_sha256": "a" * 64,
            "manifest_sha256": "b" * 64,
            "manifest_verified": True,
        },
    }
    with pytest.raises(jsonschema.ValidationError):
        validate_shielding_dose_result_schema(payload)
    failed = copy.deepcopy(payload)
    failed.update({"status": "failed", "reason": "canceled_by_user", "canceled": True, "stale_value_written": False})
    validate_shielding_dose_result_schema(failed)
    failed["reason"] = None
    with pytest.raises(jsonschema.ValidationError):
        validate_shielding_dose_result_schema(failed)


# ------------------------------------------------------------------ live coupled run

LIVE = EigenvalueRunConfig(
    batches=30, inactive=8, particles=4000, seed=11, preset="quick", accuracy_tier="screening", threads=12
)
THERMAL_POWER_W = 1.0e6


def test_live_openmc_coupled_neutron_photon_shielding_dose(tmp_path: Path) -> None:
    import openmc

    assert openmc.__version__ == "0.16.0"
    jobs_root = tmp_path / "jobs"
    res = run_shielding_dose(
        _shielded_core(),
        jobs_root,
        "live_shielding",
        LIVE,
        ShieldingTallyConfig(thermal_power_W=THERMAL_POWER_W),
        queue=SerialJobQueue(jobs_root),
    )
    p = res.payload
    assert p["status"] == "completed", p
    validate_shielding_dose_result_schema(p)
    child = jobs_root / "live_shielding__coupled_ngamma"
    xml_dir = child / "openmc_xml"
    assert "<photon_transport>true</photon_transport>" in (xml_dir / "settings.xml").read_text(encoding="utf-8")
    sps = list(xml_dir.glob("statepoint.*.h5"))
    assert sps
    with openmc.StatePoint(str(sps[0])) as sp:
        names = {t.name for t in sp.tallies.values()}
    for loc in ("outside_vessel", "outside_shield", "external_building"):
        for particle in ("neutron", "photon"):
            assert f"shielding_{loc}_{particle}_flux" in names
            assert f"shielding_{loc}_{particle}_dose" in names
    assert p["particles_in_tallies"] == ["neutron", "photon"]
    assert p["photon_transport_in_settings_xml"] is True

    summary: dict[str, Any] = {}
    for loc, rec in p["dose_rate_locations"].items():
        for key in ("neutron_flux", "photon_flux"):
            assert rec[key]["value"] >= 0.0 and rec[key]["std_dev"] >= 0.0
        for key in ("neutron_dose_rate", "photon_dose_rate", "total_dose_rate"):
            d = rec[key]
            assert d["Sv_per_h"] >= 0.0 and d["std_dev_Sv_per_h"] >= 0.0
            assert d["mSv_per_h"] == pytest.approx(1000.0 * d["Sv_per_h"], rel=1e-12)
            assert d["mrem_per_h"] == pytest.approx(100.0 * d["mSv_per_h"], rel=1e-12)
        total = rec["neutron_dose_rate"]["Sv_per_h"] + rec["photon_dose_rate"]["Sv_per_h"]
        assert rec["total_dose_rate"]["Sv_per_h"] == pytest.approx(total, rel=1e-12)
        quad = math.sqrt(rec["neutron_dose_rate"]["std_dev_Sv_per_h"] ** 2 + rec["photon_dose_rate"]["std_dev_Sv_per_h"] ** 2)
        assert rec["total_dose_rate"]["std_dev_Sv_per_h"] == pytest.approx(quad, rel=1e-12)
        assert rec["photon_flux"]["value"] > 0.0, loc
        summary[loc] = {
            "cell_name": rec["cell_name"],
            "neutron_dose_Sv_h": rec["neutron_dose_rate"]["Sv_per_h"],
            "photon_dose_Sv_h": rec["photon_dose_rate"]["Sv_per_h"],
            "total_dose_Sv_h": rec["total_dose_rate"]["Sv_per_h"],
            "total_std_Sv_h": rec["total_dose_rate"]["std_dev_Sv_per_h"],
            "total_mrem_h": rec["total_dose_rate"]["mrem_per_h"],
        }
    # Attenuation through the lead biological shield
    locs = p["dose_rate_locations"]
    assert locs["outside_shield"]["total_dose_rate"]["Sv_per_h"] < locs["outside_vessel"]["total_dose_rate"]["Sv_per_h"]

    hm = p["heatmap"]
    n_z, n_r = hm["shape"]
    assert len(hm["r_edges_cm"]) == n_r + 1 and len(hm["z_edges_cm"]) == n_z + 1
    for key in ("neutron_flux", "photon_flux", "neutron_dose_rate", "photon_dose_rate", "total_dose_rate"):
        vals = np.asarray(hm[key]["values"], dtype=np.float64)
        std = np.asarray(hm[key]["std_dev"], dtype=np.float64)
        assert vals.shape == (n_z, n_r) and std.shape == (n_z, n_r), key
        assert np.all(vals >= 0.0) and np.all(std >= 0.0)
    assert np.asarray(hm["photon_flux"]["values"]).max() > 0.0
    heat_path = jobs_root / "live_shielding" / "shielding_heatmap_data.json"
    assert heat_path.is_file()
    heat = json.loads(heat_path.read_text(encoding="utf-8"))
    assert heat["heatmap"]["shape"] == hm["shape"]
    assert p["normalization"]["thermal_power_W"] == THERMAL_POWER_W
    kf = p["normalization"]["core_kappa_fission_eV_per_source"]
    assert p["normalization"]["source_rate_n_per_s"] == pytest.approx(THERMAL_POWER_W / (kf * 1.602176634e-19), rel=1e-12)
    assert p["dose_readout_label"] == "cylindrical approximation at the building boundary, operating source"
    assert p["source_state"] == "operating"
    assert p["source_model"] == "operating_fission"
    assert p["dose_rate_locations"]["external_building"]["dose_readout_label"] == p["dose_readout_label"]
    assert p["flux_to_dose_provenance"]["data_source"] == "icrp116"
    assert p["nuclear_data_provenance"]["manifest_verified"] is True
    assert res.queue_states == {"live_shielding__coupled_ngamma": "completed"}
    print("LIVE_SHIELDING", json.dumps({
        "keff": p["keff"],
        "accuracy_tier": p["accuracy_tier"],
        "source_rate_n_per_s": p["normalization"]["source_rate_n_per_s"],
        "heatmap_shape": hm["shape"],
        "locations": summary,
    }))

