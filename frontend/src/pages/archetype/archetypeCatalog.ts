/**
 * Step 7 core archetype choices.
 * Names and descriptions are copied from the CA-L v3 design context.
 * Selecting an archetype stores the layout id in app memory only.
 * It does not load a prebuilt design, parameters, or materials.
 */

export type ArchetypeId =
  | "square_pin_lattice"
  | "hexagonal_pin_lattice"
  | "square_prismatic_block_core"
  | "hexagonal_prismatic_block_core"
  | "pebble_bed"
  | "concentric_rings";

export type ArchetypeGroupId = "lattices" | "prismatic_blocks" | "other";

export interface ArchetypeDefinition {
  id: ArchetypeId;
  group: ArchetypeGroupId;
  name: string;
  description: string;
}

export interface ArchetypeGroup {
  id: ArchetypeGroupId;
  heading: string;
}

export const ARCHETYPE_GROUPS: ArchetypeGroup[] = [
  { id: "lattices", heading: "LATTICES" },
  { id: "prismatic_blocks", heading: "PRISMATIC BLOCKS" },
  { id: "other", heading: "OTHER" },
];

export const ARCHETYPE_CATALOG: ArchetypeDefinition[] = [
  {
    id: "square_pin_lattice",
    group: "lattices",
    name: "Square Pin Lattice",
    description: "Rectangular fuel pin array with square pitch",
  },
  {
    id: "hexagonal_pin_lattice",
    group: "lattices",
    name: "Hexagonal Pin Lattice",
    description: "Triangular-pitch pin cluster in hex duct",
  },
  {
    id: "square_prismatic_block_core",
    group: "prismatic_blocks",
    name: "Square Prismatic Block",
    description: "Solid square moderator block with bored channels",
  },
  {
    id: "hexagonal_prismatic_block_core",
    group: "prismatic_blocks",
    name: "Hexagonal Prismatic Block",
    description: "Hexagonal graphite/solid block with fuel & coolant bores",
  },
  {
    id: "pebble_bed",
    group: "other",
    name: "Pebble Bed",
    description: "Packed spherical fuel pebbles in cylindrical core",
  },
  {
    id: "concentric_rings",
    group: "other",
    name: "Concentric Rings",
    description: "Nested annular fuel & coolant cylinders",
  },
];

export const ARCHETYPE_HEADER_TITLE = "Choose a core archetype";
export const ARCHETYPE_HEADER_LEAD =
  "Choose the core layout the reactor will be built from. Geometry and materials stay editable in the Reactor Workspace.";
export const ARCHETYPE_CONTEXT_CHIP = "Reactor · New design";
export const ARCHETYPE_FOOTER_NOTE =
  "One archetype is required. Homogeneous cores are not simulated.";
export const ARCHETYPE_OPEN_LABEL = "Open Reactor Workspace";
export const ARCHETYPE_GATE_REASON = ARCHETYPE_FOOTER_NOTE;
