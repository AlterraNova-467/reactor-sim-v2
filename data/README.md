# Reactor Sim v2 Data Directory

This directory holds provenance-checked materials, correlations, and benchmarks (Section 1.7).

Milestone M1 ships schema and validation logic only. No material values, constants, or benchmark data are stored here in M1. The material catalog arrives in Milestone M2, sourced only from the authoritative references named in Section 2.4 and signed off by Nuclear engineer.

## Files

- `schema_validator.py`: validates JSON records against `docs/schemas/material.schema.json` and `docs/schemas/provenance.schema.json`, and runs the automated provenance scan required by Section 0.2.

## Provenance scan

Run from the repository root inside the `reactor_sim_v2` environment:

```
python data/schema_validator.py
```

The scan exits with status 1 if any JSON file under `data/` fails. It fails when:

- a material record does not satisfy `material.schema.json`, including any missing Section 2.4 field;
- any property-level provenance record lacks `source`, `source_citation`, or `computed_by`;
- a constant record lacks provenance metadata;
- any value is null (undefined values and placeholders block a run, Section 0.2);
- a composition vector does not sum to 100%, mixes wt% and at% bases, or a validity range has its minimum above its maximum.

`tests/test_provenance.py` runs this scan as part of `pytest`.
