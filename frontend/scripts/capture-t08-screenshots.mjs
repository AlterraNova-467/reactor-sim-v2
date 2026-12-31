/**
 * Headless M5-T08 screenshot capture.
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
const PIN_FILL = {
  "geom-pellet_diameter_mm": "8",
  "geom-clad_inner_diameter_mm": "9",
  "geom-clad_outer_diameter_mm": "10",
  "geom-height_mm": "80",
};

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
      const detail =
        result.exceptionDetails.exception?.description ??
        result.exceptionDetails.text ??
        "Runtime.evaluate failed";
      throw new Error(detail);
    }
    return result.result?.value;
  }
}

async function launchChrome(port) {
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "rs-t08-chrome-"));
  const child = spawn(
    chromeBin,
    [
      "--headless=new",
      "--no-sandbox",
      "--enable-webgl",
      "--ignore-gpu-blocklist",
      "--use-gl=angle",
      "--use-angle=swiftshader",
      // Preview origin differs from 127.0.0.1:18420; the API answers POST with
      // Allow-Origin * but does not handle OPTIONS preflight.
      "--disable-web-security",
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
    {
      stdio: ["ignore", "pipe", "pipe"],
      windowsHide: true,
      shell: process.platform === "win32",
    }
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
    if (state?.shell && !state.overlay && state.page) {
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
      const proto = el.tagName === "SELECT"
        ? window.HTMLSelectElement.prototype
        : window.HTMLInputElement.prototype;
      const setter = Object.getOwnPropertyDescriptor(proto, "value")?.set;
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
      if (typeof el.click === "function") {
        el.click();
      } else {
        el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
      }
      return true;
    })()
  `);
  if (!clicked) {
    throw new Error("Missing click target: " + selector);
  }
}

async function capture(session, name) {
  const png = await session.send("Page.captureScreenshot", {
    format: "png",
    fromSurface: true,
  });
  const dest = path.join(outDir, name + "_" + viewport.suffix + ".png");
  fs.writeFileSync(dest, Buffer.from(png.data, "base64"));
  return dest;
}

async function seedAndPlace(session) {
  await session.send("Emulation.setDeviceMetricsOverride", {
    width: viewport.width,
    height: viewport.height,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await session.send("Page.navigate", { url: previewUrl + "/#/subparts" });
  await delay(250);
  await waitForShell(session, "subparts-page");
  await clickSelector(session, '[data-testid="new-subpart"]');
  await delay(150);
  await session.evaluate(`
    (() => {
      const el = document.querySelector('[data-testid="new-subpart-kind"]');
      if (!el) return false;
      el.value = "fuel_pin";
      el.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    })()
  `);
  await delay(100);
  await fillTestId(session, "new-subpart-name", "User pin");
  await clickSelector(session, '[data-testid="new-subpart-create"]');
  await delay(200);
  for (const [testId, value] of Object.entries(PIN_FILL)) {
    await fillTestId(session, testId, value);
    await delay(40);
  }
  await session.evaluate(`window.location.hash = "#/assembly"`);
  await delay(250);
  await waitForShell(session, "assembly-page");
  await fillTestId(session, "lattice-rows", "3");
  await fillTestId(session, "lattice-cols", "3");
  await fillTestId(session, "lattice-pitch", "16");
  await delay(150);
  const toolboxId = await session.evaluate(`
    document.querySelector('[data-testid^="toolbox-"]')?.getAttribute("data-testid") || ""
  `);
  if (!toolboxId) {
    throw new Error("Toolbox has no Step 8 sub-part to place.");
  }
  await clickSelector(session, `[data-testid="${toolboxId}"]`);
  await delay(80);
  // Place pins in the unclipped +X/+Y quarter and leave column 0 blank for Locate.
  await clickSelector(session, '[data-testid="core-map-cell-0-1"]');
  await clickSelector(session, '[data-testid="core-map-cell-0-2"]');
  await clickSelector(session, '[data-testid="core-map-cell-1-1"]');
  await clickSelector(session, '[data-testid="core-map-cell-1-2"]');
  await clickSelector(session, '[data-testid="core-map-cell-2-1"]');
  await clickSelector(session, '[data-testid="core-map-cell-2-2"]');
  await delay(400);
  for (let i = 0; i < 80; i += 1) {
    const pending = await session.evaluate(`
      (document.querySelector('[data-testid="geometry-checks"]')?.innerText || "").includes("Running geometry checks")
    `);
    if (!pending) {
      break;
    }
    await delay(250);
  }
}

fs.mkdirSync(outDir, { recursive: true });
const chrome = await launchChrome(9348);
try {
  await seedAndPlace(chrome.session);
  const cutaway = await capture(chrome.session, "assembly_cutaway");
  process.stdout.write(cutaway + "\n");

  await clickSelector(chrome.session, '[data-testid="viewer-tab-exploded"]');
  await delay(400);
  const exploded = await capture(chrome.session, "assembly_exploded");
  process.stdout.write(exploded + "\n");

  await clickSelector(chrome.session, '[data-testid="viewer-tab-cutaway"]');
  await delay(200);
  let located = false;
  for (let i = 0; i < 80; i += 1) {
    const hasLocate = await chrome.session.evaluate(
      `Boolean(document.querySelector('[data-testid="locate-0"]'))`
    );
    if (hasLocate) {
      await clickSelector(chrome.session, '[data-testid="locate-0"]');
      located = true;
      break;
    }
    const offline = await chrome.session.evaluate(
      `Boolean(document.querySelector('[data-testid="checks-offline"]'))`
    );
    if (offline) {
      break;
    }
    await delay(250);
  }
  if (!located) {
    const checksText = await chrome.session.evaluate(
      `document.querySelector('[data-testid="geometry-checks"]')?.innerText ?? ""`
    );
    throw new Error(
      "Locate highlight requires a live pre-run gate finding. Backend was offline or returned no locatable finding. Checks panel: " +
        checksText
    );
  }
  await delay(250);
  const locate = await capture(chrome.session, "assembly_locate");
  process.stdout.write(locate + "\n");
} finally {
  await chrome.close();
}
