#!/usr/bin/env node
/**
 * One-command headless capture and benchmark for the M5-T30 spike.
 * Never opens a visible Chrome window.
 *
 * From the repository root:
 *   node frontend/spike/viewer/scripts/run_headless.mjs
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";
import { launchHeadlessChrome } from "./chromeSession.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const spikeRoot = path.resolve(here, "..");
const frontendRoot = path.resolve(spikeRoot, "../..");
const repoRoot = path.resolve(frontendRoot, "..");
const screenshotDir = path.join(spikeRoot, "screenshots");
const resultsPath = path.join(spikeRoot, "screenshots", "benchmark_results.json");
const port = 5180;
const debugPort = 9230 + Math.floor(Math.random() * 200);
const width = 1440;
const height = 900;

function viteBin() {
  const bin = path.join(
    frontendRoot,
    "node_modules",
    ".bin",
    process.platform === "win32" ? "vite.cmd" : "vite",
  );
  if (!fs.existsSync(bin)) {
    throw new Error("frontend/node_modules is missing. Run npm --prefix frontend ci first.");
  }
  return bin;
}

async function waitForHttp(url, attempts = 80) {
  for (let i = 0; i < attempts; i += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) {
        return;
      }
    } catch {
      // retry
    }
    await delay(150);
  }
  throw new Error(`Server did not become ready: ${url}`);
}

function startVite() {
  const child = spawn(
    viteBin(),
    ["--config", path.join(spikeRoot, "vite.config.mjs"), "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
    {
      cwd: frontendRoot,
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      // Windows cannot spawn .cmd shims (vite.cmd / npm / npx) without a shell.
      shell: process.platform === "win32",
    },
  );
  child.stdout.on("data", (chunk) => process.stdout.write(chunk));
  child.stderr.on("data", (chunk) => process.stderr.write(chunk));
  return child;
}

async function waitForSpike(session) {
  for (let i = 0; i < 80; i += 1) {
    const ready = await session.evaluate("Boolean(window.__RS_SPIKE__ && window.__RS_SPIKE__.ready)");
    if (ready) {
      return;
    }
    const banner = await session.evaluate("document.getElementById('banner')?.textContent || ''");
    if (banner && banner.toLowerCase().includes("fail")) {
      throw new Error(`Spike failed to boot: ${banner}`);
    }
    await delay(150);
  }
  const status = await session.evaluate("document.getElementById('status')?.textContent || ''");
  throw new Error(`Spike did not become ready. Status: ${status}`);
}

async function captureView(session, view, filename) {
  await session.evaluate(`window.__RS_SPIKE__.setView(${JSON.stringify(view)})`);
  await delay(250);
  const shot = await session.send("Page.captureScreenshot", { format: "png", fromSurface: true });
  const out = path.join(screenshotDir, filename);
  fs.writeFileSync(out, Buffer.from(shot.data, "base64"));
  const snap = await session.evaluate("window.__RS_SPIKE__.snapshot()");
  return { file: out, snap };
}

async function main() {
  fs.mkdirSync(screenshotDir, { recursive: true });
  const vite = startVite();
  let chrome = null;
  try {
    await waitForHttp(`http://127.0.0.1:${port}/`);
    chrome = await launchHeadlessChrome({ port: debugPort, width, height });
    await chrome.session.send("Page.navigate", { url: `http://127.0.0.1:${port}/` });
    await waitForSpike(chrome.session);

    const cutaway = await captureView(chrome.session, "cutaway", "step9_cutaway.png");
    const exploded = await captureView(chrome.session, "exploded", "step9_exploded.png");
    const field = await captureView(chrome.session, "field", "step12_field.png");

    await chrome.session.evaluate("window.__RS_SPIKE__.setView('cutaway')");
    const bench = await chrome.session.evaluate(
      "window.__RS_SPIKE__.orbitBenchmark({ frames: 36, building: true })",
      true,
    );

    const renderer = bench.rendererString || cutaway.snap.rendererString;
    const software = /swiftshader|llvmpipe|softpipe|software|microsoft basic render/i.test(renderer);
    const results = {
      measured_at_utc: new Date().toISOString(),
      host: {
        platform: process.platform,
        release: process.release?.name ?? "node",
      },
      viewport_px: { width, height },
      fixture: "tests/fixtures/feasibility/bwr4_mk1_feasibility.json",
      chrome_path: chrome.chromePath,
      webgl_renderer: renderer,
      webgl_vendor: bench.vendorString,
      renderer_class: software ? "software" : "hardware_or_unknown",
      software_renderer: software,
      load_ms_json_to_first_frame: bench.loadMs,
      orbit_frames: bench.frames,
      median_fps: bench.medianFps,
      p5_fps: bench.p5Fps,
      min_fps: bench.minFps,
      max_fps: bench.maxFps,
      draw_calls: bench.drawCalls,
      triangles: bench.triangles,
      gpu_memory_estimate_bytes: bench.gpuMemoryEstimateBytes,
      building_available: bench.buildingAvailable,
      building_shown_during_benchmark: bench.buildingShown,
      field_mode: field.snap.fieldMode,
      screenshots: [
        "frontend/spike/viewer/screenshots/step9_cutaway.png",
        "frontend/spike/viewer/screenshots/step9_exploded.png",
        "frontend/spike/viewer/screenshots/step12_field.png",
      ],
      fps_method:
        "Orbit FPS is 1000 / measured frame time. Each sample sets the camera, calls renderer.render, then readPixels() to force completion. Headless Chrome on this path does not provide a reliable requestAnimationFrame clock.",
      notes: software
        ? "Numbers were measured on a software WebGL renderer and must be labelled software."
        : "Renderer string recorded from WEBGL_debug_renderer_info.",
    };
    fs.writeFileSync(resultsPath, `${JSON.stringify(results, null, 2)}\n`);
    process.stdout.write(`${JSON.stringify(results, null, 2)}\n`);
  } finally {
    if (chrome) {
      await chrome.close();
    }
    vite.kill("SIGTERM");
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
