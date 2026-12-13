# V1: web replay viewer (`web/`)

Vite + React + TypeScript + react-three-fiber. Static build, no server needed.

```
cd web
npm install
npm run dev                      # copies ../assets and ./sample to public/, serves on :5173 (loads the synthetic sample)
npm run build                    # tsc --noEmit + vite build -> web/dist (relative base, host anywhere)
npm run sample                   # regenerate web/sample/* (synthetic data)
npm run screenshots              # headless chrome/edge shots into web/screenshots (needs a built dist/)
```

Loading a run: `?run=<url of run folder>` (fetches `replay.json`, `report.json`, and `cloud_preview` from replay.json,
default `controller/object_preview.ply`), or drag and drop / "Open run files" with `replay.json` (+ `report.json`, + a PLY).
With no `?run` the bundled sample is shown. Serve a run folder with any static server that sends CORS headers
(or put the folder next to `dist/`).

## Keys the viewer reads (all optional, missing data shows "n/a")

`replay.json` (what `runner/scan.py:build_replay` writes today):
- `timeline[]`: events with `type` (or `kind`) and `t` (mission seconds).
  - `pose`: `unit` (default `R1`), `xyz` [x,y,z] of the carrier BASE FOOTPRINT on the floor (z = 0 for rovers, hook/head
    height for a crane), `yaw` (rad, rover +x forward). If `yaw` is missing it is derived from motion direction.
    Needed for any animation. The sim currently only writes these inside `capture` events: please also write a
    `pose` event every 1 to 2 mission seconds while a unit moves (and at start/end of every command). Decimation keeps
    `capture`, `collision`, `start`, `finish`, `dock`, `target_scan` but must keep `pose`s too (or decimate them evenly).
  - `capture`: `t` = completion time, `packet_id`, `sensor_id`, `unit`, `duration_s` (default 10 if missing; active window
    is `[t - duration_s, t]`, or `t_start`/`t_end`), `pose` = [x,y,z,roll,pitch,yaw] of the sensor optical centre in world
    (alternatively `T` 4x4). Window `window` = [az_min, az_max, el_min, el_max, step] radians in the sensor frame
    (azimuth zero = carrier +x). If `window` is not on the event it is taken from the `plan.jsonl` `capture` line
    with the same `packet_id`.
- `planned_paths[]` (= `controller/plan.jsonl` lines): `kind` `path` {`unit`, `t`, `waypoints` [[x,y,yaw]...]},
  `station` {`unit`, `t`, `T` 4x4, `sigma_pos_m`, `targets`}, `capture` {`unit`, `packet_id`, `n`, `window`, `purpose`},
  `fleet` {`units`:[{`unit`,`kind` rover|crane,`product`,`sensors`}]}, `safety`, `resection_failed`, `finish`.
  Legacy `{unit, path:[[x,y]...]}` is accepted.
- `collisions[]`: `t`, `a`, `b` (parts), `message`, and ideally `xyz` [x,y,z] (world). Without `xyz` the position is
  taken from the track of the unit named in `a`/`b`. Falls back to `report.collisions.items`.
- `targets` {`targets`:[{`id`,`xyz`}], `diameter_m`}; `cloud_preview` path relative to the run folder.
- Optional `units`: [{`id`,`kind`,`product`,`sensors`}] (overrides the `fleet` plan event).

`report.json` (as `build_report` writes it): `run_id`, `object`, `mission_time_s`, `wall_clock_s`, `sensors_used`,
`audit_pass`, `collisions.count`, `coverage_estimated.values.estimated_coverage.estimated_fraction` (0..1, shown as
"estimated by controller"), `true_metrics.coverage["3mm"|"100mm"]` and `true_metrics.accuracy.rms_3_100mm_mm|rms_0_100mm_mm`
(shown as "evaluated after run").

PLY: binary little endian `float x,y,z` + `uchar sensor_id` (also ascii, double, and files without `sensor_id`).

## Notes
- Hangar GLB is a single mesh, so the roof/wall cutaway uses clipping planes (roof above z = 24.5 m, front wall y < -33.5 m).
- Robot meshes follow `assets/ranger_mini/model.json` joint tree; the Leica model is a proxy (`proxy: true`), flagged in the legend.
- The sample is synthetic (`report.synthetic = true`), not a simulator result.
