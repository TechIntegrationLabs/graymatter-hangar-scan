# Status

Deadline Mon 2026-12-14 about 14:54 MT (trust the portal timer).

## Sun 2026-12-13 04:00 (planner fixes from the first benchmark suite; 787 run exporting)

All numbers below come from stored run artifacts under the runs directory (run name in brackets).
Seed 1, 6 rovers + crane, 7 of 20 sensors. Coverage is the true value from `eval/`, RMS is over 0 to 100 mm.

### What the first suite showed (`s1_*`, mostly on the code before tonight's fixes)

| Object | Stations | Mission min | Wall min | Cov 3 mm % | Of observable % | RMS mm | Collisions | Audit |
|---|---|---|---|---|---|---|---|---|
| channel | 24 | 8.4 | 5.5 | 69.1 | 83.2 | 0.58 | 0 | pass |
| duct | 33 | 15.7 | 10.6 | 80.6 | 81.7 | 0.51 | 0 | pass |
| large_frame | 37 | 18.1 | 26.4 | 92.6 | 98.8 | 0.63 | 0 | pass |
| machine_under_hook | 26 | 11.8 | 8.1 | 80.8 | 94.1 | 0.55 | 0 | pass |
| small_part_centre | 10 | 3.9 | 3.1 | 40.5 | 50.1 | 0.53 | 0 | pass |
| small_part_near_wall | 11 | 4.5 | 3.0 | 36.9 | 45.8 | 0.33 | 0 | pass |
| thin_plate | 21 | 5.4 | 4.8 | 64.9 | 66.2 | 0.58 | 0 | pass |
| vehicle | 34 | 20.5 | 10.5 | 78.0 | 78.2 | 0.68 | 0 | pass |

Accuracy and compliance held everywhere (every audit passes, no collisions, no point beyond 100 mm).
Coverage did not, and each gap had a cause that could be found in the plan log:

| Cause | Fix | Evidence (before to after, same object and seed) |
|---|---|---|
| A unit with no worthwhile view retired for good, even while teammates were still revealing surface. Every surfel in a teammate's whole queue was treated as taken. | Units wait and plan again; only a teammate's next view is discounted; give-up counters are per carrier kind. | channel: 69.1 to 78.7 % (83.2 to 94.8 % of observable) [`s1_channel`, `ch4`] |
| A scanner at 1.60 m cannot see a downward face below its own height, and a rover that tall cannot go under a low belly. | Every other rover carries its scanner on a 0.65 m riser. Planner keeps a second obstacle layer for the low rovers and masks the part of the dome the deck hides. | duct: 80.6 to 88.4 %, undersides at 1 to 3 m 38 to 99 % [`s1_duct`, `duct2`] |
| Three drives in a row with no path were scored as three stations with no gain, which retired the rover. | A failed drive is not a measurement; standing places are limited to the region the rover can reach. | in `duct2` five of six rovers quit this way after 2 or 3 stations; rerun in suite `s2` |
| The planning model holds only measured surface, so a side nobody had looked at asked for nothing. Small parts were scanned from one side. | Exploration ring: rovers stand beside every side of the footprint (2.5 m out) and take a coarse look-around scan before refinement. | small part: 40.5 to 75.0 % (50.1 to 92.8 % of observable), same 3.9 min [`s1_small_part_centre`, `sp2`] |

Suite `s2` (all fixes) is running. The table above will be replaced by it.

### 787 status

`b787_f` (code before these fixes) finished its mission at the 50 min budget with 51 stations and 80.7 % estimated
coverage, and is exporting. It is the first full-size test of export, evaluation and audit. All six rovers retired at
18 min in that run for the reasons above, so its coverage and time will not be the final numbers. The run directory is
47 GB, which matters for hosting (see `docs/HOSTING.md`).

### Also done since 00:50

- Upload page is the front door (`/`), with a Full scan or Fast preview choice; the viewer opens for a run or the sample.
- The public job listing is gone (a job id is the only key to a job); it needs an operator token.
- Viewer draws each rover's mast at its own height.

### Next

1. Read `b787_f` true metrics, export time and peak memory; rerun the 787 on current code.
2. Read suite `s2`; fix what it shows (thin plate and vehicle are the weakest left).
3. Fleet size against cost on the 787 (3, 4 and 6 rovers), then tag `v-baseline`.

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
