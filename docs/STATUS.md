# Status

Deadline Mon 2026-12-14 about 14:54 MT (trust the portal timer).

## Sun 2026-12-13 00:50 (CP1 nearly closed: full pipeline runs, 787 fleet run in flight)

Measured, from stored run artifacts (runs live in `L:/Projects/graymatter-runs/<id>`):

| Run | Object | Fleet | Sim mission | Wall | Stations | True cov @3 mm | Of observable | RMS 0-100 mm | Points >100 mm | Audit |
|---|---|---|---|---|---|---|---|---|---|---|
| box02 | box 1.2x0.8x0.6 m | 1 rover | 24.8 min | 618 s | 15 | 77.9% | 99.99% | 1.11 mm | 74,849 | pass |
| box04 | same | rover + crane | 13.3 min | 143 s | 14 | 66.7% | 85.8% | 1.06 mm | 0 | pass |
| box05 | same | rover + crane | 17.8 min | 111 s | 14 | 76.2% | 97.9% | 0.86 mm | 0 | pass |

The box sits on the floor, so 22% of its surface (the underside) cannot be seen by anything:
77.8% is the ceiling for total coverage on that object. box04 exposed that the controller's
coverage estimate was optimistic (it counted points instead of measuring where they fell); box05
has the fixed estimate.

What changed since the last entry
- S1 (simulator), S2 (eval, audit, runner), S3 (discovery, store, export), A1 (API), V1 (viewer)
  merged. 121 fast tests green, import contracts kept (3 of 3).
- Mission is now a multi-unit scheduler: every unit is a generator, the unit with the lowest
  mission clock moves next, so rovers and the crane scan at the same time and nobody plans with
  information a teammate has not measured yet.
- Crane-hung Leica RTC700 works end to end (scanner hangs 0.9 m below the hook block; the first
  version had it inside the hangar model's hook mesh and it saw no targets).
- Capture planning: one azimuth sweep per station, split into runs of constant step. A spinning
  mirror costs the same time per column whatever the elevation window, so overlapping range-bin
  sweeps were pure waste. 787 station volume fell from about 110 M points to about 25 M.
- Coverage estimate: 2.5 mm bitmaps per 15 cm patch (seen / good cells), not point counts.
- Aimed resection: the instrument is pointed at up to 64 chosen survey spheres instead of
  searching the whole dome (saves about 25 s per station), with the full search as fallback.
- Export: region-of-interest crop first, hangar margin scales with predicted sigma, floor
  exception removed. That exception let bare floor through whenever a station's range offset
  lifted it a few mm (74,849 stray points on box02, 589,995 on an intermediate run; now 0).
- The controller stores only rows that can ever be exported, with their original row index,
  so provenance still resolves to the simulator's signed packets.
- Rover to rover avoidance (standing positions, live corridors, next goals), 12 docks, shared
  discovery tour, fleet size in `config/fleet.yaml`.

In flight
- `b787_b`: 787-10, 6 rovers + crane, 50 min mission budget. First detail station at 4.5 min.
- Viewer v2 (fleet + crane rendering) in worktree `../gm-wt-v2-web`.

Next
- Read the 787 result, fix what it shows, tag `v-baseline`.
- Per-station range-offset self-calibration from the survey spheres (largest remaining error
  term: 1.2 mm, 1 sigma, per setup). Needs the audit to apply the logged scalar.
- Docker build test, BOM PDF, README, hosting proposal for Will.

## Sun 2026-12-13 early morning (CP1 in progress)

Done on main
- Contracts v1 frozen (messages, msgpack codec with field denylist, HMAC hash chain), `docs/INTERFACES.md`.
- `common/`: SE(3), hangar map (SHA-256 allowlist, refuses any other STL), ZeroMQ transport.
- TLS resection from surveyed spheres (weighted Kabsch, SE(3) Gauss-Newton, Huber, chi2 rejection,
  spread gate, 6x6 covariance). Unit test: 95th percentile 0.6 mm / 0.5 mm-at-7 m.
- 199 survey targets on wall standoffs (`config/survey_targets.yaml`).
- Planner: surfel model from own points, ray-cast NBV with travel-aware lazy greedy, 2-opt route,
  A* on sensed occupancy (unobserved floor is never free).
- Mission v0 + `controller/main.py`.
- Product models: AgileX Ranger Mini v3 (manufacturer URDF + meshes, decimated), Leica RTC
  datasheet-dimension model (`proxy: true`), hangar + target GLBs. `THIRD_PARTY_NOTICES.md`, `AI_USE.md`.
- Compliance tests: import boundary (import-linter + AST/token scan), contract denylist.

In flight (Sonnet agents, separate worktrees)
- S1 simulator (TLS model, targets, rover, fcl collisions, server, logs).
- S2 eval + audit + runner + PLY IO.
- S3 discovery, ROI, point store, export, candidate stations/windows.

Next
- Merge S1, S3, S2; first end-to-end 787 run; true coverage from eval.
- Web viewer v0, API, Docker; crane RTC700 A/B.

Open items for Will
- `C:\Windows\System32\git.bat` is a broken shim (points to a missing Git install). Needs an admin
  fix; agents use Git Bash's git meanwhile.
- No GitHub remote yet; creating one needs your OK (rule 9).
- `public/hangar.stl` is committed (organizer file). Decide before publishing the repo.
