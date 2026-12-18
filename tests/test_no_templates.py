"""M2-T18 no-template checks and full shipped material catalog provenance gate."""

from __future__ import annotations

import json
from pathlib import Path

from data.schema_validator import scan_data_tree

REPO_ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_TEMPLATE_NAMES = (
    "starter_core",
    "starter_reactor",
    "core_template",
    "reactor_template",
    "assembly_template",
    "component_template",
    "pwr_template",
    "bwr_template",
    "htgr_template",
    "sfr_template",
    "msr_template",
)


def test_m2_t18_no_starter_or_reactor_templates_exist_in_repository() -> None:
    scan_dirs = [REPO_ROOT / "data", REPO_ROOT / "physics", REPO_ROOT / "frontend" / "src", REPO_ROOT / "src-tauri" / "src"]
    violations: list[str] = []
    for base in scan_dirs:
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            low = str(path.relative_to(REPO_ROOT)).lower()
            for token in FORBIDDEN_TEMPLATE_NAMES:
                if token in low:
                    violations.append(f"Forbidden template path: {low}")
    assert violations == [], f"Section 0.9 no-template violation: {violations}"


def test_m2_t18_no_ui_path_to_hand_define_materials() -> None:
    ui_dir = REPO_ROOT / "frontend" / "src"
    if not ui_dir.is_dir():
        return
    forbidden_ui_markers = ("createCustomMaterial", "handDefineMaterial", "addUserDefinedMaterial")
    hits: list[str] = []
    for path in ui_dir.rglob("*.ts*"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for marker in forbidden_ui_markers:
            if marker in text:
                hits.append(f"{path.relative_to(REPO_ROOT)}: {marker}")
    assert hits == [], f"UI must not allow hand-defining materials (Section 2.4): {hits}"


def test_m2_t18_full_shipped_data_tree_provenance_scan() -> None:
    data_dir = REPO_ROOT / "data"
    report = scan_data_tree(data_dir)
    assert report.ok, f"Provenance scan failed: {report.failures}"
    # 67 baseline material records + 3 isotopics presets = 70 shipped JSON files
    assert len(report.scanned_files) >= 70
    for rel in report.scanned_files:
        rec = json.loads((REPO_ROOT / rel).read_text(encoding="utf-8"))
        assert rec.get("source_citation", "").strip(), f"{rel} missing source_citation"
        assert rec.get("source_page_or_table", "").strip(), f"{rel} missing source_page_or_table"
