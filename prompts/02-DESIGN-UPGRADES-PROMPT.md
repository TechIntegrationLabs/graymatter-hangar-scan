# Prompt for Claude Code — design upgrades (paste after reading docs/DESIGN_OPTIONS.md)

Read `docs/DESIGN_OPTIONS.md`. Two approved upgrades; implement them without destabilizing the baseline. Check `docs/STATUS.md` first and don't interrupt a checkpoint in progress.

1. **Catwalk scanners (do first — low risk):** add two fixed Leica RTC500 stations on the existing catwalks (≈z 6 m and ≈z 12 m, opposite corners). Derive mount points from the catwalk deck faces in `private/challenge-files/Hangar_model.stl` (offline, once; write the chosen poses into `config/platforms.yaml` as installed infrastructure with survey σ). They use the existing TLS sensor model, externally powered. Use them in Layer 1 discovery (scan in parallel with crane/rover home scans) and as the global reference cloud for ICP gating. Show them in the viewer with real product models and FOV. Acceptance: discovery time and ROI recall equal or better on the benchmark subset; compliance tests green.
2. **ATS800 instead of AT960 (behind the existing tracker go/no-go gate):** rename the tracker sensor to Leica Absolute Tracker ATS800 with two modes: `track_6dof` (reuse the AT960/T-Mac model) and `direct_scan` (reflectorless, ≤40 m, slow point rate; ROI-windowed for edges, gaps, gear bays and anchor patches). Specs marked `[EST]` with sources until the datasheet arrives from the ChatGPT lane. Keep it only if the paired A/B (20 seeds) shows ≥2 pts coverage@3 mm or ≥0.5 mm RMS gain, per the existing gate.
3. Update `config/sensors.yaml`, the BOM inputs and `docs/STATUS.md`; add options 5–10 from `DESIGN_OPTIONS.md` to the write-up's "next-phase upgrades" section.

Budget rules from the master prompt still apply (implement with Sonnet subagents; strongest model only for review).
