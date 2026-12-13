# S2: evaluator, auditor, runner

Owner files: `eval/`, `audit/`, `runner/scan.py`, `common/ply_io.py`, `scan.ps1`, `scan.sh`, tests under
`tests/{unit,property,compliance,fixtures}`. No edits to contracts, sim, controller or config.

## Evaluator (`python -m eval.cli --object <stl> --ply <ply> --out <dir> [--seed 2026] [--samples N]`)
- GT samples: area-weighted barycentric (`eval/sample.py`), `N = max(1e6, area/(2 mm)^2)` capped at 5e6, fixed seed.
  For the 787 this is 5e6 (cap hit).
- Coverage: point to point, cKDTree on output points inside the object AABB + 0.1 m. Above 5e7 points the
  space is tiled into 4 m cells and each GT cell is queried against its 27-cell neighbourhood (exact within the 0.1 m
  cap). Tiled and single modes are tested to agree.
- Accuracy: Open3D `RaycastingScene.compute_distance` (checked against `trimesh.proximity` in a test). RMS over
  3-100 mm and 0-100 mm, median/p95/p99 over <=100 mm, count > 100 mm (includes points outside the AABB margin).
  More than 3e7 in-AABB points are randomly subsampled for the error stats (flag `error_metrics_subsampled`).
- Duplicates/uniformity: fraction of points whose nearest other point is < 0.5 mm; NN spacing median and IQR.
  Single mode uses all points (cap 1.5e7 queried); tiled mode covers points in cells that contain surface.
- Observable surface: 32 hemisphere rays, escape > 0.5 m, floor-facing-down unobservable, on a 2e5 subset. Meshes
  that are not consistently wound are treated two-sided.
- Regions: 787-10 approximate geometric classifier (bbox match), else height band x normal direction.
  Always labelled approximate. Output: `metrics.json`, `regions.csv`, 5-line summary on stdout.

## Auditor (`python -m audit.cli --run <run_dir>`)
Writes `audit/audit.json`, exit 1 on failure. Checks HMAC and hash chain (contracts.signing), every PLY row against
`T[packet] @ xyz[packet][index]` (1e-5 m), rows without provenance, duplicate (packet, index) count (reported, not a
failure). Packet npz layouts accepted: one packet per file (scalar `packet_id`, `sensor_id`, `t`, `prev_hash`, `hmac`,
`xyz`) or many per file (arrays + `xyz` with `counts`/`offsets`, or `xyz_<id>`). Key file may be raw bytes or hex.

## Runner (`python -m runner.scan <stl> --out <dir>` / `./scan.ps1`, `./scan.sh`)
Out root `HANGAR_RUNS_DIR` else `./runs`. Starts sim then controller (scrubbed env, cwd repo root), tees console logs,
waits for the controller (6 h) then the sim (60 s grace, then kill), then eval + audit subprocesses, then merges
`report.json` (missing pieces become null with `null_reasons`) and `replay.json` (<= 20k timeline events, < 50 MB).
Extra flags: `--ctrl-timeout`, `--sim-grace`, `--sim-warmup` (default 1 s so the REP socket is bound), `--quiet`.
Exit code 0 only if controller and audit exit 0.

## Assumptions the integrator must check
- sim writes `sim/sim_report.json` (`mission_time_s`, optional `sensors_used`), `timeline.jsonl` (events with `type`
  such as `capture`, `t`), `collisions.jsonl`; controller writes `controller_report.json`, `plan.jsonl`.
- `controller/poses.json` values are 4x4 lists (or dicts with `T_world_sensor`).
- Fake sim/controller in `tests/fixtures/` exercise the full path over ZeroMQ.
- 787-10 perf (this machine): 7e6 output points vs 2e6 GT samples evaluated in 29.8 s (coverage 24 s, accuracy 2.4 s).
