// Display facts derived from the loaded run artifacts. Every value here is read from replay.json,
// report.json or the small eval/audit files; when a source is missing the value is null and the UI
// shows "not available", never a made-up number.
import type { Report, Run } from "./model";
import type { Extras, RunMode } from "./store";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
export const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

// ---------------------------------------------------------------- formatting
export const fmtInt = (v: number | null | undefined) => (isNum(v) ? Math.round(v).toLocaleString("en-US") : "n/a");
export const fmtPct = (v: number | null | undefined, d = 1) => (isNum(v) ? `${(v * 100).toFixed(d)}%` : "n/a");
export const fmtMm = (v: number | null | undefined, d = 2) => (isNum(v) ? `${v.toFixed(d)} mm` : "n/a");

/** mm:ss under an hour, h:mm:ss above. */
export function fmtDur(sec: number | null | undefined): string {
  if (!isNum(sec)) return "n/a";
  const s = Math.max(0, Math.round(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const p = (x: number) => String(x).padStart(2, "0");
  return h > 0 ? `${h}:${p(m)}:${p(r)}` : `${p(m)}:${p(r)}`;
}

/** Human name of the scanned object from its STL file name. */
export function objectName(report: Report | null, run: Run | null): string {
  const raw = String(report?.object ?? "").split(/[\\/]/).pop() ?? "";
  const stem = raw.replace(/\.stl$/i, "");
  const known: Record<string, string> = {
    b787_10: "Boeing 787-10",
    box: "Test box",
    synthetic_box: "Synthetic box",
  };
  if (known[stem]) return known[stem];
  if (stem) return stem.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
  return run?.name ?? "Scan run";
}

export function modeLabel(mode: RunMode): string {
  return mode === "recorded" ? "Recorded run" : mode === "sample" ? "Sample replay" : "Local files";
}

// ---------------------------------------------------------------- report readers
export const estValues = (r: Report | null): Any => r?.coverage_estimated?.values ?? null;

/** True metrics: eval/metrics.json first, then the copy report.json carries. */
export function trueMetrics(report: Report | null, extras: Extras): { m: Any | null; source: string | null } {
  if (extras.metrics) return { m: extras.metrics, source: "eval/metrics.json" };
  const tm = report?.true_metrics;
  if (tm && (tm.coverage || tm.accuracy)) return { m: tm, source: "report.json (true_metrics)" };
  return { m: null, source: null };
}

export function coverage3(report: Report | null, extras: Extras): number | null {
  const { m } = trueMetrics(report, extras);
  const v = m?.coverage_3mm ?? m?.coverage?.["3mm"];
  return isNum(v) ? v : null;
}

/** Output PLY row count: export stats, then audit, then the evaluator's point total. */
export function outputPoints(report: Report | null, extras: Extras): { v: number | null; source: string | null } {
  if (isNum(extras.exportStats?.output)) return { v: extras.exportStats.output, source: "controller/export_stats.json" };
  if (isNum(estValues(report)?.export?.output)) return { v: estValues(report).export.output, source: "report.json" };
  if (isNum(extras.audit?.n_ply_rows)) return { v: extras.audit.n_ply_rows, source: "audit/audit.json" };
  const { m } = trueMetrics(report, extras);
  if (isNum(m?.accuracy?.points_total)) return { v: m.accuracy.points_total, source: "eval metrics" };
  return { v: null, source: null };
}

export function sensorsUsed(report: Report | null): string[] | null {
  const s = report?.sensors_used ?? estValues(report)?.sensors_used;
  return Array.isArray(s) ? s.map(String) : null;
}

export function collisionCount(report: Report | null, run: Run): number | null {
  if (isNum(report?.collisions?.count)) return report!.collisions!.count!;
  return run ? run.collisions.length : null;
}

export function auditPassed(report: Report | null, extras: Extras): boolean | null {
  if (typeof extras.audit?.passed === "boolean") return extras.audit.passed;
  if (typeof report?.audit_pass === "boolean") return report.audit_pass;
  return null;
}

export function stationCount(report: Report | null, run: Run): number {
  const v = estValues(report)?.stations ?? report?.stations;
  return isNum(v) ? v : run.stations.length;
}
export function captureCount(report: Report | null, run: Run): number {
  const v = estValues(report)?.captures;
  return isNum(v) ? v : run.captures.length;
}

// ---------------------------------------------------------------- downloads
/** Full PLY for an API job, otherwise the served preview PLY of the run folder. */
export function plyDownload(base: string | null, cloudPreview: string | null | undefined): { href: string; label: string; full: boolean } | null {
  if (!base) return null;
  const m = /\/runs\/([0-9a-f]{16})\/$/.exec(base);
  if (m) return { href: `/api/jobs/${m[1]}/files/object.ply`, label: "Download PLY", full: true };
  return { href: base + (cloudPreview || "controller/object_preview.ply"), label: "Download preview PLY", full: false };
}

// ---------------------------------------------------------------- phases and activity lanes
export interface Phase {
  key: string;
  label: string;
  t0: number;
  t1: number;
}
export interface Lane {
  unit: string;
  color: string;
  kind: string;
  moves: [number, number][];
  captures: { t0: number; t1: number; purpose?: string }[];
  scans: [number, number][];
}

const titleCase = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Mission phases from the replay: survey target calibration, then capture purposes in order of first use. */
export function phases(run: Run): Phase[] {
  const caps = run.captures;
  const out: Phase[] = [];
  if (!caps.length) return [{ key: "mission", label: "Mission", t0: 0, t1: run.duration }];
  const firstCap = Math.min(...caps.map((c) => c.t0));
  const calEnd = run.targetScans.length ? Math.max(...run.targetScans.filter((s) => s.t0 < firstCap).map((s) => s.t1), 0) : 0;
  if (firstCap > 0.5) out.push({ key: "setup", label: calEnd > 0 ? "Calibration" : "Setup", t0: 0, t1: firstCap });
  // order purposes by first appearance
  const firsts = new Map<string, number>();
  for (const c of caps) {
    const p = c.purpose ?? "capture";
    firsts.set(p, Math.min(firsts.get(p) ?? Infinity, c.t0));
  }
  const ordered = [...firsts.entries()].sort((a, b) => a[1] - b[1]);
  const lastCap = Math.max(...caps.map((c) => c.t1));
  ordered.forEach(([p, t0], i) => {
    const t1 = i + 1 < ordered.length ? ordered[i + 1][1] : lastCap;
    if (t1 - t0 > 0.5) out.push({ key: p, label: p === "capture" ? "Scanning" : titleCase(p), t0, t1 });
  });
  if (run.duration - lastCap > Math.max(1, run.duration * 0.01)) out.push({ key: "finish", label: "Finish", t0: lastCap, t1: run.duration });
  return out;
}

/** One activity lane per unit: driving or crane travel, captures, survey target scans. */
export function lanes(run: Run): Lane[] {
  return run.units.map((u) => {
    const moves: [number, number][] = [];
    const tr = run.tracks[u.id];
    if (tr && tr.t.length > 1) {
      let start: number | null = null;
      for (let i = 1; i < tr.t.length; i++) {
        const d = Math.hypot(tr.p[i * 3] - tr.p[i * 3 - 3], tr.p[i * 3 + 1] - tr.p[i * 3 - 2], tr.p[i * 3 + 2] - tr.p[i * 3 - 1]);
        const moving = d > 0.01;
        if (moving && start === null) start = tr.t[i - 1];
        if (!moving && start !== null) {
          moves.push([start, tr.t[i - 1]]);
          start = null;
        }
      }
      if (start !== null) moves.push([start, tr.t[tr.t.length - 1]]);
    }
    // merge tiny gaps so a lane reads as continuous travel
    const merged: [number, number][] = [];
    for (const m of moves) {
      const last = merged[merged.length - 1];
      if (last && m[0] - last[1] < run.duration * 0.002) last[1] = m[1];
      else merged.push([m[0], m[1]]);
    }
    return {
      unit: u.id,
      color: u.color,
      kind: u.kind,
      moves: merged,
      captures: run.captures.filter((c) => c.unit === u.id).map((c) => ({ t0: c.t0, t1: c.t1, purpose: c.purpose })),
      scans: run.targetScans.filter((s) => s.unit === u.id).map((s) => [s.t0, s.t1] as [number, number]),
    };
  });
}

// ---------------------------------------------------------------- hardware groups (Inspection)
export type UnitType = "crane" | "fixed" | "high" | "low";
export function unitType(u: { kind: string; mastZ?: number }): UnitType {
  if (u.kind === "crane") return "crane";
  if (u.kind === "fixed") return "fixed";
  return (u.mastZ ?? 1.6) >= 1.2 ? "high" : "low";
}
