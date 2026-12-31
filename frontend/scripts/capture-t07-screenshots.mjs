/**
 * Headless M5-T07 screenshot capture.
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

const PIN_FILL = {
  "geom-pellet_diameter_mm": "8",
  "geom-clad_inner_diameter_mm": "9",
  "geom-clad_outer_diameter_mm": "10",
  "geom-height_mm": "80",
};

const PASS_REPORT = {
  run_blocked: false,
  error_count: 0,
  warning_count: 0,
  executed_rule_ids: ["blank_cells"],
  findings: [],
};

const BLOCK_REPORT = {
  run_blocked: true,
  error_count: 1,
  warning_count: 0,
  executed_rule_ids: ["blank_cells"],
  findings: [
    {
      severity: "hard_block",
      gate_severity: "error",
      code: "UNDEFINED_BLANK_CELLS",
      message: "blank cells remain void",
      path: "map[0][0]",
      location: "map[0][0]",
      rule_id: "blank_cells",
      quick_fix: { suggested_fix: "Fill blank cells", label: "Fill blank cells" },
      suggested_fix: "Fill blank cells",
      source_basis: "Section 2.3 blank-cell rule",
    },
  ],
};

const DISK_OK = {
  path: "jobs",
  free_bytes: 8589934592,
  total_bytes: 17179869184,
  required_bytes: 1024,
  warning_bytes: 2048,
  preset: "standard",
  estimate: true,
  estimate_basis: "measured",
  blocked: false,
  low_space_warning: false,
  cleanup_suggestions: [],
  hdf5_file_count: 0,
  hdf5_bytes: 0,
};

function mockFetchScript(mode) {
  return `
    (() => {
      window.__RS_T07_MODE = ${JSON.stringify(mode)};
      window.__RS_T07_PASS = ${JSON.stringify(PASS_REPORT)};
      window.__RS_T07_BLOCK = ${JSON.stringify(BLOCK_REPORT)};
      window.__RS_T07_DISK = ${JSON.stringify(DISK_OK)};
      if (window.__RS_T07_FETCH_PATCHED) {
        return;
      }
      window.__RS_T07_FETCH_PATCHED = true;
      const originalFetch = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = String(input);
        const mode = window.__RS_T07_MODE;
        if (url.includes("/api/v1/prerun/validate") || url.includes("/api/v1/disk-space")) {
          if (mode === "offline") {
            throw new Error("backend offline");
          }
          const body = url.includes("/api/v1/disk-space")
            ? window.__RS_T07_DISK
            : mode === "blocked"
              ? window.__RS_T07_BLOCK
              : window.__RS_T07_PASS;
          return new Response(JSON.stringify(body), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        return originalFetch(input, init);
      };
    })();
  `;
}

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
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "rs-t07-chrome-"));
  const child = spawn(
    chromeBin,
    [
      "--headless=new",
      "--no-sandbox",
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

async function seedLattice(session) {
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
  await fillTestId(session, "lattice-rows", "2");
  await fillTestId(session, "lattice-cols", "2");
  await fillTestId(session, "lattice-pitch", "16");
  await delay(150);
}

async function openRunSetup(session, mode) {
  await session.send("Page.addScriptToEvaluateOnNewDocument", {
    source: mockFetchScript(mode),
  });
  await session.evaluate(mockFetchScript(mode));
  await session.evaluate(`window.location.hash = "#/simulate/setup"`);
  await delay(250);
  await waitForShell(session, "simulate-setup-page");
}

fs.mkdirSync(outDir, { recursive: true });

async function captureMode(mode, filename, port) {
  const chrome = await launchChrome(port);
  try {
    await chrome.session.send("Page.addScriptToEvaluateOnNewDocument", {
      source: mockFetchScript(mode),
    });
    await seedLattice(chrome.session);
    await openRunSetup(chrome.session, mode);
    if (mode === "blocked") {
      for (let i = 0; i < 40; i += 1) {
        const ready = await chrome.session.evaluate(
          `Boolean(document.querySelector('[data-testid="gate-block-0"]'))`
        );
        if (ready) break;
        await delay(150);
      }
    } else if (mode === "offline") {
      for (let i = 0; i < 40; i += 1) {
        const ready = await chrome.session.evaluate(
          `Boolean(document.querySelector('[data-testid="checks-offline"]'))`
        );
        if (ready) break;
        await delay(150);
      }
    } else {
      for (let i = 0; i < 40; i += 1) {
        const ready = await chrome.session.evaluate(
          `Boolean(document.querySelector('[data-testid="gate-table"]'))`
        );
        if (ready) break;
        await delay(150);
      }
    }
    const dest = await capture(chrome.session, filename);
    process.stdout.write(dest + "\n");
  } finally {
    await chrome.close();
  }
}

await captureMode("idle", "run_setup_idle", 9351);
await captureMode("blocked", "run_setup_blocked", 9352);
await captureMode("offline", "run_setup_offline", 9353);
