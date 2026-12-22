"""Shannon entropy per-batch tracking and source convergence evaluation (M3-T08).

Stores per-batch Shannon entropy in full float64, builds plot data for the
entropy-by-batch chart, and evaluates fission-source convergence at the end of
inactive batches using the single named criterion shannon_entropy_stationarity_v1
(Section 2.5), approved by Nuclear engineer in the M3-T22 read-only review and given
final sign-off by Nova (recorded in M3-T23).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ShannonEntropyCriterion:
    """Single named, reviewable Shannon entropy convergence setting (Section 2.5)."""

    criterion_id: str
    review_status: str
    min_inactive_batches: int
    min_active_batches: int
    sigma_band_multiplier: float
    max_relative_offset: float
    min_sigma_floor: float
    literature_reference: str


# shannon_entropy_stationarity_v1: approved by Nuclear engineer (M3-T22) and Nova (final sign-off).
PROPOSED_SHANNON_ENTROPY_CRITERION = ShannonEntropyCriterion(
    criterion_id="shannon_entropy_stationarity_v1",
    review_status="approved_by_nuclear_engineer_and_nova_m3_t22",
    min_inactive_batches=5,
    min_active_batches=5,
    sigma_band_multiplier=2.0,
    max_relative_offset=0.02,
    min_sigma_floor=1.0e-4,
    literature_reference=(
        "F. B. Brown, 'On the Use of Shannon Entropy of the Fission Distribution for "
        "Assessing Convergence of Monte Carlo Criticality Calculations', PHYSOR-2006, LA-UR-06-3737"
    ),
)


@dataclass(frozen=True)
class ShannonEntropyAssessment:
    """Result of evaluating Shannon entropy source convergence for one run."""

    per_batch: tuple[float, ...]
    inactive_batches: int
    source_converged: bool
    unconverged_source: bool
    blocked_from_final_margins: bool
    reason: str
    criterion_id: str
    review_status: str
    inactive_tail_mean: float | None
    active_reference_mean: float | None
    active_reference_std: float | None
    inactive_tail_slope: float | None

    def to_plot_data(self) -> dict[str, Any]:
        """Full float64 plot payload for the entropy-by-batch UI chart (always exposed)."""
        return {
            "schema_version": "1.0.0",
            "criterion_id": self.criterion_id,
            "review_status": self.review_status,
            "batches": list(range(1, len(self.per_batch) + 1)),
            "entropy_float64": [float(v) for v in self.per_batch],
            "inactive_end_batch": int(self.inactive_batches),
            "source_converged": self.source_converged,
            "unconverged_source": self.unconverged_source,
            "blocked_from_final_margins": self.blocked_from_final_margins,
            "reason": self.reason,
            "statistics": {
                "inactive_tail_mean": self.inactive_tail_mean,
                "active_reference_mean": self.active_reference_mean,
                "active_reference_std": self.active_reference_std,
                "inactive_tail_slope": self.inactive_tail_slope,
            },
        }


def _mean_and_sample_std(values: list[float]) -> tuple[float, float]:
    n = len(values)
    mean = sum(values) / float(n)
    if n < 2:
        return mean, 0.0
    var = sum((x - mean) ** 2 for x in values) / float(n - 1)
    return mean, math.sqrt(var)


def _linear_slope(values: list[float]) -> float:
    n = len(values)
    if n < 2:
        return 0.0
    xs = [float(i) for i in range(n)]
    x_mean = sum(xs) / float(n)
    y_mean = sum(values) / float(n)
    denom = sum((x - x_mean) ** 2 for x in xs)
    if denom <= 0.0:
        return 0.0
    numer = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, values, strict=True))
    return numer / denom


def evaluate_shannon_entropy_convergence(
    per_batch: list[float] | tuple[float, ...],
    inactive_batches: int,
    *,
    criterion: ShannonEntropyCriterion = PROPOSED_SHANNON_ENTROPY_CRITERION,
) -> ShannonEntropyAssessment:
    """Evaluate fission-source convergence at the end of inactive batches."""
    values = [float(v) for v in per_batch]
    inactive = int(inactive_batches)
    total = len(values)
    active = total - inactive

    if total == 0 or any((not math.isfinite(v)) or v <= 0.0 for v in values):
        return ShannonEntropyAssessment(
            per_batch=tuple(values),
            inactive_batches=inactive,
            source_converged=False,
            unconverged_source=True,
            blocked_from_final_margins=True,
            reason="Unconverged source: Shannon entropy contains missing, non-finite, or non-positive values",
            criterion_id=criterion.criterion_id,
            review_status=criterion.review_status,
            inactive_tail_mean=None,
            active_reference_mean=None,
            active_reference_std=None,
            inactive_tail_slope=None,
        )

    if inactive < criterion.min_inactive_batches or active < criterion.min_active_batches:
        return ShannonEntropyAssessment(
            per_batch=tuple(values),
            inactive_batches=inactive,
            source_converged=False,
            unconverged_source=True,
            blocked_from_final_margins=True,
            reason=(
                f"Unconverged source: insufficient batches for stationarity check "
                f"(inactive={inactive} < {criterion.min_inactive_batches} or "
                f"active={active} < {criterion.min_active_batches})"
            ),
            criterion_id=criterion.criterion_id,
            review_status=criterion.review_status,
            inactive_tail_mean=None,
            active_reference_mean=None,
            active_reference_std=None,
            inactive_tail_slope=None,
        )

    # End-of-inactive tail window vs stationary second half of active batches
    tail_len = max(3, min(5, inactive // 2))
    inactive_tail = values[inactive - tail_len : inactive]
    inactive_second_half = values[inactive // 2 : inactive]

    active_vals = values[inactive:]
    ref_start = len(active_vals) // 2
    active_ref = active_vals[ref_start:] if len(active_vals[ref_start:]) >= 3 else active_vals

    tail_mean, _ = _mean_and_sample_std(inactive_tail)
    ref_mean, ref_std = _mean_and_sample_std(active_ref)
    sigma_eff = max(ref_std, criterion.min_sigma_floor)
    tail_slope = _linear_slope(inactive_second_half)

    offset = abs(tail_mean - ref_mean)
    rel_offset = offset / max(abs(ref_mean), 1.0e-6)
    drift_span = abs(tail_slope) * float(len(inactive_second_half))

    offset_ok = (offset <= criterion.sigma_band_multiplier * sigma_eff) and (
        rel_offset <= criterion.max_relative_offset
    )
    drift_ok = drift_span <= (criterion.sigma_band_multiplier * sigma_eff)

    if offset_ok and drift_ok:
        return ShannonEntropyAssessment(
            per_batch=tuple(values),
            inactive_batches=inactive,
            source_converged=True,
            unconverged_source=False,
            blocked_from_final_margins=False,
            reason=(
                f"Source converged at end of {inactive} inactive batches "
                f"(|H_tail - H_ref|={offset:.5f}, rel={rel_offset:.4%}, drift={drift_span:.5f})"
            ),
            criterion_id=criterion.criterion_id,
            review_status=criterion.review_status,
            inactive_tail_mean=tail_mean,
            active_reference_mean=ref_mean,
            active_reference_std=ref_std,
            inactive_tail_slope=tail_slope,
        )

    failures: list[str] = []
    if not offset_ok:
        failures.append(
            f"end-of-inactive mean {tail_mean:.5f} differs from active reference {ref_mean:.5f} "
            f"(offset={offset:.5f}, rel={rel_offset:.2%})"
        )
    if not drift_ok:
        failures.append(
            f"inactive tail still drifting (slope={tail_slope:.5f}/batch, span={drift_span:.5f} > "
            f"{criterion.sigma_band_multiplier * sigma_eff:.5f})"
        )
    reason = "Unconverged source: " + "; ".join(failures)
    return ShannonEntropyAssessment(
        per_batch=tuple(values),
        inactive_batches=inactive,
        source_converged=False,
        unconverged_source=True,
        blocked_from_final_margins=True,
        reason=reason,
        criterion_id=criterion.criterion_id,
        review_status=criterion.review_status,
        inactive_tail_mean=tail_mean,
        active_reference_mean=ref_mean,
        active_reference_std=ref_std,
        inactive_tail_slope=tail_slope,
    )
