# S1: simulator (`sim/`)

Entry: `python -m sim.server --object <stl> --run <sim_dir> --endpoint tcp://127.0.0.1:5555 --seed 0 [--rovers 1] [--crane 0] [--idle-timeout 3600]`.
`--run` is the sim's private dir itself (runner passes `<run_dir>/sim`). Exits on `Finish` (or idle timeout), writing `sim_report.json`.
Replies are only `contracts.messages` dataclasses. Truth lives only in the private logs.

## Files
`world.py` (one Open3D RaycastingScene: hangar gid 0, object gid 1, 145 mm survey spheres gid 2, icosphere sub=2),
`sensors/tls.py` (capture model), `sensors/targets.py` (ScanTargets), `platforms/rover.py`, `platforms/crane.py`,
`platforms/base.py` (trapezoid profiles, swept-collision bisection), `collision.py` (python-fcl), `logs.py`, `clock.py`,
`noise.py` (named seeded streams), `config.py`, `server.py` (`Simulator.handle()` is the whole protocol; ZeroMQ is a thin loop).

## Derived constants
* **column_rate = (2*pi/0.0006) / full_dome_s_at_6mm = 10471.98 / 100 = 104.72 columns/s** (RTC500 and RTC700).
* capture duration = max(n_rays/2e6, n_cols/104.72) + settle (first scan of a setup only) + n_returns/1e6 * 0.5 s.
  A full dome at 0.6 mrad is 10472 columns x 4364 rows = 45.7 M rays: column-bound, 100.0 s (but it exceeds the 25 M ray cap, so it must be split into windows).
  n_cols = azimuth grid points (full 2*pi window = round(2*pi/step)). Elevation is clipped to [-60, +90] deg.
* ScanTargets duration = 10 s + 0.2 s per observed target (+ settle if first scan of the setup).

## Semantics worth knowing (integrator / controller)
* **Setup** = the period between motions of a unit. Every MoveBase / MoveCrane / Dock starts a new setup, which re-draws the TLS range offset (N(0,1.2 mm)), ppm scale (N(0,10 ppm)) and compensator tilt (3 arcsec). Captures and ScanTargets within one setup share them. The 8 s (rover) / 15 s (crane) settle is charged once per setup, not per capture [ASM].
* The instrument is levelled: points are in a gravity-aligned frame (only yaw of the carrier + 3 arcsec residual tilt survive). `PointBatch.tilt` / `TargetScan.tilt` is the compensator reading (carrier roll/pitch + 3 arcsec noise), the controller may use it as a prior.
* MoveBase waypoints are in the estimated frame. After a completed move `OdometryReading.pose_estimate` equals the last waypoint exactly; the true pose = estimate composed with a fresh per-station error (sigma 15 mm per axis, 0.2 deg yaw), so truth drifts as a random walk over stations. z/roll/pitch (2 mm / 0.02 deg) are redrawn per station (not accumulated). Multi-waypoint commands stop at every waypoint (rest-to-rest trapezoid, segment time = max(translation, rotation) since the Ranger is omnidirectional).
* On a bump: `Ack.ok=False`, `safety=[SafetyEvent(kind="bump")]`, robot stays at the last collision-free pose (bisected to ~1.5 mm), `pose_estimate` is where the robot believes it stopped. Rover can drive away afterwards.
* `Dock`: drives straight to the dock pose (collision checked), snaps true = estimate = dock, charges (1-soc) * charge_h. Unit soc = min(rover pack, scanner batteries); rover drains over all unit time (6 h), scanner over scan time (4 h, RTC500). Commands other than Dock are refused at soc 0.
* Docks: rover_0 (-36,-30,0), rover_1 (36,-30,pi), rover_2 (-36,30,0). Sensor ids `tls_<n>` in order rovers then crane; crane unit `crane_0` (RTC700 inverted: sensor +z points down, so nadir is el = +90 deg in its frame).
* Crane envelope [ASM]: bridge x in [-38,38], trolley y in [-34,34], head z in [6, 20]. Collision: head vs object and rovers only (not the hangar mesh).
* Errors come back as `Ack(ok=False, message=...)` (bad unit/sensor, non-finite window, capture over the 25 M ray cap).

## Capture model [ASM] list
* Mixed-pixel detection is subsampled for speed: sub-rays (4, offset by the beam radius (6 mm + 0.5 mrad*R)/2) are cast only where the range-image second difference exceeds 3 beam radii (dilated by the footprint in pixels), range < 30 m. Planar slopes steeper than 75 deg incidence are flagged mixed analytically. Thin features with < 3 beam radii depth jump are not flagged.
* Incidence from the hit triangle's flat normal. Robots do not occlude rays (their proxies exist only for collision); the scanner's own mast is below the -60 deg limit.
* Per-ray angular noise 10 arcsec (no realism factor); range noise and offsets as in sensors.yaml (factor 1.5 on the (a + b R) term only).
* Survey sphere truth = surveyed + N(0, 0.5 mm) per axis, drawn once per run from the seed; the controller sees only the surveyed value.

## Private logs (`--run` dir)
`gt_poses.jsonl`, `collisions.jsonl` ({t, unit, part, other, position, penetration, all}), `timeline.jsonl` (init, move_start/end, pose ticks every 0.5 s mission time per unit, capture/targets with FOV window, collision, dock), `packets_XXXX.npz` (packet_id, sensor_id, t, prev_hash, hmac, offsets, xyz concatenated; chunked at 64 MB), `hmac.key` (32 random bytes), `sim_report.json`.
Hash chain: `prev_hash` of packet i = `link_hash(prev_hash_{i-1}, payload_digest_{i-1})`; HMAC = `sign(key, prev_hash, digest)`.
Determinism: same seed + same commands gives identical xyz and hash chain (the HMAC differs per run because the key is random).

## Measured
10.7 M rays (9.7 M primary + 1.0 M sub-rays) over the 787 + hangar, 4-core box: 6.4 s wall (1.66 M rays/s incl. numpy post-processing). 16.4 M-ray window: ~10.8 s. Simulator start with the 787 (BVH + scene build): ~5 s. Slow test: `tests/unit/test_sim_server.py::test_perf_ten_million_rays_on_787`.

## Limits
Single-process, strictly serial request handling; units' parallelism is clock-only (collision against another rover uses its pose at the time of the command). No dynamic obstacles in the ray scene. No wheel/floor model, no battery model for the crane (festoon power). Crane sway is a per-setup draw (0.5 mm), no dynamics.
