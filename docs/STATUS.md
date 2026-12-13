# Status

Deadline Mon 2026-12-14 about 14:54 MT (trust the portal timer).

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
