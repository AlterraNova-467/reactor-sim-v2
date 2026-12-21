"""Two-library k-eff sensitivity: ENDF/B-VIII.0 versus ENDF/B-VII.1 (M3-T19).

The same core design is run on both nuclear data libraries through SerialJobQueue
(M3-T06) as the two children of one parent multi-run job (job_kind "paired_run"), with
identical geometry, identical OpenMC settings and an identical seed (seed policy
"identical_seed_both_libraries"). Both libraries are verified against
data/nuclear_data_manifest.json (SHA-256 of each cross_sections.xml recomputed on disk by
data/nuclear_data/verify_manifest.py) before either run starts; a missing or tampered
library fails fast with a structured LibrarySensitivityError and no run is queued.

Every child result_summary.json and the parent two_library_sensitivity_result.json record
explicit nuclear data provenance (library_id, cross_sections_path, cross_sections_sha256,
manifest_sha256, manifest_verified, verified_utc).

Definitions (all values float64):
- delta_k = k_ENDF/B-VIII.0 - k_ENDF/B-VII.1
- sigma_delta_k = sqrt(sigma_8^2 + sigma_7^2) (independent Monte Carlo runs)
- delta_rho = rho_8 - rho_7 with rho = (k - 1) / k, i.e. delta_rho = delta_k / (k_8 * k_7);
  sigma_delta_rho = sqrt((sigma_8 / k_8^2)^2 + (sigma_7 / k_7^2)^2); pcm = 1e5 * delta_rho.
- Significance rule: is_significant = abs(delta_k) > significance_sigma * sigma_delta_k,
  with significance_sigma = 2.0 by default (configurable, must be > 0).

Worst-case selection rule (conservative for criticality safety):
- worst_case_mode "max_k_eff" (default): the library with the larger k_eff.
- worst_case_mode "max_k_eff_plus_sigma": the library with the larger k_eff + sigma_k
  (upper 1-sigma bound), i.e. the lower shutdown margin bound.
- Exact ties select the primary library ENDF/B-VIII.0.
- When the difference is not statistically significant, the worst-case library is selected
  as the reported result. When the difference is statistically significant, the worst-case
  library is still selected (conservative), and a significant-difference warning records
  both libraries and both k-eff values.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import jsonschema
import numpy as np
from data.nuclear_data.verify_manifest import sha256_file, verify_manifest

from physics.materials.catalog import MATERIALS_DIR
from physics.neutronics.accuracy_tier import aggregate_multi_run_accuracy_tier
from physics.neutronics.coefficients import ChildRunExecutor, _extract_k_and_sigma
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.runner import EigenvalueRunConfig, run_openmc_eigenvalue
from physics.worker.events import utc_now_iso
from physics.worker.job_folder import JobFolder
from physics.worker.queue import QueuedRunSpec, SerialJobQueue, WorkerCancelSignal

REPO_ROOT = Path(__file__).resolve().parents[2]
LIBRARY_SENSITIVITY_SCHEMA_PATH = REPO_ROOT / "docs" / "schemas" / "library_sensitivity_result.schema.json"
RESULT_FILENAME = "two_library_sensitivity_result.json"

LIBRARY_ENDF_B_VIII_0 = "ENDF/B-VIII.0"
LIBRARY_ENDF_B_VII_1 = "ENDF/B-VII.1"
TWO_LIBRARIES: tuple[str, str] = (LIBRARY_ENDF_B_VIII_0, LIBRARY_ENDF_B_VII_1)

DEFAULT_SIGNIFICANCE_SIGMA = 2.0
SEED_POLICY = "identical_seed_both_libraries"
WorstCaseMode = Literal["max_k_eff", "max_k_eff_plus_sigma"]
WORST_CASE_MODES: tuple[str, ...] = ("max_k_eff", "max_k_eff_plus_sigma")
PCM_PER_UNIT_REACTIVITY = 1.0e5


class LibrarySensitivityError(ValueError):
    """Structured rejection for two-library sensitivity inputs, verification, or execution."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "details": dict(self.details)}


def _f64(value: Any) -> float:
    return float(np.float64(value))


@dataclass(frozen=True)
class VerifiedLibrary:
    """One nuclear data library verified against the manifest before use."""

    library_id: str
    role: str
    cross_sections_path: Path
    cross_sections_sha256: str
    manifest_path: Path
    manifest_sha256: str
    verified_utc: str

    def provenance(self) -> dict[str, Any]:
        return {
            "library_id": self.library_id,
            "library_role": self.role,
            "cross_sections_path": str(self.cross_sections_path),
            "cross_sections_sha256": self.cross_sections_sha256,
            "manifest_path": str(self.manifest_path),
            "manifest_sha256": self.manifest_sha256,
            "manifest_verified": True,
            "verified_utc": self.verified_utc,
        }


def verify_two_libraries(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
) -> dict[str, VerifiedLibrary]:
    """Verify ENDF/B-VIII.0 and ENDF/B-VII.1 against the manifest; fail fast on any problem."""
    manifest_path = Path(manifest_path)
    if not manifest_path.is_file():
        raise LibrarySensitivityError(
            "manifest_not_found",
            f"Nuclear data manifest not found: {manifest_path}",
            {"manifest_path": str(manifest_path)},
        )
    errors = verify_manifest(manifest_path, check_files=True)
    if errors:
        raise LibrarySensitivityError(
            "manifest_verification_failed",
            "Nuclear data manifest verification failed before the two-library run: " + "; ".join(errors),
            {"manifest_path": str(manifest_path), "errors": list(errors)},
        )
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = {str(e.get("name")): e for e in data.get("libraries", []) if isinstance(e, dict)}
    missing = [lib for lib in TWO_LIBRARIES if lib not in entries]
    if missing:
        raise LibrarySensitivityError(
            "library_missing_from_manifest",
            f"Required nuclear data libraries missing from manifest: {missing}",
            {"missing": missing, "available": sorted(entries)},
        )
    manifest_sha = sha256_file(manifest_path)
    verified_utc = utc_now_iso()
    out: dict[str, VerifiedLibrary] = {}
    for lib in TWO_LIBRARIES:
        entry = entries[lib]
        xml_path = Path(str(entry["local_path"]))
        if not xml_path.is_file():
            raise LibrarySensitivityError(
                "library_file_missing",
                f"cross_sections.xml for {lib} not found at {xml_path}",
                {"library_id": lib, "cross_sections_path": str(xml_path)},
            )
        actual = sha256_file(xml_path)
        expected = str(entry["sha256"]).lower()
        if actual.lower() != expected:
            raise LibrarySensitivityError(
                "library_checksum_mismatch",
                f"SHA-256 mismatch for {lib} cross_sections.xml at {xml_path}",
                {"library_id": lib, "expected_sha256": expected, "actual_sha256": actual},
            )
        out[lib] = VerifiedLibrary(
            library_id=lib,
            role=str(entry.get("role", "")),
            cross_sections_path=xml_path,
            cross_sections_sha256=actual.lower(),
            manifest_path=manifest_path.resolve(),
            manifest_sha256=manifest_sha,
            verified_utc=verified_utc,
        )
    return out


@dataclass(frozen=True)
class LibrarySensitivityConfig:
    """Configuration of the significance rule and worst-case selection."""

    significance_sigma: float = DEFAULT_SIGNIFICANCE_SIGMA
    worst_case_mode: WorstCaseMode = "max_k_eff"

    def __post_init__(self) -> None:
        s = self.significance_sigma
        if isinstance(s, bool) or not isinstance(s, (int, float, np.floating)) or not math.isfinite(float(s)) or float(s) <= 0.0:
            raise LibrarySensitivityError(
                "invalid_significance_sigma",
                f"significance_sigma must be a finite number > 0, got {s!r}.",
                {"significance_sigma": s},
            )
        if self.worst_case_mode not in WORST_CASE_MODES:
            raise LibrarySensitivityError(
                "invalid_worst_case_mode",
                f"worst_case_mode must be one of {list(WORST_CASE_MODES)}, got {self.worst_case_mode!r}.",
                {"worst_case_mode": self.worst_case_mode},
            )


@dataclass(frozen=True)
class LibraryKeff:
    library_id: str
    run_id: str
    k_eff: float
    sigma_k: float
    accuracy_tier: str
    verified: bool
    provenance: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "library_id": self.library_id,
            "run_id": self.run_id,
            "k_eff": self.k_eff,
            "sigma_k": self.sigma_k,
            "accuracy_tier": self.accuracy_tier,
            "verified": self.verified,
            "nuclear_data_provenance": dict(self.provenance),
        }


def compare_library_keffs(
    k8: float,
    sigma8: float,
    k7: float,
    sigma7: float,
    *,
    significance_sigma: float = DEFAULT_SIGNIFICANCE_SIGMA,
    worst_case_mode: str = "max_k_eff",
) -> dict[str, Any]:
    """Compute delta_k, combined uncertainty, delta_rho, significance, and worst-case selection."""
    cfg = LibrarySensitivityConfig(significance_sigma=significance_sigma, worst_case_mode=worst_case_mode)  # type: ignore[arg-type]
    k8, sigma8, k7, sigma7 = _f64(k8), _f64(sigma8), _f64(k7), _f64(sigma7)
    for name, val in (("k_eff_endfb8", k8), ("k_eff_endfb7", k7)):
        if not math.isfinite(val) or val <= 0.0:
            raise LibrarySensitivityError("invalid_keff", f"{name} must be finite and > 0, got {val!r}.", {name: val})
    for name, val in (("sigma_k_endfb8", sigma8), ("sigma_k_endfb7", sigma7)):
        if not math.isfinite(val) or val < 0.0:
            raise LibrarySensitivityError("invalid_sigma", f"{name} must be finite and >= 0, got {val!r}.", {name: val})

    delta_k = _f64(k8 - k7)
    sigma_delta_k = _f64(np.sqrt(np.float64(sigma8) ** 2 + np.float64(sigma7) ** 2))
    n_sigma = float(cfg.significance_sigma)
    threshold = _f64(n_sigma * sigma_delta_k)
    is_significant = bool(abs(delta_k) > threshold)
    ratio = _f64(abs(delta_k) / sigma_delta_k) if sigma_delta_k > 0.0 else None

    delta_rho = _f64(delta_k / (k8 * k7))
    sigma_delta_rho = _f64(np.sqrt((sigma8 / k8**2) ** 2 + (sigma7 / k7**2) ** 2))

    if cfg.worst_case_mode == "max_k_eff_plus_sigma":
        metric8, metric7 = _f64(k8 + sigma8), _f64(k7 + sigma7)
        metric_name = "k_eff + sigma_k"
    else:
        metric8, metric7 = k8, k7
        metric_name = "k_eff"
    if metric7 > metric8:
        worst_lib, worst_k, worst_s = LIBRARY_ENDF_B_VII_1, k7, sigma7
    else:
        worst_lib, worst_k, worst_s = LIBRARY_ENDF_B_VIII_0, k8, sigma8

    if is_significant:
        reason = (
            f"Library difference is statistically significant: abs(delta_k) = {abs(delta_k):.6e} > "
            f"{n_sigma:g} * sigma_delta_k = {threshold:.6e}. The worst-case library by {metric_name} "
            f"({cfg.worst_case_mode}) is selected conservatively; both library results are reported."
        )
    else:
        reason = (
            f"Library difference is not statistically significant: abs(delta_k) = {abs(delta_k):.6e} <= "
            f"{n_sigma:g} * sigma_delta_k = {threshold:.6e}. The worst-case library by {metric_name} "
            f"({cfg.worst_case_mode}) is selected."
        )
    if metric7 == metric8:
        reason += " Exact tie on the worst-case metric; the primary library ENDF/B-VIII.0 is selected."

    out: dict[str, Any] = {
        "delta_k": delta_k,
        "sigma_delta_k": sigma_delta_k,
        "significance_sigma": n_sigma,
        "significance_threshold": threshold,
        "is_significant": is_significant,
        "significance_rule": "is_significant = abs(delta_k) > significance_sigma * sigma_delta_k",
        "delta_rho": {
            "dk_over_k": delta_rho,
            "pcm": _f64(delta_rho * PCM_PER_UNIT_REACTIVITY),
            "sigma_dk_over_k": sigma_delta_rho,
            "sigma_pcm": _f64(sigma_delta_rho * PCM_PER_UNIT_REACTIVITY),
            "definition": (
                "delta_rho = rho(ENDF/B-VIII.0) - rho(ENDF/B-VII.1) with rho = (k - 1) / k, "
                "equal to delta_k / (k_ENDF/B-VIII.0 * k_ENDF/B-VII.1); "
                "sigma_delta_rho = sqrt((sigma_8 / k_8^2)^2 + (sigma_7 / k_7^2)^2); pcm = 1e5 * delta_rho"
            ),
        },
        "worst_case_mode": cfg.worst_case_mode,
        "worst_case_rule": (
            "Conservative criticality selection: max_k_eff selects the larger k_eff; "
            "max_k_eff_plus_sigma selects the larger k_eff + sigma_k; exact ties select ENDF/B-VIII.0. "
            "Applied when the difference is not significant, and also when it is significant "
            "(with a significant-difference warning)."
        ),
        "selected_library_id": worst_lib,
        "selected_k_eff": worst_k,
        "selected_sigma_k": worst_s,
        "selection_basis": "worst_case",
        "selection_reason": reason,
    }
    if ratio is not None:
        out["delta_k_in_combined_sigma"] = ratio
    if is_significant:
        out["significant_difference_warning"] = {
            "code": "TWO_LIBRARY_DIFFERENCE_SIGNIFICANT",
            "libraries": [LIBRARY_ENDF_B_VIII_0, LIBRARY_ENDF_B_VII_1],
            "k_eff_endfb8": k8,
            "sigma_k_endfb8": sigma8,
            "k_eff_endfb7": k7,
            "sigma_k_endfb7": sigma7,
            "message": (
                f"ENDF/B-VIII.0 k_eff = {k8:.6f} +/- {sigma8:.6f} and ENDF/B-VII.1 k_eff = {k7:.6f} +/- "
                f"{sigma7:.6f} differ by more than {n_sigma:g} combined sigma; the library choice materially "
                "affects k-eff for this core."
            ),
        }
    return out


def validate_library_sensitivity_result_schema(payload: dict[str, Any]) -> None:
    """Validate a two_library_sensitivity_result payload against its schema."""
    schema = json.loads(LIBRARY_SENSITIVITY_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = [f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors]
        raise ValueError(f"{RESULT_FILENAME} failed schema validation: {msgs}")




# ---------------------------------------------------------------------------------------------
# Nuclide availability reconciliation across the two libraries
# ---------------------------------------------------------------------------------------------
#
# The two official OpenMC HDF5 libraries do not carry the same nuclide set. ENDF/B-VII.1 has no
# O-18 evaluation and stores natural carbon as elemental C0, while ENDF/B-VIII.0 has O-18 and
# stores carbon as C-12 and C-13. OpenMC stops with "Could not find nuclide ..." when a
# materials.xml lists a nuclide that the selected library lacks, so a water-reactor core built
# from the catalog cannot run on ENDF/B-VII.1 unchanged.
#
# Policy (recorded in every result as "nuclide_reconciliation"):
# 1. Read the nuclide set of each verified library from its cross_sections.xml (neutron entries).
# 2. Any nuclide present in BOTH libraries is left untouched, so the comparison stays faithful
#    wherever both libraries can represent the nuclide.
# 3. A nuclide absent from exactly one library is mapped, in BOTH child materials.xml files, to the
#    isotope of the same element that is present in both libraries and whose mass number is closest
#    to the element's standard atomic weight (for O-18 this is O-16). Applying the same mapping to
#    both libraries keeps the two cores identical in composition.
# 4. If the element has no isotope present in both libraries (natural carbon: C-12/C-13 in
#    ENDF/B-VIII.0, elemental C0 in ENDF/B-VII.1), the nuclide is mapped only in the library that
#    lacks it, to that element's evaluation present in that library (elemental form if present,
#    otherwise the available isotope with mass number closest to the standard atomic weight).
# 5. Atom counts are conserved: the mapped atoms are added to the target. For weight fractions
#    (wo) the transferred weight is scaled by M_target / M_source; for atom fractions (ao) the
#    fraction is transferred directly. The material mass density (g/cm3, kg/m3 or g/cc) is scaled
#    by (new total mass) / (old total mass) so that the atom densities of all unmapped nuclides
#    are unchanged.
# 6. If no target exists in the library that lacks the nuclide, the run fails fast with a
#    structured LibrarySensitivityError (no silent substitution).

_NUCLIDE_RE = re.compile(r"^([A-Z][a-z]?)(\d+)(?:_m\d+)?$")
_DENSITY_MASS_UNITS = ("g/cm3", "g/cc", "kg/m3")


def library_neutron_nuclides(cross_sections_xml: Path) -> frozenset[str]:
    """Nuclides with neutron data listed in a cross_sections.xml index."""
    root = ET.parse(cross_sections_xml).getroot()
    names: set[str] = set()
    for lib in root.findall("library"):
        if lib.attrib.get("type") != "neutron":
            continue
        for mat in lib.attrib.get("materials", "").split():
            names.add(mat)
    return frozenset(names)


def _split_nuclide(name: str) -> tuple[str, int] | None:
    m = _NUCLIDE_RE.match(name)
    if m is None:
        return None
    return m.group(1), int(m.group(2))


def _closest_to_standard_weight(element: str, candidates: list[str]) -> str:
    import openmc.data

    weight = float(openmc.data.atomic_weight(element))

    def key(n: str) -> tuple[float, int, str]:
        parts = _split_nuclide(n)
        a = parts[1] if parts is not None else 0
        return (abs(a - weight), a, n)

    return min(candidates, key=key)


def plan_nuclide_reconciliation(
    used_nuclides: set[str],
    available: dict[str, frozenset[str]],
) -> dict[str, dict[str, str]]:
    """Return {library_id: {source_nuclide: target_nuclide}} for nuclides not in both libraries."""
    common = available[LIBRARY_ENDF_B_VIII_0] & available[LIBRARY_ENDF_B_VII_1]
    plan: dict[str, dict[str, str]] = {LIBRARY_ENDF_B_VIII_0: {}, LIBRARY_ENDF_B_VII_1: {}}
    for nuc in sorted(used_nuclides):
        parts = _split_nuclide(nuc)
        if nuc in common:
            continue
        lacking = [lib for lib in TWO_LIBRARIES if nuc not in available[lib]]
        if not lacking:
            # Present in both but excluded from common only if naming differs; nothing to do.
            continue
        if parts is None:
            raise LibrarySensitivityError(
                "nuclide_unavailable_in_library",
                f"Nuclide {nuc!r} is not available in {lacking} and cannot be mapped.",
                {"nuclide": nuc, "lacking_libraries": lacking},
            )
        element = parts[0]
        common_isotopes = [
            n for n in common
            if (sp := _split_nuclide(n)) is not None and sp[0] == element and sp[1] > 0
        ]
        if common_isotopes:
            target = _closest_to_standard_weight(element, common_isotopes)
            for lib in TWO_LIBRARIES:
                plan[lib][nuc] = target
            continue
        for lib in lacking:
            elemental = f"{element}0"
            if elemental in available[lib]:
                plan[lib][nuc] = elemental
                continue
            lib_isotopes = [
                n for n in available[lib]
                if (sp := _split_nuclide(n)) is not None and sp[0] == element and sp[1] > 0
            ]
            if not lib_isotopes:
                raise LibrarySensitivityError(
                    "nuclide_unavailable_in_library",
                    f"Nuclide {nuc!r} is unavailable in {lib} and no {element} evaluation can replace it.",
                    {"nuclide": nuc, "library_id": lib},
                )
            plan[lib][nuc] = _closest_to_standard_weight(element, lib_isotopes)
    return plan


def _entry_atoms_and_mass(el: ET.Element) -> tuple[float, float, str]:
    import openmc.data

    name = el.attrib["name"]
    mass = float(openmc.data.atomic_mass(name))
    if "wo" in el.attrib:
        wo = float(el.attrib["wo"])
        return wo / mass, wo, "wo"
    if "ao" in el.attrib:
        ao = float(el.attrib["ao"])
        return ao, ao * mass, "ao"
    raise LibrarySensitivityError(
        "unsupported_nuclide_fraction",
        f"Nuclide {name!r} has neither wo nor ao fraction in materials.xml.",
        {"nuclide": name},
    )


def apply_nuclide_mapping(materials_xml: Path, mapping: dict[str, str]) -> list[dict[str, Any]]:
    """Apply {source: target} nuclide mapping to materials.xml with atom conservation."""
    import openmc.data

    if not mapping:
        return []
    tree = ET.parse(materials_xml)
    root = tree.getroot()
    applied: list[dict[str, Any]] = []
    for mat in root.findall("material"):
        entries = [c for c in mat if c.tag in ("nuclide",)]
        sources = [e for e in entries if e.attrib.get("name") in mapping]
        if not sources:
            continue
        dens = mat.find("density")
        old_total_mass = sum(_entry_atoms_and_mass(e)[1] for e in entries)
        records: list[dict[str, Any]] = []
        for src in sources:
            s_name = src.attrib["name"]
            t_name = mapping[s_name]
            atoms, _mass, basis = _entry_atoms_and_mass(src)
            target = next((e for e in mat.findall("nuclide") if e.attrib.get("name") == t_name), None)
            if basis == "wo":
                transfer = atoms * float(openmc.data.atomic_mass(t_name))
            else:
                transfer = atoms
            if target is None:
                target = ET.Element("nuclide", {"name": t_name, basis: repr(transfer)})
                idx = list(mat).index(src)
                mat.insert(idx, target)
            else:
                if basis not in target.attrib:
                    raise LibrarySensitivityError(
                        "unsupported_nuclide_fraction",
                        f"Target nuclide {t_name!r} uses a different fraction basis than {s_name!r}.",
                        {"source": s_name, "target": t_name},
                    )
                target.attrib[basis] = repr(float(target.attrib[basis]) + transfer)
            mat.remove(src)
            records.append(
                {
                    "material": mat.attrib.get("name", mat.attrib.get("id", "")),
                    "source_nuclide": s_name,
                    "target_nuclide": t_name,
                    "fraction_basis": basis,
                    "source_fraction": float(src.attrib[basis]),
                    "atom_conserving": True,
                }
            )
        new_entries = [c for c in mat if c.tag == "nuclide"]
        new_total_mass = sum(_entry_atoms_and_mass(e)[1] for e in new_entries)
        if dens is not None and dens.attrib.get("units") in _DENSITY_MASS_UNITS and old_total_mass > 0.0:
            old_density = float(dens.attrib["value"])
            new_density = old_density * new_total_mass / old_total_mass
            dens.attrib["value"] = repr(new_density)
            for r in records:
                r["density_units"] = dens.attrib["units"]
                r["density_before"] = old_density
                r["density_after"] = new_density
        applied.extend(records)
    tree.write(materials_xml, encoding="utf-8", xml_declaration=True)
    return applied

def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _normalized_materials_xml(path: Path) -> str:
    """materials.xml text with the library cross_sections path removed (library-dependent by design)."""
    text = path.read_text(encoding="utf-8")
    return re.sub(r"<cross_sections>.*?</cross_sections>", "<cross_sections/>", text, flags=re.DOTALL)


def _cross_sections_in_materials_xml(path: Path) -> str:
    root = ET.parse(path).getroot()
    el = root.find("cross_sections")
    return "" if el is None or el.text is None else el.text.strip()


def _input_fingerprints(job_dir: Path) -> dict[str, Any]:
    xml_dir = job_dir / "openmc_xml"
    fp: dict[str, Any] = {}
    for name in ("geometry.xml", "settings.xml", "tallies.xml"):
        p = xml_dir / name
        if p.is_file():
            fp[name] = _sha256_bytes(p.read_bytes())
    mats = xml_dir / "materials.xml"
    if mats.is_file():
        fp["materials_xml_without_cross_sections"] = _sha256_bytes(_normalized_materials_xml(mats).encode("utf-8"))
        fp["cross_sections_in_materials_xml"] = _cross_sections_in_materials_xml(mats)
    design = job_dir / "input_design.json"
    if design.is_file():
        fp["input_design.json"] = _sha256_bytes(design.read_bytes())
    sp = sorted(xml_dir.glob("statepoint.*.h5")) if xml_dir.is_dir() else []
    fp["statepoint_files"] = [p.name for p in sp]
    return fp


def _record_child_provenance(job_dir: Path, prov: dict[str, Any]) -> dict[str, Any]:
    path = job_dir / "result_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    summary["nuclear_data_provenance"] = dict(prov)
    path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


@dataclass(frozen=True)
class LibrarySensitivityResult:
    parent_job_id: str
    payload: dict[str, Any]
    result_path: Path


def run_two_library_sensitivity(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    config: LibrarySensitivityConfig | None = None,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
    cancel_event: threading.Event | None = None,
    is_canceled: Callable[[], bool] | None = None,
) -> LibrarySensitivityResult:
    """Run the same core on ENDF/B-VIII.0 and ENDF/B-VII.1 through SerialJobQueue and compare k-eff."""
    cfg = config if config is not None else LibrarySensitivityConfig()
    jobs_root = Path(jobs_root)

    # 1. Verify both libraries against the manifest before anything is queued.
    verified = verify_two_libraries(manifest_path)

    def canceled() -> bool:
        if cancel_event is not None and cancel_event.is_set():
            return True
        return bool(is_canceled is not None and is_canceled())

    design_before = copy.deepcopy(design_snapshot)
    q = queue if queue is not None else SerialJobQueue(jobs_root)
    seed = int(base_run_config.seed)

    specs: list[QueuedRunSpec] = []
    cfgs: dict[str, EigenvalueRunConfig] = {}
    lib_of_run: dict[str, str] = {}
    for lib in TWO_LIBRARIES:
        tag = "endfb80" if lib == LIBRARY_ENDF_B_VIII_0 else "endfb71"
        run_id = f"{parent_job_id}__{tag}"
        run_cfg = replace(base_run_config, library_name=lib, seed=seed)
        cfgs[run_id] = run_cfg
        lib_of_run[run_id] = lib
        specs.append(
            QueuedRunSpec(
                run_id=run_id,
                design_snapshot=copy.deepcopy(design_snapshot),
                settings={
                    "label": f"two-library sensitivity: {lib}",
                    "preset": run_cfg.preset,
                    "suite": "two_library_sensitivity",
                    "library_id": lib,
                    "cross_sections_path": str(verified[lib].cross_sections_path),
                    "seed": seed,
                },
                parent_job_id=parent_job_id,
                label=f"two-library sensitivity: {lib}",
                library_name=lib,
            )
        )

    parent_dir = jobs_root / parent_job_id
    children: list[LibraryKeff] = []
    summaries: list[dict[str, Any]] = []
    fingerprints: dict[str, dict[str, Any]] = {}
    reconciliation: dict[str, list[dict[str, Any]]] = {}
    status = "completed"
    failure: dict[str, Any] | None = None

    def _write(payload: dict[str, Any]) -> Path:
        parent_dir.mkdir(parents=True, exist_ok=True)
        path = parent_dir / RESULT_FILENAME
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        return path

    if canceled():
        payload = _base_payload(parent_job_id, base_run_config, cfg, verified, seed)
        payload.update({"status": "failed", "canceled": True, "reason": "canceled_by_user", "stale_value_written": False})
        return LibrarySensitivityResult(parent_job_id, payload, parent_dir / RESULT_FILENAME)

    available = {lib: library_neutron_nuclides(verified[lib].cross_sections_path) for lib in TWO_LIBRARIES}
    plans: dict[str, dict[str, str]] = {}
    used_nuclides: set[str] = set()

    q.enqueue_multi_run(
        parent_job_id,
        "paired_run",
        specs,
        metadata={
            "suite": "two_library_sensitivity",
            "libraries": list(TWO_LIBRARIES),
            "seed_policy": SEED_POLICY,
            "seed": seed,
        },
        skip_prerun_gate=skip_prerun_gate,
    )

    for spec in specs:
        run_id = spec.run_id
        lib = lib_of_run[run_id]
        run_cfg = cfgs[run_id]
        xs_path = verified[lib].cross_sections_path
        holder: dict[str, Any] = {}

        def _exec(folder: JobFolder, qspec: QueuedRunSpec, _attempt: int, *, _cfg: EigenvalueRunConfig = run_cfg, _xs: Path = xs_path, _holder: dict[str, Any] = holder) -> dict[str, Any]:
            if canceled():
                raise WorkerCancelSignal()
            if child_executor is not None:
                res, summary = child_executor(qspec.design_snapshot, jobs_root, qspec.run_id, _cfg, folder)
            else:
                _lib = lib_of_run[qspec.run_id]
                # Restart OpenMC automatic ID numbering so both libraries export identical
                # cell, surface, universe, lattice, material and mesh IDs (byte-comparable XML).
                import openmc

                openmc.reset_auto_ids()

                def _transform(materials_xml: Path, *, _library: str = _lib) -> None:
                    if not plans:
                        used_nuclides.update(_nuclides_in_materials_xml(materials_xml))
                        plans.update(plan_nuclide_reconciliation(used_nuclides, available))
                    reconciliation[_library] = apply_nuclide_mapping(materials_xml, plans[_library])

                res = run_openmc_eigenvalue(
                    qspec.design_snapshot,
                    jobs_root,
                    qspec.run_id,
                    _cfg,
                    manifest_path=manifest_path,
                    materials_dir=materials_dir,
                    cross_sections_override=_xs,
                    materials_xml_transform=_transform,
                    existing_job_folder=folder,
                    cancel_event=cancel_event,
                )
                if res.status != "completed":
                    raise RuntimeError(
                        f"Two-library child run {qspec.run_id!r} did not complete: status={res.status}, "
                        f"reason={res.failure_reason}"
                    )
                summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
            _holder["summary"] = summary
            return summary

        if canceled():
            status = "failed"
            failure = {"canceled": True, "reason": "canceled_by_user"}
            break
        record = q.run_next(_exec)
        if record is None or record.state == "cancelled" or canceled():
            status = "failed"
            failure = {"canceled": True, "reason": "canceled_by_user", "run_id": run_id}
            break
        if record.state != "completed" or "summary" not in holder:
            status = "failed"
            failure = {
                "canceled": False,
                "reason": f"child_run_failed: {record.failure_reason}",
                "run_id": run_id,
            }
            break
        job_dir = jobs_root / run_id
        summary = _record_child_provenance(job_dir, verified[lib].provenance())
        k, s = _extract_k_and_sigma(summary)
        v_raw = summary.get("verified")
        verified_flag = bool(v_raw["value"]) if isinstance(v_raw, dict) else bool(v_raw)
        children.append(
            LibraryKeff(
                library_id=lib,
                run_id=run_id,
                k_eff=_f64(k),
                sigma_k=_f64(s),
                accuracy_tier=str(summary["accuracy_tier"]),
                verified=verified_flag,
                provenance=verified[lib].provenance(),
            )
        )
        summaries.append(summary)
        fingerprints[lib] = _input_fingerprints(job_dir)
        mats_xml = job_dir / "openmc_xml" / "materials.xml"
        if child_executor is not None and mats_xml.is_file():
            if not plans:
                used_nuclides.update(_nuclides_in_materials_xml(mats_xml))
                plans.update(plan_nuclide_reconciliation(used_nuclides, available))
            reconciliation[lib] = apply_nuclide_mapping(mats_xml, plans[lib])

    payload = _base_payload(parent_job_id, base_run_config, cfg, verified, seed)
    payload["child_run_ids"] = [c.run_id for c in children]
    payload["execution_order"] = [r for r in q.execution_order if r in lib_of_run]
    payload["library_results"] = [c.to_dict() for c in children]
    payload["design_mutated"] = design_snapshot != design_before

    if status != "completed" or len(children) != 2:
        for rid in q.pending_run_ids():
            if rid in lib_of_run:
                q.cancel(rid)
        payload["status"] = "failed"
        payload["canceled"] = bool(failure and failure.get("canceled"))
        payload["reason"] = str(failure["reason"]) if failure else "incomplete_two_library_run"
        payload["stale_value_written"] = False
        if summaries:
            roll = aggregate_multi_run_accuracy_tier(summaries)
            payload["accuracy_tier"] = roll.accuracy_tier
            payload["child_accuracy_tiers"] = [c.to_dict() for c in roll.child_accuracy_tiers]
        path = _write(payload)
        return LibrarySensitivityResult(parent_job_id, payload, path)

    by_lib = {c.library_id: c for c in children}
    c8, c7 = by_lib[LIBRARY_ENDF_B_VIII_0], by_lib[LIBRARY_ENDF_B_VII_1]
    comparison = compare_library_keffs(
        c8.k_eff,
        c8.sigma_k,
        c7.k_eff,
        c7.sigma_k,
        significance_sigma=cfg.significance_sigma,
        worst_case_mode=cfg.worst_case_mode,
    )
    payload.update(comparison)
    payload["identical_inputs"] = _identical_inputs_report(fingerprints, cfgs, seed)
    payload["nuclide_reconciliation"] = _reconciliation_report(available, plans, reconciliation)
    roll = aggregate_multi_run_accuracy_tier(summaries)
    payload["accuracy_tier"] = roll.accuracy_tier
    payload["all_verified"] = roll.all_verified
    payload["accuracy_tier_reason"] = roll.reason
    payload["child_accuracy_tiers"] = [c.to_dict() for c in roll.child_accuracy_tiers]
    validate_library_sensitivity_result_schema(payload)
    path = _write(payload)
    return LibrarySensitivityResult(parent_job_id, payload, path)


def _base_payload(
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    cfg: LibrarySensitivityConfig,
    verified: dict[str, VerifiedLibrary],
    seed: int,
) -> dict[str, Any]:
    return {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "suite": "two_library_sensitivity",
        "preset": base_run_config.preset,
        "status": "completed",
        "canceled": False,
        "libraries": list(TWO_LIBRARIES),
        "library_provenance": {lib: verified[lib].provenance() for lib in TWO_LIBRARIES},
        "seed_policy": {
            "policy": SEED_POLICY,
            "seed": seed,
            "description": "Both library runs use the same OpenMC random seed, batches, inactive batches and particles.",
        },
        "run_settings": {
            "batches": int(base_run_config.batches),
            "inactive": int(base_run_config.inactive),
            "particles": int(base_run_config.particles),
            "seed": seed,
        },
        "significance_sigma": float(cfg.significance_sigma),
        "worst_case_mode": cfg.worst_case_mode,
        "targets_source": "live_openmc_runs_on_actual_core",
        "precomputed_tables_used": False,
    }


def _identical_inputs_report(
    fingerprints: dict[str, dict[str, Any]],
    cfgs: dict[str, EigenvalueRunConfig],
    seed: int,
) -> dict[str, Any]:
    f8 = fingerprints.get(LIBRARY_ENDF_B_VIII_0, {})
    f7 = fingerprints.get(LIBRARY_ENDF_B_VII_1, {})
    checks: dict[str, Any] = {}
    for key in ("geometry.xml", "settings.xml", "tallies.xml", "materials_xml_without_cross_sections", "input_design.json"):
        if key in f8 and key in f7:
            checks[key] = {"identical": f8[key] == f7[key], "sha256_endfb8": f8[key], "sha256_endfb7": f7[key]}
    cfg_list = list(cfgs.values())
    settings_equal = all(
        (c.batches, c.inactive, c.particles, c.seed, c.preset, c.tally_config, c.entropy_mesh_dimension)
        == (cfg_list[0].batches, cfg_list[0].inactive, cfg_list[0].particles, seed, cfg_list[0].preset,
            cfg_list[0].tally_config, cfg_list[0].entropy_mesh_dimension)
        for c in cfg_list
    )
    xml_checks = [v["identical"] for v in checks.values()]
    return {
        "per_file": checks,
        "run_config_identical_except_library": bool(settings_equal),
        "all_identical": bool(settings_equal and all(xml_checks)),
        "fingerprints": {lib: fingerprints[lib] for lib in fingerprints},
        "note": (
            "geometry.xml, settings.xml (including seed), tallies.xml, input_design.json and materials.xml "
            "excluding the <cross_sections> library path are compared byte-for-byte by SHA-256 after "
            "OpenMC automatic IDs are reset before each child build. materials.xml may differ in the "
            "cross_sections path, in S(alpha,beta) table names resolved per library, and where a "
            "library-specific nuclide mapping was required (see nuclide_reconciliation)."
        ),
    }


def _nuclides_in_materials_xml(materials_xml: Path) -> set[str]:
    root = ET.parse(materials_xml).getroot()
    return {e.attrib["name"] for e in root.iter("nuclide") if "name" in e.attrib}


def _reconciliation_report(
    available: dict[str, frozenset[str]],
    plans: dict[str, dict[str, str]],
    applied: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    common = available[LIBRARY_ENDF_B_VIII_0] & available[LIBRARY_ENDF_B_VII_1]
    mappings = {
        lib: [
            {"source_nuclide": s, "target_nuclide": d}
            for s, d in sorted(plans.get(lib, {}).items())
        ]
        for lib in TWO_LIBRARIES
    }
    same = plans.get(LIBRARY_ENDF_B_VIII_0, {}) == plans.get(LIBRARY_ENDF_B_VII_1, {})
    return {
        "policy": (
            "Nuclides present in both verified libraries are unchanged. A nuclide absent from exactly "
            "one library is mapped in both child materials.xml files to the isotope of the same element "
            "present in both libraries whose mass number is closest to the standard atomic weight; if the "
            "element has no isotope common to both libraries, it is mapped only in the library that lacks "
            "it to that element evaluation available there. Mapping conserves atoms and rescales the mass "
            "density so unmapped nuclide atom densities are unchanged."
        ),
        "neutron_nuclide_counts": {lib: len(available[lib]) for lib in TWO_LIBRARIES},
        "common_neutron_nuclide_count": len(common),
        "mappings": mappings,
        "same_mapping_on_both_libraries": bool(same),
        "applied": {lib: applied.get(lib, []) for lib in TWO_LIBRARIES},
        "applied_to_any_material": any(applied.get(lib) for lib in TWO_LIBRARIES),
    }
