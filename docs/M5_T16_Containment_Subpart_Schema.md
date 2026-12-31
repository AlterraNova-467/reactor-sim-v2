# M5-T16 Containment and internals sub-part schema and records

Ticket: M5-T16 (Track A, UI-free)
Governing sources: Rev 5 Amendment A.2; NE-12; `AGENTS.md`
Date: 2026-12-31

This ticket adds schema and record support so a user can define containment and vessel-internals sub-parts. Records are user-created. They are not templates and not presets. No plant dimension is populated here. Fixture population is M5-T19 and M5-T20.

## Placement

Containment and internals records live in the optional slot `hierarchy.plant_subparts`.

They are not stored in:

- `hierarchy.sub_parts` (core lattice library)
- `hierarchy.radial_layers`
- top-level `radial_stack`

`physics.geometry.subparts.SubPartLibrary` continues to read only `hierarchy.sub_parts`. The OpenMC model builder continues to extract only that list. Adding `plant_subparts` therefore leaves core geometry export unchanged.

`hierarchy.radial_layers` remains the canonical radial-layer store from M5-T29. This ticket does not add containment layers to either radial location.

## Schema version

Design `schema_version` stays `1.0.0`.

`hierarchy.plant_subparts` is an optional additive slot. Existing saved designs remain valid. `additionalProperties` remains false on the design, hierarchy, and plant-subpart objects. `src-tauri/src/library.rs` is unchanged and no migration is added.

## Kind choice: generic kinds plus `plant_role`

NE-12 names plant-specific equipment. The schema uses generic `kind` values plus a required user-entered `plant_role` label. That keeps one record type across BWR/4 Mark I, AP1000, and RBMK-1000, and it avoids shipping plant-named templates.

| Generic `kind` | NE-12 coverage |
| --- | --- |
| `containment_shell` | BWR/4 Mark I drywell; AP1000 steel containment vessel; RBMK-1000 accident localization system compartment |
| `suppression_pool` | BWR/4 Mark I torus / suppression pool; RBMK-1000 pressure-suppression pool |
| `pool` | AP1000 IRWST, a pool equivalent and not a suppression pool |
| `building` | BWR/4 Mark I reactor building; AP1000 shield building; RBMK-1000 reactor building |
| `jet_pump` | BWR/4 Mark I jet pump. Opened AP1000 and RBMK sources do not name a jet-pump equivalent |
| `steam_separator` | BWR/4 Mark I steam separator; RBMK-1000 steam drum-separator |
| `steam_dryer` | BWR/4 Mark I steam dryer. Opened AP1000 and RBMK sources do not name a separate reactor steam dryer |
| `circulation_loop` | BWR/4 Mark I recirculation loop; AP1000 reactor coolant loop; RBMK-1000 main circulation loop |
| `circulation_pump` | BWR/4 Mark I recirculation pump; AP1000 canned-motor reactor coolant pump; RBMK-1000 main circulation pump |
| `steam_generator_internals` | AP1000 steam generator internals |
| `distribution_header` | RBMK-1000 group distribution header |

`plant_role` is a free non-empty label so the user names the plant-specific role. Recommended labels used in tests include `drywell`, `mark_i_torus`, `irwst`, `reactor_building`, `steel_containment_vessel`, and `rbmk_group_distribution_header`. The loader rejects `kind` `suppression_pool` with `plant_role` `irwst`.

Core `hierarchy.sub_parts` kinds are unchanged. A containment kind on a core sub-part is rejected.

## Shapes

New shapes in `physics/geometry/shapes.py`:

| Shape | Required dimensions | Volume | Area |
| --- | --- | --- | --- |
| `sphere` | `radius_cm` = R | `(4/3) pi R^3` | `4 pi R^2` |
| `dome` | `sphere_radius_cm` = R, `cap_height_cm` = h, `0 < h <= 2R` | `(1/3) pi h^2 (3R - h)` | curved shell `2 pi R h`; closed cap adds the base disk `pi a^2` with `a^2 = h (2R - h)` |
| `lightbulb` | `sphere_radius_cm` = Rs, `cylinder_radius_cm` = Rc <= Rs, `cylinder_height_cm` = Hc | sphere-cylinder union defined below | outer union area defined below |
| `torus` | `major_radius_cm` = R, `minor_radius_cm` = r, `R > r` | `2 pi^2 R r^2` | `4 pi^2 R r` |
| `box` | `length_cm` = L, `width_cm` = W, `height_cm` = H | `L W H` | `2 (L W + L H + W H)` |

Lightbulb solid: the cylinder is coaxial with the sphere and starts at the plane where the sphere cross-section equals Rc:

- `z_join = sqrt(Rs^2 - Rc^2)`
- cap height `h = Rs - z_join`
- cap volume `V_cap = (1/3) pi h^2 (3 Rs - h)`
- union volume `V = (4/3) pi Rs^3 + pi Rc^2 Hc - V_cap`
- outer area `A = 4 pi Rs^2 - 2 pi Rs h + 2 pi Rc Hc + pi Rc^2`

Plant records may also use existing `circular`, `annular`, `square`, `plate`, and `hexagonal` shapes. Those helpers remain the M2 core shapes. Volume and area formulas above apply to the five new shapes.

## Cited dimensions

Every present plant dimension is an object, never a bare number.

When the source is identified, the object carries:

- `value` (required)
- `source.document`
- `source.identifier` (ADAMS accession or other public identifier)
- optional `source.table_or_figure`
- optional `source.page`

When the source is not identified, `source` is the literal `source to be identified` and `value` stays absent. A record in that state validates. Missing dimension keys stay absent. No default dimension is supplied.

Placement coordinates `x_cm`, `y_cm`, `z_cm`, and `rotation_deg` use the same source rule and may be signed.

## Out of scope

- Plant dimension values and hidden fixtures (M5-T19, M5-T20)
- Geometry bookkeeping result files (M5-T18)
- Containment dose, recirculation losses, structural screening, and steady containment thermal physics
- Viewer rendering (Track B, hard UI gate)
- `SOURCES.md`, `docs/ASSUMPTIONS.md`, and `docs/PHYSICS_METHODS.md` (M5-T27)

## Verification

`physics/tests/test_m5_t16_containment_schema.py` covers each new kind and shape, unknown-field rejection, unidentified sources, missing source objects, closed-form volume and area, fixture identity, and unchanged core `geometry.xml` when `plant_subparts` are present.
