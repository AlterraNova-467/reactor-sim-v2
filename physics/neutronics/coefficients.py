"""All six reactivity coefficients by exact paired OpenMC runs (Section 2.5, M3-T15).

Implements:
1. Fuel Doppler (fuel_doppler): T_fuel vs T_fuel + delta_T_fuel_K (default +300.0 K) -> (dk/k)/K
2. Moderator temperature (moderator_temperature): T_mod vs T_mod + delta_T_mod_K (default +50.0 K)
   updating both moderator temperature, physical density (CoolProp / M2 catalog correlation), and
   S(alpha,beta) thermal scattering interpolation -> (dk/k)/K
3. Coolant void (coolant_void): nominal vs +delta_void_fraction (default +10% void, scaling
   coolant density by 1 - void_fraction), plus optional 100% full-void worth (fill=None) ->
   (dk/k)/% void and dk/k
4. Reflector worth (reflector_worth): nominal reflector vs voided reflector -> dk/k
5. Control worth (control_worth): ARO vs ARI plus per-bank worth, honoring explicit
   InsertionDirection (top_entry and bottom_entry blades from M3-T03) -> dk/k
6. Shutdown margin (shutdown_margin): ARI with highest-worth single control element stuck out
   (N-1), honoring bottom_entry blades, reporting k_eff_ari_n_minus_1 and SDM = (1 - k) / k
   with exact 1-sigma uncertainty -> dk/k

Every multi-run bundle executes through the serial job queue (M3-T06), rolls up explicit
accuracy_tier and child_accuracy_tiers via M3-T14 (never silently upgrading to verification),
warns on statistically insignificant paired-run differences, and writes a schema-valid
coefficients_result.json.

Sign convention: delta_rho = rho(pert) - rho(ref) = (1/k_ref - 1/k_pert), with rho = (k - 1)/k.
A negative delta_rho means the perturbed state is less reactive than the reference state
(for example a negative fuel Doppler coefficient when k_pert < k_ref). dk_over_k =
(k_pert - k_ref) / k_ref follows the same sign.
"""

from __future__ import annotations

import copy
import json
import math
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal

import jsonschema
import numpy as np

from physics.geometry.control import (
    ControlElementPlacement,
    ControlSystem,
    ControlType,
    InsertionDirection,
    ReferenceControlState,
)
from physics.geometry.subparts import SubPartLibrary
from physics.materials.catalog import MATERIALS_DIR, load_all_materials
from physics.neutronics.accuracy_tier import (
    MultiRunAccuracyTier,
    aggregate_multi_run_accuracy_tier,
)
from physics.neutronics.library import DEFAULT_MANIFEST_PATH
from physics.neutronics.model_builder import (
    _extract_radial_stack,
    _extract_subparts_list,
    collect_referenced_material_ids,
)
from physics.neutronics.runner import (
    EigenvalueRunConfig,
    EigenvalueRunResult,
    run_openmc_eigenvalue,
)
from physics.neutronics.verification import PresetName
from physics.worker.events import utc_now_iso
from physics.worker.job_folder import JobFolder
from physics.worker.queue import QueuedRunSpec, SerialJobQueue

CoefficientName = Literal[
    "fuel_doppler",
    "moderator_temperature",
    "coolant_void",
    "reflector_worth",
    "control_worth",
    "shutdown_margin",
]

ALL_COEFFICIENTS: tuple[CoefficientName, ...] = (
    "fuel_doppler",
    "moderator_temperature",
    "coolant_void",
    "reflector_worth",
    "control_worth",
    "shutdown_margin",
)

DEFAULT_DELTA_T_FUEL_K: float = 300.0
DEFAULT_DELTA_T_MOD_K: float = 50.0
DEFAULT_DELTA_VOID_FRACTION: float = 0.10
DEFAULT_SIGNIFICANCE_SIGMA: float = 2.0

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "docs" / "schemas"
COEFFICIENTS_SCHEMA_PATH = SCHEMAS_DIR / "coefficients_result.schema.json"

PAIRED_FORMULA_TEXT = (
    "delta_k = k_pert - k_ref; sigma_delta_k = sqrt(sigma_pert^2 + sigma_ref^2); "
    "dk_over_k = (k_pert - k_ref) / k_ref; "
    "sigma_dk_over_k = sqrt((sigma_pert / k_ref)^2 + (k_pert * sigma_ref / k_ref^2)^2); "
    "delta_rho = (k_pert - k_ref) / (k_pert * k_ref) = 1/k_ref - 1/k_pert; "
    "sigma_delta_rho = sqrt((sigma_ref / k_ref^2)^2 + (sigma_pert / k_pert^2)^2)"
)

SHUTDOWN_MARGIN_FORMULA_TEXT = (
    "shutdown_margin_dk_over_k = (1 - k_eff_ari_n_minus_1) / k_eff_ari_n_minus_1; "
    "sigma_shutdown_margin_dk_over_k = sigma_k_eff_ari_n_minus_1 / (k_eff_ari_n_minus_1^2); "
    "positive values indicate subcriticality (k_eff < 1)"
)


@dataclass(frozen=True)
class ControlBankSpec:
    """User-defined control bank for control_worth and shutdown_margin paired runs."""

    bank_id: str
    control_system: ControlSystem
    aro_drum_angle_deg: float = 0.0
    ari_drum_angle_deg: float = 180.0

    def __post_init__(self) -> None:
        if not self.bank_id or not self.bank_id.strip():
            raise ValueError("bank_id must be a non-empty string")
        if self.control_system.control_type in (
            ControlType.INDIVIDUAL_RODS,
            ControlType.ROD_CLUSTER,
            ControlType.CRUCIFORM_BLADE,
            ControlType.COMBINATION,
        ) and self.control_system.insertion_direction is None:
            raise ValueError(
                f"Control bank {self.bank_id!r} ({self.control_system.control_type.value}) "
                "requires an explicit insertion_direction ('top_entry' or 'bottom_entry')."
            )

    @property
    def direction_label(self) -> Literal["top_entry", "bottom_entry", "rotating_drum"]:
        if self.control_system.control_type == ControlType.ROTATING_DRUM:
            return "rotating_drum"
        assert self.control_system.insertion_direction is not None
        return (
            "bottom_entry"
            if self.control_system.insertion_direction == InsertionDirection.BOTTOM_ENTRY
            else "top_entry"
        )


def set_control_system_insertion(
    bank: ControlBankSpec,
    insertion_fraction: float,
    *,
    stuck_placement_index: int | None = None,
    reference_state: ReferenceControlState | None = None,
) -> ControlSystem:
    """Return a ControlSystem copy at the requested insertion fraction, honoring InsertionDirection.

    When stuck_placement_index is set, that single placement is held at ARO (0.0 / aro_drum_angle_deg)
    while all other placements in the bank are set to insertion_fraction.
    """
    frac = float(insertion_fraction)
    if not (0.0 <= frac <= 1.0):
        raise ValueError(f"insertion_fraction must be in [0, 1], got {insertion_fraction!r}")

    sys_obj = bank.control_system
    if stuck_placement_index is not None and not (0 <= stuck_placement_index < len(sys_obj.placements)):
        raise IndexError(
            f"stuck_placement_index {stuck_placement_index} out of range for bank {bank.bank_id!r} "
            f"with {len(sys_obj.placements)} placements"
        )

    new_placements: list[ControlElementPlacement] = []
    for idx, p in enumerate(sys_obj.placements):
        elem_frac = 0.0 if (stuck_placement_index is not None and idx == stuck_placement_index) else frac
        if sys_obj.control_type == ControlType.ROTATING_DRUM:
            angle = (
                bank.aro_drum_angle_deg
                + elem_frac * (bank.ari_drum_angle_deg - bank.aro_drum_angle_deg)
            ) % 360.0
            new_placements.append(replace(p, insertion_fraction=elem_frac, drum_angle_deg=angle))
        else:
            new_placements.append(replace(p, insertion_fraction=elem_frac))

    ref_state = reference_state
    if ref_state is None:
        if frac == 0.0:
            ref_state = ReferenceControlState.ARO
        elif frac == 1.0 and stuck_placement_index is None:
            ref_state = ReferenceControlState.ARI
        else:
            ref_state = ReferenceControlState.USER_DEFINED_POSITION

    return replace(
        sys_obj,
        reference_state=ref_state,
        placements=tuple(new_placements),
    )


def default_checkbox_state_for_preset(preset: PresetName) -> dict[CoefficientName, bool]:
    """Return UI Coefficient Suite default checkbox flags for a run preset (Section 2.5).

    - High preset: all 6 coefficients run automatically (all True).
    - Quick / Standard / Custom presets: individually selectable checkboxes (all False by default).
    """
    enabled = preset == "high"
    return {name: enabled for name in ALL_COEFFICIENTS}


@dataclass(frozen=True)
class CoefficientSuiteConfig:
    """Selection flags and user-editable perturbation inputs for the 6 reactivity coefficients."""

    fuel_doppler: bool = False
    moderator_temperature: bool = False
    coolant_void: bool = False
    reflector_worth: bool = False
    control_worth: bool = False
    shutdown_margin: bool = False

    delta_T_fuel_K: float = DEFAULT_DELTA_T_FUEL_K
    delta_T_mod_K: float = DEFAULT_DELTA_T_MOD_K
    delta_void_fraction: float = DEFAULT_DELTA_VOID_FRACTION
    include_full_void: bool = False
    significance_sigma_threshold: float = DEFAULT_SIGNIFICANCE_SIGMA

    fuel_material_ids: tuple[str, ...] | None = None
    moderator_material_ids: tuple[str, ...] | None = None
    coolant_material_ids: tuple[str, ...] | None = None
    reflector_material_ids: tuple[str, ...] | None = None
    base_temperature_overrides_K: dict[str, float] | None = None
    base_pressure_overrides_MPa: dict[str, float] | None = None

    control_banks: tuple[ControlBankSpec, ...] = ()
    # Optional explicit (bank_id, placement_index) list to restrict N-1 candidates for large cores;
    # None evaluates every placement across all control_banks to find the true highest-worth stuck element.
    shutdown_margin_candidates: tuple[tuple[str, int], ...] | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(float(self.delta_T_fuel_K)) or float(self.delta_T_fuel_K) == 0.0:
            raise ValueError(f"delta_T_fuel_K must be finite and non-zero, got {self.delta_T_fuel_K!r}")
        if not math.isfinite(float(self.delta_T_mod_K)) or float(self.delta_T_mod_K) == 0.0:
            raise ValueError(f"delta_T_mod_K must be finite and non-zero, got {self.delta_T_mod_K!r}")
        if not (0.0 < float(self.delta_void_fraction) < 1.0):
            raise ValueError(
                f"delta_void_fraction must be in (0, 1), got {self.delta_void_fraction!r}"
            )
        if not math.isfinite(float(self.significance_sigma_threshold)) or float(self.significance_sigma_threshold) <= 0.0:
            raise ValueError(
                f"significance_sigma_threshold must be > 0, got {self.significance_sigma_threshold!r}"
            )

    @property
    def selected_coefficients(self) -> tuple[CoefficientName, ...]:
        out: list[CoefficientName] = []
        if self.fuel_doppler:
            out.append("fuel_doppler")
        if self.moderator_temperature:
            out.append("moderator_temperature")
        if self.coolant_void:
            out.append("coolant_void")
        if self.reflector_worth:
            out.append("reflector_worth")
        if self.control_worth:
            out.append("control_worth")
        if self.shutdown_margin:
            out.append("shutdown_margin")
        return tuple(out)

    @classmethod
    def for_preset(
        cls,
        preset: PresetName,
        *,
        selected: dict[str, bool] | None = None,
        **kwargs: Any,
    ) -> CoefficientSuiteConfig:
        """Build a CoefficientSuiteConfig honoring High-mode auto-run and Quick/Standard checkboxes."""
        flags = default_checkbox_state_for_preset(preset)
        if selected is not None:
            for key, val in selected.items():
                if key not in flags:
                    raise ValueError(
                        f"Unknown coefficient checkbox {key!r}; expected one of {list(ALL_COEFFICIENTS)}"
                    )
                flags[key] = bool(val)  # type: ignore[literal-required]
        for name in ALL_COEFFICIENTS:
            if name in kwargs:
                flags[name] = bool(kwargs.pop(name))
        return cls(**flags, **kwargs)


@dataclass(frozen=True)
class CoefficientWarning:
    code: str
    coefficient: str
    message: str
    z_score: float | None = None
    threshold_sigma: float | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "code": self.code,
            "coefficient": self.coefficient,
            "message": self.message,
        }
        if self.z_score is not None and math.isfinite(self.z_score):
            out["z_score"] = float(self.z_score)
        if self.threshold_sigma is not None and math.isfinite(self.threshold_sigma):
            out["threshold_sigma"] = float(self.threshold_sigma)
        return out


@dataclass(frozen=True)
class PairedCoefficientValue:
    """Exact float64 paired-run reactivity difference, per-unit coefficient, and 1-sigma uncertainty."""

    coefficient: str
    ref_run_id: str
    pert_run_id: str
    k_ref: float
    sigma_ref: float
    k_pert: float
    sigma_pert: float
    delta_k: float
    sigma_delta_k: float
    dk_over_k: float
    sigma_dk_over_k: float
    delta_rho: float
    sigma_delta_rho: float
    delta_rho_pcm: float
    sigma_delta_rho_pcm: float
    unit: str
    perturbation_description: str
    statistically_significant: bool
    significance_sigma_threshold: float
    z_score_delta_k: float | None
    z_score_delta_rho: float | None
    warnings: tuple[CoefficientWarning, ...]
    metadata: dict[str, Any]
    perturbation_magnitude: float | None = None
    perturbation_unit: str | None = None
    coefficient_dk_over_k_per_unit: float | None = None
    sigma_coefficient_dk_over_k_per_unit: float | None = None
    coefficient_delta_rho_per_unit: float | None = None
    sigma_coefficient_delta_rho_per_unit: float | None = None
    coefficient_pcm_per_unit: float | None = None
    sigma_coefficient_pcm_per_unit: float | None = None
    formula: str = PAIRED_FORMULA_TEXT

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "coefficient": self.coefficient,
            "ref_run_id": self.ref_run_id,
            "pert_run_id": self.pert_run_id,
            "k_ref": float(self.k_ref),
            "sigma_ref": float(self.sigma_ref),
            "k_pert": float(self.k_pert),
            "sigma_pert": float(self.sigma_pert),
            "delta_k": float(self.delta_k),
            "sigma_delta_k": float(self.sigma_delta_k),
            "dk_over_k": float(self.dk_over_k),
            "sigma_dk_over_k": float(self.sigma_dk_over_k),
            "delta_rho": float(self.delta_rho),
            "sigma_delta_rho": float(self.sigma_delta_rho),
            "delta_rho_pcm": float(self.delta_rho_pcm),
            "sigma_delta_rho_pcm": float(self.sigma_delta_rho_pcm),
            "unit": self.unit,
            "perturbation_description": self.perturbation_description,
            "statistically_significant": bool(self.statistically_significant),
            "significance_sigma_threshold": float(self.significance_sigma_threshold),
            "warnings": [w.to_dict() for w in self.warnings],
            "formula": self.formula,
            "metadata": dict(self.metadata),
        }
        if self.perturbation_magnitude is not None:
            out["perturbation_magnitude"] = float(self.perturbation_magnitude)
        if self.perturbation_unit is not None:
            out["perturbation_unit"] = self.perturbation_unit
        if self.coefficient_dk_over_k_per_unit is not None:
            out["coefficient_dk_over_k_per_unit"] = float(self.coefficient_dk_over_k_per_unit)
            out["sigma_coefficient_dk_over_k_per_unit"] = float(
                self.sigma_coefficient_dk_over_k_per_unit or 0.0
            )
        if self.coefficient_delta_rho_per_unit is not None:
            out["coefficient_delta_rho_per_unit"] = float(self.coefficient_delta_rho_per_unit)
            out["sigma_coefficient_delta_rho_per_unit"] = float(
                self.sigma_coefficient_delta_rho_per_unit or 0.0
            )
        if self.coefficient_pcm_per_unit is not None:
            out["coefficient_pcm_per_unit"] = float(self.coefficient_pcm_per_unit)
            out["sigma_coefficient_pcm_per_unit"] = float(
                self.sigma_coefficient_pcm_per_unit or 0.0
            )
        if self.z_score_delta_k is not None and math.isfinite(self.z_score_delta_k):
            out["z_score_delta_k"] = float(self.z_score_delta_k)
        if self.z_score_delta_rho is not None and math.isfinite(self.z_score_delta_rho):
            out["z_score_delta_rho"] = float(self.z_score_delta_rho)
        return out


def compute_paired_reactivity(
    *,
    coefficient: str,
    ref_run_id: str,
    pert_run_id: str,
    k_ref: float,
    sigma_ref: float,
    k_pert: float,
    sigma_pert: float,
    unit: str,
    perturbation_description: str,
    perturbation_magnitude: float | None = None,
    perturbation_unit: str | None = None,
    significance_sigma_threshold: float = DEFAULT_SIGNIFICANCE_SIGMA,
    metadata: dict[str, Any] | None = None,
) -> PairedCoefficientValue:
    """Compute exact float64 paired-run reactivity difference and 1-sigma propagated uncertainty."""
    kr = np.float64(k_ref)
    sr = np.float64(sigma_ref)
    kp = np.float64(k_pert)
    sp = np.float64(sigma_pert)

    if not (np.isfinite(kr) and kr > 0.0):
        raise ValueError(f"k_ref must be finite and > 0, got {k_ref!r}")
    if not (np.isfinite(kp) and kp > 0.0):
        raise ValueError(f"k_pert must be finite and > 0, got {k_pert!r}")
    if not (np.isfinite(sr) and sr >= 0.0):
        raise ValueError(f"sigma_ref must be finite and >= 0, got {sigma_ref!r}")
    if not (np.isfinite(sp) and sp >= 0.0):
        raise ValueError(f"sigma_pert must be finite and >= 0, got {sigma_pert!r}")

    delta_k = kp - kr
    sigma_delta_k = np.hypot(sp, sr)

    dk_over_k = delta_k / kr
    sigma_dk_over_k = np.hypot(sp / kr, (kp * sr) / (kr * kr))

    delta_rho = (kp - kr) / (kp * kr)
    sigma_delta_rho = np.hypot(sr / (kr * kr), sp / (kp * kp))

    delta_rho_pcm = delta_rho * np.float64(1.0e5)
    sigma_delta_rho_pcm = sigma_delta_rho * np.float64(1.0e5)

    coeff_dk_k: float | None = None
    sigma_coeff_dk_k: float | None = None
    coeff_drho: float | None = None
    sigma_coeff_drho: float | None = None
    coeff_pcm: float | None = None
    sigma_coeff_pcm: float | None = None

    if perturbation_magnitude is not None:
        mag = np.float64(perturbation_magnitude)
        if not np.isfinite(mag) or mag == 0.0:
            raise ValueError(f"perturbation_magnitude must be finite and non-zero, got {perturbation_magnitude!r}")
        abs_mag = abs(mag)
        coeff_dk_k = float(dk_over_k / mag)
        sigma_coeff_dk_k = float(sigma_dk_over_k / abs_mag)
        coeff_drho = float(delta_rho / mag)
        sigma_coeff_drho = float(sigma_delta_rho / abs_mag)
        coeff_pcm = float(delta_rho_pcm / mag)
        sigma_coeff_pcm = float(sigma_delta_rho_pcm / abs_mag)

    thresh = float(significance_sigma_threshold)
    z_dk: float | None = float(abs(delta_k) / sigma_delta_k) if sigma_delta_k > 0.0 else None
    z_drho: float | None = float(abs(delta_rho) / sigma_delta_rho) if sigma_delta_rho > 0.0 else None

    if z_dk is not None and z_drho is not None:
        significant = (z_dk >= thresh) and (z_drho >= thresh)
    else:
        significant = bool(delta_k != 0.0)

    warnings: list[CoefficientWarning] = []
    if not significant:
        z_rep = min(z for z in (z_dk, z_drho) if z is not None) if (z_dk is not None or z_drho is not None) else 0.0
        warnings.append(
            CoefficientWarning(
                code="NOT_STATISTICALLY_SIGNIFICANT",
                coefficient=coefficient,
                message=(
                    f"Paired-run difference for {coefficient} is not statistically significant at "
                    f"{thresh:.1f}-sigma: |delta_k|={abs(float(delta_k)):.6e}, "
                    f"sigma_delta_k={float(sigma_delta_k):.6e}, z={z_rep:.3f} < {thresh:.1f}. "
                    "Increase particle count or active batches for a resolved coefficient."
                ),
                z_score=z_rep,
                threshold_sigma=thresh,
            )
        )

    return PairedCoefficientValue(
        coefficient=coefficient,
        ref_run_id=ref_run_id,
        pert_run_id=pert_run_id,
        k_ref=float(kr),
        sigma_ref=float(sr),
        k_pert=float(kp),
        sigma_pert=float(sp),
        delta_k=float(delta_k),
        sigma_delta_k=float(sigma_delta_k),
        dk_over_k=float(dk_over_k),
        sigma_dk_over_k=float(sigma_dk_over_k),
        delta_rho=float(delta_rho),
        sigma_delta_rho=float(sigma_delta_rho),
        delta_rho_pcm=float(delta_rho_pcm),
        sigma_delta_rho_pcm=float(sigma_delta_rho_pcm),
        unit=unit,
        perturbation_description=perturbation_description,
        statistically_significant=significant,
        significance_sigma_threshold=thresh,
        z_score_delta_k=z_dk,
        z_score_delta_rho=z_drho,
        warnings=tuple(warnings),
        metadata=dict(metadata or {}),
        perturbation_magnitude=float(perturbation_magnitude) if perturbation_magnitude is not None else None,
        perturbation_unit=perturbation_unit,
        coefficient_dk_over_k_per_unit=coeff_dk_k,
        sigma_coefficient_dk_over_k_per_unit=sigma_coeff_dk_k,
        coefficient_delta_rho_per_unit=coeff_drho,
        sigma_coefficient_delta_rho_per_unit=sigma_coeff_drho,
        coefficient_pcm_per_unit=coeff_pcm,
        sigma_coefficient_pcm_per_unit=sigma_coeff_pcm,
    )


def compute_shutdown_margin_metrics(
    *,
    ari_run_id: str,
    n_minus_1_run_id: str,
    k_eff_ari: float,
    sigma_k_eff_ari: float,
    k_eff_ari_n_minus_1: float,
    sigma_k_eff_ari_n_minus_1: float,
    stuck_bank_id: str,
    stuck_element_index: int,
    stuck_element_insertion_direction: Literal["top_entry", "bottom_entry", "rotating_drum"],
    candidate_evaluations: list[dict[str, Any]],
    significance_sigma_threshold: float = DEFAULT_SIGNIFICANCE_SIGMA,
) -> dict[str, Any]:
    """Compute N-1 shutdown margin reactivity SDM = (1 - k) / k and 1-sigma uncertainty."""
    kn = np.float64(k_eff_ari_n_minus_1)
    sn = np.float64(sigma_k_eff_ari_n_minus_1)
    if not (np.isfinite(kn) and kn > 0.0):
        raise ValueError(f"k_eff_ari_n_minus_1 must be finite and > 0, got {k_eff_ari_n_minus_1!r}")
    if not (np.isfinite(sn) and sn >= 0.0):
        raise ValueError(f"sigma_k_eff_ari_n_minus_1 must be finite and >= 0, got {sigma_k_eff_ari_n_minus_1!r}")

    sdm = (np.float64(1.0) - kn) / kn
    sigma_sdm = sn / (kn * kn)
    sdm_pcm = sdm * np.float64(1.0e5)
    sigma_sdm_pcm = sigma_sdm * np.float64(1.0e5)
    dk_crit = np.float64(1.0) - kn
    sigma_dk_crit = sn

    subcritical = bool(kn < 1.0)
    thresh = float(significance_sigma_threshold)
    z_sub: float | None = float(abs(dk_crit) / sigma_dk_crit) if sigma_dk_crit > 0.0 else None
    significant = (z_sub >= thresh) if z_sub is not None else bool(dk_crit != 0.0)

    warnings: list[CoefficientWarning] = []
    if not subcritical:
        warnings.append(
            CoefficientWarning(
                code="SHUTDOWN_MARGIN_NON_SUBCRITICAL",
                coefficient="shutdown_margin",
                message=(
                    f"N-1 stuck-element state ({stuck_bank_id}[{stuck_element_index}], "
                    f"{stuck_element_insertion_direction}) is not subcritical: "
                    f"k_eff={float(kn):.6f} +/- {float(sn):.6f} >= 1.0."
                ),
            )
        )
    if not significant:
        z_rep = z_sub if z_sub is not None else 0.0
        warnings.append(
            CoefficientWarning(
                code="NOT_STATISTICALLY_SIGNIFICANT",
                coefficient="shutdown_margin",
                message=(
                    f"N-1 subcriticality margin |1 - k|={abs(float(dk_crit)):.6e} is not statistically "
                    f"significant at {thresh:.1f}-sigma (sigma={float(sigma_dk_crit):.6e}, z={z_rep:.3f})."
                ),
                z_score=z_rep,
                threshold_sigma=thresh,
            )
        )

    stuck_worth = compute_paired_reactivity(
        coefficient="shutdown_margin_stuck_worth",
        ref_run_id=ari_run_id,
        pert_run_id=n_minus_1_run_id,
        k_ref=k_eff_ari,
        sigma_ref=sigma_k_eff_ari,
        k_pert=k_eff_ari_n_minus_1,
        sigma_pert=sigma_k_eff_ari_n_minus_1,
        unit="dk/k",
        perturbation_description=(
            f"ARI vs ARI with highest-worth element stuck out "
            f"({stuck_bank_id}[{stuck_element_index}], {stuck_element_insertion_direction})"
        ),
        significance_sigma_threshold=thresh,
        metadata={
            "stuck_bank_id": stuck_bank_id,
            "stuck_element_index": int(stuck_element_index),
            "insertion_direction": stuck_element_insertion_direction,
        },
    )

    out: dict[str, Any] = {
        "ari_run_id": ari_run_id,
        "n_minus_1_run_id": n_minus_1_run_id,
        "k_eff_ari": float(k_eff_ari),
        "sigma_k_eff_ari": float(sigma_k_eff_ari),
        "k_eff_ari_n_minus_1": float(kn),
        "sigma_k_eff_ari_n_minus_1": float(sn),
        "stuck_bank_id": stuck_bank_id,
        "stuck_element_index": int(stuck_element_index),
        "stuck_element_insertion_direction": stuck_element_insertion_direction,
        "shutdown_margin_dk_over_k": float(sdm),
        "sigma_shutdown_margin_dk_over_k": float(sigma_sdm),
        "shutdown_margin_pcm": float(sdm_pcm),
        "sigma_shutdown_margin_pcm": float(sigma_sdm_pcm),
        "delta_k_from_critical": float(dk_crit),
        "sigma_delta_k_from_critical": float(sigma_dk_crit),
        "subcritical": subcritical,
        "statistically_significant": significant,
        "significance_sigma_threshold": thresh,
        "stuck_rod_worth_vs_ari": stuck_worth.to_dict(),
        "candidate_evaluations": candidate_evaluations,
        "formula": SHUTDOWN_MARGIN_FORMULA_TEXT,
        "warnings": [w.to_dict() for w in warnings],
    }
    if z_sub is not None and math.isfinite(z_sub):
        out["z_score_subcriticality"] = float(z_sub)
    return out


def _detect_material_roles(
    design_snapshot: dict[str, Any],
    catalog: dict[str, dict[str, Any]],
) -> dict[str, tuple[str, ...]]:
    """Identify fuel, moderator, coolant, and reflector material IDs referenced by the design."""
    subparts = SubPartLibrary.from_design_dict(
        {"hierarchy": {"sub_parts": _extract_subparts_list(design_snapshot)}}
    )
    radial_stack = _extract_radial_stack(design_snapshot)
    referenced = sorted(
        collect_referenced_material_ids(subparts, dict(design_snapshot["archetype_config"]), radial_stack)
    )

    fuels: list[str] = []
    moderators: list[str] = []
    coolants: list[str] = []
    reflectors: list[str] = []

    for mid in referenced:
        rec = catalog.get(mid, {})
        cat = str(rec.get("category", "")).lower()
        if cat == "fuel" or mid.startswith("fuel."):
            fuels.append(mid)
        if cat == "moderator" or mid.startswith("moderator."):
            moderators.append(mid)
        if cat == "coolant" or mid.startswith("coolant."):
            coolants.append(mid)
        if cat == "reflector" or mid.startswith("reflector."):
            reflectors.append(mid)

    # In LWR designs where water serves as both coolant and moderator, use coolant H2O/D2O as moderator.
    if not moderators:
        moderators = [m for m in coolants if any(tok in m for tok in ("h2o", "d2o"))] or list(coolants)

    return {
        "fuel": tuple(fuels),
        "moderator": tuple(moderators),
        "coolant": tuple(coolants),
        "reflector": tuple(reflectors),
    }


def _nominal_temp_K(
    material_id: str,
    catalog: dict[str, dict[str, Any]],
    base_overrides: dict[str, float] | None,
) -> float:
    if base_overrides and material_id in base_overrides:
        return float(base_overrides[material_id])
    return float(catalog[material_id]["nominal_temp_K"]["value"])


def _void_radial_reflector_layers(design_snapshot: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Deep-copy design_snapshot and void reflector layers at the canonical radial location."""
    from physics.geometry.radial.resolve import mutable_radial_layer_lists

    cloned = copy.deepcopy(design_snapshot)
    voided_layer_ids: list[str] = []
    seen: set[str] = set()
    for layers in mutable_radial_layer_lists(cloned):
        for layer in layers:
            if not isinstance(layer, dict):
                continue
            if layer.get("role") == "reflector" and layer.get("material_id") is not None:
                layer["material_id"] = None
                layer_id = str(layer.get("layer_id", ""))
                if layer_id not in seen:
                    seen.add(layer_id)
                    voided_layer_ids.append(layer_id)
    return cloned, voided_layer_ids


def _extract_k_and_sigma(result_summary: dict[str, Any]) -> tuple[float, float]:
    keff = result_summary.get("keff")
    if not isinstance(keff, dict) or "mean" not in keff or "std_dev" not in keff:
        raise ValueError("Child run result_summary.json is missing required keff.mean / keff.std_dev")
    return float(keff["mean"]), float(keff["std_dev"])


def _extract_material_provenance(job_dir: Path, material_ids: tuple[str, ...]) -> dict[str, Any]:
    """Read authoritative executed material temperature, density, and S(alpha,beta) from openmc_xml/materials.xml."""
    xml_path = job_dir / "openmc_xml" / "materials.xml"
    if xml_path.exists():
        root = ET.parse(xml_path).getroot()
        target = set(material_ids)
        out: dict[str, Any] = {}
        for mat_el in root.findall("material"):
            name = mat_el.attrib.get("name", "")
            if name not in target:
                continue
            entry: dict[str, Any] = {}
            if "temperature" in mat_el.attrib:
                entry["temperature_K"] = float(mat_el.attrib["temperature"])
            dens_el = mat_el.find("density")
            if dens_el is not None and "value" in dens_el.attrib:
                entry["density_g_cm3"] = float(dens_el.attrib["value"])
            entry["sab_tables"] = [
                s.attrib["name"] for s in mat_el.findall("sab") if "name" in s.attrib
            ]
            out[name] = entry
        if out:
            return out

    prov_path = job_dir / "provenance.json"
    if not prov_path.exists():
        return {}
    prov = json.loads(prov_path.read_text(encoding="utf-8"))
    mat_map = prov.get("material_densities_g_cm3", {})
    if not isinstance(mat_map, dict):
        return {}
    return {mid: mat_map[mid] for mid in material_ids if mid in mat_map}


def validate_coefficients_result_schema(payload: dict[str, Any]) -> None:
    """Validate a coefficients_result payload against docs/schemas/coefficients_result.schema.json."""
    schema = json.loads(COEFFICIENTS_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
    errors = sorted(validator.iter_errors(payload), key=lambda e: list(e.path))
    if errors:
        msgs = [f"{'/'.join(str(p) for p in e.path) or '<root>'}: {e.message}" for e in errors]
        raise ValueError(f"coefficients_result.json failed schema validation: {msgs}")


ChildRunExecutor = Callable[
    [dict[str, Any], Path, str, EigenvalueRunConfig, JobFolder],
    tuple[EigenvalueRunResult, dict[str, Any]],
]


def _default_child_run_executor(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    run_id: str,
    config: EigenvalueRunConfig,
    job_folder: JobFolder,
    *,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
) -> tuple[EigenvalueRunResult, dict[str, Any]]:
    res = run_openmc_eigenvalue(
        design_snapshot,
        jobs_root,
        run_id,
        config,
        manifest_path=manifest_path,
        materials_dir=materials_dir,
        existing_job_folder=job_folder,
    )
    if res.status != "completed":
        raise RuntimeError(f"Child run {run_id!r} did not complete: status={res.status}, reason={res.failure_reason}")
    summary = json.loads((res.job_dir / "result_summary.json").read_text(encoding="utf-8"))
    return res, summary


@dataclass(frozen=True)
class CoefficientSuiteResult:
    parent_job_id: str
    parent_dir: Path
    result_path: Path
    payload: dict[str, Any]
    accuracy_tier_rollup: MultiRunAccuracyTier
    child_run_ids: tuple[str, ...]
    execution_order: tuple[str, ...]


def run_reactivity_coefficients_suite(
    design_snapshot: dict[str, Any],
    jobs_root: Path,
    parent_job_id: str,
    base_run_config: EigenvalueRunConfig,
    suite_config: CoefficientSuiteConfig,
    *,
    queue: SerialJobQueue | None = None,
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    materials_dir: Path = MATERIALS_DIR,
    child_executor: ChildRunExecutor | None = None,
    skip_prerun_gate: bool = False,
) -> CoefficientSuiteResult:
    """Execute selected reactivity coefficients by exact paired OpenMC runs via SerialJobQueue."""
    selected = suite_config.selected_coefficients
    if not selected:
        raise ValueError("CoefficientSuiteConfig has no coefficients selected.")

    jobs_root = Path(jobs_root)
    catalog = load_all_materials(materials_dir)
    roles = _detect_material_roles(design_snapshot, catalog)

    fuel_ids = suite_config.fuel_material_ids if suite_config.fuel_material_ids is not None else roles["fuel"]
    mod_ids = (
        suite_config.moderator_material_ids
        if suite_config.moderator_material_ids is not None
        else roles["moderator"]
    )
    cool_ids = suite_config.coolant_material_ids if suite_config.coolant_material_ids is not None else roles["coolant"]
    refl_ids = suite_config.reflector_material_ids if suite_config.reflector_material_ids is not None else roles["reflector"]

    base_t = dict(suite_config.base_temperature_overrides_K or base_run_config.temperature_overrides_K or {})
    base_p = dict(suite_config.base_pressure_overrides_MPa or base_run_config.pressure_overrides_MPa or {})

    # Validate required inputs before enqueuing any child run
    if "fuel_doppler" in selected and not fuel_ids:
        raise ValueError("fuel_doppler selected but no fuel material IDs were found or specified.")
    if "moderator_temperature" in selected and not mod_ids:
        raise ValueError("moderator_temperature selected but no moderator material IDs were found or specified.")
    if "coolant_void" in selected and not cool_ids:
        raise ValueError("coolant_void selected but no coolant material IDs were found or specified.")
    if "reflector_worth" in selected:
        _, radial_refl_layers = _void_radial_reflector_layers(design_snapshot)
        if not refl_ids and not radial_refl_layers:
            raise ValueError(
                "reflector_worth selected but no reflector materials or radial_stack reflector layers were found."
            )
    if ("control_worth" in selected or "shutdown_margin" in selected) and not suite_config.control_banks:
        raise ValueError(
            "control_worth or shutdown_margin selected but suite_config.control_banks is empty."
        )

    # Plan child runs deterministically, reusing shared nominal / ARO / ARI states
    planned_configs: dict[str, tuple[dict[str, Any], EigenvalueRunConfig, str]] = {}
    planned_order: list[str] = []

    def _plan(key: str, snap: dict[str, Any], cfg: EigenvalueRunConfig, label: str) -> str:
        run_id = f"{parent_job_id}__{key}"
        if run_id not in planned_configs:
            planned_configs[run_id] = (snap, cfg, label)
            planned_order.append(run_id)
        return run_id

    def _base_cfg(
        *,
        temp_overrides: dict[str, float] | None = None,
        pressure_overrides: dict[str, float] | None = None,
        density_scale_overrides: dict[str, float] | None = None,
        void_material_ids: tuple[str, ...] | None = None,
        void_radial_layer_ids: tuple[str, ...] | None = None,
        control_systems: tuple[ControlSystem, ...] | None = None,
    ) -> EigenvalueRunConfig:
        t_map = dict(base_t)
        if temp_overrides:
            t_map.update(temp_overrides)
        p_map = dict(base_p)
        if pressure_overrides:
            p_map.update(pressure_overrides)
        return replace(
            base_run_config,
            temperature_overrides_K=t_map or None,
            pressure_overrides_MPa=p_map or None,
            density_scale_overrides=density_scale_overrides,
            void_material_ids=void_material_ids,
            void_radial_layer_ids=void_radial_layer_ids,
            control_systems=control_systems,
        )

    need_nominal = any(
        c in selected for c in ("fuel_doppler", "moderator_temperature", "coolant_void", "reflector_worth")
    )
    nominal_run_id: str | None = None
    if need_nominal:
        nominal_run_id = _plan("nominal", design_snapshot, _base_cfg(), "nominal reference")

    doppler_pert_id: str | None = None
    doppler_t_ref: dict[str, float] = {}
    doppler_t_pert: dict[str, float] = {}
    if "fuel_doppler" in selected:
        for mid in fuel_ids:
            t0 = _nominal_temp_K(mid, catalog, base_t)
            doppler_t_ref[mid] = t0
            doppler_t_pert[mid] = t0 + float(suite_config.delta_T_fuel_K)
        doppler_pert_id = _plan(
            "fuel_doppler_pert",
            design_snapshot,
            _base_cfg(temp_overrides=doppler_t_pert),
            f"fuel Doppler +{suite_config.delta_T_fuel_K:g} K",
        )

    mod_pert_id: str | None = None
    mod_t_ref: dict[str, float] = {}
    mod_t_pert: dict[str, float] = {}
    if "moderator_temperature" in selected:
        for mid in mod_ids:
            t0 = _nominal_temp_K(mid, catalog, base_t)
            mod_t_ref[mid] = t0
            mod_t_pert[mid] = t0 + float(suite_config.delta_T_mod_K)
        mod_pert_id = _plan(
            "moderator_temp_pert",
            design_snapshot,
            _base_cfg(temp_overrides=mod_t_pert),
            f"moderator temperature +{suite_config.delta_T_mod_K:g} K",
        )

    void_partial_id: str | None = None
    void_full_id: str | None = None
    if "coolant_void" in selected:
        scale = 1.0 - float(suite_config.delta_void_fraction)
        void_partial_id = _plan(
            "coolant_void_partial",
            design_snapshot,
            _base_cfg(density_scale_overrides={mid: scale for mid in cool_ids}),
            f"coolant void +{suite_config.delta_void_fraction * 100.0:g}%",
        )
        if suite_config.include_full_void:
            void_full_id = _plan(
                "coolant_void_full",
                design_snapshot,
                _base_cfg(void_material_ids=tuple(cool_ids)),
                "coolant 100% full void",
            )

    refl_pert_id: str | None = None
    refl_voided_layers: list[str] = []
    if "reflector_worth" in selected:
        _, refl_voided_layers = _void_radial_reflector_layers(design_snapshot)
        refl_pert_id = _plan(
            "reflector_void",
            design_snapshot,
            _base_cfg(
                void_material_ids=tuple(refl_ids) if refl_ids else None,
                void_radial_layer_ids=tuple(refl_voided_layers) if refl_voided_layers else None,
            ),
            "reflector voided",
        )

    aro_run_id: str | None = None
    ari_run_id: str | None = None
    per_bank_run_ids: list[tuple[ControlBankSpec, str]] = []
    if "control_worth" in selected or "shutdown_margin" in selected:
        ari_systems = tuple(set_control_system_insertion(b, 1.0) for b in suite_config.control_banks)
        ari_run_id = _plan(
            "control_ari",
            design_snapshot,
            _base_cfg(control_systems=ari_systems),
            "control ARI (all rods in)",
        )
    if "control_worth" in selected:
        aro_systems = tuple(set_control_system_insertion(b, 0.0) for b in suite_config.control_banks)
        aro_run_id = _plan(
            "control_aro",
            design_snapshot,
            _base_cfg(control_systems=aro_systems),
            "control ARO (all rods out)",
        )
        for idx, bank in enumerate(suite_config.control_banks):
            bank_systems = tuple(
                set_control_system_insertion(b, 1.0 if i == idx else 0.0)
                for i, b in enumerate(suite_config.control_banks)
            )
            bid_run = _plan(
                f"control_bank_{idx}",
                design_snapshot,
                _base_cfg(control_systems=bank_systems),
                f"control bank {bank.bank_id} inserted",
            )
            per_bank_run_ids.append((bank, bid_run))

    n_minus_1_candidates: list[tuple[ControlBankSpec, int, str]] = []
    if "shutdown_margin" in selected:
        banks_by_id = {b.bank_id: b for b in suite_config.control_banks}
        if suite_config.shutdown_margin_candidates is not None:
            cand_pairs = list(suite_config.shutdown_margin_candidates)
        else:
            cand_pairs = [
                (b.bank_id, elem_idx)
                for b in suite_config.control_banks
                for elem_idx in range(len(b.control_system.placements))
            ]
        if not cand_pairs:
            raise ValueError("shutdown_margin selected but no control element placements exist.")
        for cand_idx, (bank_id, elem_idx) in enumerate(cand_pairs):
            if bank_id not in banks_by_id:
                raise KeyError(f"shutdown_margin candidate references unknown bank_id {bank_id!r}")
            bank = banks_by_id[bank_id]
            nm1_systems = tuple(
                set_control_system_insertion(
                    b,
                    1.0,
                    stuck_placement_index=elem_idx if b.bank_id == bank_id else None,
                )
                for b in suite_config.control_banks
            )
            nm1_run_id = _plan(
                f"shutdown_n_minus_1_{cand_idx}",
                design_snapshot,
                _base_cfg(control_systems=nm1_systems),
                f"shutdown N-1 stuck {bank_id}[{elem_idx}]",
            )
            n_minus_1_candidates.append((bank, elem_idx, nm1_run_id))

    # Enqueue all child runs through SerialJobQueue (M3-T06)
    active_queue = queue if queue is not None else SerialJobQueue(jobs_root)
    child_specs = [
        QueuedRunSpec(
            run_id=rid,
            design_snapshot=planned_configs[rid][0],
            settings={"label": planned_configs[rid][2], "preset": base_run_config.preset},
            parent_job_id=parent_job_id,
            label=planned_configs[rid][2],
            library_name=base_run_config.library_name,
        )
        for rid in planned_order
    ]
    active_queue.enqueue_multi_run(
        parent_job_id,
        "paired_run",
        child_specs,
        metadata={
            "suite": "reactivity_coefficients",
            "selected_coefficients": list(selected),
            "preset": base_run_config.preset,
        },
        skip_prerun_gate=skip_prerun_gate,
    )

    child_summaries: dict[str, dict[str, Any]] = {}
    child_dirs: dict[str, Path] = {}

    def _queue_executor(folder: JobFolder, spec: QueuedRunSpec, _attempt: int) -> dict[str, Any]:
        snap, cfg, _label = planned_configs[spec.run_id]
        if child_executor is not None:
            _res, summary = child_executor(snap, jobs_root, spec.run_id, cfg, folder)
        else:
            _res, summary = _default_child_run_executor(
                snap,
                jobs_root,
                spec.run_id,
                cfg,
                folder,
                manifest_path=manifest_path,
                materials_dir=materials_dir,
            )
        child_summaries[spec.run_id] = summary
        child_dirs[spec.run_id] = folder.root
        return summary

    records = active_queue.run_all(_queue_executor)
    failed = [r for r in records if r.state != "completed"]
    if failed:
        raise RuntimeError(
            "Reactivity coefficients suite aborted because child run(s) failed: "
            + ", ".join(f"{r.spec.run_id} ({r.failure_reason})" for r in failed)
        )

    # Assemble all requested coefficient results
    coeffs_payload: dict[str, Any] = {}
    all_warnings: list[dict[str, Any]] = []
    thresh = float(suite_config.significance_sigma_threshold)

    if "fuel_doppler" in selected:
        assert nominal_run_id is not None and doppler_pert_id is not None
        k_ref, s_ref = _extract_k_and_sigma(child_summaries[nominal_run_id])
        k_pert, s_pert = _extract_k_and_sigma(child_summaries[doppler_pert_id])
        val = compute_paired_reactivity(
            coefficient="fuel_doppler",
            ref_run_id=nominal_run_id,
            pert_run_id=doppler_pert_id,
            k_ref=k_ref,
            sigma_ref=s_ref,
            k_pert=k_pert,
            sigma_pert=s_pert,
            unit="(dk/k)/K",
            perturbation_description=(
                f"Fuel temperature perturbed by +{suite_config.delta_T_fuel_K:g} K "
                f"on materials {list(fuel_ids)}"
            ),
            perturbation_magnitude=float(suite_config.delta_T_fuel_K),
            perturbation_unit="K",
            significance_sigma_threshold=thresh,
            metadata={
                "fuel_material_ids": list(fuel_ids),
                "temperature_ref_K": doppler_t_ref,
                "temperature_pert_K": doppler_t_pert,
                "delta_T_fuel_K": float(suite_config.delta_T_fuel_K),
            },
        )
        coeffs_payload["fuel_doppler"] = val.to_dict()
        all_warnings.extend(w.to_dict() for w in val.warnings)

    if "moderator_temperature" in selected:
        assert nominal_run_id is not None and mod_pert_id is not None
        k_ref, s_ref = _extract_k_and_sigma(child_summaries[nominal_run_id])
        k_pert, s_pert = _extract_k_and_sigma(child_summaries[mod_pert_id])
        prov_ref = _extract_material_provenance(child_dirs[nominal_run_id], mod_ids)
        prov_pert = _extract_material_provenance(child_dirs[mod_pert_id], mod_ids)
        val = compute_paired_reactivity(
            coefficient="moderator_temperature",
            ref_run_id=nominal_run_id,
            pert_run_id=mod_pert_id,
            k_ref=k_ref,
            sigma_ref=s_ref,
            k_pert=k_pert,
            sigma_pert=s_pert,
            unit="(dk/k)/K",
            perturbation_description=(
                f"Moderator temperature perturbed by +{suite_config.delta_T_mod_K:g} K "
                f"with physical density (CoolProp/M2) and S(alpha,beta) updated on {list(mod_ids)}"
            ),
            perturbation_magnitude=float(suite_config.delta_T_mod_K),
            perturbation_unit="K",
            significance_sigma_threshold=thresh,
            metadata={
                "moderator_material_ids": list(mod_ids),
                "temperature_ref_K": mod_t_ref,
                "temperature_pert_K": mod_t_pert,
                "delta_T_mod_K": float(suite_config.delta_T_mod_K),
                "material_state_ref": prov_ref,
                "material_state_pert": prov_pert,
            },
        )
        coeffs_payload["moderator_temperature"] = val.to_dict()
        all_warnings.extend(w.to_dict() for w in val.warnings)

    if "coolant_void" in selected:
        assert nominal_run_id is not None and void_partial_id is not None
        k_ref, s_ref = _extract_k_and_sigma(child_summaries[nominal_run_id])
        k_part, s_part = _extract_k_and_sigma(child_summaries[void_partial_id])
        void_pct = float(suite_config.delta_void_fraction) * 100.0
        partial_val = compute_paired_reactivity(
            coefficient="coolant_void",
            ref_run_id=nominal_run_id,
            pert_run_id=void_partial_id,
            k_ref=k_ref,
            sigma_ref=s_ref,
            k_pert=k_part,
            sigma_pert=s_part,
            unit="(dk/k)/% void",
            perturbation_description=(
                f"Coolant density scaled by {1.0 - float(suite_config.delta_void_fraction):.4f} "
                f"(+{void_pct:g}% void) on {list(cool_ids)}"
            ),
            perturbation_magnitude=void_pct,
            perturbation_unit="% void",
            significance_sigma_threshold=thresh,
            metadata={
                "coolant_material_ids": list(cool_ids),
                "delta_void_fraction": float(suite_config.delta_void_fraction),
                "density_scale": 1.0 - float(suite_config.delta_void_fraction),
            },
        )
        void_entry: dict[str, Any] = {"partial_void": partial_val.to_dict()}
        all_warnings.extend(w.to_dict() for w in partial_val.warnings)

        if void_full_id is not None:
            k_full, s_full = _extract_k_and_sigma(child_summaries[void_full_id])
            full_val = compute_paired_reactivity(
                coefficient="coolant_full_void",
                ref_run_id=nominal_run_id,
                pert_run_id=void_full_id,
                k_ref=k_ref,
                sigma_ref=s_ref,
                k_pert=k_full,
                sigma_pert=s_full,
                unit="dk/k",
                perturbation_description=f"Nominal coolant vs 100% void (fill=None) on {list(cool_ids)}",
                significance_sigma_threshold=thresh,
                metadata={
                    "coolant_material_ids": list(cool_ids),
                    "void_fraction": 1.0,
                },
            )
            void_entry["full_void_worth"] = full_val.to_dict()
            all_warnings.extend(w.to_dict() for w in full_val.warnings)

        coeffs_payload["coolant_void"] = void_entry

    if "reflector_worth" in selected:
        assert nominal_run_id is not None and refl_pert_id is not None
        k_ref, s_ref = _extract_k_and_sigma(child_summaries[nominal_run_id])
        k_pert, s_pert = _extract_k_and_sigma(child_summaries[refl_pert_id])
        val = compute_paired_reactivity(
            coefficient="reflector_worth",
            ref_run_id=nominal_run_id,
            pert_run_id=refl_pert_id,
            k_ref=k_ref,
            sigma_ref=s_ref,
            k_pert=k_pert,
            sigma_pert=s_pert,
            unit="dk/k",
            perturbation_description=(
                f"Nominal reflector vs voided reflector (materials={list(refl_ids)}, "
                f"radial_layers={refl_voided_layers})"
            ),
            significance_sigma_threshold=thresh,
            metadata={
                "reflector_material_ids": list(refl_ids),
                "voided_radial_layer_ids": refl_voided_layers,
            },
        )
        coeffs_payload["reflector_worth"] = val.to_dict()
        all_warnings.extend(w.to_dict() for w in val.warnings)

    if "control_worth" in selected:
        assert aro_run_id is not None and ari_run_id is not None
        k_aro, s_aro = _extract_k_and_sigma(child_summaries[aro_run_id])
        k_ari, s_ari = _extract_k_and_sigma(child_summaries[ari_run_id])
        total_val = compute_paired_reactivity(
            coefficient="control_worth",
            ref_run_id=aro_run_id,
            pert_run_id=ari_run_id,
            k_ref=k_aro,
            sigma_ref=s_aro,
            k_pert=k_ari,
            sigma_pert=s_ari,
            unit="dk/k",
            perturbation_description="All rods out (ARO) vs all rods in (ARI)",
            significance_sigma_threshold=thresh,
            metadata={
                "banks": [
                    {"bank_id": b.bank_id, "insertion_direction": b.direction_label}
                    for b in suite_config.control_banks
                ],
            },
        )
        all_warnings.extend(w.to_dict() for w in total_val.warnings)

        per_bank_list: list[dict[str, Any]] = []
        for bank, bid_run in per_bank_run_ids:
            k_b, s_b = _extract_k_and_sigma(child_summaries[bid_run])
            b_val = compute_paired_reactivity(
                coefficient=f"control_worth:{bank.bank_id}",
                ref_run_id=aro_run_id,
                pert_run_id=bid_run,
                k_ref=k_aro,
                sigma_ref=s_aro,
                k_pert=k_b,
                sigma_pert=s_b,
                unit="dk/k",
                perturbation_description=(
                    f"ARO vs bank {bank.bank_id} fully inserted ({bank.direction_label})"
                ),
                significance_sigma_threshold=thresh,
                metadata={
                    "bank_id": bank.bank_id,
                    "insertion_direction": bank.direction_label,
                    "placement_count": len(bank.control_system.placements),
                },
            )
            all_warnings.extend(w.to_dict() for w in b_val.warnings)
            per_bank_list.append(
                {
                    "bank_id": bank.bank_id,
                    "insertion_direction": bank.direction_label,
                    "worth": b_val.to_dict(),
                }
            )

        coeffs_payload["control_worth"] = {
            "total_worth_aro_to_ari": total_val.to_dict(),
            "per_bank_worth": per_bank_list,
        }

    if "shutdown_margin" in selected:
        assert ari_run_id is not None
        k_ari, s_ari = _extract_k_and_sigma(child_summaries[ari_run_id])
        cand_evals: list[dict[str, Any]] = []
        worst_tuple: tuple[ControlBankSpec, int, str, float, float] | None = None

        for bank, elem_idx, nm1_run_id in n_minus_1_candidates:
            k_c, s_c = _extract_k_and_sigma(child_summaries[nm1_run_id])
            cand_evals.append(
                {
                    "bank_id": bank.bank_id,
                    "element_index": int(elem_idx),
                    "run_id": nm1_run_id,
                    "k_eff": k_c,
                    "sigma_k_eff": s_c,
                    "insertion_direction": bank.direction_label,
                }
            )
            if worst_tuple is None or k_c > worst_tuple[3]:
                worst_tuple = (bank, elem_idx, nm1_run_id, k_c, s_c)

        assert worst_tuple is not None
        w_bank, w_idx, w_run_id, w_k, w_s = worst_tuple
        sdm_entry = compute_shutdown_margin_metrics(
            ari_run_id=ari_run_id,
            n_minus_1_run_id=w_run_id,
            k_eff_ari=k_ari,
            sigma_k_eff_ari=s_ari,
            k_eff_ari_n_minus_1=w_k,
            sigma_k_eff_ari_n_minus_1=w_s,
            stuck_bank_id=w_bank.bank_id,
            stuck_element_index=w_idx,
            stuck_element_insertion_direction=w_bank.direction_label,
            candidate_evaluations=cand_evals,
            significance_sigma_threshold=thresh,
        )
        coeffs_payload["shutdown_margin"] = sdm_entry
        all_warnings.extend(sdm_entry["warnings"])

    # Roll up explicit accuracy_tier across all child runs (M3-T14, never silently upgrade)
    ordered_summaries = [child_summaries[rid] for rid in planned_order]
    tier_rollup = aggregate_multi_run_accuracy_tier(ordered_summaries)

    parent_dir = jobs_root / parent_job_id
    parent_dir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "parent_job_id": parent_job_id,
        "created_utc": utc_now_iso(),
        "preset": base_run_config.preset,
        "accuracy_tier": tier_rollup.accuracy_tier,
        "all_verified": tier_rollup.all_verified,
        "accuracy_tier_reason": tier_rollup.reason,
        "child_accuracy_tiers": [c.to_dict() for c in tier_rollup.child_accuracy_tiers],
        "significance_sigma_threshold": thresh,
        "selected_coefficients": list(selected),
        "coefficients": coeffs_payload,
        "warnings": all_warnings,
        "child_run_ids": list(planned_order),
        "execution_order": list(active_queue.execution_order),
    }

    validate_coefficients_result_schema(payload)

    result_path = parent_dir / "coefficients_result.json"
    result_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    return CoefficientSuiteResult(
        parent_job_id=parent_job_id,
        parent_dir=parent_dir,
        result_path=result_path,
        payload=payload,
        accuracy_tier_rollup=tier_rollup,
        child_run_ids=tuple(planned_order),
        execution_order=tuple(active_queue.execution_order),
    )

