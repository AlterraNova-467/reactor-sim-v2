# M6 Packaging Prep: Windows NSIS/WiX bundler and WSL2/OpenMC bootstrap

Ticket: M6 packaging prep (non-UI)
Inputs: `src-tauri/tauri.conf.json`, `docs/ENVIRONMENT_LOCK.md`, `data/nuclear_data_manifest.json`, `physics/conda-lock-linux-64.txt`
Related rules: Rev 5 Sections 0.3, 1.6, 1.7; AGENTS.md isolation and install-time network rules
Date: 2026-12-29

This document records the Windows bundler configuration, the auditable WSL2/OpenMC bootstrap scripts, and the installer-trust options that Astra still needs to decide. It does not change M5 UI pages, styling, or layout.

## 1. Scope

M6 packaging prep adds:

- Tauri v2 Windows bundle targets for NSIS (`nsis`) and WiX (`msi`)
- Hidden, idempotent WSL2 and pinned OpenMC environment setup
- Checksum-verified nuclear data download from the Gate 3 manifest
- SHA-256 verification of built installer artifacts
- A written comparison of NSIS versus WiX, and of unsigned mitigation versus commercial Authenticode

Pinned versions used by these scripts are read from `docs/ENVIRONMENT_LOCK.md` and the lockfiles named there:

| Component | Exact locked version | Source |
|---|---|---|
| OpenMC | 0.16.0 | `docs/ENVIRONMENT_LOCK.md`, `physics/conda-lock-linux-64.txt` |
| CoolProp | 8.1.0 | `docs/ENVIRONMENT_LOCK.md`, `physics/conda-lock-linux-64.txt` |
| Python | 3.13.18 | `docs/ENVIRONMENT_LOCK.md`, `physics/conda-lock-linux-64.txt` |
| Rust | 1.100.1 | `docs/ENVIRONMENT_LOCK.md`, `src-tauri/Cargo.lock` |
| Node.js | 26.14.0 | `docs/ENVIRONMENT_LOCK.md` |
| Tauri | 2.13.1 crate / 2.13.0 `@tauri-apps/api` | `docs/ENVIRONMENT_LOCK.md` |
| WebView2 Runtime | 159.0.4402.55 | `docs/ENVIRONMENT_LOCK.md` |
| mamba | 2.9.0 | `docs/ENVIRONMENT_LOCK.md` |

Nuclear data URLs and SHA-256 values are read only from `data/nuclear_data_manifest.json`:

| Library | Archive | Archive SHA-256 | Official URL |
|---|---|---|---|
| ENDF/B-VIII.0 | `endfb80.tar.xz` | `200cc6b97aa8cacc3f70ebc169bb91cf39381875fc80fb91ec5d84292da9b970` | `https://anl.box.com/shared/static/uhbxlrx7hvxqw27psymfbhi7bx7s6u6a.xz` |
| ENDF/B-VII.1 | `endfb71.tar.xz` | `5bc4b62a602d569e3a801c3499f03378192e83623c3eb39500804178706781f9` | `https://anl.box.com/shared/static/9igk353zpy8fn9ttvtrqgzvw1vtejoz6.xz` |

`docs/ENVIRONMENT_LOCK.md` records the Miniforge prefix `/home/drewm/miniforge3` and does not record a Miniforge installer URL or SHA-256. The bootstrapper therefore refuses to download Miniforge until Astra records those values. A local installer may be supplied only together with `REACTOR_SIM_V2_MINIFORGE_INSTALLER` and `REACTOR_SIM_V2_MINIFORGE_SHA256`.

## 2. Local-only runtime and flagged install-time network use

The installed application remains local-only:

- `src-tauri/tauri.conf.json` sets `bundle.createUpdaterArtifacts` to `false`
- `plugins` is empty, so no updater plugin endpoints are configured
- `bundle.windows.timestampUrl`, `certificateThumbprint`, and `signCommand` are unset
- No telemetry endpoint is present in the Tauri config

Flagged install-time network uses, and only these:

1. Single-click Windows installer/bootstrapper downloading pinned dependencies and WSL/OpenMC packages during installation
2. Fresh download and SHA-256 checksum verification of official OpenMC nuclear data libraries listed in `data/nuclear_data_manifest.json`

WebView2 install mode is `downloadBootstrapper`, which is an install-time fetch of the Microsoft WebView2 runtime when the locked minimum version `159.0.4402.55` is missing. Runtime operation of Reactor Sim v2 does not use that path.

## 3. Tauri Windows bundler configuration

`src-tauri/tauri.conf.json` now sets:

- `identifier`: `com.astra.reactorsim.v2`
- `bundle.targets`: `["nsis", "msi"]`
- NSIS: per-machine install, LZMA compression, English UI, hidden POSTINSTALL hook `installer/nsis_hooks.nsh`
- WiX: `en-US`, `enableElevatedUpdateTask` false
- Bundled resources: installer scripts, `ENVIRONMENT_LOCK.md`, `nuclear_data_manifest.json`, and `physics/conda-lock-linux-64.txt`

Tauri v2 names the WiX target `msi`. The MSI package is produced by the WiX Toolset. Building MSI packages requires a Windows host. NSIS packages can be cross-compiled with caveats; the owner's Windows 11 + WSL2 host remains the packaging host.

No paid signing certificate is required to build. Unsigned builds succeed with `certificateThumbprint` left null.

Build commands on the locked Windows host, after the M5 frontend production build exists:

```text
npm --prefix frontend run build
npm --prefix frontend exec tauri build
```

Expected artifact directories under the Tauri target tree:

- NSIS: `src-tauri/target/release/bundle/nsis/`
- WiX/MSI: `src-tauri/target/release/bundle/msi/`

After a build, compute checksums:

```text
python installer/verify_installer_artifacts.py --compute src-tauri/target/release/bundle --output installer/SHA256SUMS.json
python installer/verify_installer_artifacts.py --verify installer/SHA256SUMS.json src-tauri/target/release/bundle
```

## 4. NSIS versus WiX

| Topic | NSIS (`nsis`, `-setup.exe`) | WiX (`msi`, `.msi`) |
|---|---|---|
| Tauri target name | `nsis` | `msi` |
| Output | Setup executable | Windows Installer package |
| Custom bootstrap | `installer/nsis_hooks.nsh` POSTINSTALL can launch the hidden PowerShell bootstrapper | Requires a WiX custom action or fragment; not wired in this prep change |
| Elevation | per-machine install can enable WSL optional features | MSI can run elevated through Windows Installer |
| Enterprise deployment | Common for desktop setup.exe distribution | Stronger Group Policy / SCCM deployment story |
| Build host | Windows preferred; Linux cross-compile is a last resort | Windows only |
| Upgrade story | NSIS upgrade handled by Tauri | Needs a stable WiX `upgradeCode` |

Recommendation for Astra: ship NSIS as the primary single-click installer because the POSTINSTALL hook can run `installer/bootstrap_wsl_openmc.ps1` without a visible terminal, and keep the WiX MSI target enabled for managed Windows deployment. Pin the WiX `upgradeCode` after the first Windows `tauri inspect wix-upgrade-code` on the locked host. This prep change leaves `upgradeCode` unset so Tauri continues to derive it from the product name; inventing a GUID here would create an unrecorded identifier.

## 5. Unsigned mitigation versus commercial Authenticode

No paid certificate is purchased or assumed. Astra chooses one of the two tracks below before public distribution.

### 5.1 Unsigned-mitigation track

Use this track if Reactor Sim v2 is distributed without Authenticode:

1. Build on the locked Windows host from committed lockfiles (`src-tauri/Cargo.lock`, `frontend/package-lock.json`, `physics/conda-lock-linux-64.txt`).
2. Publish SHA-256 checksums of the NSIS and WiX artifacts with `installer/verify_installer_artifacts.py`.
3. Keep a reproducible-build record: git commit, toolchain versions from `docs/ENVIRONMENT_LOCK.md`, and the checksum JSON.
4. Scan the unsigned artifacts with current Microsoft Defender and at least one additional AV engine; record engine versions, date, and clean results.
5. Document SmartScreen reputation: unsigned new publishers commonly see a Windows SmartScreen warning until reputation accumulates. Users verify the published SHA-256 before running the installer.

This track needs no certificate purchase. It does not remove SmartScreen warnings.

### 5.2 Commercial Authenticode track

Use this track if Astra later decides to buy a code-signing certificate:

1. Obtain an Authenticode certificate from a commercial CA. Prefer an EV certificate if SmartScreen reputation needs to be established quickly.
2. Store the certificate in the Windows certificate store or hardware token on the signing host. Do not commit private keys.
3. Set `bundle.windows.certificateThumbprint` to the certificate SHA-1 thumbprint, `digestAlgorithm` to `sha256`, and a timestamp URL supplied by the CA. Those values are unknown until a certificate exists, so they stay unset in this prep change.
4. Sign both the application binary and the NSIS/MSI artifacts.
5. Recompute SHA-256 checksums of the signed artifacts and publish them.

Until Astra records a purchase decision, packaging stays on the unsigned-mitigation track.

## 6. End-to-end single-click bootstrapper flow

```text
Tauri NSIS installer
  -> copies Reactor Sim v2 and bundled installer resources
  -> NSIS_HOOK_POSTINSTALL
  -> hidden powershell.exe installer/bootstrap_wsl_openmc.ps1
       -> enable WSL2 if missing (may return 3010, reboot required)
       -> ensure an Ubuntu WSL distribution exists
       -> hidden wsl bash installer/setup_wsl_env.sh
            -> read OpenMC 0.16.0, CoolProp 8.1.0, Python 3.13.18 from ENVIRONMENT_LOCK.md
            -> use existing $HOME/miniforge3, or a SHA-256-verified local Miniforge installer
            -> conda create --name reactor_sim_v2 --file physics/conda-lock-linux-64.txt
            -> verify imported OpenMC, CoolProp, and Python versions
       -> hidden wsl python installer/fetch_nuclear_data.py --download --extract
            -> download only manifest source_url values
            -> fail closed on archive or cross_sections.xml SHA-256 mismatch
```

Idempotence:

- Existing WSL2 is left in place
- An existing `reactor_sim_v2` environment is version-checked and reused when the pins match
- An archive already on disk is reused only after its SHA-256 matches the manifest
- Re-running the bootstrapper after a WSL reboot continues from the same checks

Hidden processes:

- PowerShell starts WSL, DISM, and child setup with `Start-Process -WindowStyle Hidden`
- NSIS launches PowerShell with `-WindowStyle Hidden`
- The end user is not asked to type conda, curl, or OpenMC commands

Line endings:

- `.gitattributes` sets `*.sh text eol=lf` so `installer/setup_wsl_env.sh` stays LF after a Windows checkout with `core.autocrlf=true`
- `installer/bootstrap_wsl_openmc.ps1` copies `setup_wsl_env.sh` through `tr -d '\r'` into a WSL temp file before `bash` runs it, so a CRLF copy still executes

Current runtime path note: the Tauri worker still launches `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python`. The bootstrapper creates `$HOME/miniforge3/envs/reactor_sim_v2`, which matches that path on the lock host. Making the worker path host-independent is remaining M6 work in `src-tauri/src/**`, which this prep change does not touch.

Nuclear data destination: `$HOME/reactor_sim_v2_data/nuclear_data`, matching the lock-host storage root `/home/drewm/reactor_sim_v2_data/nuclear_data/` when `HOME=/home/drewm`.

Manual dry-run on a prepared host:

```text
python installer/fetch_nuclear_data.py --dry-run --manifest data/nuclear_data_manifest.json
wsl -e bash installer/setup_wsl_env.sh --dry-run
powershell -File installer/bootstrap_wsl_openmc.ps1 -DryRun
```

## 7. Script inventory

| File | Role |
|---|---|
| `installer/bootstrap_wsl_openmc.ps1` | Windows entry point: WSL2, hidden WSL setup, nuclear data fetch |
| `installer/setup_wsl_env.sh` | Create or verify the pinned `reactor_sim_v2` conda environment |
| `installer/fetch_nuclear_data.py` | Manifest-driven dry-run, download, extract, SHA-256 verify |
| `installer/verify_installer_artifacts.py` | Compute or verify NSIS/MSI SHA-256 records |
| `installer/nsis_hooks.nsh` | NSIS POSTINSTALL launch of the hidden bootstrapper |

`installer/fetch_nuclear_data.py` default action without `--download` is verification of the manifest and of any files already on disk. `--download` fetches missing archives from the manifest URLs. Any SHA-256 mismatch deletes a newly downloaded archive and exits non-zero.

## 8. Remaining M6 steps once M5 UI lands

1. Produce the M5 production frontend build (`frontend/dist`) on the locked Windows host.
2. Run `tauri build` for NSIS and WiX on that host and store the artifacts.
3. Record SHA-256 checksums and AV scan results for the unsigned artifacts.
4. Astra decides NSIS-only versus NSIS+WiX distribution, and unsigned mitigation versus commercial Authenticode.
5. Record the official Miniforge installer URL and SHA-256 in `docs/ENVIRONMENT_LOCK.md` before the bootstrapper is allowed to download Miniforge on a clean machine.
6. Pin the WiX `upgradeCode` from `tauri inspect wix-upgrade-code`.
7. Add a WiX custom action that launches the same hidden bootstrapper used by the NSIS hook.
8. Make the Tauri WSL Python path host-independent instead of the lock-host path `/home/drewm/miniforge3/envs/reactor_sim_v2/bin/python`.
9. Confirm first-run UX after M5 UI lands: reboot-required WSL enablement, bootstrap failure messages, and nuclear-data progress, without adding telemetry.
10. Re-run the full milestone exit checks after the UI freeze.

## 9. Verification for this prep change

```text
pytest tests/test_m6_packaging_prep.py
ruff check installer tests/test_m6_packaging_prep.py
cargo check --manifest-path src-tauri/Cargo.toml --locked
```
