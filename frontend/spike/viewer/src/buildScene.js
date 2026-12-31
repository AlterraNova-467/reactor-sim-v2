import * as THREE from "three";
import { heatmapRgb, sampleMesh } from "./heatmap.js";

const DISPLAY = {
  fuel: 0x5c564e,
  clad: 0x6a717a,
  channel: 0x8b939e,
  reflector: 0x8eabc0,
  water: 0x4a8eb4,
  vessel: 0xd0d6dc,
  absorber: 0x2b3138,
  building: 0xb7c0c8,
  background: 0xd5dbe3,
};

const SLICE_COUNT = 4;

function requirePart(parts, id) {
  const part = parts.get(id);
  if (!part) {
    throw new Error(`Design is missing sub-part ${id}`);
  }
  return part;
}

function axialBounds(design) {
  const layers = design.axial_layers ?? design.hierarchy?.axial_layers;
  if (!Array.isArray(layers) || layers.length === 0) {
    const height = Number(design.archetype_config?.height_cm);
    if (!(height > 0)) {
      throw new Error("Design declares neither axial_layers nor archetype_config.height_cm.");
    }
    return { zMin: 0, zMax: height, layers: [] };
  }
  let zMin = Infinity;
  let zMax = -Infinity;
  for (const layer of layers) {
    zMin = Math.min(zMin, Number(layer.z_bottom_cm));
    zMax = Math.max(zMax, Number(layer.z_top_cm));
  }
  if (!Number.isFinite(zMin) || !Number.isFinite(zMax) || zMax <= zMin) {
    throw new Error("axial_layers z bounds are invalid.");
  }
  return { zMin, zMax, layers };
}

function annulusGeometry(inner, outer, height, segments = 72) {
  const shape = new THREE.Shape();
  shape.absarc(0, 0, outer, 0, Math.PI * 2, false);
  if (inner > 0) {
    const hole = new THREE.Path();
    hole.absarc(0, 0, inner, 0, Math.PI * 2, true);
    shape.holes.push(hole);
  }
  return new THREE.ExtrudeGeometry(shape, {
    depth: height,
    bevelEnabled: false,
    curveSegments: segments,
    steps: 1,
  });
}

function solidMaterial(color, extras = {}) {
  return new THREE.MeshStandardMaterial({
    color,
    metalness: extras.metalness ?? 0.18,
    roughness: extras.roughness ?? 0.62,
    flatShading: false,
    side: THREE.DoubleSide,
    clippingPlanes: extras.clippingPlanes ?? [],
    clipIntersection: false,
  });
}

function cellCenter(i, j, nx, ny, pitch) {
  return {
    x: (i - (nx - 1) / 2) * pitch,
    y: ((ny - 1) / 2 - j) * pitch,
  };
}

function makeInstances(geometry, material, count) {
  const mesh = new THREE.InstancedMesh(geometry, material, Math.max(count, 1));
  mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  mesh.frustumCulled = false;
  mesh.count = count;
  return mesh;
}

function overlap(a0, a1, b0, b1) {
  const lo = Math.max(a0, b0);
  const hi = Math.min(a1, b1);
  return hi > lo ? [lo, hi] : null;
}

export function buildReactorScene(design, radial, options = {}) {
  const config = design.archetype_config;
  if (!config || !Array.isArray(config.map) || !config.map.length) {
    throw new Error("Spike currently builds square_prismatic_block_core designs with a map.");
  }
  const pitch = Number(config.block_pitch_cm);
  if (!(pitch > 0)) {
    throw new Error("archetype_config.block_pitch_cm is required.");
  }
  const map = config.map;
  const ny = map.length;
  const nx = map[0].length;
  const parts = new Map((design.sub_parts ?? []).map((part) => [part.component_id, part]));
  const axial = axialBounds(design);
  const fuelLayer = axial.layers.find((layer) => layer.feature === "enrichment_zone");
  const fuelBottom = fuelLayer ? Number(fuelLayer.z_bottom_cm) : axial.zMin;
  const fuelTop = fuelLayer ? Number(fuelLayer.z_top_cm) : axial.zMax;
  const fuelHeight = fuelTop - fuelBottom;
  const modelHeight = axial.zMax - axial.zMin;

  const clippingPlanes = options.clippingPlanes ?? [];
  const materials = {
    fuel: solidMaterial(DISPLAY.fuel, { clippingPlanes, metalness: 0.08, roughness: 0.78 }),
    channel: solidMaterial(DISPLAY.channel, { clippingPlanes, metalness: 0.22, roughness: 0.55 }),
    reflector: solidMaterial(DISPLAY.reflector, { clippingPlanes, metalness: 0.04, roughness: 0.7 }),
    water: solidMaterial(DISPLAY.water, { clippingPlanes, metalness: 0.02, roughness: 0.45 }),
    vessel: solidMaterial(DISPLAY.vessel, { clippingPlanes, metalness: 0.35, roughness: 0.42 }),
    absorber: solidMaterial(DISPLAY.absorber, { clippingPlanes, metalness: 0.12, roughness: 0.7 }),
    building: solidMaterial(DISPLAY.building, { clippingPlanes, metalness: 0.1, roughness: 0.8 }),
  };

  const root = new THREE.Group();
  root.name = "reactor-root";
  const assembledGroup = new THREE.Group();
  assembledGroup.name = "assembled";
  root.add(assembledGroup);
  const sliceGroups = [];
  const sliceHeight = modelHeight / SLICE_COUNT;
  const slices = [];
  for (let s = 0; s < SLICE_COUNT; s += 1) {
    const z0 = axial.zMin + s * sliceHeight;
    const z1 = s === SLICE_COUNT - 1 ? axial.zMax : z0 + sliceHeight;
    const group = new THREE.Group();
    group.name = `slice-${s}`;
    group.userData.sliceIndex = s;
    sliceGroups.push(group);
    root.add(group);
    slices.push({ z0, z1, group });
  }

  const fuelIds = new Set();
  const reflectorIds = new Set();
  const waterIds = new Set();
  for (const part of parts.values()) {
    if (part.kind === "block" || part.kind === "assembly") {
      fuelIds.add(part.component_id);
    } else if (part.kind === "reflector_element") {
      reflectorIds.add(part.component_id);
    } else if (part.kind === "coolant_region") {
      waterIds.add(part.component_id);
    }
  }

  const channels = config.block_channels ?? {};
  const walls = config.block_walls ?? {};
  let pinCount = 0;
  let assemblyCount = 0;
  let reflectorCount = 0;
  let waterCellCount = 0;
  for (let j = 0; j < ny; j += 1) {
    for (let i = 0; i < nx; i += 1) {
      const id = map[j][i];
      if (fuelIds.has(id)) {
        assemblyCount += 1;
        pinCount += (channels[id] ?? []).length;
      } else if (reflectorIds.has(id)) {
        reflectorCount += 1;
      } else if (waterIds.has(id)) {
        waterCellCount += 1;
      }
    }
  }

  const pinRadius = (() => {
    for (const id of fuelIds) {
      const placements = channels[id] ?? [];
      if (!placements.length) {
        continue;
      }
      const rod = requirePart(parts, placements[0].component_id);
      const radius = Number(rod.geometry?.outer_radius_cm);
      if (!(radius > 0)) {
        throw new Error(`Fuel rod ${rod.component_id} is missing geometry.outer_radius_cm.`);
      }
      return radius;
    }
    throw new Error("No fuel-rod placements found in block_channels.");
  })();

  let wallOuter = pitch;
  let wallThick = 0.05;
  for (const id of fuelIds) {
    const wall = walls[id];
    const part = requirePart(parts, id);
    const outer = Number(wall?.outer_width_cm ?? part.geometry?.width_cm);
    const inner = Number(wall?.inner_width_cm ?? outer);
    if (!(outer > 0)) {
      throw new Error(`Channel ${id} is missing a declared width.`);
    }
    wallOuter = outer;
    wallThick = Math.max(outer - inner, 0.05);
    break;
  }

  const reflectorWidth = (() => {
    const first = [...reflectorIds][0];
    return first ? Number(requirePart(parts, first).geometry?.width_cm ?? pitch) : pitch;
  })();
  const waterWidth = (() => {
    const first = [...waterIds][0];
    return first ? Number(requirePart(parts, first).geometry?.width_cm ?? pitch) : pitch;
  })();

  const dummy = new THREE.Object3D();
  const pinMeshes = [];
  const pinPositions = [];

  for (const slice of slices) {
    const fuelSpan = overlap(slice.z0, slice.z1, fuelBottom, fuelTop);
    if (fuelSpan) {
      const [z0, z1] = fuelSpan;
      const height = z1 - z0;
      const zMid = (z0 + z1) / 2;
      const pinGeom = new THREE.CylinderGeometry(pinRadius, pinRadius, height, 6, 1, false);
      pinGeom.rotateX(Math.PI / 2);
      const pinMesh = makeInstances(pinGeom, materials.fuel, pinCount);
      pinMesh.name = `fuel-pins-${slice.group.name}`;
      const wallGeom = new THREE.BoxGeometry(wallOuter, wallThick, height);
      const wallMesh = makeInstances(wallGeom, materials.channel, assemblyCount * 4);
      const reflectorGeom = new THREE.BoxGeometry(reflectorWidth, reflectorWidth, height);
      const reflectorMesh = makeInstances(reflectorGeom, materials.reflector, reflectorCount);
      const waterGeom = new THREE.BoxGeometry(waterWidth, waterWidth, height);
      const waterMesh = makeInstances(waterGeom, materials.water, waterCellCount);

      let pinIndex = 0;
      let wallIndex = 0;
      let reflectorIndex = 0;
      let waterIndex = 0;
      for (let j = 0; j < ny; j += 1) {
        for (let i = 0; i < nx; i += 1) {
          const id = map[j][i];
          const { x, y } = cellCenter(i, j, nx, ny, pitch);
          if (fuelIds.has(id)) {
            for (const place of channels[id] ?? []) {
              const px = x + Number(place.x_cm);
              const py = y + Number(place.y_cm);
              dummy.position.set(px, py, zMid);
              dummy.rotation.set(0, 0, 0);
              dummy.updateMatrix();
              pinMesh.setMatrixAt(pinIndex, dummy.matrix);
              if (slice.group.userData.sliceIndex === 2) {
                pinPositions.push({ x: px, y: py, z: fuelBottom + fuelHeight / 2 });
              }
              pinIndex += 1;
            }
            const offset = wallOuter / 2 - wallThick / 2;
            const wallSpecs = [
              [0, offset, 0],
              [0, -offset, 0],
              [offset, 0, Math.PI / 2],
              [-offset, 0, Math.PI / 2],
            ];
            for (const [dx, dy, rz] of wallSpecs) {
              dummy.position.set(x + dx, y + dy, zMid);
              dummy.rotation.set(0, 0, rz);
              dummy.updateMatrix();
              wallMesh.setMatrixAt(wallIndex, dummy.matrix);
              wallIndex += 1;
            }
          } else if (reflectorIds.has(id)) {
            dummy.position.set(x, y, zMid);
            dummy.rotation.set(0, 0, 0);
            dummy.updateMatrix();
            reflectorMesh.setMatrixAt(reflectorIndex, dummy.matrix);
            reflectorIndex += 1;
          } else if (waterIds.has(id)) {
            dummy.position.set(x, y, zMid);
            dummy.rotation.set(0, 0, 0);
            dummy.updateMatrix();
            waterMesh.setMatrixAt(waterIndex, dummy.matrix);
            waterIndex += 1;
          }
        }
      }
      pinMesh.count = pinIndex;
      wallMesh.count = wallIndex;
      reflectorMesh.count = reflectorIndex;
      waterMesh.count = waterIndex;
      pinMesh.instanceMatrix.needsUpdate = true;
      wallMesh.instanceMatrix.needsUpdate = true;
      reflectorMesh.instanceMatrix.needsUpdate = true;
      waterMesh.instanceMatrix.needsUpdate = true;
      pinMesh.userData.pinPositions = [];
      for (let j = 0; j < ny; j += 1) {
        for (let i = 0; i < nx; i += 1) {
          const id = map[j][i];
          if (!fuelIds.has(id)) {
            continue;
          }
          const { x, y } = cellCenter(i, j, nx, ny, pitch);
          for (const place of channels[id] ?? []) {
            pinMesh.userData.pinPositions.push({
              x: x + Number(place.x_cm),
              y: y + Number(place.y_cm),
              z: zMid,
            });
          }
        }
      }
      pinMesh.userData.explodedOnly = true;
      wallMesh.userData.explodedOnly = true;
      reflectorMesh.userData.explodedOnly = true;
      waterMesh.userData.explodedOnly = true;
      slice.group.add(pinMesh, wallMesh, reflectorMesh, waterMesh);
      pinMeshes.push(pinMesh);
    }

    const radialHeight = slice.z1 - slice.z0;
    for (const layer of radial.layers) {
      const geom = annulusGeometry(layer.inner_radius_cm, layer.outer_radius_cm, radialHeight);
      geom.translate(0, 0, slice.z0);
      let material = materials.vessel;
      if (
        layer.role === "downcomer" ||
        layer.material_id?.includes("h2o") ||
        layer.material_id?.includes("water")
      ) {
        material = materials.water;
      } else if (layer.role === "building_structure") {
        material = materials.building;
      } else if (layer.role === "reflector") {
        material = materials.reflector;
      }
      const mesh = new THREE.Mesh(geom, material);
      mesh.name = `${layer.layer_id}-${slice.group.name}`;
      mesh.userData.role = layer.role;
      if (layer.role === "building_structure") {
        mesh.visible = false;
      }
      mesh.userData.explodedOnly = true;
      mesh.visible = false;
      slice.group.add(mesh);
    }
  }

  for (const layer of radial.layers) {
    const geom = annulusGeometry(layer.inner_radius_cm, layer.outer_radius_cm, modelHeight);
    geom.translate(0, 0, axial.zMin);
    let material = materials.vessel;
    if (
      layer.role === "downcomer" ||
      layer.material_id?.includes("h2o") ||
      layer.material_id?.includes("water")
    ) {
      material = materials.water;
    } else if (layer.role === "building_structure") {
      material = materials.building;
    } else if (layer.role === "reflector") {
      material = materials.reflector;
    }
    const mesh = new THREE.Mesh(geom, material);
    mesh.name = `${layer.layer_id}-assembled`;
    mesh.userData.role = layer.role;
    mesh.userData.assembledOnly = true;
    if (layer.role === "building_structure") {
      mesh.visible = false;
    }
    assembledGroup.add(mesh);
  }

  {
    const height = fuelHeight;
    const zMid = fuelBottom + fuelHeight / 2;
    const pinGeom = new THREE.CylinderGeometry(pinRadius, pinRadius, height, 6, 1, false);
    pinGeom.rotateX(Math.PI / 2);
    const pinMesh = makeInstances(pinGeom, materials.fuel, pinCount);
    pinMesh.name = "fuel-pins-assembled";
    pinMesh.userData.assembledOnly = true;
    const wallGeom = new THREE.BoxGeometry(wallOuter, wallThick, height);
    const wallMesh = makeInstances(wallGeom, materials.channel, assemblyCount * 4);
    wallMesh.userData.assembledOnly = true;
    const reflectorGeom = new THREE.BoxGeometry(reflectorWidth, reflectorWidth, height);
    const reflectorMesh = makeInstances(reflectorGeom, materials.reflector, reflectorCount);
    reflectorMesh.userData.assembledOnly = true;
    const waterGeom = new THREE.BoxGeometry(waterWidth, waterWidth, height);
    const waterMesh = makeInstances(waterGeom, materials.water, waterCellCount);
    waterMesh.userData.assembledOnly = true;
    let pinIndex = 0;
    let wallIndex = 0;
    let reflectorIndex = 0;
    let waterIndex = 0;
    pinMesh.userData.pinPositions = [];
    for (let j = 0; j < ny; j += 1) {
      for (let i = 0; i < nx; i += 1) {
        const id = map[j][i];
        const { x, y } = cellCenter(i, j, nx, ny, pitch);
        if (fuelIds.has(id)) {
          for (const place of channels[id] ?? []) {
            const px = x + Number(place.x_cm);
            const py = y + Number(place.y_cm);
            dummy.position.set(px, py, zMid);
            dummy.rotation.set(0, 0, 0);
            dummy.updateMatrix();
            pinMesh.setMatrixAt(pinIndex, dummy.matrix);
            pinMesh.userData.pinPositions.push({ x: px, y: py, z: zMid });
            pinIndex += 1;
          }
          const offset = wallOuter / 2 - wallThick / 2;
          const wallSpecs = [
            [0, offset, 0],
            [0, -offset, 0],
            [offset, 0, Math.PI / 2],
            [-offset, 0, Math.PI / 2],
          ];
          for (const [dx, dy, rz] of wallSpecs) {
            dummy.position.set(x + dx, y + dy, zMid);
            dummy.rotation.set(0, 0, rz);
            dummy.updateMatrix();
            wallMesh.setMatrixAt(wallIndex, dummy.matrix);
            wallIndex += 1;
          }
        } else if (reflectorIds.has(id)) {
          dummy.position.set(x, y, zMid);
          dummy.rotation.set(0, 0, 0);
          dummy.updateMatrix();
          reflectorMesh.setMatrixAt(reflectorIndex, dummy.matrix);
          reflectorIndex += 1;
        } else if (waterIds.has(id)) {
          dummy.position.set(x, y, zMid);
          dummy.rotation.set(0, 0, 0);
          dummy.updateMatrix();
          waterMesh.setMatrixAt(waterIndex, dummy.matrix);
          waterIndex += 1;
        }
      }
    }
    pinMesh.count = pinIndex;
    wallMesh.count = wallIndex;
    reflectorMesh.count = reflectorIndex;
    waterMesh.count = waterIndex;
    pinMesh.instanceMatrix.needsUpdate = true;
    wallMesh.instanceMatrix.needsUpdate = true;
    reflectorMesh.instanceMatrix.needsUpdate = true;
    waterMesh.instanceMatrix.needsUpdate = true;
    assembledGroup.add(pinMesh, wallMesh, reflectorMesh, waterMesh);
    pinMeshes.unshift(pinMesh);
  }

  const bladePart = [...parts.values()].find((part) => part.kind === "control_element");
  const bladePositions = design.control_blade_positions_cm ?? [];
  if (bladePart && bladePositions.length) {
    const thickness = Number(bladePart.geometry?.thickness_cm);
    const width = Number(bladePart.geometry?.width_cm);
    const length = Number(bladePart.geometry?.length_cm ?? fuelHeight);
    if (!(thickness > 0 && width > 0 && length > 0)) {
      throw new Error("Control blade geometry is incomplete.");
    }
    for (const slice of slices) {
      const span = overlap(slice.z0, slice.z1, fuelBottom, fuelBottom + length);
      if (!span) {
        continue;
      }
      const [z0, z1] = span;
      const bladeGeom = new THREE.BoxGeometry(width, thickness, z1 - z0);
      const bladeMesh = makeInstances(bladeGeom, materials.absorber, bladePositions.length * 2);
      let b = 0;
      for (const pos of bladePositions) {
        dummy.position.set(Number(pos[0]), Number(pos[1]), (z0 + z1) / 2);
        dummy.rotation.set(0, 0, 0);
        dummy.updateMatrix();
        bladeMesh.setMatrixAt(b, dummy.matrix);
        b += 1;
        dummy.rotation.set(0, 0, Math.PI / 2);
        dummy.updateMatrix();
        bladeMesh.setMatrixAt(b, dummy.matrix);
        b += 1;
      }
      bladeMesh.instanceMatrix.needsUpdate = true;
      bladeMesh.userData.explodedOnly = true;
      slice.group.add(bladeMesh);
    }
    const bladeGeom = new THREE.BoxGeometry(width, thickness, length);
    const bladeMesh = makeInstances(bladeGeom, materials.absorber, bladePositions.length * 2);
    bladeMesh.userData.assembledOnly = true;
    let b = 0;
    for (const pos of bladePositions) {
      dummy.position.set(Number(pos[0]), Number(pos[1]), fuelBottom + length / 2);
      dummy.rotation.set(0, 0, 0);
      dummy.updateMatrix();
      bladeMesh.setMatrixAt(b, dummy.matrix);
      b += 1;
      dummy.rotation.set(0, 0, Math.PI / 2);
      dummy.updateMatrix();
      bladeMesh.setMatrixAt(b, dummy.matrix);
      b += 1;
    }
    bladeMesh.instanceMatrix.needsUpdate = true;
    assembledGroup.add(bladeMesh);
  }

  const buildingMeshes = [];
  root.traverse((obj) => {
    if (obj.userData?.role === "building_structure") {
      buildingMeshes.push(obj);
    }
  });

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(DISPLAY.background);
  scene.add(root);

  scene.add(new THREE.HemisphereLight(0xf4f7fb, 0x8a939c, 1.05));
  const key = new THREE.DirectionalLight(0xffffff, 1.35);
  key.position.set(420, -280, 640);
  scene.add(key);
  const fill = new THREE.DirectionalLight(0xd9e2ec, 0.7);
  fill.position.set(-360, 300, 220);
  scene.add(fill);
  const coreFill = new THREE.DirectionalLight(0xffffff, 0.55);
  coreFill.position.set(180, -80, 120);
  scene.add(coreFill);

  const bounds = {
    radius: Math.max(
      radial.layers[radial.layers.length - 1]?.outer_radius_cm ?? radial.core_outer_radius_cm,
      radial.core_outer_radius_cm,
    ),
    zMin: axial.zMin,
    zMax: axial.zMax,
    height: modelHeight,
  };

  return {
    scene,
    root,
    assembledGroup,
    sliceGroups,
    pinMeshes,
    pinMesh: pinMeshes[0],
    materials,
    buildingMeshes,
    bounds,
    axial,
    stats: {
      assemblies: assemblyCount,
      pins: pinCount,
      reflectorCells: reflectorCount,
      waterCells: waterCellCount,
      controlBlades: bladePositions.length,
      radialLayers: radial.layers.length,
      buildingLayers: buildingMeshes.length,
    },
    display: DISPLAY,
  };
}

export function applyExploded(built, exploded) {
  const gap = built.bounds.height * 0.18;
  const mid = (built.sliceGroups.length - 1) / 2;
  built.assembledGroup.visible = !exploded;
  built.sliceGroups.forEach((group, index) => {
    group.visible = exploded;
    group.position.z = exploded ? (index - mid) * gap : 0;
    group.traverse((obj) => {
      if (obj.userData?.explodedOnly) {
        obj.visible = exploded && obj.userData.role !== "building_structure";
      }
    });
  });
}

export function applyBuildingVisible(built, visible) {
  for (const mesh of built.buildingMeshes) {
    if (mesh.userData?.assembledOnly) {
      mesh.visible = visible && built.assembledGroup.visible;
    } else if (mesh.userData?.explodedOnly) {
      mesh.visible = visible && !built.assembledGroup.visible;
    } else {
      mesh.visible = visible;
    }
  }
}

export function applyFieldColors(built, mode, meshField) {
  let min = Infinity;
  let max = -Infinity;
  const samplesByMesh = [];
  for (const mesh of built.pinMeshes) {
    const positions = mesh.userData.pinPositions;
    const samples = new Array(mesh.count);
    for (let i = 0; i < mesh.count; i += 1) {
      const p = positions[i];
      let value = null;
      if (mode === "mesh" && meshField) {
        value = sampleMesh(meshField, p.x, p.y, p.z);
      } else if (mode === "synthetic") {
        const r = Math.hypot(p.x, p.y) / built.bounds.radius;
        const z = (p.z - built.axial.zMin) / built.bounds.height;
        value = (1 - r) * Math.sin(Math.PI * z);
      }
      samples[i] = value;
      if (value != null) {
        min = Math.min(min, value);
        max = Math.max(max, value);
      }
    }
    samplesByMesh.push(samples);
  }
  if (mode === "materials") {
    built.materials.fuel.color.setHex(DISPLAY.fuel);
  } else {
    built.materials.fuel.color.setHex(0xffffff);
  }
  built.materials.fuel.needsUpdate = true;
  const color = new THREE.Color();
  built.pinMeshes.forEach((mesh, meshIndex) => {
    if (!mesh.instanceColor) {
      mesh.instanceColor = new THREE.InstancedBufferAttribute(new Float32Array(mesh.count * 3), 3);
    }
    const samples = samplesByMesh[meshIndex];
    for (let i = 0; i < mesh.count; i += 1) {
      if (mode === "materials" || samples[i] == null || !(max > min)) {
        color.setHex(DISPLAY.fuel);
      } else {
        const [r, g, b] = heatmapRgb((samples[i] - min) / (max - min));
        color.setRGB(r, g, b);
      }
      mesh.setColorAt(i, color);
    }
    mesh.instanceColor.needsUpdate = true;
  });
  return { min, max, count: built.stats.pins };
}

export function estimateGpuBytes(scene) {
  let bytes = 0;
  scene.traverse((obj) => {
    const geom = obj.geometry;
    if (!geom) {
      return;
    }
    for (const attr of Object.values(geom.attributes)) {
      bytes += attr.array.byteLength;
    }
    if (geom.index) {
      bytes += geom.index.array.byteLength;
    }
    if (obj.instanceMatrix) {
      bytes += obj.instanceMatrix.array.byteLength;
    }
    if (obj.instanceColor) {
      bytes += obj.instanceColor.array.byteLength;
    }
  });
  return bytes;
}
