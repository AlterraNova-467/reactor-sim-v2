/**
 * Three.js assembly scene built from user sub-part dimensions and lattice placements.
 * Approach follows the M5-T30 spike: instanced meshes, clipping-plane cutaway,
 * axial exploded slices. No reactor building, containment, or heatmap.
 */

import * as THREE from "three";
import type { SubpartRecord } from "../pages/subparts/subpartTypes";
import { dimensionsFromSubpart } from "./geometryFromSubparts";

const DISPLAY = {
  fuel: 0x5c564e,
  control: 0x2b3138,
  clad: 0x6a717a,
  background: 0xd5dbe3,
};

export interface AssemblySceneInput {
  parts: SubpartRecord[];
  map: string[][];
  pitchMm: number;
  tab: "cutaway" | "exploded";
}

export interface AssemblySceneBounds {
  radius: number;
  zMin: number;
  zMax: number;
}

export interface BuiltAssemblyScene {
  root: THREE.Group;
  bounds: AssemblySceneBounds;
  clippingPlanes: THREE.Plane[];
}

function colorFor(part: SubpartRecord): number {
  if (part.kind === "control_rod" || part.kind === "control_drum") {
    return DISPLAY.control;
  }
  if (part.kind === "fuel_pin") {
    return DISPLAY.clad;
  }
  return DISPLAY.fuel;
}

function makeMesh(part: SubpartRecord, clippingPlanes: THREE.Plane[]): THREE.Mesh | null {
  const dims = dimensionsFromSubpart(part);
  if (!dims) {
    return null;
  }
  const material = new THREE.MeshStandardMaterial({
    color: colorFor(part),
    metalness: 0.16,
    roughness: 0.62,
    clippingPlanes,
    clipIntersection: false,
    side: THREE.DoubleSide,
  });
  let geometry: THREE.BufferGeometry;
  if (dims.shape === "box") {
    geometry = new THREE.BoxGeometry(dims.radialMm * 2, dims.radialMm * 2, dims.heightMm);
  } else if (dims.shape === "sphere") {
    geometry = new THREE.SphereGeometry(dims.radialMm, 24, 16);
  } else {
    geometry = new THREE.CylinderGeometry(dims.radialMm, dims.radialMm, dims.heightMm, 24, 1, false);
    geometry.rotateX(Math.PI / 2);
  }
  const mesh = new THREE.Mesh(geometry, material);
  mesh.userData.radialMm = dims.radialMm;
  mesh.userData.heightMm = dims.heightMm;
  mesh.userData.partId = part.id;
  return mesh;
}

function cellCenter(row: number, col: number, rows: number, cols: number, pitchMm: number) {
  return {
    x: (col - (cols - 1) / 2) * pitchMm,
    y: ((rows - 1) / 2 - row) * pitchMm,
  };
}

export function buildAssemblyScene(input: AssemblySceneInput): BuiltAssemblyScene {
  const root = new THREE.Group();
  const clippingPlanes =
    input.tab === "cutaway"
      ? [new THREE.Plane(new THREE.Vector3(1, 0, 0), 0), new THREE.Plane(new THREE.Vector3(0, 1, 0), 0)]
      : [];
  const partsById = new Map(input.parts.map((part) => [part.id, part]));
  const rows = input.map.length;
  const cols = rows > 0 ? input.map[0].length : 0;
  let zMax = 0;
  let radius = Math.max(input.pitchMm, 1);

  const sliceCount = input.tab === "exploded" ? 5 : 1;
  for (let row = 0; row < rows; row += 1) {
    for (let col = 0; col < cols; col += 1) {
      const partId = input.map[row][col];
      if (!partId) {
        continue;
      }
      const part = partsById.get(partId);
      if (!part) {
        continue;
      }
      const dims = dimensionsFromSubpart(part);
      if (!dims) {
        continue;
      }
      const { x, y } = cellCenter(row, col, rows, cols, input.pitchMm);
      radius = Math.max(radius, Math.hypot(x, y) + dims.radialMm);
      if (input.tab === "exploded") {
        const sliceH = dims.heightMm / sliceCount;
        const gap = sliceH * 0.35;
        zMax = Math.max(zMax, sliceH * sliceCount + gap * (sliceCount - 1));
        for (let s = 0; s < sliceCount; s += 1) {
          const mesh = makeMesh(part, clippingPlanes);
          if (!mesh) {
            continue;
          }
          mesh.scale.z = 1 / sliceCount;
          mesh.position.set(x, y, sliceH * s + sliceH / 2 + gap * s);
          mesh.name = part.id + "-r" + row + "c" + col + "-s" + s;
          root.add(mesh);
        }
      } else {
        const mesh = makeMesh(part, clippingPlanes);
        if (!mesh) {
          continue;
        }
        zMax = Math.max(zMax, dims.heightMm);
        mesh.position.set(x, y, dims.heightMm / 2);
        mesh.name = part.id + "-r" + row + "c" + col;
        root.add(mesh);
      }
    }
  }

  if (zMax <= 0) {
    zMax = input.pitchMm;
  }

  return {
    root,
    bounds: { radius, zMin: 0, zMax },
    clippingPlanes,
  };
}

export function disposeAssemblyScene(root: THREE.Group): void {
  root.traverse((node) => {
    const mesh = node as THREE.Mesh;
    if (mesh.geometry) {
      mesh.geometry.dispose();
    }
    const material = mesh.material;
    if (Array.isArray(material)) {
      material.forEach((item) => item.dispose());
    } else if (material) {
      material.dispose();
    }
  });
}

export const ASSEMBLY_BACKGROUND = DISPLAY.background;
