# Interfaces (v1, frozen 2026-12-12 23:55 MT)

Single source of truth for the agents. Contracts live in `contracts/`; this file explains how
the processes use them. Change only through the integrator.

## Processes

```
runner/scan.py <object.stl> --out <run_dir> [--seed N]
  1. creates run_dir/{sim,controller,eval,audit}
  2. starts SIM   : python -m sim.server --object <stl> --run <run_dir>/sim --endpoint tcp://127.0.0.1:<port> --seed N
  3. starts CTRL  : python -m controller.main --endpoint tcp://127.0.0.1:<port> --out <run_dir>/controller
                    (env scrubbed: no object path in argv or env; cwd = repo root)
  4. waits for CTRL to exit, then sends nothing else; SIM exits on Finish
  5. runs EVAL    : python -m eval.cli --object <stl> --ply <run_dir>/controller/object.ply --out <run_dir>/eval
  6. runs AUDIT   : python -m audit.cli --run <run_dir>
  7. merges run_dir/report.json and run_dir/replay.json (viewer) from the three folders
scan.ps1 / scan.sh are thin wrappers around runner/scan.py.
```

Only `sim`, `eval`, `audit` and `runner` may receive the object path. `controller` imports only
`contracts`, `common` (+ numpy/scipy/open3d/trimesh for the HANGAR map only, through
`common.hangar_map.HangarMap`, which refuses any non-hangar SHA-256).

## Object placement

The object STL is used exactly as given: its coordinates ARE its world placement in the hangar
frame (metres, +Z up). No centring, no rescaling. The 787 sample sits at the origin on the floor.

## Simulator semantics (sim.server)

ZeroMQ REP, msgpack via `contracts.codec`. One request -> one reply.

| Request | Reply | Effect |
|---|---|---|
| `Hello` | `FleetInfo` | units, products, nominal sensor mounts, start estimates, hangar sha |
| `MoveBase(unit, waypoints)` | `Ack` | drives the TRUE robot along the commanded path (the commanded poses are interpreted as offsets from the robot's own odometry, so true error accumulates per station with GMR's prior), Ruckig/trapezoid timing, battery drain, swept collision check (robot+mast+scanner vs hangar, object, other robots). On contact: stop at last safe pose, `SafetyEvent(kind="bump")`, log the collision privately. |
| `MoveCrane(unit, bx, ty, hz)` | `Ack` | same for the crane head (bridge, trolley, hoist in sequence or combined) |
| `ScanTargets(sensor)` | `TargetScan` | visible survey spheres within 75 m (line of sight against hangar + object + robots), centre in sensor frame + covariance, ~10 s |
| `Capture(sensor, az/el window, step)` | `PointBatch` | ray cast on full-res meshes, noise model, timing; xyz in sensor frame |
| `Dock(unit)` | `Ack` | drive to dock, charge to 100 % with real charge time |
| `Finish` | `Ack` | writes private logs, exits |

Mission clock: one clock per unit. A command advances only its unit's clock (units work in
parallel). `Ack.mission_time` = max over units. Captures need the carrier stationary.

## Run-dir layout

```
sim/          PRIVATE: gt_poses.jsonl, collisions.jsonl, packets.npz (all PointBatch xyz + hashes),
              hmac.key, timeline.jsonl (true poses at every event, for the viewer), sim_report.json
controller/   object.ply, object_preview.ply, provenance.npz (per output row: packet_id, point index),
              poses.json (estimated T_world_sensor per packet + covariance), plan.jsonl
              (planned paths/stations), controller_report.json (estimated coverage, mission time, ...)
eval/         metrics.json (true coverage at 1/2/3/5/10/100 mm, RMS, percentiles, regions), samples seed
audit/        audit.json (provenance: every row == T_est(packet) @ xyz_sensor[idx]; HMAC chain ok)
report.json   merged: mission_time_s, wall_clock_s, collisions, estimated + true coverage, sensors used
replay.json   viewer: units, models, timeline (true poses), planned + executed paths, captures with
              FOV windows, targets, collisions, cloud preview path
```

## Points and provenance

Every output PLY row i must satisfy `row_i == T_est[packet_id_i] @ xyz_sensor[packet_id_i][idx_i]`
(float32 rounding). No meshing, no averaging, no synthetic points. Dedup keeps one real point.

## PLY

Binary little endian, `float x, float y, float z, uchar sensor_id`, world frame, metres.
Large clouds are streamed in chunks; a decimated preview is written alongside.
