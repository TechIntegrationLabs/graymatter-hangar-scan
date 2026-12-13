# Design options — creative sensor/carrier combinations (2026-12-13)

Ranked by creativity × scan efficiency × buildability in the remaining window. Status: **1 = baseline (building)**, **2–3 = approved upgrades**, 4 = fallback, 5–10 = write-up "next phase" only.

| # | Setup | Why it's efficient / creative | Catch | Decision |
|---|---|---|---|---|
| 1 | Existing overhead crane carries an inverted Leica RTC700 (upper surfaces); 2× Leica RTC500 on AgileX Ranger Mini rovers (undersides); passive survey-target network | Free overhead reach (GMR praised crane reuse); every scan self-resects from targets; 3–6 sensors | Crane speeds/sway unverified | **Baseline** |
| 2 | Replace AT960 with **Leica Absolute Tracker ATS800**: tracks T-Mac on the arm's Zivid (6DoF) *and* direct-scans surfaces to 40 m | One sensor slot, two jobs (localizer + scanner); battery powered, made for AMR integration | Datasheet behind registration; treat accuracy as [EST] until sourced | **Approved upgrade** |
| 3 | 2× fixed RTC500 on the existing catwalks (z≈6 m and z≈12 m, opposite corners) — reduced form of motorized catwalk-rail shuttles | Parallel discovery + global reference cloud from oblique views; zero navigation risk; reuses existing structure | Too far (20–30 m) to be the 3 mm layer; reference/discovery only | **Approved upgrade** |
| 4 | Leapfrog swarm: 3–4 rovers with RTC500 on telescoping masts, alternate scan/move, target resection | Cheapest; strong on small parts; it is the fallback scaled | No wing tops without the crane | Fallback |
| 5 | Nikon APDIS laser radar (MPE 20 µm + 5 µm/m, 0.5–30/50 m, no targets) on crane head or catwalk | Absolute world-frame points → anchor patches that pin TLS clouds, gap fill | ~16k pts/s → whole 787 at 3 mm ≈ 4 h; anchors only | Write-up |
| 6 | Spidercam-class 4-winch cable robot carrying a TLS | Whole-floor aerial coverage, fast moves | Cable/fin interference; crane does it for free | Write-up |
| 7 | Fixed ceiling/catwalk TLS grid (6–8 units) + one mobile gap-filler | Fastest mission time (bulk in minutes) | Range-limited 3 mm coverage | Write-up (partly realised by #3) |
| 8 | Planned-contact vacuum crawler on the fuselage with a close-range camera (FAQ permits planned contact) | Most creative; close range everywhere on top | No confirmed commercial product; hard to simulate | Write-up |
| 9 | Spot + Leica BLK ARC (certified integration) for discovery; Spot Arm into gear bays | Legs step over clutter; arm reaches wells | Mobile-mapping accuracy ≫ 3 mm; leg animation required | Write-up |
| 10 | Drone carrying a tracker reflector + close-range camera | Fast tail/fin access | Downwash, flight time, line-of-sight loss | Write-up |

## Upgrade specs for implementation
- **ATS800 (#2):** one sensor; modes `track_6dof(T-Mac)` (reuse AT960 tracking model) and `direct_scan(roi, spacing)` (narrow-beam reflectorless scanning ≤40 m; slow point rate — use for edges, gaps, gear bays and anchor patches, not bulk). Self-resects from surveyed SMR nests. Mark all numeric specs `[EST]` with source until the datasheet is obtained (ChatGPT lane). Battery model required.
- **Catwalk TLS (#3):** two fixed RTC500 stations, e.g. NE corner on the z≈6 m catwalk and SW corner on the z≈12 m catwalk (pick exact mount points from the hangar STL catwalk decks, clear of guardrails). Fixed external power (no battery). Role: Layer 1 discovery in parallel with crane/rover home scans, then a global reference cloud for ICP gating. Count: +2 sensors.
- Sensor total after upgrades (FAQ counting): crane RTC700 1 + rover RTC500 ×2 + catwalk RTC500 ×2 + ATS800 1 + Zivid 1 (+ rovers/MiR if counted) → 7–10 ≤ 20.
