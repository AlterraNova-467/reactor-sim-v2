# M5-T30 Three.js viewer feasibility spike

Isolated spike. Not part of the production frontend bundle. Preliminary, pending Astra sign-off. Visual pass or fail is V2 UI Designer's call.

## What this spike does

The spike loads the hidden BWR/4 Mk I feasibility fixture
`tests/fixtures/feasibility/bwr4_mk1_feasibility.json` and builds core geometry
from the declared design JSON:

- square prismatic map, instanced fuel pins, channel walls, reflector cells, and water cells
- control blades from `control_blade_positions_cm`
- radial layers resolved with the same selection rules as `physics/geometry/radial/resolve.py`
  (`hierarchy.radial_layers` first, legacy `radial_stack` accepted)

This fixture has no `hierarchy.radial_layers`. The resolver therefore reads the
legacy `radial_stack`: downcomer and pressure vessel. It declares no
`building_structure` layer, so the reactor-building toggle is present, hidden by
default, and disabled.

Out of scope, per Amendment A.12 and the ticket: containment, drywell, torus,
pumps, separators, and `hierarchy.plant_subparts`. PR #34 is not merged. The
spike uses core geometry only.

Views:

- Cutaway: nested quarter cutaway with clipping planes. No transparency.
- Exploded: axial slices, viewer tab only.
- Field: shared heatmap scale on the core.

No `tally_summary.json` mesh output is present in the repository test data.
Criterion 5 is **NOT TESTED**. The Field tab uses a labelled
`synthetic test pattern, not physics` only to exercise the color pipeline.

## Run the spike

From the repository root, after `npm --prefix frontend ci`:

```text
npm --prefix frontend exec -- vite --config spike/viewer/vite.config.mjs
```

Open `http://127.0.0.1:5180/`.

## Headless benchmark and screenshots

One command, no visible Chrome window:

```text
node frontend/spike/viewer/scripts/run_headless.mjs
```

On Windows or WSL, set `CHROME_PATH` if Chrome is not on `PATH`. Example:

```text
set CHROME_PATH=C:\Program Files\Google\Chrome\Application\chrome.exe
node frontend/spike/viewer/scripts/run_headless.mjs
```

The script starts the isolated Vite server, launches headless Chrome, writes
screenshots under `frontend/spike/viewer/screenshots/`, and writes
`frontend/spike/viewer/screenshots/benchmark_results.json`.

Orbit FPS is `1000 / measured frame time`. Each sample moves the camera, calls
`renderer.render`, then `readPixels` to force completion. Headless Chrome on
this path did not provide a reliable `requestAnimationFrame` clock.

## Measured numbers from this VM

All numbers below come from the headless run recorded in
`screenshots/benchmark_results.json` at `2026-12-31T04:40:21.452Z`.

WebGL renderer string:

`ANGLE (Google, Vulkan 1.3.0 (SwiftShader Device (Subzero) (0x0000C0DE)), SwiftShader driver)`

These are **software renderer** numbers. They are not RTX PRO 1000 Blackwell
measurements. BiggestBlackbox GPU numbers still need to be collected with the
same command on that machine.

| Quantity | Measured value |
| --- | --- |
| Viewport | 1440 x 900 |
| Load time, design JSON to first frame | 331.10000000009313 ms |
| Orbit frames | 36 |
| Median FPS | 0.1164883543831223 |
| 5th-percentile FPS | 0.09932952570151478 |
| Draw calls | 7 |
| Triangles | 945016 |
| GPU memory estimate | 16542720 bytes |
| Building shown during benchmark | false, because the fixture declares no building layer |

The proposed 30 fps median target is not evaluated here as a pass or fail. The
software-renderer result is far below that proposed target. A hardware run on
the NVIDIA laptop is required before using FPS to choose the Section 3.4
fallback.

## Side-by-side comparison with the target renders

Spike screenshots:

- `screenshots/step9_cutaway.png` next to `step9_viewer_final.png` and `step9_as4.png`
- `screenshots/step9_exploded.png` next to `step9_viewer_final_exploded.png`
- `screenshots/step12_field.png` next to `step12_results3d_a.png`

The builder does not declare visual pass or fail.

| Feature | Spike result versus target renders |
| --- | --- |
| Materials | close. Vessel, water, reflector, channel, fuel, and absorber use distinct opaque colors from the design roles. The Blender metal and ceramic polish is not reproduced. |
| Shading | close. The core is darker than the vessel. Soft Blender shading and even pin-side lighting are not reproduced; the cut core face reads nearly black. |
| Water tint | close. Downcomer and map water cells are opaque blue. The target renders show a softer water volume. Transparency is rejected, so that see-through water look is not attempted. |
| Cutaway | close. Nested quarter cutaway uses clipping planes and shows vessel, water, and core. The mockup also shows containment and internals, which are out of this spike's scope. |
| Exploded | close. Axial slices are a viewer tab and separate the vessel, water, and core. Slice count and camera framing differ from the Blender exploded render. |
| Field coloring | close for the color pipeline only. The Field tab shows quantity, units, and the shared scale, labelled `synthetic test pattern, not physics`. Mapping a real `mesh_3d_flux_heating` result is **NOT TESTED**. |

## Criterion status

1. BWR/4 Mk I fixture renders from its design JSON, with Cutaway and Exploded views. The reactor-building toggle is present and hidden by default. The fixture declares no building layer, so the toggle stays disabled.
2. Headless screenshots and the comparison table are in this README. Visual pass or fail is left to V2 UI Designer.
3. Performance was measured headlessly on this VM at 1440 x 900. Median and 5th-percentile FPS, load time, draw calls, triangle count, and GPU memory estimate are recorded above. These are software-renderer numbers.
4. The WebGL renderer string is recorded. Headless Chrome used SwiftShader. The numbers are labelled software.
5. **NOT TESTED.** No real `tally_summary.json` mesh output is available in the repository test data.
6. Recommendation is below.

## Recommendation

**Change approach** for the live Step 9 / Step 12 look, and keep Three.js for
geometry generation.

Reasons:

- Procedural instanced geometry, clipping-plane cutaway, axial exploded slices,
  and the heatmap color pipeline all run from the design JSON.
- The current real-time materials, core shading, and opaque water tint are only
  close to the offline Blender renders. Matching that polish in the browser is
  still unverified.
- This VM measured a software renderer at a median of
  0.1164883543831223 fps for 945016 triangles. That result cannot stand in for
  the RTX PRO 1000 Blackwell target.
- Rev 5 Section 3.4 cross-section fallback should stay available, but it should
  not be selected from these software-renderer numbers. Run the same headless
  command on the Windows/WSL NVIDIA laptop first. If that hardware median is
  below the proposed 30 fps target, then use assembly-level or cross-section
  fallback rather than pin-level shading.

Do not treat the synthetic field pattern as physics. Criterion 5 stays untested
until a real job-folder `tally_summary.json` with `mesh_3d_flux_heating` is
available.
