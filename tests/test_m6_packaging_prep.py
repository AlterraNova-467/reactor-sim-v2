"""M6 packaging prep checks for Tauri Windows bundler config and installer scripts."""

from __future__ import annotations

import ast
import hashlib
import io
import json
import py_compile
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TAURI_CONF = REPO_ROOT / "src-tauri" / "tauri.conf.json"
INSTALLER_DIR = REPO_ROOT / "installer"
FETCH_SCRIPT = INSTALLER_DIR / "fetch_nuclear_data.py"
VERIFY_SCRIPT = INSTALLER_DIR / "verify_installer_artifacts.py"
TEST_FILE = Path(__file__).resolve()
DOCS_FILE = REPO_ROOT / "docs" / "M6_Packaging_Prep.md"

REQUIRED_INSTALLER_FILES = (
    INSTALLER_DIR / "bootstrap_wsl_openmc.ps1",
    INSTALLER_DIR / "setup_wsl_env.sh",
    FETCH_SCRIPT,
    VERIFY_SCRIPT,
    INSTALLER_DIR / "nsis_hooks.nsh",
)

EMOJI_RE = re.compile(
    "["
    "\U0001f300-\U0001faff"
    "\U00002700-\U000027bf"
    "\U0001f1e6-\U0001f1ff"
    "\U00002600-\U000026ff"
    "]+"
)

TELEMETRY_OR_UPDATER_MARKERS = (
    "telemetry",
    "sentry.io",
    "google-analytics",
    "updater.endpoint",
    "tauri-plugin-updater",
    "https://github.com/releases",
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _run_python(script: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(script), *args],
        check=False,
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )


def _write_tar_xz(path: Path, inner_name: str, payload: bytes) -> None:
    with tarfile.open(path, mode="w:xz") as tar:
        info = tarfile.TarInfo(name=inner_name)
        info.size = len(payload)
        tar.addfile(info, io.BytesIO(payload))


def test_tauri_conf_parses_and_configures_nsis_and_wix_without_updater() -> None:
    raw = TAURI_CONF.read_text(encoding="utf-8")
    config = json.loads(raw)
    bundle = config["bundle"]
    targets = bundle["targets"]
    assert "nsis" in targets
    assert "msi" in targets
    windows = bundle["windows"]
    assert isinstance(windows["nsis"], dict)
    assert isinstance(windows["wix"], dict)
    assert windows["nsis"]["installerHooks"] == "../installer/nsis_hooks.nsh"
    assert windows["wix"]["enableElevatedUpdateTask"] is False
    assert bundle["createUpdaterArtifacts"] is False
    assert config.get("plugins") == {}
    assert windows.get("certificateThumbprint") is None
    assert windows.get("timestampUrl") is None
    assert windows.get("signCommand") is None
    lowered = raw.lower()
    for marker in TELEMETRY_OR_UPDATER_MARKERS:
        assert marker not in lowered
    assert "https://schema.tauri.app/config/2" in raw
    stripped = raw.replace("https://schema.tauri.app/config/2", "")
    assert "https://" not in stripped.lower()
    assert "plugins" in config
    assert "updater" not in config.get("plugins", {})
    assert config["identifier"] == "com.astra.reactorsim.v2"
    assert windows["minimumWebview2Version"] == "159.0.4402.55"


def test_installer_scripts_exist_and_python_syntax_is_valid() -> None:
    for path in REQUIRED_INSTALLER_FILES:
        assert path.is_file(), f"missing {path}"
    py_compile.compile(str(FETCH_SCRIPT), doraise=True)
    py_compile.compile(str(VERIFY_SCRIPT), doraise=True)
    py_compile.compile(str(TEST_FILE), doraise=True)
    ast.parse(FETCH_SCRIPT.read_text(encoding="utf-8"))
    ast.parse(VERIFY_SCRIPT.read_text(encoding="utf-8"))
    bash_check = subprocess.run(
        ["bash", "-n", str(INSTALLER_DIR / "setup_wsl_env.sh")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert bash_check.returncode == 0, bash_check.stderr


def test_packaging_files_contain_zero_emojis() -> None:
    paths = [
        TAURI_CONF,
        DOCS_FILE,
        TEST_FILE,
        REPO_ROOT / ".gitattributes",
        *REQUIRED_INSTALLER_FILES,
    ]
    for path in paths:
        text = path.read_text(encoding="utf-8")
        match = EMOJI_RE.search(text)
        assert match is None, f"emoji found in {path}: {match.group(0)!r}"


def test_ruff_check_installer_and_this_test_file() -> None:
    ruff_bin = shutil.which("ruff")
    if ruff_bin is not None:
        cmd = [ruff_bin, "check", str(INSTALLER_DIR), str(TEST_FILE)]
    else:
        cmd = [sys.executable, "-m", "ruff", "check", str(INSTALLER_DIR), str(TEST_FILE)]
    result = subprocess.run(
        cmd,
        check=False,
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_gitattributes_and_setup_script_enforce_lf_line_endings() -> None:
    gitattributes = REPO_ROOT / ".gitattributes"
    assert gitattributes.is_file(), "missing .gitattributes"
    text = gitattributes.read_text(encoding="utf-8")
    assert "*.sh text eol=lf" in text
    setup_script = INSTALLER_DIR / "setup_wsl_env.sh"
    raw = setup_script.read_bytes()
    assert b"\r" not in raw, "installer/setup_wsl_env.sh contains CR bytes"
    bootstrap = (INSTALLER_DIR / "bootstrap_wsl_openmc.ps1").read_text(encoding="utf-8")
    assert "tr -d '\\r'" in bootstrap


def test_fetch_nuclear_data_dry_run_reads_official_manifest(tmp_path: Path) -> None:
    result = _run_python(
        FETCH_SCRIPT,
        [
            "--dry-run",
            "--manifest",
            str(REPO_ROOT / "data" / "nuclear_data_manifest.json"),
            "--dest",
            str(tmp_path / "nuclear_data"),
        ],
    )
    # Destination installer/ does not contain the multi-GB archives; dry-run
    # still validates the official manifest fields and URLs.
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    names = [item["plan"]["name"] for item in payload["libraries"]]
    assert names == ["ENDF/B-VIII.0", "ENDF/B-VII.1"]
    urls = [item["plan"]["source_url"] for item in payload["libraries"]]
    assert urls[0] == "https://anl.box.com/shared/static/uhbxlrx7hvxqw27psymfbhi7bx7s6u6a.xz"
    assert urls[1] == "https://anl.box.com/shared/static/9igk353zpy8fn9ttvtrqgzvw1vtejoz6.xz"


def test_fetch_nuclear_data_download_and_fail_closed_on_mismatch(tmp_path: Path) -> None:
    xml_payload = b"<cross_sections>fixture-endf</cross_sections>\n"
    archive_path = tmp_path / "fixture_lib.tar.xz"
    inner = "fixture-lib-hdf5/cross_sections.xml"
    _write_tar_xz(archive_path, inner, xml_payload)
    archive_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
    xml_sha = _sha256_bytes(xml_payload)

    manifest = {
        "libraries": [
            {
                "name": "FIXTURE-LIB",
                "source_url": archive_path.resolve().as_uri(),
                "archive_filename": "fixture_lib.tar.xz",
                "archive_sha256": archive_sha,
                "sha256": xml_sha,
                "cross_sections_xml_sha256": xml_sha,
                "extracted_path": str(tmp_path / "extracted" / "fixture-lib-hdf5"),
                "local_path": str(
                    tmp_path / "extracted" / "fixture-lib-hdf5" / "cross_sections.xml"
                ),
            }
        ]
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    dest = tmp_path / "dest"

    dry = _run_python(
        FETCH_SCRIPT,
        ["--dry-run", "--manifest", str(manifest_path), "--dest", str(dest)],
    )
    assert dry.returncode == 0, dry.stderr
    assert not (dest / "fixture_lib.tar.xz").exists()

    downloaded = _run_python(
        FETCH_SCRIPT,
        [
            "--download",
            "--extract",
            "--manifest",
            str(manifest_path),
            "--dest",
            str(dest),
        ],
    )
    assert downloaded.returncode == 0, downloaded.stderr
    extracted_xml = dest / "fixture-lib-hdf5" / "cross_sections.xml"
    assert extracted_xml.is_file()
    assert extracted_xml.read_bytes() == xml_payload

    again = _run_python(
        FETCH_SCRIPT,
        [
            "--download",
            "--extract",
            "--manifest",
            str(manifest_path),
            "--dest",
            str(dest),
        ],
    )
    assert again.returncode == 0, again.stderr

    bad_manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    bad_manifest["libraries"][0]["archive_sha256"] = "0" * 64
    bad_path = tmp_path / "bad_manifest.json"
    bad_path.write_text(json.dumps(bad_manifest), encoding="utf-8")
    mismatch_dest = tmp_path / "mismatch"
    failed = _run_python(
        FETCH_SCRIPT,
        [
            "--download",
            "--manifest",
            str(bad_path),
            "--dest",
            str(mismatch_dest),
        ],
    )
    assert failed.returncode != 0
    assert "SHA-256 mismatch" in failed.stderr
    leftover = mismatch_dest / "fixture_lib.tar.xz"
    assert not leftover.exists()


def test_verify_installer_artifacts_compute_and_fail_closed(tmp_path: Path) -> None:
    nsis = tmp_path / "Reactor Sim v2_0.1.0_x64-setup.exe"
    msi = tmp_path / "Reactor Sim v2_0.1.0_x64_en-US.msi"
    nsis.write_bytes(b"nsis-fixture-bytes")
    msi.write_bytes(b"wix-msi-fixture-bytes")
    record = tmp_path / "SHA256SUMS.json"

    computed = _run_python(
        VERIFY_SCRIPT,
        ["--compute", str(tmp_path), "--output", str(record)],
    )
    assert computed.returncode == 0, computed.stderr
    payload = json.loads(record.read_text(encoding="utf-8"))
    assert payload["algorithm"] == "sha256"
    assert len(payload["artifacts"]) == 2

    verified = _run_python(
        VERIFY_SCRIPT,
        ["--verify", str(record), str(tmp_path)],
    )
    assert verified.returncode == 0, verified.stderr

    nsis.write_bytes(b"tampered-nsis-fixture")
    failed = _run_python(
        VERIFY_SCRIPT,
        ["--verify", str(record), str(tmp_path)],
    )
    assert failed.returncode != 0
    assert "SHA-256 mismatch" in failed.stderr


def test_setup_wsl_env_dry_run_reads_environment_lock() -> None:
    result = subprocess.run(
        ["bash", str(INSTALLER_DIR / "setup_wsl_env.sh"), "--dry-run"],
        check=False,
        capture_output=True,
        text=True,
        cwd=str(REPO_ROOT),
    )
    combined = result.stdout + result.stderr
    if result.returncode != 0:
        # A clean Linux CI host may lack Miniforge. The script must fail closed
        # without inventing a download URL, after successfully reading the lock.
        assert "OpenMC 0.16.0" in combined
        assert "CoolProp 8.1.0" in combined
        assert "does not record a Miniforge installer URL" in combined
        return
    assert "OpenMC 0.16.0" in combined
    assert "CoolProp 8.1.0" in combined
    assert "Python 3.13.18" in combined


def test_fetch_script_does_not_hardcode_nuclear_data_urls() -> None:
    source = FETCH_SCRIPT.read_text(encoding="utf-8")
    assert "anl.box.com" not in source
    assert "200cc6b97aa8cacc3f70ebc169bb91cf39381875fc80fb91ec5d84292da9b970" not in source
    assert "5bc4b62a602d569e3a801c3499f03378192e83623c3eb39500804178706781f9" not in source
