import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fmtClock, type Run } from "./model";
import Panel from "./Panel";
import Rationale from "./Rationale";
import { SPEEDS, loadFromFiles, loadFromUrl, useStore, type CamPreset } from "./store";

const Scene = lazy(() => import("./Scene"));

function Icon({ d }: { d: string }) {
  return (
    <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden="true">
      <path d={d} fill="currentColor" />
    </svg>
  );
}
const PLAY = "M8 5v14l11-7z";
const PAUSE = "M6 5h4v14H6zM14 5h4v14h-4z";
const NEXT = "M6 6l8.5 6L6 18zM16 6h2v12h-2z";
const PREV = "M18 6l-8.5 6L18 18zM6 6h2v12H6z";

function Timeline() {
  const run = useStore((s) => s.run)!;
  const playing = useStore((s) => s.playing);
  const speed = useStore((s) => s.speed);
  const uiTime = useStore((s) => s.uiTime);
  const { setPlaying, setSpeed, seek } = useStore.getState();

  const marks = useMemo(
    () =>
      run.events
        .filter((e) => e.kind === "capture" || e.kind === "collision" || e.kind === "station")
        .map((e) => ({
          f: e.t / run.duration,
          kind: e.kind,
          color: e.kind === "collision" ? "#ef4444" : run.units.find((u) => u.id === e.unit)?.color ?? "#3b82f6",
        })),
    [run],
  );
  const jump = (dir: 1 | -1) => {
    const t = useStore.getState().uiTime;
    const pts = run.events.filter((e) => e.kind !== "path").map((e) => e.t);
    if (dir === 1) {
      const n = pts.find((x) => x > t + 0.5);
      seek(n ?? run.duration);
    } else {
      const p = [...pts].reverse().find((x) => x < t - 0.5);
      seek(p ?? 0);
    }
  };

  return (
    <div className="timeline" role="group" aria-label="Playback">
      <div className="tl-row">
        <button className="btn round primary" onClick={() => setPlaying(!playing)} aria-label={playing ? "Pause" : "Play"}>
          <Icon d={playing ? PAUSE : PLAY} />
        </button>
        <button className="btn round" onClick={() => jump(-1)} aria-label="Previous event"><Icon d={PREV} /></button>
        <button className="btn round" onClick={() => jump(1)} aria-label="Jump to next event"><Icon d={NEXT} /></button>
        <div className="clock" aria-label="Mission clock">
          <b>{fmtClock(uiTime)}</b>
          <span> / {fmtClock(run.duration)}</span>
          <small>mission time</small>
        </div>
        <div className="seg speeds" role="group" aria-label="Playback speed">
          {SPEEDS.map((s) => (
            <button key={s} className={speed === s ? "on" : ""} onClick={() => setSpeed(s)}>{s}x</button>
          ))}
        </div>
      </div>
      <div className="scrub">
        <div className="marks" aria-hidden="true">
          {marks.map((m, i) => (
            <i key={i} className={m.kind} style={{ left: `${Math.min(100, Math.max(0, m.f * 100))}%`, background: m.color }} />
          ))}
        </div>
        <input type="range" min={0} max={run.duration} step={Math.max(run.duration / 5000, 0.01)} value={uiTime} onChange={(e) => seek(parseFloat(e.target.value))} aria-label="Timeline scrubber" />
      </div>
    </div>
  );
}

function shortProduct(p?: string): string {
  if (!p) return "";
  return p.split(" + ")[0].replace(/\s*\(.*?\)/g, "").trim();
}

function FleetLegend({ run }: { run: Run }) {
  const set = useStore((s) => s.set);
  const setCam = useStore((s) => s.setCam);
  const followUnit = useStore((s) => s.followUnit);
  return (
    <div className="fleet-legend" role="group" aria-label="Fleet legend">
      {run.units.map((u) => (
        <button
          key={u.id}
          className={`fl-item ${followUnit === u.id ? "on" : ""}`}
          onClick={() => { set({ followUnit: u.id }); setCam("follow"); }}
          title={`${u.product ?? u.kind}. Click to follow.`}
        >
          <i className={`fl-sw ${u.kind}`} style={{ background: u.color }} />
          <span className="fl-id">{u.id}</span>
          <span className="fl-prod">{shortProduct(u.product) || u.kind}</span>
          {u.kind === "crane" && u.sensors.length > 1 && <span className="fl-n">{u.sensors.length} scanners</span>}
        </button>
      ))}
    </div>
  );
}

function CamButtons() {
  const preset = useStore((s) => s.camPreset);
  const setCam = useStore((s) => s.setCam);
  const items: [CamPreset, string][] = [["overview", "Overview"], ["top", "Top"], ["follow", "Follow"]];
  return (
    <div className="seg cam" role="group" aria-label="Camera presets">
      {items.map(([k, l]) => (
        <button key={k} className={preset === k ? "on" : ""} onClick={() => setCam(k)}>{l}</button>
      ))}
    </div>
  );
}

function Viewer() {
  const run = useStore((s) => s.run);
  const report = useStore((s) => s.report);
  const loading = useStore((s) => s.loading);
  const error = useStore((s) => s.error);
  const source = useStore((s) => s.source);
  const panelOpen = useStore((s) => s.panelOpen);
  const cloudNote = useStore((s) => s.cloudNote);
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (useStore.getState().run) return; // coming back from the rationale page: keep the loaded run
    const q = new URLSearchParams(window.location.search).get("run");
    void loadFromUrl(q || "./sample/", q ? q : "sample run (synthetic)");
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "INPUT" && (e.target as HTMLInputElement).type !== "range") return;
      const st = useStore.getState();
      if (e.code === "Space") {
        e.preventDefault();
        st.setPlaying(!st.playing);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDrag(false);
    void loadFromFiles([...e.dataTransfer.files]);
  }, []);

  return (
    <div
      className={`app ${panelOpen ? "panel-open" : ""}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }}
      onDrop={onDrop}
    >
      <header className="topbar">
        <div className="brand">
          <span className="logo" aria-hidden="true" />
          <div>
            <h1>Hangar Scan Replay</h1>
            <p>{source || "no run loaded"}</p>
          </div>
        </div>
        <div className="top-actions">
          <input ref={fileRef} type="file" multiple accept=".json,.ply" hidden onChange={(e) => e.target.files && void loadFromFiles([...e.target.files])} />
          <a className="btn link-btn rat-link" href="#/rationale"><span className="long">Design rationale</span><span className="short">Rationale</span></a>
          <button className="btn open-files" onClick={() => fileRef.current?.click()}>Open run files</button>
          <a className="btn primary link-btn" href="/upload">Scan an STL</a>
        </div>
      </header>

      <main className="stage">
        {run && (
          <Suspense fallback={<div className="center-msg">Loading 3D scene...</div>}>
            <Scene run={run} />
          </Suspense>
        )}
        {run && <CamButtons />}
        {run && <FleetLegend run={run} />}
        {run && cloudNote && <div className="cloud-note" role="status">{cloudNote}</div>}
        {run && <Timeline />}
        {loading && <div className="center-msg">Loading run...</div>}
        {!run && !loading && (
          <div className="center-msg card">
            <h2>{error ? "Could not load the run" : "Load a run"}</h2>
            {error && <p className="err">{error}</p>}
            <p>Drop <code>replay.json</code>, <code>report.json</code> and <code>object_preview.ply</code> here, or open them with the button above. You can also host a run folder and use <code>?run=&lt;folder url&gt;</code>.</p>
          </div>
        )}
        {drag && <div className="drop-overlay">Drop replay.json, report.json, preview PLY</div>}
      </main>

      {run && <Panel run={run} report={report} />}
    </div>
  );
}

const isRationale = () => window.location.hash.replace(/\/+$/, "").startsWith("#/rationale");

export default function App() {
  const [rat, setRat] = useState(isRationale);
  useEffect(() => {
    const on = () => setRat(isRationale());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return rat ? <Rationale /> : <Viewer />;
}
