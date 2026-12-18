"""Explicit accuracy_tier enforcement for single-run and multi-run results (M3-T14).

Implements Section 2.5 and NN-47 ("Every result states its accuracy tier"):
- Valid tiers: "screening", "verification" (matches result_summary.schema.json).
- Quick preset results are "screening" unless they satisfy BOTH Shannon entropy source
  convergence AND the 6-sigma criterion (6 * sigma_k <= 0.0005).
- Standard, High, and Custom results are "verification" ONLY when verified (both converged
  source AND 6 * sigma_k <= 0.0005); they are NEVER silently upgraded.
- Multi-run results (reactivity coefficients, sweeps, critical searches, two-library
  comparisons) record the accuracy_tier of every child run and roll up to "verification"
  only when every child run is verified and at tier "verification".
- Runtime guard assert_result_has_accuracy_tier rejects any result or tally payload
  missing a valid accuracy_tier or claiming "verification" while unverified.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Literal

from physics.neutronics.verification import SIX_SIGMA_KEFF_LIMIT

AccuracyTier = Literal["screening", "verification"]
VALID_ACCURACY_TIERS: tuple[str, ...] = ("screening", "verification")


@dataclass(frozen=True)
class AccuracyTierAssessment:
    """Authoritative accuracy_tier decision for a single neutronics run."""

    accuracy_tier: AccuracyTier
    verified: bool
    preset: str
    source_converged: bool
    keff_six_sigma: float
    reason: str


@dataclass(frozen=True)
class ChildRunTierRecord:
    """Accuracy tier record for one child run in a multi-run parent job."""

    run_id: str
    accuracy_tier: AccuracyTier
    verified: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "accuracy_tier": self.accuracy_tier,
            "verified": self.verified,
        }


@dataclass(frozen=True)
class MultiRunAccuracyTier:
    """Aggregate accuracy tier and per-child tier breakdown for a multi-run result."""

    accuracy_tier: AccuracyTier
    all_verified: bool
    child_accuracy_tiers: tuple[ChildRunTierRecord, ...]
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "accuracy_tier": self.accuracy_tier,
            "all_verified": self.all_verified,
            "child_accuracy_tiers": [c.to_dict() for c in self.child_accuracy_tiers],
            "reason": self.reason,
        }


def resolve_accuracy_tier(
    *,
    preset: str,
    verified: bool,
    source_converged: bool,
    keff_six_sigma: float,
) -> AccuracyTierAssessment:
    """Determine the effective accuracy_tier for a completed run without silent upgrades."""
    six_s = float(keff_six_sigma)
    meets_six_sigma = math.isfinite(six_s) and six_s <= SIX_SIGMA_KEFF_LIMIT
    strictly_verified = bool(verified) and bool(source_converged) and meets_six_sigma

    if strictly_verified:
        return AccuracyTierAssessment(
            accuracy_tier="verification",
            verified=True,
            preset=str(preset),
            source_converged=True,
            keff_six_sigma=six_s,
            reason=(
                f"Preset '{preset}' satisfied both Shannon entropy convergence and "
                f"6*sigma_k={six_s:.6e} <= {SIX_SIGMA_KEFF_LIMIT}; assigned verification tier."
            ),
        )

    reasons: list[str] = []
    if not source_converged:
        reasons.append("Shannon entropy source unconverged")
    if not meets_six_sigma:
        reasons.append(f"6*sigma_k={six_s:.6e} exceeds {SIX_SIGMA_KEFF_LIMIT}")
    if not verified and not reasons:
        reasons.append("run marked Unverified")

    return AccuracyTierAssessment(
        accuracy_tier="screening",
        verified=False,
        preset=str(preset),
        source_converged=bool(source_converged),
        keff_six_sigma=six_s,
        reason=(
            f"Preset '{preset}' assigned screening tier (never silently upgraded to verification): "
            + "; ".join(reasons)
            + "."
        ),
    )


def aggregate_multi_run_accuracy_tier(
    child_results: list[dict[str, Any]] | tuple[dict[str, Any], ...],
) -> MultiRunAccuracyTier:
    """Roll up child run accuracy tiers for coefficients, sweeps, searches, and two-library runs."""
    if not child_results:
        raise ValueError("Multi-run accuracy tier rollup requires at least one child run result.")

    records: list[ChildRunTierRecord] = []
    for idx, child in enumerate(child_results):
        assert_result_has_accuracy_tier(child)
        run_id = str(child.get("run_id") or f"child_{idx}")
        tier = str(child["accuracy_tier"])
        v_raw = child.get("verified")
        v_bool = bool(v_raw["value"]) if isinstance(v_raw, dict) else bool(v_raw)
        records.append(
            ChildRunTierRecord(
                run_id=run_id,
                accuracy_tier="verification" if tier == "verification" else "screening",
                verified=v_bool,
            )
        )

    all_ver = all(r.accuracy_tier == "verification" and r.verified for r in records)
    if all_ver:
        return MultiRunAccuracyTier(
            accuracy_tier="verification",
            all_verified=True,
            child_accuracy_tiers=tuple(records),
            reason=f"All {len(records)} child runs are verified at verification tier.",
        )

    non_ver = [r.run_id for r in records if not (r.accuracy_tier == "verification" and r.verified)]
    return MultiRunAccuracyTier(
        accuracy_tier="screening",
        all_verified=False,
        child_accuracy_tiers=tuple(records),
        reason=(
            f"Multi-run assigned screening tier because {len(non_ver)}/{len(records)} child run(s) "
            f"are not verified at verification tier: {non_ver}."
        ),
    )


def assert_result_has_accuracy_tier(payload: dict[str, Any]) -> AccuracyTier:
    """Validate that a result_summary or tally_summary payload carries a legal accuracy_tier."""
    if "accuracy_tier" not in payload:
        raise ValueError("Result payload is missing required 'accuracy_tier' field (Section 2.5 / NN-47).")
    tier = payload["accuracy_tier"]
    if tier not in VALID_ACCURACY_TIERS:
        raise ValueError(
            f"Invalid accuracy_tier {tier!r}; expected one of {list(VALID_ACCURACY_TIERS)}."
        )
    if tier == "verification":
        v_raw = payload.get("verified")
        v_bool = bool(v_raw["value"]) if isinstance(v_raw, dict) else bool(v_raw)
        if not v_bool:
            raise ValueError(
                "Illegal accuracy_tier 'verification' on an unverified result payload "
                "(silent upgrade forbidden by Section 2.5 / M3-T14)."
            )
    return "verification" if tier == "verification" else "screening"
