# Q1: scan quality option

- API: optional form field `quality` (`full` default, `fast`); anything else is a 422. Stored in a new `jobs.quality`
  column (added with a guarded ALTER TABLE for older databases, default `full`), returned as `quality` in job JSON,
  and passed to the runner as `--quality <value>`.
- Upload page: `api/static/index.html` (the form lives here, not in the React viewer) gets a two-option control.
- Viewer: `web/src/Panel.tsx` shows a Quality row from `report.quality_profile` (nothing if absent) and an amber note
  for fast runs. Per-unit time reads `report.unit_time_s` first, then `coverage_estimated.values.unit_time_s`.
- Note: when `web/dist` exists the API serves the viewer at `/`, so the static upload page is only reached when
  there is no built viewer. Screenshots: `web/scripts/shot-upload.mjs` (loads the static page directly).
