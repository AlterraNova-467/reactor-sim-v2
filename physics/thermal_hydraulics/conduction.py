"""Radial fuel and clad conduction with temperature-dependent conductivity (M4-T10).

Approved record RADIAL-CONDUCTION-TEMPERATURE-DEPENDENT-K:
(1/r) d/dr (r k(T, Bu, p) dT/dr) + q'''(r) = 0, finite volumes per axial zone,
temperature-dependent k iterated. Constant conductivity is banned (NN-46).

Fuel and clad conductivity come from the M4-T02 thermophysical registry.
Gap conductance comes from physics.thermal_hydraulics.gap.
Gap width follows cited thermal expansion (physics.materials.thermal_expansion).

The analytic constant-k cylinder solution is provided only as a verification
reference for the finite-volume discretisation. Production solves never use
constant conductivity.

Bonded metallic fuel (BONDED-METALLIC-FUEL): the bond replaces the gas gap and
the bond conductivity is used directly.
TRISO/pebble multilayer conduction (TRISO-PEBBLE-MULTILAYER-CONDUCTION):
spherical conduction through kernel, buffer, IPyC, SiC and OPyC.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from physics.materials.catalog import load_material
from physics.materials.thermal_expansion import evaluate_material_expansion
from physics.materials.thermophysical_registry import (
    ValidityFlag,
    evaluate_thermophysical_model,
)
from physics.thermal_hydraulics.gap import GapConductanceResult, evaluate_gap_conductance
from physics.thermal_hydraulics.inputs import MissingTHInputError

# Verification-only analytic solution. Not a production conductivity model.
ANALYTIC_CYLINDER_CITATION = (
    "Steady radial conduction in a cylinder with uniform volumetric generation "
    "and constant k: T(r) = T_s + q''' (R^2 - r^2) / (4 k); "
    "T_center - T_surface = q' / (4 pi k)"
)


class ConductionError(ValueError):
    """Raised when radial conduction cannot be solved without assumptions."""


@dataclass(frozen=True)
class RadialConductionResult:
    """Temperature field for one pin or particle axial zone."""

    r_m: tuple[float, ...]
    temp_K: tuple[float, ...]
    k_W_mK: tuple[float, ...]
    fuel_center_K: float
    fuel_surface_K: float
    clad_inner_K: float | None
    clad_outer_K: float | None
    gap_width_m: float | None
    gap: GapConductanceResult | None
    iterations: int
    out_of_validity_range: bool
    flags: tuple[ValidityFlag, ...]
    usable_for_final_margins: bool
    notes: tuple[str, ...] = field(default_factory=tuple)

    def as_dict(self) -> dict[str, Any]:
        return {
            "r_m": list(self.r_m),
            "temp_K": list(self.temp_K),
            "k_W_mK": list(self.k_W_mK),
            "fuel_center_K": self.fuel_center_K,
            "fuel_surface_K": self.fuel_surface_K,
            "clad_inner_K": self.clad_inner_K,
            "clad_outer_K": self.clad_outer_K,
            "gap_width_m": self.gap_width_m,
            "gap": None if self.gap is None else self.gap.as_dict(),
            "iterations": self.iterations,
            "out_of_validity_range": self.out_of_validity_range,
            "flags": [f.as_dict() for f in self.flags],
            "usable_for_final_margins": self.usable_for_final_margins,
            "notes": list(self.notes),
        }


def analytic_cylinder_temperature_K(
    r_m: float,
    *,
    outer_radius_m: float,
    surface_temp_K: float,
    volumetric_heat_W_m3: float,
    conductivity_W_mK: float,
) -> float:
    """Analytic T(r) for uniform q''' and constant k. Verification only."""
    if conductivity_W_mK <= 0.0:
        raise ConductionError("analytic verification conductivity must be > 0")
    if r_m < 0.0 or r_m > outer_radius_m:
        raise ConductionError("r_m must lie inside the cylinder")
    return surface_temp_K + volumetric_heat_W_m3 * (
        outer_radius_m**2 - r_m**2
    ) / (4.0 * conductivity_W_mK)


def _require(name: str, value: Any) -> Any:
    if value is None:
        raise MissingTHInputError("radial_conduction", (name,))
    return value


def _k_from_registry(
    model_id: str,
    temp_K: float,
    **kwargs: Any,
) -> tuple[float, tuple[ValidityFlag, ...], bool]:
    ev = evaluate_thermophysical_model(model_id, temp_K, **kwargs)
    if ev.value is None:
        raise ConductionError(
            f"{model_id} could not be evaluated at T={temp_K} K: {ev.notes}"
        )
    if ev.value <= 0.0:
        raise ConductionError(f"{model_id} returned non-positive conductivity {ev.value}")
    return float(ev.value), ev.flags, ev.usable_for_final_margins


def _thomas(a: list[float], b: list[float], c: list[float], d: list[float]) -> list[float]:
    n = len(d)
    cp = [0.0] * n
    dp = [0.0] * n
    cp[0] = c[0] / b[0]
    dp[0] = d[0] / b[0]
    for i in range(1, n):
        denom = b[i] - a[i] * cp[i - 1]
        if denom == 0.0:
            raise ConductionError("singular conduction matrix")
        cp[i] = c[i] / denom if i < n - 1 else 0.0
        dp[i] = (d[i] - a[i] * dp[i - 1]) / denom
    x = [0.0] * n
    x[-1] = dp[-1]
    for i in range(n - 2, -1, -1):
        x[i] = dp[i] - cp[i] * x[i + 1]
    return x


def _solve_cylinder_fv(
    r_faces: Sequence[float],
    k_nodes: Sequence[float],
    q_nodes: Sequence[float],
    *,
    outer_conductance_W_m2K: float | None,
    outer_sink_temp_K: float | None,
    outer_temp_K: float | None,
) -> list[float]:
    """Cell-centred finite volumes for a solid or annular cylinder, unit length."""
    n = len(k_nodes)
    if n < 2:
        raise ConductionError("at least two radial nodes are required")
    r_c = [0.5 * (r_faces[i] + r_faces[i + 1]) for i in range(n)]
    a = [0.0] * n
    b = [0.0] * n
    c = [0.0] * n
    d = [0.0] * n
    for i in range(n):
        vol = math.pi * (r_faces[i + 1] ** 2 - r_faces[i] ** 2)
        d[i] = q_nodes[i] * vol
        if i > 0:
            dr = r_c[i] - r_c[i - 1]
            k_face = 0.5 * (k_nodes[i] + k_nodes[i - 1])
            g = 2.0 * math.pi * r_faces[i] * k_face / dr
            a[i] = -g
            b[i] += g
        if i < n - 1:
            dr = r_c[i + 1] - r_c[i]
            k_face = 0.5 * (k_nodes[i] + k_nodes[i + 1])
            g = 2.0 * math.pi * r_faces[i + 1] * k_face / dr
            c[i] = -g
            b[i] += g
        else:
            r_out = r_faces[-1]
            if outer_temp_K is not None:
                dr = r_out - r_c[i]
                g = 2.0 * math.pi * r_out * k_nodes[i] / dr
                b[i] += g
                d[i] += g * outer_temp_K
            elif outer_conductance_W_m2K is not None and outer_sink_temp_K is not None:
                g = 2.0 * math.pi * r_out * outer_conductance_W_m2K
                b[i] += g
                d[i] += g * outer_sink_temp_K
            else:
                raise MissingTHInputError(
                    "radial_conduction",
                    ("outer_temp_K or (outer_conductance_W_m2K and outer_sink_temp_K)",),
                )
    return _thomas(a, b, c, d)


def _solve_sphere_fv(
    r_faces: Sequence[float],
    k_nodes: Sequence[float],
    q_nodes: Sequence[float],
    *,
    outer_temp_K: float,
) -> list[float]:
    n = len(k_nodes)
    r_c = [0.5 * (r_faces[i] + r_faces[i + 1]) for i in range(n)]
    a = [0.0] * n
    b = [0.0] * n
    c = [0.0] * n
    d = [0.0] * n
    for i in range(n):
        vol = (4.0 / 3.0) * math.pi * (r_faces[i + 1] ** 3 - r_faces[i] ** 3)
        d[i] = q_nodes[i] * vol
        if i > 0:
            dr = r_c[i] - r_c[i - 1]
            k_face = 0.5 * (k_nodes[i] + k_nodes[i - 1])
            g = 4.0 * math.pi * r_faces[i] ** 2 * k_face / dr
            a[i] = -g
            b[i] += g
        if i < n - 1:
            dr = r_c[i + 1] - r_c[i]
            k_face = 0.5 * (k_nodes[i] + k_nodes[i + 1])
            g = 4.0 * math.pi * r_faces[i + 1] ** 2 * k_face / dr
            c[i] = -g
            b[i] += g
        else:
            dr = r_faces[-1] - r_c[i]
            g = 4.0 * math.pi * r_faces[-1] ** 2 * k_nodes[i] / dr
            b[i] += g
            d[i] += g * outer_temp_K
    return _thomas(a, b, c, d)


def _iterate(
    n: int,
    t_init: float,
    update: Callable[[list[float]], tuple[list[float], list[float], list[ValidityFlag], bool]],
    *,
    tolerance_K: float,
    max_iterations: int,
) -> tuple[list[float], list[float], list[ValidityFlag], bool, int]:
    temps = [t_init] * n
    flags: list[ValidityFlag] = []
    usable = True
    k_nodes = [0.0] * n
    for it in range(1, max_iterations + 1):
        new_t, k_nodes, flags, usable = update(temps)
        delta = max(abs(a - b) for a, b in zip(new_t, temps, strict=True))
        temps = new_t
        if delta <= tolerance_K:
            return temps, k_nodes, flags, usable, it
    raise ConductionError(
        f"radial conduction temperature iteration did not converge in {max_iterations} "
        f"iterations; last max |dT| exceeded {tolerance_K} K"
    )


def solve_pin_radial_conduction(
    *,
    fuel_outer_radius_m: float,
    clad_inner_radius_m: float,
    clad_outer_radius_m: float,
    linear_heat_W_m: float,
    clad_outer_temp_K: float,
    fuel_material_id: str,
    clad_material_id: str,
    porosity: float,
    burnup_MWd_kgU: float,
    irradiated: bool,
    fabrication_temp_K: float,
    n_fuel_nodes: int,
    n_clad_nodes: int,
    temperature_tolerance_K: float,
    max_iterations: int,
    design: Mapping[str, Any] | None = None,
    gap_pressure_MPa: float | None = None,
    bond_material_id: str | None = None,
    fuel_inner_radius_m: float = 0.0,
) -> RadialConductionResult:
    """Solve radial conduction for one pin axial zone.

    Gas-gap pins require design gap inputs and gap_pressure_MPa.
    Bonded pins require bond_material_id and do not use the gas-gap model.
    """
    r_fi = float(_require("fuel_inner_radius_m", fuel_inner_radius_m))
    r_fo = float(_require("fuel_outer_radius_m", fuel_outer_radius_m))
    r_ci = float(_require("clad_inner_radius_m", clad_inner_radius_m))
    r_co = float(_require("clad_outer_radius_m", clad_outer_radius_m))
    q_prime = float(_require("linear_heat_W_m", linear_heat_W_m))
    t_co = float(_require("clad_outer_temp_K", clad_outer_temp_K))
    porosity = float(_require("porosity", porosity))
    burnup = float(_require("burnup_MWd_kgU", burnup_MWd_kgU))
    t_fab = float(_require("fabrication_temp_K", fabrication_temp_K))
    n_f = int(_require("n_fuel_nodes", n_fuel_nodes))
    n_c = int(_require("n_clad_nodes", n_clad_nodes))
    tol = float(_require("temperature_tolerance_K", temperature_tolerance_K))
    max_it = int(_require("max_iterations", max_iterations))
    if n_f < 2 or n_c < 2:
        raise ConductionError("n_fuel_nodes and n_clad_nodes must be >= 2")
    if not (0.0 <= r_fi < r_fo < r_ci < r_co):
        raise ConductionError("radii must satisfy 0 <= r_fi < r_fo < r_ci < r_co")
    if q_prime < 0.0:
        raise ConductionError("linear_heat_W_m must be >= 0")

    fuel_rec = load_material(str(fuel_material_id))
    clad_rec = load_material(str(clad_material_id))
    fuel_k_id = str(fuel_rec["thermophysical_properties"]["thermal_conductivity_model"]["value"])
    clad_k_id = str(clad_rec["thermophysical_properties"]["thermal_conductivity_model"]["value"])

    fuel_area = math.pi * (r_fo**2 - r_fi**2)
    q_vol = q_prime / fuel_area

    # Cold gap from as-fabricated geometry. Hot gap uses cited expansion of
    # fuel outer radius and clad inner radius at the current surface temperatures.
    notes = [
        "production conductivity is temperature-dependent; constant k is banned (NN-46)",
        "direct coolant/moderator heating is not applied; all zone heat is deposited in fuel",
    ]

    def hot_radii(t_fuel_s: float, t_clad_s: float) -> tuple[float, float, list[ValidityFlag], bool]:
        fuel_exp = evaluate_material_expansion(
            fuel_rec, t_fuel_s, reference_temp_K=t_fab
        )
        clad_exp = evaluate_material_expansion(
            clad_rec, t_clad_s, reference_temp_K=t_fab, radial_zircaloy=True
        )
        flags = list(fuel_exp.flags) + list(clad_exp.flags)
        usable = fuel_exp.usable_for_final_margins and clad_exp.usable_for_final_margins
        return r_fo * fuel_exp.length_ratio, r_ci * clad_exp.length_ratio, flags, usable

    bonded = bond_material_id is not None
    if not bonded:
        if design is None:
            raise MissingTHInputError("fuel_clad_gap_conductance", ("design",))
        if gap_pressure_MPa is None:
            raise MissingTHInputError(
                "fuel_clad_gap_conductance",
                ("gap_pressure_MPa (operating gap pressure; cold fill pressure is not substituted)",),
            )

    n = n_f + n_c
    t_init = t_co

    def update(temps: list[float]) -> tuple[list[float], list[float], list[ValidityFlag], bool]:
        flags: list[ValidityFlag] = []
        usable = True
        k_nodes: list[float] = []
        q_nodes: list[float] = []
        fuel_kwargs: dict[str, Any] = {}
        if fuel_k_id.startswith(("uo2_", "un_", "uc_")):
            fuel_kwargs["porosity"] = porosity
        if fuel_k_id.startswith("uo2_"):
            fuel_kwargs["burnup_MWd_kgU"] = burnup
            fuel_kwargs["irradiated"] = bool(irradiated)
        if fuel_k_id.startswith("mox_"):
            fuel_kwargs["porosity"] = porosity
            fuel_kwargs["burnup_at_pct"] = burnup / 9.375
            fuel_kwargs["irradiated"] = bool(irradiated)
        for i in range(n_f):
            k, fl, ok = _k_from_registry(fuel_k_id, temps[i], **fuel_kwargs)
            k_nodes.append(k)
            q_nodes.append(q_vol)
            flags.extend(fl)
            usable = usable and ok
        for i in range(n_c):
            k, fl, ok = _k_from_registry(clad_k_id, temps[n_f + i])
            k_nodes.append(k)
            q_nodes.append(0.0)
            flags.extend(fl)
            usable = usable and ok

        # Reconstruct surface temperatures from the outer fuel cell and inner
        # clad cell using q'' = q' / (2 pi r) and the cell-to-surface conduction drop.
        r_fo_guess, r_ci_guess, _, _ = hot_radii(temps[n_f - 1], temps[n_f])
        r_c_fuel = r_fi + (r_fo_guess - r_fi) * (n_f - 0.5) / n_f
        r_c_clad = r_ci_guess + (r_co - r_ci_guess) * 0.5 / n_c
        q_fuel = q_prime / (2.0 * math.pi * r_fo_guess)
        q_clad = q_prime / (2.0 * math.pi * r_ci_guess)
        t_fs = temps[n_f - 1] - q_fuel * (r_fo_guess - r_c_fuel) / k_nodes[n_f - 1]
        t_ci = temps[n_f] + q_clad * (r_c_clad - r_ci_guess) / k_nodes[n_f]
        r_fo_hot, r_ci_hot, exp_flags, exp_ok = hot_radii(t_fs, t_ci)
        flags.extend(exp_flags)
        usable = usable and exp_ok
        gap_width = r_ci_hot - r_fo_hot

        r_faces_fuel = [
            r_fi + (r_fo_hot - r_fi) * i / n_f for i in range(n_f + 1)
        ]
        r_faces_clad = [
            r_ci_hot + (r_co - r_ci_hot) * i / n_c for i in range(n_c + 1)
        ]

        if bonded:
            bond_rec = load_material(str(bond_material_id))
            bond_k_id = str(
                bond_rec["thermophysical_properties"]["thermal_conductivity_model"]["value"]
            )
            t_bond = 0.5 * (t_fs + t_ci)
            # Bond conductivity from the coolant/registry model. Pressure is required
            # for CoolProp fluids; liquid-metal bonds use the registry at T only.
            try:
                k_bond, fl, ok = _k_from_registry(bond_k_id, t_bond)
            except TypeError:
                if gap_pressure_MPa is None:
                    raise MissingTHInputError(
                        "bonded_fuel_conduction", ("gap_pressure_MPa",)
                    ) from None
                k_bond, fl, ok = _k_from_registry(
                    bond_k_id, t_bond, pressure_MPa=float(gap_pressure_MPa)
                )
            flags.extend(fl)
            usable = usable and ok
            if gap_width <= 0.0:
                raise ConductionError("bonded fuel hot gap width must remain positive")
            h_bond = k_bond / gap_width
            t_fuel = _solve_cylinder_fv(
                r_faces_fuel,
                k_nodes[:n_f],
                q_nodes[:n_f],
                outer_conductance_W_m2K=h_bond,
                outer_sink_temp_K=t_ci,
                outer_temp_K=None,
            )
            t_clad = _solve_cylinder_fv(
                r_faces_clad,
                k_nodes[n_f:],
                q_nodes[n_f:],
                outer_conductance_W_m2K=None,
                outer_sink_temp_K=None,
                outer_temp_K=t_co,
            )
            return t_fuel + t_clad, k_nodes, flags, usable

        gap_result = evaluate_gap_conductance(
            design,  # type: ignore[arg-type]
            gap_width_m=max(gap_width, 0.0),
            fuel_surface_temp_K=t_fs,
            clad_inner_temp_K=t_ci,
            gap_pressure_MPa=float(gap_pressure_MPa),
            fuel_outer_radius_m=r_fo_hot,
            clad_inner_radius_m=r_ci_hot,
            k_fuel_W_mK=k_nodes[n_f - 1],
            k_clad_W_mK=k_nodes[n_f],
            clad_material_id=str(clad_material_id),
        )
        flags.extend(gap_result.flags)
        usable = usable and gap_result.usable_for_final_margins
        t_fuel = _solve_cylinder_fv(
            r_faces_fuel,
            k_nodes[:n_f],
            q_nodes[:n_f],
            outer_conductance_W_m2K=gap_result.h_gap_W_m2K,
            outer_sink_temp_K=t_ci,
            outer_temp_K=None,
        )
        t_clad = _solve_cylinder_fv(
            r_faces_clad,
            k_nodes[n_f:],
            q_nodes[n_f:],
            outer_conductance_W_m2K=None,
            outer_sink_temp_K=None,
            outer_temp_K=t_co,
        )
        update.gap = gap_result  # type: ignore[attr-defined]
        update.gap_width = gap_width  # type: ignore[attr-defined]
        return t_fuel + t_clad, k_nodes, flags, usable

    update.gap = None  # type: ignore[attr-defined]
    update.gap_width = r_ci - r_fo  # type: ignore[attr-defined]
    temps, k_nodes, flags, usable, n_it = _iterate(
        n, t_init, update, tolerance_K=tol, max_iterations=max_it
    )
    # Recompute conductivity at the converged temperatures so the reported k
    # field matches the returned temperature field.
    temps, k_nodes, flags, usable = update(temps)
    r_centers = []
    r_fo_hot, r_ci_hot, _, _ = hot_radii(temps[n_f - 1], temps[n_f])
    for i in range(n_f):
        r0 = r_fi + (r_fo_hot - r_fi) * i / n_f
        r1 = r_fi + (r_fo_hot - r_fi) * (i + 1) / n_f
        r_centers.append(0.5 * (r0 + r1))
    for i in range(n_c):
        r0 = r_ci_hot + (r_co - r_ci_hot) * i / n_c
        r1 = r_ci_hot + (r_co - r_ci_hot) * (i + 1) / n_c
        r_centers.append(0.5 * (r0 + r1))
    gap_obj = None if bonded else update.gap  # type: ignore[attr-defined]
    if bonded:
        notes.append(
            f"bonded fuel: bond {bond_material_id} conductivity used directly; gas-gap model not applied"
        )
    flagged = bool(flags) or not usable
    return RadialConductionResult(
        r_m=tuple(r_centers),
        temp_K=tuple(temps),
        k_W_mK=tuple(k_nodes),
        fuel_center_K=temps[0],
        fuel_surface_K=temps[n_f - 1],
        clad_inner_K=temps[n_f],
        clad_outer_K=temps[-1],
        gap_width_m=float(update.gap_width),  # type: ignore[attr-defined]
        gap=gap_obj,
        iterations=n_it,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=(not flagged) and usable,
        notes=tuple(notes),
    )


def solve_triso_multilayer_conduction(
    *,
    kernel_radius_m: float,
    buffer_thickness_m: float,
    ipyc_thickness_m: float,
    sic_thickness_m: float,
    opyc_thickness_m: float,
    kernel_power_W: float,
    outer_temp_K: float,
    kernel_material_id: str,
    buffer_density_g_cm3: float,
    n_nodes_per_layer: int,
    temperature_tolerance_K: float,
    max_iterations: int,
    kernel_porosity: float | None = None,
    kernel_burnup_MWd_kgU: float | None = None,
    kernel_irradiated: bool | None = None,
) -> RadialConductionResult:
    """Spherical multilayer conduction through a TRISO particle."""
    r_k = float(_require("kernel_radius_m", kernel_radius_m))
    t_buf = float(_require("buffer_thickness_m", buffer_thickness_m))
    t_i = float(_require("ipyc_thickness_m", ipyc_thickness_m))
    t_sic = float(_require("sic_thickness_m", sic_thickness_m))
    t_o = float(_require("opyc_thickness_m", opyc_thickness_m))
    power = float(_require("kernel_power_W", kernel_power_W))
    t_out = float(_require("outer_temp_K", outer_temp_K))
    rho_buf = float(_require("buffer_density_g_cm3", buffer_density_g_cm3))
    n_layer = int(_require("n_nodes_per_layer", n_nodes_per_layer))
    tol = float(_require("temperature_tolerance_K", temperature_tolerance_K))
    max_it = int(_require("max_iterations", max_iterations))
    if n_layer < 2:
        raise ConductionError("n_nodes_per_layer must be >= 2")
    kernel_rec = load_material(str(kernel_material_id))
    kernel_k_id = str(
        kernel_rec["thermophysical_properties"]["thermal_conductivity_model"]["value"]
    )
    r_faces_layers = [
        0.0,
        r_k,
        r_k + t_buf,
        r_k + t_buf + t_i,
        r_k + t_buf + t_i + t_sic,
        r_k + t_buf + t_i + t_sic + t_o,
    ]
    layer_models = [
        kernel_k_id,
        "triso_buffer_k",
        "triso_pyc_k",
        "sic_snead_2007_k",
        "triso_pyc_k",
    ]
    r_faces: list[float] = [0.0]
    model_of_node: list[str] = []
    q_of_node: list[float] = []
    kernel_vol = (4.0 / 3.0) * math.pi * r_k**3
    q_kernel = power / kernel_vol
    for layer, model in enumerate(layer_models):
        r0, r1 = r_faces_layers[layer], r_faces_layers[layer + 1]
        for i in range(n_layer):
            r_faces.append(r0 + (r1 - r0) * (i + 1) / n_layer)
            model_of_node.append(model)
            q_of_node.append(q_kernel if layer == 0 else 0.0)
    n = len(model_of_node)

    def update(temps: list[float]) -> tuple[list[float], list[float], list[ValidityFlag], bool]:
        flags: list[ValidityFlag] = []
        usable = True
        k_nodes: list[float] = []
        for i, model in enumerate(model_of_node):
            kwargs: dict[str, Any] = {}
            if model == "triso_buffer_k":
                kwargs["rho_g_cm3"] = rho_buf
            if model.startswith("uo2_"):
                kwargs["porosity"] = float(_require("kernel_porosity", kernel_porosity))
                kwargs["burnup_MWd_kgU"] = float(
                    _require("kernel_burnup_MWd_kgU", kernel_burnup_MWd_kgU)
                )
                kwargs["irradiated"] = bool(_require("kernel_irradiated", kernel_irradiated))
            k, fl, ok = _k_from_registry(model, temps[i], **kwargs)
            k_nodes.append(k)
            flags.extend(fl)
            usable = usable and ok
        new_t = _solve_sphere_fv(r_faces, k_nodes, q_of_node, outer_temp_K=t_out)
        return new_t, k_nodes, flags, usable

    temps, k_nodes, flags, usable, n_it = _iterate(
        n, t_out, update, tolerance_K=tol, max_iterations=max_it
    )
    temps, k_nodes, flags, usable = update(temps)
    r_centers = tuple(0.5 * (r_faces[i] + r_faces[i + 1]) for i in range(n))
    flagged = bool(flags) or not usable
    return RadialConductionResult(
        r_m=r_centers,
        temp_K=tuple(temps),
        k_W_mK=tuple(k_nodes),
        fuel_center_K=temps[0],
        fuel_surface_K=temps[n_layer - 1],
        clad_inner_K=None,
        clad_outer_K=temps[-1],
        gap_width_m=None,
        gap=None,
        iterations=n_it,
        out_of_validity_range=flagged,
        flags=tuple(flags),
        usable_for_final_margins=(not flagged) and usable,
        notes=(
            "TRISO multilayer spherical conduction; cited layer k from the M4-T02 registry",
            "pebble-to-coolant heat transfer is M4-T07",
        ),
    )


def solve_verification_cylinder_constant_k(
    *,
    outer_radius_m: float,
    volumetric_heat_W_m3: float,
    conductivity_W_mK: float,
    surface_temp_K: float,
    n_nodes: int,
) -> RadialConductionResult:
    """Finite-volume solve with constant k, for analytic verification only."""
    r_o = float(outer_radius_m)
    n = int(n_nodes)
    r_faces = [r_o * i / n for i in range(n + 1)]
    k_nodes = [float(conductivity_W_mK)] * n
    q_nodes = [float(volumetric_heat_W_m3)] * n
    temps = _solve_cylinder_fv(
        r_faces,
        k_nodes,
        q_nodes,
        outer_conductance_W_m2K=None,
        outer_sink_temp_K=None,
        outer_temp_K=float(surface_temp_K),
    )
    r_centers = tuple(0.5 * (r_faces[i] + r_faces[i + 1]) for i in range(n))
    return RadialConductionResult(
        r_m=r_centers,
        temp_K=tuple(temps),
        k_W_mK=tuple(k_nodes),
        fuel_center_K=temps[0],
        fuel_surface_K=temps[-1],
        clad_inner_K=None,
        clad_outer_K=float(surface_temp_K),
        gap_width_m=None,
        gap=None,
        iterations=1,
        out_of_validity_range=False,
        flags=(),
        usable_for_final_margins=False,
        notes=(
            "verification-only constant-k solve; not a production conductivity model",
            ANALYTIC_CYLINDER_CITATION,
        ),
    )
