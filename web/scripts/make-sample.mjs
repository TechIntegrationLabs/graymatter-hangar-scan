// Generates SYNTHETIC sample data shaped like runner/scan.py writes it:
//   sample/replay.json, sample/report.json, sample/controller/object_preview.ply
// A rover drives a loop around a box shaped object, stops at 4 stations, captures, and bumps once.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const out = join(here, "..", "sample");
mkdirSync(join(out, "controller"), { recursive: true });

// deterministic rng
let seed = 20261212;
const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
const gauss = () => Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(2 * Math.PI * rnd());

const BOX = { x: 12, y: 6, z: 6 }; // half extents x,y and height
const CX = 17, CY = 10.5;
const corners = [[-CX, -CY], [CX, -CY], [CX, CY], [-CX, CY]];
const V = 1.2; // m/s

const timeline = [];
const plan = [];
const captures = [];
let t = 0;
let pos = [...corners[0]];
let yaw = 0;
const pushPose = (extra = {}) =>
  timeline.push({ type: "pose", t: +t.toFixed(2), unit: "R1", xyz: [+pos[0].toFixed(3), +pos[1].toFixed(3), 0], yaw: +yaw.toFixed(4), ...extra });

plan.push({ kind: "fleet", t: 0, units: [{ unit: "R1", kind: "rover", product: "AgileX Ranger Mini 3.0 + Leica RTC", sensors: ["S1"] }] });
timeline.push({ type: "start", t: 0 });
pushPose();

let collision = null;
let packet = 0;
const stationInfo = [];
for (let leg = 0; leg < 4; leg++) {
  const a = corners[leg];
  const b = corners[(leg + 1) % 4];
  const heading = Math.atan2(b[1] - a[1], b[0] - a[0]);
  // controller plan for the leg (straight line, in the controller's world frame)
  plan.push({ kind: "path", t: +t.toFixed(2), unit: "R1", waypoints: [[a[0], a[1], heading], [b[0], b[1], heading]], length_m: Math.hypot(b[0] - a[0], b[1] - a[1]) });
  yaw = heading;
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  const steps = Math.ceil(len / V);
  const bumpAt = leg === 2 ? Math.floor(steps * 0.5) : -1;
  for (let i = 1; i <= steps; i++) {
    t += len / steps / V;
    const f = i / steps;
    const wobble = Math.sin(f * 9 + leg) * 0.12 + (f * 0.25 * (leg % 2 ? -1 : 1));
    const nx = a[0] + (b[0] - a[0]) * f + -Math.sin(heading) * wobble;
    const ny = a[1] + (b[1] - a[1]) * f + Math.cos(heading) * wobble;
    if (i === bumpAt) {
      // detour toward the object, bump, back off
      const bp = [Math.min(Math.max(nx, -11), 11), 6.62];
      pos = bp;
      collision = { t: +t.toFixed(2), a: "rover R1 (front-left wheel)", b: "object", message: "bump", xyz: [bp[0], bp[1], 0.3], unit: "R1" };
      pushPose();
      t += 4;
      pushPose();
      plan.push({ kind: "safety", unit: "R1", t: +t.toFixed(2), message: "bump: stopped at last safe pose" });
      pos = [nx, ny];
      t += 3;
    } else pos = [nx, ny];
    pushPose();
  }
  // station + captures
  pos = [b[0], b[1]];
  const sx = b[0], sy = b[1];
  const T = [[Math.cos(heading), -Math.sin(heading), 0, sx], [Math.sin(heading), Math.cos(heading), 0, sy], [0, 0, 1, 1.6], [0, 0, 0, 1]];
  plan.push({ kind: "station", t: +t.toFixed(2), unit: "R1", sensor: "S1", T, sigma_pos_m: 0.0007 + rnd() * 0.0004, sigma_rot_rad: 0.0002, targets: 8 + Math.floor(rnd() * 5), rms_m: 0.0006 });
  stationInfo.push({ x: sx, y: sy, yaw: heading, leg });
  const toObj = Math.atan2(-sy, -sx) - heading;
  const win = [toObj - 1.3, toObj + 1.3, -0.35, 1.1, 0.0004];
  const dur = 48;
  t += 6; // target scan
  pushPose();
  t += dur; // capture lasts dur seconds, event time = completion time
  const ev = { type: "capture", t: +t.toFixed(2), packet_id: packet, sensor_id: "S1", unit: "R1", duration_s: dur, pose: [sx, sy, 1.6, 0, 0, +heading.toFixed(4)] };
  timeline.push(ev);
  captures.push(ev);
  plan.push({ kind: "capture", t: +t.toFixed(2), unit: "R1", sensor: "S1", packet_id: packet, n: 1200 + Math.floor(rnd() * 400), window: win, purpose: leg < 2 ? "sweep" : "nbv" });
  packet++;
  pushPose();
  t += 2;
}
timeline.push({ type: "finish", t: +t.toFixed(2) });
plan.push({ kind: "finish", t: +t.toFixed(2), mission_time_s: +t.toFixed(2) });
const missionTime = t;

// ---- points on the box, only faces seen from a station
const faces = [
  { n: [0, -1, 0], o: [0, -BOX.y, BOX.z / 2], u: [1, 0, 0], v: [0, 0, 1], su: BOX.x * 2, sv: BOX.z },
  { n: [0, 1, 0], o: [0, BOX.y, BOX.z / 2], u: [1, 0, 0], v: [0, 0, 1], su: BOX.x * 2, sv: BOX.z },
  { n: [-1, 0, 0], o: [-BOX.x, 0, BOX.z / 2], u: [0, 1, 0], v: [0, 0, 1], su: BOX.y * 2, sv: BOX.z },
  { n: [1, 0, 0], o: [BOX.x, 0, BOX.z / 2], u: [0, 1, 0], v: [0, 0, 1], su: BOX.y * 2, sv: BOX.z },
  { n: [0, 0, 1], o: [0, 0, BOX.z], u: [1, 0, 0], v: [0, 1, 0], su: BOX.x * 2, sv: BOX.y * 2 },
];
const pts = [];
const N = 9000;
for (let i = 0; i < N; i++) {
  const f = faces[Math.floor(rnd() * 5)];
  const a = (rnd() - 0.5) * f.su;
  const b = (rnd() - 0.5) * f.sv;
  const p = [0, 1, 2].map((k) => f.o[k] + f.u[k] * a + f.v[k] * b + f.n[k] * gauss() * 0.002);
  // visible from the nearest station facing the face
  let best = -1, bd = 1e9;
  stationInfo.forEach((s, k) => {
    const d = [s.x - p[0], s.y - p[1], 1.6 - p[2]];
    if (d[0] * f.n[0] + d[1] * f.n[1] + d[2] * f.n[2] > 0 && Math.hypot(...d) < bd) {
      bd = Math.hypot(...d);
      best = k;
    }
  });
  if (best < 0) continue;
  pts.push([...p, best % 2]);
}
const buf = Buffer.alloc(pts.length * 13);
pts.forEach((p, i) => {
  buf.writeFloatLE(p[0], i * 13);
  buf.writeFloatLE(p[1], i * 13 + 4);
  buf.writeFloatLE(p[2], i * 13 + 8);
  buf.writeUInt8(p[3], i * 13 + 12);
});
const header = `ply\nformat binary_little_endian 1.0\nelement vertex ${pts.length}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar sensor_id\nend_header\n`;
writeFileSync(join(out, "controller", "object_preview.ply"), Buffer.concat([Buffer.from(header, "ascii"), buf]));

// ---- survey targets straight from the repo config (simple yaml scrape, no dependency)
let targets = null;
try {
  const y = readFileSync(join(here, "..", "..", "config", "survey_targets.yaml"), "utf8");
  const list = [];
  const re = /- id: (T\d+)\s+xyz:\s+- (-?[\d.]+)\s+- (-?[\d.]+)\s+- (-?[\d.]+)/g;
  let m;
  while ((m = re.exec(y))) list.push({ id: m[1], xyz: [+m[2], +m[3], +m[4]] });
  targets = { targets: list, diameter_m: 0.145 };
} catch {
  targets = { targets: [], diameter_m: 0.145 };
}

const replay = {
  version: 1,
  timeline,
  timeline_total_events: timeline.length,
  planned_paths: plan,
  targets,
  collisions: collision ? [collision] : [],
  captures,
  cloud_preview: "controller/object_preview.ply",
};
writeFileSync(join(out, "replay.json"), JSON.stringify(replay));

const report = {
  run_id: "sample-synthetic",
  object: "synthetic_box.stl",
  object_sha256: null,
  seed: 0,
  mission_time_s: +missionTime.toFixed(2),
  wall_clock_s: 1284.6,
  wall_clock_breakdown_s: { sim_and_controller: 1190.2, eval: 61.3, audit: 33.1 },
  collisions: { count: collision ? 1 : 0, items: collision ? [collision] : [] },
  coverage_estimated: {
    label: "estimated by controller",
    values: { mission_time_s: +missionTime.toFixed(2), estimated_coverage: { estimated_fraction: 0.846, label: "estimated by the controller from its own measurements (not ground truth)" } },
  },
  true_metrics: {
    label: "evaluated after run",
    coverage: { "1mm": 0.41, "2mm": 0.66, "3mm": 0.781, "5mm": 0.9, "10mm": 0.955, "100mm": 0.982 },
    accuracy: { rms_3_100mm_mm: 6.42, rms_0_100mm_mm: 3.11, median_mm: 1.2, p95_mm: 8.4, p99_mm: 19.8 },
  },
  audit_pass: true,
  audit_failures: null,
  sensors_used: ["S1 (Leica RTC proxy)"],
  synthetic: true,
  null_reasons: {},
};
writeFileSync(join(out, "report.json"), JSON.stringify(report, null, 1));
console.log(`sample: ${timeline.length} timeline events, ${pts.length} points, mission ${missionTime.toFixed(0)} s`);
