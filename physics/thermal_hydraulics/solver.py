"""Full-core 3D thermal-hydraulics solver (M4-T13).

Assembles the existing M4-T03 through M4-T12 modules. Correlations are not
reimplemented. Each channel is solved with the regime that matches its coolant
and flow state. Validity flags, including the M4-T09 unvalidated loop-solver
flag, propagate to th_summary.usable_for_final_margins.

Numerical settings reused from earlier tickets (not physics values):
- Parallel-channel bisection relative_tolerance 1e-10 and max_iterations 200
  from M4-T05 solve_parallel_channel_flow.
- Single-phase pressure_drop_passes 3 from M4-T05 / M4-T06.
Radial-conduction node counts, temperature tolerance and iteration cap, and
MCPR CPR tolerance, iteration cap and scale cap, remain caller-declared as in
M4-T10 and M4-T11. Nothing is defaulted.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import (
    SourceCoefficientsUnavailableError,
    ValidityFlag,
)
from physics.models.depletion_ready import (
    parse_solver_adapter_slot,
    reserved_cfd_solver_registered,
    reserved_slot_contains_placeholder_solver,
    reserved_solver_adapter_ids,
    resolve_cfd_ignore_toggle,
)
from physics.thermal_hydraulics.chf import (
    BWR_TYPES,
    FLOW_VERTICAL_DOWN,
    FLOW_VERTICAL_UP,
    core_mcpr,
    evaluate_pin_dnbr,
)
from physics.thermal_hydraulics.conduction import (
    ConductionError,
    RadialConductionResult,
    solve_pin_radial_conduction,
    solve_triso_multilayer_conduction,
)
from physics.thermal_hydraulics.coolant_properties import (
    UnknownCoolantError,
    evaluate_coolant_state,
    resolve_coolant_id,
)
from physics.thermal_hydraulics.forced_convection import (
    channel_geometry_from_mesh,
    solve_channel_single_phase,
)
from physics.thermal_hydraulics.friction import (
    DEFAULT_GRAVITY_DIRECTION,
    STANDARD_GRAVITY_M_S2,
    ChannelPressureDrop,
    FrictionInputError,
    channel_is_vertical_to_gravity,
    elevation_scale_factor,
    form_loss_pressure_drop_Pa,
    normalize_gravity_direction,
    solve_parallel_channel_flow,
    validate_inclination_from_vertical_deg,
)
from physics.thermal_hydraulics.gas_regime import solve_gas_channel
from physics.thermal_hydraulics.inputs import MissingTHInputError, require_natural_circulation_loop
from physics.thermal_hydraulics.limits import (
    DEFAULT_ACTIVE_TIER,
    ThermalLimitError,
    evaluate_dnbr_mcpr_margin,
    evaluate_material_tier,
    margins_from_radial_conduction,
    select_active_tier,
)
from physics.thermal_hydraulics.liquid_metal import (
    LIQUID_METAL_COOLANTS,
    solve_channel_liquid_metal,
)
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.molten_salt import solve_molten_salt_channel
from physics.thermal_hydraulics.natural_circulation import (
    UNVALIDATED_LOOP_SOLVER_FLAG,
    NaturalCirculationInputError,
    NaturalCirculationUnavailableError,
    distribute_parallel_core_channels,
    evaluate_mixed_convection,
    solve_natural_circulation_from_design,
)
from physics.thermal_hydraulics.pebble_bed_th import solve_pebble_bed_thermal_hydraulics
from physics.thermal_hydraulics.power_mapping import MappedPowerField
from physics.thermal_hydraulics.two_phase import solve_channel_boiling

WATER_COOLANTS = frozenset({"H2O", "D2O"})
GAS_COOLANTS = frozenset({"He", "CO2"})
SALT_COOLANTS = frozenset({"FLiBe", "FLiNaK", "FLiBe-UF4"})
BLOCKED_SALT_ALIASES = frozenset(
    {"flibe-uf4", "flibeuf4", "flibe_uf4", "fuel.flibe_uf4", "flibe-uf4 fuel salt"}
)

REGIME_FORCED = "forced_convection"
REGIME_NATURAL_MIXED = "natural_mixed_circulation"
REGIME_TWO_PHASE = "two_phase_boiling"
REGIME_LIQUID_METAL = "liquid_metal"
REGIME_GAS = "gas"
REGIME_MOLTEN_SALT = "molten_salt"
REGIME_PEBBLE = "pebble_bed"

FLOW_IMPOSED = "imposed"
FLOW_NATURAL = "natural"
FLOW_MIXED = "mixed"

# M4-T05 numerical settings reused unchanged.
FLOW_RELATIVE_TOLERANCE = 1e-10
FLOW_MAX_ITERATIONS = 200
PRESSURE_DROP_PASSES = 3

ProgressCallback = Callable[[str, int, int, Mapping[str, Any]], None]


class THSolverError(ValueError):
    """Raised when the full-core TH solve cannot start without inventing inputs."""


class THSolverCancelled(Exception):
    """Raised when a TH run is cancelled."""


class THSolverPaused(Exception):
    """Raised when a TH run pauses at a channel checkpoint."""

    def __init__(self, completed_channels: int, total_channels: int, state: dict[str, Any]):
        super().__init__(f"TH solve paused after {completed_channels}/{total_channels} channels")
        self.completed_channels = completed_channels
        self.total_channels = total_channels
        self.state = dict(state)


@dataclass
class THSolveInputs:
    """Explicit inputs for one full-core TH solve. Missing required fields raise."""

    inlet_temperature_K: float
    inlet_pressure_Pa: float
    flow_mode: str = FLOW_IMPOSED
    total_mass_flow_kg_s: float | None = None
    coolant_id: str | None = None
    channel_coolant_ids: Mapping[str, str] = field(default_factory=dict)
    channel_inlet_temperature_K: Mapping[str, float] = field(default_factory=dict)
    channel_inlet_pressure_Pa: Mapping[str, float] = field(default_factory=dict)
    form_losses: Sequence[Mapping[str, Any]] | None = None
    relative_roughness: float | None = None
    clad_conductivity_model_id: str | None = None
    clad_inner_radius_m: float | None = None
    clad_outer_radius_m: float | None = None
    fuel_outer_radius_m: float | None = None
    fuel_material_id: str | None = None
    clad_material_id: str | None = None
    coolant_material_id: str | None = None
    structure_material_id: str | None = None
    structure_temperature_K: float | None = None
    porosity: float | None = None
    burnup_MWd_kgU: float | None = None
    irradiated: bool | None = None
    fabrication_temp_K: float | None = None
    gap_pressure_MPa: float | None = None
    n_fuel_nodes: int | None = None
    n_clad_nodes: int | None = None
    conduction_temperature_tolerance_K: float | None = None
    conduction_max_iterations: int | None = None
    design: Mapping[str, Any] | None = None
    reactor_type: str | None = None
    flow_orientation: str = FLOW_VERTICAL_UP
    dnbr_limit_id: str | None = None
    mcpr_limit_id: str | None = None
    cpr_tolerance: float | None = None
    cpr_max_iterations: int | None = None
    cpr_scale_max: float | None = None
    active_tier: str | None = None
    accuracy_tier: str = "screening"
    loop_segment_states: Mapping[str, Mapping[str, Any]] | None = None
    pump_pressure_rise_Pa: float | None = None
    salt_wall_boundary: str | None = None
    pebble_mass_flow_kg_s: float | None = None
    triso_layers: Sequence[Mapping[str, Any]] | None = None
    gravity_direction: Sequence[float] = DEFAULT_GRAVITY_DIRECTION
    inclination_from_vertical_deg: float = 0.0
    channel_inclination_from_vertical_deg: Mapping[str, float] = field(default_factory=dict)
    cfd_ignore_toggle: bool | None = None
    solver_adapter: Mapping[str, Any] | None = None


@dataclass
class ChannelSolveRecord:
    channel_id: str
    coolant_id: str
    regimes: tuple[str, ...]
    mass_flow_kg_s: float
    cells: list[dict[str, Any]]
    pressure_drop: ChannelPressureDrop | None
    usable_for_final_margins: bool
    reasons: list[str]
    flags: list[dict[str, Any]]
    notes: list[str]
    raw: dict[str, Any]


@dataclass
class FullCoreTHResult:
    th_summary: dict[str, Any]
    plot_data: dict[str, Any]
    channels: tuple[ChannelSolveRecord, ...]
    usable_for_final_margins: bool
    accuracy_tier: str
    provenance: dict[str, Any]

    def as_dict(self) -> dict[str, Any]:
        return {
            "th_summary": self.th_summary,
            "plot_data": self.plot_data,
            "usable_for_final_margins": self.usable_for_final_margins,
            "accuracy_tier": self.accuracy_tier,
            "provenance": self.provenance,
        }


def canonical_coolant_id(coolant_id: str) -> str:
    """Resolve a coolant identifier, keeping FLiBe-UF4 as a blocked salt ID."""
    key = str(coolant_id).strip().lower()
    if key in BLOCKED_SALT_ALIASES or str(coolant_id).strip() == "FLiBe-UF4":
        return "FLiBe-UF4"
    return resolve_coolant_id(coolant_id)


def coolant_family(coolant_id: str) -> str:
    cid = canonical_coolant_id(coolant_id)
    if cid in WATER_COOLANTS:
        return "water"
    if cid in LIQUID_METAL_COOLANTS:
        return "liquid_metal"
    if cid in GAS_COOLANTS:
        return "gas"
    if cid in SALT_COOLANTS:
        return "molten_salt"
    raise UnknownCoolantError(f"unsupported coolant {coolant_id!r}")


def _omit_none(value: Any) -> Any:
    """Drop None entries so result payloads never carry placeholder nulls."""
    if isinstance(value, Mapping):
        return {k: _omit_none(v) for k, v in value.items() if v is not None}
    if isinstance(value, list):
        return [_omit_none(v) for v in value]
    if isinstance(value, tuple):
        return [_omit_none(v) for v in value]
    return value


def _flag_dicts(flags: Sequence[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in flags:
        if hasattr(item, "as_dict"):
            out.append(item.as_dict())
        elif isinstance(item, Mapping):
            out.append(dict(item))
    return out


def _channel_ids(mesh: THMesh) -> list[str]:
    return [col.channel_id for col in mesh.columns]


def _is_pebble_mesh(mesh: THMesh) -> bool:
    return mesh.archetype == "pebble_bed" or any(
        col.geometry_type == "pebble_bed" for col in mesh.columns
    )


def _coolant_for_channel(inputs: THSolveInputs, channel_id: str) -> str:
    if channel_id in inputs.channel_coolant_ids:
        return canonical_coolant_id(inputs.channel_coolant_ids[channel_id])
    if inputs.coolant_id:
        return canonical_coolant_id(inputs.coolant_id)
    if inputs.design is not None:
        th = inputs.design.get("thermal_hydraulics")
        if isinstance(th, Mapping) and th.get("coolant_material_id"):
            return canonical_coolant_id(str(th["coolant_material_id"]))
        cfg = inputs.design.get("archetype_config")
        if isinstance(cfg, Mapping) and cfg.get("coolant_material_id"):
            return canonical_coolant_id(str(cfg["coolant_material_id"]))
    raise THSolverError(
        f"coolant_id is required for channel {channel_id!r}; nothing is defaulted"
    )


def _inlet_t(inputs: THSolveInputs, channel_id: str) -> float:
    if channel_id in inputs.channel_inlet_temperature_K:
        return float(inputs.channel_inlet_temperature_K[channel_id])
    return float(inputs.inlet_temperature_K)


def _inlet_p(inputs: THSolveInputs, channel_id: str) -> float:
    if channel_id in inputs.channel_inlet_pressure_Pa:
        return float(inputs.channel_inlet_pressure_Pa[channel_id])
    return float(inputs.inlet_pressure_Pa)


def _validated_gravity(
    inputs: THSolveInputs,
) -> tuple[tuple[float, float, float], float]:
    try:
        gravity = normalize_gravity_direction(inputs.gravity_direction)
        inclination = validate_inclination_from_vertical_deg(inputs.inclination_from_vertical_deg)
        for channel_id, angle in inputs.channel_inclination_from_vertical_deg.items():
            validate_inclination_from_vertical_deg(angle)
            if not str(channel_id):
                raise FrictionInputError(
                    "channel_inclination_from_vertical_deg keys must be channel ids"
                )
    except FrictionInputError as exc:
        raise THSolverError(str(exc)) from exc
    return gravity, inclination


def _channel_inclination_deg(inputs: THSolveInputs, channel_id: str) -> float:
    if channel_id in inputs.channel_inclination_from_vertical_deg:
        return validate_inclination_from_vertical_deg(
            inputs.channel_inclination_from_vertical_deg[channel_id]
        )
    return validate_inclination_from_vertical_deg(inputs.inclination_from_vertical_deg)


def _channel_elevation_scale(inputs: THSolveInputs, channel_id: str) -> float:
    gravity, _core_inclination = _validated_gravity(inputs)
    return elevation_scale_factor(gravity, _channel_inclination_deg(inputs, channel_id))


def _channel_is_vertical(inputs: THSolveInputs, channel_id: str) -> bool:
    gravity, _core_inclination = _validated_gravity(inputs)
    return channel_is_vertical_to_gravity(gravity, _channel_inclination_deg(inputs, channel_id))


def _flag_nonvertical_channel(
    channel_id: str,
    inputs: THSolveInputs,
    regimes: Sequence[str],
    reasons: list[str],
    flags: list[dict[str, Any]],
    notes: list[str],
) -> bool:
    """Flag vertical-only correlations on a non-vertical channel. No substitute physics."""
    if _channel_is_vertical(inputs, channel_id):
        return True
    inclination = _channel_inclination_deg(inputs, channel_id)
    scale = _channel_elevation_scale(inputs, channel_id)
    usable = True
    vertical_only = []
    if REGIME_TWO_PHASE in regimes:
        vertical_only.append("TP-CHEXAL-LELLOUCHE-1992-VOID")
    if REGIME_NATURAL_MIXED in regimes:
        vertical_only.append("NC-CHURCHILL-CHU-1975")
    if REGIME_FORCED in regimes or REGIME_TWO_PHASE in regimes:
        # Groeneveld K7 for non-vertical-upward flow needs friction_factor and
        # void_fraction, which this assembler does not invent. Flag instead.
        vertical_only.append("CHF-K7-FLOW-ORIENTATION")
    if not vertical_only:
        notes.append(
            f"{channel_id}: non-vertical channel inclination {inclination} deg; "
            f"elevation_scale={scale}"
        )
        return True
    reason = (
        f"{channel_id}: non-vertical channel (inclination_from_vertical_deg={inclination}, "
        f"elevation_scale={scale}); {', '.join(vertical_only)} "
        "validated for vertical flow only; no horizontal two-phase or tilted-channel "
        "substitute correlation is applied"
    )
    reasons.append(reason)
    notes.append(reason)
    flags.append(
        {
            "flag": "out_of_validity_range",
            "correlation": vertical_only[0],
            "variable": "orientation",
            "value": inclination,
            "valid_range": "vertical flow",
            "reason": reason,
        }
    )
    usable = False
    return usable


def _require_positive(name: str, value: float | None) -> float:
    if value is None:
        raise THSolverError(f"{name} is required; nothing is defaulted")
    number = float(value)
    if number <= 0.0:
        raise THSolverError(f"{name} must be positive, got {number}")
    return number


def _channel_heated_length_m(mesh: THMesh, channel_id: str) -> float:
    cells = [c for c in mesh.cells if c.channel_id == channel_id and c.is_fuel_zone]
    if not cells:
        cells = [c for c in mesh.cells if c.channel_id == channel_id]
    return float(sum(c.dz_m for c in cells))


def _geometry_for_channel(mesh: THMesh, channel_id: str) -> str:
    col = mesh.column_by_id()[channel_id]
    if col.geometry_type in {"pin_lattice_square", "pin_lattice_hexagonal"}:
        return "rod_bundle"
    if "pin_arrangement" in col.extra:
        return "rod_bundle"
    return "tube"


def _boiling_pressure_drop(
    channel_id: str,
    mass_flow_kg_s: float,
    flow_area_m2: float,
    boiling: Any,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
) -> ChannelPressureDrop | None:
    zones = list(boiling.details.get("zones") or [])
    if not zones:
        return None
    d_fric = 0.0
    d_grav = 0.0
    missing = False
    rho_in = None
    rho_out = None
    for zone in zones:
        if zone.get("dp_fric_Pa") is None:
            # Subcooled pre-OSV zones (flow quality 0.0) must contribute single-phase
            # friction. A missing term is incomplete, including those zones.
            # Subcooled post-OSV zones already refuse two-phase friction.
            missing = True
        if zone.get("dp_fric_Pa") is not None:
            d_fric += float(zone["dp_fric_Pa"])
        if zone.get("dp_grav_Pa") is None:
            missing = True
        else:
            d_grav += float(zone["dp_grav_Pa"])
        rho_m = zone.get("mixture_density_kg_m3")
        if rho_m is not None:
            if rho_in is None:
                rho_in = float(rho_m)
            rho_out = float(rho_m)
        elif zone.get("flow_quality") not in (0.0, None):
            missing = True
    flags: list[ValidityFlag] = list(boiling.flags)
    notes = [
        "two-phase channel pressure drop assembled from M4-T08 Friedel and void-weighted elevation terms",
        (
            "subcooled single-phase zones before onset of significant void contribute "
            "single-phase friction pressure drop"
        ),
        (
            "two-phase acceleration pressure drop uses MIT OCW 22.06 Fall 2010 Eq. (2): "
            "dP_acc = G^2 (1/rho_m,out - 1/rho_m,in), with rho_m = alpha rho_v + (1-alpha) rho_l "
            "from the M4-T08 void-weighted density"
        ),
        (
            "acceleration uses the first and last zone-midpoint mixture densities, "
            "not the channel inlet and outlet states"
        ),
        (
            "declared form losses, including outlet losses, use the inlet-zone mixture density"
        ),
    ]
    usable = bool(boiling.usable_for_final_margins) and not missing
    g = mass_flow_kg_s / flow_area_m2
    d_acc = 0.0
    if rho_in is None or rho_out is None:
        missing = True
        notes.append(
            "two-phase acceleration pressure drop refused because a boiling-zone mixture density is missing"
        )
    else:
        d_acc = g * g * (1.0 / rho_out - 1.0 / rho_in)
    d_form = 0.0
    if form_losses is None:
        missing = True
        notes.append(
            "declared channel form losses were not passed into the boiling pressure drop; "
            "form losses are unsupported for this boiling channel and not usable for final margins"
        )
    elif form_losses:
        rho_form = rho_in if rho_in is not None else rho_out
        if rho_form is None:
            missing = True
            notes.append(
                "declared form losses are unsupported because no boiling-zone mixture density is available"
            )
        else:
            form = form_loss_pressure_drop_Pa(g, rho_form, losses=list(form_losses))
            d_form = form.pressure_drop_Pa
            notes.append(
                "two-phase form loss uses MIT OCW 22.06 Fall 2010 Eq. (5): "
                "dP_form = K G^2 / (2 rho_m), with the inlet-zone void-weighted mixture density"
            )
            notes.extend(form.notes)
    if missing:
        usable = False
        notes.append(
            "one or more boiling zones refused two-phase pressure drop; "
            "the incomplete sum is not usable for final margins"
        )
    return ChannelPressureDrop(
        channel_id=channel_id,
        mass_flow_kg_s=mass_flow_kg_s,
        mass_flux=g,
        dP_fric_Pa=d_fric,
        dP_form_Pa=d_form,
        dP_grav_Pa=d_grav,
        dP_acc_Pa=d_acc,
        dP_total_Pa=d_fric + d_form + d_grav + d_acc,
        segment_reynolds=(),
        segment_friction_factors=(),
        friction_correlations=("B-FRIEDEL-1979",),
        flags=tuple(flags),
        notes=tuple(notes),
        upstream_usable_for_final_margins=usable,
    )


def _cells_from_single_phase(result: Any) -> list[dict[str, Any]]:
    cells = []
    for cell in result.cells:
        cells.append(
            {
                "axial_zone": cell.axial_zone,
                "T_coolant_K": cell.T_bulk_K,
                "T_clad_outer_K": cell.T_clad_outer_K,
                "T_clad_inner_K": cell.T_clad_inner_K,
                "T_fuel_K": None,
                "heat_flux_W_m2": cell.heat_flux_W_m2,
                "reynolds": cell.reynolds,
                "prandtl": cell.prandtl,
                "nusselt": cell.nusselt,
                "Q_W": cell.Q_W,
            }
        )
    return cells


def _cells_from_liquid_metal(result: Any) -> list[dict[str, Any]]:
    return _cells_from_single_phase(result)


def _cells_from_gas(result: Any) -> list[dict[str, Any]]:
    cells = []
    for cell in result.cells:
        cells.append(
            {
                "axial_zone": cell.axial_zone,
                "T_coolant_K": cell.T_bulk_K,
                "T_clad_outer_K": cell.T_wall_K,
                "T_clad_inner_K": None,
                "T_fuel_K": None,
                "heat_flux_W_m2": cell.heat_flux_W_m2,
                "reynolds": cell.reynolds,
                "prandtl": None,
                "nusselt": cell.nusselt,
                "Q_W": cell.Q_W,
            }
        )
    return cells


def _cells_from_salt(result: Any) -> list[dict[str, Any]]:
    cells = []
    for cell in result.cells:
        cells.append(
            {
                "axial_zone": cell.axial_zone,
                "T_coolant_K": cell.T_bulk_K,
                "T_clad_outer_K": cell.T_wall_K,
                "T_clad_inner_K": None,
                "T_fuel_K": None,
                "heat_flux_W_m2": None,
                "reynolds": cell.reynolds,
                "prandtl": None,
                "nusselt": cell.nusselt,
                "Q_W": cell.Q_W,
            }
        )
    return cells


def _cells_from_boiling(result: Any) -> list[dict[str, Any]]:
    cells = []
    for zone in result.zones:
        cells.append(
            {
                "axial_zone": zone.axial_zone,
                "T_coolant_K": zone.T_bulk_K,
                "T_clad_outer_K": zone.T_wall_K,
                "T_clad_inner_K": None,
                "T_fuel_K": None,
                "heat_flux_W_m2": zone.heat_flux_W_m2,
                "reynolds": None,
                "prandtl": None,
                "nusselt": None,
                "Q_W": None,
                "boiling_regime": zone.regime,
            }
        )
    return cells


def _apply_mixed_convection(
    mesh: THMesh,
    channel_id: str,
    coolant_id: str,
    cells: list[dict[str, Any]],
    inputs: THSolveInputs,
    reasons: list[str],
    flags: list[dict[str, Any]],
    notes: list[str],
) -> tuple[list[dict[str, Any]], bool]:
    usable = True
    geo = channel_geometry_from_mesh(mesh, channel_id)
    d_h = float(geo["hydraulic_diameter_m"])
    length = _channel_heated_length_m(mesh, channel_id)
    scale = _channel_elevation_scale(inputs, channel_id)
    assisting = scale >= 0.0 and inputs.flow_orientation != FLOW_VERTICAL_DOWN
    g_along = STANDARD_GRAVITY_M_S2 * abs(scale)
    geometry = _geometry_for_channel(mesh, channel_id)
    updated: list[dict[str, Any]] = []
    for cell in cells:
        row = dict(cell)
        t_b = row.get("T_coolant_K")
        t_w = row.get("T_clad_outer_K")
        re = row.get("reynolds")
        pr = row.get("prandtl")
        q_flux = row.get("heat_flux_W_m2")
        if None in (t_b, t_w, re, pr) or length <= 0.0:
            reasons.append(
                f"{channel_id} zone {row.get('axial_zone')}: mixed convection inputs incomplete"
            )
            usable = False
            updated.append(row)
            continue
        if pr is None:
            state = evaluate_coolant_state(coolant_id, float(t_b), _inlet_p(inputs, channel_id))
            pr = state.Pr
        if g_along <= 0.0:
            reasons.append(
                f"{channel_id} zone {row.get('axial_zone')}: along-channel gravity component is zero; "
                "Churchill-Chu natural convection is validated for vertical plates only"
            )
            usable = False
            updated.append(row)
            continue
        try:
            mixed = evaluate_mixed_convection(
                coolant_id=coolant_id,
                reynolds=float(re),
                prandtl=float(pr),
                wall_temperature_K=float(t_w),
                bulk_temperature_K=float(t_b),
                pressure_Pa=_inlet_p(inputs, channel_id),
                characteristic_length_m=length,
                hydraulic_diameter_m=d_h,
                assisting=assisting,
                geometry=geometry,
                pitch_over_diameter=geo.get("pitch_over_diameter"),
                lattice_type=geo.get("lattice_type"),
                gravity_m_s2=g_along,
            )
        except (
            MissingTHInputError,
            NaturalCirculationInputError,
            NaturalCirculationUnavailableError,
            SourceCoefficientsUnavailableError,
            UnknownCoolantError,
        ) as exc:
            reasons.append(f"{channel_id}: mixed convection unavailable ({exc})")
            usable = False
            updated.append(row)
            continue
        row["mixed_convection"] = mixed.as_dict()
        row["richardson"] = mixed.richardson
        row["nusselt"] = mixed.nusselt
        flags.extend(_flag_dicts(mixed.flags))
        notes.extend(mixed.notes)
        if not mixed.usable_for_final_margins:
            usable = False
            reasons.append(f"{channel_id}: mixed-convection result not usable for final margins")
        if mixed.regime != "forced" and q_flux is not None:
            state = evaluate_coolant_state(coolant_id, float(t_b), _inlet_p(inputs, channel_id))
            if state.k:
                h_conv = mixed.nusselt * state.k / d_h
                row["T_clad_outer_K"] = float(t_b) + float(q_flux) / h_conv
                row["heat_transfer_coefficient_W_m2K"] = h_conv
        updated.append(row)
    notes.append(
        "mixed-convection characteristic length is the M4-T03 channel heated length"
    )
    return updated, usable


def _solve_water_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    mass_flow_kg_s: float,
    inputs: THSolveInputs,
    coolant_id: str,
) -> ChannelSolveRecord:
    if inputs.clad_conductivity_model_id is None:
        raise THSolverError("clad_conductivity_model_id is required for water channels")
    if inputs.clad_inner_radius_m is None or inputs.clad_outer_radius_m is None:
        raise THSolverError("clad radii are required for water channels")
    geometry = _geometry_for_channel(mesh, channel_id)
    single = solve_channel_single_phase(
        mesh,
        power,
        channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=mass_flow_kg_s,
        inlet_temperature_K=_inlet_t(inputs, channel_id),
        inlet_pressure_Pa=_inlet_p(inputs, channel_id),
        clad_conductivity_model_id=inputs.clad_conductivity_model_id,
        clad_inner_radius_m=float(inputs.clad_inner_radius_m),
        clad_outer_radius_m=float(inputs.clad_outer_radius_m),
        geometry=geometry,
        relative_roughness=inputs.relative_roughness,
        form_losses=inputs.form_losses,
        pressure_drop_passes=PRESSURE_DROP_PASSES,
        elevation_scale=_channel_elevation_scale(inputs, channel_id),
    )
    regimes = [REGIME_FORCED]
    reasons = list(single.margin_usability_reasons)
    flags = _flag_dicts(single.flags)
    notes = list(single.notes)
    usable = bool(single.usable_for_final_margins)
    cells = _cells_from_single_phase(single)
    pressure_drop = single.pressure_drop
    raw: dict[str, Any] = {"single_phase": single.as_dict()}

    if not single.single_phase_liquid:
        regimes.append(REGIME_TWO_PHASE)
        if coolant_id != "H2O":
            usable = False
            reasons.append(
                f"{channel_id}: {coolant_id} boiling heat transfer is refused; "
                "B1, B2 and B3 apply to H2O only"
            )
        else:
            boiling = solve_channel_boiling(
                mesh,
                power,
                channel_id,
                coolant_id=coolant_id,
                mass_flow_kg_s=mass_flow_kg_s,
                inlet_temperature_K=_inlet_t(inputs, channel_id),
                inlet_pressure_Pa=_inlet_p(inputs, channel_id),
                geometry=geometry,
                relative_roughness=inputs.relative_roughness,
                elevation_scale=_channel_elevation_scale(inputs, channel_id),
                vertical=_channel_is_vertical(inputs, channel_id),
            )
            raw["boiling"] = boiling.as_dict()
            cells = _cells_from_boiling(boiling)
            flags.extend(_flag_dicts(boiling.flags))
            notes.extend(boiling.notes)
            if not boiling.usable_for_final_margins:
                usable = False
                reasons.append(f"{channel_id}: two-phase boiling result not usable for final margins")
            flow_area = mesh.column_by_id()[channel_id].flow_area_m2
            boiling_dp = _boiling_pressure_drop(
                channel_id,
                mass_flow_kg_s,
                flow_area,
                boiling,
                form_losses=inputs.form_losses,
            )
            if boiling_dp is not None:
                pressure_drop = boiling_dp
                if not boiling_dp.usable_for_final_margins:
                    usable = False

    if inputs.flow_mode in {FLOW_NATURAL, FLOW_MIXED}:
        regimes.append(REGIME_NATURAL_MIXED)
        cells, mixed_usable = _apply_mixed_convection(
            mesh, channel_id, coolant_id, cells, inputs, reasons, flags, notes
        )
        if not mixed_usable:
            usable = False

    return ChannelSolveRecord(
        channel_id=channel_id,
        coolant_id=coolant_id,
        regimes=tuple(dict.fromkeys(regimes)),
        mass_flow_kg_s=mass_flow_kg_s,
        cells=cells,
        pressure_drop=pressure_drop,
        usable_for_final_margins=usable,
        reasons=reasons,
        flags=flags,
        notes=notes,
        raw=raw,
    )


def _solve_liquid_metal_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    mass_flow_kg_s: float,
    inputs: THSolveInputs,
    coolant_id: str,
) -> ChannelSolveRecord:
    if inputs.clad_conductivity_model_id is None:
        raise THSolverError("clad_conductivity_model_id is required for liquid-metal channels")
    if inputs.clad_inner_radius_m is None or inputs.clad_outer_radius_m is None:
        raise THSolverError("clad radii are required for liquid-metal channels")
    result = solve_channel_liquid_metal(
        mesh,
        power,
        channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=mass_flow_kg_s,
        inlet_temperature_K=_inlet_t(inputs, channel_id),
        inlet_pressure_Pa=_inlet_p(inputs, channel_id),
        clad_conductivity_model_id=inputs.clad_conductivity_model_id,
        clad_inner_radius_m=float(inputs.clad_inner_radius_m),
        clad_outer_radius_m=float(inputs.clad_outer_radius_m),
        geometry=_geometry_for_channel(mesh, channel_id),
        relative_roughness=inputs.relative_roughness,
        form_losses=inputs.form_losses,
        pressure_drop_passes=PRESSURE_DROP_PASSES,
        elevation_scale=_channel_elevation_scale(inputs, channel_id),
    )
    regimes = [REGIME_LIQUID_METAL]
    reasons = list(result.margin_usability_reasons)
    flags = _flag_dicts(result.flags)
    notes = list(result.notes)
    usable = bool(result.usable_for_final_margins)
    cells = _cells_from_liquid_metal(result)
    if inputs.flow_mode in {FLOW_NATURAL, FLOW_MIXED}:
        regimes.append(REGIME_NATURAL_MIXED)
        cells, mixed_usable = _apply_mixed_convection(
            mesh, channel_id, coolant_id, cells, inputs, reasons, flags, notes
        )
        if not mixed_usable:
            usable = False
    return ChannelSolveRecord(
        channel_id=channel_id,
        coolant_id=coolant_id,
        regimes=tuple(regimes),
        mass_flow_kg_s=mass_flow_kg_s,
        cells=cells,
        pressure_drop=result.pressure_drop,
        usable_for_final_margins=usable,
        reasons=reasons,
        flags=flags,
        notes=notes,
        raw={"liquid_metal": result.as_dict()},
    )


def _solve_gas_channel_record(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    mass_flow_kg_s: float,
    inputs: THSolveInputs,
    coolant_id: str,
) -> ChannelSolveRecord:
    geometry = _geometry_for_channel(mesh, channel_id)
    geo = channel_geometry_from_mesh(mesh, channel_id)
    result = solve_gas_channel(
        mesh,
        power,
        channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=mass_flow_kg_s,
        inlet_temperature_K=_inlet_t(inputs, channel_id),
        inlet_pressure_Pa=_inlet_p(inputs, channel_id),
        geometry=geometry,
        pitch_over_diameter=geo.get("pitch_over_diameter"),
        lattice_type=geo.get("lattice_type"),
        relative_roughness=inputs.relative_roughness,
        form_losses=inputs.form_losses,
        elevation_scale=_channel_elevation_scale(inputs, channel_id),
    )
    regimes = [REGIME_GAS]
    reasons = list(result.margin_usability_reasons)
    flags = _flag_dicts(result.flags)
    notes = list(result.notes)
    usable = bool(result.usable_for_final_margins)
    cells = _cells_from_gas(result)
    if inputs.flow_mode in {FLOW_NATURAL, FLOW_MIXED}:
        regimes.append(REGIME_NATURAL_MIXED)
        # Gas cells do not store Pr; mixed convection fills it from M4-T04.
        for cell in cells:
            if cell.get("T_coolant_K") is not None and cell.get("prandtl") is None:
                state = evaluate_coolant_state(
                    coolant_id, float(cell["T_coolant_K"]), _inlet_p(inputs, channel_id)
                )
                cell["prandtl"] = state.Pr
        cells, mixed_usable = _apply_mixed_convection(
            mesh, channel_id, coolant_id, cells, inputs, reasons, flags, notes
        )
        if not mixed_usable:
            usable = False
    return ChannelSolveRecord(
        channel_id=channel_id,
        coolant_id=coolant_id,
        regimes=tuple(regimes),
        mass_flow_kg_s=mass_flow_kg_s,
        cells=cells,
        pressure_drop=result.pressure_drop,
        usable_for_final_margins=usable,
        reasons=reasons,
        flags=flags,
        notes=notes,
        raw={"gas": result.as_dict()},
    )


def _solve_salt_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    mass_flow_kg_s: float,
    inputs: THSolveInputs,
    coolant_id: str,
) -> ChannelSolveRecord:
    result = solve_molten_salt_channel(
        mesh,
        power,
        channel_id,
        coolant_id=coolant_id,
        mass_flow_kg_s=mass_flow_kg_s,
        inlet_temperature_K=_inlet_t(inputs, channel_id),
        inlet_pressure_Pa=_inlet_p(inputs, channel_id),
        relative_roughness=inputs.relative_roughness,
        form_losses=inputs.form_losses,
        wall_boundary=inputs.salt_wall_boundary,
        elevation_scale=_channel_elevation_scale(inputs, channel_id),
    )
    regimes = [REGIME_MOLTEN_SALT]
    reasons = list(result.margin_usability_reasons)
    flags = _flag_dicts(result.flags)
    notes = list(result.notes)
    usable = bool(result.usable_for_final_margins) and bool(result.available)
    if not result.available:
        reasons.append(result.unavailable_reason or f"{coolant_id} properties unavailable")
        notes.append("pure FLiBe values are not substituted")
    cells = _cells_from_salt(result)
    if result.available and inputs.flow_mode in {FLOW_NATURAL, FLOW_MIXED}:
        regimes.append(REGIME_NATURAL_MIXED)
        for cell in cells:
            if cell.get("T_coolant_K") is not None and cell.get("prandtl") is None:
                state = evaluate_coolant_state(
                    coolant_id, float(cell["T_coolant_K"]), _inlet_p(inputs, channel_id)
                )
                cell["prandtl"] = state.Pr
        cells, mixed_usable = _apply_mixed_convection(
            mesh, channel_id, coolant_id, cells, inputs, reasons, flags, notes
        )
        if not mixed_usable:
            usable = False
    return ChannelSolveRecord(
        channel_id=channel_id,
        coolant_id=coolant_id,
        regimes=tuple(regimes),
        mass_flow_kg_s=mass_flow_kg_s,
        cells=cells,
        pressure_drop=result.pressure_drop,
        usable_for_final_margins=usable,
        reasons=reasons,
        flags=flags,
        notes=notes,
        raw={"molten_salt": result.as_dict()},
    )


def _solve_one_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    mass_flow_kg_s: float,
    inputs: THSolveInputs,
) -> ChannelSolveRecord:
    coolant_id = _coolant_for_channel(inputs, channel_id)
    family = coolant_family(coolant_id)
    if family == "water":
        record = _solve_water_channel(mesh, power, channel_id, mass_flow_kg_s, inputs, coolant_id)
    elif family == "liquid_metal":
        record = _solve_liquid_metal_channel(
            mesh, power, channel_id, mass_flow_kg_s, inputs, coolant_id
        )
    elif family == "gas":
        record = _solve_gas_channel_record(
            mesh, power, channel_id, mass_flow_kg_s, inputs, coolant_id
        )
    else:
        record = _solve_salt_channel(mesh, power, channel_id, mass_flow_kg_s, inputs, coolant_id)
    orientation_usable = _flag_nonvertical_channel(
        channel_id,
        inputs,
        record.regimes,
        record.reasons,
        record.flags,
        record.notes,
    )
    if not orientation_usable:
        record.usable_for_final_margins = False
    return record


def _pressure_drop_function(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    inputs: THSolveInputs,
) -> Callable[[float], ChannelPressureDrop]:
    def _fn(mass_flow_kg_s: float) -> ChannelPressureDrop:
        record = _solve_one_channel(mesh, power, channel_id, mass_flow_kg_s, inputs)
        if record.pressure_drop is None:
            raise THSolverError(
                f"channel {channel_id!r} pressure drop is unavailable; "
                "declare form_losses and, for pipe channels, relative_roughness. "
                "Unavailable coolant properties or refused two-phase states are not "
                "replaced with another correlation"
            )
        return record.pressure_drop

    return _fn


def _distribute_flow(
    mesh: THMesh,
    power: MappedPowerField,
    channel_ids: Sequence[str],
    total_mass_flow_kg_s: float,
    inputs: THSolveInputs,
    *,
    natural: bool,
) -> tuple[dict[str, float], dict[str, Any], bool, list[str]]:
    reasons: list[str] = []
    usable = True
    if len(channel_ids) == 1:
        flows = {channel_ids[0]: float(total_mass_flow_kg_s)}
        return flows, {"method": "single_channel", "total_mass_flow_kg_s": total_mass_flow_kg_s}, True, reasons
    functions = [_pressure_drop_function(mesh, power, cid, inputs) for cid in channel_ids]
    if natural:
        dist = distribute_parallel_core_channels(channel_ids, functions, total_mass_flow_kg_s)
    else:
        dist = solve_parallel_channel_flow(
            channel_ids,
            functions,
            total_mass_flow_kg_s,
            relative_tolerance=FLOW_RELATIVE_TOLERANCE,
            max_iterations=FLOW_MAX_ITERATIONS,
        )
    if not dist.converged or not dist.usable_for_final_margins:
        usable = False
        reasons.append("parallel-channel flow distribution not usable for final margins")
    flows = dict(zip(dist.channel_ids, dist.mass_flow_kg_s, strict=True))
    return flows, dist.as_dict(), usable, reasons


def _resolve_total_flow(
    inputs: THSolveInputs,
) -> tuple[float, dict[str, Any] | None, bool, list[str]]:
    reasons: list[str] = []
    usable = True
    loop_payload = None
    if inputs.flow_mode == FLOW_IMPOSED:
        return _require_positive("total_mass_flow_kg_s", inputs.total_mass_flow_kg_s), None, True, reasons
    if inputs.design is None:
        raise MissingTHInputError(
            "natural_circulation_loop_balance",
            ["thermal_hydraulics.natural_circulation_loop"],
        )
    require_natural_circulation_loop(inputs.design)
    if inputs.loop_segment_states is None:
        raise THSolverError("loop_segment_states are required for natural or mixed circulation")
    coolant = inputs.coolant_id or next(iter(inputs.channel_coolant_ids.values()), None)
    if coolant is None:
        raise THSolverError("coolant_id is required for the natural-circulation loop solve")
    resolved = canonical_coolant_id(coolant)
    if resolved == "FLiBe-UF4":
        raise THSolverError(
            "FLiBe-UF4 natural-circulation properties are unavailable; pure FLiBe is not substituted"
        )
    pump = 0.0 if inputs.flow_mode == FLOW_NATURAL else inputs.pump_pressure_rise_Pa
    if inputs.flow_mode == FLOW_MIXED and pump is None:
        raise THSolverError("pump_pressure_rise_Pa is required for mixed circulation")
    loop = solve_natural_circulation_from_design(
        inputs.design,
        inputs.loop_segment_states,
        coolant_id=resolved,
        pressure_Pa=float(inputs.inlet_pressure_Pa),
        pump_pressure_rise_Pa=float(pump or 0.0),
        gravity_direction=inputs.gravity_direction,
        inclination_from_vertical_deg=inputs.inclination_from_vertical_deg,
    )
    loop_payload = loop.as_dict()
    # Copy the M4-T09 loop-solver fence. The 29 December 2026 approved Annex 13
    # scoped criterion may lift unvalidated_loop_solver only inside that scope.
    unvalidated = bool(loop.unvalidated_loop_solver)
    usable = bool(loop.usable_for_final_margins) and not unvalidated
    if unvalidated:
        reasons.append(UNVALIDATED_LOOP_SOLVER_FLAG)
        reasons.append(
            "unvalidated loop solver: the approved Annex 13 scoped criterion is not "
            "satisfied or the loop is outside the approved scope"
        )
    if not loop.usable_for_final_margins:
        usable = False
    if not loop.converged:
        reasons.append("natural-circulation loop solve did not converge")
    return float(loop.mass_flow_kg_s), loop_payload, usable, reasons


def _apply_radial_conduction(
    mesh: THMesh,
    power: MappedPowerField,
    records: list[ChannelSolveRecord],
    inputs: THSolveInputs,
    reasons: list[str],
) -> tuple[list[dict[str, Any]], bool]:
    conduction_rows: list[dict[str, Any]] = []
    usable = True
    required = (
        inputs.fuel_outer_radius_m,
        inputs.clad_inner_radius_m,
        inputs.clad_outer_radius_m,
        inputs.fuel_material_id,
        inputs.clad_material_id,
        inputs.porosity,
        inputs.burnup_MWd_kgU,
        inputs.irradiated,
        inputs.fabrication_temp_K,
        inputs.n_fuel_nodes,
        inputs.n_clad_nodes,
        inputs.conduction_temperature_tolerance_K,
        inputs.conduction_max_iterations,
    )
    pin_channels = [
        rec
        for rec in records
        if mesh.column_by_id()[rec.channel_id].geometry_type
        in {"pin_lattice_square", "pin_lattice_hexagonal"}
        or "pin_arrangement" in mesh.column_by_id()[rec.channel_id].extra
    ]
    if not pin_channels:
        return conduction_rows, True
    if any(item is None for item in required):
        reasons.append(
            "radial fuel/clad conduction inputs incomplete; fuel temperatures unavailable"
        )
        return conduction_rows, False
    lookup = power.cell_lookup()
    for rec in pin_channels:
        for cell in rec.cells:
            t_co = cell.get("T_clad_outer_K")
            mapped = lookup.get((rec.channel_id, int(cell["axial_zone"])))
            if t_co is None or mapped is None:
                usable = False
                reasons.append(
                    f"{rec.channel_id} zone {cell['axial_zone']}: clad outer temperature unavailable for conduction"
                )
                continue
            try:
                cond = solve_pin_radial_conduction(
                    fuel_outer_radius_m=float(inputs.fuel_outer_radius_m),
                    clad_inner_radius_m=float(inputs.clad_inner_radius_m),
                    clad_outer_radius_m=float(inputs.clad_outer_radius_m),
                    linear_heat_W_m=float(mapped.q_prime_kW_m) * 1000.0,
                    clad_outer_temp_K=float(t_co),
                    fuel_material_id=str(inputs.fuel_material_id),
                    clad_material_id=str(inputs.clad_material_id),
                    porosity=float(inputs.porosity),
                    burnup_MWd_kgU=float(inputs.burnup_MWd_kgU),
                    irradiated=bool(inputs.irradiated),
                    fabrication_temp_K=float(inputs.fabrication_temp_K),
                    n_fuel_nodes=int(inputs.n_fuel_nodes),
                    n_clad_nodes=int(inputs.n_clad_nodes),
                    temperature_tolerance_K=float(inputs.conduction_temperature_tolerance_K),
                    max_iterations=int(inputs.conduction_max_iterations),
                    design=inputs.design,
                    gap_pressure_MPa=inputs.gap_pressure_MPa,
                )
            except (MissingTHInputError, ConductionError, SourceCoefficientsUnavailableError) as exc:
                usable = False
                reasons.append(
                    f"{rec.channel_id} zone {cell['axial_zone']}: radial conduction unavailable ({exc})"
                )
                continue
            cell["T_fuel_K"] = cond.fuel_center_K
            cell["T_fuel_surface_K"] = cond.fuel_surface_K
            cell["T_clad_inner_K"] = cond.clad_inner_K
            cell["conduction"] = cond.as_dict()
            conduction_rows.append(
                {
                    "channel_id": rec.channel_id,
                    "axial_zone": cell["axial_zone"],
                    "r_m": list(cond.r_m),
                    "temp_K": list(cond.temp_K),
                    "fuel_center_K": cond.fuel_center_K,
                    "clad_outer_K": cond.clad_outer_K,
                }
            )
            if not cond.usable_for_final_margins:
                usable = False
                reasons.append(
                    f"{rec.channel_id} zone {cell['axial_zone']}: radial conduction not usable for final margins"
                )
    return conduction_rows, usable


def _apply_triso_conduction(
    records: list[ChannelSolveRecord],
    inputs: THSolveInputs,
    reasons: list[str],
) -> bool:
    if not inputs.triso_layers:
        return True
    usable = True
    for rec in records:
        for cell in rec.cells:
            t_s = cell.get("T_clad_outer_K") or cell.get("T_pebble_surface_K")
            q = cell.get("Q_W")
            if t_s is None or q is None:
                continue
            layer = dict(inputs.triso_layers[0]) if len(inputs.triso_layers) == 1 else None
            if layer is None:
                usable = False
                reasons.append(
                    f"{rec.channel_id}: TRISO conduction requires one explicit layer-geometry record"
                )
                continue
            try:
                result = solve_triso_multilayer_conduction(
                    kernel_radius_m=float(layer["kernel_radius_m"]),
                    buffer_thickness_m=float(layer["buffer_thickness_m"]),
                    ipyc_thickness_m=float(layer["ipyc_thickness_m"]),
                    sic_thickness_m=float(layer["sic_thickness_m"]),
                    opyc_thickness_m=float(layer["opyc_thickness_m"]),
                    kernel_power_W=float(q),
                    outer_temp_K=float(t_s),
                    kernel_material_id=str(layer["kernel_material_id"]),
                    buffer_density_g_cm3=float(layer["buffer_density_g_cm3"]),
                    n_nodes_per_layer=int(layer["n_nodes_per_layer"]),
                    temperature_tolerance_K=float(layer["temperature_tolerance_K"]),
                    max_iterations=int(layer["max_iterations"]),
                    kernel_porosity=layer.get("kernel_porosity"),
                    kernel_burnup_MWd_kgU=layer.get("kernel_burnup_MWd_kgU"),
                    kernel_irradiated=layer.get("kernel_irradiated"),
                )
            except (MissingTHInputError, ConductionError, KeyError, TypeError, ValueError) as exc:
                usable = False
                reasons.append(f"{rec.channel_id}: TRISO conduction unavailable ({exc})")
                continue
            cell["T_fuel_K"] = result.fuel_center_K
            cell["triso_conduction"] = result.as_dict()
            if not result.usable_for_final_margins:
                usable = False
    return usable


def _evaluate_chf(
    mesh: THMesh,
    power: MappedPowerField,
    records: Sequence[ChannelSolveRecord],
    inputs: THSolveInputs,
    reasons: list[str],
) -> tuple[dict[str, Any], bool]:
    usable = True
    water_records = [rec for rec in records if rec.coolant_id in WATER_COOLANTS]
    if not water_records:
        return {"mdnbr": None, "mcpr": None, "applicable": False}, True
    pins = []
    mdnbr = None
    mdnbr_channel = None
    flags: list[dict[str, Any]] = []
    notes: list[str] = []
    for rec in water_records:
        pin = evaluate_pin_dnbr(
            mesh,
            power,
            rec.channel_id,
            coolant_id=rec.coolant_id,
            mass_flow_kg_s=rec.mass_flow_kg_s,
            inlet_temperature_K=_inlet_t(inputs, rec.channel_id),
            inlet_pressure_Pa=_inlet_p(inputs, rec.channel_id),
            flow_orientation=inputs.flow_orientation,
            reactor_type=inputs.reactor_type,
        )
        pins.append(pin.as_dict())
        flags.extend(_flag_dicts(pin.flags))
        notes.extend(pin.notes)
        if not pin.usable_for_final_margins:
            usable = False
            reasons.append(f"{rec.channel_id}: DNBR not usable for final margins")
        if rec.coolant_id == "D2O":
            usable = False
            reasons.append(
                f"{rec.channel_id}: D2O CHF uses fluid-to-fluid scaling and is not usable for final margins"
            )
        if pin.mdnbr is not None and (mdnbr is None or pin.mdnbr < mdnbr):
            mdnbr = pin.mdnbr
            mdnbr_channel = rec.channel_id
    mcpr_payload = None
    mcpr = None
    if inputs.reactor_type in BWR_TYPES:
        if None in (inputs.cpr_tolerance, inputs.cpr_max_iterations, inputs.cpr_scale_max):
            raise THSolverError(
                "cpr_tolerance, cpr_max_iterations and cpr_scale_max are required for MCPR"
            )
        water_ids = {rec.channel_id for rec in water_records}
        # core_mcpr walks every mesh column; restrict to a water-only view by requiring
        # every column to be a water channel. Mixed cores evaluate CPR per water channel
        # through the same M4-T11 core_mcpr path only when the mesh is water-only.
        if water_ids == set(_channel_ids(mesh)):
            flows = {rec.channel_id: rec.mass_flow_kg_s for rec in water_records}
            coolant = water_records[0].coolant_id
            mcpr_payload = core_mcpr(
                mesh,
                power,
                coolant_id=coolant,
                mass_flow_by_channel=flows,
                inlet_temperature_K=float(inputs.inlet_temperature_K),
                inlet_pressure_Pa=float(inputs.inlet_pressure_Pa),
                reactor_type=str(inputs.reactor_type),
                cpr_tolerance=float(inputs.cpr_tolerance),
                cpr_max_iterations=int(inputs.cpr_max_iterations),
                cpr_scale_max=float(inputs.cpr_scale_max),
                flow_orientation=inputs.flow_orientation,
            )
            mcpr = mcpr_payload.get("mcpr")
            if not mcpr_payload.get("usable_for_final_margins"):
                usable = False
                reasons.append("MCPR not usable for final margins")
        else:
            usable = False
            reasons.append(
                "MCPR on a mixed-coolant mesh is evaluated only for water channels present; "
                "non-water channels have no approved MCPR path"
            )
    payload = {
        "applicable": True,
        "mdnbr": mdnbr,
        "mdnbr_channel_id": mdnbr_channel,
        "mcpr": mcpr,
        "pins": pins,
        "mcpr_result": mcpr_payload,
        "flags": flags,
        "notes": notes,
        "usable_for_final_margins": usable and mdnbr is not None,
    }
    if mdnbr is None:
        usable = False
        reasons.append("MDNBR unavailable")
    return payload, usable


def _evaluate_margins(
    records: Sequence[ChannelSolveRecord],
    chf: Mapping[str, Any],
    inputs: THSolveInputs,
    reasons: list[str],
) -> tuple[dict[str, Any], bool]:
    usable = True
    tier = select_active_tier(inputs.active_tier)
    fuel_max = None
    clad_max = None
    coolant_max = None
    coolant_min = None
    structure_t = inputs.structure_temperature_K
    for rec in records:
        for cell in rec.cells:
            if cell.get("T_fuel_K") is not None:
                fuel_max = cell["T_fuel_K"] if fuel_max is None else max(fuel_max, cell["T_fuel_K"])
            clad_candidates = [
                t for t in (cell.get("T_clad_inner_K"), cell.get("T_clad_outer_K")) if t is not None
            ]
            if clad_candidates:
                peak = max(clad_candidates)
                clad_max = peak if clad_max is None else max(clad_max, peak)
            if cell.get("T_coolant_K") is not None:
                t_c = float(cell["T_coolant_K"])
                coolant_max = t_c if coolant_max is None else max(coolant_max, t_c)
                coolant_min = t_c if coolant_min is None else min(coolant_min, t_c)
    margins: dict[str, Any] = {"active_tier": tier, "default_active_tier": DEFAULT_ACTIVE_TIER}
    pressure = float(inputs.inlet_pressure_Pa)
    if inputs.fuel_material_id and fuel_max is not None:
        try:
            margins["fuel"] = evaluate_material_tier(
                inputs.fuel_material_id, float(fuel_max), tier=tier, pressure_Pa=pressure
            )
            if not margins["fuel"]["usable_for_final_margins"]:
                usable = False
                reasons.append("fuel thermal-limit evaluation not usable for final margins")
        except (ThermalLimitError, MissingTHInputError, KeyError, ValueError) as exc:
            usable = False
            reasons.append(f"fuel thermal limits unavailable ({exc})")
    elif fuel_max is None:
        reasons.append("fuel temperature field unavailable for thermal-limit margins")
        usable = False
    if inputs.clad_material_id and clad_max is not None:
        try:
            margins["clad"] = evaluate_material_tier(
                inputs.clad_material_id, float(clad_max), tier=tier, pressure_Pa=pressure
            )
            if not margins["clad"]["usable_for_final_margins"]:
                usable = False
                reasons.append("clad thermal-limit evaluation not usable for final margins")
        except (ThermalLimitError, MissingTHInputError, KeyError, ValueError) as exc:
            usable = False
            reasons.append(f"clad thermal limits unavailable ({exc})")
    coolant_material = inputs.coolant_material_id
    if coolant_material is None and inputs.coolant_id:
        coolant_material = inputs.coolant_id
    if coolant_material and coolant_max is not None:
        try:
            margins["coolant"] = evaluate_material_tier(
                coolant_material, float(coolant_max), tier=tier, pressure_Pa=pressure
            )
            if coolant_min is not None:
                margins["coolant_min_temperature_K"] = coolant_min
            if not margins["coolant"]["usable_for_final_margins"]:
                usable = False
                reasons.append("coolant thermal-limit evaluation not usable for final margins")
        except (ThermalLimitError, MissingTHInputError, KeyError, ValueError) as exc:
            usable = False
            reasons.append(f"coolant thermal limits unavailable ({exc})")
    if inputs.structure_material_id:
        if structure_t is None:
            usable = False
            reasons.append(
                "structure temperature is unavailable: no structure heat path was declared"
            )
            margins["structure"] = {
                "available": False,
                "reason": "no structure heat path was declared",
            }
        else:
            margins["structure"] = evaluate_material_tier(
                inputs.structure_material_id,
                float(structure_t),
                tier=tier,
                pressure_Pa=pressure,
            )
            if not margins["structure"]["usable_for_final_margins"]:
                usable = False
    else:
        margins["structure"] = {
            "available": False,
            "reason": "structure_material_id was not declared",
        }
        reasons.append("structure temperature field unavailable: structure_material_id not declared")
        usable = False
    if chf.get("mdnbr") is not None and inputs.dnbr_limit_id:
        margins["dnbr"] = evaluate_dnbr_mcpr_margin(float(chf["mdnbr"]), inputs.dnbr_limit_id)
    if chf.get("mcpr") is not None and inputs.mcpr_limit_id:
        margins["mcpr"] = evaluate_dnbr_mcpr_margin(float(chf["mcpr"]), inputs.mcpr_limit_id)
    conduction_sample = None
    for rec in records:
        for cell in rec.cells:
            if cell.get("conduction") and inputs.fuel_material_id and inputs.clad_material_id:
                conduction_sample = cell["conduction"]
                break
        if conduction_sample is not None:
            break
    if conduction_sample is not None:
        # margins_from_radial_conduction needs the dataclass; reconstruct from stored fields.
        raw = conduction_sample
        rebuilt = RadialConductionResult(
            r_m=tuple(raw["r_m"]),
            temp_K=tuple(raw["temp_K"]),
            k_W_mK=tuple(raw["k_W_mK"]),
            fuel_center_K=raw["fuel_center_K"],
            fuel_surface_K=raw["fuel_surface_K"],
            clad_inner_K=raw["clad_inner_K"],
            clad_outer_K=raw["clad_outer_K"],
            gap_width_m=raw["gap_width_m"],
            gap=None,
            iterations=raw["iterations"],
            out_of_validity_range=raw["out_of_validity_range"],
            flags=(),
            usable_for_final_margins=raw["usable_for_final_margins"],
            notes=tuple(raw.get("notes") or ()),
        )
        margins["from_radial_conduction"] = margins_from_radial_conduction(
            rebuilt,
            fuel_material_id=str(inputs.fuel_material_id),
            clad_material_id=str(inputs.clad_material_id),
            tier=tier,
            pressure_Pa=pressure,
        )
        if not margins["from_radial_conduction"]["usable_for_final_margins"]:
            usable = False
    margins["usable_for_final_margins"] = usable
    return margins, usable


def _temperature_fields(
    records: Sequence[ChannelSolveRecord],
    inputs: THSolveInputs,
) -> dict[str, Any]:
    fuel = []
    clad = []
    coolant = []
    structure = []
    for rec in records:
        for cell in rec.cells:
            key = {
                "channel_id": rec.channel_id,
                "axial_zone": cell["axial_zone"],
            }
            if cell.get("T_fuel_K") is not None:
                fuel.append({**key, "T_K": cell["T_fuel_K"]})
            if cell.get("T_clad_outer_K") is not None:
                clad.append({**key, "T_K": cell["T_clad_outer_K"]})
            if cell.get("T_coolant_K") is not None:
                coolant.append({**key, "T_K": cell["T_coolant_K"]})
    if inputs.structure_temperature_K is not None:
        structure.append(
            {
                "source": "declared_structure_temperature_K",
                "T_K": float(inputs.structure_temperature_K),
            }
        )
    return {
        "fuel": fuel,
        "clad": clad,
        "coolant": coolant,
        "structure": structure,
    }


def _plot_data(
    mesh: THMesh,
    records: Sequence[ChannelSolveRecord],
    conduction_rows: Sequence[Mapping[str, Any]],
    margins: Mapping[str, Any],
    chf: Mapping[str, Any],
) -> dict[str, Any]:
    axial = []
    for rec in records:
        col = mesh.column_by_id()[rec.channel_id]
        profile = []
        cells = sorted(
            (c for c in mesh.cells if c.channel_id == rec.channel_id),
            key=lambda c: c.axial_zone,
        )
        by_zone = {int(cell["axial_zone"]): cell for cell in rec.cells}
        for mesh_cell in cells:
            row = by_zone.get(mesh_cell.axial_zone, {})
            profile.append(
                {
                    "axial_zone": mesh_cell.axial_zone,
                    "z_mid_m": 0.5 * (mesh_cell.z_bottom_cm + mesh_cell.z_top_cm) / 100.0,
                    "T_coolant_K": row.get("T_coolant_K"),
                    "T_clad_K": row.get("T_clad_outer_K"),
                    "T_fuel_K": row.get("T_fuel_K"),
                }
            )
        axial.append(
            {
                "channel_id": rec.channel_id,
                "x_cm": col.x_cm,
                "y_cm": col.y_cm,
                "profile": profile,
            }
        )
    radial = []
    zones = sorted({c.axial_zone for c in mesh.cells})
    for zone in zones:
        points = []
        for rec in records:
            col = mesh.column_by_id()[rec.channel_id]
            match = next((c for c in rec.cells if int(c["axial_zone"]) == zone), None)
            if match is None:
                continue
            points.append(
                {
                    "channel_id": rec.channel_id,
                    "x_cm": col.x_cm,
                    "y_cm": col.y_cm,
                    "T_coolant_K": match.get("T_coolant_K"),
                    "T_clad_K": match.get("T_clad_outer_K"),
                    "T_fuel_K": match.get("T_fuel_K"),
                }
            )
        radial.append({"axial_zone": zone, "points": points})
    return {
        "axial_temperature_profiles": axial,
        "radial_temperature_profiles": radial,
        "radial_conduction_profiles": list(conduction_rows),
        "safety_margins": {
            "mdnbr": chf.get("mdnbr"),
            "mcpr": chf.get("mcpr"),
            "margins": dict(margins),
        },
        "export_formats": ["png", "svg"],
    }


def _pebble_records(
    mesh: THMesh,
    power: MappedPowerField,
    inputs: THSolveInputs,
    mass_flow_kg_s: float,
) -> list[ChannelSolveRecord]:
    coolant = inputs.coolant_id or "He"
    result = solve_pebble_bed_thermal_hydraulics(
        mesh,
        power,
        coolant_id=canonical_coolant_id(coolant),
        mass_flow_kg_s=mass_flow_kg_s,
        inlet_temperature_K=float(inputs.inlet_temperature_K),
        inlet_pressure_Pa=float(inputs.inlet_pressure_Pa),
        design=inputs.design,
    )
    by_channel: dict[str, list[dict[str, Any]]] = {}
    for cell in result.cells:
        by_channel.setdefault(cell.channel_id, []).append(
            {
                "axial_zone": cell.axial_zone,
                "T_coolant_K": cell.T_bulk_K,
                "T_clad_outer_K": cell.T_pebble_surface_K,
                "T_pebble_surface_K": cell.T_pebble_surface_K,
                "T_clad_inner_K": None,
                "T_fuel_K": None,
                "heat_flux_W_m2": cell.heat_flux_W_m2,
                "reynolds": cell.reynolds,
                "prandtl": None,
                "nusselt": cell.nusselt,
                "Q_W": cell.Q_W,
            }
        )
    records = []
    for channel_id, cells in by_channel.items():
        record = ChannelSolveRecord(
            channel_id=channel_id,
            coolant_id=result.coolant_id,
            regimes=(REGIME_GAS, REGIME_PEBBLE),
            mass_flow_kg_s=float(result.mass_flow_kg_s),
            cells=cells,
            pressure_drop=None,
            usable_for_final_margins=bool(result.usable_for_final_margins),
            reasons=list(result.margin_usability_reasons),
            flags=_flag_dicts(result.flags),
            notes=list(result.notes),
            raw={"pebble_bed": result.as_dict()},
        )
        if not _flag_nonvertical_channel(
            channel_id, inputs, record.regimes, record.reasons, record.flags, record.notes
        ):
            record.usable_for_final_margins = False
        records.append(record)
    return records


def solve_full_core_th(
    mesh: THMesh,
    power: MappedPowerField,
    inputs: THSolveInputs,
    *,
    progress: ProgressCallback | None = None,
    resume_state: Mapping[str, Any] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    pause_check: Callable[[], bool] | None = None,
) -> FullCoreTHResult:
    """Solve every channel of the 3D core with the applicable regime."""
    if inputs.flow_mode not in {FLOW_IMPOSED, FLOW_NATURAL, FLOW_MIXED}:
        raise THSolverError(f"unknown flow_mode {inputs.flow_mode!r}")
    try:
        cfd_ignore_toggle, cfd_ignore_toggle_source = resolve_cfd_ignore_toggle(
            inputs.cfd_ignore_toggle,
            inputs.design,
        )
    except (TypeError, ValueError) as exc:
        raise THSolverError(str(exc)) from exc
    reserved_ids = reserved_solver_adapter_ids()
    if reserved_slot_contains_placeholder_solver() or reserved_cfd_solver_registered():
        raise THSolverError(
            "reserved SolverAdapter slot contains a solver implementation; "
            "v2.0 ships no CFD solver and no placeholder solver is permitted"
        )
    slot_payload = None
    raw_slot = inputs.solver_adapter
    if raw_slot is None and isinstance(inputs.design, Mapping):
        raw_slot = inputs.design.get("solver_adapter")
    if raw_slot is not None:
        try:
            slot = parse_solver_adapter_slot(
                dict(raw_slot) if isinstance(raw_slot, Mapping) else raw_slot
            )
        except (TypeError, ValueError) as exc:
            raise THSolverError(str(exc)) from exc
        if slot is not None:
            slot_payload = slot.to_dict()
    # v2.0 full-core 3D TH uses the M4 correlation solver for every channel.
    # The reserved CFD slot is recorded and never dispatched: no CFD solver ships.
    gravity_hat, inclination_deg = _validated_gravity(inputs)
    if not power.usable_for_final_margins:
        power_reason = f"power mapping not usable for final margins: {power.margin_usability_reason}"
    else:
        power_reason = None

    reasons: list[str] = []
    usable = bool(power.usable_for_final_margins)
    if power_reason:
        reasons.append(power_reason)

    total_flow, loop_payload, flow_usable, flow_reasons = _resolve_total_flow(inputs)
    reasons.extend(flow_reasons)
    if not flow_usable:
        usable = False

    pebble_ids = [col.channel_id for col in mesh.columns if col.geometry_type == "pebble_bed"]
    channel_ids = [cid for cid in _channel_ids(mesh) if cid not in pebble_ids]

    records: list[ChannelSolveRecord] = []
    completed_ids: list[str] = []
    if resume_state:
        completed_ids = list(resume_state.get("completed_channel_ids") or [])
        for raw in resume_state.get("channel_records") or []:
            records.append(
                ChannelSolveRecord(
                    channel_id=raw["channel_id"],
                    coolant_id=raw["coolant_id"],
                    regimes=tuple(raw["regimes"]),
                    mass_flow_kg_s=raw["mass_flow_kg_s"],
                    cells=list(raw["cells"]),
                    pressure_drop=None,
                    usable_for_final_margins=raw["usable_for_final_margins"],
                    reasons=list(raw["reasons"]),
                    flags=list(raw["flags"]),
                    notes=list(raw["notes"]),
                    raw=dict(raw.get("raw") or {}),
                )
            )

    distribution_payload: dict[str, Any] | None = None
    flows: dict[str, float] = {}
    channel_total_flow = float(total_flow)
    if pebble_ids and channel_ids:
        if inputs.pebble_mass_flow_kg_s is None:
            raise THSolverError(
                "pebble_mass_flow_kg_s is required when a mesh contains both pebble-bed "
                "and non-pebble channels; the split is not inferred"
            )
        pebble_declared = _require_positive("pebble_mass_flow_kg_s", inputs.pebble_mass_flow_kg_s)
        if pebble_declared >= float(total_flow):
            raise THSolverError(
                "pebble_mass_flow_kg_s must be less than total_mass_flow_kg_s when "
                "non-pebble channels are also present"
            )
        channel_total_flow = float(total_flow) - pebble_declared
    if channel_ids:
        flows, distribution_payload, dist_usable, dist_reasons = _distribute_flow(
            mesh,
            power,
            channel_ids,
            channel_total_flow,
            inputs,
            natural=inputs.flow_mode in {FLOW_NATURAL, FLOW_MIXED},
        )
        reasons.extend(dist_reasons)
        if not dist_usable:
            usable = False
        if resume_state and resume_state.get("flows"):
            flows = {str(k): float(v) for k, v in dict(resume_state["flows"]).items()}

    total_channels = len(channel_ids) + (1 if pebble_ids else 0)
    done = len(completed_ids)
    for channel_id in channel_ids:
        if channel_id in completed_ids:
            continue
        if cancel_check is not None and cancel_check():
            raise THSolverCancelled()
        if pause_check is not None and pause_check():
            raise THSolverPaused(
                done,
                total_channels,
                {
                    "completed_channel_ids": list(completed_ids),
                    "channel_records": [
                        {
                            "channel_id": rec.channel_id,
                            "coolant_id": rec.coolant_id,
                            "regimes": list(rec.regimes),
                            "mass_flow_kg_s": rec.mass_flow_kg_s,
                            "cells": rec.cells,
                            "usable_for_final_margins": rec.usable_for_final_margins,
                            "reasons": rec.reasons,
                            "flags": rec.flags,
                            "notes": rec.notes,
                            "raw": rec.raw,
                        }
                        for rec in records
                    ],
                    "total_mass_flow_kg_s": total_flow,
                    "flows": flows,
                },
            )
        record = _solve_one_channel(mesh, power, channel_id, flows[channel_id], inputs)
        records.append(record)
        completed_ids.append(channel_id)
        done += 1
        if progress is not None:
            progress("channel_solve", done, total_channels, {"channel_id": channel_id})
        if pause_check is not None and pause_check():
            raise THSolverPaused(
                done,
                total_channels,
                {
                    "completed_channel_ids": list(completed_ids),
                    "channel_records": [
                        {
                            "channel_id": rec.channel_id,
                            "coolant_id": rec.coolant_id,
                            "regimes": list(rec.regimes),
                            "mass_flow_kg_s": rec.mass_flow_kg_s,
                            "cells": rec.cells,
                            "usable_for_final_margins": rec.usable_for_final_margins,
                            "reasons": rec.reasons,
                            "flags": rec.flags,
                            "notes": rec.notes,
                            "raw": rec.raw,
                        }
                        for rec in records
                    ],
                    "total_mass_flow_kg_s": total_flow,
                    "flows": flows,
                },
            )

    if pebble_ids:
        pebble_flow = (
            float(inputs.pebble_mass_flow_kg_s)
            if inputs.pebble_mass_flow_kg_s is not None
            else float(total_flow)
        )
        pebble_records = _pebble_records(mesh, power, inputs, pebble_flow)
        records.extend(pebble_records)
        done += 1
        if progress is not None:
            progress("pebble_bed_solve", done, total_channels, {"channels": pebble_ids})

    conduction_rows, cond_usable = _apply_radial_conduction(mesh, power, records, inputs, reasons)
    if not cond_usable:
        usable = False
    if not _apply_triso_conduction(records, inputs, reasons):
        usable = False

    chf, chf_usable = _evaluate_chf(mesh, power, records, inputs, reasons)
    if not chf_usable:
        usable = False

    margins, margin_usable = _evaluate_margins(records, chf, inputs, reasons)
    if not margin_usable:
        usable = False

    regimes_present = sorted({regime for rec in records for regime in rec.regimes})
    for rec in records:
        reasons.extend(rec.reasons)
        if not rec.usable_for_final_margins:
            usable = False
            reasons.append(f"{rec.channel_id}: channel result not usable for final margins")

    # Deduplicate reasons while preserving order.
    reasons = list(dict.fromkeys(reasons))
    fields = _temperature_fields(records, inputs)
    plot_data = _plot_data(mesh, records, conduction_rows, margins, chf)
    provenance = {
        "solver": "full_core_3d_th",
        "ticket": "M4-T13",
        "accuracy_tier": inputs.accuracy_tier,
        "modules": [
            "M4-T03 mesh and power mapping",
            "M4-T04 coolant properties",
            "M4-T05 forced convection",
            "M4-T06 liquid metal",
            "M4-T07 gas and molten salt",
            "M4-T08 two-phase boiling",
            "M4-T09 natural and mixed circulation",
            "M4-T10 radial conduction",
            "M4-T11 CHF DNBR MCPR",
            "M4-T12 thermal limits and margins",
            "M4-T18 CFD ignore toggle and reserved SolverAdapter slot",
        ],
        "numerical_settings": {
            "flow_relative_tolerance": FLOW_RELATIVE_TOLERANCE,
            "flow_max_iterations": FLOW_MAX_ITERATIONS,
            "pressure_drop_passes": PRESSURE_DROP_PASSES,
            "flow_relative_tolerance_source": "M4-T05 solve_parallel_channel_flow",
            "pressure_drop_passes_source": "M4-T05 solve_channel_single_phase",
        },
        "computed_by": "physics.thermal_hydraulics.solver.solve_full_core_th",
        "gravity_direction": [gravity_hat[0], gravity_hat[1], gravity_hat[2]],
        "inclination_from_vertical_deg": inclination_deg,
        "channel_inclination_from_vertical_deg": {
            str(channel_id): float(angle)
            for channel_id, angle in inputs.channel_inclination_from_vertical_deg.items()
        },
        "elevation_scale": elevation_scale_factor(gravity_hat, inclination_deg),
        "standard_gravity_m_s2": STANDARD_GRAVITY_M_S2,
        "cfd_ignore_toggle": cfd_ignore_toggle,
        "cfd_ignore_toggle_source": cfd_ignore_toggle_source,
        "cfd_solver_shipped_in_v2": False,
        "cfd_used": False,
        "th_depends_on_3d_turbulent_cfd": False,
        "reserved_solver_adapter_ids": list(reserved_ids),
        "reserved_slot_contains_placeholder_solver": False,
    }
    if slot_payload is not None:
        provenance["reserved_solver_adapter_slot"] = slot_payload
    th_summary = {
        "accuracy_tier": inputs.accuracy_tier,
        "flow_mode": inputs.flow_mode,
        "total_mass_flow_kg_s": total_flow,
        "flow_distribution": distribution_payload,
        "natural_circulation_loop": loop_payload,
        "regimes_present": regimes_present,
        "channels": [
            {
                "channel_id": rec.channel_id,
                "coolant_id": rec.coolant_id,
                "regimes": list(rec.regimes),
                "mass_flow_kg_s": rec.mass_flow_kg_s,
                "usable_for_final_margins": rec.usable_for_final_margins,
                "reasons": rec.reasons,
                "flags": rec.flags,
                "cells": rec.cells,
            }
            for rec in records
        ],
        "temperature_fields": fields,
        "mdnbr": chf.get("mdnbr"),
        "mcpr": chf.get("mcpr"),
        "chf": {k: v for k, v in chf.items() if k != "pins"},
        "margins": margins,
        "usable_for_final_margins": usable,
        "margin_usability_reasons": reasons,
        "cfd_ignore_toggle": cfd_ignore_toggle,
        "validity_flags": [flag for rec in records for flag in rec.flags],
        "plot_data_files": {
            "json": "th_plot_data.json",
            "export_formats": ["png", "svg"],
        },
        "provenance": provenance,
    }
    if loop_payload is not None:
        unvalidated = bool(loop_payload.get("unvalidated_loop_solver", True))
        th_summary["unvalidated_loop_solver"] = unvalidated
        if unvalidated:
            th_summary["usable_for_final_margins"] = False
            if UNVALIDATED_LOOP_SOLVER_FLAG not in th_summary["margin_usability_reasons"]:
                th_summary["margin_usability_reasons"].append(UNVALIDATED_LOOP_SOLVER_FLAG)
    th_summary = _omit_none(th_summary)
    plot_data = _omit_none(plot_data)
    return FullCoreTHResult(
        th_summary=th_summary,
        plot_data=plot_data,
        channels=tuple(records),
        usable_for_final_margins=bool(th_summary["usable_for_final_margins"]),
        accuracy_tier=inputs.accuracy_tier,
        provenance=provenance,
    )
