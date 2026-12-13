import * as THREE from "three";
import type { Cloud } from "./ply";

/** Axis-aligned box of a point cloud, robust to a few stray points. */
export interface FitBox {
  lo: THREE.Vector3;
  hi: THREE.Vector3;
  c: THREE.Vector3;
  size: THREE.Vector3;
  r: number;
}

export function boxOf(lo: THREE.Vector3, hi: THREE.Vector3): FitBox {
  const size = hi.clone().sub(lo);
  return { lo, hi, c: lo.clone().add(hi).multiplyScalar(0.5), size, r: Math.max(size.length() / 2, 0.05) };
}

/**
 * Bounds from the 0.2 and 99.8 percentile of each axis over a subsample, so a handful of outliers
 * (a stray return off the hangar) cannot shrink the object to a dot in the middle of the stage.
 */
export function cloudBounds(cloud: Cloud, trim = 0.002): FitBox {
  const step = Math.max(1, Math.floor(cloud.n / 60000));
  const m = Math.ceil(cloud.n / step);
  const ax = [new Float32Array(m), new Float32Array(m), new Float32Array(m)];
  let k = 0;
  for (let i = 0; i < cloud.n; i += step, k++) for (let a = 0; a < 3; a++) ax[a][k] = cloud.pos[i * 3 + a];
  const lo = new THREE.Vector3(), hi = new THREE.Vector3();
  for (let a = 0; a < 3; a++) {
    const s = ax[a].subarray(0, k).sort();
    const i0 = Math.floor(trim * (k - 1)), i1 = Math.ceil((1 - trim) * (k - 1));
    lo.setComponent(a, s[i0] ?? 0);
    hi.setComponent(a, s[i1] ?? 0);
  }
  return boxOf(lo, hi);
}

/** Typical spacing between preview points: surface of the box shell shared out over the points. */
export function pointSpacing(cloud: Cloud, b: FitBox): number {
  const { x, y, z } = b.size;
  const area = Math.max(x * y + y * z + x * z, 1e-6); // half the box shell: what a scan of a closed object sees
  return Math.sqrt(area / Math.max(cloud.n, 1));
}

/**
 * Place a perspective camera looking along `-dir` at the box so its projection fills `fill` of the
 * stage in both directions. Works on the 8 box corners, so flat objects (an airliner from the side)
 * fill the frame instead of being framed by their bounding sphere.
 */
export function fitCamera(camera: THREE.PerspectiveCamera, b: FitBox, dir: THREE.Vector3, aspect: number, fill = 0.8): { pos: THREE.Vector3; target: THREE.Vector3; dist: number } {
  const fwd = dir.clone().normalize(); // from target toward camera
  // same up as the camera (+Z), so OrbitControls and lookAt agree; callers avoid an exactly vertical dir
  const upHint = Math.abs(fwd.z) > 0.9999 ? new THREE.Vector3(0, 1, 0) : new THREE.Vector3(0, 0, 1);
  const right = new THREE.Vector3().crossVectors(upHint, fwd).normalize();
  const up = new THREE.Vector3().crossVectors(fwd, right).normalize();
  const tanV = Math.tan((camera.fov * Math.PI) / 360) * fill;
  const tanH = tanV * aspect;
  // centre the projection on the box: shift the target by the midpoint of the projected extents
  let xmin = Infinity, xmax = -Infinity, ymin = Infinity, ymax = -Infinity;
  const corners: THREE.Vector3[] = [];
  for (let i = 0; i < 8; i++) {
    const p = new THREE.Vector3(i & 1 ? b.hi.x : b.lo.x, i & 2 ? b.hi.y : b.lo.y, i & 4 ? b.hi.z : b.lo.z).sub(b.c);
    corners.push(p);
    const x = p.dot(right), y = p.dot(up);
    xmin = Math.min(xmin, x); xmax = Math.max(xmax, x); ymin = Math.min(ymin, y); ymax = Math.max(ymax, y);
  }
  const target = b.c.clone().addScaledVector(right, (xmin + xmax) / 2).addScaledVector(up, (ymin + ymax) / 2);
  let dist = 0;
  for (const p0 of corners) {
    const p = p0.clone().add(b.c).sub(target);
    const x = Math.abs(p.dot(right)), y = Math.abs(p.dot(up)), z = p.dot(fwd);
    dist = Math.max(dist, z + x / tanH, z + y / tanV);
  }
  dist = Math.max(dist, b.r * 0.2, 0.3);
  return { pos: target.clone().addScaledVector(fwd, dist), target, dist };
}
