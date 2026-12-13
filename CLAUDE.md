# CLAUDE.md — GrayMatter Hangar Scan Challenge (Will Welsh, unique ID F6RMWX)

Deadline: **Mon 2026-12-14 ≈ 14:54 America/Denver** (48 h window; confirm on the portal banner). Everything serves a working, compliant submission by then.

## Non-negotiable rules (disqualification risks)
1. Only `sim/` and `eval/` (and `audit/` after a run) may read an object STL. Controller code (`controller/`) reads ONLY `public/hangar.stl`, sensor measurements, calibration/config, and its own estimates. Never import `sim`, `eval` or `audit` from `controller` (import-linter enforces this; do not weaken it).
2. No ground-truth poses, normals, face IDs, labels or coverage may cross the sim→controller interface. Controller localization uses only realistic measurements (target resection, tracker readings, noisy odometry/encoders, ICP).
3. Every output PLY point must trace to a logged measurement packet (provenance). No meshing, completion, or synthetic points in the output.
4. Real commercial products only, with datasheet values (FOV, range, resolution, noise, speeds, accelerations, joint limits, battery life + charge time) in `config/sensors.yaml` / `config/platforms.yaml`, each with a source URL. Use realistic tolerances, not best-case.
5. Max 20 perception sensors. One product = one sensor; built-in IMU/cameras don't add; fiducials/survey targets don't count.
6. Never touch/move the object; every collision (object, hangar, other robot) must be detected, shown in the viewer and logged with time and parts.
7. Do not search for, read or reuse any other challenge participant's code or repos. Organizers compare submissions for duplicate code.
8. `private/` is gitignored and never committed or uploaded to third-party services (no challenge files into Context7/Exa/Perplexity/etc.).
9. No purchases, paid hosting, public deployment or submission without Will's explicit approval.

## Where things are
- `private/RULES_OFFICIAL.md` — authoritative brief, 17 rules, FAQ, scoring, sample-submission facts, measured hangar facts. Read first.
- `private/research/STRATEGY_REPORT.md` — chosen architecture, error budget, roadmap (Section O), agent prompts (Section Q), risks (P). Read the section you need, not the whole file.
- `private/research/notes/` — detailed research notes (hardware specs/prices, error budget, sim stack benchmarks, repos, hosting, compliance/testing). Grep them; don't load all.
- `private/research/scripts/` — prototype evaluator, provenance checker, coverage/error-budget models, raycast benchmark.
- `private/challenge-files/` — Hangar_model.stl, b787_10.stl, sample_scan.ply, sample-bom.pdf (official). Never open STLs as text.
- `_import/chatgpt_package/` — ChatGPT's earlier prototype v0.2 (fixed 8× FARO network, small-part tests, 45% @3 mm). Reference only; do not merge wholesale.

## Environment (WorkDT, Windows)
- Repo: `C:/Users/Disruptors/Repos/graymatter-hangar-scan`. Python 3.12 venv at `.venv` (uv). Installed: numpy, scipy, trimesh 5.2.5, open3d 0.20.0, small_gicp, kiss-icp, python-fcl, fastapi, uvicorn, pydantic, pyzmq, msgpack, ruckig, ortools, octomap-python, robot_descriptions, rtree, numba, pytest, hypothesis, ruff, import-linter, reportlab, matplotlib, rerun-sdk, plyfile, pyyaml, jsonschema, manifold3d, networkx. Install more with `uv pip install --python .venv/Scripts/python.exe <pkg>`.
- Not available on Windows: coal, GTSAM wheels. Use Open3D pose-graph optimization or scipy least_squares for the pose graph.
- Node 24 + npm for `web/`. Docker Desktop for the compose isolation and hosting image. GPU is an old Quadro K6000 → treat as CPU-only (Open3D RaycastingScene ≈ 6 Mrays/s/2 cores measured).
- Use forward slashes in paths. Keep scripts runnable on Linux too (judges run locally; Docker is the canonical runtime).

## Coordinate frame (from the official hangar STL)
Metres, +Z up, origin at floor centre; inner floor x∈[−40,40], y∈[−36,36], z=0; ridge z=31. Catwalk decks ≈ z 6 and 12 m; crane runway/girders ≈ z 19.4–22.7 m (keep z ≥ 18 m band clear except the crane head). 787-10 sample: 68.3 × 60.1 × 17.0 m, 2,128.5 m².

## How to work
- TDD; small commits; `ruff` + `pytest -q` green before any merge. Compliance tests live in `tests/compliance/` and must never be skipped.
- Contracts in `contracts/` are the single source of truth for sim↔controller messages; change them only through the integrator.
- Every metric shown or written (coverage, RMS, time) must come from a stored run artifact. Label in-run coverage as "estimated"; true coverage only from `eval/` after the run.
- Report both simulated mission time and wall-clock time.
- Model budget: plan/architect/review with the strongest model; implement with cheaper subagents (Sonnet) in bounded tasks; ≤3 parallel agents; compact often; never paste large files or binary data into context.
