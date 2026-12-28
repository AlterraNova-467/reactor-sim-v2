# M4-T10 Radial Conduction and Fuel-Clad Gap

Ticket: M4-T10 (temperature-, burnup- and porosity-dependent radial fuel and clad conduction with an explicit fuel-clad gap conductance model)
Branch: cursor/m4-t10-radial-conduction-gap-61cd
Inputs: docs/M4_Correlation_Approval_Record.md items 14 and 15; approved records RADIAL-CONDUCTION-TEMPERATURE-DEPENDENT-K, GAP-CONDUCTANCE-CTF, BONDED-METALLIC-FUEL and TRISO-PEBBLE-MULTILAYER-CONDUCTION; M4-T02 registry; M4-T03 mesh and gap inputs; M4-T04 coolant properties.

## Modules

| Module | Role |
| --- | --- |
| physics/materials/thermal_expansion.py | Cited length ratios for gap-width change |
| physics/thermal_hydraulics/gap.py | CTF gap conductance, SI conversion of the printed US-unit equations |
| physics/thermal_hydraulics/conduction.py | Finite-volume radial conduction, bonded fuel, TRISO multilayer, analytic verification |

Constant conductivity is not used in production solves (NN-46). The constant-k cylinder solve exists only as a verification reference for the finite-volume discretisation.

## Radial conduction

The steady equation `(1/r) d/dr (r k dT/dr) + q''' = 0` is solved by cell-centred finite volumes in the fuel and the clad, iterated on temperature-dependent k from the M4-T02 registry. UO2 uses `uo2_iaea_1496_k_T_Bu_p` with explicit porosity, burnup and irradiated flag. Required numerical inputs (`n_fuel_nodes`, `n_clad_nodes`, `temperature_tolerance_K`, `max_iterations`) are caller-declared and never defaulted.

The outer boundary is the clad outer temperature. Coolant-side heat-transfer coefficients belong to later M4 tickets. All mapped zone heat is deposited in the fuel; that assumption is recorded on the result.

Verification: the analytic solution `T(r) = T_s + q''' (R^2 - r^2) / (4 k)` is reproduced by the finite-volume solver. IAEA-TECDOC-1496 Section 6.1.1.3 Table 1 gives `dL/L = 0.730` percent at 1000 K; the Martin length-ratio formula matches that tabulated value within 0.01 percentage points.

## Gap width

Gap width follows cited thermal expansion, not the CTF constant fuel coefficient `1e-5 1/K` in CTF Section 11.1.1.

- UO2: IAEA-TECDOC-1496 Section 6.1.1.3 Eqs. (1) and (2), Martin (1988).
- Zircaloy diametral: IAEA-TECDOC-1496 Section 6.2.1.5 Eq. (4), 300-1083 K. Points outside that range are evaluated with Eq. (4) and flagged. IAEA states that diametral equations for the transition and beta phase are not recommended.
- Other catalog solids: the cited linear alpha already encoded in the M2 density correlation.

Relocation, swelling, creep and elastic deformation remain Later (Rev 5 Section 2.6).

## Gap conductance

`h_gap = h_gas + h_contact + h_rad` (CTF Eq. 443).

| Term | Citation | Notes |
| --- | --- | --- |
| Open-gap gas | CTF Eq. (445): `h_gas = k_gas / (t_g + 1.845 (g1+g2))` | t_g and jump distances in feet in the source; converted to SI |
| Closed-gap gas | CTF Eq. (446); closed when `t_g < 1.8 (R1+R2)` | denominator floor `1e-6` ft as printed |
| Contact factor C | CTF Eq. (447): `C = 1.98 exp(-8.8e-5 Pint)` | CTF does not print the Pint unit; GAPCON-THERMAL-2 (Beyer et al., 1975) states P in psi for the same coefficient |
| Mixture k | CTF Eq. (448) | |
| Jump distance | CTF Eq. (449) | k in BTU/(hr ft F), T in K, P in psia |
| Accommodation | CTF Eqs. (450), (451) | |
| Contact | CTF Eqs. (452)-(455), Mikic/Todreas | Rf, Rc in inches; Rf in microinches for Eq. (455) |
| Radiation | CTF Eqs. (456), (457) | sigma = 1.714e-9 BTU/(hr ft^2 R^4) as printed |
| Meyer hardness | CTF Eq. (700) | Zircaloy, N/m^2 |

Fill-gas conductivity: CoolProp 8.1.0 for helium, xenon, argon, hydrogen and nitrogen. Krypton uses CTF Table 20 because CoolProp 8.1.0 has no krypton thermal-conductivity model.

Required gap inputs from M4-T03 (`require_gap_fill_gas`) plus explicit operating `gap_pressure_MPa`. Cold fill pressure is not substituted for operating pressure. CTF Eq. (435) needs plenum volume and gas inventory, which the design schema does not carry.

## Bonded fuel and TRISO

Sodium- or lead-bonded metallic fuel uses the bond conductivity directly. The gas-gap model is not applied.

TRISO particles use spherical finite volumes through kernel, buffer, IPyC, SiC and OPyC with registry layer conductivities. Buffer conductivity requires explicit `rho_g_cm3`. Pebble-to-coolant heat transfer is M4-T07.

## Unavailable or refused items

- CTF Eq. (454) does not define n for `0.0001 <= Pint/HZ <= 0.001`. Evaluation is refused in that band.
- CTF Eq. (455) is undefined for fuel roughness `<= 5.738` microinches. Evaluation is refused.
- Contact conductance for non-zirconium-alloy clad is refused because Meyer hardness Eq. (700) is the Zircaloy correlation.
- Operating gap pressure from CTF Eq. (435) is unavailable without plenum volume and gas inventory.
- Hastelloy-N conductivity remains `source_coefficients_unavailable` from M4-T02; a Hastelloy-N clad conduction solve refuses.

## Out-of-range rule

Out-of-range conductivity, expansion or gap states are evaluated with the cited expression and flagged `out_of_validity_range` with `usable_for_final_margins = False`. Values are not clamped.
