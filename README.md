# Hangar Scan: self-localizing laser scanners on rovers and the hangar crane

Entry for the GrayMatter Robotics Hangar Scan Challenge. Candidate: Will Welsh. Unique ID: F6RMWX.

An unknown object is placed somewhere in the hangar. A fleet of small rovers, each carrying a
terrestrial laser scanner, plus a cluster of scanners hung under the hangar's existing
overhead crane, finds the object, scans it from as many stations as it needs, and writes one
stitched point cloud.

The idea in one line: **track the sensor, not the robot.** Passive survey spheres on the walls are
measured once. At every stop the scanner measures those spheres itself and solves its own pose, so
wheel odometry and crane encoders never position a single output point.

<!-- RESULTS:BEGIN -->
**Measured results.** One run per object, seed 1, default settings, no per-object tuning. Every number is read from the run's stored `report.json`; coverage and error come from the evaluator, which runs only after the controller has exited.

| Object | Coverage within 3 mm | Of observable surface | Within 100 mm | RMS error | Mission time (simulated) | Wall clock | Output points | Collisions | Audit |
|---|---|---|---|---|---|---|---|---|---|
| Boeing 787-10 sample | 94.8% | 94.8% | 99.5% | 0.55 mm | 122.4 min | 369.5 min | 176,522,777 | 0 | pass |
| Vehicle | 78.4% | 78.7% | 82.9% | 0.66 mm | 21.7 min | 19.1 min | 3,659,551 | 0 | pass |
| Machine under the crane hook | 81.3% | 94.7% | 86.6% | 0.56 mm | 15.4 min | 10.7 min | 1,986,559 | 0 | pass |
| Large frame | 93.4% | 99.6% | 100.0% | 0.55 mm | 21.4 min | 44.5 min | 6,592,548 | 0 | pass |
| Channel | 78.8% | 95.0% | 97.9% | 0.61 mm | 14.6 min | 9.0 min | 1,322,051 | 0 | pass |
| Duct | 87.8% | 88.9% | 100.0% | 0.50 mm | 14.9 min | 16.7 min | 2,878,292 | 0 | pass |
| Thin plate | 94.0% | 95.8% | 100.0% | 0.61 mm | 4.9 min | 4.8 min | 448,980 | 0 | pass |
| Small part, centre | 74.1% | 91.7% | 100.0% | 0.73 mm | 4.0 min | 3.7 min | 31,602 | 0 | pass |
| Small part, near wall | 72.1% | 89.3% | 100.0% | 0.47 mm | 4.5 min | 6.8 min | 28,599 | 0 | pass |

Fleet in every row: 7 perception sensors (limit 20). "Of observable surface" leaves out what no sensor could see, such as the face an object rests on. Wall clock is this development machine (four cores from 2014).
Runs: `b787_final`, `vf_vehicle`, `vf_machine_under_hook`, `vf_large_frame`, `vf_channel`, `vf_duct`, `vf_thin_plate`, `vf_small_part_centre`, `vf_small_part_near_wall`. Code: the scan pipeline of every run is identical to tag `v-full`.
<!-- RESULTS:END -->

## Run it

One command. It starts the simulator and the controller as separate processes, then the
evaluator and the provenance audit after the controller has exited.

```bash
# Linux / macOS / Git Bash (Python 3.12)
python -m venv .venv && . .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
# A Linux machine with no desktop also needs the libraries Open3D loads:
#   xargs -a infra/apt-packages.txt sudo apt-get install -y
./scan.sh path/to/object.stl --out demo --seed 1
```

```powershell
# Windows PowerShell
./scan.ps1 path\to\object.stl --out demo --seed 1
```

```bash
# Docker (canonical runtime)
docker build -f infra/Dockerfile -t hangar-scan .
docker run --rm -v "$PWD/objects:/objects:ro" -v "$PWD/runs:/runs" hangar-scan /objects/part.stl --out demo
```

What a run needs. Objects up to a vehicle or a machine finish in 4 to 45 minutes of wall clock on four old cores and fit in 8 GB of RAM. An aircraft-size object at full 3 mm density is a 177 million point cloud: allow 16 GB of RAM (measured peaks on the 787: evaluator 12.2 GB, audit 7.4 GB, controller 4.6 GB, simulator 1.6 GB), 60 GB of free disk, and several hours on a small machine (6 h 10 min here with other jobs sharing the CPU). `--quality fast` gives a coarser preview in a fraction of that time.

Outputs land in `runs/demo/` (or `$HANGAR_RUNS_DIR/demo/`):

| File | What it is |
|---|---|
| `controller/object.ply` | The stitched point cloud (binary PLY, metres, hangar frame) |
| `report.json` | Mission time (simulated), wall-clock time, sensors used, collisions, estimated and true coverage, audit result |
| `eval/metrics.json` | Coverage at 1, 2, 3, 5, 10 and 100 mm, RMS, percentiles, duplicates, density, per-region table |
| `audit/audit.json` | Provenance audit: every PLY row recomputed from a signed measurement packet |
| `replay.json` | Timeline for the viewer |
| `sim/collisions.jsonl` | Every collision with time, unit, parts and position |

Fleet size is set in `config/fleet.yaml`, or per run with `--rovers N --crane 0|1 --crane-heads N`
(scanners under the crane hook). `--quality fast` gives a coarse preview in a fraction of the time;
the default `full` is the 3 mm scan.

To see collision detection at work (normal runs have none), there is a deliberately unsafe
stand-in controller that drives one rover into the object, one into a wall and one into another
rover: see `docs/agents/C1_collision_demo.md`.

### Viewer and upload service

```bash
cd web && npm ci && npm run build && cd ..
python -m uvicorn api.app:app --port 8000
```

Open `http://localhost:8000`. Upload an STL, the job runs in the background, and the page offers
the replay (robots, scanner heads, paths, scan wedges, survey spheres, collisions, fast-forward
from 25x to 500x), the report and the PLY download.

### Hosted demo

https://hangar-scan-eight.vercel.app shows finished runs (the 787-10 and the benchmark objects)
with the replay, the evaluation, the audit result and downloads, and takes STL uploads. The page
itself is static. Uploads are scanned by the same code on one four-core workstation, one job at a
time, so a small part takes a few minutes and an aircraft takes hours. `docs/HOSTING.md` has the
details and the limits.

### Why this fleet

Ten ways to carry and locate the scanners were considered and the ones the simulator can run
were measured against each other: rovers only, crane and catwalk scanners without rovers, fixed
scanners only, one to three scanners under the hook, and the same fleet positioned by odometry
alone. The Design tab of the viewer and `docs/rationale/README.md` show each option with a
diagram, its measured result or its estimate, and the reason it was or was not chosen.

## How it works

1. **Discovery.** Each unit takes a coarse scan and compares it with what the empty hangar should
   look like from that pose. Returns that stand in front of the known hangar, and persist across
   views, mark the object. Nothing about the object is given to the controller.
2. **Localization.** At every station the scanner measures the centres of surveyed spheres and
   solves its pose (weighted closed form, then Gauss-Newton on SE(3) with outlier rejection and a
   covariance). The same solve estimates the scanner's range constant for that setup and removes it.
3. **Planning.** The controller keeps a surface model made only of its own points: 15 cm patches,
   each with a bitmap of 2.5 mm cells. Candidate stations are scored by how many missing cells they
   would fill per second, including travel. Rovers first circle the object's footprint so that no
   side goes unseen. The rovers with the low mount then drive under any raised part they fit
   beneath and look up, since a belly is barely visible from beside it. After that every unit
   keeps planning until no view is worth its time. Rovers and the
   crane share one mission clock.
4. **Capture.** Stop, settle, scan. One azimuth sweep per station, with the angular step and the
   elevation window chosen per direction, so each surface is sampled once at the pitch it needs.
   Scan time is head rotation. The mirror measures the direction ahead of the head and the one
   behind it in the same turn, so a full circle costs half a turn and a window on one side costs
   its whole width. The planner gives opposite directions the same step so they share one pass,
   and the scanners under the crane hook each take a pair of opposite arcs at the same time.
5. **Merge.** No cloud-to-cloud registration is needed, because every station is already in the
   surveyed hangar frame. Points are filtered by predicted error, incidence and distance to the
   building, then thinned best-first to an even 2.6 mm spacing. Clusters that run along the
   building (returns around catwalk rails and wall fittings) are dropped. No meshing, no
   averaging, no synthetic points.
6. **Evaluation and audit.** After the controller exits, the evaluator compares the PLY with the
   object file, and the audit recomputes every output row from the simulator's signed packets and
   the controller's logged poses.

More detail: `docs/writeup.md` (also appended to the BOM PDF) and `docs/INTERFACES.md`.

## Hardware

| Role | Product | Count |
|---|---|---|
| Scanner on each rover | Leica RTC500 terrestrial laser scanner, at 1.60 m on every other rover and at 0.65 m on the rest (to see undersides and pass under low bellies) | one per rover |
| Rover | AgileX Ranger Mini 3.0 (four-wheel independent steering) | see `config/fleet.yaml` |
| Overhead scanners | Leica RTC700, hung inverted side by side (0.6 m apart) on a frame below the crane hook | see `config/fleet.yaml` |
| Carrier for it | The hangar's existing overhead crane, with an automation retrofit | existing |
| Reference | 199 passive survey spheres on wall standoffs, surveyed once | not sensors |

Datasheet values, tolerances and source links are in `config/sensors.yaml` and
`config/platforms.yaml`. Prices, sources and the cost justification for each premium item are in
the BOM: `python -m bom.build_bom --out dist/BOM_F6RMWX.pdf`.

## What keeps it honest

- **Process boundary.** The simulator and the controller are separate processes that exchange
  typed messages (`contracts/`). The controller's environment never contains the object path.
- **Import boundary.** `controller/` cannot import `sim/`, `eval/` or `audit/`. `lint-imports`
  enforces it, and so does a test.
- **No ground truth on the wire.** The message codec refuses field names that could carry poses,
  normals, face ids or coverage. A test moves the object inside the simulator and checks that the
  controller's station poses do not move with it.
- **Provenance.** Every measurement packet is signed (HMAC) and hash-chained by the simulator.
  The audit fails a run if any output point does not match a signed packet under the logged pose
  and logged range constant.
- **Realistic sensors.** Random noise is the datasheet value times 1.5. Each setup has its own
  range offset (1.2 mm + 10 ppm), mixed pixels at edges, dropout at grazing angles, settle time,
  scan time from the mirror rate, and battery drain.
- **Collisions.** Rover body, mast, scanner and crane head are checked against the hangar, the
  object and each other. Every contact is logged and drawn in the viewer.

Run the checks:

```bash
pip install -r requirements-dev.txt
ruff check . && lint-imports && pytest -q -m "not slow"
```

The same checks run on Ubuntu in GitHub Actions on every push (`.github/workflows/linux.yml`),
together with one full scan from a clean checkout through `./scan.sh` and a build of the Docker
image that then scans an object in the container and starts the upload service.

## Layout

```
contracts/   message types, codec, signing (the only thing sim and controller share)
common/      SE(3) maths, PLY I/O, hangar map (reads public/hangar.stl only)
sim/         ground-truth side: world, scanners, rovers, crane, collisions, clock
controller/  discovery, localization, planning, fusion, export (never sees the object file)
eval/        coverage and accuracy against the object file, after the run
audit/       provenance audit, after the run
runner/      one-command orchestration
api/  web/   upload service and 3D replay viewer
bom/         BOM line items and PDF builder
benchmarks/  procedural test objects and suite runner
config/      sensors, platforms, fleet, mission, survey targets
tests/       unit, property and compliance tests
```

## Limits

- The underside of an object resting on the floor cannot be seen. The report gives coverage over
  the observable surface next to total coverage.
- No scanner in the fleet fits under a surface lower than about 0.6 m (a vehicle floor pan, the
  base of a machine), so such undersides are missed even where a sight line exists.
- Crane speeds and sway behaviour are assumptions, labelled as such in `config/platforms.yaml`.
- The Leica scanner model in the viewer is built from datasheet dimensions (no public CAD).
- Times in reports are simulated mission time. Wall-clock time is reported separately.

## Use of AI tools

See `AI_USE.md`. Third-party code and assets: `THIRD_PARTY_NOTICES.md`.
