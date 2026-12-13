import { create } from "zustand";
import { buildRun, type Report, type Run } from "./model";
import { parsePly, type Cloud } from "./ply";

export type ColorBy = "sensor" | "height";
export type CamPreset = "overview" | "top" | "follow" | "free";
export type RoofMode = "full" | "roof-off" | "cutaway";

export const SPEEDS = [1, 10, 25, 100, 500] as const;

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
  source: string;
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
  panelOpen: boolean;
  selectedCollision: number | null;

  setRun: (run: Run, report: Report | null, cloud: Cloud | null, source: string, warnings: string[]) => void;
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
  source: "",
  loading: false,
  error: null,
  warnings: [],
  playing: false,
  speed: 100,
  uiTime: 0,
  layers: {
    hangar: true, grid: true, targets: true, cloud: true, planned: true,
    trail: true, stations: true, fov: true, collisions: true, robots: true,
  },
  roofMode: "cutaway",
  colorBy: "sensor",
  pointSize: 0.05,
  camPreset: "overview",
  camNonce: 0,
  panelOpen: typeof window !== "undefined" ? window.innerWidth > 760 : true,
  selectedCollision: null,

  setRun: (run, report, cloud, source, warnings) => {
    clock.t = 0;
    set({ run, report, cloud, source, warnings, loading: false, error: null, uiTime: 0, playing: false, selectedCollision: null });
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
    const cp = (replay as { cloud_preview?: string | null }).cloud_preview;
    const plyUrl = dir + (cp || "controller/object_preview.ply");
    const buf = await fetchBuf(plyUrl);
    if (buf) {
      try {
        cloud = parsePly(buf);
      } catch (e) {
        warnings.push(`Point cloud unreadable: ${(e as Error).message}`);
      }
    } else warnings.push("No preview point cloud found.");
    const run = buildRun(replay, report, label ?? dir);
    useStore.getState().setRun(run, report as Report | null, cloud, label ?? dir, [...warnings, ...run.notes]);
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
    useStore.getState().setRun(run, report as Report | null, cloud, "local files", [...warnings, ...run.notes]);
  } catch (e) {
    useStore.getState().setLoading(false, (e as Error).message);
  }
}
