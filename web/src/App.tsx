import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";
import { modeLabel } from "./derive";
import { Logo } from "./Icons";
import Mission from "./Mission";
import { CAPTURE } from "./capture";
import { PRESENT } from "./present";
import { loadFromFiles, loadFromUrl, useStore } from "./store";

const Rationale = lazy(() => import("./Rationale"));
const Evidence = lazy(() => import("./Evidence"));
const Review = lazy(() => import("./Review"));
const Inspection = lazy(() => import("./Inspection"));
const CaptureOverlay = lazy(() => import("./CaptureOverlay"));

export type Tab = "mission" | "inspection" | "evidence" | "review" | "design";
const TABS: [Tab, string][] = [
  ["mission", "Mission"],
  ["inspection", "Inspection"],
  ["evidence", "Evidence"],
  ["review", "Review"],
  ["design", "Design"],
];

function tabFromHash(): Tab {
  const h = window.location.hash.replace(/^#\/?/, "").replace(/\/+$/, "").split(/[/?]/)[0];
  if (h === "rationale" || h === "design") return "design";
  if (h === "inspection" || h === "evidence" || h === "review") return h;
  return "mission";
}

function useTab(): Tab {
  const [tab, setTab] = useState<Tab>(tabFromHash);
  useEffect(() => {
    const on = () => setTab(tabFromHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return tab;
}

function BrandBar({ tab }: { tab: Tab }) {
  const mode = useStore((s) => s.mode);
  const run = useStore((s) => s.run);
  const loading = useStore((s) => s.loading);
  const pill = loading ? "Loading" : run ? modeLabel(mode) : "No run loaded";
  return (
    <header className="bar">
      <a className="brand" href="#/mission" aria-label="HangarScan, mission view">
        <Logo size={46} />
        <span>HangarScan</span>
      </a>
      <span className="byline" title="GMR Hangar Scan Challenge submission">Will Welsh<small>GMR Hangar Scan Challenge, ID F6RMWX</small></span>
      <nav className="tabs" aria-label="Views">
        {TABS.map(([k, l]) => (
          <a key={k} href={`#/${k}`} className={tab === k ? "on" : ""} aria-current={tab === k ? "page" : undefined}>
            {l}
          </a>
        ))}
      </nav>
      <span className={`mode ${mode}`} title="Where this run comes from">{pill}</span>
    </header>
  );
}

export default function App() {
  const tab = useTab();
  const error = useStore((s) => s.error);
  const run = useStore((s) => s.run);
  const loading = useStore((s) => s.loading);
  const [drag, setDrag] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (useStore.getState().run) return;
    const q = new URLSearchParams(window.location.search).get("run");
    if (q) {
      void loadFromUrl(q, q);
      return;
    }
    // no ?run=: open the first featured run bundled with the site, else the synthetic sample
    void fetch("./featured/index.json")
      .then(async (r) => (r.ok && /json/.test(r.headers.get("content-type") ?? "") ? r.json() : null))
      .catch(() => null)
      .then((idx) => {
        const first = Array.isArray(idx?.runs) ? idx.runs.find((x: { run?: unknown }) => typeof x?.run === "string") : null;
        if (first) void loadFromUrl(first.run, String(first.name ?? first.run));
        else void loadFromUrl("./sample/", "sample run (synthetic)");
      });
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el?.tagName === "INPUT" && (el as HTMLInputElement).type !== "range") return;
      if (el?.tagName === "SELECT" || el?.tagName === "TEXTAREA") return;
      if (e.code === "Space" && (tabFromHash() === "mission" || tabFromHash() === "review")) {
        e.preventDefault();
        const st = useStore.getState();
        st.setPlaying(!st.playing);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    // record-ready view: start each loaded run at 100x on the Mission tab, once
    if (!PRESENT || !run || tab !== "mission") return;
    const st = useStore.getState();
    st.setSpeed(100);
    st.setPlaying(true);
  }, [run, tab]);

  useEffect(() => {
    // pause playback when leaving the views that show it
    if (tab !== "mission" && tab !== "review") useStore.getState().setPlaying(false);
  }, [tab]);

  const onDrop = useCallback((e: React.DragEvent) => {
    e.preventDefault();
    setDrag(false);
    void loadFromFiles([...e.dataTransfer.files]);
  }, []);

  let body: React.ReactNode;
  if (tab === "design") body = <Rationale />;
  else if (!run) {
    body = (
      <div className="empty">
        {loading ? (
          <p>Loading run...</p>
        ) : (
          <div className="empty-card">
            <h2>{error ? "Could not load the run" : "Load a run"}</h2>
            {error && <p className="err">{error}</p>}
            <p>Drop <code>replay.json</code>, <code>report.json</code> and <code>object_preview.ply</code> here, or open a run folder with <code>?run=&lt;folder url&gt;</code>.</p>
            <button className="smallbtn" onClick={() => fileRef.current?.click()}>Open run files</button>
          </div>
        )}
      </div>
    );
  } else if (tab === "mission") body = <Mission run={run} onOpenFiles={() => fileRef.current?.click()} />;
  else if (tab === "evidence") body = <Evidence run={run} />;
  else if (tab === "review") body = <Review run={run} />;
  else body = <Inspection run={run} />;

  return (
    <div
      className={`shell tab-${tab}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={(e) => { if (e.currentTarget === e.target) setDrag(false); }}
      onDrop={onDrop}
    >
      <BrandBar tab={tab} />
      <main className="main" id="main">
        <Suspense fallback={<div className="empty"><p>Loading view...</p></div>}>{body}</Suspense>
      </main>
      <input ref={fileRef} type="file" multiple accept=".json,.ply" hidden onChange={(e) => e.target.files && void loadFromFiles([...e.target.files])} />
      {drag && <div className="drop-overlay">Drop replay.json, report.json and a preview PLY</div>}
      {CAPTURE && (
        <Suspense fallback={null}>
          <CaptureOverlay />
        </Suspense>
      )}
    </div>
  );
}
