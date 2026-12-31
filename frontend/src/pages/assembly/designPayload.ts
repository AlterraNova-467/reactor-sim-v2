/**
 * Build an in-memory design snapshot for the T43 pre-run gate.
 * Values come from Step 7, Step 8, and the Step 9 assembly session.
 * This payload is not written to the design schema (OQ-4).
 */

import type { ArchetypeId } from "../archetype/archetypeCatalog";
import type { SubpartRecord } from "../subparts/subpartTypes";
import { dimensionsFromSubpart, mmToCm } from "../../viewer/geometryFromSubparts";
import { latticeSize, type AssemblySessionState } from "./assemblySession";

function gateKind(kind: SubpartRecord["kind"]): string {
  if (kind === "fuel_pin") {
    return "pin";
  }
  if (kind === "prismatic_block") {
    return "block";
  }
  if (kind === "control_rod" || kind === "control_drum") {
    return "control_element";
  }
  if (kind === "pebble") {
    return "other_user_defined";
  }
  return "fuel_pellet";
}

function gateShape(part: SubpartRecord): { shape: string; geometry: Record<string, number> } | null {
  const dims = dimensionsFromSubpart(part);
  if (!dims) {
    return null;
  }
  if (part.kind === "prismatic_block") {
    return {
      shape: "square",
      geometry: {
        width_cm: mmToCm(dims.radialMm * 2),
        height_cm: mmToCm(dims.heightMm),
      },
    };
  }
  if (part.kind === "fuel_pin" && dims.innerRadialMm !== null) {
    return {
      shape: "annular",
      geometry: {
        inner_radius_cm: mmToCm(dims.innerRadialMm),
        outer_radius_cm: mmToCm(dims.radialMm),
        height_cm: mmToCm(dims.heightMm),
      },
    };
  }
  if (part.kind === "pebble") {
    const kernel = Number(part.geometry.triso_kernel_diameter_mm);
    if (!Number.isFinite(kernel) || kernel <= 0) {
      return null;
    }
    return {
      shape: "triso",
      geometry: {
        kernel_radius_cm: mmToCm(kernel / 2),
        compact_radius_cm: mmToCm(dims.radialMm),
      },
    };
  }
  return {
    shape: "circular",
    geometry: {
      outer_radius_cm: mmToCm(dims.radialMm),
      height_cm: mmToCm(dims.heightMm),
    },
  };
}

function squareArchetype(selected: ArchetypeId | null): ArchetypeId {
  if (selected === "square_prismatic_block_core") {
    return selected;
  }
  return "square_pin_lattice";
}

export function buildAssemblyDesignPayload(
  parts: SubpartRecord[],
  assembly: AssemblySessionState,
  archetype: ArchetypeId | null
): Record<string, unknown> | null {
  const size = latticeSize(assembly);
  if (!size) {
    return null;
  }
  const subParts = [];
  let maxHeightMm = 0;
  for (const part of parts) {
    const mapped = gateShape(part);
    if (!mapped) {
      continue;
    }
    const dims = dimensionsFromSubpart(part);
    if (dims && dims.heightMm > maxHeightMm) {
      maxHeightMm = dims.heightMm;
    }
    const record: Record<string, unknown> = {
      component_id: part.id,
      name: part.name,
      kind: gateKind(part.kind),
      shape: mapped.shape,
      geometry: mapped.geometry,
    };
    if (part.materialId) {
      record.material_id = part.materialId;
    }
    if (part.enrichmentWtPct.trim() !== "") {
      const enrichment = Number(part.enrichmentWtPct);
      if (Number.isFinite(enrichment)) {
        record.enrichment_wt_pct = enrichment;
      }
    }
    subParts.push(record);
  }
  const pitchCm = mmToCm(size.pitchMm);
  const heightCm = maxHeightMm > 0 ? mmToCm(maxHeightMm) : null;
  const archetypeId = squareArchetype(archetype);
  const archetypeConfig: Record<string, unknown> = {
    map: assembly.map.map((row) => [...row]),
  };
  if (archetypeId === "square_prismatic_block_core") {
    archetypeConfig.block_pitch_cm = pitchCm;
  } else {
    archetypeConfig.pitch_cm = pitchCm;
  }
  if (heightCm !== null) {
    archetypeConfig.height_cm = heightCm;
  }
  return {
    archetype: archetypeId,
    archetype_config: archetypeConfig,
    hierarchy: { sub_parts: subParts },
    sub_parts: subParts,
  };
}

export function parseFindingCell(location: string): { row: number; col: number } | null {
  const mapMatch = /map\[(\d+)\]\[(\d+)\]/.exec(location);
  if (mapMatch) {
    return { row: Number(mapMatch[1]), col: Number(mapMatch[2]) };
  }
  const rcMatch = /\br(\d+)c(\d+)\b/.exec(location);
  if (rcMatch) {
    return { row: Number(rcMatch[1]), col: Number(rcMatch[2]) };
  }
  return null;
}
