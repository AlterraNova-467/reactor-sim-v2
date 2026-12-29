"""ANSI/ANS-5.1-2005 decay heat and required cooling time (M4-T15).

Model ID: ans_5_1_2005.

The 23-group fission-product coefficients are the ANSI/ANS-5.1-2005 values
reproduced in NRC Draft Regulatory Guide DG-3050 (ADAMS ML16139A215,
December 2016), Table 1, DG 3050 page 9. Recoverable energy per fission is
DG-3050 Table 2, same page, cited there to ISO 10645:1992(E).

The short-time neutron-capture factor G(t) is RELAP-7 Theory Manual
INL/EXT-14-31366 Revision 3, Section 10.2, Equation (931), pages 218-219.
That manual states the equation is used by the 1979, 1994, and 2005 standards.

Items not reproduced by a public NRC/DOE source that cites the 2005 standard
are marked source_coefficients_unavailable and refuse evaluation:
- U-239 and Np-239 numerical constants
- Gmax(t) for cooling time at or above 1e4 s
- fission-product one-sigma uncertainties

Later additions that are not part of this 2005 implementation (explicit Cs-134
treatment for cooling time at or above 1e4 s, and other-actinide terms for long
spent-fuel cooling) are not included. Results in that regime carry
later_standard_additions_not_included and usable_for_final_margins False.
The 1e4 s cutoff matches the G(t) refusal at t >= 1e4 s.

Fission fractions are required inputs. They are never defaulted to 100 percent
U-235. Missing required inputs raise MissingDecayHeatInputError.
"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping, Sequence
from functools import cache
from pathlib import Path
from typing import Any

from physics.materials.thermophysical_registry import (
    OUT_OF_VALIDITY_RANGE,
    SOURCE_COEFFICIENTS_UNAVAILABLE,
    SourceCoefficientsUnavailableError,
)

MODEL_ID = "ans_5_1_2005"
NUCLIDES = ("U-235", "Pu-239", "U-238", "Pu-241")
LATER_ADDITIONS_NOT_INCLUDED = "later_standard_additions_not_included"
LWR_ONLY = "lwr_only_applicability"

_DATA_PATH = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "thermal_hydraulics"
    / "ans_5_1_2005_decay_heat.json"
)


class MissingDecayHeatInputError(ValueError):
    """Raised when a required decay-heat input is absent. Nothing is defaulted."""

    def __init__(self, missing: Sequence[str]) -> None:
        self.missing = tuple(missing)
        super().__init__(
            "Decay-heat evaluation is blocked; missing required inputs: "
            + ", ".join(self.missing)
        )


@cache
def load_decay_heat_data() -> dict[str, Any]:
    return json.loads(_DATA_PATH.read_text(encoding="utf-8"))


def _require(mapping: Mapping[str, Any], names: Sequence[str]) -> None:
    missing = [name for name in names if mapping.get(name) is None]
    if missing:
        raise MissingDecayHeatInputError(missing)


def _groups(nuclide: str) -> list[tuple[float, float]]:
    if nuclide not in NUCLIDES:
        raise ValueError(f"unsupported fissionable nuclide {nuclide!r}")
    rows = load_decay_heat_data()["groups"][nuclide]
    return [(float(row["alpha"]), float(row["lambda_per_s"])) for row in rows]


def pulse_decay_heat_MeV_per_s(nuclide: str, cooling_time_s: float) -> float:
    """f_i(t) = sum_j alpha_ij * exp(-lambda_ij * t), DG-3050 Equation (3)."""
    if cooling_time_s < 0.0:
        raise ValueError("cooling_time_s must be >= 0")
    total = 0.0
    for alpha, lam in _groups(nuclide):
        total += alpha * math.exp(-lam * cooling_time_s)
    return total


def finite_irradiation_decay_heat_MeV(
    nuclide: str, cooling_time_s: float, irradiation_time_s: float
) -> float:
    """F_i(t, T) for constant fission rate, DG-3050 Equation (4)."""
    if cooling_time_s < 0.0 or irradiation_time_s < 0.0:
        raise ValueError("times must be >= 0")
    total = 0.0
    for alpha, lam in _groups(nuclide):
        total += (alpha / lam) * (1.0 - math.exp(-lam * irradiation_time_s)) * math.exp(
            -lam * cooling_time_s
        )
    return total


def recoverable_energy_MeV(nuclide: str) -> float:
    return float(load_decay_heat_data()["recoverable_energy_MeV_per_fission"][nuclide]["value"])


def _fission_fractions(raw: Mapping[str, Any] | None) -> dict[str, float]:
    if raw is None:
        raise MissingDecayHeatInputError(["fission_fractions"])
    missing = [n for n in NUCLIDES if raw.get(n) is None]
    if missing:
        raise MissingDecayHeatInputError([f"fission_fractions.{n}" for n in missing])
    fractions = {n: float(raw[n]) for n in NUCLIDES}
    if any(v < 0.0 for v in fractions.values()):
        raise ValueError("fission fractions must be >= 0")
    total = sum(fractions.values())
    if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1.0e-12):
        raise ValueError(
            f"fission fractions must sum to 1; got {total}. Fractions are not renormalized."
        )
    return fractions


def neutron_capture_factor_G(
    cooling_time_s: float,
    operating_time_including_shutdowns_s: float,
    fissions_per_initial_fissile_atom: float,
) -> dict[str, Any]:
    """G(t) from RELAP-7 Eq. (931). Refuses outside the cited limits."""
    spec = load_decay_heat_data()["capture_correction_G"]
    flags: list[dict[str, Any]] = []
    t = float(cooling_time_s)
    operating = float(operating_time_including_shutdowns_s)
    psi = float(fissions_per_initial_fissile_atom)
    if not (t < float(spec["cooling_time_max_exclusive_s"])):
        flags.append(
            {
                "flag": OUT_OF_VALIDITY_RANGE,
                "correlation": MODEL_ID,
                "variable": "cooling_time_s",
                "value": t,
                "valid_range": f"t < {spec['cooling_time_max_exclusive_s']} s for G(t); Gmax is source_coefficients_unavailable",
            }
        )
    if not (float(spec["psi_min"]) <= psi <= float(spec["psi_max"])):
        flags.append(
            {
                "flag": OUT_OF_VALIDITY_RANGE,
                "correlation": MODEL_ID,
                "variable": "fissions_per_initial_fissile_atom",
                "value": psi,
                "valid_range": (spec["psi_min"], spec["psi_max"]),
            }
        )
    if not (operating < float(spec["operating_time_max_s"])):
        flags.append(
            {
                "flag": OUT_OF_VALIDITY_RANGE,
                "correlation": MODEL_ID,
                "variable": "operating_time_including_shutdowns_s",
                "value": operating,
                "valid_range": f"T < {spec['operating_time_max_s']} s",
            }
        )
    if flags:
        return {
            "G": None,
            "flags": flags,
            "usable_for_final_margins": False,
            "citation": spec["source"],
        }
    g = 1.0 + (
        float(spec["coefficient_a"]) + float(spec["coefficient_b_per_s"]) * t
    ) * (operating ** float(spec["operating_time_exponent"])) * psi
    return {
        "G": g,
        "flags": [],
        "usable_for_final_margins": True,
        "citation": spec["source"],
    }


def _history_fission_product_power_W(
    history: Sequence[Mapping[str, Any]],
    cooling_time_s: float,
) -> tuple[float, dict[str, float]]:
    """Uncorrected fission-product decay heat for a piecewise-constant history.

    Each interval requires duration_s, power_W, and fission_fractions.
    Downtime is represented by power_W = 0 with an explicit duration.
    """
    if not history:
        raise MissingDecayHeatInputError(["irradiation_history"])
    # Time from the end of interval k to the evaluation time.
    remaining_after: list[float] = []
    tail = float(cooling_time_s)
    for interval in reversed(history):
        _require(interval, ("duration_s", "power_W", "fission_fractions"))
        remaining_after.append(tail)
        tail += float(interval["duration_s"])
    remaining_after.reverse()

    by_nuclide = {n: 0.0 for n in NUCLIDES}
    for interval, t_k in zip(history, remaining_after, strict=True):
        duration = float(interval["duration_s"])
        power = float(interval["power_W"])
        if duration < 0.0 or power < 0.0:
            raise ValueError("interval duration_s and power_W must be >= 0")
        if power == 0.0:
            continue
        fractions = _fission_fractions(interval["fission_fractions"])
        q_eff = sum(fractions[n] * recoverable_energy_MeV(n) for n in NUCLIDES)
        for nuclide in NUCLIDES:
            f_mev = finite_irradiation_decay_heat_MeV(nuclide, t_k, duration)
            # Fission rate of nuclide = power * fraction / Q_eff, because
            # power = fission_rate_total * Q_eff and fraction is a fission fraction.
            fission_rate = power * fractions[nuclide] / q_eff
            # f_mev is MeV per (fission/s) after integration, i.e. MeV/fission * rate wait:
            # F(t,T) is MeV/fission for 1 fission/s over T, so power_MeV/s = fission_rate * F.
            by_nuclide[nuclide] += fission_rate * f_mev
    mev_per_s_to_w = 1.0 / float(load_decay_heat_data()["watt_to_MeV_per_s"]["value"])
    watts = {n: by_nuclide[n] * mev_per_s_to_w for n in NUCLIDES}
    return sum(watts.values()), watts


def evaluate_fission_product_decay_heat(
    *,
    irradiation_history: Sequence[Mapping[str, Any]] | None,
    cooling_time_s: float | None,
    reactor_type: str | None,
    operating_time_including_shutdowns_s: float | None = None,
    fissions_per_initial_fissile_atom: float | None = None,
    apply_capture_correction: bool | None = None,
) -> dict[str, Any]:
    """Fission-product decay heat. Capture correction is applied only inside G(t) limits."""
    missing = []
    if irradiation_history is None:
        missing.append("irradiation_history")
    if cooling_time_s is None:
        missing.append("cooling_time_s")
    if reactor_type is None:
        missing.append("reactor_type")
    if apply_capture_correction is None:
        missing.append("apply_capture_correction")
    if missing:
        raise MissingDecayHeatInputError(missing)

    t = float(cooling_time_s)
    uncorrected_W, by_nuclide_W = _history_fission_product_power_W(irradiation_history, t)
    flags: list[dict[str, Any]] = []
    usable = True
    capture = None
    corrected_W = uncorrected_W

    if reactor_type != "LWR":
        flags.append(
            {
                "flag": LWR_ONLY,
                "correlation": MODEL_ID,
                "variable": "reactor_type",
                "value": reactor_type,
                "valid_range": "LWR",
            }
        )
        usable = False

    if t >= 1.0e4:
        flags.append(
            {
                "flag": LATER_ADDITIONS_NOT_INCLUDED,
                "correlation": MODEL_ID,
                "variable": "cooling_time_s",
                "value": t,
                "valid_range": "explicit Cs-134 for t >= 1e4 s and other-actinide terms are not included in this 2005 implementation",
            }
        )
        usable = False

    if apply_capture_correction:
        cap_missing = []
        if operating_time_including_shutdowns_s is None:
            cap_missing.append("operating_time_including_shutdowns_s")
        if fissions_per_initial_fissile_atom is None:
            cap_missing.append("fissions_per_initial_fissile_atom")
        if cap_missing:
            raise MissingDecayHeatInputError(cap_missing)
        capture = neutron_capture_factor_G(
            t,
            float(operating_time_including_shutdowns_s),
            float(fissions_per_initial_fissile_atom),
        )
        if capture["G"] is None:
            flags.extend(capture["flags"])
            corrected_W = None
            usable = False
        else:
            corrected_W = uncorrected_W * float(capture["G"])
            if not capture["usable_for_final_margins"]:
                usable = False

    data = load_decay_heat_data()
    return {
        "model_id": MODEL_ID,
        "standard": "ANSI/ANS-5.1-2005",
        "cooling_time_s": t,
        "fission_product_decay_heat_uncorrected_W": uncorrected_W,
        "fission_product_decay_heat_W": corrected_W,
        "by_nuclide_uncorrected_W": by_nuclide_W,
        "capture_correction": capture,
        "u239_np239": {
            "status": SOURCE_COEFFICIENTS_UNAVAILABLE,
            "value_W": None,
            "reason": data["unavailable"]["u239_np239_constants"]["reason"],
        },
        "uncertainty": {
            "status": SOURCE_COEFFICIENTS_UNAVAILABLE,
            "one_sigma": None,
            "reason": data["unavailable"]["fission_product_uncertainty"]["reason"],
        },
        "flags": flags,
        "out_of_validity_range": any(f.get("flag") == OUT_OF_VALIDITY_RANGE for f in flags),
        "usable_for_final_margins": False,
        "usable_for_final_margins_reason": (
            "U-239/Np-239 constants and fission-product uncertainties are "
            "source_coefficients_unavailable, so no decay-heat result from this "
            "model is usable for final margins."
        ),
        "citation": data["source_citation"],
        "partial_usable_before_unavailable_terms": usable,
    }


def evaluate_u239_np239_decay_heat(**_kwargs: Any) -> dict[str, Any]:
    """Refuse: 2005 U-239/Np-239 constants were not found in a public NRC/DOE source."""
    reason = load_decay_heat_data()["unavailable"]["u239_np239_constants"]["reason"]
    raise SourceCoefficientsUnavailableError(reason)


def evaluate_decay_heat_uncertainty(**_kwargs: Any) -> dict[str, Any]:
    """Refuse: 2005 uncertainty tables were not found in a public NRC/DOE source."""
    reason = load_decay_heat_data()["unavailable"]["fission_product_uncertainty"]["reason"]
    raise SourceCoefficientsUnavailableError(reason)


def required_cooling_time_s(
    *,
    irradiation_history: Sequence[Mapping[str, Any]] | None,
    cooling_capability_W: float | None,
    reactor_type: str | None,
    operating_time_including_shutdowns_s: float | None = None,
    fissions_per_initial_fissile_atom: float | None = None,
    apply_capture_correction: bool | None = None,
    search_upper_s: float | None = None,
) -> dict[str, Any]:
    """Minimum cooling time at which fission-product decay heat is <= capability.

    The returned time is not usable for final margins while U-239/Np-239 and
    uncertainty remain unavailable. search_upper_s is required; there is no default.
    """
    missing = []
    if cooling_capability_W is None:
        missing.append("cooling_capability_W")
    if search_upper_s is None:
        missing.append("search_upper_s")
    if missing:
        raise MissingDecayHeatInputError(missing)
    capability = float(cooling_capability_W)
    upper = float(search_upper_s)
    if capability <= 0.0 or upper <= 0.0:
        raise ValueError("cooling_capability_W and search_upper_s must be > 0")

    def heat_at(t: float) -> float | None:
        result = evaluate_fission_product_decay_heat(
            irradiation_history=irradiation_history,
            cooling_time_s=t,
            reactor_type=reactor_type,
            operating_time_including_shutdowns_s=operating_time_including_shutdowns_s,
            fissions_per_initial_fissile_atom=fissions_per_initial_fissile_atom,
            apply_capture_correction=apply_capture_correction,
        )
        return result["fission_product_decay_heat_W"]

    at_zero = heat_at(0.0)
    if at_zero is None:
        return {
            "model_id": MODEL_ID,
            "cooling_time_s": None,
            "usable_for_final_margins": False,
            "reason": "decay heat could not be evaluated at shutdown",
        }
    if at_zero <= capability:
        cooling = 0.0
    else:
        at_upper = heat_at(upper)
        if at_upper is None or at_upper > capability:
            return {
                "model_id": MODEL_ID,
                "cooling_time_s": None,
                "usable_for_final_margins": False,
                "reason": "decay heat remains above the cooling capability at search_upper_s, or capture correction is unavailable in the search interval",
            }
        lo, hi = 0.0, upper
        for _ in range(80):
            mid = 0.5 * (lo + hi)
            value = heat_at(mid)
            if value is None:
                return {
                    "model_id": MODEL_ID,
                    "cooling_time_s": None,
                    "usable_for_final_margins": False,
                    "reason": "capture correction unavailable inside the cooling-time search",
                }
            if value > capability:
                lo = mid
            else:
                hi = mid
        cooling = hi

    evaluated = evaluate_fission_product_decay_heat(
        irradiation_history=irradiation_history,
        cooling_time_s=cooling,
        reactor_type=reactor_type,
        operating_time_including_shutdowns_s=operating_time_including_shutdowns_s,
        fissions_per_initial_fissile_atom=fissions_per_initial_fissile_atom,
        apply_capture_correction=apply_capture_correction,
    )
    return {
        "model_id": MODEL_ID,
        "cooling_time_s": cooling,
        "decay_heat_W": evaluated["fission_product_decay_heat_W"],
        "cooling_capability_W": capability,
        "usable_for_final_margins": False,
        "flags": evaluated["flags"],
        "citation": evaluated["citation"],
    }
