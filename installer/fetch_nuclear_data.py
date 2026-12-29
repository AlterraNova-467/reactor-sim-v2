#!/usr/bin/env python3
"""Checksum-verified OpenMC nuclear data fetch for Reactor Sim v2.

Reads URLs, archive names, and SHA-256 values from data/nuclear_data_manifest.json.
Never invents download URLs or checksums. Fails closed on any SHA-256 mismatch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = REPO_ROOT / "data" / "nuclear_data_manifest.json"
REQUIRED_LIBRARY_FIELDS = (
    "name",
    "source_url",
    "archive_filename",
    "archive_sha256",
    "sha256",
    "cross_sections_xml_sha256",
)
CHUNK_SIZE = 1024 * 1024


class NuclearDataError(RuntimeError):
    """Raised when nuclear data fetch or verification fails closed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_manifest(manifest_path: Path) -> dict[str, Any]:
    if not manifest_path.is_file():
        raise NuclearDataError(f"Manifest not found: {manifest_path}")
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise NuclearDataError(f"Manifest is not valid JSON: {manifest_path}: {exc}") from exc
    libraries = data.get("libraries")
    if not isinstance(libraries, list) or not libraries:
        raise NuclearDataError("Manifest must contain a non-empty 'libraries' list")
    return data


def validate_library_record(lib: dict[str, Any], index: int) -> None:
    for field in REQUIRED_LIBRARY_FIELDS:
        value = lib.get(field)
        if not isinstance(value, str) or not value.strip():
            raise NuclearDataError(f"libraries[{index}].{field}: missing or empty")
    source_url = str(lib["source_url"]).strip()
    parsed = urlparse(source_url)
    if parsed.scheme not in {"https", "http", "file"}:
        raise NuclearDataError(
            f"libraries[{index}].source_url has unsupported scheme: {source_url}"
        )
    archive_sha = str(lib["archive_sha256"]).strip().lower()
    xml_sha = str(lib["sha256"]).strip().lower()
    xml_sha_alias = str(lib["cross_sections_xml_sha256"]).strip().lower()
    if len(archive_sha) != 64 or any(ch not in "0123456789abcdef" for ch in archive_sha):
        raise NuclearDataError(f"libraries[{index}].archive_sha256 is not a SHA-256 hex digest")
    if len(xml_sha) != 64 or any(ch not in "0123456789abcdef" for ch in xml_sha):
        raise NuclearDataError(f"libraries[{index}].sha256 is not a SHA-256 hex digest")
    if xml_sha != xml_sha_alias:
        raise NuclearDataError(
            f"libraries[{index}]: sha256 and cross_sections_xml_sha256 disagree"
        )


def default_dest_dir(manifest: dict[str, Any]) -> Path:
    storage_root = manifest.get("storage_root")
    if isinstance(storage_root, str) and storage_root.strip():
        recorded = Path(storage_root)
        if recorded.is_dir() or recorded.parent.is_dir():
            return recorded
    return Path.home() / "reactor_sim_v2_data" / "nuclear_data"


def archive_path(dest_dir: Path, lib: dict[str, Any]) -> Path:
    return dest_dir / str(lib["archive_filename"])


def extracted_xml_path(dest_dir: Path, lib: dict[str, Any]) -> Path:
    extracted_path = lib.get("extracted_path")
    if isinstance(extracted_path, str) and extracted_path.strip():
        recorded = Path(extracted_path)
        candidate = dest_dir / recorded.name / "cross_sections.xml"
        if candidate.is_file():
            return candidate
        if recorded.is_file():
            return recorded
        xml = recorded / "cross_sections.xml" if recorded.suffix == "" else recorded
        if xml.is_file():
            return xml
    local_path = lib.get("local_path")
    if isinstance(local_path, str) and local_path.strip():
        recorded_local = Path(local_path)
        relocated = dest_dir / recorded_local.parent.name / recorded_local.name
        if relocated.is_file():
            return relocated
        if recorded_local.is_file():
            return recorded_local
    name = str(lib["name"]).lower().replace("/", "-")
    return dest_dir / name / "cross_sections.xml"


def verify_sha256(path: Path, expected: str, label: str) -> str:
    if not path.is_file():
        raise NuclearDataError(f"{label}: file not found: {path}")
    actual = sha256_file(path)
    if actual.lower() != expected.strip().lower():
        raise NuclearDataError(
            f"{label}: SHA-256 mismatch for {path} (expected {expected}, got {actual})"
        )
    return actual


def download_url(url: str, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = destination.with_suffix(destination.suffix + ".partial")
    if tmp_path.exists():
        tmp_path.unlink()
    request = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(request) as response, tmp_path.open("wb") as handle:
            while True:
                chunk = response.read(CHUNK_SIZE)
                if not chunk:
                    break
                handle.write(chunk)
    except (urllib.error.URLError, OSError) as exc:
        if tmp_path.exists():
            tmp_path.unlink()
        raise NuclearDataError(f"Download failed for {url}: {exc}") from exc
    tmp_path.replace(destination)


def extract_archive(archive: Path, dest_dir: Path) -> None:
    dest_dir.mkdir(parents=True, exist_ok=True)
    try:
        with tarfile.open(archive, mode="r:*") as tar:
            tar.extractall(dest_dir, filter="data")
    except TypeError:
        with tarfile.open(archive, mode="r:*") as tar:
            tar.extractall(dest_dir)
    except tarfile.TarError as exc:
        raise NuclearDataError(f"Failed to extract {archive}: {exc}") from exc


def plan_library(lib: dict[str, Any], dest_dir: Path) -> dict[str, Any]:
    return {
        "name": lib["name"],
        "source_url": lib["source_url"],
        "archive_filename": lib["archive_filename"],
        "archive_sha256": lib["archive_sha256"],
        "cross_sections_xml_sha256": lib["cross_sections_xml_sha256"],
        "archive_path": str(archive_path(dest_dir, lib)),
        "extracted_xml_path": str(extracted_xml_path(dest_dir, lib)),
    }


def process_library(
    lib: dict[str, Any],
    dest_dir: Path,
    *,
    dry_run: bool,
    download: bool,
    extract: bool,
) -> dict[str, Any]:
    plan = plan_library(lib, dest_dir)
    archive = Path(plan["archive_path"])
    xml_path = Path(plan["extracted_xml_path"])
    result: dict[str, Any] = {"plan": plan, "actions": []}

    if dry_run:
        if archive.is_file():
            verify_sha256(archive, str(lib["archive_sha256"]), f"{lib['name']} archive")
            result["actions"].append("verified_existing_archive")
        if xml_path.is_file():
            verify_sha256(
                xml_path,
                str(lib["cross_sections_xml_sha256"]),
                f"{lib['name']} cross_sections.xml",
            )
            result["actions"].append("verified_existing_cross_sections_xml")
        if not archive.is_file() and not xml_path.is_file():
            result["actions"].append("dry_run_missing_local_files")
        return result

    archive_ok = False
    if archive.is_file():
        verify_sha256(archive, str(lib["archive_sha256"]), f"{lib['name']} archive")
        archive_ok = True
        result["actions"].append("verified_existing_archive")
    elif download:
        download_url(str(lib["source_url"]), archive)
        try:
            verify_sha256(archive, str(lib["archive_sha256"]), f"{lib['name']} archive")
        except NuclearDataError:
            if archive.exists():
                archive.unlink()
            raise
        archive_ok = True
        result["actions"].append("downloaded_and_verified_archive")
    elif xml_path.is_file():
        verify_sha256(
            xml_path,
            str(lib["cross_sections_xml_sha256"]),
            f"{lib['name']} cross_sections.xml",
        )
        result["actions"].append("verified_existing_cross_sections_xml")
        return result
    else:
        raise NuclearDataError(
            f"{lib['name']}: archive missing at {archive} and download is disabled"
        )

    if extract and archive_ok:
        extract_archive(archive, dest_dir)
        xml_path = extracted_xml_path(dest_dir, lib)
        if not xml_path.is_file():
            matches = list(dest_dir.rglob("cross_sections.xml"))
            named = [
                path
                for path in matches
                if str(lib["name"]).split("/")[0].lower().replace("endf/b-", "endfb-")
                in str(path).lower()
                or Path(str(lib.get("extracted_path", ""))).name in str(path)
            ]
            if len(named) == 1:
                xml_path = named[0]
            elif len(matches) == 1:
                xml_path = matches[0]
        verify_sha256(
            xml_path,
            str(lib["cross_sections_xml_sha256"]),
            f"{lib['name']} cross_sections.xml",
        )
        result["actions"].append("extracted_and_verified_cross_sections_xml")
        result["plan"]["extracted_xml_path"] = str(xml_path)
    return result


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Verify or download official OpenMC nuclear data archives listed in "
            "data/nuclear_data_manifest.json. Fails closed on SHA-256 mismatch."
        )
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--dest", type=Path, default=None)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate the manifest and verify any files already on disk. Do not download.",
    )
    parser.add_argument(
        "--download",
        action="store_true",
        help="Download missing archives from the manifest source_url values.",
    )
    parser.add_argument(
        "--extract",
        action="store_true",
        help="Extract verified archives and verify cross_sections.xml SHA-256.",
    )
    parser.add_argument(
        "--library",
        action="append",
        default=[],
        help="Limit processing to one or more library names from the manifest.",
    )
    args = parser.parse_args(argv)

    try:
        manifest = load_manifest(args.manifest)
        libraries = manifest["libraries"]
        selected: list[dict[str, Any]] = []
        for index, lib in enumerate(libraries):
            if not isinstance(lib, dict):
                raise NuclearDataError(f"libraries[{index}] is not an object")
            validate_library_record(lib, index)
            if args.library and lib["name"] not in args.library:
                continue
            selected.append(lib)
        if args.library and not selected:
            raise NuclearDataError(f"No matching libraries for {args.library}")
        dest_dir = args.dest if args.dest is not None else default_dest_dir(manifest)
        dest_dir.mkdir(parents=True, exist_ok=True)

        if not args.dry_run and not args.download:
            args.download = False

        reports = []
        for lib in selected:
            reports.append(
                process_library(
                    lib,
                    dest_dir,
                    dry_run=args.dry_run or not args.download,
                    download=args.download and not args.dry_run,
                    extract=args.extract and not args.dry_run,
                )
            )
        payload = {
            "manifest": str(args.manifest),
            "dest": str(dest_dir),
            "dry_run": bool(args.dry_run or not args.download),
            "libraries": reports,
        }
        print(json.dumps(payload, indent=2))
        return 0
    except NuclearDataError as exc:
        print(f"NUCLEAR DATA ERROR: {exc}", file=sys.stderr)
        return 1


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
