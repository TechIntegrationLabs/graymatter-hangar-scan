/** window.__hs for tools/video/capture.mjs, loaded only with `?capture=1` (see capture.ts). */
import { addAfterEffect, invalidate } from "@react-three/fiber";
import * as THREE from "three";
import { layout, setOrbitState, setOverlay, setWall, type Card } from "./capture";
import { objectName, unitType } from "./derive";
import { clock, useStore } from "./store";

// ---------------------------------------------------------------- idle tracking
let frames = 0;
let inflight = 0;
let loaderPending = 0;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const nextFrame = () => new Promise<void>((r) => requestAnimationFrame(() => r()));

function busy(): string | null {
  if (inflight > 0) return `fetch x${inflight}`;
  if (loaderPending > 0) return `loader x${loaderPending}`;
  // lazy images below the fold never start loading, so only eager ones count
  for (const img of Array.from(document.images)) if (!img.complete && img.loading !== "lazy") return "image";
  if (document.fonts && document.fonts.status !== "loaded") return "fonts";
  const loadingText = Array.from(document.querySelectorAll(".main .empty p, .main .rat-note, .main .na")).some((e) => /^Loading/.test(e.textContent ?? ""));
  if (loadingText) return "suspense";
  return null;
}

/** Resolve once nothing is loading for `quiet` consecutive checks. Rejects after `timeoutMs`. */
async function waitIdle(quiet = 3, step = 60, timeoutMs = 120_000): Promise<void> {
  const t0 = performance.now();
  let calm = 0;
  while (calm < quiet) {
    await sleep(step);
    calm = busy() ? 0 : calm + 1;
    if (performance.now() - t0 > timeoutMs) throw new Error(`capture: still loading after ${timeoutMs} ms (${busy()})`);
  }
}

/** Resolve after `n` rendered frames (any canvas), or after `n` animation frames when no canvas is mounted. */
async function waitFrames(n: number): Promise<void> {
  if (!document.querySelector(".main canvas")) {
    for (let i = 0; i < n; i++) await nextFrame();
    return;
  }
  const target = frames + n;
  const t0 = performance.now();
  // ask for exactly n renders: every extra render is real GPU work the next screenshot has to wait for
  invalidate(undefined, n);
  let ticks = 0;
  while (frames < target) {
    await nextFrame();
    if (++ticks % 30 === 0) invalidate(); // a request got lost (canvas remounted): ask again
    if (performance.now() - t0 > 60_000) throw new Error("capture: no frame rendered in 60 s");
  }
}

/**
 * Resolve after `n` rendered frames with all async state applied. One frame is enough for a clock or orbit
 * change: the camera is placed first (priority -1), then the scene, labels and cutaway follow in the same frame.
 */
async function settle(n = 1): Promise<void> {
  await sleep(0); // let React commit what the last calls changed
  await waitIdle(2, 30);
  layout.fn?.();
  await waitFrames(n);
}

async function ready(): Promise<void> {
  const t0 = performance.now();
  for (;;) {
    const s = useStore.getState();
    if (s.error) throw new Error(`capture: run failed to load: ${s.error}`);
    if (s.run && !s.loading && (s.cloud || s.cloudNote) && s.extras.loaded) break;
    if (performance.now() - t0 > 300_000) throw new Error("capture: run did not load in 300 s");
    await sleep(100);
  }
  await waitIdle(6, 80, 300_000);
  await settle(2);
}

function install() {
  document.documentElement.classList.add("capture");
  // count requests and three.js loads so settle() knows when async state has landed
  const of = window.fetch.bind(window);
  window.fetch = async (...a: Parameters<typeof fetch>) => {
    inflight++;
    // counts until the headers arrive; large bodies (the cloud) are covered by ready() checking the store
    try {
      return await of(...a);
    } finally {
      inflight--;
    }
  };
  const lm = THREE.DefaultLoadingManager;
  const start = lm.itemStart.bind(lm), end = lm.itemEnd.bind(lm);
  lm.itemStart = (url: string) => {
    loaderPending++;
    start(url);
  };
  lm.itemEnd = (url: string) => {
    loaderPending = Math.max(0, loaderPending - 1);
    end(url);
  };
  addAfterEffect(() => {
    frames++;
  });
  const st = useStore.getState;
  (window as unknown as { __hs: unknown }).__hs = {
    ready,
    settle: (n?: number) => settle(n),
    setRoute: async (hash: string) => {
      if (window.location.hash !== hash) window.location.hash = hash;
      await sleep(0);
      await waitIdle(4, 80, 120_000);
      await settle(2);
    },
    setTime: (s: number) => {
      st().setPlaying(false);
      st().seek(s);
      clock.t = st().uiTime;
    },
    setWallTime: (s: number) => setWall(s),
    setOrbit: (az: number | null, el = 0, ds = 1, rel = false) => setOrbitState(az === null || az === undefined ? null : { az, el, ds, rel }),
    setCaption: (text: string) => setOverlay({ caption: text ?? "" }),
    setCard: (card: Card | null) => setOverlay({ card }),
    click: (selector: string, text?: string) => {
      const el = Array.from(document.querySelectorAll<HTMLElement>(selector)).find((e) => !text || (e.textContent ?? "").trim().startsWith(text));
      if (!el) throw new Error(`capture: nothing matches ${selector}${text ? ` "${text}"` : ""}`);
      el.click();
    },
    scrollMain: (y: number) => {
      const m = document.querySelector<HTMLElement>(".main");
      if (m) m.scrollTop = y;
    },
    offsetOf: (selector: string) => {
      const m = document.querySelector<HTMLElement>(".main");
      const el = document.querySelector<HTMLElement>(selector);
      if (!m || !el) return null;
      return { top: el.getBoundingClientRect().top - m.getBoundingClientRect().top + m.scrollTop, max: m.scrollHeight - m.clientHeight };
    },
    info: () => {
      const s = st();
      return {
        duration: s.run?.duration ?? 0,
        units: (s.run?.units ?? []).map((u) => ({ id: u.id, kind: u.kind, type: unitType(u), sensors: u.sensors.length })),
        cloudPoints: s.cloud?.n ?? 0,
        object: objectName(s.report, s.run),
      };
    },
    setLayer: (k: string, on: boolean) => {
      const s = st();
      if (k in s.layers) s.set({ layers: { ...s.layers, [k]: on } });
    },
  };
}

install();
