"""Validated trade-study preset registry (M5-T01).

Preset definitions name the varied parameters, reported metrics, required live
solvers, and default Pareto objectives. They do not contain precomputed curves
or starter designs. lifetime_vs_enrichment is registered and disabled until
v2.1 depletion.
"""

from __future__ import annotations

from typing import Any

from physics.trade_studies.errors import TradeStudyError

DISABLED_LIFETIME_REASON = "Later - v2.1 Depletion"

PRESET_IDS: tuple[str, ...] = (
    "keff_vs_enrichment",
    "control_elements_vs_keff",
    "mwt_vs_enrichment",
    "max_power_vs_core_size",
    "dnbr_peak_temp_vs_power",
    "void_worth_vs_moderator_ratio",
    "lifetime_vs_enrichment",
)


def _axis(
    name: str,
    parameter: str,
    unit: str,
    *,
    lower_bound: float | None = None,
    upper_bound: float | None = None,
) -> dict[str, Any]:
    axis: dict[str, Any] = {"name": name, "parameter": parameter, "unit": unit}
    if lower_bound is not None:
        axis["lower_bound"] = lower_bound
    if upper_bound is not None:
        axis["upper_bound"] = upper_bound
    return axis


_PRESETS: dict[str, dict[str, Any]] = {
    "keff_vs_enrichment": {
        "preset_id": "keff_vs_enrichment",
        "title": "k-effective versus enrichment",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("enrichment_wt_pct", "enrichment_wt_pct", "wt%", lower_bound=0.0, upper_bound=99.0),
        ],
        "metrics": [
            {"name": "k_eff", "unit": "1", "sigma_field": "sigma_k"},
        ],
        "required_solvers": ["openmc_eigenvalue"],
        "default_objectives": [
            {"metric": "k_eff", "direction": "maximize"},
            {"metric": "enrichment_wt_pct", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "control_elements_vs_keff": {
        "preset_id": "control_elements_vs_keff",
        "title": "Control-element insertion versus k-effective",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("rod_position", "rod_position", "insertion_fraction", lower_bound=0.0, upper_bound=1.0),
        ],
        "metrics": [
            {"name": "k_eff", "unit": "1", "sigma_field": "sigma_k"},
        ],
        "required_solvers": ["openmc_eigenvalue"],
        "required_request_fields": ["control_banks"],
        "default_objectives": [
            {"metric": "rod_position", "direction": "maximize"},
            {"metric": "k_eff", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "mwt_vs_enrichment": {
        "preset_id": "mwt_vs_enrichment",
        "title": "Calculated MWt bound versus enrichment",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("enrichment_wt_pct", "enrichment_wt_pct", "wt%", lower_bound=0.0, upper_bound=99.0),
        ],
        "metrics": [
            {"name": "mwt", "unit": "MWt", "sigma_field": "sigma_mwt"},
        ],
        "required_solvers": ["openmc_eigenvalue", "full_core_3d_th", "mwt_bounds"],
        "required_request_fields": ["th_inputs", "mwt_selection"],
        "default_objectives": [
            {"metric": "mwt", "direction": "maximize"},
            {"metric": "enrichment_wt_pct", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "max_power_vs_core_size": {
        "preset_id": "max_power_vs_core_size",
        "title": "Calculated maximum power versus core size",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("active_height_cm", "active_height_cm", "cm", lower_bound=0.0),
        ],
        "metrics": [
            {"name": "max_power_mwt", "unit": "MWt", "sigma_field": "sigma_max_power_mwt"},
        ],
        "required_solvers": ["openmc_eigenvalue", "full_core_3d_th", "mwt_bounds"],
        "required_request_fields": ["th_inputs", "mwt_selection"],
        "default_objectives": [
            {"metric": "max_power_mwt", "direction": "maximize"},
            {"metric": "active_height_cm", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "dnbr_peak_temp_vs_power": {
        "preset_id": "dnbr_peak_temp_vs_power",
        "title": "DNBR and peak temperature versus core thermal power",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("thermal_power_mwt", "thermal_power_W", "MWt", lower_bound=0.0),
        ],
        "metrics": [
            {"name": "mdnbr", "unit": "1", "sigma_field": "sigma_mdnbr"},
            {"name": "peak_fuel_temperature_K", "unit": "K", "sigma_field": "sigma_peak_fuel_temperature_K"},
        ],
        "required_solvers": ["openmc_eigenvalue", "full_core_3d_th"],
        "required_request_fields": ["th_inputs"],
        "default_objectives": [
            {"metric": "mdnbr", "direction": "maximize"},
            {"metric": "peak_fuel_temperature_K", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "void_worth_vs_moderator_ratio": {
        "preset_id": "void_worth_vs_moderator_ratio",
        "title": "Coolant void worth versus moderator-to-fuel ratio",
        "enabled": True,
        "status": "enabled",
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("pitch_cm", "pitch_cm", "cm", lower_bound=0.0),
        ],
        "metrics": [
            {"name": "void_worth_dk_over_k", "unit": "dk/k", "sigma_field": "sigma_void_worth_dk_over_k"},
            {"name": "moderator_to_fuel_ratio", "unit": "1", "sigma_field": "sigma_moderator_to_fuel_ratio"},
        ],
        "required_solvers": ["openmc_eigenvalue", "reactivity_coefficients"],
        "default_objectives": [
            {"metric": "void_worth_dk_over_k", "direction": "maximize"},
            {"metric": "moderator_to_fuel_ratio", "direction": "minimize"},
        ],
        "live_evaluation": True,
        "surrogate_used": False,
    },
    "lifetime_vs_enrichment": {
        "preset_id": "lifetime_vs_enrichment",
        "title": "Cycle lifetime versus enrichment",
        "enabled": False,
        "status": "disabled",
        "reason": DISABLED_LIFETIME_REASON,
        "dimensionality": "x_vs_y",
        "axes": [
            _axis("enrichment_wt_pct", "enrichment_wt_pct", "wt%", lower_bound=0.0, upper_bound=99.0),
        ],
        "metrics": [
            {"name": "lifetime", "unit": "d"},
        ],
        "required_solvers": ["depletion"],
        "live_evaluation": False,
        "surrogate_used": False,
        "execution_refused": True,
    },
}


def list_presets() -> dict[str, Any]:
    presets = [dict(_PRESETS[preset_id]) for preset_id in PRESET_IDS]
    return {
        "presets": presets,
        "preset_count": len(presets),
        "enabled_count": sum(1 for item in presets if item["enabled"] is True),
        "disabled_count": sum(1 for item in presets if item["enabled"] is False),
    }


def get_preset(preset_id: str) -> dict[str, Any]:
    if preset_id not in _PRESETS:
        raise TradeStudyError(
            "unknown_preset",
            f"Unknown trade-study preset {preset_id!r}.",
            {"preset_id": preset_id, "known_presets": list(PRESET_IDS)},
        )
    return dict(_PRESETS[preset_id])


def refuse_if_disabled(preset_id: str) -> dict[str, Any]:
    preset = get_preset(preset_id)
    if preset.get("enabled") is False or preset.get("status") == "disabled":
        raise TradeStudyError(
            "preset_disabled",
            f"Preset {preset_id!r} is disabled: {preset.get('reason', DISABLED_LIFETIME_REASON)}.",
            {
                "preset_id": preset_id,
                "enabled": False,
                "status": "disabled",
                "reason": preset.get("reason", DISABLED_LIFETIME_REASON),
            },
        )
    return preset
