import { useEffect, useState } from "react";
import { CAPTURE } from "./capture";

// ---- data shapes (web/public/rationale/rationale.json, written by tools/rationale/build.py)
interface RunRec {
  run_id?: string;
  coverage_3mm: number | null;
  observable_pct: number | null;
  rms_mm: number | null;
  mission_min: number | null;
  wall_s: number | null;
  sensors?: number | null;
  collisions: number | null;
  audit_pass: boolean | null;
}
interface Variant {
  label: string;
  cost_usd: number | null;
  sensors: number | null;
  fleet?: { rovers?: number; crane?: number; crane_heads?: number; catwalk?: number } | null;
  results: Record<string, RunRec>;
}
interface Option {
  id: string;
  rank: number;
  status: "final" | "measured" | "estimate";
  variant: string | null;
  title: string;
  idea: string;
  hardware: string[];
  sensors: number;
  why: string;
  catch: string;
  sources: { label: string; url: string }[];
  svg: string;
  measured: Record<string, RunRec> | null;
  cost_usd: number | null;
}
interface Data {
  generated: string;
  options: Option[];
  baseline_comparison: { variant: string; title: string; why_shown: string };
  also_considered: { title: string; reason: string }[];
  variants: Record<string, Variant>;
  /** Variant colours used by the charts (tools/rationale/charts.py), absent in data built before they existed. */
  colors?: Record<string, string>;
  charts: { file: string; title: string; src: string }[];
}

const OBJECTS = ["box", "vehicle", "machine"];
const BADGE: Record<Option["status"], string> = {
  final: "Final",
  measured: "Measured in this simulator",
  estimate: "Estimate, not simulated",
};

// ---- formatting
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const pct = (v: number | null | undefined) => (isNum(v) ? `${(v * 100).toFixed(1)}%` : "n/a");
const mmTxt = (v: number | null | undefined) => (isNum(v) ? `${v.toFixed(2)} mm` : "n/a");
const minTxt = (v: number | null | undefined) => (isNum(v) ? `${v.toFixed(1)} min` : "n/a");
const money = (v: number | null | undefined) => {
  if (!isNum(v)) return "n/a";
  return v >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${Math.round(v / 1000)}k`;
};

function rec(d: Data, variant: string, obj: string): RunRec | null {
  const r = d.variants[variant]?.results?.[obj];
  return r && isNum(r.coverage_3mm) ? r : null;
}
/** Objects where every listed variant has a measured run. */
function sharedObjects(d: Data, variants: string[]): string[] {
  return OBJECTS.filter((o) => variants.every((v) => rec(d, v, o)));
}
const join = (xs: string[]) => xs.join("; ");

// Table order: the final fleet, then its crane-scanner variants, then the other fleets; anything new goes last.
const VARIANT_ORDER = ["V1", "H2", "H1", "V4", "V3", "V7", "V0"];
const variantIds = (d: Data) =>
  Object.keys(d.variants).sort((a, b) => {
    const ia = VARIANT_ORDER.indexOf(a), ib = VARIANT_ORDER.indexOf(b);
    return (ia < 0 ? 99 : ia) - (ib < 0 ? 99 : ib) || a.localeCompare(b);
  });
// Same palette as tools/rationale/charts.py, for rationale.json files written before "colors" was added.
const COLOR_FALLBACK: Record<string, string> = { V1: "#22d3ee", H2: "#93c5fd", H1: "#fde68a", V4: "#22c55e", V3: "#3b82f6", V7: "#f59e0b", V0: "#94a3b8" };
const variantColor = (d: Data, vid: string) => d.colors?.[vid] ?? COLOR_FALLBACK[vid] ?? "#94a3b8";

// ---- small pieces
function useData() {
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let alive = true;
    fetch("rationale/rationale.json")
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json() as Promise<Data>;
      })
      .then((j) => alive && setData(j))
      .catch((e: unknown) => alive && setError(String(e)));
    return () => {
      alive = false;
    };
  }, []);
  return { data, error };
}

function Numbers({ o }: { o: Option }) {
  const objs = o.measured ? OBJECTS.filter((k) => o.measured && o.measured[k]) : [];
  return (
    <div className="rat-nums">
      {objs.length > 0 && o.measured ? (
        <div className="rat-tw">
          <table className="rat-mini">
            <thead>
              <tr><th>Object</th><th>Coverage at 3 mm</th><th>RMS</th><th>Mission</th></tr>
            </thead>
            <tbody>
              {objs.map((k) => {
                const r = o.measured![k];
                return (
                  <tr key={k}>
                    <td>{k}</td><td>{pct(r.coverage_3mm)}</td><td>{mmTxt(r.rms_mm)}</td><td>{minTxt(r.mission_min)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : o.status === "estimate" ? (
        <p className="rat-note">Not simulated. Any numbers in the text come from datasheets and the error budget.</p>
      ) : (
        <p className="rat-note">No finished run yet. Numbers appear here when the run finishes.</p>
      )}
      {isNum(o.cost_usd) && <p className="rat-cost">Hardware cost <b>{money(o.cost_usd)}</b> (BOM pricing)</p>}
    </div>
  );
}

function Card({ o }: { o: Option }) {
  return (
    <article className={`rat-card${o.status === "final" ? " is-final" : ""}`} id={o.id}>
      <img className="rat-diagram" src={o.svg} alt={`Top and side view of the hangar for: ${o.title}`} loading={CAPTURE ? "eager" : "lazy"} width={340} height={470} />
      <div className="rat-card-b">
        <div className="rat-head">
          <span className="rat-rank">#{o.rank}</span>
          <span className={`rat-badge ${o.status}`}>{BADGE[o.status]}</span>
          {o.variant && <span className="rat-var">{o.variant}</span>}
        </div>
        <h3>{o.title}</h3>
        <p className="rat-idea">{o.idea}</p>
        <ul className="rat-chips" aria-label="Hardware">
          {o.hardware.map((h) => <li key={h}>{h}</li>)}
          <li className="rat-chip-n">{o.sensors} perception {o.sensors === 1 ? "sensor" : "sensors"}</li>
        </ul>
        <Numbers o={o} />
        <h4>Why</h4>
        <p>{o.why}</p>
        <h4>Catch</h4>
        <p>{o.catch}</p>
        {o.sources.length > 0 && (
          <ul className="rat-sources" aria-label="Sources">
            {o.sources.map((s) => (
              <li key={s.url}><a href={s.url} target="_blank" rel="noreferrer noopener">{s.label}</a></li>
            ))}
          </ul>
        )}
      </div>
    </article>
  );
}

function CompareTable({ d }: { d: Data }) {
  const rows: { vid: string; v: Variant; obj: string; r: RunRec }[] = [];
  for (const vid of variantIds(d)) {
    const v = d.variants[vid];
    for (const obj of OBJECTS) {
      const r = v.results?.[obj];
      if (r) rows.push({ vid, v, obj, r });
    }
  }
  if (rows.length === 0) {
    return <p className="rat-note">No measured runs yet. The table fills in when the variant runs finish.</p>;
  }
  return (
    <div className="rat-tw" role="region" aria-label="Measured variants" tabIndex={0}>
      <table className="rat-table">
        <thead>
          <tr>
            <th>Variant</th><th>Object</th><th>Coverage at 3 mm</th><th>Of observable surface</th><th>RMS</th>
            <th>Mission</th><th>Wall clock</th><th>Sensors</th><th>Cost</th><th>Collisions</th><th>Audit</th><th>Run</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ vid, v, obj, r }) => (
            <tr key={`${vid}-${obj}`}>
              <td><i className="rat-sw" style={{ background: variantColor(d, vid) }} aria-hidden="true" /><b>{vid}</b> <span className="dim">{v.label}</span></td>
              <td>{obj}</td>
              <td>{pct(r.coverage_3mm)}</td>
              <td>{pct(r.observable_pct)}</td>
              <td>{mmTxt(r.rms_mm)}</td>
              <td>{minTxt(r.mission_min)}</td>
              <td>{isNum(r.wall_s) ? `${Math.round(r.wall_s)} s` : "n/a"}</td>
              <td>{r.sensors ?? v.sensors ?? "n/a"}</td>
              <td>{money(v.cost_usd)}</td>
              <td>{r.collisions ?? "n/a"}</td>
              <td>{r.audit_pass === true ? "pass" : r.audit_pass === false ? "fail" : "n/a"}</td>
              <td className="rat-run">{r.run_id ?? "n/a"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * "How many scanners under the hook": for each object where the final fleet (V1) and its two- and one-scanner
 * variants (H2, H1) all have a run, one line with coverage, mission time and hardware cost per scanner count.
 * The scanner count is read from each variant's fleet. Nothing renders until all three runs exist for an object.
 */
const HEAD_VARIANTS = ["H1", "H2", "V1"];
function HeadCount({ d }: { d: Data }) {
  const heads = (vid: string) => d.variants[vid]?.fleet?.crane_heads;
  if (!HEAD_VARIANTS.every((v) => isNum(heads(v)))) return null;
  const vids = [...HEAD_VARIANTS].sort((a, b) => heads(a)! - heads(b)!);
  const objs = sharedObjects(d, vids);
  if (objs.length === 0) return null;
  const rovers = vids.map((v) => d.variants[v].fleet?.rovers);
  const sameRovers = isNum(rovers[0]) && rovers.every((r) => r === rovers[0]) ? rovers[0] : null;
  return (
    <section aria-labelledby="rat-heads" className="rat-heads">
      <h2 id="rat-heads">How many scanners under the hook</h2>
      {sameRovers !== null && (
        <p className="rat-note">The same {sameRovers} rovers in every run. Only the number of scanners on the crane beam changes.</p>
      )}
      <ul className="rat-heads-list">
        {objs.map((o) => (
          <li key={o}>
            <b>{o}</b>
            <span className="rat-heads-row">
              {vids.map((v) => {
                const r = rec(d, v, o)!;
                const n = heads(v)!;
                return (
                  <span key={v} className="rat-head">
                    <i className="rat-sw" style={{ background: variantColor(d, v) }} aria-hidden="true" />
                    {n} {n === 1 ? "scanner" : "scanners"} ({v}): <b>{pct(r.coverage_3mm)}</b> in {minTxt(r.mission_min)} for {money(d.variants[v].cost_usd)}
                  </span>
                );
              })}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** One line of numbers for a "why" point, or null when the data is not there. */
function Figures({ lines }: { lines: string[] }) {
  if (lines.length === 0) return null;
  return (
    <ul className="rat-fig" aria-label="Measured numbers">
      {lines.map((l) => <li key={l}>{l}</li>)}
    </ul>
  );
}

function WhyFinal({ d }: { d: Data }) {
  const a = sharedObjects(d, ["V0", "V1"]).map(
    (o) => `${o}: ${pct(rec(d, "V1", o)!.coverage_3mm)} with survey spheres (V1), ${pct(rec(d, "V0", o)!.coverage_3mm)} with odometry only (V0)`,
  );
  const b = OBJECTS.filter((o) => rec(d, "V1", o) && isNum(rec(d, "V1", o)!.rms_mm)).map(
    (o) => `V1 ${o}: RMS point error ${mmTxt(rec(d, "V1", o)!.rms_mm)}`,
  );
  const c = OBJECTS.filter((o) => rec(d, "V1", o)).map((o) => {
    const r = rec(d, "V1", o)!;
    const no = rec(d, "V4", o);
    return `${o}: V1 covers ${pct(r.coverage_3mm)} in ${minTxt(r.mission_min)}` + (no ? `, rovers without the crane (V4) cover ${pct(no.coverage_3mm)}` : "");
  });
  const dd = sharedObjects(d, ["V1", "V3"]).map(
    (o) => `${o}: ${pct(rec(d, "V1", o)!.coverage_3mm)} with rovers (V1), ${pct(rec(d, "V3", o)!.coverage_3mm)} without (V3)`,
  );
  const e: string[] = [];
  for (const o of OBJECTS) {
    const parts = ["V1", "V3", "V4", "V7"].filter((v) => rec(d, v, o)).map((v) => {
      const r = rec(d, v, o)!;
      return `${v} ${pct(r.coverage_3mm)} in ${minTxt(r.mission_min)} for ${money(d.variants[v].cost_usd)}`;
    });
    if (parts.length > 1) e.push(`${o}: ${join(parts)}`);
  }
  const f = OBJECTS.filter((o) => rec(d, "V1", o) && isNum(rec(d, "V1", o)!.observable_pct)).map((o) => {
    const r = rec(d, "V1", o)!;
    return `${o}: ${pct(r.coverage_3mm)} of the surface at 3 mm, ${pct(r.observable_pct)} of the part a scanner can see`;
  });
  return (
    <ol className="rat-why">
      <li>
        <h3>The 3 mm rule makes per-point position error the bottleneck</h3>
        <p>A scanner can measure a point to well under a millimetre, but the point only counts if the scanner&apos;s own position is also known to that level. The comparison case {d.baseline_comparison.variant} is: {d.baseline_comparison.title.charAt(0).toLowerCase() + d.baseline_comparison.title.slice(1)}. {d.baseline_comparison.why_shown}</p>
        <Figures lines={a} />
      </li>
      <li>
        <h3>Scans that find their own position from free survey spheres stay under 1 mm</h3>
        <p>Every scan sees passive survey spheres fixed to the hangar and resects its position from them. The spheres cost little and need no power. No point depends on wheel odometry or crane encoders.</p>
        <Figures lines={b} />
      </li>
      <li>
        <h3>The existing crane gives overhead reach at no cost, and three scanners on one beam remove it as the time bottleneck</h3>
        <p>The crane is already in the hangar, so roofs, crowns and wing tops cost only an automation retrofit. One scanner on the hook makes the crane the slowest unit. Three scanners 0.6 m apart split each stop into opposite arcs.</p>
        <Figures lines={c} />
      </li>
      <li>
        <h3>Rovers handle sides, undersides and small parts</h3>
        <p>Rovers alternate a 1.6 m mast and a 0.65 m low mount, so half of them can drive under the object and look up. Small parts on the floor are in reach of rovers alone.</p>
        <Figures lines={dd} />
      </li>
      <li>
        <h3>Coverage per mission minute and per dollar against V3, V4 and V7</h3>
        <p>The catwalk cluster (V3), the rover swarm (V4) and the fixed grid (V7) are each cheaper or faster in one respect. The charts below plot all three trades.</p>
        <Figures lines={e} />
      </li>
      <li>
        <h3>The remaining gap, and what comes next</h3>
        <p>Faces closer than about 0.6 m to the floor are out of reach of every scanner mount in the final fleet. The next phase option is mirror carts, which add no perception sensor and reach those faces (see option 2). It is an estimate and is not built.</p>
        <Figures lines={f} />
      </li>
    </ol>
  );
}

function Summary({ d }: { d: Data }) {
  const o = d.options.find((x) => x.status === "final");
  const v = o?.variant ? d.variants[o.variant] : undefined;
  if (!o || !v) return null;
  const pct = (x: number | null) => (x == null ? "n/a" : `${(x * 100).toFixed(1)}%`);
  return (
    <section className="rat-sum" aria-labelledby="rat-sum">
      <span className="rat-final-tag">Final decision</span>
      <h2 id="rat-sum">The system we built and submitted</h2>
      <p><b>{o.title}.</b> {o.idea}</p>
      <div className="rat-sum-tiles">
        {v.cost_usd != null && <div><b>${Math.round(v.cost_usd).toLocaleString("en-US")}</b><span>Hardware (BOM total)</span></div>}
        {v.sensors != null && <div><b>{v.sensors} of 20</b><span>Perception sensors</span></div>}
        {Object.entries(v.results).map(([k, r]) => (
          <div key={k}><b>{pct(r.coverage_3mm)}</b><span>{k}: true coverage within 3 mm, {r.mission_min ?? "n/a"} min mission</span></div>
        ))}
      </div>
      <ul className="rat-decisions">
        <li><b>Track the sensor, not the robot.</b> Every scan finds its own position from passive survey spheres, so rover drift does not reach the point cloud.</li>
        <li><b>Use the crane that is already there.</b> The hangar crane carries the scanners that cover the top of the object. Only the retrofit is priced.</li>
        <li><b>Low and high rovers.</b> Half the rovers carry a low mount and drive under the object to look up.</li>
        <li><b>Passive targets, no extra sensors.</b> Survey spheres need no power and do not count toward the limit of 20.</li>
      </ul>
      <p className="rat-note">How to read this page: the ten options are ranked best first, the table compares the variants we actually simulated, and the last sections explain the choice. Figures come from stored runs, scored after each run.</p>
    </section>
  );
}

export default function Rationale() {
  const { data, error } = useData();
  return (
    <div className="rat" role="document">
      <div className="rat-main">
        <section className="rat-intro">
          <h1 className="rat-title">Design rationale</h1>
          <span className="eyebrow">What this tab is for</span>
          <p className="rat-purpose">This tab explains the hardware choice. It shows the final fleet first, then the ten options we weighed, the runs that compare them, and why the others lost.</p>
          <p>A ground-truth point counts as covered only if an output point lies within 3 mm of it, so the position error of each individual point decides everything.</p>
          <p>Below are ten sensor and carrier options in rank order, the measured comparison between the variants we simulated, and the reasons the final fleet looks the way it does.</p>
        </section>
        {error && <p className="err">Could not load the rationale data ({error}).</p>}
        {!data && !error && <p className="rat-note">Loading...</p>}
        {data && (
          <>
            <Summary d={data} />
            <section aria-labelledby="rat-opts">
              <h2 id="rat-opts">The ten options, best first (number 1 is the final choice)</h2>
              <div className="rat-grid">{data.options.map((o) => <Card key={o.id} o={o} />)}</div>
            </section>
            <section aria-labelledby="rat-cmp">
              <h2 id="rat-cmp">Measured comparison</h2>
              <p className="rat-note">Every number here comes from a finished run, read from its stored report, evaluation and audit files.</p>
              <CompareTable d={data} />
            </section>
            <HeadCount d={data} />
            <section aria-labelledby="rat-charts">
              <h2 id="rat-charts">Charts</h2>
              <div className="rat-charts">
                {data.charts.map((c) => (
                  <img key={c.file} src={c.src} alt={c.title} loading={CAPTURE ? "eager" : "lazy"} width={400} height={320} />
                ))}
              </div>
            </section>
            <section aria-labelledby="rat-why">
              <h2 id="rat-why">Why the final fleet</h2>
              <WhyFinal d={data} />
            </section>
            <section aria-labelledby="rat-also">
              <h2 id="rat-also">Also considered</h2>
              <ul className="rat-also">
                {data.also_considered.map((a) => (
                  <li key={a.title}><b>{a.title}.</b> {a.reason}</li>
                ))}
              </ul>
            </section>
            <footer className="rat-foot">Data generated {data.generated}.</footer>
          </>
        )}
      </div>
    </div>
  );
}
