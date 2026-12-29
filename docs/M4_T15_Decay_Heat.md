# M4-T15 Decay heat and required cooling time

Model ID: `ans_5_1_2005`.

Standard implemented: ANSI/ANS-5.1-2005.

## Owner deviation

The M4 ticket plan named a later edition of the decay-heat standard. On 28 December 2026 Astra, relayed by Nova, directed implementation of the public ANSI/ANS-5.1-2005 23-group tables reproduced in NRC Draft Regulatory Guide DG-3050, because the later edition is not available from NC State Libraries. This ticket follows that decision. No coefficient, function, model ID, or result string in this implementation is labeled as the later edition.

## Sources

| Item | Source | Page or table |
| --- | --- | --- |
| 23-group alpha and lambda for U-235, Pu-239, U-238, Pu-241 | ANSI/ANS-5.1-2005 as reproduced in NRC DG-3050, December 2016, ADAMS ML16139A215. Table 1 footnote: tabulated values from ANSI/ANS-5.1-2005. | DG-3050 Table 1, DG 3050 page 9 |
| Recoverable energy per fission Q | DG-3050 Table 2. Footnote: values from ISO 10645:1992(E). U-235 202.2, U-238 205.5, Pu-239 211.2, Pu-241 213.7 MeV. | DG-3050 Table 2, DG 3050 page 9 |
| Watt conversion | DG-3050 Appendix B footnote: 1 W = 6.243e12 MeV/s | DG-3050 Appendix B |
| Day length used for the Appendix A check | DG-3050 Table 4 footnote: 1 year = 3.1536e7 s. 3.1536e7 / 365 = 86400 s/day. | DG-3050 Table 4, page 13 |
| G(t) | RELAP-7 Theory Manual, INL/EXT-14-31366 Revision 3, printed March 2018. The manual states that the 1979, 1994, and 2005 standards use this correction factor. Equation: G(t) = 1.0 + (3.24e-6 + 5.23e-10 t) T^0.4 psi. Limits: 1.0 <= psi <= 3.0, T < 1.2614e8 s, t < 1e4 s. | Section 10.2, Equation (931), pages 218-219 |
| U-239 / Np-239 equations | RELAP-7 Section 10.3 prints the production and decay equations and states that default lambda and eta equal the values in the 1979, 1994, or 2005 standards. The numerical constants are not printed. | Section 10.3, Equations (933)-(935), page 219 |

NUREG/CR-6999 (ADAMS ML100850213) Table 3.2 reprints the same 23-group coefficients and cites ANSI/ANS-5.1-2005. The transcription used here is DG-3050 Table 1, checked against the page 9 image.

## Unavailable items

These items were not reproduced in DG-3050 and were not found as printed numerical tables in another public NRC/DOE document that cites the 2005 standard. Each is `source_coefficients_unavailable`. Evaluation of that item refuses.

- U-239 and Np-239 constants (decay constants and recoverable energies).
- Gmax(t) for cooling time at or above 1e4 s.
- Fission-product one-sigma uncertainty tables.

Because those terms are unavailable, every result from this model sets `usable_for_final_margins` to False.

## Items not included

The following ANSI/ANS-5.1-2014 additions are not included:

- Explicit Cs-134 treatment for cooling time at or above 1e4 s.
- Other-actinide terms used for long spent-fuel cooling.

The 1e4 s cutoff matches the G(t) refusal at t >= 1e4 s. Results with cooling time at or above 1e4 s carry the flag `later_standard_additions_not_included` and `usable_for_final_margins` False. U-239/Np-239 constants, Gmax(t) and the 2005 uncertainty tables remain `source_coefficients_unavailable` and refuse evaluation.

DG-3050 Tables 4, 5, and 6 are the draft regulatory-guide spent-fuel method (H(t), structural activation, and long-lived actinide coefficients). They are not the ANSI/ANS-5.1-2005 U-239/Np-239 method and are not used as a substitute.

## Check values

DG-3050 Appendix A, assembly C-64, cooling time 1633 days, Tables A.2, A.3, and A.4, pages A-1 and A-2, publishes fission-product decay heat uncorrected for neutron capture:

| Nuclide | Published PF (W/kgU) |
| --- | --- |
| U-235 | 0.7772 |
| Pu-239 | 0.5130 |
| U-238 | 0.1029 |
| Pu-241 | 0.1123 |
| Sum | 1.5054 |

The unit test recomputes those totals from Table 1, Table 2, and the published specific powers. Each nuclide total is required to match the published four-decimal value within 5e-5 W/kgU.

## Validity handling

- Missing irradiation history, fission fractions, reactor type, cooling time, or capture-correction inputs raise `MissingDecayHeatInputError`. Fractions are not defaulted and are not renormalized.
- Non-LWR reactor types are evaluated and flagged `lwr_only_applicability`, with `usable_for_final_margins` False.
- G(t) outside the RELAP-7 limits is not applied. The capture-corrected heat is None and the result is flagged `out_of_validity_range`.
- Required cooling time needs an explicit cooling capability and an explicit search upper bound. There is no default capability.

## Files

- `physics/thermal_hydraulics/decay_heat.py`
- `data/thermal_hydraulics/ans_5_1_2005_decay_heat.json`
- `docs/schemas/ans_5_1_2005_decay_heat.schema.json`
- `physics/tests/test_m4_t15_decay_heat.py`
