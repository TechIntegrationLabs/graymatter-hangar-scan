// Normalised run model built defensively from replay.json + report.json.
// Every field is optional in the input; missing data produces empty collections, never exceptions.

export type Num3 = [number, number, number];

export interface Track {
  unit: string;
  t: Float64Array;
  p: Float32Array; // x,y,z per sample (z = floor level of the carrier base)
  yaw: Float32Array;
  cum: Float64Array; // cumulative driven distance
}

export interface UnitInfo {
  id: string;
  kind: string; // rover | crane | fixed | other
  product?: string;
  sensors: string[];
  color: string; // blue / cyan / green / amber family, one per unit
  mastZ?: number; // rover: height of the scanner's optical centre above the floor (m)
}

/** Colour family for units: sky, cyan, green, teal (rovers) and mint (crane). Never purple; amber is kept for warnings. */
export const ROVER_COLORS = ["#38bdf8", "#4ade80", "#22d3ee", "#60a5fa", "#2dd4bf", "#a3e635", "#93c5fd", "#86efac", "#67e8f9", "#5eead4"];
export const CRANE_COLORS = ["#5fd4b4", "#9be8d2", "#5eead4"];
/** Fixed scanners on the catwalks: blue and green family, never purple. */
export const FIXED_COLORS = ["#0ea5e9", "#10b981", "#06b6d4", "#65a30d", "#0284c7", "#059669"];
/** Height of the scanner's optical centre above the catwalk deck (config/platforms.yaml, installed). */
export const FIXED_POST_HEIGHT = 1.5;
/** Units whose track z is the scanner's optical centre (crane hook, catwalk post), not a floor level. */
export const poseIsSensorHeight = (kind?: string) => kind === "crane" || kind === "fixed";

export interface PlannedPath {
  unit: string;
  t: number;
  pts: Num3[]; // rover waypoints sit on the floor (z = 0.1), crane legs carry their real height
  crane: boolean;
}

export interface TargetScan {
  unit: string;
  sensor: string;
  t0: number;
  t1: number;
  n?: number;
}

export interface Station {
  unit: string;
  t: number;
  pos: Num3;
  sigma_mm?: number;
  height: number; // world z of the sensor at the station (1.6 m rover, hang height for the crane)
}

export interface CaptureEv {
  id: number;
  unit: string;
  sensor: string;
  t0: number;
  t1: number;
  pos: Num3 | null; // sensor optical centre (world)
  yaw: number | null;
  az0: number;
  az1: number;
  el0: number;
  el1: number;
  n?: number;
  purpose?: string;
  /** Angular step of the capture in rad (5th value of the replay window), when the replay states it. */
  step?: number;
  inverted: boolean; // scanner hangs upside down (crane): sensor frame = world rotated by pi about X
}

export interface CollisionEv {
  id: number;
  t: number;
  a: string;
  b: string;
  message: string;
  pos: Num3 | null;
}

export interface LogEvent {
  t: number;
  kind: "capture" | "station" | "collision" | "safety" | "path" | "scan" | "info";
  text: string;
  unit?: string;
  ref?: number;
}

export interface Target {
  id: string;
  xyz: Num3;
}

export interface Run {
  name: string;
  units: UnitInfo[];
  tracks: Record<string, Track>;
  planned: PlannedPath[];
  stations: Station[];
  captures: CaptureEv[];
  targetScans: TargetScan[];
  /** Last time each unit did anything (pose, capture): its own mission time as seen in the replay. */
  unitTime: Record<string, number>;
  collisions: CollisionEv[];
  targets: Target[];
  targetDiameter: number;
  events: LogEvent[];
  duration: number;
  notes: string[];
}

export interface Report {
  run_id?: string;
  object?: string;
  seed?: number;
  mission_time_s?: number | null;
  wall_clock_s?: number | null;
  sensors_used?: unknown;
  audit_pass?: boolean | null;
  collisions?: { count?: number; items?: unknown[] };
  coverage_estimated?: { label?: string; values?: Record<string, unknown> } | null;
  true_metrics?: {
    label?: string;
    coverage?: Record<string, number> | null;
    accuracy?: Record<string, number> | null;
  } | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  [k: string]: any;
}

// ---------------------------------------------------------------- helpers
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const num = (v: unknown, d: number) => (isNum(v) ? v : d);

function asArray(v: unknown): Any[] {
  return Array.isArray(v) ? v : [];
}

function evType(e: Any): string {
  return String(e?.type ?? e?.kind ?? "");
}

function evUnit(e: Any): string {
  return String(e?.unit ?? e?.unit_id ?? "R1");
}

function xyzOf(e: Any): Num3 | null {
  const c = e?.xyz ?? e?.pos ?? e?.position;
  if (Array.isArray(c) && c.length >= 2 && isNum(c[0]) && isNum(c[1])) {
    return [c[0], c[1], isNum(c[2]) ? c[2] : 0];
  }
  if (isNum(e?.x) && isNum(e?.y)) return [e.x, e.y, num(e.z, 0)];
  return null;
}

function yawOfMatrix(T: Any): number | null {
  if (Array.isArray(T) && T.length === 4 && Array.isArray(T[0])) {
    return Math.atan2(T[1][0], T[0][0]);
  }
  if (Array.isArray(T) && T.length === 16) return Math.atan2(T[4], T[0]);
  return null;
}

function posOfMatrix(T: Any): Num3 | null {
  if (Array.isArray(T) && T.length === 4 && Array.isArray(T[0])) return [T[0][3], T[1][3], T[2][3]];
  if (Array.isArray(T) && T.length === 16) return [T[3], T[7], T[11]];
  return null;
}

function wrapPi(a: number) {
  while (a > Math.PI) a -= 2 * Math.PI;
  while (a < -Math.PI) a += 2 * Math.PI;
  return a;
}

export function fmtClock(sec: number | null | undefined): string {
  if (!isNum(sec)) return "n/a";
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
}

// ---------------------------------------------------------------- track sampling
export interface Sample {
  x: number;
  y: number;
  z: number;
  yaw: number;
  cum: number;
  vx: number;
  vy: number;
}

export function sampleTrack(tr: Track, t: number, out: Sample): Sample {
  const n = tr.t.length;
  if (n === 0) {
    out.x = out.y = out.z = out.yaw = out.cum = out.vx = out.vy = 0;
    return out;
  }
  let lo = 0;
  let hi = n - 1;
  if (t <= tr.t[0]) hi = lo = 0;
  else if (t >= tr.t[n - 1]) lo = hi = n - 1;
  else {
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (tr.t[mid] <= t) lo = mid;
      else hi = mid;
    }
  }
  const dt = tr.t[hi] - tr.t[lo];
  const f = dt > 1e-9 ? (t - tr.t[lo]) / dt : 0;
  out.x = tr.p[lo * 3] + (tr.p[hi * 3] - tr.p[lo * 3]) * f;
  out.y = tr.p[lo * 3 + 1] + (tr.p[hi * 3 + 1] - tr.p[lo * 3 + 1]) * f;
  out.z = tr.p[lo * 3 + 2] + (tr.p[hi * 3 + 2] - tr.p[lo * 3 + 2]) * f;
  out.yaw = tr.yaw[lo] + wrapPi(tr.yaw[hi] - tr.yaw[lo]) * f;
  out.cum = tr.cum[lo] + (tr.cum[hi] - tr.cum[lo]) * f;
  if (dt > 1e-9) {
    out.vx = (tr.p[hi * 3] - tr.p[lo * 3]) / dt;
    out.vy = (tr.p[hi * 3 + 1] - tr.p[lo * 3 + 1]) / dt;
  } else {
    out.vx = out.vy = 0;
  }
  return out;
}

// ---------------------------------------------------------------- builder
export function buildRun(replayIn: unknown, reportIn: unknown, name: string): Run {
  const replay: Any = replayIn && typeof replayIn === "object" ? replayIn : {};
  const report: Any = reportIn && typeof reportIn === "object" ? reportIn : {};
  const notes: string[] = [];
  if (replay.error) notes.push(`replay.json reports: ${String(replay.error)}`);

  const timeline: Any[] = asArray(replay.timeline);
  const plan: Any[] = asArray(replay.planned_paths);

  // ---- units
  const unitMap = new Map<string, UnitInfo>();
  const addUnit = (id: string, kind?: string, product?: string, sensors?: unknown) => {
    const u = unitMap.get(id) ?? { id, kind: "rover", sensors: [], color: "" };
    if (kind) u.kind = String(kind);
    if (product) u.product = String(product);
    if (Array.isArray(sensors)) u.sensors = sensors.map(String);
    unitMap.set(id, u);
  };
  for (const u of asArray(replay.units)) {
    addUnit(String(u?.id ?? u?.unit ?? u?.unit_id ?? "R1"), u?.kind, u?.product, u?.sensors ?? u?.sensor_ids);
  }
  for (const e of plan) {
    if (evType(e) === "fleet") {
      for (const u of asArray(e.units)) addUnit(String(u?.unit ?? u?.id ?? "R1"), u?.kind, u?.product, u?.sensors);
    }
  }

  for (const e of timeline) {
    // rovers carry the scanner at different heights; the simulator states each one at start
    if (isNum(e?.mast_z) && e.mast_z > 0 && typeof e?.unit === "string") {
      addUnit(e.unit);
      unitMap.get(e.unit)!.mastZ = e.mast_z;
    }
  }

  // ---- tracks
  const raw: Record<string, { t: number; x: number; y: number; z: number; yaw: number | null }[]> = {};
  for (const e of timeline) {
    if (evType(e) !== "pose") continue;
    const t = e?.t;
    if (!isNum(t)) continue;
    let p = xyzOf(e);
    let yaw: number | null = isNum(e.yaw) ? e.yaw : null;
    if (Array.isArray(e.pose) && e.pose.length >= 3) {
      p = p ?? [num(e.pose[0], 0), num(e.pose[1], 0), num(e.pose[2], 0)];
      if (yaw === null && e.pose.length >= 6 && isNum(e.pose[5])) yaw = e.pose[5];
    }
    if (!p) continue;
    const id = evUnit(e);
    (raw[id] ??= []).push({ t, x: p[0], y: p[1], z: p[2], yaw });
    if (!unitMap.has(id)) addUnit(id);
  }
  const tracks: Record<string, Track> = {};
  for (const [id, arr] of Object.entries(raw)) {
    arr.sort((a, b) => a.t - b.t);
    const n = arr.length;
    const t = new Float64Array(n);
    const p = new Float32Array(n * 3);
    const yaw = new Float32Array(n);
    const cum = new Float64Array(n);
    let lastYaw = 0;
    for (let i = 0; i < n; i++) {
      t[i] = arr[i].t;
      p[i * 3] = arr[i].x;
      p[i * 3 + 1] = arr[i].y;
      p[i * 3 + 2] = arr[i].z;
      if (i > 0) cum[i] = cum[i - 1] + Math.hypot(arr[i].x - arr[i - 1].x, arr[i].y - arr[i - 1].y);
      if (arr[i].yaw !== null) lastYaw = arr[i].yaw as number;
      else if (i > 0) {
        const dx = arr[i].x - arr[i - 1].x;
        const dy = arr[i].y - arr[i - 1].y;
        if (Math.hypot(dx, dy) > 0.02) lastYaw = Math.atan2(dy, dx);
      }
      yaw[i] = lastYaw;
    }
    tracks[id] = { unit: id, t, p, yaw, cum };
  }
  if (Object.keys(tracks).length === 0) notes.push("No pose events in timeline: robots are not animated.");

  // assign colours: rovers cycle through the blue/cyan/green family, the crane is amber, catwalk posts blue/green
  {
    let ri = 0, ci = 0, fi = 0;
    for (const u of unitMap.values()) {
      u.color = u.kind === "crane" ? CRANE_COLORS[ci++ % CRANE_COLORS.length]
        : u.kind === "fixed" ? FIXED_COLORS[fi++ % FIXED_COLORS.length]
        : ROVER_COLORS[ri++ % ROVER_COLORS.length];
    }
  }

  const trackAt = (unit: string, t: number): Sample | null => {
    const tr = tracks[unit] ?? Object.values(tracks)[0];
    if (!tr) return null;
    return sampleTrack(tr, t, { x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 });
  };

  // ---- plan items
  const planned: PlannedPath[] = [];
  const stations: Station[] = [];
  const planCaps: Any[] = [];
  const events: LogEvent[] = [];
  for (const e of plan) {
    const k = evType(e);
    const t = num(e?.t, 0);
    if (k === "path" || (!k && Array.isArray(e?.path))) {
      const wp = asArray(e.waypoints ?? e.path);
      const pts = wp
        .filter((w) => Array.isArray(w) && isNum(w[0]) && isNum(w[1]))
        .map((w) => [w[0], w[1], 0.1] as Num3);
      if (pts.length >= 2) {
        planned.push({ unit: evUnit(e), t, pts, crane: false });
        events.push({ t, kind: "path", unit: evUnit(e), text: `${evUnit(e)} planned path, ${pts.length} waypoints${isNum(e.length_m) ? `, ${e.length_m.toFixed(1)} m` : ""}` });
      }
    } else if (k === "crane_path") {
      const pts = asArray(e.legs)
        .filter((w) => Array.isArray(w) && isNum(w[0]) && isNum(w[1]))
        .map((w) => [w[0], w[1], num(w[2], 18)] as Num3);
      if (pts.length >= 2) {
        planned.push({ unit: evUnit(e), t, pts, crane: true });
        events.push({ t, kind: "path", unit: evUnit(e), text: `${evUnit(e)} planned crane path, ${pts.length} legs` });
      }
    } else if (k === "station") {
      const pos = posOfMatrix(e.T) ?? xyzOf(e);
      if (pos) {
        stations.push({ unit: evUnit(e), t, pos, sigma_mm: isNum(e.sigma_pos_m) ? e.sigma_pos_m * 1000 : undefined, height: pos[2] });
        events.push({ t, kind: "station", unit: evUnit(e), text: `${evUnit(e)} station localised${isNum(e.targets) ? ` (${e.targets} targets)` : ""}`, ref: stations.length - 1 });
      }
    } else if (k === "capture") {
      planCaps.push(e);
    } else if (k === "safety") {
      events.push({ t: num(e.t, t), kind: "safety", unit: evUnit(e), text: `${evUnit(e)} safety: ${String(e.message || e.event || "stop")}` });
    } else if (k === "resection_failed") {
      events.push({ t, kind: "info", text: `${evUnit(e)} resection failed${e.message ? `: ${e.message}` : ""}` });
    } else if (k === "finish") {
      events.push({ t: num(e.mission_time_s, t), kind: "info", text: "Mission finished" });
    }
  }

  // ---- captures
  const capSrc: Any[] = asArray(replay.captures).length
    ? asArray(replay.captures)
    : timeline.filter((e) => evType(e) === "capture");
  const captures: CaptureEv[] = [];
  capSrc.forEach((e, i) => {
    const t = num(e?.t, 0);
    const pid = isNum(e?.packet_id) ? e.packet_id : i;
    const match =
      planCaps.find((c) => isNum(c.packet_id) && c.packet_id === pid) ?? (e?.window ? e : undefined);
    const wsrc = e?.window ?? match?.window;
    let az0 = -Math.PI, az1 = Math.PI, el0 = (-60 * Math.PI) / 180, el1 = Math.PI / 2;
    let step: number | undefined;
    if (Array.isArray(wsrc) && wsrc.length >= 4) [az0, az1, el0, el1] = wsrc.map(Number);
    if (Array.isArray(wsrc) && isNum(wsrc[4]) && wsrc[4] > 0) step = wsrc[4];
    else if (isNum(e?.az_min)) {
      az0 = e.az_min;
      az1 = num(e.az_max, az1);
      el0 = num(e.el_min, el0);
      el1 = num(e.el_max, el1);
    }
    const unit = String(e?.unit ?? e?.unit_id ?? match?.unit ?? "R1");
    const dur = isNum(e?.duration_s) ? e.duration_s : isNum(e?.duration) ? e.duration : 10;
    const t0 = isNum(e?.t_start) ? e.t_start : t - dur;
    const t1 = isNum(e?.t_end) ? e.t_end : t;
    let pos: Num3 | null = null;
    let yaw: number | null = null;
    if (Array.isArray(e?.pose) && e.pose.length >= 6) {
      pos = [e.pose[0], e.pose[1], e.pose[2]];
      yaw = isNum(e.pose[5]) ? e.pose[5] : null;
    } else if (e?.T) {
      pos = posOfMatrix(e.T);
      yaw = yawOfMatrix(e.T);
    } else if (e?.sensor_pose || e?.xyz) {
      pos = xyzOf({ xyz: e.xyz ?? e.sensor_pose });
    }
    if (!pos) {
      // fall back on the nearest station of the same unit, then on the track
      const st = stations
        .filter((s) => s.unit === unit)
        .sort((a, b) => Math.abs(a.t - t) - Math.abs(b.t - t))[0];
      if (st) pos = st.pos;
    }
    if (!pos) {
      const s = trackAt(unit, t);
      if (s) pos = [s.x, s.y, s.z + (unitMap.get(unit)?.mastZ ?? 1.6)];
    }
    captures.push({
      inverted: unitMap.get(unit)?.kind === "crane",
      id: pid,
      unit,
      sensor: String(e?.sensor_id ?? e?.sensor ?? match?.sensor ?? ""),
      t0: Math.min(t0, t1),
      t1,
      pos,
      yaw,
      az0,
      az1,
      el0,
      el1,
      n: isNum(e?.n_points) ? e.n_points : isNum(e?.n) ? e.n : isNum(match?.n) ? match.n : undefined,
      purpose: match?.purpose ? String(match.purpose) : undefined,
      step,
    });
  });
  captures.sort((a, b) => a.t0 - b.t0);
  captures.forEach((c, i) =>
    events.push({
      t: c.t0,
      kind: "capture",
      unit: c.unit,
      text: `${c.unit} capture${c.sensor ? ` (${c.sensor})` : ""}${c.n !== undefined ? `, ${c.n.toLocaleString()} pts` : ""}`,
      ref: i,
    }),
  );

  // ---- collisions
  const collSrc: Any[] = asArray(replay.collisions).length ? asArray(replay.collisions) : asArray(report?.collisions?.items);
  const collisions: CollisionEv[] = collSrc.map((e, i) => {
    const t = num(e?.t, 0);
    const a = String(e?.a ?? e?.part_a ?? e?.unit ?? "?");
    const b = String(e?.b ?? e?.part_b ?? e?.other ?? "?");
    let pos = xyzOf(e) ?? (Array.isArray(e?.point) ? xyzOf({ xyz: e.point }) : null);
    if (!pos) {
      const unitIds = Object.keys(tracks);
      const u = unitIds.find((id) => a.includes(id) || b.includes(id)) ?? unitIds[0];
      if (u) {
        const s = trackAt(u, t);
        if (s) pos = [s.x, s.y, s.z + 0.5];
      }
    }
    return { id: i, t, a, b, message: String(e?.message ?? ""), pos };
  });
  collisions.forEach((c, i) =>
    events.push({ t: c.t, kind: "collision", unit: [...unitMap.keys()].find((id) => c.a.includes(id) || c.b.includes(id)), text: `Collision: ${c.a} vs ${c.b}${c.message ? ` (${c.message})` : ""}`, ref: i }),
  );

  // ---- target scans (survey sphere resection before a capture)
  const targetScans: TargetScan[] = timeline
    .filter((e) => evType(e) === "target_scan" && isNum(e?.t))
    .map((e) => {
      const t1 = e.t as number;
      return {
        unit: evUnit(e),
        sensor: String(e?.sensor_id ?? ""),
        t0: Math.min(isNum(e?.t_start) ? e.t_start : t1 - 10, t1),
        t1,
        n: isNum(e?.n) ? e.n : undefined,
      };
    })
    .sort((a, b) => a.t0 - b.t0);
  for (const s of targetScans) {
    events.push({ t: s.t0, kind: "scan", unit: s.unit, text: `${s.unit} survey target scan${s.n !== undefined ? `, ${s.n} targets` : ""}` });
  }

  // ---- targets
  const tg = replay.targets ?? {};
  const targets: Target[] = asArray(tg.targets)
    .map((x, i) => ({ id: String(x?.id ?? `T${i}`), xyz: xyzOf(x) as Num3 }))
    .filter((x) => x.xyz);
  const targetDiameter = num(tg.diameter_m, 0.145);

  // ---- per-unit time: last thing each unit did
  const unitTime: Record<string, number> = {};
  for (const tr of Object.values(tracks)) unitTime[tr.unit] = tr.t[tr.t.length - 1] ?? 0;
  for (const c of captures) unitTime[c.unit] = Math.max(unitTime[c.unit] ?? 0, c.t1);

  // ---- duration
  let duration = 0;
  for (const tr of Object.values(tracks)) duration = Math.max(duration, tr.t[tr.t.length - 1] ?? 0);
  for (const c of captures) duration = Math.max(duration, c.t1);
  for (const c of collisions) duration = Math.max(duration, c.t);
  if (isNum(report?.mission_time_s)) duration = Math.max(duration, report.mission_time_s);
  if (duration <= 0) {
    duration = 60;
    notes.push("No timeline found: using a 60 s placeholder duration.");
  }

  events.sort((a, b) => a.t - b.t);
  if (!unitMap.size) addUnit("R1");

  return {
    name,
    units: [...unitMap.values()],
    tracks,
    planned,
    stations,
    captures,
    targetScans,
    unitTime,
    collisions,
    targets,
    targetDiameter,
    events,
    duration,
    notes,
  };
}

/** Scanner frame under the crane hook: heads every 0.6 m along the carrier's local Y, centred on the hook. */
export const CRANE_HEAD_SPACING = 0.6;
