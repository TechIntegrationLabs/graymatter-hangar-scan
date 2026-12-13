# V3: multi-head crane in the replay viewer

Heads are drawn per entry in `unit.sensors`, spaced 3.0 m along the carrier's local Y (`CRANE_HEAD_SPACING` in `web/src/model.ts`), centred on the hook. One sensor keeps the old single-head model.

- `Robots.tsx` (`CraneModel`): spreader beam under the hook block (turns with carrier yaw), a drop rod and one scanner head per sensor. The head whose sensor id matches the active capture spins. A capture whose sensor id matches no head spins all heads.
- `Overlays.tsx`: FOV wedges and target-scan overlays are keyed by unit and sensor, so two heads can show two wedges at once. Wedges use the capture's own pose origin. Target scans carry no pose, so their origin is the hook track position offset to that sensor's head.
- `App.tsx` / `Panel.tsx`: legend and fleet list show "2 scanners" for a crane with more than one sensor.
- Screenshots: `docs/agents/v3_crane-desktop.png`, `v3_crane-mobile.png` (made with `web/scripts/shot-crane.mjs`).

Sample run note: in `muh_h2` the capture poses of tls_4 and tls_5 are at the same xyz at the times checked, so two wedges at distinct origins were not observable there.
