/**
 * Mirror of physics/geometry/radial/resolve.py data selection.
 * Reads declared layers only. Does not invent radii or materials.
 */

const RADIUS_AGREE_TOL_CM = 1.0e-6;

export class RadialResolveError extends Error {
  constructor(code, message) {
    super(`${code}: ${message}`);
    this.code = code;
  }
}

function requireNumber(item, key, location) {
  if (!(key in item) || item[key] === null || item[key] === undefined) {
    throw new RadialResolveError(
      "radial_layer_radius_missing",
      `Radial layer at ${location} is missing ${key}.`,
    );
  }
  const value = Number(item[key]);
  if (!Number.isFinite(value)) {
    throw new RadialResolveError(
      "radial_layer_radius_invalid",
      `Radial layer at ${location} field ${key} must be a finite number in cm.`,
    );
  }
  return value;
}

function parseLayer(item, location) {
  if (!item || typeof item !== "object") {
    throw new RadialResolveError("radial_layers_invalid", `${location} must be an object.`);
  }
  const layerId = item.layer_id;
  const role = item.role;
  if (typeof layerId !== "string" || !layerId.trim()) {
    throw new RadialResolveError("radial_layer_id_missing", `${location} is missing layer_id.`);
  }
  if (typeof role !== "string" || !role.trim()) {
    throw new RadialResolveError("radial_layer_role_missing", `Radial layer ${layerId} is missing role.`);
  }
  const inner = requireNumber(item, "inner_radius_cm", location);
  const outer = requireNumber(item, "outer_radius_cm", location);
  if (inner < 0 || outer <= inner) {
    throw new RadialResolveError(
      "radial_layer_invalid",
      `Radial layer ${layerId} radii are invalid.`,
    );
  }
  return {
    layer_id: layerId,
    role,
    inner_radius_cm: inner,
    outer_radius_cm: outer,
    material_id: item.material_id ?? null,
  };
}

function hierarchyLayers(design) {
  const hierarchy = design.hierarchy;
  if (!hierarchy || typeof hierarchy !== "object") {
    return null;
  }
  const raw = hierarchy.radial_layers;
  if (raw == null) {
    return null;
  }
  if (!Array.isArray(raw)) {
    throw new RadialResolveError(
      "radial_layers_invalid",
      "hierarchy.radial_layers must be an array of radial layer objects.",
    );
  }
  if (raw.length === 0) {
    return null;
  }
  return raw.map((item, idx) => parseLayer(item, `hierarchy.radial_layers[${idx}]`));
}

function legacyStack(design) {
  const raw = design.radial_stack;
  if (raw == null) {
    return null;
  }
  if (typeof raw !== "object") {
    throw new RadialResolveError(
      "radial_stack_invalid",
      "Legacy radial_stack must be an object with core_outer_radius_cm and layers.",
    );
  }
  return raw;
}

function layersAgree(left, right) {
  if (left.length !== right.length) {
    return false;
  }
  for (let i = 0; i < left.length; i += 1) {
    const a = left[i];
    const b = right[i];
    if (a.layer_id !== b.layer_id || a.role !== b.role) {
      return false;
    }
    if (Math.abs(a.inner_radius_cm - b.inner_radius_cm) > RADIUS_AGREE_TOL_CM) {
      return false;
    }
    if (Math.abs(a.outer_radius_cm - b.outer_radius_cm) > RADIUS_AGREE_TOL_CM) {
      return false;
    }
    if ((a.material_id || null) !== (b.material_id || null)) {
      return false;
    }
  }
  return true;
}

function deriveHierarchyCoreOuterRadiusCm(design) {
  const config = design.archetype_config;
  if (!config || typeof config !== "object") {
    throw new RadialResolveError(
      "core_outer_radius_underivable",
      "Cannot derive core_outer_radius_cm: archetype_config is missing.",
    );
  }
  const clip = config.cylindrical_clip;
  if (clip && Number.isFinite(Number(clip.radius_cm)) && Number(clip.radius_cm) > 0) {
    return Number(clip.radius_cm);
  }
  if (config.cylinder_radius_cm != null) {
    const radius = Number(config.cylinder_radius_cm);
    if (!(radius > 0)) {
      throw new RadialResolveError(
        "core_outer_radius_underivable",
        `cylinder_radius_cm must be > 0, got ${config.cylinder_radius_cm}`,
      );
    }
    return radius;
  }
  const grid = config.map;
  const pitchRaw = config.block_pitch_cm ?? config.pitch_cm;
  if (Array.isArray(grid) && grid.length && Array.isArray(grid[0]) && grid[0].length && pitchRaw != null) {
    const nx = grid[0].length;
    const ny = grid.length;
    const pitch = Number(pitchRaw);
    return 0.5 * Math.hypot(nx * pitch, ny * pitch);
  }
  throw new RadialResolveError(
    "core_outer_radius_underivable",
    "Cannot derive core_outer_radius_cm from declared geometry.",
  );
}

export function resolveRadialStack(design) {
  const hierarchy = hierarchyLayers(design);
  const legacy = legacyStack(design);

  let legacyLayers = null;
  let legacyRadius = null;
  if (legacy) {
    const rawLayers = legacy.layers ?? [];
    if (!Array.isArray(rawLayers)) {
      throw new RadialResolveError("radial_stack_invalid", "radial_stack.layers must be an array.");
    }
    if (rawLayers.length || "core_outer_radius_cm" in legacy) {
      legacyLayers = rawLayers.map((item, idx) => parseLayer(item, `radial_stack.layers[${idx}]`));
      const radius = Number(legacy.core_outer_radius_cm);
      if (!(radius > 0)) {
        throw new RadialResolveError(
          "core_outer_radius_invalid",
          `radial_stack.core_outer_radius_cm must be > 0 cm, got ${legacy.core_outer_radius_cm}`,
        );
      }
      legacyRadius = radius;
    }
  }

  if (hierarchy == null && legacyLayers == null) {
    return null;
  }

  if (hierarchy != null && legacyLayers != null) {
    const derived = deriveHierarchyCoreOuterRadiusCm(design);
    const radiusAgrees =
      legacyRadius != null && Math.abs(derived - legacyRadius) <= RADIUS_AGREE_TOL_CM;
    if (!layersAgree(hierarchy, legacyLayers) || !radiusAgrees) {
      throw new RadialResolveError(
        "radial_layers_conflict",
        "hierarchy.radial_layers and legacy radial_stack disagree; refusing to choose one.",
      );
    }
    return { source: "hierarchy", core_outer_radius_cm: derived, layers: hierarchy };
  }

  if (hierarchy != null) {
    return {
      source: "hierarchy",
      core_outer_radius_cm: deriveHierarchyCoreOuterRadiusCm(design),
      layers: hierarchy,
    };
  }

  return {
    source: "radial_stack",
    core_outer_radius_cm: legacyRadius,
    layers: legacyLayers,
  };
}
