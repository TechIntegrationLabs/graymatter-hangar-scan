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

function BrandBar({ tab, picker }: { tab: Tab; picker: React.ReactNode }) {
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
      {picker}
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

  const [scanChoices, setScanChoices] = useState<{ run: string; name: string }[]>([]);
  const requested = new URLSearchParams(window.location.search).get("run");

  useEffect(() => {
    let ended = false;
    // Private jobs are remembered only in the browser that opened them on loopback.
    const isLocal = ["127.0.0.1", "localhost", "[::1]"].includes(window.location.hostname);
    const jobPattern = /^\/runs\/[a-f0-9]{16}\/?$/;
    let local: string[] = [];
    if (isLocal) {
      try {
        const saved: unknown = JSON.parse(localStorage.getItem("hangarscan.local-runs") ?? "[]");
        if (Array.isArray(saved)) local = saved.filter((p): p is string => typeof p === "string" && jobPattern.test(p));
        if (requested && jobPattern.test(requested)) {
          local = Array.from(new Set([requested, ...local])).slice(0, 12);
          localStorage.setItem("hangarscan.local-runs", JSON.stringify(local));
        }
      } catch { /* Browser storage may be disabled. */ }
    }

    if (requested && !useStore.getState().run) void loadFromUrl(requested, requested);
    void fetch("./featured/index.json")
      .then(async (r) => (r.ok && /json/.test(r.headers.get("content-type") ?? "") ? r.json() : null))
      .catch(() => null)
      .then((idx) => {
        if (ended) return;
        const featured: { run: string; name: string }[] = [];
        if (Array.isArray(idx?.runs)) {
          for (const row of idx.runs) {
            if (typeof row?.run !== "string" || !/^\.\/featured\/[A-Za-z0-9_-]+\/$/.test(row.run)) continue;
            if (featured.some((entry) => entry.run === row.run)) continue;
            const slug = row.run.split("/")[2];
            const name = slug === "b787_final" ? "Boeing 787-10 · submitted run"
              : typeof row.name === "string" && row.name.trim() ? row.name.replace(/^vf_/, "").replace(/_/g, " ") : slug;
            featured.push({ run: row.run, name });
          }
        }
        const publicBoeing = { run: "open-public-boeing", name: "Boeing 787-10 · public replay" };
        const savedJobs = local.map((run) => ({ run, name: "Local scan · " + run.split("/")[2] }));
        setScanChoices([...(isLocal && !featured.some((scan) => scan.run === "./featured/b787_final/") ? [publicBoeing] : []),
          ...featured, ...savedJobs, { run: "start-new-scan", name: "Start a new scan…" }]);
        if (!requested && !useStore.getState().run) {
          const first = featured[0];
          if (first) void loadFromUrl(first.run, first.name);
          else void loadFromUrl("./sample/", "sample run (synthetic)");
        }
      });
    return () => { ended = true; };
  }, [requested]);

  const choice = requested ?? scanChoices.find(({ run }) => run.startsWith("./featured/"))?.run ?? "";
  const picker = scanChoices.length > 0 ? (
    <select aria-label="Choose a scan" title="Choose a scan" value={scanChoices.some(({ run }) => run === choice) ? choice : ""}
      style={{ maxWidth: "min(180px, 36vw)", colorScheme: "dark" }}
      onChange={(e) => {
        const value = e.currentTarget.value;
        if (!scanChoices.some(({ run }) => run === value)) return;
        if (value === "start-new-scan") { window.location.assign("/upload"); return; }
        if (value === "open-public-boeing") { window.location.assign("https://hangar-scan-eight.vercel.app/"); return; }
        const url = new URL(window.location.href);
        url.searchParams.set("run", value);
        url.hash = "/mission";
        window.location.assign(url.href);
      }}>
      <option value="" disabled>Choose a scan</option>
      {scanChoices.map(({ run, name }) => <option key={run} value={run}>{name}</option>)}
    </select>
  ) : null;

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
      <BrandBar tab={tab} picker={picker} />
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
