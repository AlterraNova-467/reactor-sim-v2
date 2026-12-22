# M4-T03 Full-Core 3D TH Mesh, Channel Map, Power Mapping and Explicit TH Inputs

Branch: ticket/M4-T03, from ticket/M4-T02 at a3a8a1a.

## Explicit TH design inputs

docs/schemas/design.schema.json thermal_hydraulics gains optional, explicit user-declared
fields. None has a schema default, and no code supplies a default:

- natural_circulation_loop: delta_z_m, hot_leg_height_m, cold_leg_height_m, and segments
  (segment_id, role, length_m, hydraulic_diameter_m, flow_area_m2, elevation_change_m).
- form_loss_coefficients: list of location (inlet, outlet, spacer_grid, bend, fitting,
  other_user_defined), K >= 0, and a citation or label (at least one required).
- gap_fill_gas: gas_species (single species or mole-fraction list), cold_fill_pressure_MPa,
  fill_temperature_K, optional fuel/clad surface roughness in m, optional fuel/clad
  emissivities, optional contact_pressure_MPa.
- surface_roughness_m and emissivity for channel walls and thermal radiation.

physics/thermal_hydraulics/inputs.py provides require_th_inputs(design, calculation) and
named wrappers. Missing required inputs raise MissingTHInputError listing every missing
field. Calculations covered: natural_circulation_loop_balance (loop plus segments plus
delta_z_m or both leg heights), form_losses, fuel_clad_gap_conductance (fill-gas species,
cold fill pressure, fill temperature, fuel and clad roughness, fuel and clad emissivities,
per approved record GAP-CONDUCTANCE-CTF), rough_wall_friction, thermal_radiation.

## 3D TH mesh and channel map (physics/thermal_hydraulics/mesh.py)

build_th_mesh(design, axial_zone_edges_cm=..., axial_zones=..., radial_zone_edges_cm=...)
returns TH columns (fuel pin, fuel channel or bed zone with its coolant region) and 3D TH
cells indexed by (channel_id, radial_position, axial_zone). Column positions are world
(x, y) coordinates in the OpenMC frame.

- Square pin lattice: pin-centered subchannel A = p^2 - pi r_o^2, P_wetted = P_heated =
  2 pi r_o, D_h = 4 A / P_wetted. Cylindrical clip positions are excluded as in M2.
- Hexagonal pin lattice: A = (sqrt(3)/2) p^2 - pi r_o^2, same perimeters. Positions follow
  the OpenMC HexLattice index conventions for orientations y and x.
- Block cores: pins inside blocks use the pin pitch (minimum centre distance between
  declared placements) with square or hexagonal unit cells; BWR channel boxes use the
  inner wall width for the block coolant area. Pins inside an annular coolant tube (RBMK
  pressure tube) use the tube D_h = 4 A_flow / P_wetted, with equal shares of tube flow
  area and wetted perimeter per fuel pin. Blocks with separate fuel and coolant channels
  associate each fuel channel with its nearest coolant channel.
- Pebble beds: axial/radial bed zones; solid packing fraction from
  target_packing_fraction, void fraction eps = 1 - packing fraction, pebble diameter from
  the pebble sub-part, superficial bed area A_bed = pi R^2.
- Molten-salt channels: concentric_rings designs; D_h = 2 (r_outer - r_inner), flow area
  pi (r_outer^2 - r_inner^2).

Axial zones: with declared axial_layers, zones are uniform subdivisions of the core height
matching the M3 tally axial mesh; each zone must be fully fuel or fully non-fuel. Without
axial_layers, axial_zones or axial_zone_edges_cm must be given; nothing is defaulted.

Hidden fixtures: AP1000 41,448 columns, BWR/4 Mk1 37,436 columns, RBMK-1000 28,098
columns; every column position matches a fuel-instance world position.

## Power mapping (physics/thermal_hydraulics/power_mapping.py)

Pin lattices and block cores: per-pin per-axial-zone power comes from the
pin_axial_fission_power tally in the run statepoint, normalized with
normalization.power_scale_W_per_eV from the tally summary. tally_summary.json stores only
the hot-pin axial profile, so the statepoint is required; axial shapes are never assumed.
Instances are matched to TH columns by world position computed from OpenMC instance paths
(lattice offsets included).

Pebble beds and concentric ring channels: mesh_3d_flux_heating fission power voxels are
assigned to bed radial zones or ring channels by voxel-centre radius and to axial zones by
the mesh z edges. Power outside declared channels raises PowerMappingError.

Each mapped cell reports Q_iz [W] and its std, q'''_iz [W/m^3] (fuel volume for pins, bed
or channel volume for pebble beds and ring channels), q'_iz [kW/m] and q''_iz [W/m^2].

Conservation: sum(Q_iz) and the source tally sum are compared with
normalization.thermal_power_W within relative tolerance 1e-6 (the M3 pin-power
normalization check tolerance); violations raise PowerConservationError. The relative
residuals are reported.

Hot-pin q'(z): the mapped hot pin uses dz_cm = (z_top - z_bottom) / axial_zones exactly as
peaking.py, and the mapped profile must equal hot_pin_axial_lhgr exactly.

Margin usability: usable_for_final_margins is the logical AND of the M3
peaking_and_hot_pin flag, verified and source_converged when present; if no status is
present it is False. A run not usable for final margins stays False.

## Open notes

- physics/neutronics/tallies.py _resolve_instance_xy_cm uses the regex
  r"^l(d+)(([^)]+))$", which never matches lattice tokens such as l269(6,0). Stored
  center_xy_cm values for nested block cores are therefore assembly-local, not world
  coordinates. M4-T03 computes world coordinates itself and does not modify tallies.py
  (outside the M4-T03 allowed files). Recommend a separate fix ticket.
- tally_summary.json does not store the full per-pin axial field; mapping pin and block
  cores requires the run statepoint. Storing the field in tally_summary would need a
  tallies.py change outside M4-T03.
- Quick-preset test runs use few particles, so many axial zones carry zero power; the
  mapping, conservation and exact hot-pin checks are unaffected.
- Pin subchannels assume bare rods; the M2 design format declares no wire-wrap geometry.
