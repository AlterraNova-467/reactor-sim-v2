"""Nuclear data library manifest verifier (M2-T16 scaffold; M2-T17 verifies data/nuclear_data_manifest.json)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REQUIRED_LIBRARY_FIELDS = ("name", "source_url", "release_version", "sha256", "license", "local_path")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_manifest(manifest_path: Path, *, check_files: bool = True) -> list[str]:
    """Validate manifest schema and optionally verify SHA-256 checksums on disk."""
    errors: list[str] = []
    if not manifest_path.is_file():
        return [f"Manifest not found: {manifest_path}"]
    data: dict[str, Any] = json.loads(manifest_path.read_text(encoding="utf-8"))
    libs = data.get("libraries")
    if not isinstance(libs, list) or not libs:
        return ["Manifest must contain a non-empty 'libraries' list"]
    for idx, lib in enumerate(libs):
        for field in REQUIRED_LIBRARY_FIELDS:
            val = lib.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"libraries[{idx}].{field}: missing or empty")
        if check_files and isinstance(lib.get("local_path"), str):
            p = Path(lib["local_path"])
            if not p.is_file():
                errors.append(f"libraries[{idx}]: file not found on disk: {p}")
            else:
                actual = sha256_file(p)
                if actual.lower() != str(lib.get("sha256", "")).lower():
                    errors.append(
                        f"libraries[{idx}]: SHA-256 mismatch for {p} (expected {lib.get('sha256')}, got {actual})"
                    )
    return errors


def main(argv: list[str]) -> int:
    manifest = (
        Path(argv[1])
        if len(argv) > 1
        else Path(__file__).resolve().parents[1] / "nuclear_data_manifest.json"
    )
    errs = verify_manifest(manifest, check_files=True)
    if errs:
        for err in errs:
            print(f"MANIFEST ERROR: {err}")
        return 1
    print(f"Manifest verified cleanly: {manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
