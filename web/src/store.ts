import { create } from "zustand";
import { buildRun, type Report, type Run } from "./model";
import { parsePly, type Cloud } from "./ply";

export type ColorBy = "sensor" | "height";
export type CamPreset = "overview" | "object" | "top" | "follow" | "free";
export type RoofMode = "full" | "roof-off" | "cutaway";

export const SPEEDS = [10, 25, 50, 100, 250, 500] as const;

/** Where the loaded run came from: a stored run folder, the bundled synthetic sample, or dropped files. */
export type RunMode = "recorded" | "sample" | "local";

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Any = any;
export interface RegionRow {
  region: string;
  n: number;
  cov: number;
}
/** Small post-run artifacts next to replay.json. Each is null when the run folder does not serve it. */
export interface Extras {
  metrics: Any | null; // eval/metrics.json
  curve: Any | null; // eval/coverage_curve.json
  regions: RegionRow[] | null; // eval/regions.csv
  audit: Any | null; // audit/audit.json
  exportStats: Any | null; // controller/export_stats.json
  loaded: boolean;
}
const NO_EXTRAS: Extras = { metrics: null, curve: null, regions: null, audit: null, exportStats: null, loaded: false };

/** Mutable, non reactive playback clock read every frame by the scene. */
export const clock = { t: 0 };

export interface Layers {
  hangar: boolean;
  grid: boolean;
  targets: boolean;
  cloud: boolean;
  planned: boolean;
  trail: boolean;
  stations: boolean;
  fov: boolean;
  collisions: boolean;
  robots: boolean;
}

interface State {
  run: Run | null;
  report: Report | null;
  cloud: Cloud | null;
  /** Why there is no cloud (shown as a visible note in the 3D view), null when a cloud is loaded. */
  cloudNote: string | null;
  source: string;
  /** Run folder URL (ends with /) when loaded from a URL, null for dropped files. */
  base: string | null;
  mode: RunMode;
  extras: Extras;
  loading: boolean;
  error: string | null;
  warnings: string[];

  playing: boolean;
  speed: number;
  uiTime: number;

  layers: Layers;
  roofMode: RoofMode;
  colorBy: ColorBy;
  pointSize: number;
  camPreset: CamPreset;
  camNonce: number;
  followUnit: string | null;
  panelOpen: boolean;
  selectedCollision: number | null;

  setRun: (run: Run, report: Report | null, cloud: Cloud | null, source: string, warnings: string[], cloudNote?: string | null) => void;
  setLoading: (b: boolean, error?: string | null) => void;
  setPlaying: (b: boolean) => void;
  setSpeed: (s: number) => void;
  seek: (t: number) => void;
  tickUi: (t: number) => void;
  toggleLayer: (k: keyof Layers) => void;
  set: (p: Partial<State>) => void;
  setCam: (c: CamPreset) => void;
}

export const useStore = create<State>((set, get) => ({
  run: null,
  report: null,
  cloud: null,
  cloudNote: null,
  source: "",
  base: null,
  mode: "sample",
  extras: NO_EXTRAS,
  loading: false,
  error: null,
  warnings: [],
  playing: false,
  speed: 100,
  uiTime: 0,
  layers: {
    hangar: true, grid: false, targets: true, cloud: true, planned: true,
    trail: true, stations: true, fov: true, collisions: true, robots: true,
  },
  roofMode: "cutaway",
  colorBy: "sensor",
  pointSize: 0.05,
  camPreset: "overview",
  camNonce: 0,
  followUnit: null,
  panelOpen: typeof window !== "undefined" ? window.innerWidth > 760 : true,
  selectedCollision: null,

  setRun: (run, report, cloud, source, warnings, cloudNote = null) => {
    clock.t = 0;
    set({ followUnit: null, run, report, cloud, cloudNote: cloud ? null : cloudNote ?? "preview cloud not available", source, warnings, loading: false, error: null, uiTime: 0, playing: false, selectedCollision: null });
  },
  setLoading: (loading, error = null) => set({ loading, error }),
  setPlaying: (playing) => {
    const { run } = get();
    if (playing && run && clock.t >= run.duration - 0.01) clock.t = 0;
    set({ playing });
  },
  setSpeed: (speed) => set({ speed }),
  seek: (t) => {
    const run = get().run;
    clock.t = Math.min(Math.max(0, t), run?.duration ?? 0);
    set({ uiTime: clock.t });
  },
  tickUi: (t) => set({ uiTime: t }),
  toggleLayer: (k) => set((s) => ({ layers: { ...s.layers, [k]: !s.layers[k] } })),
  set: (p) => set(p),
  setCam: (camPreset) => set((s) => ({ camPreset, camNonce: s.camNonce + 1 })),
}));

// ---------------------------------------------------------------- loading
async function fetchJson(url: string): Promise<unknown | null> {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    const txt = await r.text();
    if (txt.trim().startsWith("<")) return null; // SPA fallback html
    return JSON.parse(txt);
  } catch {
    return null;
  }
}

async function fetchText(url: string): Promise<string | null> {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    const txt = await r.text();
    if (txt.trim().startsWith("<")) return null;
    return txt;
  } catch {
    return null;
  }
}

function parseRegions(csv: string | null): RegionRow[] | null {
  if (!csv) return null;
  const lines = csv.trim().split(/\r?\n/);
  const head = lines.shift()?.split(",") ?? [];
  const ir = head.indexOf("region"), inn = head.indexOf("n_samples"), ic = head.indexOf("coverage_3mm");
  if (ir < 0 || ic < 0) return null;
  const rows = lines
    .map((l) => l.split(","))
    .map((c) => ({ region: c[ir], n: inn >= 0 ? Number(c[inn]) : NaN, cov: Number(c[ic]) }))
    .filter((r) => r.region && Number.isFinite(r.cov));
  return rows.length ? rows : null;
}

async function loadExtras(dir: string) {
  const [metrics, curve, regions, audit, exportStats] = await Promise.all([
    fetchJson(dir + "eval/metrics.json"),
    fetchJson(dir + "eval/coverage_curve.json"),
    fetchText(dir + "eval/regions.csv").then(parseRegions),
    fetchJson(dir + "audit/audit.json"),
    fetchJson(dir + "controller/export_stats.json"),
  ]);
  if (useStore.getState().base !== dir) return; // another run was loaded meanwhile
  useStore.setState({ extras: { metrics, curve, regions, audit, exportStats, loaded: true } });
}

async function fetchBuf(url: string): Promise<ArrayBuffer | null> {
  try {
    const r = await fetch(url);
    if (!r.ok) return null;
    const b = await r.arrayBuffer();
    if (b.byteLength < 4 || new TextDecoder().decode(new Uint8Array(b, 0, 3)) !== "ply") return null;
    return b;
  } catch {
    return null;
  }
}

export async function loadFromUrl(base: string, label?: string) {
  const st = useStore.getState();
  st.setLoading(true);
  const dir = base.endsWith("/") ? base : base + "/";
  const warnings: string[] = [];
  try {
    const [replay, report] = await Promise.all([fetchJson(dir + "replay.json"), fetchJson(dir + "report.json")]);
    if (!replay) throw new Error(`Could not load ${dir}replay.json`);
    if (!report) warnings.push("report.json missing: summary values show n/a.");
    let cloud: Cloud | null = null;
    let cloudNote: string | null = null;
    const cp = (replay as { cloud_preview?: string | null }).cloud_preview;
    const plyUrl = dir + (cp || "controller/object_preview.ply");
    const buf = await fetchBuf(plyUrl);
    if (buf) {
      try {
        cloud = parsePly(buf);
      } catch (e) {
        warnings.push(`Point cloud unreadable: ${(e as Error).message}`);
        cloudNote = "preview cloud not available (file could not be read)";
      }
    } else {
      warnings.push("No preview point cloud found.");
      cloudNote = `preview cloud not available (${cp || "controller/object_preview.ply"} was not served)`;
    }
    const run = buildRun(replay, report, label ?? dir);
    const sample = (report as { synthetic?: boolean } | null)?.synthetic === true || /(^|\/)sample\/$/.test(dir);
    useStore.setState({ base: dir, mode: sample ? "sample" : "recorded", extras: NO_EXTRAS });
    useStore.getState().setRun(run, report as Report | null, cloud, label ?? dir, [...warnings, ...run.notes], cloudNote);
    // the bundled synthetic sample ships only replay, report and preview: do not ask for eval or audit files
    if (sample) useStore.setState({ extras: { ...NO_EXTRAS, loaded: true } });
    else void loadExtras(dir);
  } catch (e) {
    useStore.getState().setLoading(false, (e as Error).message);
  }
}

export async function loadFromFiles(files: File[]) {
  const st = useStore.getState();
  st.setLoading(true);
  const warnings: string[] = [];
  try {
    let replay: unknown = null;
    let report: unknown = null;
    let cloud: Cloud | null = null;
    for (const f of files) {
      const n = f.name.toLowerCase();
      if (n.endsWith(".ply")) {
        try {
          cloud = parsePly(await f.arrayBuffer());
        } catch (e) {
          warnings.push(`${f.name}: ${(e as Error).message}`);
        }
      } else if (n.endsWith(".json")) {
        const j = JSON.parse(await f.text());
        if (n.includes("report")) report = j;
        else if (n.includes("replay") || j?.timeline || j?.version) replay = j;
        else if (!replay) replay = j;
      }
    }
    if (!replay) throw new Error("Drop a replay.json (optionally with report.json and a preview PLY).");
    if (!report) warnings.push("report.json not provided: summary values show n/a.");
    if (!cloud) warnings.push("No point cloud provided.");
    const run = buildRun(replay, report, files.map((f) => f.name).join(", "));
    useStore.setState({ base: null, mode: "local", extras: { ...NO_EXTRAS, loaded: true } });
    useStore.getState().setRun(run, report as Report | null, cloud, "local files", [...warnings, ...run.notes], "preview cloud not available (no PLY provided)");
  } catch (e) {
    useStore.getState().setLoading(false, (e as Error).message);
  }
}

// Test hook for headless screenshots (scripts/shot-v2.mjs): seek to an exact mission time.
if (typeof window !== "undefined") {
  (window as unknown as { __viewer: unknown }).__viewer = {
    seek: (t: number) => useStore.getState().seek(t),
    duration: () => useStore.getState().run?.duration ?? 0,
    ready: () => !!useStore.getState().run && !useStore.getState().loading,
    cloudLoaded: () => !!useStore.getState().cloud,
    setCam: (c: CamPreset) => useStore.getState().setCam(c),
    follow: (id: string) => { useStore.getState().set({ followUnit: id }); useStore.getState().setCam("follow"); },
  };
}
