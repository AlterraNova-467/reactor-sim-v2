/** Spec shared heatmap scale. Display mapping only. */
export const HEATMAP_STOPS = [
  [0.0, 0x20 / 255, 0x4c / 255, 0xb5 / 255],
  [0.2, 0x16 / 255, 0x8f / 255, 0xce / 255],
  [0.4, 0x21 / 255, 0xc4 / 255, 0xc8 / 255],
  [0.6, 0xf2 / 255, 0xdc / 255, 0x4d / 255],
  [0.8, 0xf2 / 255, 0x9a / 255, 0x32 / 255],
  [1.0, 0xd9 / 255, 0x36 / 255, 0x2b / 255],
];

export function heatmapRgb(t) {
  const x = Math.min(1, Math.max(0, t));
  for (let i = 1; i < HEATMAP_STOPS.length; i += 1) {
    const a = HEATMAP_STOPS[i - 1];
    const b = HEATMAP_STOPS[i];
    if (x <= b[0] || i === HEATMAP_STOPS.length - 1) {
      const u = (x - a[0]) / (b[0] - a[0] || 1);
      return [a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u, a[3] + (b[3] - a[3]) * u];
    }
  }
  return [HEATMAP_STOPS[0][1], HEATMAP_STOPS[0][2], HEATMAP_STOPS[0][3]];
}

export function findMeshField(tallySummary) {
  const meshBlock = tallySummary?.mesh_3d_flux_heating ?? tallySummary?.tallies?.mesh_3d_flux_heating;
  if (!meshBlock || !meshBlock.mesh) {
    return null;
  }
  const flux = meshBlock.flux;
  const values = Array.isArray(flux?.mean) ? flux.mean : Array.isArray(flux?.values) ? flux.values : null;
  if (!values) {
    return null;
  }
  return {
    mesh: meshBlock.mesh,
    values,
    unit: flux.unit ?? tallySummary?.normalization?.flux_unit ?? "unit not declared",
    quantity: "neutron flux",
  };
}

export function sampleMesh(field, x, y, z) {
  const { mesh, values } = field;
  const xs = mesh.x_edges_cm;
  const ys = mesh.y_edges_cm;
  const zs = mesh.z_edges_cm;
  if (!xs || !ys || !zs) {
    return null;
  }
  const ix = binIndex(xs, x);
  const iy = binIndex(ys, y);
  const iz = binIndex(zs, z);
  if (ix < 0 || iy < 0 || iz < 0) {
    return null;
  }
  const nx = xs.length - 1;
  const ny = ys.length - 1;
  const index = iz * ny * nx + iy * nx + ix;
  const value = values[index];
  return Number.isFinite(value) ? value : null;
}

function binIndex(edges, value) {
  if (value < edges[0] || value > edges[edges.length - 1]) {
    return -1;
  }
  for (let i = 0; i < edges.length - 1; i += 1) {
    if (value >= edges[i] && value <= edges[i + 1]) {
      return i;
    }
  }
  return -1;
}
