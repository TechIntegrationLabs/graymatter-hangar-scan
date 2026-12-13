# MASTER BUILD PROMPT — paste into Claude Code (repo root: C:/Users/Disruptors/Repos/graymatter-hangar-scan)

You are the lead engineer and integrator for my GrayMatter Robotics Hangar Scan Challenge submission (Forward Deployed Engineer hiring challenge). My 48-hour window ends **Mon 2026-12-14 ≈ 14:54 Mountain** — check the banner on https://gmr-hack-26.vercel.app if unsure. Ship a working, compliant system early, then improve it. A late or disqualified submission is worth zero.

## 0. Read first (in this order, skim — don't load everything)
1. `CLAUDE.md` (hard rules, environment, frame).
2. `private/RULES_OFFICIAL.md` (authoritative rules, FAQ, scoring, sample-submission facts, measured hangar facts).
3. `private/research/STRATEGY_REPORT.md` sections A, E, F, I, J, K, L, O, P, Q (grep the headings; read only those).
4. Glance at `_import/chatgpt_package/03_Prototype/` (an earlier ChatGPT prototype: fixed FARO network; useful ideas for target resection, plane refinement, provenance; do not merge wholesale).

Then enter plan mode, produce a concrete plan that follows section 3 below, and show it to me before writing code.

## 1. What wins (from the official site)
- Score: coverage 30% (a GT surface point is covered only if an output point is within **3 mm**; points 3–100 mm count in RMS; >100 mm ignored), creative hardware/sensor use 25%, time to full scan 20% (simulated mission time from real speeds; judged vs other entries and vs cost), output quality 10% (RMS), presentation 15%. Cost-effectiveness also judged.
- Competitive bar (Results page, 8 judged entries): mean ≈48 min scan, 73.8% coverage at 100 mm, 8.2 mm RMS, ~$575K hardware. GMR's own sample got 0.13% at 3 mm because pose error was ~20 mm. **The whole game is keeping every point's global error ≲1.5 mm while sampling ≲3–4 mm spacing.**
- Required at hour 48: BOM PDF (make/model/price/source per item, premium-item justification in a Notes column, system write-up appended), `config/sensors.yaml` (FOV, range, resolution, noise, datasheet URL per sensor), GitHub repo that runs the full sim locally and produces a stitched PLY, and a shareable link where judges upload an STL and download the PLY (background mode with report, or live mode with fast-forward), live 120 h. Simulation must show real product models with joint motion, paths (planned + executed), sensor FOVs while capturing, fiducials, and every collision (shown + logged). Optional demo video.

## 2. Architecture (decided — implement in stages)
"Track the sensor, not the robot": carriers only move instruments; every point comes from an instrument that localizes itself against surveyed references.
- **Layer 0 – reference network:** passive survey targets (TLS sphere/checkerboard targets, tracker SMR nests) on walls, catwalks, columns, floor; modelled with realistic survey σ. Don't count as sensors; must be in BOM and shown in viewer.
- **Layer 1 – discover:** TLS scans compared against ray-cast ranges on the known hangar STL; foreground returns → DBSCAN → persistent cluster → ROI. Crane search lanes if nothing found. Must find a small part anywhere on 5,760 m² and a 787.
- **Layer 2 – sweep (carries coverage + time):** stop-and-scan TLS. Crane-hung inverted Leica RTC700 (upper surfaces/fin from 5–12 m) using the hangar's existing overhead crane; two Leica RTC500 on AgileX Ranger Mini rovers (lower surfaces/nacelles from 2–7 m). Each TLS station resects its own pose from Layer 0 targets, then ICP-refines against the accumulated reference cloud with degeneracy gating. Windowed area scans of the ROI; NBV with ray-cast information gain weighted by range/incidence, lazy-greedy set cover + travel time, OR-Tools routing; stop when estimated gain per mission-minute stays flat.
- **Layer 3 – detail (stretch):** MiR600 + Ewellix lift + UR20 + Zivid 2+ MR130 for gear bays, wells, nacelle inlets, gaps; pose via ICP to TLS cloud; optional Leica AT960 + T-Mac 6DoF only if a paired A/B shows ≥2 pts coverage or ≥0.5 mm RMS gain.
- Sensors: 3–6 under FAQ counting. Use real specs from `private/research/notes/hardware_sensors_metrology.md` and `hardware_platforms.md`; label estimates.
- Simulator: custom headless Python service (Open3D RaycastingScene on full-res meshes; python-fcl/trimesh on decimated collision meshes; analytic noise applied after exact hits — range σ vs distance and incidence, per-station systematic offsets, angular error, beam sub-rays/edge mixing, dropout at grazing angles; discrete-event mission clock with Ruckig motion timing, settle, capture time, batteries/charging). Seed carrier priors with GMR's published sample noise (platform σ 15 mm xy, 2 mm z, 0.2° yaw; crane head σ 5 mm xy, 3 mm z, 0.2° roll/pitch, 1.0° heading, 2 mm sway).
- Process boundary: `sim` (only one that loads the object STL; signs measurement packets) ↔ `controller` (separate process, imports only `contracts`/`common`) via ZeroMQ+msgpack or gRPC; `recorder` (append-only log); `eval` + `audit` run only after the controller exits. Docker Compose mirrors this (controller container has no object mount, read-only FS, internal network). Locally, the same split runs as separate processes.
- Output: binary PLY float32 xyz (+ uchar sensor id), world frame, measured points only, quality-filtered (drop predicted error >~2.5 mm and edge/mixed returns), dedupe at ~1–1.5 mm keeping the best-quality point (not centroids), chunked for 10^8 points; also write a decimated preview.

## 3. Stages, gates and timeline (Mountain Time)
- **Sat night → Sun 09:00 — CP1 walking skeleton:** repo skeleton + `contracts/` v1 frozen; import-linter + compliance tests (controller can't open object STL; no GT fields; output provenance; GT-perturbation invariance; canary); sim core with one RTC500 on one rover; discovery; target resection; PLY; `eval` (area-weighted ≥1M GT samples, exact point-to-mesh distance, coverage@1/2/3/5/10/100 mm, RMS 3–100 mm, percentiles); 787 in hangar runs end to end via `scan.ps1`/`scan.sh <stl>`.
- **Sun 14:00 — CP2 fallback "F-min" (must ship regardless):** autonomous NBV stop-and-scan with one rover TLS, collisions detected/logged, mission clock + batteries, FastAPI upload→background job→PLY + report download, web replay viewer v0 (R3F + urdf-loader: real models, paths, FOV frusta, fiducials, collision markers, fast-forward). Tag `v-baseline`. If CP2 slips past 16:00, stop adding layers and polish F-min.
- **Sun 14:00–21:00 — add layers behind A/B gates (20 paired seeds each):** crane RTC700 (go/no-go 16:30); second rover + allocation; detail cell + ICP (go/no-go 18:30); tracker (go/no-go 20:00). Merge only if coverage-per-mission-minute improves. **21:00 algorithm freeze**, tag `v-full`.
- **Sun night:** release benchmark (small part, plate, concave, hollow, vehicle-like, machinery, near-wall, under-crane, odd orientations, 787) — procedurally generated or permissively licensed objects only; never tune only on the 787.
- **Mon 04:00–12:30:** hosting (Dockerfile; propose Hugging Face Docker Space CPU or Hetzner — ask me before any paid plan), BOM PDF + write-up (reportlab), sensors.yaml with datasheet links, README with one-command local run, demo video (Remotion or Playwright frame capture of the replay). Clean-clone test.
- **Mon 12:30–14:00:** I submit. Buffer until 14:54.

## 4. How to run the team (budget matters — I have one Claude Max plan and one ChatGPT plan)
- Use the strongest model only for planning, contracts, the localization/registration math, the error-budget checks and code review. Delegate implementation to Sonnet subagents with tight, file-scoped tasks and acceptance tests. Max 3 parallel agents; use git worktrees per agent; integrator merges.
- Suggested agent split (adapt from report Section Q): A1 sim core+clock+collision+crane; A2 sensor models + sensors.yaml; A3 product models/assets + platforms.yaml; A4 controller discovery+localization+registration; A5 NBV/motion/allocation; A6 fusion/export+eval+audit; A7 api+web viewer; A8 infra/docker/hosting; A9 BOM/write-up/docs (can be ChatGPT, see below).
- Hooks: add a Stop hook running `.venv/Scripts/python.exe -m pytest -q tests/unit tests/compliance`; add PreToolUse deny rules so controller agents can't edit `sim/**`, `eval/**` or read `private/challenge-files/**`.
- Never paste large outputs into context; summarize logs; use `--out runs/<id>` per run.
- Every 3–4 hours: run the benchmark subset, write `docs/STATUS.md` (what works, metrics with run IDs, next steps, risks) and commit.

## 5. ChatGPT's lane (so we don't duplicate)
ChatGPT (work mode) owns, in `docs/bom/` and `config/` drafts that you review and integrate: hardware pricing with sources (new + secondhand), datasheet verification for every sensor/platform spec, product CAD/STEP/URDF sourcing links, BOM PDF content and Notes justifications, system write-up draft, Ask-Questions drafts for the organizers. ChatGPT does not write simulator/controller code. You own the codebase and integrate its outputs.

## 6. Questions I may post to the organizers (draft them; I decide)
1. Is the coverage score computed at 3 mm (Brief) or 100 mm (Results page)? 2. May the autonomy command the existing overhead crane, and what bridge/trolley/hoist speeds should we assume? 3. Does a mobile base with built-in safety scanners count as one perception sensor?
Until answered: optimize for 3 mm, assume crane allowed with a named commercial crane-automation retrofit in the BOM, count each base with built-in perception as 1 sensor.

## 7. Definition of done for this session
`./scan.ps1 private/challenge-files/b787_10.stl --out runs/<id>` (and the Docker equivalent) runs autonomously, produces `object.ply`, `report.json` (mission time, wall time, collisions, estimated coverage, sensors used) and a replay the web viewer plays; `eval` reports true coverage@3 mm and RMS from a separate process; all compliance tests green; `docs/STATUS.md` updated. Then continue down the stages.

Start now: read section 0 files, then give me the plan.
