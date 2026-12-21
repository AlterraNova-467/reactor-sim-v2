"""Tests for M3-T19: two-library k-eff sensitivity (ENDF/B-VIII.0 vs ENDF/B-VII.1)."""

from __future__ import annotations

import copy
import json
import math
import shutil
from pathlib import Path
from typing import Any

import pytest

from physics.neutronics import (
    LibrarySensitivityConfig,
    LibrarySensitivityError,
    compare_library_keffs,
    run_two_library_sensitivity,
    validate_library_sensitivity_result_schema,
    verify_two_libraries,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig, EigenvalueRunResult
from physics.tests.test_reactivity_coefficients import _build_compact_bwr_core_with_reflector
from physics.worker.job_folder import JobFolder
from physics.worker.queue import SerialJobQueue

QUICK = EigenvalueRunConfig(batches=6, inactive=2, particles=60, seed=7, preset="quick")
LIB8 = "ENDF/B-VIII.0"
LIB7 = "ENDF/B-VII.1"


def _design() -> dict[str, Any]:
    design, _ = _build_compact_bwr_core_with_reflector()
    return design


def _synthetic_library_executor(
    k_by_library: dict[str, float],
    sigma_by_library: dict[str, float] | float = 0.0002,
    calls: list[dict[str, Any]] | None = None,
) -> Any:
    """Deterministic stand-in used only to drive orchestration, significance, and selection tests."""

    def executor(
        snap: dict[str, Any],
        _jobs_root: Path,
        run_id: str,
        cfg: EigenvalueRunConfig,
        folder: JobFolder,
    ) -> tuple[EigenvalueRunResult, dict[str, Any]]:
        lib = str(cfg.library_name)
        if calls is not None:
            calls.append(
                {
                    "run_id": run_id,
                    "library_name": lib,
                    "snapshot": copy.deepcopy(snap),
                    "seed": cfg.seed,
                    "batches": cfg.batches,
                    "inactive": cfg.inactive,
                    "particles": cfg.particles,
                    "preset": cfg.preset,
                }
            )
        k_val = float(k_by_library[lib])
        sigma = float(sigma_by_library[lib]) if isinstance(sigma_by_library, dict) else float(sigma_by_library)
        summary = {
            "run_id": run_id,
            "status": "completed",
            "accuracy_tier": "screening",
            "verified": {"value": False, "reason": "synthetic orchestration test"},
            "keff": {"mean": k_val, "std_dev": sigma},
            "provenance": {"library": lib, "seed": cfg.seed},
        }
        folder.result_summary_path.write_text(json.dumps(summary), encoding="utf-8")
        res = EigenvalueRunResult(
            run_id=run_id,
            status="completed",
            job_dir=folder.root,
            accuracy_tier="screening",
            verified=False,
            verified_reason="synthetic orchestration test",
            wake_lock_released=True,
            keff_mean=k_val,
            keff_std_dev=sigma,
        )
        return res, summary

    return executor


def _run(tmp_path: Path, k8: float, k7: float, sigma: Any = 0.0002, calls: Any = None, **kw: Any) -> Any:
    jobs_root = tmp_path / "jobs"
    return run_two_library_sensitivity(
        kw.pop("design", None) or _design(),
        jobs_root,
        kw.pop("parent", "two_lib_case"),
        kw.pop("run_config", QUICK),
        kw.pop("config", None),
        queue=SerialJobQueue(jobs_root),
        child_executor=_synthetic_library_executor({LIB8: k8, LIB7: k7}, sigma, calls),
        skip_prerun_gate=True,
        **kw,
    )


# ------------------------------------------------------------------ manifest verification


def test_two_library_manifest_verification_passes_for_both_libraries() -> None:
    verified = verify_two_libraries()
    assert set(verified) == {LIB8, LIB7}
    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    by_name = {e["name"]: e for e in manifest["libraries"]}
    for lib in (LIB8, LIB7):
        v = verified[lib]
        assert v.cross_sections_path == Path(by_name[lib]["local_path"])
        assert v.cross_sections_path.is_file()
        assert v.cross_sections_sha256 == by_name[lib]["sha256"].lower()
        prov = v.provenance()
        assert prov["library_id"] == lib
        assert prov["manifest_verified"] is True
        assert len(prov["manifest_sha256"]) == 64
        assert prov["verified_utc"].endswith("Z")


def _manifest_with_copies(tmp_path: Path) -> Path:
    manifest = json.loads(DEFAULT_MANIFEST_PATH.read_text(encoding="utf-8"))
    for entry in manifest["libraries"]:
        src = Path(entry["local_path"])
        dst = tmp_path / (entry["name"].replace("/", "_").replace(".", "_") + "_cross_sections.xml")
        shutil.copyfile(src, dst)
        entry["local_path"] = str(dst)
    mp = tmp_path / "nuclear_data_manifest.json"
    mp.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return mp


def test_two_library_manifest_verification_passes_on_copied_libraries(tmp_path: Path) -> None:
    mp = _manifest_with_copies(tmp_path)
    verified = verify_two_libraries(mp)
    assert verified[LIB8].manifest_path == mp.resolve()


def test_two_library_rejects_tampered_library_before_queueing(tmp_path: Path) -> None:
    mp = _manifest_with_copies(tmp_path)
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    target = next(e for e in manifest["libraries"] if e["name"] == LIB7)
    p = Path(target["local_path"])
    p.write_bytes(p.read_bytes() + b"\n<!-- tampered -->\n")
    with pytest.raises(LibrarySensitivityError) as exc:
        verify_two_libraries(mp)
    assert exc.value.code == "manifest_verification_failed"
    assert any("SHA-256 mismatch" in e for e in exc.value.details["errors"])

    jobs_root = tmp_path / "jobs"
    calls: list[dict[str, Any]] = []
    with pytest.raises(LibrarySensitivityError) as exc2:
        run_two_library_sensitivity(
            _design(), jobs_root, "tampered_case", QUICK,
            queue=SerialJobQueue(jobs_root),
            manifest_path=mp,
            child_executor=_synthetic_library_executor({LIB8: 1.0, LIB7: 1.0}, calls=calls),
            skip_prerun_gate=True,
        )
    assert exc2.value.to_dict()["code"] == "manifest_verification_failed"
    assert calls == []
    assert not jobs_root.exists() or not any(jobs_root.iterdir())


def test_two_library_rejects_missing_library_file(tmp_path: Path) -> None:
    mp = _manifest_with_copies(tmp_path)
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    target = next(e for e in manifest["libraries"] if e["name"] == LIB8)
    Path(target["local_path"]).unlink()
    with pytest.raises(LibrarySensitivityError) as exc:
        verify_two_libraries(mp)
    assert exc.value.code == "manifest_verification_failed"
    assert any("file not found" in e for e in exc.value.details["errors"])


def test_two_library_rejects_manifest_without_second_library(tmp_path: Path) -> None:
    mp = _manifest_with_copies(tmp_path)
    manifest = json.loads(mp.read_text(encoding="utf-8"))
    manifest["libraries"] = [e for e in manifest["libraries"] if e["name"] != LIB7]
    mp.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(LibrarySensitivityError) as exc:
        verify_two_libraries(mp)
    assert exc.value.code == "library_missing_from_manifest"
    assert exc.value.details["missing"] == [LIB7]


def test_two_library_rejects_missing_manifest(tmp_path: Path) -> None:
    with pytest.raises(LibrarySensitivityError) as exc:
        verify_two_libraries(tmp_path / "absent_manifest.json")
    assert exc.value.code == "manifest_not_found"


# ------------------------------------------------------------------ identical inputs


def test_two_library_identical_design_settings_and_seed_policy(tmp_path: Path) -> None:
    design = _design()
    original = copy.deepcopy(design)
    calls: list[dict[str, Any]] = []
    res = _run(tmp_path, 1.0100, 1.0101, calls=calls, design=design)
    assert [c["library_name"] for c in calls] == [LIB8, LIB7]
    assert calls[0]["snapshot"] == calls[1]["snapshot"] == original
    assert design == original
    for key in ("seed", "batches", "inactive", "particles", "preset"):
        assert calls[0][key] == calls[1][key]
    assert calls[0]["seed"] == QUICK.seed
    p = res.payload
    assert p["seed_policy"]["policy"] == "identical_seed_both_libraries"
    assert p["seed_policy"]["seed"] == QUICK.seed
    assert p["identical_inputs"]["run_config_identical_except_library"] is True
    assert p["design_mutated"] is False
    manifest = json.loads((tmp_path / "jobs" / "two_lib_case" / "multi_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "paired_run"
    assert manifest["child_run_ids"] == ["two_lib_case__endfb80", "two_lib_case__endfb71"]
    assert p["execution_order"] == ["two_lib_case__endfb80", "two_lib_case__endfb71"]


# ------------------------------------------------------------------ significance and selection


def test_two_library_significance_and_worst_case_when_not_significant() -> None:
    # |delta_k| = 0.0003, sigma_delta = sqrt(2) * 0.0002 = 0.0002828, 2 sigma = 0.0005657 -> not significant
    c = compare_library_keffs(1.0100, 0.0002, 1.0103, 0.0002)
    assert c["delta_k"] == pytest.approx(-0.0003)
    assert c["sigma_delta_k"] == pytest.approx(math.sqrt(2) * 0.0002)
    assert c["is_significant"] is False
    assert c["selected_library_id"] == LIB7
    assert c["selected_k_eff"] == pytest.approx(1.0103)
    assert "not statistically significant" in c["selection_reason"]
    assert "significant_difference_warning" not in c
    expected_rho = (1.0100 - 1.0103) / (1.0100 * 1.0103)
    assert c["delta_rho"]["dk_over_k"] == pytest.approx(expected_rho)
    assert c["delta_rho"]["pcm"] == pytest.approx(expected_rho * 1e5)
    expected_sigma_rho = math.sqrt((0.0002 / 1.0100**2) ** 2 + (0.0002 / 1.0103**2) ** 2)
    assert c["delta_rho"]["sigma_dk_over_k"] == pytest.approx(expected_sigma_rho)


def test_two_library_significant_difference_records_warning_and_selection() -> None:
    # |delta_k| = 0.0020 > 2 * 0.0002828
    c = compare_library_keffs(1.0120, 0.0002, 1.0100, 0.0002)
    assert c["is_significant"] is True
    assert c["selected_library_id"] == LIB8
    assert c["significant_difference_warning"]["code"] == "TWO_LIBRARY_DIFFERENCE_SIGNIFICANT"
    assert c["significant_difference_warning"]["libraries"] == [LIB8, LIB7]


def test_two_library_boundary_equal_to_threshold_is_not_significant() -> None:
    sigma = 0.001
    sd = math.sqrt(2) * sigma
    c = compare_library_keffs(1.0 + 2.0 * sd * 0.999, sigma, 1.0, sigma)
    assert c["is_significant"] is False
    c2 = compare_library_keffs(1.0 + 2.0 * sd * 1.001, sigma, 1.0, sigma)
    assert c2["is_significant"] is True


def test_two_library_significance_sigma_configurable() -> None:
    c = compare_library_keffs(1.0100, 0.0002, 1.0103, 0.0002, significance_sigma=1.0)
    assert c["is_significant"] is True
    assert c["significance_sigma"] == 1.0


def test_two_library_worst_case_plus_sigma_mode() -> None:
    c = compare_library_keffs(1.01000, 0.00050, 1.01010, 0.00005, worst_case_mode="max_k_eff_plus_sigma")
    assert c["selected_library_id"] == LIB8
    c2 = compare_library_keffs(1.01000, 0.00050, 1.01010, 0.00005, worst_case_mode="max_k_eff")
    assert c2["selected_library_id"] == LIB7


def test_two_library_tie_selects_primary_library() -> None:
    c = compare_library_keffs(1.01, 0.0002, 1.01, 0.0002)
    assert c["selected_library_id"] == LIB8
    assert "tie" in c["selection_reason"]


@pytest.mark.parametrize(
    "kwargs",
    [{"significance_sigma": 0.0}, {"significance_sigma": -1.0}, {"worst_case_mode": "min_k_eff"}],
)
def test_two_library_rejects_invalid_config(kwargs: dict[str, Any]) -> None:
    with pytest.raises(LibrarySensitivityError):
        LibrarySensitivityConfig(**kwargs)


def test_two_library_run_not_significant_selects_worst_case(tmp_path: Path) -> None:
    res = _run(tmp_path, 1.0100, 1.0103)
    p = res.payload
    assert p["status"] == "completed"
    assert p["is_significant"] is False
    assert p["selected_library_id"] == LIB7
    validate_library_sensitivity_result_schema(p)
    on_disk = json.loads(res.result_path.read_text(encoding="utf-8"))
    assert on_disk == p
    assert res.result_path.name == "two_library_sensitivity_result.json"


def test_two_library_run_significant_records_both_and_warning(tmp_path: Path) -> None:
    res = _run(tmp_path, 1.0050, 1.0150)
    p = res.payload
    assert p["is_significant"] is True
    assert p["selected_library_id"] == LIB7
    assert "significant_difference_warning" in p
    assert [r["library_id"] for r in p["library_results"]] == [LIB8, LIB7]
    validate_library_sensitivity_result_schema(p)


# ------------------------------------------------------------------ provenance and accuracy tier


def test_two_library_provenance_in_children_and_parent_and_tier_rollup(tmp_path: Path) -> None:
    res = _run(tmp_path, 1.0100, 1.0101)
    p = res.payload
    jobs_root = tmp_path / "jobs"
    verified = verify_two_libraries()
    for lib, rid in ((LIB8, "two_lib_case__endfb80"), (LIB7, "two_lib_case__endfb71")):
        child = json.loads((jobs_root / rid / "result_summary.json").read_text(encoding="utf-8"))
        prov = child["nuclear_data_provenance"]
        assert prov["library_id"] == lib
        assert prov["cross_sections_path"] == str(verified[lib].cross_sections_path)
        assert prov["cross_sections_sha256"] == verified[lib].cross_sections_sha256
        assert prov["manifest_verified"] is True
        assert prov["manifest_sha256"] == verified[lib].manifest_sha256
        assert p["library_provenance"][lib]["library_id"] == lib
    entry = {r["library_id"]: r for r in p["library_results"]}
    assert entry[LIB8]["nuclear_data_provenance"]["cross_sections_path"].endswith("endfb-viii.0-hdf5/cross_sections.xml")
    assert entry[LIB7]["nuclear_data_provenance"]["cross_sections_path"].endswith("endfb-vii.1-hdf5/cross_sections.xml")
    assert p["accuracy_tier"] == "screening"
    assert [c["run_id"] for c in p["child_accuracy_tiers"]] == ["two_lib_case__endfb80", "two_lib_case__endfb71"]
    assert p["precomputed_tables_used"] is False


def test_two_library_schema_rejects_null_and_missing_provenance(tmp_path: Path) -> None:
    p = _run(tmp_path, 1.0100, 1.0101).payload
    bad = copy.deepcopy(p)
    bad["delta_k"] = None
    with pytest.raises(ValueError):
        validate_library_sensitivity_result_schema(bad)
    bad2 = copy.deepcopy(p)
    del bad2["library_provenance"][LIB7]["manifest_sha256"]
    with pytest.raises(ValueError):
        validate_library_sensitivity_result_schema(bad2)


def test_two_library_cancel_before_start_writes_no_result(tmp_path: Path) -> None:
    import threading

    ev = threading.Event()
    ev.set()
    jobs_root = tmp_path / "jobs"
    res = run_two_library_sensitivity(
        _design(), jobs_root, "cancel_case", QUICK,
        queue=SerialJobQueue(jobs_root),
        child_executor=_synthetic_library_executor({LIB8: 1.0, LIB7: 1.0}),
        skip_prerun_gate=True,
        cancel_event=ev,
    )
    assert res.payload["status"] == "failed"
    assert res.payload["canceled"] is True
    assert "selected_library_id" not in res.payload
    assert not res.result_path.exists()


# ------------------------------------------------------------------ live OpenMC 0.16.0


LIVE = EigenvalueRunConfig(
    batches=20, inactive=6, particles=800, seed=5, preset="quick", accuracy_tier="screening", threads=12
)


def _live_core() -> dict[str, Any]:
    design, _ = _build_compact_bwr_core_with_reflector()
    n = 6
    design["archetype_config"]["map"] = [["pin.fuel"] * n for _ in range(n)]
    r_clip = 6.4
    design["archetype_config"]["cylindrical_clip"]["radius_cm"] = r_clip
    design["archetype_config"]["height_cm"] = 30.0
    design["radial_stack"]["core_outer_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["inner_radius_cm"] = r_clip
    design["radial_stack"]["layers"][0]["outer_radius_cm"] = r_clip + 4.0
    # The unused B4C blade sub-part is not placed in the lattice; it is dropped because the model
    # builder exports every sub-part material and ENDF/B-VII.1 stores natural carbon as C0, not C12/C13.
    design["sub_parts"] = [p for p in design["sub_parts"] if p["component_id"] != "ctrl.bwr_blade"]
    return design


def test_live_openmc_two_library_sensitivity(tmp_path: Path) -> None:
    import jsonschema
    import openmc

    assert openmc.__version__ == "0.16.0"
    jobs_root = tmp_path / "jobs"
    res = run_two_library_sensitivity(
        _live_core(), jobs_root, "live_two_library", LIVE,
        queue=SerialJobQueue(jobs_root),
    )
    p = res.payload
    assert p["status"] == "completed", p
    validate_library_sensitivity_result_schema(p)
    verified = verify_two_libraries()
    rs_schema = json.loads(
        (Path(__file__).resolve().parents[2] / "docs" / "schemas" / "result_summary.schema.json").read_text(
            encoding="utf-8"
        )
    )
    seeds = set()
    for lib, rid in ((LIB8, "live_two_library__endfb80"), (LIB7, "live_two_library__endfb71")):
        xml_dir = jobs_root / rid / "openmc_xml"
        assert list(xml_dir.glob("statepoint.*.h5")), rid
        mats = (xml_dir / "materials.xml").read_text(encoding="utf-8")
        assert str(verified[lib].cross_sections_path) in mats
        child = json.loads((jobs_root / rid / "result_summary.json").read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator(rs_schema).validate(child)
        assert child["provenance"]["library"] == lib
        assert child["nuclear_data_provenance"]["library_id"] == lib
        assert child["nuclear_data_provenance"]["cross_sections_path"] == str(verified[lib].cross_sections_path)
        seeds.add(child["provenance"]["seed"])
    assert seeds == {LIVE.seed}
    ident = p["identical_inputs"]
    for key in ("geometry.xml", "settings.xml", "input_design.json"):
        assert ident["per_file"][key]["identical"] is True, key
    assert ident["all_identical"] is True
    manifest = json.loads((jobs_root / "live_two_library" / "multi_run_manifest.json").read_text(encoding="utf-8"))
    assert manifest["job_kind"] == "paired_run"
    print("LIVE_TWO_LIBRARY", json.dumps({
        "library_results": [
            {"library_id": r["library_id"], "k_eff": r["k_eff"], "sigma_k": r["sigma_k"]} for r in p["library_results"]
        ],
        "delta_k": p["delta_k"],
        "sigma_delta_k": p["sigma_delta_k"],
        "delta_rho_pcm": p["delta_rho"]["pcm"],
        "sigma_delta_rho_pcm": p["delta_rho"]["sigma_pcm"],
        "is_significant": p["is_significant"],
        "significance_sigma": p["significance_sigma"],
        "selected_library_id": p["selected_library_id"],
        "selected_k_eff": p["selected_k_eff"],
        "worst_case_mode": p["worst_case_mode"],
        "accuracy_tier": p["accuracy_tier"],
        "identical_inputs": {k: v["identical"] for k, v in ident["per_file"].items()},
    }))
