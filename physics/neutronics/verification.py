"""6-sigma verification criterion, OpenMC k-eff trigger policy, and display formatting (M3-T09).

Implements Section 2.5 and 4.2 M3:
- Internal Monte Carlo precision criterion: 6 * sigma_k <= 0.0005 (sigma_k <= 8.333333333333333e-5, ~8.33 pcm).
- Standard and High runs attach OpenMC keff_trigger (type='std_dev', threshold=ONE_SIGMA_THRESHOLD)
  with an explicit maximum batch cap so every run terminates cleanly.
- Reaching the max batch cap without meeting 6-sigma stops cleanly and sets verified.value = False.
- Quick results are tagged 'screening' unless they satisfy both source convergence and 6-sigma.
- k-eff is stored as full float64 and displayed to at most 3 decimal places (never more digits than
  the uncertainty supports) followed by '1 sigma = X pcm (6 sigma = Y pcm)'.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

AccuracyTier = Literal["screening", "verification"]
PresetName = Literal["quick", "standard", "high", "custom"]

SIX_SIGMA_KEFF_LIMIT: float = 0.0005
ONE_SIGMA_KEFF_THRESHOLD: float = SIX_SIGMA_KEFF_LIMIT / 6.0  # 8.333333333333333e-5 (~8.33 pcm)
PCM_PER_DK: float = 1.0e5


@dataclass(frozen=True)
class TriggerSettings:
    """OpenMC k-effective std_dev trigger configuration."""

    active: bool
    trigger_type: Literal["std_dev"]
    threshold: float
    max_batches: int
    batch_interval: int


@dataclass(frozen=True)
class VerificationAssessment:
    """Outcome of the 6-sigma + Shannon entropy verification gate."""

    verified: bool
    reason: str
    accuracy_tier: AccuracyTier
    meets_six_sigma: bool
    max_batch_cap_reached: bool
    trigger_satisfied: bool
    keff_mean: float
    keff_std_dev: float
    keff_six_sigma: float


def build_keff_trigger_settings(
    *,
    preset: PresetName,
    batches: int,
    max_batches: int | None = None,
    batch_interval: int = 5,
    threshold: float = ONE_SIGMA_KEFF_THRESHOLD,
) -> TriggerSettings | None:
    """Build OpenMC std_dev trigger settings for Standard/High (or explicit custom trigger)."""
    if preset in ("standard", "high"):
        if max_batches is None or int(max_batches) < int(batches):
            raise ValueError(
                f"Preset '{preset}' requires an explicit trigger max_batches >= batches ({batches})"
            )
        return TriggerSettings(
            active=True,
            trigger_type="std_dev",
            threshold=float(threshold),
            max_batches=int(max_batches),
            batch_interval=max(1, int(batch_interval)),
        )
    if max_batches is not None:
        if int(max_batches) < int(batches):
            raise ValueError(f"max_batches ({max_batches}) must be >= batches ({batches})")
        return TriggerSettings(
            active=True,
            trigger_type="std_dev",
            threshold=float(threshold),
            max_batches=int(max_batches),
            batch_interval=max(1, int(batch_interval)),
        )
    return None


def evaluate_verification(
    *,
    keff_mean: float,
    keff_std_dev: float,
    source_converged: bool,
    source_reason: str,
    completed_batches: int,
    requested_tier: AccuracyTier = "screening",
    preset: PresetName = "custom",
    trigger_active: bool = False,
    trigger_threshold: float = ONE_SIGMA_KEFF_THRESHOLD,
    trigger_max_batches: int | None = None,
) -> VerificationAssessment:
    """Evaluate 6-sigma verification and accuracy tier with explicit cap handling."""
    mean_f64 = float(keff_mean)
    std_f64 = float(keff_std_dev)
    six_sigma_f64 = float(6.0 * std_f64)

    meets_six_sigma = math.isfinite(std_f64) and (six_sigma_f64 <= SIX_SIGMA_KEFF_LIMIT)
    trigger_satisfied = bool(
        trigger_active and math.isfinite(std_f64) and (std_f64 <= float(trigger_threshold))
    )
    max_batch_cap_reached = bool(
        trigger_active
        and trigger_max_batches is not None
        and int(completed_batches) >= int(trigger_max_batches)
        and not trigger_satisfied
    )

    if source_converged and meets_six_sigma:
        verified = True
        accuracy_tier: AccuracyTier = "verification"
        reason = (
            f"Verified: source converged and 6-sigma criterion met "
            f"(1 sigma = {std_f64 * PCM_PER_DK:.2f} pcm, 6 sigma = {six_sigma_f64 * PCM_PER_DK:.2f} pcm <= 50.00 pcm)"
        )
    else:
        verified = False
        # Quick runs are always screening unless they satisfy both convergence and 6-sigma
        accuracy_tier = "screening" if preset == "quick" else requested_tier
        if not source_converged:
            reason = source_reason
        elif max_batch_cap_reached:
            reason = (
                f"Unverified: reached maximum batch cap ({trigger_max_batches}) without meeting "
                f"6-sigma criterion (6 sigma = {six_sigma_f64 * PCM_PER_DK:.2f} pcm > 50.00 pcm)"
            )
        else:
            reason = (
                f"Unverified: 6-sigma criterion not met "
                f"(6 sigma = {six_sigma_f64 * PCM_PER_DK:.2f} pcm > 50.00 pcm)"
            )

    return VerificationAssessment(
        verified=verified,
        reason=reason,
        accuracy_tier=accuracy_tier,
        meets_six_sigma=meets_six_sigma,
        max_batch_cap_reached=max_batch_cap_reached,
        trigger_satisfied=trigger_satisfied,
        keff_mean=mean_f64,
        keff_std_dev=std_f64,
        keff_six_sigma=six_sigma_f64,
    )


def supported_keff_decimal_places(std_dev: float) -> int:
    """Return number of decimal places supported by 1-sigma uncertainty, capped at 3 (Section 2.5)."""
    sigma = abs(float(std_dev))
    if not math.isfinite(sigma) or sigma >= 0.5:
        return 0
    if sigma >= 0.05:
        return 1
    if sigma >= 0.005:
        return 2
    return 3


def format_keff_display(keff_mean: float, keff_std_dev: float) -> str:
    """Format k-eff to <=3 decimal places (uncertainty-tied) plus 1-sigma and 6-sigma in pcm."""
    mean_f64 = float(keff_mean)
    std_f64 = abs(float(keff_std_dev))
    decimals = supported_keff_decimal_places(std_f64)
    one_sigma_pcm = std_f64 * PCM_PER_DK
    six_sigma_pcm = 6.0 * one_sigma_pcm
    mean_str = f"{mean_f64:.{decimals}f}"
    return f"{mean_str} (1 sigma = {one_sigma_pcm:.1f} pcm, 6 sigma = {six_sigma_pcm:.1f} pcm)"
