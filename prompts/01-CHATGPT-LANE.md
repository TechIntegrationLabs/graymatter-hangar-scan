# Prompt for ChatGPT (work mode) — documentation, pricing and verification lane (no code)

You are supporting my GrayMatter Hangar Scan Challenge submission (deadline Mon 2026-12-14 ≈ 14:54 MT). Claude Code owns the entire codebase; you own hardware evidence and the BOM/write-up content. Do not write simulator or controller code.

Architecture (decided): passive survey-target network; inverted Leica RTC700 laser scanner hung from the hangar's existing overhead crane (needs a named commercial crane-automation/hoist-positioning retrofit); two Leica RTC500 scanners on AgileX Ranger Mini rovers; stretch detail cell = MiR600 + Ewellix lift + Universal Robots UR20 + Zivid 2+ MR130; optional Leica AT960-LR + T-Mac. Fallback = one rover + RTC500 + targets.

Deliver, as markdown/CSV files I can drop into `docs/bom/`:
1. `prices.csv`: every item (scanners, rovers, MiR600, lift, UR20, Zivid, AT960/T-Mac, survey targets/SMR nests/scale bar, crane automation retrofit, mounts, chargers, compute) with new price and secondhand price where possible, each with source URL and date checked, and price basis (list / reseller / used listing / estimate). Never invent prices; label estimates and show reasoning.
2. `specs.csv`: per sensor FOV, range, resolution/point spacing, accuracy and noise (with how the spec is stated: 1σ/MPE, distance), scan/capture time, weight, power, battery life and charge time, datasheet URL. Per platform: dimensions, payload, speed, acceleration, reach/joint limits, battery life and charge time, URL. Flag realistic (not best-case) tolerances.
3. `models.md`: where to get real product models (URDF/MJCF/USD/STEP/glTF) for each item, with license notes.
4. `bom_notes.md`: Notes-column justification for each premium item (cost vs measurable benefit), plus a lean variant without the tracker.
5. `writeup_draft.md`: short system write-up (architecture, scan strategy, position estimation, registration/merge) with placeholders for metrics that must come from Claude Code's stored runs.
6. `organizer_questions.md`: concise questions (3 mm vs 100 mm scoring; crane use and speeds; sensor counting for bases with built-in safety scanners).
Keep the official challenge files private; don't upload them to third-party services.
