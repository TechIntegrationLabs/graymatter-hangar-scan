# V2: web replay viewer upgrade (`web/`)

Branch `v2-web` (worktree `../gm-wt-v2-web`). Only `web/` and this file changed. Builds on `V1_web.md`.

## What is new

- **Multi-unit fleet.** Every unit in the `fleet` plan event is rendered (any number of rovers, zero or one crane).
  Each unit gets a colour from the blue / cyan / green family (rovers) or amber (crane), assigned in `model.ts`
  (`ROVER_COLORS`, `CRANE_COLORS`). The colour drives the trail, planned path, stations, scan wedge, target-scan lines,
  floor beacon, unit label, timeline ticks and the point colour of that unit's sensor in the cloud.
  A legend on the stage lists unit id + product (click a unit to follow it); the Fleet section in the panel shows the full
  product string and sensors, wrapped. A synthetic 6 rover + crane run (derived from box05, not committed) stayed smooth.
- **Crane.** `Robots.tsx:CraneModel`: two bridge girders spanning Y at the crane X, trolley at the crane Y, hoist cable,
  hook block, bracket, and the RTC700 hanging inverted (rotation pi about X, then yaw) at the unit pose (optical centre).
  Floor beacon and a plumb line show the hang height. `crane_path` legs are drawn as a dashed 3D polyline, crane stations
  are rings at their real height with a plumb line, the crane trail keeps its real z.
- **Capture visualisation.** The wedge uses the capture window; for the crane it is flipped (sensor frame = world rotated
  by pi about X, so positive elevation looks down). Wedge length is illustrative (6 m rover; crane reaches roughly the floor).
  While a `target_scan` is active a pulse ring plus thin lines go from the sensor to the survey spheres (`TargetScans`).
  The replay carries only the number `n` of spheres seen, so the lines go to the nearest `min(n, 80)` spheres (stated in the legend).
- **Result cloud.** The viewer loads `cloud_preview` (default `controller/object_preview.ply`) and colours by sensor id,
  using the colour of the unit that carries that sensor (`tls_N` matched to the fleet sensors). If it cannot be fetched or
  parsed a visible chip "preview cloud not available (...)" shows on the stage and in the Layers section.
  `GET /runs/<name>/controller/object_preview.ply` is served by the API today (box05: about 25 MB, about 1.9 M points).
- **Run panel.** Simulated mission time and wall-clock time, units, stations, captures, collision count and list (time,
  the two parts, contact xyz), provenance audit (plus `audit_failures` when present), per-unit mission time (from
  `coverage_estimated.values.unit_time_s`, else the last activity of the unit in the replay), sensors used one per line
  with the carrier colour, "Coverage estimated by controller", "True metrics ground truth, evaluated after the run".
- **Timeline.** Speed presets 25x, 50x, 100x, 250x, 500x (44 px targets, full width row at 375 px), scrubber 52 px tall at
  mobile, ticks coloured by unit (collisions red).
- Bundled synthetic sample still loads (`?run` absent).

## Dev and screenshots

```
cd web && npm install
npm run dev -- --port 5199 --host 127.0.0.1      # /runs is proxied to http://127.0.0.1:8011 (API sends no CORS headers)
# open http://127.0.0.1:5199/?run=/runs/box05
npm run build && npx vite preview --port 5198    # preview proxies /runs too
node scripts/shot-v2.mjs http://127.0.0.1:5198 /runs/box05 screenshots/v2-box05 0,110,520,end [cam]
```
In Git Bash set `MSYS_NO_PATHCONV=1` so `/runs/box05` is not turned into a Windows path. `cam` is `overview|top|follow` or
`follow:<unit id>`. The script uses `window.__viewer` (seek, follow, setCam), a small test hook at the bottom of `store.ts`.
It prints the console error count for each viewport.

## Requests to integrator

1. **Which survey spheres each `target_scan` saw.** `target_scan` events carry only `n`. Please add `target_ids: ["T012", ...]`
   (ids as in `replay.targets.targets[].id`) so the viewer can draw lines to the real spheres instead of the n nearest.
2. **Crane geometry.** Viewer constants guess the bridge (girder span y = +-35 m, girder centre z = 20.6 m, trolley z = 21.5 m)
   and the hook block (0.9 m above the scanner). If the sim has real values, add them to `replay.json` (for example
   `crane: {girder_z, span_y, hook_above_scanner_m}`) and the viewer will use them.
3. **Crane scanner orientation in `capture.pose`.** The pose is `[x, y, z, 0, 0, yaw]` with roll and pitch zero even for the
   inverted RTC700. The viewer flips the wedge for `kind == "crane"`. A real roll of pi (or a 4x4 `T`) on the capture would let
   it drop that special case.
4. **Per-unit mission time in `report.json` at top level** (`unit_time_s`). It is only under
   `coverage_estimated.values.unit_time_s` now. The viewer reads both.
5. **Collision contact point.** `replay.collisions[]` should carry `xyz` (world) plus `unit`; the box05 run has no collisions,
   so the contact marker path is untested against real data (it falls back to the track of the colliding unit).
6. **Preview cloud size.** `object_preview.ply` for box05 is about 25 MB (about 1.9 M points, the full output). A decimated
   preview (say 300 k points) would load faster on mobile.
7. Optional: `nbv_round` batches (planned next-best-view stations) are in `plan.jsonl` but not drawn yet.
