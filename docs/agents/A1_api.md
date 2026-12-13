# A1 job API

Run: `python -m uvicorn api.app:app --port 8000` (cwd = repo root).

Env: `HANGAR_RUNS_DIR` (./runs), `HANGAR_MAX_UPLOAD_MB` (200), `HANGAR_MAX_CONCURRENT` (1), `HANGAR_JOB_TIMEOUT_S` (21600),
`HANGAR_SIM_MODULE` / `HANGAR_CTRL_MODULE` (passed to runner.scan), `HANGAR_CORS_ORIGINS` (comma list, off by default),
`HANGAR_RATE_LIMIT_PER_HOUR` (6 POSTs per IP), `HANGAR_TRUST_PROXY=1` (use X-Forwarded-For for the rate limit key).

Endpoints: `POST /api/jobs` (multipart file, seed, email), `GET /api/jobs`, `GET/DELETE /api/jobs/{id}`,
`GET /api/jobs/{id}/files/{object.ply|preview.ply|report.json|replay.json|metrics.json|audit.json|collisions.json|runner.log}`,
`GET /api/jobs/{id}/bundle.zip`, `GET /api/health`, read-only `/runs/{id}/{replay.json|report.json|controller/object_preview.ply}`,
`/assets/*` (web/dist/assets, then repo assets/), SPA fallback (web/dist, else api/static/index.html). Stable job URL: `/?job=<id>`.

Layout: `<runs>/jobs.sqlite` (WAL); `<runs>/<id>/input/object.stl` (never served), runner output in `<runs>/<id>/`.
Job states: queued, running, done (runner rc 0 and report.json), failed (nonzero rc, timeout, error; report still served if written),
cancelled. Restart policy: jobs left `running` are re-queued with partial outputs wiped; a second interruption marks them `failed`.
Email: stored in the job row only. `api.jobs.FINISH_HOOKS` is an empty list of callables invoked when a job finishes done/failed;
a deployer can append a notifier. Nothing is sent by default.
Validation (api/validate.py): bbox must lie in x[-40,40] y[-36,36] z[-0.05,24] m, 4..5M triangles, finite, nonzero area.
Progress: tails controller/controller.log (or console.log) and parses `[nbv] round N[/M]` loosely.
