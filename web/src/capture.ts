/**
 * Frame-stepped capture for the demo video: `?capture=1` (before the hash, e.g. `/?capture=1#/mission`).
 * Without the flag nothing here changes the viewer.
 *
 * With it, the canvases render only on request (frameloop "demand"), playback is paused and the mission
 * clock moves only through `window.__hs.setTime`, decorative pulses follow a virtual wall clock, and the
 * page exposes a small API that tools/video/capture.mjs drives one frame at a time:
 *
 *   ready()                     resolves when the run, cloud, models and evaluation files are loaded and a frame rendered
 *   setRoute(hash)              switch tab; resolves when the new view has loaded and rendered
 *   setTime(seconds)            mission clock (playback paused)
 *   setWallTime(seconds)        virtual wall clock for pulses and blinking markers
 *   setOrbit(az, el, ds, rel?)  camera on a sphere around the view's target (null clears it, see applyOrbit)
 *   setCaption(text)            caption bar at the bottom ("" hides it)
 *   setCard(card)               full-screen title or end card (null hides it)
 *   click(selector, text?)      click a control without moving the mouse
 *   scrollMain(y), offsetOf(selector)   scroll the page body (Design tab)
 *   info()                      what the viewer parsed from the run (units, duration)
 *   settle()                    resolves after the next rendered frame with all async state applied
 */
import { useSyncExternalStore } from "react";
import * as THREE from "three";

export const CAPTURE = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("capture") === "1";

/** Canvas pixel ratio: the page's own ratio in capture mode (so `--scale 0.5` renders half-size), else 1 to 2. */
export const CANVAS_DPR: number | [number, number] = CAPTURE ? Math.max(window.devicePixelRatio || 1, 0.25) : [1, 2];
export const FRAMELOOP: "always" | "demand" = CAPTURE ? "demand" : "always";

// ---------------------------------------------------------------- virtual wall clock
let wall = 0;
export const setWall = (s: number) => {
  wall = s;
};
/** Milliseconds for decorative animation (pulses, blinking): real time normally, the capture's frame time in capture mode. */
export const animNow = () => (CAPTURE ? wall * 1000 : performance.now());

// ---------------------------------------------------------------- orbit
export interface Orbit {
  az: number;
  el: number;
  ds: number;
  rel: boolean;
}
let orbit: Orbit | null = null;
export const setOrbitState = (o: Orbit | null) => {
  orbit = o;
};
const _off = new THREE.Vector3();

/**
 * Place the camera for capture on a sphere around `target`. Absolute: azimuth in degrees from +X toward +Y,
 * elevation in degrees above the horizontal. Relative (`rel`): both are offsets from the view's own framing
 * direction `baseDir`. The distance is `ds` times the view's own framing distance. Returns false (and leaves
 * the camera alone) when no orbit is set.
 */
export function applyOrbit(camera: THREE.Camera, target: THREE.Vector3, baseDist: number, baseDir?: THREE.Vector3): boolean {
  if (!CAPTURE || !orbit || !(baseDist > 0)) return false;
  let az = orbit.az, el = orbit.el;
  if (orbit.rel && baseDir) {
    az += THREE.MathUtils.radToDeg(Math.atan2(baseDir.y, baseDir.x));
    el += THREE.MathUtils.radToDeg(Math.asin(THREE.MathUtils.clamp(baseDir.z / Math.max(baseDir.length(), 1e-9), -1, 1)));
  }
  const a = THREE.MathUtils.degToRad(az);
  const e = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(el, -89, 89));
  const d = baseDist * orbit.ds;
  _off.set(Math.cos(e) * Math.cos(a), Math.cos(e) * Math.sin(a), Math.sin(e)).multiplyScalar(d);
  camera.position.copy(target).add(_off);
  camera.lookAt(target);
  return true;
}

// ---------------------------------------------------------------- caption and cards
export interface Card {
  kind: "title" | "end";
  title: string;
  sub?: string;
  tag?: string;
  rows?: { value: string; label: string }[];
  foot?: string;
}
interface Overlay {
  caption: string;
  card: Card | null;
}
let overlay: Overlay = { caption: "", card: null };
const subs = new Set<() => void>();
export function setOverlay(p: Partial<Overlay>) {
  overlay = { ...overlay, ...p };
  subs.forEach((f) => f());
}
/** Set by the overlay: re-anchors the caption bar to the visible 3D view; called by settle() before each frame. */
export const layout: { fn: (() => void) | null } = { fn: null };

export function useOverlay(): Overlay {
  return useSyncExternalStore(
    (f) => {
      subs.add(f);
      return () => subs.delete(f);
    },
    () => overlay,
  );
}

// the page API (window.__hs) loads only in capture mode, so the normal bundle does not grow
if (CAPTURE) void import("./captureApi");
