/**
 * Headless M5-T06 screenshot capture.
 * Never opens a visible window. Uses Chrome DevTools Protocol.
 */
import { spawn } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as delay } from "node:timers/promises";

const here = path.dirname(fileURLToPath(import.meta.url));
const outDir = path.join(here, "..", "__screenshots__", "t06");
const previewUrl = process.env.RS_PREVIEW_URL ?? "http://127.0.0.1:4173";
const chromeBin = fs.existsSync("/opt/google/chrome/chrome")
  ? "/opt/google/chrome/chrome"
  : "google-chrome";

const viewports = [
  { suffix: "1440x900", width: 1440, height: 900 },
  { suffix: "1280x800", width: 1280, height: 800 },
  { suffix: "1024x768", width: 1024, height: 768 },
];

const states = [
  { name: "start_rest", hash: "/start" },
  {
    name: "start_hover_new_design",
    hash: "/start",
    hover: '[data-testid="new-design"]',
  },
  {
    name: "start_easter_egg_latched",
    hash: "/start",
    click: '[data-testid="l85-logo"]',
  },
  {
    name: "start_settings_open",
    hash: "/start",
    click: '[data-testid="settings-button"]',
  },
  {
    name: "start_info_open",
    hash: "/start",
    click: '[data-testid="info-button"]',
  },
  { name: "purpose_rest", hash: "/purpose" },
  {
    name: "purpose_hover_power_plant",
    hash: "/purpose",
    hover: '[data-testid="purpose-card-power_plant"]',
  },
  {
    name: "purpose_space_modal",
    hash: "/purpose",
    click: '[data-testid="purpose-card-space_based"]',
  },
  { name: "multipurpose_gated", hash: "/purpose/multi" },
  {
    name: "multipurpose_ready",
    hash: "/purpose/multi",
    clicks: [
      '[data-testid="primary-row-power_plant"]',
      '[data-testid="secondary-row-transmutation"]',
    ],
  },
  {
    name: "multipurpose_space_modal",
    hash: "/purpose/multi",
    click: '[data-testid="primary-row-space_based"]',
  },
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
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "rs-t06-chrome-"));
  const child = spawn(
    chromeBin,
    [
      "--headless=new",
      "--no-sandbox",
      "--disable-gpu",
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

async function waitForShell(session) {
  for (let i = 0; i < 80; i += 1) {
    const state = await session.evaluate(`
      (() => {
        const overlay = document.querySelector('[data-testid="startup-overlay"]');
        const offline = Array.from(document.querySelectorAll("button")).find(
          (button) => button.textContent === "Open shell without backend"
        );
        const shell = document.querySelector('[data-testid="app-shell"]');
        return {
          overlay: Boolean(overlay),
          offline: Boolean(offline),
          shell: Boolean(shell),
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
    if (state?.shell && !state.overlay) {
      return;
    }
    await delay(100);
  }
  throw new Error("Shell did not become visible for screenshot capture");
}

async function hoverSelector(session, selector) {
  const box = await session.evaluate(`
    (() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return null;
      const rect = el.getBoundingClientRect();
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
    })()
  `);
  if (!box) {
    throw new Error("Missing hover target: " + selector);
  }
  await session.send("Input.dispatchMouseEvent", {
    type: "mouseMoved",
    x: box.x,
    y: box.y,
  });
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

async function captureShot(session, viewport, state) {
  await session.send("Emulation.setDeviceMetricsOverride", {
    width: viewport.width,
    height: viewport.height,
    deviceScaleFactor: 1,
    mobile: false,
  });
  await session.send("Page.navigate", {
    url: previewUrl + "/?shot=" + encodeURIComponent(state.name + viewport.suffix) + "#" + state.hash,
  });
  await delay(250);
  await waitForShell(session);
  await delay(200);
  await session.send("Input.dispatchMouseEvent", {
    type: "mouseMoved",
    x: 0,
    y: 0,
  });
  if (state.hover) {
    await hoverSelector(session, state.hover);
    await delay(250);
  }
  if (state.click) {
    await clickSelector(session, state.click);
    await delay(250);
  }
  if (state.clicks) {
    for (const selector of state.clicks) {
      await clickSelector(session, selector);
      await delay(150);
    }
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
const chrome = await launchChrome(9335);
try {
  for (const viewport of viewports) {
    for (const state of states) {
      const dest = await captureShot(chrome.session, viewport, state);
      process.stdout.write(dest + "\n");
    }
  }
} finally {
  await chrome.close();
}
