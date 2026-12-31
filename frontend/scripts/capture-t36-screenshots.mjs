/**
 * Headless M5-T36 screenshot capture.
 * Never opens a visible window. Uses Chrome DevTools Protocol.
 * Captures only the v2.0 target viewport, 1536x900.
 *
 * Output directory:
 *   RS_SCREENSHOT_DIR if set
 *   otherwise /opt/cursor/artifacts when that directory is writable
 *   otherwise frontend/__screenshots__
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "..");
const previewUrl = process.env.RS_PREVIEW_URL ?? "http://127.0.0.1:4173";
const chromeBin = fs.existsSync("/opt/google/chrome/chrome")
  ? "/opt/google/chrome/chrome"
  : "google-chrome";

function directoryIsWritable(dir) {
  try {
    fs.mkdirSync(dir, { recursive: true });
    fs.accessSync(dir, fs.constants.W_OK);
    return true;
  } catch {
    return false;
  }
}

function resolveOutDir() {
  if (process.env.RS_SCREENSHOT_DIR) {
    return path.resolve(process.env.RS_SCREENSHOT_DIR);
  }
  const artifactsDir = "/opt/cursor/artifacts";
  if (directoryIsWritable(artifactsDir)) {
    return artifactsDir;
  }
  return path.join(frontendRoot, "__screenshots__");
}

const outDir = resolveOutDir();
const viewport = { suffix: "1536x900", width: 1536, height: 900 };

// Screenshot-only typed inputs. These values are not design data.
const PREVIEW_FILLS = {
  fuel_pellet: {
    "geom-outer_diameter_mm": "10",
    "geom-height_mm": "12",
    "geom-dish_depth_mm": "1",
  },
  prismatic_block: {
    "geom-across_flats_mm": "40",
    "geom-block_height_mm": "80",
    "geom-fuel_hole_diameter_mm": "8",
    "geom-coolant_hole_diameter_mm": "10",
    "geom-hole_pitch_mm": "16",
  },
  pebble: {
    "geom-pebble_diameter_mm": "50",
    "geom-fuel_zone_diameter_mm": "40",
    "geom-triso_kernel_diameter_mm": "0.5",
    "geom-particles_per_pebble": "1000",
  },
  control_rod: {
    "geom-absorber_od_mm": "8",
    "geom-clad_od_mm": "10",
    "geom-absorber_length_mm": "100",
    "geom-rod_count": "4",
  },
  control_drum: {
    "geom-drum_od_mm": "40",
    "geom-absorber_arc_deg": "90",
    "geom-absorber_thickness_mm": "4",
    "drum-rotation-angle": "20",
    "drum-rotation-range-min": "0",
    "drum-rotation-range-max": "90",
  },
};

const states = [
  { name: "subparts_empty", hash: "/subparts" },
  {
    name: "subparts_fuel_pellet",
    hash: "/subparts",
    kind: "fuel_pellet",
    fill: PREVIEW_FILLS.fuel_pellet,
  },
  {
    name: "subparts_prismatic_block",
    hash: "/subparts",
    kind: "prismatic_block",
    fill: PREVIEW_FILLS.prismatic_block,
  },
  {
    name: "subparts_pebble",
    hash: "/subparts",
    kind: "pebble",
    fill: PREVIEW_FILLS.pebble,
  },
  {
    name: "subparts_control_rod",
    hash: "/subparts",
    kind: "control_rod",
    fill: PREVIEW_FILLS.control_rod,
  },
  {
    name: "subparts_control_drum",
    hash: "/subparts",
    kind: "control_drum",
    fill: PREVIEW_FILLS.control_drum,
  },
  {
    name: "subparts_fuel_pellet_3d",
    hash: "/subparts",
    kind: "fuel_pellet",
    fill: PREVIEW_FILLS.fuel_pellet,
    preview3d: true,
  },
  {
    name: "subparts_catalog",
    hash: "/subparts",
    clicks: [
      '[data-testid="new-subpart"]',
      '[data-testid="new-subpart-create"]',
      '[data-testid="open-materials-catalog"]',
    ],
  },
  { name: "simulate_subtabs", hash: "/simulate/setup" },
];

async function waitForJson(url, attempts = 50) {
  let lastError = null;
  for (let i = 0; i < attempts; i += 1) {
    try {
      const response = await fetch(url);
      if (response.ok) {
        return await response.json();
      }
    } catch (error) {
      lastError = error;
    }
    await delay(100);
  }
  throw new Error("Chrome DevTools endpoint not ready: " + (lastError ?? url));
}

class CdpSession {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    this.ws.addEventListener("message", (event) => {
      const raw = event.data;
      const text =
        typeof raw === "string"
          ? raw
          : raw instanceof ArrayBuffer
            ? Buffer.from(raw).toString("utf8")
            : Buffer.from(String(raw)).toString("utf8");
      const message = JSON.parse(text);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) {
          reject(new Error(message.error.message));
        } else {
          resolve(message.result);
        }
      }
    });
  }

  static connect(url) {
    return new Promise((resolve, reject) => {
      const ws = new WebSocket(url);
      ws.addEventListener("open", () => resolve(new CdpSession(ws)));
      ws.addEventListener("error", (error) => reject(error));
    });
  }

  send(method, params = {}) {
    const id = this.nextId;
    this.nextId += 1;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evaluate(expression, awaitPromise = false) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise,
      returnByValue: true,
    });
    if (result.exceptionDetails) {
      throw new Error(result.exceptionDetails.text ?? "Runtime.evaluate failed");
    }
    return result.result?.value;
  }
}

async function launchChrome(port) {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "rs-t36-chrome-"));
  const child = spawn(
    chromeBin,
    [
      "--headless=new",
      "--no-sandbox",
      "--enable-webgl",
      "--ignore-gpu-blocklist",
      "--use-gl=angle",
      "--use-angle=swiftshader",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-extensions",
      "--disable-background-networking",
      "--mute-audio",
      "--hide-scrollbars",
      `--remote-debugging-port=${port}`,
      `--user-data-dir=${userDataDir}`,
      "about:blank",
    ],
    { stdio: ["ignore", "pipe", "pipe"] }
  );
  await waitForJson(`http://127.0.0.1:${port}/json/version`);
  const targets = await waitForJson(`http://127.0.0.1:${port}/json/list`);
  const page = targets.find((item) => item.type === "page") ?? targets[0];
  if (!page?.webSocketDebuggerUrl) {
    child.kill("SIGKILL");
    throw new Error("Chrome did not expose a page DevTools websocket.");
  }
  const session = await CdpSession.connect(page.webSocketDebuggerUrl);
  await session.send("Page.enable");
  await session.send("Runtime.enable");
  return {
    session,
    async close() {
      try {
        session.ws.close();
      } catch {
        // Ignore websocket shutdown errors.
      }
      child.kill("SIGKILL");
      fs.rmSync(userDataDir, { recursive: true, force: true });
    },
  };
}

async function waitForShell(session, testId) {
  for (let i = 0; i < 80; i += 1) {
    const state = await session.evaluate(`
      (() => {
        const overlay = document.querySelector('[data-testid="startup-overlay"]');
        const offline = Array.from(document.querySelectorAll("button")).find(
          (button) => button.textContent === "Open shell without backend"
        );
        const shell = document.querySelector('[data-testid="app-shell"]');
        const page = document.querySelector('[data-testid="${testId}"]');
        return {
          overlay: Boolean(overlay),
          offline: Boolean(offline),
          shell: Boolean(shell),
          page: Boolean(page),
        };
      })()
    `);
    if (state?.offline) {
      await session.evaluate(`
        Array.from(document.querySelectorAll("button")).find(
          (button) => button.textContent === "Open shell without backend"
        )?.click()
      `);
      await delay(150);
      continue;
    }
    if (state?.shell && !state.overlay && (state.page || testId === "workspace-frame")) {
      return;
    }
    await delay(100);
  }
  throw new Error(testId + " did not become visible for screenshot capture");
}

async function fillTestId(session, testId, value) {
  const filled = await session.evaluate(`
    (() => {
      const el = document.querySelector('[data-testid=${JSON.stringify(testId)}]');
      if (!el) return false;
      const setter = Object.getOwnPropertyDescriptor(
        window.HTMLInputElement.prototype,
        "value"
      )?.set;
      if (setter) {
        setter.call(el, ${JSON.stringify(value)});
      } else {
        el.value = ${JSON.stringify(value)};
      }
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    })()
  `);
  if (!filled) {
    throw new Error("Missing fill target: " + testId);
  }
}

async function clickSelector(session, selector) {
  const clicked = await session.evaluate(`
    (() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return false;
      el.click();
      return true;
    })()
  `);
  if (!clicked) {
    throw new Error("Missing click target: " + selector);
  }
}

async function captureShot(session, state) {
  await session.send("Emulation.setDeviceMetricsOverride", {
    width: viewport.width,
    height: viewport.height,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await session.send("Page.navigate", {
    url: previewUrl + "/?shot=" + encodeURIComponent(state.name) + "#" + state.hash,
  });
  await delay(250);
  const pageId = state.hash.startsWith("/subparts") ? "subparts-page" : "workspace-frame";
  await waitForShell(session, pageId);
  await delay(200);
  await session.send("Input.dispatchMouseEvent", {
    type: "mouseMoved",
    x: 0,
    y: 0,
  });
  if (state.kind) {
    await clickSelector(session, '[data-testid="new-subpart"]');
    await delay(200);
    if (state.kind !== "fuel_pellet") {
      await session.evaluate(`
        (() => {
          const el = document.querySelector('[data-testid="new-subpart-kind"]');
          if (!el) return false;
          el.value = ${JSON.stringify(state.kind)};
          el.dispatchEvent(new Event("change", { bubbles: true }));
          return true;
        })()
      `);
      await delay(150);
    }
    await clickSelector(session, '[data-testid="new-subpart-create"]');
    await delay(200);
  }
  if (state.fill) {
    for (const [testId, value] of Object.entries(state.fill)) {
      await fillTestId(session, testId, value);
      await delay(50);
    }
    await delay(200);
  }
  if (state.preview3d) {
    await clickSelector(session, '[data-testid="preview-mode-3d"]');
    await delay(300);
  }
  const clicks = state.clicks ?? [];
  for (const selector of clicks) {
    await clickSelector(session, selector);
    await delay(200);
  }
  if (state.select) {
    await session.evaluate(`
      (() => {
        const el = document.querySelector(${JSON.stringify(state.select.selector)});
        if (!el) return false;
        el.value = ${JSON.stringify(state.select.value)};
        el.dispatchEvent(new Event("change", { bubbles: true }));
        return true;
      })()
    `);
    await delay(150);
  }
  for (const selector of state.after ?? []) {
    await clickSelector(session, selector);
    await delay(200);
  }
  if (state.name === "subparts_catalog") {
    await delay(400);
  }
  const png = await session.send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
  });
  const dest = path.join(outDir, state.name + "_" + viewport.suffix + ".png");
  fs.writeFileSync(dest, Buffer.from(png.data, "base64"));
  return dest;
}

fs.mkdirSync(outDir, { recursive: true });
const chrome = await launchChrome(9338);
try {
  for (const state of states) {
    const dest = await captureShot(chrome.session, state);
    process.stdout.write(dest + "\n");
  }
} finally {
  await chrome.close();
}
