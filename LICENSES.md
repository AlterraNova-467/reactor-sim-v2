# Third-Party Licenses

Reactor Sim v2 is licensed under the MIT License (`Copyright (c) 2026 Astra`). All third-party dependencies and nuclear data libraries are tracked below for license compatibility.

| Component | Version | License | Compatibility | Source |
|---|---|---|---|---|
| Reactor Sim v2 | 0.1.0 | MIT | Project root | Local |
| OpenMC | 0.16.0 | MIT | Compatible | conda-forge |
| CoolProp | 8.1.0 | MIT | Compatible | conda-forge |
| Python | 3.13.18 | PSF-2.0 | Compatible | conda-forge |
| pytest | 9.2.0 | MIT | Compatible | conda-forge |
| jsonschema | 4.26.0 | MIT | Compatible | conda-forge |
| ruff | 0.17.7 | MIT | Compatible | conda-forge |
| Rust / Cargo | 1.100.1 | MIT OR Apache-2.0 | Compatible | rust-lang.org |
| Tauri / tauri-build / @tauri-apps/api | 2.13.1 / 2.8.1 / 2.13.0 | MIT OR Apache-2.0 | Compatible | crates.io / npm |
| axum | 0.8.9 | MIT | Compatible | crates.io |
| tokio | 1.54.2 | MIT | Compatible | crates.io |
| serde / serde_json | 1.0.230 / 1.0.157 | MIT OR Apache-2.0 | Compatible | crates.io |
| React / ReactDOM | 19.3.1 | MIT | Compatible | npm |
| Three.js | 0.172.0 | MIT | Compatible | npm |
| TypeScript | 5.9.3 | Apache-2.0 | Compatible | npm |
| Vite | 6.4.6 | MIT | Compatible | npm |
| Tailwind CSS | 4.3.5 | MIT | Compatible | npm |
| Vitest | 3.2.7 | MIT | Compatible | npm |

## Nuclear Data Libraries (M2-T17)

| Library | Version | License | Compatibility | Source |
|---|---|---|---|---|
| ENDF/B-VIII.0 evaluated nuclear data | ENDF/B-VIII.0 | Public domain (US DOE / NNDC, Brookhaven National Laboratory) | Compatible | Official OpenMC HDF5 library, ANL Box |
| ENDF/B-VII.1 evaluated nuclear data | ENDF/B-VII.1 | Public domain (US DOE / NNDC, Brookhaven National Laboratory) | Compatible | Official OpenMC HDF5 library, ANL Box |
| OpenMC HDF5 processed library packaging (both libraries) | NJOY 2016.68 processing | MIT | Compatible | openmc-dev/data |

The nuclear data files are stored outside the repository in `/home/drewm/reactor_sim_v2_data/nuclear_data/` and are not redistributed with Reactor Sim v2.

## M5-T04 lockfile audit (2026-12-30)

This section appends a lockfile audit. Earlier `LICENSES.md` content is unchanged.

Audit sources: `src-tauri/Cargo.toml`, `src-tauri/Cargo.lock`, `frontend/package.json`, `frontend/package-lock.json`, `physics/requirements.lock`, `physics/conda-lock-linux-64.txt`, `physics/pyproject.toml`, `docs/ENVIRONMENT_LOCK.md`, and `SOURCES.md`.

Rule used here: a license is recorded only when the committed lockfile or an earlier retained `LICENSES.md` row already states it. `src-tauri/Cargo.lock`, `physics/requirements.lock` and `physics/conda-lock-linux-64.txt` do not contain license fields. Those packages are marked `verify upstream`.

Reactor Sim v2 remains MIT, `Copyright (c) 2026 Astra`, as recorded in `LICENSE`.

### Direct npm packages from `frontend/package.json` and `frontend/package-lock.json`

| Package | Locked version | License field in `frontend/package-lock.json` | Role |
|---|---|---|---|
| `@tauri-apps/api` | 2.13.0 | Apache-2.0 OR MIT | prod |
| `react` | 19.3.1 | MIT | prod |
| `react-dom` | 19.3.1 | MIT | prod |
| `three` | 0.172.0 | MIT | prod |
| `@tailwindcss/vite` | 4.3.5 | MIT | dev |
| `@types/react` | 19.3.4 | MIT | dev |
| `@types/react-dom` | 19.3.0 | MIT | dev |
| `@types/three` | 0.172.0 | MIT | dev |
| `@vitejs/plugin-react` | 4.7.0 | MIT | dev |
| `tailwindcss` | 4.3.5 | MIT | dev |
| `typescript` | 5.9.3 | Apache-2.0 | dev |
| `vite` | 6.4.6 | MIT | dev |
| `vitest` | 3.2.7 | MIT | dev |

### Full npm lockfile inventory (`frontend/package-lock.json`)

Every package entry in `frontend/package-lock.json` includes a `license` field. Count: 204.

| Package | Version | License | Role |
|---|---|---|---|
| `@babel/code-frame` | 7.29.20 | MIT | dev |
| `@babel/compat-data` | 7.29.17 | MIT | dev |
| `@babel/core` | 7.29.20 | MIT | dev |
| `@babel/generator` | 7.29.20 | MIT | dev |
| `@babel/helper-compilation-targets` | 7.29.17 | MIT | dev |
| `@babel/helper-globals` | 7.29.17 | MIT | dev |
| `@babel/helper-module-imports` | 7.29.17 | MIT | dev |
| `@babel/helper-module-transforms` | 7.29.20 | MIT | dev |
| `@babel/helper-plugin-utils` | 7.29.17 | MIT | dev |
| `@babel/helper-string-parser` | 7.29.20 | MIT | dev |
| `@babel/helper-validator-identifier` | 7.29.20 | MIT | dev |
| `@babel/helper-validator-option` | 7.29.17 | MIT | dev |
| `@babel/helpers` | 7.29.20 | MIT | dev |
| `@babel/parser` | 7.29.20 | MIT | dev |
| `@babel/plugin-transform-react-jsx-self` | 7.29.7 | MIT | dev |
| `@babel/plugin-transform-react-jsx-source` | 7.29.7 | MIT | dev |
| `@babel/template` | 7.29.17 | MIT | dev |
| `@babel/traverse` | 7.29.20 | MIT | dev |
| `@babel/types` | 7.29.20 | MIT | dev |
| `@esbuild/aix-ppc64` | 0.25.12 | MIT | dev |
| `@esbuild/android-arm` | 0.25.12 | MIT | dev |
| `@esbuild/android-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/android-x64` | 0.25.12 | MIT | dev |
| `@esbuild/darwin-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/darwin-x64` | 0.25.12 | MIT | dev |
| `@esbuild/freebsd-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/freebsd-x64` | 0.25.12 | MIT | dev |
| `@esbuild/linux-arm` | 0.25.12 | MIT | dev |
| `@esbuild/linux-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/linux-ia32` | 0.25.12 | MIT | dev |
| `@esbuild/linux-loong64` | 0.25.12 | MIT | dev |
| `@esbuild/linux-mips64el` | 0.25.12 | MIT | dev |
| `@esbuild/linux-ppc64` | 0.25.12 | MIT | dev |
| `@esbuild/linux-riscv64` | 0.25.12 | MIT | dev |
| `@esbuild/linux-s390x` | 0.25.12 | MIT | dev |
| `@esbuild/linux-x64` | 0.25.12 | MIT | dev |
| `@esbuild/netbsd-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/netbsd-x64` | 0.25.12 | MIT | dev |
| `@esbuild/openbsd-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/openbsd-x64` | 0.25.12 | MIT | dev |
| `@esbuild/openharmony-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/sunos-x64` | 0.25.12 | MIT | dev |
| `@esbuild/win32-arm64` | 0.25.12 | MIT | dev |
| `@esbuild/win32-ia32` | 0.25.12 | MIT | dev |
| `@esbuild/win32-x64` | 0.25.12 | MIT | dev |
| `@jridgewell/gen-mapping` | 0.3.13 | MIT | dev |
| `@jridgewell/remapping` | 2.3.5 | MIT | dev |
| `@jridgewell/resolve-uri` | 3.1.3 | MIT | dev |
| `@jridgewell/sourcemap-codec` | 1.6.0 | MIT | dev |
| `@jridgewell/trace-mapping` | 0.3.31 | MIT | dev |
| `@rolldown/pluginutils` | 1.0.0-beta.27 | MIT | dev |
| `@rollup/rollup-android-arm-eabi` | 4.71.1 | MIT | dev |
| `@rollup/rollup-android-arm64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-android-x64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-darwin-arm64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-darwin-x64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-freebsd-arm64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-freebsd-x64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-arm-gnueabihf` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-arm-musleabihf` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-arm64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-arm64-musl` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-loong64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-loong64-musl` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-ppc64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-ppc64-musl` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-riscv64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-riscv64-musl` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-s390x-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-x64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-linux-x64-musl` | 4.71.1 | MIT | dev |
| `@rollup/rollup-openbsd-x64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-openharmony-arm64` | 4.71.1 | MIT | dev |
| `@rollup/rollup-win32-arm64-msvc` | 4.71.1 | MIT | dev |
| `@rollup/rollup-win32-ia32-msvc` | 4.71.1 | MIT | dev |
| `@rollup/rollup-win32-x64-gnu` | 4.71.1 | MIT | dev |
| `@rollup/rollup-win32-x64-msvc` | 4.71.1 | MIT | dev |
| `@tailwindcss/node` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-android-arm64` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-darwin-arm64` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-darwin-x64` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-freebsd-x64` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-linux-arm-gnueabihf` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-linux-arm64-gnu` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-linux-arm64-musl` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-linux-x64-gnu` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-linux-x64-musl` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/core` | 1.11.3 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/runtime` | 1.11.3 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/wasi-threads` | 1.2.3 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/@napi-rs/wasm-runtime` | 1.2.2 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/@tybys/wasm-util` | 0.10.3 | MIT | dev |
| `@tailwindcss/oxide-wasm32-wasi/node_modules/tslib` | 2.8.1 | 0BSD | dev |
| `@tailwindcss/oxide-win32-arm64-msvc` | 4.3.5 | MIT | dev |
| `@tailwindcss/oxide-win32-x64-msvc` | 4.3.5 | MIT | dev |
| `@tailwindcss/vite` | 4.3.5 | MIT | dev |
| `@tauri-apps/api` | 2.13.0 | Apache-2.0 OR MIT | prod |
| `@tweenjs/tween.js` | 23.1.3 | MIT | dev |
| `@types/babel__core` | 7.20.5 | MIT | dev |
| `@types/babel__generator` | 7.27.1 | MIT | dev |
| `@types/babel__template` | 7.4.4 | MIT | dev |
| `@types/babel__traverse` | 7.28.0 | MIT | dev |
| `@types/chai` | 5.2.3 | MIT | dev |
| `@types/deep-eql` | 4.0.2 | MIT | dev |
| `@types/estree` | 1.0.11 | MIT | dev |
| `@types/react` | 19.3.4 | MIT | dev |
| `@types/react-dom` | 19.3.0 | MIT | dev |
| `@types/stats.js` | 0.17.4 | MIT | dev |
| `@types/three` | 0.172.0 | MIT | dev |
| `@types/webxr` | 0.5.24 | MIT | dev |
| `@vitejs/plugin-react` | 4.7.0 | MIT | dev |
| `@vitest/expect` | 3.2.7 | MIT | dev |
| `@vitest/mocker` | 3.2.7 | MIT | dev |
| `@vitest/mocker/node_modules/magic-string` | 0.30.21 | MIT | dev |
| `@vitest/pretty-format` | 3.2.7 | MIT | dev |
| `@vitest/runner` | 3.2.7 | MIT | dev |
| `@vitest/snapshot` | 3.2.7 | MIT | dev |
| `@vitest/snapshot/node_modules/magic-string` | 0.30.21 | MIT | dev |
| `@vitest/spy` | 3.2.7 | MIT | dev |
| `@vitest/utils` | 3.2.7 | MIT | dev |
| `@webgpu/types` | 0.1.74 | BSD-3-Clause | dev |
| `assertion-error` | 2.0.1 | MIT | dev |
| `baseline-browser-mapping` | 2.11.45 | Apache-2.0 | dev |
| `browserslist` | 4.29.6 | MIT | dev |
| `cac` | 6.7.14 | MIT | dev |
| `caniuse-lite` | 1.0.30001835 | CC-BY-4.0 | dev |
| `chai` | 5.3.3 | MIT | dev |
| `check-error` | 2.1.3 | MIT | dev |
| `convert-source-map` | 2.0.0 | MIT | dev |
| `csstype` | 3.2.4 | MIT | dev |
| `debug` | 4.4.3 | MIT | dev |
| `deep-eql` | 5.0.2 | MIT | dev |
| `detect-libc` | 2.1.2 | Apache-2.0 | dev |
| `electron-to-chromium` | 1.5.512 | ISC | dev |
| `enhanced-resolve` | 5.27.3 | MIT | dev |
| `es-module-lexer` | 1.7.0 | MIT | dev |
| `esbuild` | 0.25.12 | MIT | dev |
| `escalade` | 3.2.0 | MIT | dev |
| `estree-walker` | 3.0.3 | MIT | dev |
| `expect-type` | 1.4.0 | Apache-2.0 | dev |
| `fdir` | 6.5.0 | MIT | dev |
| `fflate` | 0.8.4 | MIT | dev |
| `fsevents` | 2.3.3 | MIT | dev |
| `gensync` | 1.0.0-beta.2 | MIT | dev |
| `graceful-fs` | 4.2.12 | BlueOak-1.0.0 | dev |
| `jiti` | 2.7.0 | MIT | dev |
| `js-tokens` | 4.0.0 | MIT | dev |
| `jsesc` | 3.1.0 | MIT | dev |
| `json5` | 2.2.3 | MIT | dev |
| `lightningcss` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-android-arm64` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-darwin-arm64` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-darwin-x64` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-freebsd-x64` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-linux-arm-gnueabihf` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-linux-arm64-gnu` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-linux-arm64-musl` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-linux-x64-gnu` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-linux-x64-musl` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-win32-arm64-msvc` | 1.33.0 | MPL-2.0 | dev |
| `lightningcss-win32-x64-msvc` | 1.33.0 | MPL-2.0 | dev |
| `loupe` | 3.2.1 | MIT | dev |
| `lru-cache` | 5.1.1 | ISC | dev |
| `magic-string` | 1.5.1 | MIT | dev |
| `meshoptimizer` | 0.18.1 | MIT | dev |
| `ms` | 2.1.3 | MIT | dev |
| `nanoid` | 3.3.20 | MIT | dev |
| `node-releases` | 2.0.69 | MIT | dev |
| `pathe` | 2.0.3 | MIT | dev |
| `pathval` | 2.0.1 | MIT | dev |
| `picocolors` | 1.1.1 | ISC | dev |
| `picomatch` | 4.0.7 | MIT | dev |
| `postcss` | 8.5.35 | MIT | dev |
| `react` | 19.3.1 | MIT | prod |
| `react-dom` | 19.3.1 | MIT | prod |
| `react-refresh` | 0.17.0 | MIT | dev |
| `rollup` | 4.71.1 | MIT | dev |
| `scheduler` | 0.28.0 | MIT | prod |
| `semver` | 6.3.2 | ISC | dev |
| `siginfo` | 2.0.0 | ISC | dev |
| `source-map-js` | 1.3.0 | BSD-3-Clause | dev |
| `stackback` | 0.0.2 | MIT | dev |
| `std-env` | 3.10.0 | MIT | dev |
| `strip-literal` | 3.1.0 | MIT | dev |
| `strip-literal/node_modules/js-tokens` | 9.0.1 | MIT | dev |
| `tailwindcss` | 4.3.5 | MIT | dev |
| `tapable` | 2.3.6 | MIT | dev |
| `three` | 0.172.0 | MIT | prod |
| `tinybench` | 2.9.0 | MIT | dev |
| `tinyexec` | 0.3.2 | MIT | dev |
| `tinyglobby` | 0.2.17 | MIT | dev |
| `tinypool` | 1.1.1 | MIT | dev |
| `tinyrainbow` | 2.0.0 | MIT | dev |
| `tinyspy` | 4.0.6 | MIT | dev |
| `typescript` | 5.9.3 | Apache-2.0 | dev |
| `update-browserslist-db` | 1.4.0 | MIT | dev |
| `vite` | 6.4.6 | MIT | dev |
| `vite-node` | 3.2.4 | MIT | dev |
| `vitest` | 3.2.7 | MIT | dev |
| `vitest/node_modules/magic-string` | 0.30.21 | MIT | dev |
| `why-is-node-running` | 2.3.0 | MIT | dev |
| `yallist` | 3.1.1 | ISC | dev |

### Direct Rust crates from `src-tauri/Cargo.toml`

`src-tauri/Cargo.lock` records name, version, source and checksum. It does not record a license field. Direct crate licenses below are `verify upstream`, except where the retained table at the top of this file already records a license from the earlier `LICENSES.md` text.

| Crate | Cargo.toml requirement | Locked version in `src-tauri/Cargo.lock` | License |
|---|---|---|---|
| `tauri-build` | 2 | 2.8.1 | MIT OR Apache-2.0 (retained earlier row) |
| `tauri` | 2 | 2.13.1 | MIT OR Apache-2.0 (retained earlier row) |
| `serde` | 1 | 1.0.230 | MIT OR Apache-2.0 (retained earlier row) |
| `serde_json` | 1 | 1.0.157 | MIT OR Apache-2.0 (retained earlier row) |
| `tokio` | 1 | 1.54.2 | MIT (retained earlier row) |
| `axum` | 0.8 | 0.8.9 | MIT (retained earlier row) |
| `chrono` | 0.4 | 0.4.46 | verify upstream |
| `uuid` | 1 | 1.29.3 | verify upstream |
| `futures-util` | 0.3 | 0.3.34 | verify upstream |
| `sha2` | 0.10 | 0.10.9, 0.11.3 | verify upstream |
| `tower` | 0.5 | 0.5.3 | verify upstream |
| `http-body-util` | 0.1 | 0.1.5 | verify upstream |
| `tokio-tungstenite` | 0.26 | 0.26.2, 0.29.0 | verify upstream |

### Full `src-tauri/Cargo.lock` package inventory

Count: 413 package records. License for every crate: `verify upstream`, because `Cargo.lock` has no license field.

| Crate | Locked version | License |
|---|---|---|
| `adler2` | 2.0.1 | verify upstream |
| `aho-corasick` | 1.1.5 | verify upstream |
| `alloc-no-stdlib` | 3.0.0 | verify upstream |
| `alloc-stdlib` | 0.3.0 | verify upstream |
| `android_system_properties` | 0.1.7 | verify upstream |
| `anyhow` | 1.0.105 | verify upstream |
| `async-channel` | 2.5.0 | verify upstream |
| `atk` | 0.19.0 | verify upstream |
| `atk-sys` | 0.19.0 | verify upstream |
| `atomic-waker` | 1.1.2 | verify upstream |
| `autocfg` | 1.5.2 | verify upstream |
| `axum` | 0.8.9 | verify upstream |
| `axum-core` | 0.5.6 | verify upstream |
| `base64` | 0.21.7 | verify upstream |
| `base64` | 0.22.1 | verify upstream |
| `base64` | 0.23.1 | verify upstream |
| `bit-set` | 0.11.1 | verify upstream |
| `bit-vec` | 0.10.2 | verify upstream |
| `bitflags` | 2.13.2 | verify upstream |
| `block-buffer` | 0.10.4 | verify upstream |
| `block-buffer` | 0.12.2 | verify upstream |
| `block2` | 0.6.2 | verify upstream |
| `brotli` | 9.1.6 | verify upstream |
| `brotli-decompressor` | 6.4.2 | verify upstream |
| `bumpalo` | 3.20.4 | verify upstream |
| `byteorder` | 1.5.1 | verify upstream |
| `bytes` | 1.12.2 | verify upstream |
| `cairo-rs` | 0.22.11 | verify upstream |
| `cairo-sys-rs` | 0.22.9 | verify upstream |
| `camino` | 1.2.6 | verify upstream |
| `cargo-platform` | 0.3.3 | verify upstream |
| `cargo_metadata` | 0.23.1 | verify upstream |
| `cargo_toml` | 1.0.1 | verify upstream |
| `cc` | 1.14.0 | verify upstream |
| `cesu8` | 1.1.0 | verify upstream |
| `cfb` | 0.14.0 | verify upstream |
| `cfg-expr` | 0.20.11 | verify upstream |
| `cfg-if` | 1.0.5 | verify upstream |
| `chrono` | 0.4.46 | verify upstream |
| `combine` | 4.6.10 | verify upstream |
| `concurrent-queue` | 2.5.0 | verify upstream |
| `const-oid` | 0.10.3 | verify upstream |
| `cookie` | 0.18.4 | verify upstream |
| `core-foundation` | 0.10.1 | verify upstream |
| `core-foundation-sys` | 0.8.7 | verify upstream |
| `core-graphics` | 0.25.0 | verify upstream |
| `core-graphics-types` | 0.2.0 | verify upstream |
| `cpufeatures` | 0.2.17 | verify upstream |
| `cpufeatures` | 0.3.2 | verify upstream |
| `crc32fast` | 1.5.6 | verify upstream |
| `crossbeam-channel` | 0.5.17 | verify upstream |
| `crossbeam-utils` | 0.8.23 | verify upstream |
| `crypto-common` | 0.1.7 | verify upstream |
| `crypto-common` | 0.2.2 | verify upstream |
| `cssparser` | 0.38.0 | verify upstream |
| `cssparser-macros` | 0.7.1 | verify upstream |
| `ctor` | 1.0.15 | verify upstream |
| `darling` | 0.24.1 | verify upstream |
| `darling_core` | 0.24.1 | verify upstream |
| `darling_macro` | 0.24.1 | verify upstream |
| `data-encoding` | 2.11.1 | verify upstream |
| `dbus` | 0.9.12 | verify upstream |
| `deranged` | 0.5.9 | verify upstream |
| `derive_more` | 2.1.1 | verify upstream |
| `derive_more-impl` | 2.1.1 | verify upstream |
| `digest` | 0.10.7 | verify upstream |
| `digest` | 0.11.3 | verify upstream |
| `dirs` | 7.0.0 | verify upstream |
| `dirs-sys` | 0.5.0 | verify upstream |
| `dispatch2` | 0.3.1 | verify upstream |
| `displaydoc` | 0.2.7 | verify upstream |
| `dlopen2` | 0.8.2 | verify upstream |
| `dlopen2_derive` | 0.4.3 | verify upstream |
| `dom_query` | 0.30.0 | verify upstream |
| `dpi` | 0.1.2 | verify upstream |
| `dtoa` | 1.0.11 | verify upstream |
| `dtoa-short` | 0.3.5 | verify upstream |
| `dunce` | 1.0.5 | verify upstream |
| `dyn-clone` | 1.0.20 | verify upstream |
| `embed-resource` | 3.0.12 | verify upstream |
| `embed_plist` | 1.2.2 | verify upstream |
| `equivalent` | 1.0.3 | verify upstream |
| `erased-serde` | 0.4.12 | verify upstream |
| `errno` | 0.3.15 | verify upstream |
| `event-listener` | 5.4.2 | verify upstream |
| `event-listener-strategy` | 0.5.4 | verify upstream |
| `fastrand` | 2.5.0 | verify upstream |
| `fdeflate` | 0.3.7 | verify upstream |
| `field-offset` | 0.3.7 | verify upstream |
| `find-msvc-tools` | 0.1.18 | verify upstream |
| `flate2` | 1.1.11 | verify upstream |
| `fnv` | 1.0.7 | verify upstream |
| `foldhash` | 0.2.0 | verify upstream |
| `foreign-types` | 0.5.0 | verify upstream |
| `foreign-types-macros` | 0.2.4 | verify upstream |
| `foreign-types-shared` | 0.3.1 | verify upstream |
| `form_urlencoded` | 1.2.3 | verify upstream |
| `futures-channel` | 0.3.34 | verify upstream |
| `futures-core` | 0.3.34 | verify upstream |
| `futures-executor` | 0.3.34 | verify upstream |
| `futures-io` | 0.3.34 | verify upstream |
| `futures-macro` | 0.3.34 | verify upstream |
| `futures-sink` | 0.3.34 | verify upstream |
| `futures-task` | 0.3.34 | verify upstream |
| `futures-util` | 0.3.34 | verify upstream |
| `gdk` | 0.19.0 | verify upstream |
| `gdk-pixbuf` | 0.22.11 | verify upstream |
| `gdk-pixbuf-sys` | 0.22.9 | verify upstream |
| `gdk-sys` | 0.19.0 | verify upstream |
| `gdkwayland-sys` | 0.19.0 | verify upstream |
| `gdkx11` | 0.19.0 | verify upstream |
| `gdkx11-sys` | 0.19.0 | verify upstream |
| `generic-array` | 0.14.7 | verify upstream |
| `getrandom` | 0.3.4 | verify upstream |
| `getrandom` | 0.4.4 | verify upstream |
| `gio` | 0.22.11 | verify upstream |
| `gio-sys` | 0.22.11 | verify upstream |
| `glib` | 0.22.11 | verify upstream |
| `glib-macros` | 0.22.11 | verify upstream |
| `glib-sys` | 0.22.11 | verify upstream |
| `glob` | 0.3.4 | verify upstream |
| `gobject-sys` | 0.22.9 | verify upstream |
| `gtk` | 0.19.0 | verify upstream |
| `gtk-sys` | 0.19.0 | verify upstream |
| `gtk3-macros` | 0.19.0 | verify upstream |
| `hashbrown` | 0.17.2 | verify upstream |
| `heck` | 0.5.0 | verify upstream |
| `html5ever` | 0.40.1 | verify upstream |
| `http` | 1.6.0 | verify upstream |
| `http-body` | 1.1.0 | verify upstream |
| `http-body-util` | 0.1.5 | verify upstream |
| `httparse` | 1.10.1 | verify upstream |
| `httpdate` | 1.0.4 | verify upstream |
| `hybrid-array` | 0.4.16 | verify upstream |
| `hyper` | 1.13.1 | verify upstream |
| `hyper-util` | 0.1.22 | verify upstream |
| `iana-time-zone` | 0.1.65 | verify upstream |
| `iana-time-zone-haiku` | 0.1.2 | verify upstream |
| `ico` | 0.6.0 | verify upstream |
| `icu_collections` | 2.4.0 | verify upstream |
| `icu_locale_core` | 2.4.0 | verify upstream |
| `icu_normalizer` | 2.4.0 | verify upstream |
| `icu_normalizer_data` | 2.4.0 | verify upstream |
| `icu_properties` | 2.4.0 | verify upstream |
| `icu_properties_data` | 2.4.0 | verify upstream |
| `icu_provider` | 2.4.0 | verify upstream |
| `ident_case` | 1.0.1 | verify upstream |
| `idna` | 1.1.0 | verify upstream |
| `idna_adapter` | 1.2.2 | verify upstream |
| `indexmap` | 2.15.0 | verify upstream |
| `infer` | 0.22.0 | verify upstream |
| `ipnet` | 2.12.3 | verify upstream |
| `itoa` | 1.0.19 | verify upstream |
| `javascriptcore-rs` | 2.1.0 | verify upstream |
| `javascriptcore-rs-sys` | 2.1.0 | verify upstream |
| `jni` | 0.21.1 | verify upstream |
| `jni-sys` | 0.3.1 | verify upstream |
| `jni-sys` | 0.4.1 | verify upstream |
| `jni-sys-macros` | 0.4.1 | verify upstream |
| `js-sys` | 0.3.107 | verify upstream |
| `json-patch` | 5.0.0 | verify upstream |
| `jsonptr` | 0.8.2 | verify upstream |
| `keyboard-types` | 0.8.3 | verify upstream |
| `libappindicator` | 0.10.0 | verify upstream |
| `libappindicator-sys` | 0.10.0 | verify upstream |
| `libc` | 0.2.191 | verify upstream |
| `libdbus-sys` | 0.2.7 | verify upstream |
| `libloading` | 0.9.1 | verify upstream |
| `libredox` | 0.1.25 | verify upstream |
| `link-section` | 0.19.5 | verify upstream |
| `litemap` | 0.8.3 | verify upstream |
| `lock_api` | 0.4.14 | verify upstream |
| `log` | 0.4.35 | verify upstream |
| `markup5ever` | 0.40.0 | verify upstream |
| `matchit` | 0.8.4 | verify upstream |
| `memchr` | 2.8.4 | verify upstream |
| `memoffset` | 0.9.1 | verify upstream |
| `mime` | 0.3.18 | verify upstream |
| `miniz_oxide` | 0.8.9 | verify upstream |
| `miniz_oxide` | 0.9.1 | verify upstream |
| `mio` | 1.2.6 | verify upstream |
| `muda` | 0.22.3 | verify upstream |
| `ndk` | 0.9.0 | verify upstream |
| `ndk-context` | 0.1.1 | verify upstream |
| `ndk-sys` | 0.6.0+11769913 | verify upstream |
| `new_debug_unreachable` | 1.0.6 | verify upstream |
| `num-conv` | 0.2.2 | verify upstream |
| `num-traits` | 0.2.19 | verify upstream |
| `num_enum` | 0.7.6 | verify upstream |
| `num_enum_derive` | 0.7.6 | verify upstream |
| `objc2` | 0.6.5 | verify upstream |
| `objc2-app-kit` | 0.3.2 | verify upstream |
| `objc2-cloud-kit` | 0.3.2 | verify upstream |
| `objc2-core-data` | 0.3.2 | verify upstream |
| `objc2-core-foundation` | 0.3.2 | verify upstream |
| `objc2-core-graphics` | 0.3.2 | verify upstream |
| `objc2-core-image` | 0.3.2 | verify upstream |
| `objc2-core-location` | 0.3.2 | verify upstream |
| `objc2-core-text` | 0.3.2 | verify upstream |
| `objc2-encode` | 4.1.0 | verify upstream |
| `objc2-exception-helper` | 0.1.1 | verify upstream |
| `objc2-foundation` | 0.3.2 | verify upstream |
| `objc2-io-surface` | 0.3.2 | verify upstream |
| `objc2-quartz-core` | 0.3.2 | verify upstream |
| `objc2-ui-kit` | 0.3.2 | verify upstream |
| `objc2-user-notifications` | 0.3.2 | verify upstream |
| `objc2-web-kit` | 0.3.2 | verify upstream |
| `once_cell` | 1.21.4 | verify upstream |
| `option-ext` | 0.2.0 | verify upstream |
| `pango` | 0.22.9 | verify upstream |
| `pango-sys` | 0.22.11 | verify upstream |
| `parking` | 2.2.1 | verify upstream |
| `parking_lot` | 0.12.5 | verify upstream |
| `parking_lot_core` | 0.9.12 | verify upstream |
| `percent-encoding` | 2.3.2 | verify upstream |
| `phf` | 0.14.0 | verify upstream |
| `phf_codegen` | 0.14.0 | verify upstream |
| `phf_generator` | 0.14.0 | verify upstream |
| `phf_macros` | 0.14.0 | verify upstream |
| `phf_shared` | 0.14.0 | verify upstream |
| `pin-project-lite` | 0.2.19 | verify upstream |
| `pkg-config` | 0.3.34 | verify upstream |
| `plist` | 1.10.5 | verify upstream |
| `png` | 0.18.1 | verify upstream |
| `potential_utf` | 0.1.6 | verify upstream |
| `powerfmt` | 0.2.1 | verify upstream |
| `ppv-lite86` | 0.2.21 | verify upstream |
| `precomputed-hash` | 0.1.1 | verify upstream |
| `proc-macro-crate` | 3.5.0 | verify upstream |
| `proc-macro2` | 1.0.107 | verify upstream |
| `quick-xml` | 0.42.0 | verify upstream |
| `quote` | 1.0.47 | verify upstream |
| `r-efi` | 5.3.0 | verify upstream |
| `r-efi` | 7.2.0 | verify upstream |
| `rand` | 0.9.5 | verify upstream |
| `rand_chacha` | 0.9.0 | verify upstream |
| `rand_core` | 0.9.5 | verify upstream |
| `raw-window-handle` | 0.6.2 | verify upstream |
| `reactor-sim-v2` | 0.1.0 | verify upstream |
| `redox_syscall` | 0.5.18 | verify upstream |
| `redox_users` | 0.5.3 | verify upstream |
| `regex` | 1.13.2 | verify upstream |
| `regex-automata` | 0.4.19 | verify upstream |
| `regex-syntax` | 0.8.12 | verify upstream |
| `reqwest` | 0.13.5 | verify upstream |
| `rustc-hash` | 2.1.5 | verify upstream |
| `rustc_version` | 0.4.1 | verify upstream |
| `rustversion` | 1.0.23 | verify upstream |
| `ryu` | 1.0.23 | verify upstream |
| `same-file` | 1.0.6 | verify upstream |
| `schemars` | 0.8.22 | verify upstream |
| `schemars_derive` | 0.8.22 | verify upstream |
| `scopeguard` | 1.2.0 | verify upstream |
| `selectors` | 0.41.0 | verify upstream |
| `semver` | 1.0.28 | verify upstream |
| `serde` | 1.0.230 | verify upstream |
| `serde-untagged` | 0.1.9 | verify upstream |
| `serde_core` | 1.0.230 | verify upstream |
| `serde_derive` | 1.0.230 | verify upstream |
| `serde_derive_internals` | 0.29.1 | verify upstream |
| `serde_json` | 1.0.157 | verify upstream |
| `serde_path_to_error` | 0.1.20 | verify upstream |
| `serde_repr` | 0.1.21 | verify upstream |
| `serde_spanned` | 1.1.3 | verify upstream |
| `serde_urlencoded` | 0.7.1 | verify upstream |
| `serde_with` | 3.25.0 | verify upstream |
| `serde_with_macros` | 3.25.0 | verify upstream |
| `serialize-to-javascript` | 0.1.2 | verify upstream |
| `serialize-to-javascript-impl` | 0.1.2 | verify upstream |
| `servo_arc` | 0.5.0 | verify upstream |
| `sha1` | 0.10.7 | verify upstream |
| `sha2` | 0.10.9 | verify upstream |
| `sha2` | 0.11.3 | verify upstream |
| `shlex` | 2.0.1 | verify upstream |
| `signal-hook-registry` | 1.4.9 | verify upstream |
| `simd-adler32` | 0.3.10 | verify upstream |
| `siphasher` | 1.0.5 | verify upstream |
| `slab` | 0.4.12 | verify upstream |
| `smallvec` | 1.16.6 | verify upstream |
| `socket2` | 0.6.7 | verify upstream |
| `soup3` | 0.9.0 | verify upstream |
| `soup3-sys` | 0.9.0 | verify upstream |
| `stable_deref_trait` | 1.2.1 | verify upstream |
| `static_vcruntime` | 3.0.0 | verify upstream |
| `string_cache` | 0.11.0 | verify upstream |
| `string_cache_codegen` | 0.11.2 | verify upstream |
| `strsim` | 0.11.1 | verify upstream |
| `swift-rs` | 1.0.9 | verify upstream |
| `syn` | 2.0.119 | verify upstream |
| `syn` | 3.0.10 | verify upstream |
| `sync_wrapper` | 1.0.3 | verify upstream |
| `synstructure` | 0.14.0 | verify upstream |
| `system-deps` | 7.0.8 | verify upstream |
| `system-deps` | 9.0.1 | verify upstream |
| `tao` | 0.38.0 | verify upstream |
| `tao-macros` | 0.1.4 | verify upstream |
| `target-lexicon` | 0.13.5 | verify upstream |
| `tauri` | 2.13.1 | verify upstream |
| `tauri-build` | 2.8.1 | verify upstream |
| `tauri-codegen` | 2.8.1 | verify upstream |
| `tauri-macros` | 2.8.1 | verify upstream |
| `tauri-runtime` | 2.13.1 | verify upstream |
| `tauri-runtime-wry` | 2.14.0 | verify upstream |
| `tauri-utils` | 2.11.1 | verify upstream |
| `tauri-winres` | 0.3.7 | verify upstream |
| `tendril` | 0.5.1 | verify upstream |
| `thiserror` | 1.0.69 | verify upstream |
| `thiserror` | 2.0.21 | verify upstream |
| `thiserror-impl` | 1.0.69 | verify upstream |
| `thiserror-impl` | 2.0.21 | verify upstream |
| `time` | 0.3.55 | verify upstream |
| `time-core` | 0.1.9 | verify upstream |
| `time-macros` | 0.2.32 | verify upstream |
| `tinystr` | 0.8.5 | verify upstream |
| `tokio` | 1.54.2 | verify upstream |
| `tokio-macros` | 2.7.2 | verify upstream |
| `tokio-tungstenite` | 0.26.2 | verify upstream |
| `tokio-tungstenite` | 0.29.0 | verify upstream |
| `tokio-util` | 0.7.20 | verify upstream |
| `toml` | 1.2.3+spec-1.1.0 | verify upstream |
| `toml_datetime` | 1.1.3+spec-1.1.0 | verify upstream |
| `toml_edit` | 0.25.22+spec-1.1.0 | verify upstream |
| `toml_parser` | 1.1.7+spec-1.1.0 | verify upstream |
| `toml_writer` | 1.2.0+spec-1.1.0 | verify upstream |
| `tower` | 0.5.3 | verify upstream |
| `tower-http` | 0.6.11 | verify upstream |
| `tower-layer` | 0.3.3 | verify upstream |
| `tower-service` | 0.3.3 | verify upstream |
| `tracing` | 0.1.45 | verify upstream |
| `tracing-core` | 0.1.37 | verify upstream |
| `tray-icon` | 0.27.0 | verify upstream |
| `try-lock` | 0.2.5 | verify upstream |
| `tungstenite` | 0.26.2 | verify upstream |
| `tungstenite` | 0.29.0 | verify upstream |
| `typeid` | 1.0.3 | verify upstream |
| `typenum` | 1.20.1 | verify upstream |
| `unicode-ident` | 1.0.27 | verify upstream |
| `unicode-segmentation` | 1.14.0 | verify upstream |
| `url` | 2.5.9 | verify upstream |
| `urlpattern` | 0.6.0 | verify upstream |
| `utf-8` | 0.7.6 | verify upstream |
| `utf8_iter` | 1.1.0 | verify upstream |
| `utf_types` | 1.0.0 | verify upstream |
| `uuid` | 1.29.3 | verify upstream |
| `version-compare` | 0.2.2 | verify upstream |
| `version_check` | 0.9.5 | verify upstream |
| `vswhom` | 0.1.0 | verify upstream |
| `vswhom-sys` | 0.1.3 | verify upstream |
| `walkdir` | 2.5.1 | verify upstream |
| `want` | 0.3.2 | verify upstream |
| `wasi` | 0.11.1+wasi-snapshot-preview1 | verify upstream |
| `wasip2` | 1.0.4+wasi-0.2.12 | verify upstream |
| `wasm-bindgen` | 0.2.130 | verify upstream |
| `wasm-bindgen-futures` | 0.4.80 | verify upstream |
| `wasm-bindgen-macro` | 0.2.130 | verify upstream |
| `wasm-bindgen-macro-support` | 0.2.130 | verify upstream |
| `wasm-bindgen-shared` | 0.2.130 | verify upstream |
| `wasm-streams` | 0.5.0 | verify upstream |
| `web-sys` | 0.3.107 | verify upstream |
| `web-time` | 1.1.0 | verify upstream |
| `web_atoms` | 0.3.0 | verify upstream |
| `webkit2gtk` | 3.1.0 | verify upstream |
| `webkit2gtk-sys` | 3.1.0 | verify upstream |
| `webview2-com` | 0.39.1 | verify upstream |
| `webview2-com-macros` | 0.8.1 | verify upstream |
| `webview2-com-sys` | 0.39.1 | verify upstream |
| `winapi` | 0.3.9 | verify upstream |
| `winapi-i686-pc-windows-gnu` | 0.4.0 | verify upstream |
| `winapi-util` | 0.1.11 | verify upstream |
| `winapi-x86_64-pc-windows-gnu` | 0.4.0 | verify upstream |
| `window-vibrancy` | 0.8.1 | verify upstream |
| `windows` | 0.62.2 | verify upstream |
| `windows-collections` | 0.3.2 | verify upstream |
| `windows-core` | 0.62.2 | verify upstream |
| `windows-future` | 0.3.2 | verify upstream |
| `windows-implement` | 0.60.2 | verify upstream |
| `windows-interface` | 0.59.3 | verify upstream |
| `windows-link` | 0.2.1 | verify upstream |
| `windows-link` | 0.101.0 | verify upstream |
| `windows-numerics` | 0.3.1 | verify upstream |
| `windows-result` | 0.4.1 | verify upstream |
| `windows-strings` | 0.5.1 | verify upstream |
| `windows-sys` | 0.45.0 | verify upstream |
| `windows-sys` | 0.61.2 | verify upstream |
| `windows-sys` | 0.101.0 | verify upstream |
| `windows-targets` | 0.42.2 | verify upstream |
| `windows-threading` | 0.2.1 | verify upstream |
| `windows-version` | 0.1.7 | verify upstream |
| `windows_aarch64_gnullvm` | 0.42.2 | verify upstream |
| `windows_aarch64_msvc` | 0.42.2 | verify upstream |
| `windows_i686_gnu` | 0.42.2 | verify upstream |
| `windows_i686_msvc` | 0.42.2 | verify upstream |
| `windows_x86_64_gnu` | 0.42.2 | verify upstream |
| `windows_x86_64_gnullvm` | 0.42.2 | verify upstream |
| `windows_x86_64_msvc` | 0.42.2 | verify upstream |
| `winnow` | 1.0.5 | verify upstream |
| `winreg` | 0.56.0 | verify upstream |
| `wit-bindgen` | 0.57.1 | verify upstream |
| `writeable` | 0.6.4 | verify upstream |
| `wry` | 0.58.2 | verify upstream |
| `x11` | 2.21.0 | verify upstream |
| `x11-dl` | 2.21.0 | verify upstream |
| `yoke` | 0.8.4 | verify upstream |
| `yoke-derive` | 0.8.4 | verify upstream |
| `zerocopy` | 0.8.66 | verify upstream |
| `zerocopy-derive` | 0.8.66 | verify upstream |
| `zerofrom` | 0.1.8 | verify upstream |
| `zerofrom-derive` | 0.1.8 | verify upstream |
| `zerotrie` | 0.2.5 | verify upstream |
| `zerovec` | 0.11.9 | verify upstream |
| `zerovec-derive` | 0.11.7 | verify upstream |
| `zlib-rs` | 0.6.10 | verify upstream |
| `zmij` | 1.0.23 | verify upstream |

### Python packages from `physics/requirements.lock`

`physics/requirements.lock` records name and version only. License is `verify upstream` unless the retained table at the top of this file already records that package.

| Package | Locked version | License |
|---|---|---|
| `asttokens` | 3.0.2 | verify upstream |
| `attrs` | 26.1.0 | verify upstream |
| `cached-property` | 2.0.1 | verify upstream |
| `colorama` | 0.4.6 | verify upstream |
| `contourpy` | 1.4.0 | verify upstream |
| `CoolProp` | 8.1.0 | MIT (retained earlier row) |
| `cycler` | 0.12.1 | verify upstream |
| `endf` | 0.1.12 | verify upstream |
| `exceptiongroup` | 1.3.2 | verify upstream |
| `executing` | 2.3.0 | verify upstream |
| `fonttools` | 4.69.1 | verify upstream |
| `future` | 1.0.0 | verify upstream |
| `h5py` | 3.16.0 | verify upstream |
| `iniconfig` | 2.3.1 | verify upstream |
| `ipython` | 9.19.1 | verify upstream |
| `ipython_pygments_lexers` | 1.2.0 | verify upstream |
| `jedi` | 0.20.2 | verify upstream |
| `jsonschema` | 4.26.0 | MIT (retained earlier row) |
| `jsonschema-specifications` | 2025.9.1 | verify upstream |
| `kiwisolver` | 1.5.1 | verify upstream |
| `lxml` | 6.2.1 | verify upstream |
| `matplotlib` | 3.11.2 | verify upstream |
| `matplotlib-inline` | 0.2.2 | verify upstream |
| `mcpl` | 2.2.8 | verify upstream |
| `mcpl-core` | 2.2.8 | verify upstream |
| `mcpl-python` | 2.2.8 | verify upstream |
| `munkres` | 1.1.4 | verify upstream |
| `ncrystal` | 4.4.6 | verify upstream |
| `ncrystal-core` | 4.4.6 | verify upstream |
| `ncrystal-python` | 4.4.6 | verify upstream |
| `numpy` | 2.5.5 | verify upstream |
| `openmc` | 0.16.0 | MIT (retained earlier row) |
| `packaging` | 26.4 | verify upstream |
| `pandas` | 3.1.2 | verify upstream |
| `parso` | 0.8.8 | verify upstream |
| `pexpect` | 4.9.0 | verify upstream |
| `pillow` | 13.0.0 | verify upstream |
| `pip` | 26.3.1 | verify upstream |
| `pluggy` | 1.7.0 | verify upstream |
| `prompt_toolkit` | 3.0.53 | verify upstream |
| `psutil` | 7.2.2 | verify upstream |
| `ptyprocess` | 0.7.0 | verify upstream |
| `pure_eval` | 0.2.4 | verify upstream |
| `Pygments` | 2.21.0 | verify upstream |
| `pyparsing` | 3.3.4 | verify upstream |
| `pytest` | 9.2.0 | MIT (retained earlier row) |
| `python-dateutil` | 4.0.0 | verify upstream |
| `referencing` | 0.37.0 | verify upstream |
| `rpds-py` | 2026.9.1 | verify upstream |
| `scipy` | 1.18.1 | verify upstream |
| `stack_data` | 0.6.3 | verify upstream |
| `tomli` | 2.5.0 | verify upstream |
| `traitlets` | 5.16.1 | verify upstream |
| `typing_extensions` | 4.16.0 | verify upstream |
| `tzdata` | 2026.6 | verify upstream |
| `uncertainties` | 3.2.3 | verify upstream |
| `wcwidth` | 0.9.6 | verify upstream |

Python 3.13.18 is recorded in `docs/ENVIRONMENT_LOCK.md` and `physics/conda-lock-linux-64.txt`. The retained table lists PSF-2.0. The conda lockfile itself has no license field.

ruff 0.17.7 is recorded in `docs/ENVIRONMENT_LOCK.md` and `physics/pyproject.toml`. The retained table lists MIT. ruff is not listed in `physics/requirements.lock`.

NumPy 2.5.5 and SciPy 1.18.1 are recorded in `physics/requirements.lock` and `physics/conda-lock-linux-64.txt`. Their licenses are `verify upstream`.

### conda-lock packages (`physics/conda-lock-linux-64.txt`)

The conda lockfile is an `@EXPLICIT` URL list and contains no license fields. Count: 161 package URLs. License for every conda package: `verify upstream`.

| Package archive | License |
|---|---|
| `ca-certificates-2026.11.20-hbd8a1cb_0.conda` | verify upstream |
| `eigen-abi-3.4.0.100-h3bcb7cf_2.conda` | verify upstream |
| `font-ttf-dejavu-sans-mono-2.37-hab24e00_0.tar.bz2` | verify upstream |
| `font-ttf-inconsolata-3.000-h77eed37_0.tar.bz2` | verify upstream |
| `font-ttf-source-code-pro-2.038-h77eed37_0.tar.bz2` | verify upstream |
| `font-ttf-ubuntu-0.83-hc364b38_5.conda` | verify upstream |
| `ld_impl_linux-64-2.46.1-bootstrap_ha15bf96_3.conda` | verify upstream |
| `libgomp-16.2.0-he0feb66_8.conda` | verify upstream |
| `libzlib-1.3.2-hc0fcb76_4.conda` | verify upstream |
| `python_abi-3.13-9_cp313.conda` | verify upstream |
| `tzdata-2026e-h5d301ff_0.conda` | verify upstream |
| `_openmp_mutex-4.5-20_gnu.conda` | verify upstream |
| `fonts-conda-forge-1-hc364b38_1.conda` | verify upstream |
| `zlib-1.3.2-hc0fcb76_4.conda` | verify upstream |
| `zstd-1.6.0-h5c3369b_0.conda` | verify upstream |
| `fonts-conda-ecosystem-1-hc364b38_1.conda` | verify upstream |
| `libgcc-16.2.0-ha9f2e26_8.conda` | verify upstream |
| `bzip2-1.0.8-hda65f42_10.conda` | verify upstream |
| `c-ares-1.34.9-hebe6cf0_0.conda` | verify upstream |
| `fribidi-1.0.18-h7cc23a3_0.conda` | verify upstream |
| `keyutils-1.6.3-h7cc23a3_1.conda` | verify upstream |
| `libbrotlicommon-1.2.1-h39a168f_1.conda` | verify upstream |
| `libdeflate-1.27-h3e2fecd_0.conda` | verify upstream |
| `libev-4.33-h280c20c_3.conda` | verify upstream |
| `libexpat-2.11.0-hd2095e1_0.conda` | verify upstream |
| `libffi-3.7.0-h81df57d_1.conda` | verify upstream |
| `libgfortran5-16.2.0-h6b99dfc_8.conda` | verify upstream |
| `libiconv-1.18-h0cb94f2_3.conda` | verify upstream |
| `libjpeg-turbo-3.2.1-h7cc23a3_0.conda` | verify upstream |
| `liblzma-5.8.5-h7cc23a3_0.conda` | verify upstream |
| `libmpdec-4.0.0-hb03c661_2.conda` | verify upstream |
| `libpng-1.6.59-h922cc85_0.conda` | verify upstream |
| `libpython-3.13.18-hd51c5da_101_cp313.conda` | verify upstream |
| `libstdcxx-16.2.0-h934c35e_8.conda` | verify upstream |
| `libuuid-2.42.4-hcfc3c73_1.conda` | verify upstream |
| `libwebp-base-1.6.0-hd42ef1d_1.conda` | verify upstream |
| `mcpl-lib-2.2.8-h922cc85_1.conda` | verify upstream |
| `ncurses-6.6-hdb14827_1.conda` | verify upstream |
| `openssl-3.6.5-h781a0a9_0.conda` | verify upstream |
| `pthread-stubs-0.4-h7cc23a3_1004.conda` | verify upstream |
| `ruff-0.17.7-hf19af3b_0.conda` | verify upstream |
| `tk-8.6.13-noxft_h1df4ec4_4.conda` | verify upstream |
| `xorg-libice-1.1.2-h280c20c_0.conda` | verify upstream |
| `xorg-libxau-1.0.12-h7cc23a3_2.conda` | verify upstream |
| `xorg-libxdmcp-1.1.5-h7cc23a3_2.conda` | verify upstream |
| `fmt-12.2.1-h93db7a8_0.conda` | verify upstream |
| `graphite2-1.3.15-h54a6638_1.conda` | verify upstream |
| `icu-79.1-py314hb486520_0.conda` | verify upstream |
| `lerc-4.3.0-he78707d_0.conda` | verify upstream |
| `libaec-1.1.8-h659bb9a_1.conda` | verify upstream |
| `libbrotlidec-1.2.1-ha411449_1.conda` | verify upstream |
| `libbrotlienc-1.2.1-h018ffa1_1.conda` | verify upstream |
| `libedit-3.1.20260512-pl5321h373387f_0.conda` | verify upstream |
| `libfreetype6-2.15.0-h287fe76_1.conda` | verify upstream |
| `libgfortran-16.2.0-h69a702a_8.conda` | verify upstream |
| `libnghttp2-1.71.0-hc5e5977_1.conda` | verify upstream |
| `libssh2-1.11.1-h1814cea_3.conda` | verify upstream |
| `libxcb-1.17.0-hb83e432_3.conda` | verify upstream |
| `metis-5.1.0-h86e3903_1008.conda` | verify upstream |
| `ncrystal-lib-4.4.6-h7033f15_0.conda` | verify upstream |
| `pcre2-10.49-h8b3dc9c_0.conda` | verify upstream |
| `pixman-0.46.4-h54a6638_3.conda` | verify upstream |
| `qhull-2020.2-haf43d43_6.conda` | verify upstream |
| `readline-8.3-h45f7bd0_2.conda` | verify upstream |
| `xorg-libsm-1.2.6-h0d788c3_1.conda` | verify upstream |
| `zlib-ng-2.3.3-hce19668_1.conda` | verify upstream |
| `brotli-bin-1.2.1-h9908984_1.conda` | verify upstream |
| `krb5-1.22.3-hcdfc7bb_1.conda` | verify upstream |
| `libboost-1.90.0-h7e4b7b8_6.conda` | verify upstream |
| `libfreetype-2.15.0-hfc2019e_1.conda` | verify upstream |
| `libglib-2.90.2-hb382ddc_0.conda` | verify upstream |
| `libopenblas-0.3.34-pthreads_hf13c14d_2.conda` | verify upstream |
| `libpsl-0.23.1-h7fe8442_4.conda` | verify upstream |
| `libsqlite-3.55.0-hf739112_0.conda` | verify upstream |
| `libtiff-4.7.2-h57b6509_4.conda` | verify upstream |
| `libxml2-16-2.15.4-h8e18bcb_2.conda` | verify upstream |
| `xorg-libx11-1.8.14-hb83e432_0.conda` | verify upstream |
| `brotli-1.2.1-h505cf86_1.conda` | verify upstream |
| `fontconfig-2.18.4-h4db4eae_0.conda` | verify upstream |
| `freetype-2.15.0-h83a4d98_1.conda` | verify upstream |
| `lcms2-2.20-h9073bf1_0.conda` | verify upstream |
| `libblas-3.11.0-12_h4a7cf45_openblas.conda` | verify upstream |
| `libcurl-8.24.0-h4c5f8ca_0.conda` | verify upstream |
| `libxml2-2.15.4-he62e462_2.conda` | verify upstream |
| `msgpack-cxx-7.0.0-hd4e3f64_2.conda` | verify upstream |
| `openjpeg-2.5.4-heb1ab33_2.conda` | verify upstream |
| `python-3.13.18-hf47f18c_101_cp313.conda` | verify upstream |
| `xorg-libxext-1.3.7-h7cc23a3_1.conda` | verify upstream |
| `xorg-libxrender-0.9.13-h7cc23a3_0.conda` | verify upstream |
| `asttokens-3.0.2-pyhd8ed1ab_0.conda` | verify upstream |
| `attrs-26.1.0-pyhcf101f3_0.conda` | verify upstream |
| `cached_property-2.0.1-pyhcf101f3_0.conda` | verify upstream |
| `cairo-1.18.6-h9f5ca07_3.conda` | verify upstream |
| `colorama-0.4.6-pyhd8ed1ab_1.conda` | verify upstream |
| `cpython-3.13.18-py313hd8ed1ab_101.conda` | verify upstream |
| `cycler-0.12.1-pyhcf101f3_2.conda` | verify upstream |
| `executing-2.3.0-pyhd8ed1ab_0.conda` | verify upstream |
| `future-1.0.0-pyhd8ed1ab_2.conda` | verify upstream |
| `hdf5-1.14.6-nompi_h8b857d7_111.conda` | verify upstream |
| `iniconfig-2.3.1-pyhd8ed1ab_0.conda` | verify upstream |
| `kiwisolver-1.5.1-py313h2551ef2_5.conda` | verify upstream |
| `libcblas-3.11.0-12_h0358290_openblas.conda` | verify upstream |
| `liblapack-3.11.0-12_h47877c9_openblas.conda` | verify upstream |
| `libxslt-1.1.45-h8e12856_1.conda` | verify upstream |
| `mcpl-core-2.2.8-pyh3697e0e_1.conda` | verify upstream |
| `munkres-1.1.4-pyhd8ed1ab_1.conda` | verify upstream |
| `ncrystal-core-4.4.6-pyh694c41f_0.conda` | verify upstream |
| `njoy2016-2016.78-py313h0b6e630_2.conda` | verify upstream |
| `packaging-26.4-pyhc364b38_0.conda` | verify upstream |
| `parso-0.8.8-pyh5ded981_0.conda` | verify upstream |
| `pillow-13.0.0-py313h3b26573_1.conda` | verify upstream |
| `pip-26.3.1-pyh145f28c_0.conda` | verify upstream |
| `pluggy-1.7.0-pyh5ded981_0.conda` | verify upstream |
| `psutil-7.2.2-py313hd42f317_4.conda` | verify upstream |
| `ptyprocess-0.7.0-pyhd8ed1ab_1.conda` | verify upstream |
| `pure_eval-0.2.4-pyhd8ed1ab_0.conda` | verify upstream |
| `pygments-2.21.0-pyhcf101f3_0.conda` | verify upstream |
| `pyparsing-3.3.4-pyh5ded981_0.conda` | verify upstream |
| `python-tzdata-2026.6-pyh5ded981_0.conda` | verify upstream |
| `rpds-py-2026.9.1-py313ha296275_1.conda` | verify upstream |
| `tomli-2.5.0-pyh5ded981_0.conda` | verify upstream |
| `traitlets-5.16.1-pyhcf101f3_0.conda` | verify upstream |
| `typing_extensions-4.16.0-pyhcf101f3_0.conda` | verify upstream |
| `cached-property-2.0.1-pyhcf101f3_0.conda` | verify upstream |
| `exceptiongroup-1.3.2-pyh5ded981_0.conda` | verify upstream |
| `fonttools-4.69.1-py313h2af15c8_1.conda` | verify upstream |
| `ipython_pygments_lexers-1.2.0-pyh5ded981_0.conda` | verify upstream |
| `jedi-0.20.2-pyh5ded981_0.conda` | verify upstream |
| `libharfbuzz-15.2.0-h3ca84f1_1.conda` | verify upstream |
| `lxml-6.2.1-py313h817f802_0.conda` | verify upstream |
| `matplotlib-inline-0.2.2-pyh5ded981_1.conda` | verify upstream |
| `moab-5.6.0-nompi_notempest_h111a96c_111.conda` | verify upstream |
| `numpy-2.5.5-py313hb5f73ae_1.conda` | verify upstream |
| `pexpect-4.9.0-pyhd8ed1ab_1.conda` | verify upstream |
| `python-dateutil-4.0.0-pyh5ded981_0.conda` | verify upstream |
| `python-gil-3.13.18-h4df99d1_101.conda` | verify upstream |
| `referencing-0.37.0-pyhcf101f3_0.conda` | verify upstream |
| `stack_data-0.6.3-pyhd8ed1ab_1.conda` | verify upstream |
| `_python_abi3_support-1.0-hd8ed1ab_3.conda` | verify upstream |
| `contourpy-1.4.0-py313h2551ef2_3.conda` | verify upstream |
| `dagmc-3.2.4-nompi_nodoubledown_hbd069a7_109.conda` | verify upstream |
| `h5py-3.16.0-nompi_py313hf402d47_105.conda` | verify upstream |
| `jsonschema-specifications-2025.9.1-pyhcf101f3_0.conda` | verify upstream |
| `libraqm-0.11.0-h0dfe367_1.conda` | verify upstream |
| `mcpl-python-2.2.8-pyh3697e0e_1.conda` | verify upstream |
| `ncrystal-python-4.4.6-pyh694c41f_0.conda` | verify upstream |
| `pandas-3.1.2-np2py313h4900a6c_1.conda` | verify upstream |
| `pytest-9.2.0-pyhc364b38_1.conda` | verify upstream |
| `scipy-1.18.1-py313hb5f73ae_5.conda` | verify upstream |
| `uncertainties-3.2.3-pyhd8ed1ab_0.conda` | verify upstream |
| `endf-0.1.12-py313h2551ef2_2.conda` | verify upstream |
| `jsonschema-4.26.0-pyhcf101f3_1.conda` | verify upstream |
| `matplotlib-base-3.11.2-py313he85fb2c_2.conda` | verify upstream |
| `mcpl-2.2.8-pyh47c8229_1.conda` | verify upstream |
| `ncrystal-4.4.6-pyh74d1f30_0.conda` | verify upstream |
| `python-abi3-3.13-h9bebd56_3.conda` | verify upstream |
| `coolprop-8.1.0-py313h969622e_0.conda` | verify upstream |
| `wcwidth-0.9.6-py311hd139983_0.conda` | verify upstream |
| `prompt-toolkit-3.0.53-pyha770c72_0.conda` | verify upstream |
| `ipython-9.19.1-pyh53cf698_0.conda` | verify upstream |
| `openmc-0.16.0-dagmc_nompi_py313h943371d_200.conda` | verify upstream |

### Nuclear data

ENDF/B-VIII.0 and ENDF/B-VII.1 provenance, URLs and SHA-256 values are recorded in `SOURCES.md` and `data/nuclear_data_manifest.json`. The retained nuclear-data table above is unchanged. The nuclear data files are not redistributed with Reactor Sim v2.
