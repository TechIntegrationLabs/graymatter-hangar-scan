import { fmtDur, fmtInt, isNum } from "./derive";
import type { RegionRow } from "./store";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;

/** True coverage against mission time from eval/coverage_curve.json (3 mm and 100 mm). */
/** True when coverage_curve.json carries at least two usable rows. */
export const hasCurve = (curve: Any | null): boolean =>
  Array.isArray(curve?.rows) && curve.rows.filter((r: Any) => isNum(r?.t_s) && isNum(r?.coverage_3mm)).length >= 2;

export function CoverageChart({ curve, height = 210 }: { curve: Any | null; height?: number }) {
  const rows: Any[] = Array.isArray(curve?.rows) ? curve.rows.filter((r: Any) => isNum(r?.t_s) && isNum(r?.coverage_3mm)) : [];
  if (rows.length < 2) return <p className="na">Not available for this run (no eval/coverage_curve.json).</p>;
  const W = 860, H = height, L = 46, R = 14, T = 14, B = 30;
  const tMax = Math.max(...rows.map((r) => r.t_s));
  const X = (t: number) => L + (t / tMax) * (W - L - R);
  const Y = (v: number) => T + (1 - v) * (H - T - B);
  const line = (k: string) => [{ t_s: 0, [k]: 0 }, ...rows].filter((r) => isNum(r[k])).map((r, i) => `${i ? "L" : "M"}${X(r.t_s).toFixed(1)},${Y(r[k]).toFixed(1)}`).join("");
  const area = `${line("coverage_3mm")}L${X(rows[rows.length - 1].t_s)},${Y(0)}L${X(0)},${Y(0)}Z`;
  const last = rows[rows.length - 1];
  const has100 = rows.some((r) => isNum(r.coverage_100mm));
  const xt = Array.from({ length: 5 }, (_, i) => (tMax * i) / 4);
  return (
    <figure className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`True coverage within 3 mm reaches ${(last.coverage_3mm * 100).toFixed(1)}% at ${fmtDur(last.t_s)} of mission time`}>
        <defs>
          <linearGradient id="cg" x1="0" x2="0" y1="0" y2="1">
            <stop offset="0" stopColor="#7ef5c9" stopOpacity="0.35" />
            <stop offset="1" stopColor="#7ef5c9" stopOpacity="0" />
          </linearGradient>
        </defs>
        {[0, 0.25, 0.5, 0.75, 1].map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#2a3d45" strokeDasharray={v === 0 ? undefined : "3 4"} />
            <text x={L - 8} y={Y(v) + 4} textAnchor="end" className="ax">{v * 100}%</text>
          </g>
        ))}
        {xt.map((t, i) => (
          <text key={i} x={X(t)} y={H - 8} textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"} className="ax">{fmtDur(t)}</text>
        ))}
        <path d={area} fill="url(#cg)" />
        {has100 && <path d={line("coverage_100mm")} fill="none" stroke="#38bdf8" strokeWidth={2} strokeDasharray="5 4" />}
        <path d={line("coverage_3mm")} fill="none" stroke="#7ef5c9" strokeWidth={3} strokeLinejoin="round" />
        {rows.map((r, i) => (
          <circle key={i} cx={X(r.t_s)} cy={Y(r.coverage_3mm)} r={3.5} fill="#0b141a" stroke="#7ef5c9" strokeWidth={2}>
            <title>{`${fmtDur(r.t_s)}: ${(r.coverage_3mm * 100).toFixed(1)}% within 3 mm, ${fmtInt(r.points)} points`}</title>
          </circle>
        ))}
        <text x={X(last.t_s) - 8} y={Y(last.coverage_3mm) + 24} textAnchor="end" className="lbl">{(last.coverage_3mm * 100).toFixed(1)}%</text>
      </svg>
      <figcaption>
        <span><i className="k3" /> Within 3 mm</span>
        {has100 && <span><i className="k100" /> Within 100 mm</span>}
        <span className="muted">Lower bound from the points measured by each time</span>
      </figcaption>
    </figure>
  );
}

/** Region label from eval/regions.csv ("z<1m|up", "fuselage_upper") as plain words. */
export function regionLabel(r: string): string {
  const m = /^z([<>]=?)([\d.]+)m\|(\w+)$/.exec(r);
  if (m) {
    const dir: Record<string, string> = { up: "facing up", down: "facing down", side: "facing sideways" };
    return `${m[1].startsWith("<") ? "Below" : "Above"} ${m[2]} m, ${dir[m[3]] ?? m[3]}`;
  }
  const s = r.replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function RegionBars({ rows, limit }: { rows: RegionRow[] | null; limit?: number }) {
  if (!rows?.length) return <p className="na">Not available for this run (no eval/regions.csv).</p>;
  const shown = limit ? rows.slice(0, limit) : rows;
  return (
    <ul className="regions">
      {shown.map((r) => (
        <li key={r.region} title={isNum(r.n) ? `${fmtInt(r.n)} ground-truth samples` : undefined}>
          <span className="rl">{regionLabel(r.region)}</span>
          <span className="rb"><i style={{ width: `${Math.max(0, Math.min(1, r.cov)) * 100}%` }} className={r.cov < 0.5 ? "low" : ""} /></span>
          <b>{(r.cov * 100).toFixed(1)}%</b>
        </li>
      ))}
    </ul>
  );
}
