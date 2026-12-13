import { useMemo, useState } from "react";
import { fmtClock, type Report, type Run } from "./model";
import { SENSOR_COLORS } from "./Overlays";
import { useStore, type ColorBy, type Layers, type RoofMode } from "./store";

// ---- tolerant report readers
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
const isNum = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const pct = (v: unknown, d = 1) => (isNum(v) ? `${(v * 100).toFixed(d)} %` : "n/a");
const mm = (v: unknown) => (isNum(v) ? `${v.toFixed(2)} mm` : "n/a");

function dur(sec: unknown): string {
  if (!isNum(sec)) return "n/a";
  return `${fmtClock(sec)} (${Math.round(sec).toLocaleString()} s)`;
}

function estFraction(r: Report | null): number | null {
  const v: Any = r?.coverage_estimated?.values;
  if (!v) return null;
  const c = [v?.estimated_coverage?.estimated_fraction, v?.estimated_fraction, v?.estimated_coverage_3mm, v?.coverage_estimated];
  return c.find(isNum) ?? null;
}

function sensorsText(s: unknown): string {
  if (Array.isArray(s)) return s.length ? `${s.length} (${s.map((x) => (typeof x === "object" ? JSON.stringify(x) : String(x))).join(", ")})` : "0";
  if (isNum(s)) return String(s);
  if (s && typeof s === "object") return `${Object.keys(s).length} (${Object.keys(s).join(", ")})`;
  return "n/a";
}

function Row({ k, v, tone }: { k: string; v: string; tone?: "ok" | "bad" | "dim" }) {
  return (
    <div className="row">
      <span className="k">{k}</span>
      <span className={`v ${tone ?? ""}`}>{v}</span>
    </div>
  );
}

function Section({ title, children, defaultOpen = true }: { title: string; children: React.ReactNode; defaultOpen?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="sec">
      <button className="sec-h" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span>{title}</span>
        <span className={`chev ${open ? "open" : ""}`} aria-hidden="true" />
      </button>
      {open && <div className="sec-b">{children}</div>}
    </section>
  );
}

function Toggle({ label, k, swatch }: { label: string; k: keyof Layers; swatch?: string }) {
  const on = useStore((s) => s.layers[k]);
  const toggle = useStore((s) => s.toggleLayer);
  return (
    <label className={`tog ${on ? "on" : ""}`}>
      <input type="checkbox" checked={on} onChange={() => toggle(k)} />
      <span className="box" />
      {swatch && <i className="sw" style={{ background: swatch }} />}
      <span>{label}</span>
    </label>
  );
}

export default function Panel({ run, report }: { run: Run; report: Report | null }) {
  const open = useStore((s) => s.panelOpen);
  const set = useStore((s) => s.set);
  const seek = useStore((s) => s.seek);
  const uiTime = useStore((s) => s.uiTime);
  const cloud = useStore((s) => s.cloud);
  const warnings = useStore((s) => s.warnings);
  const roofMode = useStore((s) => s.roofMode);
  const colorBy = useStore((s) => s.colorBy);
  const pointSize = useStore((s) => s.pointSize);
  const sel = useStore((s) => s.selectedCollision);
  const [filter, setFilter] = useState<"all" | "capture" | "station" | "collision">("all");

  const tm = report?.true_metrics;
  const cov: Any = tm?.coverage ?? null;
  const acc: Any = tm?.accuracy ?? null;
  const collCount = isNum(report?.collisions?.count) ? report!.collisions!.count! : run.collisions.length;
  const audit = report?.audit_pass;

  const events = useMemo(() => run.events.filter((e) => filter === "all" || e.kind === filter), [run, filter]);
  let current = -1;
  for (let i = 0; i < events.length; i++) if (events[i].t <= uiTime) current = i;
  const shown = events.slice(0, 800);

  return (
    <aside className={`panel ${open ? "open" : "closed"}`} aria-label="Run details">
      <button className="sheet-handle" onClick={() => set({ panelOpen: !open })} aria-label={open ? "Collapse panel" : "Expand panel"}>
        <span className="grip" />
        <span className="sheet-title">{open ? "Hide details" : "Run details"}</span>
      </button>
      <div className="panel-scroll">
        <Section title="Run summary">
          <Row k="Run" v={report?.run_id ?? run.name ?? "n/a"} />
          <Row k="Object" v={report?.object ?? "n/a"} />
          <Row k="Mission time (simulated)" v={dur(report?.mission_time_s ?? run.duration)} />
          <Row k="Wall-clock time" v={dur(report?.wall_clock_s)} />
          <Row k="Sensors used" v={sensorsText(report?.sensors_used)} />
          <Row k="Collisions" v={String(collCount)} tone={collCount > 0 ? "bad" : "ok"} />
          <Row k="Provenance audit" v={audit === true ? "pass" : audit === false ? "FAIL" : "n/a"} tone={audit === true ? "ok" : audit === false ? "bad" : "dim"} />
          <div className="metric-group">
            <div className="mg-h">Coverage <em>estimated by controller</em></div>
            <Row k="Estimated coverage" v={pct(estFraction(report))} />
          </div>
          <div className="metric-group">
            <div className="mg-h">Ground truth <em>evaluated after run</em></div>
            <Row k="True coverage @ 3 mm" v={pct(cov?.["3mm"], 2)} />
            <Row k="True coverage @ 100 mm" v={pct(cov?.["100mm"], 2)} />
            <Row k="RMS 3 to 100 mm" v={mm(acc?.rms_3_100mm_mm)} />
            <Row k="RMS 0 to 100 mm" v={mm(acc?.rms_0_100mm_mm)} />
          </div>
          {warnings.length > 0 && (
            <ul className="warns">
              {warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          )}
        </Section>

        <Section title="Layers">
          <div className="tog-grid">
            <Toggle label="Hangar" k="hangar" />
            <Toggle label="Floor grid" k="grid" />
            <Toggle label="Survey spheres" k="targets" swatch="#22d3ee" />
            <Toggle label="Point cloud" k="cloud" />
            <Toggle label="Robots" k="robots" />
            <Toggle label="Executed trail" k="trail" swatch="#22d3ee" />
            <Toggle label="Planned paths" k="planned" swatch="#f59e0b" />
            <Toggle label="Stations" k="stations" swatch="#22c55e" />
            <Toggle label="Scan FOV wedge" k="fov" swatch="#67e8f9" />
            <Toggle label="Collisions" k="collisions" swatch="#ef4444" />
          </div>
          <div className="ctl">
            <span className="k">Hangar cutaway</span>
            <div className="seg" role="group" aria-label="Hangar cutaway">
              {([["full", "Closed"], ["roof-off", "No roof"], ["cutaway", "Cutaway"]] as [RoofMode, string][]).map(([m, l]) => (
                <button key={m} className={roofMode === m ? "on" : ""} onClick={() => set({ roofMode: m })}>{l}</button>
              ))}
            </div>
          </div>
          <div className="ctl">
            <span className="k">Colour points by</span>
            <div className="seg" role="group" aria-label="Colour points by">
              {([["sensor", "Sensor"], ["height", "Height"]] as [ColorBy, string][]).map(([m, l]) => (
                <button key={m} className={colorBy === m ? "on" : ""} onClick={() => set({ colorBy: m })}>{l}</button>
              ))}
            </div>
          </div>
          <div className="ctl">
            <label className="k" htmlFor="psize">Point size <span className="dim">{(pointSize * 100).toFixed(1)} cm</span></label>
            <input id="psize" type="range" min={0.005} max={0.25} step={0.005} value={pointSize} onChange={(e) => set({ pointSize: parseFloat(e.target.value) })} />
          </div>
          <div className="dim small">{cloud ? `${cloud.n.toLocaleString()} preview points` : "No point cloud loaded"}</div>
        </Section>

        <Section title="Legend" defaultOpen={false}>
          <ul className="legend">
            <li><i className="sw" style={{ background: "#22d3ee" }} />Executed trail (true pose)</li>
            <li><i className="sw dashed" />Planned path (controller)</li>
            <li><i className="sw" style={{ background: "#22c55e" }} />Station (localised)</li>
            <li><i className="sw wedge" />Scan window (az x el, 6 m)</li>
            <li><i className="sw" style={{ background: "#ef4444" }} />Collision</li>
            <li><i className="sw ring" />Survey sphere (marker enlarged)</li>
            {cloud && cloud.sensors.map((s) => (
              <li key={s}><i className="sw" style={{ background: SENSOR_COLORS[s % SENSOR_COLORS.length] }} />Points from sensor {s}</li>
            ))}
          </ul>
          <p className="note">Leica RTC scanner: proxy model (datasheet dimensions). Rover: AgileX Ranger Mini 3.0 from the manufacturer URDF.</p>
        </Section>

        <Section title={`Collisions (${run.collisions.length})`}>
          {run.collisions.length === 0 && <div className="dim small">None recorded.</div>}
          {run.collisions.map((c) => (
            <button key={c.id} className={`item coll ${sel === c.id ? "sel" : ""}`} onClick={() => { seek(c.t); set({ selectedCollision: c.id }); }}>
              <span className="t">{fmtClock(c.t)}</span>
              <span className="txt">{c.a} vs {c.b}{c.message ? `, ${c.message}` : ""}</span>
            </button>
          ))}
        </Section>

        <Section title={`Event log (${events.length})`}>
          <div className="seg small-seg" role="group" aria-label="Event filter">
            {(["all", "capture", "station", "collision"] as const).map((f) => (
              <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>{f}</button>
            ))}
          </div>
          <div className="log">
            {shown.map((e, i) => (
              <button
                key={i}
                className={`item ${e.kind} ${i === current ? "cur" : ""} ${e.t > uiTime ? "future" : ""}`}
                onClick={() => { seek(e.t); if (e.kind === "collision" && e.ref !== undefined) set({ selectedCollision: e.ref }); }}
              >
                <span className="t">{fmtClock(e.t)}</span>
                <span className="txt">{e.text}</span>
              </button>
            ))}
            {events.length > shown.length && <div className="dim small">Showing first {shown.length} of {events.length}.</div>}
            {events.length === 0 && <div className="dim small">No events.</div>}
          </div>
        </Section>
      </div>
    </aside>
  );
}

