# M5-T21 Building-layer dose readout

Track A, UI-free. This note records the building-layer dose readout, the operating-source limit, the concrete retrieval, and the BWR/4 biological-shield dimension check.

## Dose readout

The dose path remains the existing M3-T20 outermost building-layer readout in `physics/neutronics/shielding.py`. No containment tally, containment shape, or weight window was added.

Every shielding dose result carries this exact label:

`cylindrical approximation at the building boundary, operating source`

The same string is stored on `dose_readout_label` in the result and in `docs/schemas/shielding_dose_result.schema.json`. The label is not dose at the drywell, torus, or containment shell.

The source is the operating fission source only. `source_state` is `operating` and `source_model` is `operating_fission`. A design that requests a shutdown, accident, or decay source is rejected with `non_operating_source_rejected`.

## Concrete

PNNL-15870 Rev. 2, Detwiler, McConn, Grimes, Upton, and Engel, April 2021, "Compendium of Material Composition Data for Radiation Transport Modeling", was downloaded and read. Material #109, "Concrete, Regulatory Concrete (developed for U.S. NRC)", is printed on document pages 93 and 94. The page image shows density `2.3` g/cm3. The elemental weight-fraction column prints the MCNP sign convention. The printed magnitudes are H `0.010000`, O `0.532000`, Na `0.029000`, Al `0.034000`, Si `0.337000`, Ca `0.044000`, and Fe `0.014000`. The comments cite SCALE ORNL/TM-2005/39 Version 6.2.3, Section 7.2, Table 7.2.5, and LA-UR-09-0380 page 135.

A catalog record was not added. `docs/schemas/material.schema.json` requires `nominal_temp_K`, `density_correlation`, `valid_temp_range_K`, `valid_pressure_range_MPa`, and `s_alpha_beta_table`, and every property provenance record requires temperature and pressure ranges. PNNL-15870 Rev. 2 pages 93 and 94 do not state a temperature, a pressure range, or a density correlation. Those schema fields are `source to be identified`. No composition file was written, because filling those fields would have required values that were not read in the retrieved entry. `physics/materials/catalog.py` also does not load `data/materials/shielding/`. That loader is outside this ticket.

## BWR/4 biological shield

The BWR/4 Mk I feasibility fixture is the Peach Bottom Unit 2 reference core. Its radial stack previously ended at the pressure vessel.

NRC ADAMS ML19077A253, Peach Bottom Atomic Power Station Subsequent License Renewal Application Supplement No. 4, dated March 18, 2019, was opened and read. The sacrificial shield wall is described as a 27-inch thick cylindrical structure with an inside diameter of 24 feet. Peach Bottom UFSAR Revision 27, Chapter 12, ML19114A159, Section 12.3.4.2, was also opened. It states that the sacrificial shield is approximately 2 ft 3 in thick and that the drywell biological shield uses more than 8 ft of concrete. The drywell biological-shield inner and outer radii were not confirmed. "More than 8 ft" is a lower bound, not a radius.

The sacrificial-shield dimensions were written to `tests/fixtures/feasibility/bwr4_mk1_feasibility.json` as radial layer `bw.biological_shield`, role `biological_shield`, inner radius 365.76 cm and outer radius 434.34 cm. Those radii are the cited 24 ft inside diameter and 27 inch thickness converted with 1 ft = 30.48 cm and 1 in = 2.54 cm. The layer citation is ML19077A253. No `material_id` was assigned, because the cited concrete record was not shipped and no other catalog material is the Peach Bottom shield concrete. A declared radial layer without `material_id` fails closed with `UNDEFINED_RADIAL_MATERIAL`. The unfilled annulus between the existing vessel outer radius and the cited shield inner radius is reported as `RADIAL_LAYER_GAP`. The model builder exports that shield cell as void when `material_id` is absent. The drywell biological shield was not substituted. AP1000 and RBMK fixtures were not changed. The layer is the sacrificial shield wall, which ML19077A253 describes as the reactor vessel shield wall. It is not the drywell biological shield. `physics/tests/test_prerun_registry.py` is outside this ticket and still expects the BWR/4 fixture to pass prerun with an empty warning set.

The annulus between the pressure-vessel outer radius already in the fixture and a 24 ft inside diameter was not filled. No gap width was copied from a cited table.

## Out of scope

No frontend file was changed. `docs/schemas/design.schema.json`, `physics/geometry/subparts.py`, and `physics/geometry/shapes.py` were not changed.
