"""Gas-regime forced convection for He and CO2/sCO2 channels (M4-T07).

Approved records:
- GAS-VARIABLE-PROPERTY-CORRECTION: H1, H2 and H4 with CoolProp Helium or CarbonDioxide
  properties; multiply Nu by (T_b / T_w)^0.5 when T_w / T_b > 1.2 (temperatures in K).
- CO2-NEAR-CRITICAL-FLAG-BAND: constant-property Gnielinski is flagged out_of_validity_range
  for CO2 when 0.95 P_c <= P <= 1.5 P_c and abs(T - T_pc(P)) <= 30 K. Jackson (2002) is
  required inside that band if sCO2 core cooling is exercised. The Jackson formula,
  coefficients and validity ranges were not staged in M4-T01, so Jackson evaluation is
  refused and reported unavailable.

H1/H2/H4 evaluations reuse physics.thermal_hydraulics.forced_convection.single_phase_nusselt.
Out-of-range points keep the cited-expression value, carry ValidityFlag entries, and set
usable_for_final_margins = False.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.thermophysical_registry import ValidityFlag
from physics.thermal_hydraulics.coolant_properties import (
    T_from_h,
    evaluate_coolant_state,
    resolve_coolant_id,
)
from physics.thermal_hydraulics.forced_convection import (
    UNIFORM_HEAT_FLUX,
    NusseltResult,
    single_phase_nusselt,
)
from physics.thermal_hydraulics.friction import (
    ChannelPressureDrop,
    PressureDropSegment,
    channel_pressure_drop,
    require_elevation_scale,
)
from physics.thermal_hydraulics.mesh import THMesh
from physics.thermal_hydraulics.power_mapping import MappedPowerField

GAS_CORR_ID = "GAS-VARIABLE-PROPERTY-CORRECTION"
CO2_BAND_ID = "CO2-NEAR-CRITICAL-FLAG-BAND"
JACKSON_ID = "JACKSON-2002-SUPERCRITICAL"
GAS_COOLANTS = ("He", "CO2")
TW_TB_CORRECTION_THRESHOLD = 1.2
JACKSON_UNAVAILABLE_REASON = (
    "Jackson (2002) supercritical correlation is named by CO2-NEAR-CRITICAL-FLAG-BAND as "
    "required inside the near-critical band, but M4-T01 did not stage its formula, "
    "coefficients or validity ranges; evaluation is refused"
)


class GasRegimeInputError(ValueError):
    """Raised when gas-regime inputs are missing or physically invalid."""


class JacksonCorrelationUnavailableError(RuntimeError):
    """Raised when Jackson (2002) evaluation is requested and the correlation is unavailable."""


def _pos(name: str, value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0.0:
        raise GasRegimeInputError(f"{name} must be positive and finite, got {value}")
    return value


def gas_coolant_id(coolant_id: str) -> str:
    cid = resolve_coolant_id(coolant_id)
    if cid not in GAS_COOLANTS:
        raise GasRegimeInputError(f"gas regime covers He and CO2/sCO2 only, got {coolant_id!r}")
    return cid


def variable_property_nusselt_factor(t_bulk_K: float, t_wall_K: float) -> tuple[float, bool]:
    """Return (T_b/T_w)^0.5 and whether the approved T_w/T_b > 1.2 trigger is met."""
    tb = _pos("t_bulk_K", t_bulk_K)
    tw = _pos("t_wall_K", t_wall_K)
    apply = (tw / tb) > TW_TB_CORRECTION_THRESHOLD
    factor = (tb / tw) ** 0.5 if apply else 1.0
    return factor, apply


def jackson_2002_nusselt(*_args: Any, **_kwargs: Any) -> None:
    """Refuse Jackson (2002): formula not staged in the M4-T01 approved records."""
    raise JacksonCorrelationUnavailableError(JACKSON_UNAVAILABLE_REASON)


@dataclass(frozen=True)
class GasNusseltResult:
    nusselt: float
    nusselt_constant_property: float
    regime: str
    reynolds: float
    prandtl: float
    correlations: tuple[str, ...]
    heat_transfer_coefficient_W_m2K: float | None
    variable_property_factor: float
    variable_property_correction_applied: bool
    near_critical_co2: bool
    jackson_required: bool
    jackson_available: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)

    @property
    def out_of_validity_range(self) -> bool:
        return len(self.flags) > 0

    @property
    def usable_for_final_margins(self) -> bool:
        return not self.flags

    def as_dict(self) -> dict[str, Any]:
        return {
            "nusselt": self.nusselt,
            "nusselt_constant_property": self.nusselt_constant_property,
            "regime": self.regime,
            "reynolds": self.reynolds,
            "prandtl": self.prandtl,
            "correlations": list(self.correlations),
            "heat_transfer_coefficient_W_m2K": self.heat_transfer_coefficient_W_m2K,
            "variable_property_factor": self.variable_property_factor,
            "variable_property_correction_applied": self.variable_property_correction_applied,
            "near_critical_co2": self.near_critical_co2,
            "jackson_required": self.jackson_required,
            "jackson_available": self.jackson_available,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
            "details": dict(self.details),
        }


def gas_nusselt(
    reynolds: float,
    prandtl: float,
    *,
    coolant_id: str,
    t_bulk_K: float,
    t_wall_K: float | None = None,
    pressure_Pa: float | None = None,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    length_over_diameter: float | None = None,
    heating: bool = True,
    coolant_k_W_mK: float | None = None,
    hydraulic_diameter_m: float | None = None,
) -> GasNusseltResult:
    """H1/H2/H4 gas Nusselt number with the approved variable-property correction."""
    cid = gas_coolant_id(coolant_id)
    base: NusseltResult = single_phase_nusselt(
        reynolds,
        prandtl,
        boundary_condition=boundary_condition,
        geometry=geometry,
        pitch_over_diameter=pitch_over_diameter,
        lattice_type=lattice_type,
        length_over_diameter=length_over_diameter,
        heating=heating,
        coolant_k_W_mK=coolant_k_W_mK,
        hydraulic_diameter_m=hydraulic_diameter_m,
    )
    flags = list(base.flags)
    notes = list(base.notes)
    corr = list(base.correlations)
    factor = 1.0
    applied = False
    if t_wall_K is not None:
        factor, applied = variable_property_nusselt_factor(t_bulk_K, t_wall_K)
        if applied:
            corr.append(GAS_CORR_ID)
            notes.append("variable-property correction (T_b/T_w)^0.5 applied because T_w/T_b > 1.2")
        elif t_wall_K < t_bulk_K:
            notes.append(
                "T_w < T_b (cooling): approved correction is specified only for T_w/T_b > 1.2; "
                "constant-property Nu retained"
            )
    else:
        notes.append("T_wall not supplied; variable-property correction not applied")
    nu = base.nusselt * factor
    near = False
    jackson_required = False
    if cid == "CO2":
        if pressure_Pa is None:
            raise GasRegimeInputError("CO2 gas Nusselt evaluation requires pressure_Pa")
        st = evaluate_coolant_state("CO2", t_bulk_K, pressure_Pa)
        near = bool(st.info.get("in_near_critical_band"))
        if near:
            jackson_required = True
            flags.append(
                ValidityFlag(
                    CO2_BAND_ID,
                    "near_critical_band",
                    float(t_bulk_K),
                    "0.95 P_c <= P <= 1.5 P_c and abs(T - T_pc) <= 30 K",
                )
            )
            notes.append(JACKSON_UNAVAILABLE_REASON)
            notes.append(
                "constant-property Gnielinski is out_of_validity_range inside the approved "
                "near-critical CO2 band"
            )
    htc = None
    if coolant_k_W_mK is not None and hydraulic_diameter_m is not None:
        htc = nu * _pos("coolant_k_W_mK", coolant_k_W_mK) / _pos(
            "hydraulic_diameter_m", hydraulic_diameter_m
        )
    return GasNusseltResult(
        nusselt=nu,
        nusselt_constant_property=base.nusselt,
        regime=base.regime,
        reynolds=base.reynolds,
        prandtl=base.prandtl,
        correlations=tuple(corr),
        heat_transfer_coefficient_W_m2K=htc,
        variable_property_factor=factor,
        variable_property_correction_applied=applied,
        near_critical_co2=near,
        jackson_required=jackson_required,
        jackson_available=False,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        details={"base": base.as_dict(), "property_backend": "CoolProp"},
    )


@dataclass(frozen=True)
class GasAxialCellResult:
    axial_zone: int
    Q_W: float
    T_bulk_K: float | None
    reynolds: float | None
    nusselt: float | None
    heat_transfer_coefficient_W_m2K: float | None
    heat_flux_W_m2: float
    T_wall_K: float | None
    near_critical_co2: bool
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        d["flags"] = [f.as_dict() for f in self.flags]
        d["notes"] = list(self.notes)
        return d


@dataclass(frozen=True)
class GasChannelResult:
    channel_id: str
    coolant_id: str
    mass_flow_kg_s: float
    cells: tuple[GasAxialCellResult, ...]
    outlet_temperature_K: float | None
    pressure_drop: ChannelPressureDrop | None
    flags: tuple[ValidityFlag, ...] = ()
    notes: tuple[str, ...] = ()
    usable_for_final_margins: bool = True
    margin_usability_reasons: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "channel_id": self.channel_id,
            "coolant_id": self.coolant_id,
            "mass_flow_kg_s": self.mass_flow_kg_s,
            "cells": [c.as_dict() for c in self.cells],
            "outlet_temperature_K": self.outlet_temperature_K,
            "pressure_drop": None if self.pressure_drop is None else self.pressure_drop.as_dict(),
            "out_of_validity_range": len(self.flags) > 0,
            "flags": [f.as_dict() for f in self.flags],
            "notes": list(self.notes),
            "usable_for_final_margins": self.usable_for_final_margins,
            "margin_usability_reasons": list(self.margin_usability_reasons),
        }


def solve_gas_channel(
    mesh: THMesh,
    power: MappedPowerField,
    channel_id: str,
    *,
    coolant_id: str,
    mass_flow_kg_s: float,
    inlet_temperature_K: float,
    inlet_pressure_Pa: float,
    geometry: str = "tube",
    pitch_over_diameter: float | None = None,
    lattice_type: str | None = None,
    relative_roughness: float | None = None,
    form_losses: Sequence[Mapping[str, Any]] | None = None,
    boundary_condition: str = UNIFORM_HEAT_FLUX,
    elevation_scale: float = 1.0,
) -> GasChannelResult:
    """Axial gas-channel solution with CoolProp properties and approved gas corrections."""
    cid = gas_coolant_id(coolant_id)
    m_dot = _pos("mass_flow_kg_s", mass_flow_kg_s)
    t_in = _pos("inlet_temperature_K", inlet_temperature_K)
    p_in = _pos("inlet_pressure_Pa", inlet_pressure_Pa)
    elev_scale = require_elevation_scale(elevation_scale)
    cells = sorted((c for c in mesh.cells if c.channel_id == channel_id), key=lambda c: c.axial_zone)
    if not cells:
        raise KeyError(f"channel_id {channel_id!r} has no cells in the TH mesh")
    lookup = power.cell_lookup()
    inlet = evaluate_coolant_state(cid, t_in, p_in)
    if inlet.h is None:
        raise GasRegimeInputError(f"inlet enthalpy undefined for {cid} at T={t_in} K, P={p_in} Pa")
    flags: list[ValidityFlag] = list(inlet.flags)
    notes: list[str] = ["CoolProp properties: Helium or CarbonDioxide"]
    reasons: list[str] = []
    usable = inlet.usable_for_final_margins and power.usable_for_final_margins
    if not inlet.usable_for_final_margins:
        reasons.append("inlet coolant properties not usable for final margins")
    if not power.usable_for_final_margins:
        reasons.append(f"power mapping not usable for final margins: {power.margin_usability_reason}")

    flow_area = cells[0].flow_area_m2
    g_flux = m_dot / flow_area
    h_cursor = inlet.h
    results: list[GasAxialCellResult] = []
    segments: list[PressureDropSegment] = []
    z0_cm = cells[0].z_bottom_cm
    for c in cells:
        mp = lookup.get((channel_id, c.axial_zone))
        if mp is None:
            raise KeyError(f"mapped power missing for ({channel_id!r}, axial_zone={c.axial_zone})")
        h_in = h_cursor
        h_out = h_in + mp.Q_W / m_dot
        h_mid = 0.5 * (h_in + h_out)
        h_cursor = h_out
        t_mid = T_from_h(cid, h_mid, p_in)
        cflags: list[ValidityFlag] = list(t_mid.flags)
        cnotes: list[str] = []
        tb = t_mid.temp_K
        q_flux = mp.Q_W / c.heated_area_m2 if c.heated_area_m2 > 0.0 else 0.0
        re = nu = htc = t_w = None
        near = False
        if tb is not None:
            st = evaluate_coolant_state(cid, tb, p_in)
            cflags.extend(f for f in st.flags if f not in cflags)
            if st.rho and st.mu and st.k and st.Pr:
                d_h = c.hydraulic_diameter_m
                re = g_flux * d_h / st.mu
                l_over_d = (c.z_top_cm - z0_cm) / 100.0 / d_h
                # iterate wall temperature for the variable-property correction
                tw_guess = tb
                nr = None
                for _ in range(12):
                    nr = gas_nusselt(
                        re,
                        st.Pr,
                        coolant_id=cid,
                        t_bulk_K=tb,
                        t_wall_K=tw_guess,
                        pressure_Pa=p_in,
                        boundary_condition=boundary_condition,
                        geometry=geometry,
                        pitch_over_diameter=pitch_over_diameter,
                        lattice_type=lattice_type,
                        length_over_diameter=l_over_d,
                        heating=q_flux >= 0.0,
                        coolant_k_W_mK=st.k,
                        hydraulic_diameter_m=d_h,
                    )
                    htc = nr.heat_transfer_coefficient_W_m2K
                    t_new = tb + q_flux / htc if htc else tb
                    if abs(t_new - tw_guess) < 1e-8:
                        tw_guess = t_new
                        break
                    tw_guess = t_new
                assert nr is not None
                nu, t_w, near = nr.nusselt, tw_guess, nr.near_critical_co2
                cflags.extend(f for f in nr.flags if f not in cflags)
                cnotes.extend(nr.notes)
                segments.append(
                    PressureDropSegment(
                        length_m=c.dz_m,
                        dz_m=((c.z_top_cm - c.z_bottom_cm) / 100.0) * elev_scale,
                        hydraulic_diameter_m=d_h,
                        rho=st.rho,
                        mu=st.mu,
                    )
                )
        for fl in cflags:
            if fl not in flags:
                flags.append(fl)
        if cflags:
            usable = False
            reasons.append(f"axial zone {c.axial_zone}: out_of_validity_range flags present")
        results.append(
            GasAxialCellResult(
                axial_zone=c.axial_zone,
                Q_W=mp.Q_W,
                T_bulk_K=tb,
                reynolds=re,
                nusselt=nu,
                heat_transfer_coefficient_W_m2K=htc,
                heat_flux_W_m2=q_flux,
                T_wall_K=t_w,
                near_critical_co2=near,
                flags=tuple(cflags),
                notes=tuple(dict.fromkeys(cnotes)),
            )
        )

    dp_result = None
    if form_losses is not None and relative_roughness is not None and len(segments) == len(cells):
        dp_result = channel_pressure_drop(
            channel_id,
            segments,
            m_dot,
            flow_area,
            geometry="pipe",
            relative_roughness=relative_roughness,
            form_losses=form_losses,
            rho_in=inlet.rho,
            rho_out=segments[-1].rho,
        )
        for fl in dp_result.flags:
            if fl not in flags:
                flags.append(fl)
        if not dp_result.usable_for_final_margins:
            usable = False
            reasons.append("channel pressure drop not usable for final margins")
    elif form_losses is None or relative_roughness is None:
        notes.append(
            "form_losses and relative_roughness not both supplied; gas-channel pressure drop not computed"
        )
    if flags:
        usable = False
    return GasChannelResult(
        channel_id=channel_id,
        coolant_id=cid,
        mass_flow_kg_s=m_dot,
        cells=tuple(results),
        outlet_temperature_K=T_from_h(cid, h_cursor, p_in).temp_K,
        pressure_drop=dp_result,
        flags=tuple(flags),
        notes=tuple(dict.fromkeys(notes)),
        usable_for_final_margins=usable,
        margin_usability_reasons=tuple(dict.fromkeys(reasons)),
    )
