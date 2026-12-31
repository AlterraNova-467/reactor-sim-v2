import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

const here = path.dirname(fileURLToPath(import.meta.url));
const frontendRoot = path.resolve(here, "../..");
const repoRoot = path.resolve(frontendRoot, "..");
const fixturePath = path.join(
  repoRoot,
  "tests/fixtures/feasibility/bwr4_mk1_feasibility.json",
);

function serveHiddenFixture() {
  return {
    name: "serve-hidden-bwr-fixture",
    configureServer(server) {
      server.middlewares.use("/fixture/bwr4_mk1_feasibility.json", (_req, res) => {
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.end(fs.readFileSync(fixturePath));
      });
    },
    configurePreviewServer(server) {
      server.middlewares.use("/fixture/bwr4_mk1_feasibility.json", (_req, res) => {
        res.setHeader("Content-Type", "application/json; charset=utf-8");
        res.end(fs.readFileSync(fixturePath));
      });
    },
  };
}

export default defineConfig({
  root: here,
  publicDir: false,
  plugins: [serveHiddenFixture()],
  resolve: {
    alias: {
      three: path.join(frontendRoot, "node_modules/three"),
    },
  },
  server: {
    host: "127.0.0.1",
    port: 5180,
    strictPort: true,
    fs: { allow: [here, frontendRoot, repoRoot] },
  },
  preview: {
    host: "127.0.0.1",
    port: 5180,
    strictPort: true,
  },
  build: {
    outDir: path.join(here, "dist"),
    emptyOutDir: true,
    sourcemap: false,
    rollupOptions: {
      input: path.join(here, "index.html"),
    },
  },
});
