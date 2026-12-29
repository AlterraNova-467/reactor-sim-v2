#!/usr/bin/env python3
"""Compute and verify SHA-256 checksums for Windows installer artifacts.

Supports unsigned-installer trust mitigation: reproducible-build checksums for
NSIS setup executables and WiX MSI packages. Fails closed on any mismatch.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

CHUNK_SIZE = 1024 * 1024
INSTALLER_SUFFIXES = {".exe", ".msi"}
CHECKSUM_FORMAT = "reactor-sim-v2-installer-sha256-v1"


class ArtifactVerifyError(RuntimeError):
    """Raised when installer artifact checksum verification fails closed."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def collect_artifacts(paths: list[Path]) -> list[Path]:
    found: list[Path] = []
    for path in paths:
        if path.is_file():
            found.append(path.resolve())
            continue
        if path.is_dir():
            for child in sorted(path.rglob("*")):
                if child.is_file() and child.suffix.lower() in INSTALLER_SUFFIXES:
                    found.append(child.resolve())
            continue
        raise ArtifactVerifyError(f"Artifact path not found: {path}")
    unique: list[Path] = []
    seen: set[Path] = set()
    for item in found:
        if item not in seen:
            unique.append(item)
            seen.add(item)
    if not unique:
        raise ArtifactVerifyError("No NSIS (.exe) or WiX (.msi) installer artifacts found")
    return unique


def build_checksum_record(artifacts: list[Path], base_dir: Path | None) -> dict[str, Any]:
    records = []
    for artifact in artifacts:
        relative = artifact.name
        if base_dir is not None:
            try:
                relative = str(artifact.relative_to(base_dir.resolve()))
            except ValueError:
                relative = artifact.name
        records.append(
            {
                "path": relative.replace("\\", "/"),
                "filename": artifact.name,
                "bytes": artifact.stat().st_size,
                "sha256": sha256_file(artifact),
            }
        )
    records.sort(key=lambda item: item["path"])
    return {
        "format": CHECKSUM_FORMAT,
        "algorithm": "sha256",
        "artifacts": records,
    }


def load_checksum_record(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ArtifactVerifyError(f"Checksum record not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ArtifactVerifyError(f"Checksum record is not valid JSON: {path}: {exc}") from exc
    if data.get("format") != CHECKSUM_FORMAT:
        raise ArtifactVerifyError(f"Unsupported checksum record format: {data.get('format')}")
    artifacts = data.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise ArtifactVerifyError("Checksum record must contain a non-empty artifacts list")
    return data


def verify_against_record(
    record: dict[str, Any],
    search_roots: list[Path],
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    for index, entry in enumerate(record["artifacts"]):
        if not isinstance(entry, dict):
            raise ArtifactVerifyError(f"artifacts[{index}] is not an object")
        expected = str(entry.get("sha256", "")).strip().lower()
        filename = str(entry.get("filename") or Path(str(entry.get("path", ""))).name)
        relative = str(entry.get("path") or filename)
        if len(expected) != 64 or any(ch not in "0123456789abcdef" for ch in expected):
            raise ArtifactVerifyError(f"artifacts[{index}].sha256 is not a SHA-256 hex digest")
        located: Path | None = None
        for root in search_roots:
            candidates = [
                root / relative,
                root / filename,
            ]
            if root.is_file() and root.name == filename:
                candidates.append(root)
            for candidate in candidates:
                if candidate.is_file():
                    located = candidate
                    break
            if located is not None:
                break
            if root.is_dir():
                matches = [path for path in root.rglob(filename) if path.is_file()]
                if len(matches) == 1:
                    located = matches[0]
                    break
                if len(matches) > 1:
                    raise ArtifactVerifyError(
                        f"Multiple files named {filename} under {root}; refuse ambiguous verify"
                    )
        if located is None:
            raise ArtifactVerifyError(f"Artifact not found for verification: {relative}")
        actual = sha256_file(located)
        if actual.lower() != expected:
            raise ArtifactVerifyError(
                f"SHA-256 mismatch for {located} (expected {expected}, got {actual})"
            )
        expected_bytes = entry.get("bytes")
        if isinstance(expected_bytes, int) and located.stat().st_size != expected_bytes:
            raise ArtifactVerifyError(
                f"Size mismatch for {located} "
                f"(expected {expected_bytes} bytes, got {located.stat().st_size})"
            )
        results.append(
            {
                "path": str(located),
                "sha256": actual,
                "bytes": located.stat().st_size,
                "status": "verified",
            }
        )
    return results


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Compute or verify SHA-256 checksums for NSIS and WiX installer artifacts."
        )
    )
    parser.add_argument(
        "paths",
        nargs="*",
        type=Path,
        help="Installer files or directories that contain .exe or .msi artifacts.",
    )
    parser.add_argument(
        "--compute",
        action="store_true",
        help="Compute SHA-256 checksums and write a JSON record.",
    )
    parser.add_argument(
        "--verify",
        type=Path,
        default=None,
        help="Verify artifacts against a previously computed checksum JSON record.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Output path for --compute. Defaults to stdout.",
    )
    args = parser.parse_args(argv)

    try:
        if args.compute == bool(args.verify):
            raise ArtifactVerifyError("Specify exactly one of --compute or --verify")
        if args.compute:
            if not args.paths:
                raise ArtifactVerifyError("--compute requires at least one artifact path")
            artifacts = collect_artifacts(args.paths)
            base_dir = args.paths[0] if args.paths[0].is_dir() else args.paths[0].parent
            record = build_checksum_record(artifacts, base_dir)
            text = json.dumps(record, indent=2) + "\n"
            if args.output is None:
                sys.stdout.write(text)
            else:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(text, encoding="utf-8")
            return 0

        record = load_checksum_record(args.verify)
        search_roots = args.paths or [args.verify.parent]
        results = verify_against_record(record, search_roots)
        print(json.dumps({"verified": results}, indent=2))
        return 0
    except ArtifactVerifyError as exc:
        print(f"INSTALLER ARTIFACT ERROR: {exc}", file=sys.stderr)
        return 1


def main() -> int:
    return run()


if __name__ == "__main__":
    sys.exit(main())
