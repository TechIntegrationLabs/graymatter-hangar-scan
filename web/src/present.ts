/**
 * Record-ready view for demo video capture: `?present=1` (before the hash, e.g. `/?present=1#/mission`).
 * Hides the interaction hint and status notes, starts the Mission replay at 100x and orbits the camera
 * slowly. Without the flag nothing changes.
 */
export const PRESENT = typeof window !== "undefined" && new URLSearchParams(window.location.search).get("present") === "1";
