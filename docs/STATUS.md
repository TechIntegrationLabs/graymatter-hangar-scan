# Status

Deadline Mon 2026-12-14 about 14:54 MT (trust the portal timer).

## Mon 2026-12-14 02:40 (all runs finished; submission files built; ready for hand-over)

### Paired crane-count test on the 787 (same seed, pipeline identical to `v-full`)
| Run | Crane scanners | Within 3 mm | Within 100 mm | RMS | Mission | Output points | Collisions | Audit |
|---|---|---|---|---|---|---|---|---|
| `b787_h2` | 2 | 93.44% | 99.49% | 0.544 mm | 122.2 min | 173,647,061 | 0 | pass |
| `b787_final` | 3 | 94.77% | 99.54% | 0.552 mm | 122.4 min | 176,522,777 | 0 | pass |

Both runs end at the two-hour mission cap. The third scanner buys 1.3 points of 3 mm coverage on an aircraft for $130,000; on the vehicle and the machine two and three are equal within noise. The default stays at three and the BOM write-up states the measured trade.

### Coverage against mission time, `b787_final` (3 mm / 100 mm)
45 min 56.3% / 94.8%; 60 min 68.8% / 96.4%; 90 min 86.1% / 98.6%; 120 min 93.9% / 99.5%; end 94.7% / 99.5%.

### Submission files
- `dist/BOM_F6RMWX.pdf`: 9 pages, built from `b787_final`, `vf_vehicle`, `vf_machine_under_hook`, `vf_thin_plate`, `vf_large_frame`, with the paired crane statement. Total $1,060,284, 7 of 20 sensors.
- `dist/HangarScan_demo_F6RMWX.mp4`: 1920x1080, 30 fps, 103 s, 62 MB, rendered from `b787_final` and `vf_vehicle`; every number on screen is read from run files.
- Public link https://hangar-scan-eight.vercel.app serves the viewer, eight featured frozen-code runs, the BOM PDF and the upload backend.
- Linux CI (tests, scan, Docker) green on main.

### Open for Will
Repo visibility for the judges; keep this workstation on and logged in while judging runs (the upload backend lives here); cost and mission time against the sample system are stated in the write-up, not hidden.

## Mon 2026-12-14 01:25 (final 787 run on frozen code: 94.8% within 3 mm, audit pass, 0 collisions)

### 787, run `b787_final` (seed 1, default fleet, default settings, pipeline identical to `v-full`)
- Coverage within 3 mm **94.77%** (94.81% of the observable surface); within 100 mm 99.54%.
- RMS error 0.552 mm over 0 to 100 mm; median 0.37 mm, p95 1.07 mm, p99 1.49 mm.
- 176,522,777 output points; 547 beyond 100 mm (the pre-freeze run `b787_k` had 776,203); 0.00% duplicates; neighbour spacing median 2.82 mm.
- Mission 122.4 min simulated, 135 stations, 2,983 captures. Wall clock 6 h 10 min on four cores shared with two other jobs (scan 5 h 41 min, eval 6 min, audit 22 min).
- 0 collisions. Provenance audit pass: every row traced, 0 HMAC failures.
- Weakest regions: landing gear 85.2%, horizontal tail 90.5%, nacelles 92.0%.
- Peak memory (sampled): evaluator 12.2 GB, audit 7.4 GB, controller 4.6 GB, simulator 1.6 GB. The scan itself fits in 8 GB; scoring an aircraft-size cloud wants 16 GB.
- `report.json` records the repository HEAD at report time (d6460ac); the run started at 2f70341 and the pipeline directories are identical between the two.

### Other frozen-code runs
- Benchmark suite `vf_*` (eight objects) and design comparison `rz_*` (15 runs) all finished with audit pass and 0 collisions. README table and the Design page read only from these.
- `b787_h2` (two crane scanners, same seed) is still running for the paired crane-count statement.

## Sun 2026-12-13 19:45 (code frozen at `v-full`; 787 at 94.4%; Linux run proven; final runs in progress)

### 787, run `b787_k` (seed 1, 4 rovers + crane with 3 scanners, 2 h mission cap)
- Coverage within 3 mm **94.43%** (94.47% of the observable surface); within 100 mm 99.63%.
- RMS 0.554 mm over 0 to 100 mm; median 0.364 mm, p95 1.094 mm.
- 176,245,005 points, 0.00% duplicates, median spacing 2.82 mm.
- Mission 122.4 min simulated, wall clock 5 h 37 min (other jobs shared the CPU).
- 139 stations, 2,836 captures, 0 collisions, audit pass.
- Coverage against mission time (3 mm / 100 mm): 20 min 22.7% / 83.7%; 30 min 35.7% / 89.1%;
  45 min 57.1% / 94.4%; 60 min 69.9% / 96.3%; 90 min 85.3% / 98.7%; 120 min 94.0% / 99.6%.
- One defect in that cloud: 776,203 points on catwalk and wall structure outside the aircraft.
  Cause and fix below. `b787_final` is the rerun on the fixed code.

### Fixes since 17:30, then the freeze
- **Discovery accepted sparse streaks of building returns** as part of the object. This was a
  regression from our own speed-up of the clustering (the grid version had lost the density
  test). Restored, with a test. Effect on the validation runs: near-wall part 0 points outside
  the object (was 7,795 or more); thin plate 94.0% (was 91.0%), also 0 outside; machine and
  vehicle unchanged.
- **Export drops clusters that hug the building**, as a second line of defence.
- **Mission cap 2 h** by default (was 4 h).
- Tag `v-full` at 2f70341. No algorithm changes after it. Later commits are documents, the
  hosting watchdog and the Linux packaging fixes below.

### Linux
The first run of the repository off this workstation (GitHub Actions, `.github/workflows/linux.yml`)
found three packaging defects, all fixed:
- `scan.sh` was not executable in the index.
- The Docker image lacked `libEGL` and `libusb`, so `import open3d` failed in the container.
- `manifold3d` (needed by the benchmark object generator) was only in the dev requirements.

After the fixes, on a clean Ubuntu checkout: ruff, the import boundary check and the unit and
compliance tests pass, and a full scan of the small part from `./scan.sh` gives 74.1% within 3 mm,
0 collisions, audit pass, 4.0 min mission, 1.6 min wall clock.

### Hosting
The backend and its tunnel are now kept up by a scheduled task (`tools/hosting/keepalive.py`),
which also redeploys the site if the tunnel address changes. See `docs/HOSTING.md`.

End-to-end check through the public link at 20:08, on the frozen code: the small part was
uploaded to `https://hangar-scan-eight.vercel.app/api/jobs`, scanned in the background (job
`8915017b4d4327ae`), and the PLY (31,602 points), the zip bundle and the replay were downloaded
through the same link. 74.1% within 3 mm, audit pass, 0 collisions. The same object and seed give
74.1% from a clean clone on Windows (31,602 points) and on Ubuntu in CI (31,607 points).

### In progress
- `b787_final`: the 787 on the frozen code.
- `vf_*`: the eight benchmark objects on the frozen code. `rz_*`: every design-comparison
  variant on the frozen code, including one and two crane scanners and odometry-only.
- Demo video pipeline (viewer capture mode plus ffmpeg).

### Open for Will
- Hardware is $1.06M against a sample-results mean near $575K. Two crane scanners measure the same
  as three on mid-size objects ($930K) but are untested on the 787; a paired 787 run with two is queued.
- Mission time on the 787 is 122.4 min. It passes the sample-results mean coverage at 100 mm
  (73.8%) before minute 20, and the write-up shows the whole curve.

## Sun 2026-12-13 17:30 (design comparison measured; safety-event crash fixed; site live)

Default fleet is now 4 rovers + crane with 3 scanners (7 of 20 sensors), tagged `v-baseline`. Catwalk fixed scanners and an odometry-only pose mode are merged, both off by default, for comparison runs only.

### Measured comparison (seed 1, one run each, coverage within 3 mm from `eval/`)

| Variant | Run prefix | box | vehicle | machine | Mission min (box / vehicle / machine) | Hardware |
|---|---|---|---|---|---|---|
| Final fleet | `rat_v1_` | 77.5% | 78.4% | 81.3% | 11.4 / 21.7 / 15.4 | $1.06M |
| Rovers only | `rat_v4_` | 77.5% | 57.3% | 74.4% | 8.7 / 8.1 / 9.0 | $573K |
| Crane cluster + 2 catwalk | `rat_v3_` | 58.0% | 69.6% | 70.8% | 15.1 / 18.8 / 15.3 | $773K |
| 6 catwalk scanners only | `rat_v7_` | 0.0% | 7.4% | 5.4% | 1.7 / 1.8 / 1.7 | $736K |

All twelve: audit pass, 0 collisions, RMS 0.46 to 0.98 mm (catwalk-only box has no points).

- Fixed scanners at 45 to 60 m cannot meet the 3 mm rule: almost every point fails the export accuracy cut. Same conclusion the earlier 8-head fixed network reached on the 787.
- The crane adds nothing on a small low object (box: same coverage, 2.7 min slower) and a lot on tall ones (vehicle +21 points).
- Open: the fleet prices at $1.06M against a competitive bar near $575K. Runs with 1 and 2 crane scanners (`rat_h1_*`, `rat_h2_*`) are in progress to price that trade.

### Bug found by the odometry-only run
`rat_v0_vehicle` drove two rovers into each other (dead reckoning only), and the bump crashed the controller: `Mission.call` passed the event's `kind` into `emit(kind, ...)` twice. Any safety event in any run would have done this. Fixed in 79539c9 with a regression test; the run is being repeated.

### 787
`b787_k` (honest timing, 7200 s budget) finished scanning at t = 122.4 min with 90.6% estimated; export, eval and audit still running. `b787_g` on the public site is the old optimistic-timing run and is replaced when `b787_k` lands.

### Hosting
https://hangar-scan-eight.vercel.app (static, results bundled); uploads go to this workstation through a tunnel. See `docs/HOSTING.md`.


## Sun 2026-12-13 05:30 (benchmark rerun in; 787 hang found and fixed; several scanners under the crane hook)

All numbers come from stored run artifacts under the runs directory (run name in brackets). Seed 1.
Coverage is the true value from `eval/`, RMS is over 0 to 100 mm.

### Benchmark after the planner fixes (`s2_*`, 6 rovers + crane; channel is `ch5`, the same object on the final code)

| Object | Stations | Mission min | Wall min | Cov 3 mm % | Of observable % | RMS mm | Collisions | Audit |
|---|---|---|---|---|---|---|---|---|
| channel | 28 | 12.9 | 8.1 | 75.6 | 91.0 | 0.60 | 0 | pass |
| duct | 40 | 14.6 | 15.0 | 90.9 | 92.0 | 0.60 | 0 | pass |
| large_frame | 40 | 22.3 | 40.6 | 93.5 | 99.7 | 0.55 | 0 | pass |
| machine_under_hook | 30 | 14.4 | 9.0 | 81.2 | 94.6 | 0.66 | 0 | pass |
| small_part_centre | 13 | 3.9 | 3.6 | 74.8 | 92.7 | 0.60 | 0 | pass |
| small_part_near_wall | 13 | 4.5 | 4.5 | 74.3 | 92.0 | 0.44 | 0 | pass |
| thin_plate | 19 | 4.8 | 5.7 | 91.0 | 92.7 | 0.58 | 0 | pass |
| vehicle | 33 | 20.8 | 13.8 | 78.3 | 78.6 | 0.80 | 0 | pass |

Against the first suite (table in the 04:00 entry): small parts 40 to 75 %, thin plate 65 to 91 %, duct 81 to 91 %,
channel 69 to 76 %. Every audit passes, no collisions, no output point beyond 100 mm from the object.

What is still missing, from the eval region tables and an eval-side look at the misses:

- **Faces on or just above the floor** (undersides below about 0.6 m: vehicle floor pan, machine base). No scanner in
  the fleet fits under them. The vehicle's 78 % is this: its `z<1m, facing down` region is 3 % covered and everything
  else is 96 to 100 %.
- **Sparse rows on slanted faces.** On the small part and the thin plate the uncovered samples sit a median 4 to 5 mm
  from the nearest output point, spread over the faces and not only at edges. A/B on the small part (`st_small_part_centre_*`):
  asking for the full step on faces seen at up to 70 degrees gives 92.3 to 93.0 % of observable for no extra mission
  time. Not adopted yet because it has not been timed on the 787.

### 787: the first full run hung at the very end, and why

`b787_f` (6 rovers + 1 crane scanner, code before the planner fixes, 50 min budget) finished scanning at 55.0 min
with 51 stations and 80.7 % estimated coverage. Its export then took 68 minutes of computing (845 M stored points
down to 198 M output points, 2.6 GB). The simulator gives up on a silent controller after 60 minutes, so it had
already exited when the controller sent `Finish`, and the controller waited for an answer that could not come.

Fixes (commit c04e080): the controller ends the mission before it starts fusing; the simulator waits 6 h; one capture
keeps the best point per 2.0 mm cell instead of 1.5 mm (less to store and fuse); output spacing 2.2 to 2.6 mm
(box A/B `box_r*`: 99.66 to 99.61 % of observable, 27 % fewer points); the working spool is deleted after export.
The hung run was released by hand and its evaluation is running; its true numbers are not in yet.

### Crane: one scanner was the limit on mission time

In `b787_f` the six rovers were done at 18 min and the single crane scanner then worked alone to the budget. A sweep
costs time per azimuth column, so the crane now carries up to four scanners on a spreader beam under the hook
(`--crane-heads`, `config/fleet.yaml`). Each one resects itself from the survey spheres, the station's work is split
into azimuth arcs of equal sweep time, and the simulator runs their captures side by side on one carrier clock.
Checked end to end on the under-hook machine with 4 rovers: 2 heads `muh_h2` 14.7 min, 3 heads `muh_h3` 13.1 min,
both 81 % (94.6 % of observable), audit pass, no collisions. That object is not crane-bound, so the real test is
`b787_g`: 4 rovers + 3 crane scanners (7 sensors, the same count and about the same cost as before), running now.

The simulator now also refuses a scan step finer than the product's finest setting.

### Next

1. `b787_f` true metrics when its evaluation ends; `b787_g` mission time and coverage; then set the fleet in
   `config/fleet.yaml`, update the BOM and tag `v-baseline`.
2. Export time at 787 size (68 min before the cuts above) and evaluation time.
3. A scanner that fits under low objects is the one coverage gap with a hardware cause.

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

## Sun 2026-12-13 05:50: first full 787 result with true metrics

Run `b787_f` (6 rovers, crane with one scanner, seed 1, commit e4956a4). All numbers from
`report.json`, `eval/metrics.json` and `audit/audit.json` of that run.

| Metric | Value |
|---|---|
| Simulated mission time | 55.0 min (51 stations) |
| Wall clock | 203.7 min (export 68 min, run shared the CPU with other jobs) |
| Coverage at 3 mm (true) | 76.5% |
| Coverage at 1 / 2 / 5 / 10 / 100 mm | 21.2 / 71.4 / 79.0 / 83.7 / 90.9% |
| RMS error, points within 100 mm | 0.59 mm (median 0.37, p95 1.20, p99 1.69) |
| Output points | 198,222,486 (2.58 GB PLY) |
| Points beyond 100 mm | 51,823 (0.026%) |
| Duplicates under 0.5 mm | 0.00% |
| Nearest-neighbour spacing | median 2.39 mm, IQR 0.29 mm |
| Collisions | 0 |
| Provenance audit | pass, all 198,222,486 rows recomputed from 745 signed packets |
| Controller's own estimate | 80.7% (labelled estimated; true value is 76.5%) |

Coverage at 3 mm by region: vertical fin 96.8%, horizontal tail 93.9%, left wing 84.1%, right wing
82.0%, lower fuselage 73.0%, nacelles 72.1%, upper fuselage 70.9%, landing gear 53.7%.

What it says:
- The rovers finished at 18.4 min. The single crane scanner then worked alone until 55.0 min.
  That is the reason for several scanners under the hook (run `b787_g`, in progress).
- Upper fuselage and nacelles are the largest remaining areas.
- The audit now streams packets file by file (commit 956c195) and the evaluator's tiled search
  is faster (10.5 min for this cloud).
- A forced-collision demo exists (`docs/agents/C1_collision_demo.md`): object, wall and
  rover-to-rover contacts are each detected, logged with time and parts, and drawn in the viewer.

## Sun 2026-12-13 08:45: three crane scanners, and a correction to scan timing

Run `b787_g` (4 rovers, crane with three scanners 3 m apart, seed 1, 5400 s budget). Numbers from
`report.json`, `eval/metrics.json` and `audit/audit.json` of that run.

| Metric | Value |
|---|---|
| Simulated mission time | 91.5 min (102 stations, stopped by the 90 min budget) |
| Wall clock | 179.4 min (export 40.7 min, evaluation 5.0 min, audit 7.1 min) |
| Coverage at 3 mm (true) | 91.3% |
| Coverage at 1 / 2 / 5 / 10 / 100 mm | 18.5 / 77.5 / 92.6 / 94.8 / 97.3% |
| RMS error, points within 100 mm | 0.54 mm (median 0.36, p95 1.05, p99 1.42) |
| Output points | 168,982,097 |
| Collisions | 0 |
| Provenance audit | pass, all rows, 1,681 signed packets |
| Controller's own estimate | 91.3% (labelled estimated) |

By region: vertical fin 99.1%, left wing 97.8%, horizontal tail 97.2%, right wing 96.9%, upper
fuselage 95.7%, nacelles 89.6%, lower fuselage 80.3%, landing gear 64.3%.

**These mission times are superseded.** While working out why three scanners were not three times
as fast as one, I found that the simulator undercharged scan time. It charged a window in
proportion to its azimuth width, calibrated on the datasheet full dome (100 s at 6 mm at 10 m).
A full dome is half a turn of the head, because each mirror turn measures the column ahead and the
column behind. A window on one side of the scanner therefore costs twice what was charged.
Replaying the capture log of `b787_g` through the corrected rule gives about 39 more minutes of
scanning for the crane and 11 to 18 more for each rover. Coverage and accuracy are not affected.

Changes (commit fb94515):
- Capture time is head rotation: columns of rotation over mirror turns per second, with the pulse
  rate as a cap at the finest steps. Within one setup, a window and the window opposite it at the
  same step share their rotation.
- The planner gives opposite directions the same step so they ride on one pass, and estimates
  sweep time the same way.
- The crane scanners hang 0.6 m apart, not 3 m. Close together they see the surface from almost
  the same place, so each can take a pair of opposite arcs and the stop takes about a third of the
  time. On a flat test surface three scanners 3 m apart gave 1.4 times the rate of one; the
  cluster gives 2.4 times.

`eval/curve.py` gives true coverage against mission time for a finished run, which is how the
default mission length will be chosen. Runs `b787_h`, `b787_i` and `b787_j` on this timing were
stopped before they finished (see the next entry); none of their numbers are used.

## Sun 2026-12-13 12:45: belly walk, a wall-time fix, clean-clone pass

**Under-object walk (540debd, 49ab340).** In `b787_g` 65% of the missed surface was below
z = 3.2 m and most of it faced down: the fuselage belly from x = -20 to 12 m was 54 to 100%
missed, because no rover ever stood under it. Rovers with the low mount now drive under any
raised part they fit beneath and look up, at stations at most 3.5 m apart. On a raised tube
(`tube_new`, 2 rovers, no crane) the down-facing surface came out 99.2% covered at 3 mm, with
0 collisions and the audit passing.

**Wall-time fix (f592703).** Run `b787_j` reached 52 simulated minutes in 3 hours of wall time
and was slowing down. A profile of the live controller showed all of it in the discovery
clustering, which re-clustered every station's foreground points after each look-around
(15 minutes per station by then). It now clusters connected cells of a 0.35 m grid and ignores
points inside the box it has already accepted. The same step takes about a second. Mission
time is not affected, only wall time. `b787_j` was stopped; `b787_k` is the same run on the fix.

**Clean clone.** A fresh clone with only `requirements.txt` installed ran
`./scan.sh box.stl` end to end: 77.5% at 3 mm (99.6% of the observable surface), RMS 0.55 mm,
audit pass, 7.4 min mission, 336 s wall.

**Checks.** 155 unit and compliance tests pass, ruff clean, import contracts 3 kept.

**Open.** Default mission length and fleet (waiting on `b787_k`), README results block,
`v-baseline` tag, Docker build test, demo video.
