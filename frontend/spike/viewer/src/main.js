import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { resolveRadialStack } from "./resolveRadial.js";
import {
  applyBuildingVisible,
  applyExploded,
  applyFieldColors,
  buildReactorScene,
  estimateGpuBytes,
} from "./buildScene.js";
import { findMeshField } from "./heatmap.js";

const FIXTURE_URL = "/fixture/bwr4_mk1_feasibility.json";
const TALLY_CANDIDATES = ["/tally_summary.json", "/fixture/tally_summary.json"];

const viewport = document.getElementById("viewport");
const statusEl = document.getElementById("status");
const bannerEl = document.getElementById("banner");
const legendEl = document.getElementById("legend");
const metaEl = document.getElementById("meta");
const planCanvas = document.getElementById("core-plan");
const buildingToggle = document.getElementById("building-toggle");

const state = {
  view: "cutaway",
  building: false,
  fieldMode: "none",
  ready: false,
  loadMs: null,
  rendererString: "",
  vendorString: "",
};

function setBanner(text) {
  if (!text) {
    bannerEl.hidden = true;
    bannerEl.textContent = "";
    return;
  }
  bannerEl.hidden = false;
  bannerEl.textContent = text;
}

function setLegend(html) {
  if (!html) {
    legendEl.hidden = true;
    legendEl.innerHTML = "";
    return;
  }
  legendEl.hidden = false;
  legendEl.innerHTML = html;
}

function fillMeta(rows) {
  metaEl.innerHTML = rows
    .map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`)
    .join("");
}

function drawCorePlan(design) {
  const ctx = planCanvas.getContext("2d");
  const map = design.archetype_config.map;
  const ny = map.length;
  const nx = map[0].length;
  const w = planCanvas.width;
  const h = planCanvas.height;
  ctx.fillStyle = "#f4f6f9";
  ctx.fillRect(0, 0, w, h);
  const cell = Math.min((w - 8) / nx, (h - 8) / ny);
  const ox = (w - cell * nx) / 2;
  const oy = (h - cell * ny) / 2;
  for (let j = 0; j < ny; j += 1) {
    for (let i = 0; i < nx; i += 1) {
      const id = String(map[j][i]);
      if (id.includes("channel") || id.includes("fuel") || id.includes("assembly")) {
        ctx.fillStyle = "#3a3f46";
      } else if (id.includes("reflector")) {
        ctx.fillStyle = "#7f9bb3";
      } else {
        ctx.fillStyle = "#3d7ea6";
      }
      ctx.fillRect(ox + i * cell, oy + j * cell, Math.max(cell - 0.4, 0.6), Math.max(cell - 0.4, 0.6));
    }
  }
}

async function tryLoadTally() {
  for (const url of TALLY_CANDIDATES) {
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) {
        continue;
      }
      const json = await response.json();
      const field = findMeshField(json);
      if (field) {
        return { field, source: url };
      }
    } catch {
      // Missing optional tally file is expected in this spike.
    }
  }
  return null;
}

function rendererIdentity(renderer) {
  const gl = renderer.getContext();
  const ext = gl.getExtension("WEBGL_debug_renderer_info");
  const rendererString = ext
    ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)
    : gl.getParameter(gl.RENDERER);
  const vendorString = ext
    ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL)
    : gl.getParameter(gl.VENDOR);
  return { rendererString, vendorString };
}

async function boot() {
  const t0 = performance.now();
  const response = await fetch(FIXTURE_URL);
  if (!response.ok) {
    throw new Error(`Failed to load fixture: ${response.status}`);
  }
  const design = await response.json();
  const radial = resolveRadialStack(design);
  if (!radial) {
    throw new Error("Design declares no radial layers.");
  }

  const width = Math.max(viewport.clientWidth, 1);
  const height = Math.max(viewport.clientHeight, 1);
  const renderer = new THREE.WebGLRenderer({ antialias: false, preserveDrawingBuffer: true });
  renderer.setPixelRatio(1);
  renderer.setSize(width, height);
  renderer.localClippingEnabled = true;
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  viewport.appendChild(renderer.domElement);

  const identity = rendererIdentity(renderer);
  state.rendererString = identity.rendererString;
  state.vendorString = identity.vendorString;

  const clipX = new THREE.Plane(new THREE.Vector3(1, 0, 0), 0);
  const clipY = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const built = buildReactorScene(design, radial, { clippingPlanes: [clipX, clipY] });

  const camera = new THREE.PerspectiveCamera(38, width / height, 1, 20000);
  camera.up.set(0, 0, 1);
  const target = new THREE.Vector3(0, 0, (built.bounds.zMin + built.bounds.zMax) / 2);
  camera.position.set(built.bounds.radius * 1.85, -built.bounds.radius * 2.05, built.bounds.zMax + built.bounds.radius * 0.85);
  camera.lookAt(target);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.copy(target);
  controls.enableDamping = false;
  controls.update();

  const tally = await tryLoadTally();
  built.scene.add(camera);

  function resize() {
    const nextW = Math.max(viewport.clientWidth, 1);
    const nextH = Math.max(viewport.clientHeight, 1);
    camera.aspect = nextW / nextH;
    camera.updateProjectionMatrix();
    renderer.setSize(nextW, nextH);
  }
  window.addEventListener("resize", resize);

  function setClipping(enabled) {
    renderer.localClippingEnabled = enabled;
    for (const material of Object.values(built.materials)) {
      material.clippingPlanes = enabled ? [clipX, clipY] : [];
      material.needsUpdate = true;
    }
  }

  function renderOnce() {
    controls.update();
    renderer.render(built.scene, camera);
  }

  function applyView(view) {
    state.view = view;
    document.querySelectorAll(".tab").forEach((tab) => {
      tab.classList.toggle("is-active", tab.dataset.view === view);
    });
    if (view === "exploded") {
      setClipping(false);
      applyExploded(built, true);
      applyFieldColors(built, "materials");
      setBanner("");
      setLegend("");
    } else if (view === "field") {
      setClipping(true);
      applyExploded(built, false);
      if (tally) {
        const stats = applyFieldColors(built, "mesh", tally.field);
        state.fieldMode = "mesh";
        setBanner("");
        setLegend(
          `Quantity: ${tally.field.quantity}<br>Units: ${tally.field.unit}<br>Scale: shared heatmap<br>Range: ${stats.min} to ${stats.max}`,
        );
      } else {
        const stats = applyFieldColors(built, "synthetic");
        state.fieldMode = "synthetic";
        setBanner("synthetic test pattern, not physics. Criterion 5 NOT TESTED: no tally_summary.json mesh output in repo test data.");
        setLegend(
          `synthetic test pattern, not physics<br>Color pipeline only<br>Relative scale 0 to 1<br>Pattern range: ${stats.min.toFixed(4)} to ${stats.max.toFixed(4)}`,
        );
      }
    } else {
      setClipping(true);
      applyExploded(built, false);
      applyFieldColors(built, "materials");
      setBanner("");
      setLegend("");
    }
    applyBuildingVisible(built, state.building);
    renderOnce();
  }

  document.querySelectorAll(".tab").forEach((tab) => {
    tab.addEventListener("click", () => applyView(tab.dataset.view));
  });

  const hasBuilding = built.stats.buildingLayers > 0;
  buildingToggle.disabled = !hasBuilding;
  buildingToggle.checked = false;
  buildingToggle.addEventListener("change", () => {
    state.building = buildingToggle.checked;
    applyBuildingVisible(built, state.building);
    renderOnce();
  });

  drawCorePlan(design);
  applyView("cutaway");

  renderer.render(built.scene, camera);
  const loadMs = performance.now() - t0;
  state.loadMs = loadMs;
  state.ready = true;

  const gpuBytes = estimateGpuBytes(built.scene);
  fillMeta([
    ["Fixture", design.fixture_id],
    ["Radial source", radial.source],
    ["Core outer radius", `${radial.core_outer_radius_cm} cm`],
    ["Assemblies", String(built.stats.assemblies)],
    ["Pins", String(built.stats.pins)],
    ["Radial layers", String(built.stats.radialLayers)],
    ["Building layers", String(built.stats.buildingLayers)],
    ["Load to first frame", `${loadMs.toFixed(1)} ms`],
    ["Draw calls", String(renderer.info.render.calls)],
    ["Triangles", String(renderer.info.render.triangles)],
    ["GPU memory estimate", `${gpuBytes} bytes`],
    ["WebGL renderer", identity.rendererString],
  ]);
  statusEl.textContent = "Ready";

  controls.addEventListener("change", renderOnce);
  renderOnce();

  window.__RS_SPIKE__ = {
    ready: true,
    setView: applyView,
    setBuilding(visible) {
      if (!hasBuilding) {
        return false;
      }
      state.building = Boolean(visible);
      buildingToggle.checked = state.building;
      applyBuildingVisible(built, state.building);
      renderOnce();
      return true;
    },
    snapshot() {
      renderer.render(built.scene, camera);
      return {
        view: state.view,
        loadMs: state.loadMs,
        drawCalls: renderer.info.render.calls,
        triangles: renderer.info.render.triangles,
        gpuMemoryEstimateBytes: estimateGpuBytes(built.scene),
        rendererString: state.rendererString,
        vendorString: state.vendorString,
        fieldMode: state.fieldMode,
        stats: built.stats,
        fixtureId: design.fixture_id,
        radialSource: radial.source,
        hasBuilding,
      };
    },
    async orbitBenchmark({ frames = 180, building = true } = {}) {
      if (building && hasBuilding) {
        this.setBuilding(true);
      }
      const samples = [];
      const startAngle = Math.atan2(camera.position.y, camera.position.x);
      const radius = Math.hypot(camera.position.x, camera.position.y);
      const z = camera.position.z;
      for (let i = 0; i < frames; i += 1) {
        const tFrame = performance.now();
        const angle = startAngle + (i / frames) * Math.PI * 2;
        camera.position.set(Math.cos(angle) * radius, Math.sin(angle) * radius, z);
        camera.lookAt(controls.target);
        renderer.render(built.scene, camera);
        const gl = renderer.getContext();
        const pixel = new Uint8Array(4);
        gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, pixel);
        const dt = performance.now() - tFrame;
        samples.push(1000 / Math.max(dt, 1e-6));
      }
      samples.sort((a, b) => a - b);
      const pct = (p) => samples[Math.min(samples.length - 1, Math.max(0, Math.floor((p / 100) * (samples.length - 1))))];
      const mid = Math.floor(samples.length / 2);
      const median = samples.length % 2 ? samples[mid] : 0.5 * (samples[mid - 1] + samples[mid]);
      return {
        frames,
        medianFps: median,
        p5Fps: pct(5),
        minFps: samples[0],
        maxFps: samples[samples.length - 1],
        drawCalls: renderer.info.render.calls,
        triangles: renderer.info.render.triangles,
        gpuMemoryEstimateBytes: estimateGpuBytes(built.scene),
        rendererString: state.rendererString,
        vendorString: state.vendorString,
        loadMs: state.loadMs,
        buildingShown: Boolean(building && hasBuilding),
        buildingAvailable: hasBuilding,
      };
    },
  };
}

boot().catch((error) => {
  statusEl.textContent = "Failed";
  setBanner(String(error?.message ?? error));
  console.error(error);
});
