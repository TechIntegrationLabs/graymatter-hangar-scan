import { Suspense, lazy } from "react";
import { captureCount, collisionCount, fmtDur, fmtInt, isNum, objectName, outputPoints, sensorsUsed, stationCount } from "./derive";
import { Icon, type IconName } from "./Icons";
import type { Run } from "./model";
import Transport from "./Transport";
import { PRESENT } from "./present";
import { useStore, type CamPreset, type Layers, type RoofMode } from "./store";

const Scene = lazy(() => import("./Scene"));

export function Measure({ icon, value, label, tone, hint }: { icon: IconName; value: string; label: string; tone?: "ok" | "warn"; hint?: string }) {
  return (
    <div className={`measure ${tone ?? ""}`} title={hint}>
      <Icon name={icon} size={26} />
      <div>
        <strong>{value}</strong>
        <small>{label}</small>
      </div>
    </div>
  );
}

export function Switch({ label, k }: { label: string; k: keyof Layers }) {
  const on = useStore((s) => s.layers[k]);
  const toggle = useStore((s) => s.toggleLayer);
  return (
    <button className="switch" aria-pressed={on} onClick={() => toggle(k)}>
      <span>{label}</span>
      <i aria-hidden="true" />
    </button>
  );
}

const ROOF_NEXT: Record<RoofMode, RoofMode> = { cutaway: "roof-off", "roof-off": "full", full: "cutaway" };
const ROOF_LABEL: Record<RoofMode, string> = { cutaway: "Cutaway walls", "roof-off": "Roof off", full: "Closed hangar" };

export function ToolRail({ run }: { run: Run }) {
  const preset = useStore((s) => s.camPreset);
  const setCam = useStore((s) => s.setCam);
  const roof = useStore((s) => s.roofMode);
  const colorBy = useStore((s) => s.colorBy);
  const follow = useStore((s) => s.followUnit);
  const cloud = useStore((s) => s.cloud);
  const set = useStore((s) => s.set);
  const tracked = run.units.filter((u) => run.tracks[u.id]);
  const cam = (p: CamPreset) => () => setCam(p);
  const nextFollow = () => {
    if (!tracked.length) return;
    const i = tracked.findIndex((u) => u.id === follow);
    const next = preset === "follow" ? tracked[(i + 1) % tracked.length] : tracked[Math.max(i, 0)];
    set({ followUnit: next.id });
    setCam("follow");
  };
  const items: { icon: IconName; label: string; on: boolean; onClick: () => void; disabled?: boolean }[] = [
    { icon: "home", label: "Hangar overview", on: preset === "overview", onClick: cam("overview") },
    { icon: "cube", label: "Frame the object", on: preset === "object", onClick: cam("object"), disabled: !cloud },
    { icon: "top", label: "Top view", on: preset === "top", onClick: cam("top") },
    { icon: "follow", label: follow && preset === "follow" ? `Following ${follow}, click for the next unit` : "Follow a unit", on: preset === "follow", onClick: nextFollow, disabled: !tracked.length },
    { icon: "hangar", label: `${ROOF_LABEL[roof]}, click to change`, on: roof !== "full", onClick: () => set({ roofMode: ROOF_NEXT[roof] }) },
    { icon: "palette", label: colorBy === "sensor" ? "Points coloured by unit, click for height" : "Points coloured by height, click for unit", on: colorBy === "height", onClick: () => set({ colorBy: colorBy === "sensor" ? "height" : "sensor" }) },
  ];
  return (
    <div className="tools" role="toolbar" aria-label="Camera and view">
      {items.map((b) => (
        <button key={b.icon} className={b.on ? "on" : ""} onClick={b.onClick} disabled={b.disabled} title={b.label} aria-label={b.label} aria-pressed={b.on}>
          <Icon name={b.icon} size={21} />
        </button>
      ))}
    </div>
  );
}

export function UnitChips({ run }: { run: Run }) {
  const follow = useStore((s) => s.followUnit);
  const preset = useStore((s) => s.camPreset);
  const set = useStore((s) => s.set);
  const setCam = useStore((s) => s.setCam);
  return (
    <div className="unit-chips" role="group" aria-label="Fleet, click to follow">
      {run.units.map((u) => (
        <button key={u.id} className={preset === "follow" && follow === u.id ? "on" : ""} onClick={() => { set({ followUnit: u.id }); setCam("follow"); }} title={`${u.product ?? u.kind}. Click to follow.`}>
          <i style={{ background: u.color }} className={u.kind} />
          {u.id}
          {u.kind === "crane" && u.sensors.length > 1 && <small>{u.sensors.length} heads</small>}
        </button>
      ))}
    </div>
  );
}

export default function Mission({ run, onOpenFiles }: { run: Run; onOpenFiles: () => void }) {
  const report = useStore((s) => s.report);
  const extras = useStore((s) => s.extras);
  const mode = useStore((s) => s.mode);
  const cloudNote = useStore((s) => s.cloudNote);
  const out = outputPoints(report, extras);
  const sensors = sensorsUsed(report);
  const coll = collisionCount(report, run);
  const wall = report?.wall_clock_s;
  const eyebrow = mode === "sample" ? "Sample replay, synthetic data" : mode === "local" ? "Replay from local files" : "Recorded mission";

  return (
    <div className={`ws mission${PRESENT ? " present" : ""}`}>
      <section className="viewport" aria-label="3D replay">
        <Suspense fallback={<div className="empty"><p>Loading 3D scene...</p></div>}>
          <Scene run={run} />
        </Suspense>
        <div className="heading">
          <h1>{objectName(report, run)}</h1>
          <span className="eyebrow">{eyebrow}</span>
        </div>
        <ToolRail run={run} />
        <UnitChips run={run} />
        {!PRESENT && cloudNote && <div className="cloud-note" role="status">{cloudNote}</div>}
        {!PRESENT && <div className="footnote">Drag to orbit, scroll to zoom, space to play</div>}
      </section>

      <aside className="rail" aria-label="Mission summary">
        <h2>Mission summary</h2>
        <div className="stats">
          <Measure icon="layers" value={fmtInt(out.v)} label="Output points" hint={out.source ? `From ${out.source}` : "Not available for this run"} />
          <Measure icon="clock" value={fmtDur(report?.mission_time_s ?? run.duration)} label="Simulated mission time" hint="report.json mission_time_s" />
          <Measure icon="wall" value={isNum(wall) ? fmtDur(wall) : "n/a"} label="Wall-clock time" hint="report.json wall_clock_s: real time for simulation, control, evaluation and audit" />
          <Measure icon="station" value={`${fmtInt(stationCount(report, run))} / ${fmtInt(captureCount(report, run))}`} label="Stations / captures" />
          <Measure icon="scanner" value={sensors ? `${sensors.length} of 20` : "n/a"} label="Scanners used (limit 20)" />
          <Measure icon={coll ? "warn" : "check"} value={coll === null ? "n/a" : String(coll)} label="Collisions" tone={coll ? "warn" : "ok"} />
        </div>
        <h2>Layers</h2>
        <div className="switches">
          <Switch label="Point cloud" k="cloud" />
          <Switch label="Hangar" k="hangar" />
          <Switch label="Robots" k="robots" />
          <Switch label="Scan windows" k="fov" />
          <Switch label="Survey targets" k="targets" />
          <Switch label="Stations" k="stations" />
          <Switch label="Driven trails" k="trail" />
          <Switch label="Planned paths" k="planned" />
          <Switch label="Collisions" k="collisions" />
          <Switch label="Floor grid" k="grid" />
        </div>
        <div className="actionrow">
          <a className="smallbtn" href="#/design">Design rationale</a>
          <button className="smallbtn" onClick={onOpenFiles}>Open run files</button>
          <a className="smallbtn" href="/upload">Scan an STL</a>
        </div>
      </aside>

      <div className="bottom">
        <Transport run={run} />
      </div>
    </div>
  );
}
