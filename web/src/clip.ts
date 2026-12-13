import * as THREE from "three";

/**
 * Clipping planes shared by the hangar shell and everything dressed onto it. The Hangar component
 * rewrites this array in place when the roof mode or the camera side changes; materials that hold a
 * reference to it then need `needsUpdate`.
 */
export const HANGAR_PLANES: THREE.Plane[] = [];
const listeners = new Set<() => void>();
export const onPlanesChange = (fn: () => void) => {
  listeners.add(fn);
  return () => void listeners.delete(fn);
};
export const planesChanged = () => listeners.forEach((f) => f());
