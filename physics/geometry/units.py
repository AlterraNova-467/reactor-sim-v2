"""Nuclear-SI internal unit system and input/output conversion helpers (Section 2.1).

Internal physics calculations always use Nuclear-SI:
- length: cm
- temperature: K (delta-K labelled separately)
- density: g/cm^3
- pressure: MPa
- thermal power: MWt
- reactivity: dk/k
- enrichment: wt% only
"""

from __future__ import annotations

NUCLEAR_SI_UNITS: dict[str, str] = {
    "length": "cm",
    "temperature": "K",
    "temperature_delta": "delta-K",
    "density": "g/cm^3",
    "pressure": "MPa",
    "power": "MWt",
    "linear_heat_rate": "kW/m",
    "heat_flux": "MW/m^2",
    "power_density": "W/cm^3",
    "mass_flow_rate": "kg/s",
    "reactivity": "dk/k",
    "flux": "n/(cm^2*s)",
    "energy": "eV",
    "burnup": "MWd/kgU",
    "enrichment": "wt%",
}

KELVIN_OFFSET = 273.15


def mm_to_cm(value_mm: float) -> float:
    return float(value_mm) / 10.0


def cm_to_mm(value_cm: float) -> float:
    return float(value_cm) * 10.0


def m_to_cm(value_m: float) -> float:
    return float(value_m) * 100.0


def cm_to_m(value_cm: float) -> float:
    return float(value_cm) / 100.0


def c_to_k(temp_c: float) -> float:
    temp_k = float(temp_c) + KELVIN_OFFSET
    if temp_k <= 0.0:
        raise ValueError(f"Temperature {temp_c} deg C ({temp_k} K) must be above 0 K")
    return temp_k


def k_to_c(temp_k: float) -> float:
    if float(temp_k) <= 0.0:
        raise ValueError(f"Temperature {temp_k} K must be above 0 K")
    return float(temp_k) - KELVIN_OFFSET
