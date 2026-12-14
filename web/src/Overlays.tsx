import { useGLTF } from "@react-three/drei";
import { StableHtml as Html } from "./StableHtml";
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { Line2 } from "three/examples/jsm/lines/Line2.js";
import { LineGeometry } from "three/examples/jsm/lines/LineGeometry.js";
import { LineMaterial } from "three/examples/jsm/lines/LineMaterial.js";
import { ASSET_BASE } from "./assets";
import { animNow } from "./capture";
import { CRANE_HEAD_SPACING, fmtClock, poseIsSensorHeight, sampleTrack, type Num3, type Run, type Sample, type Track } from "./model";
import { HANGAR_PLANES, planesChanged } from "./clip";
import { cloudMaterial, updateCloudMaterial } from "./cloudMaterial";
import { cloudBounds, pointSpacing } from "./frame";
import { HangarDress } from "./HangarDress";
import { clock, useStore } from "./store";

export const ROOF_Z = 24.5;
/** Colour of the points of sensor `id`: the colour of the unit that carries it (sensor ids look like tls_0). */
export function sensorColor(run: Run | null, id: number): string {
  if (run) {
    for (const u of run.units) {
      if (u.sensors.some((s) => Number(/(\d+)\s*$/.exec(s)?.[1]) === id)) return u.color;
    }
  }
  return SENSOR_COLORS[id % SENSOR_COLORS.length];
}

export const SENSOR_COLORS = ["#22d3ee", "#3b82f6", "#22c55e", "#f59e0b", "#94a3b8", "#14b8a6", "#84cc16", "#fb923c", "#38bdf8", "#e2e8f0"];

// ---------------------------------------------------------------- hangar
/**
 * Clipping planes shared by the hangar shell and its light strips. In cutaway mode the roof is off and
 * the walls that face the camera are cut away every frame, so the far walls stay solid and lit.
 */

const WALL_X = 38;
const WALL_Y = 34;

function shadeHangar(src: THREE.BufferGeometry): THREE.BufferGeometry {
  const g = src.index ? src.toNonIndexed() : src.clone();
  g.computeVertexNormals();
  const pos = g.getAttribute("position") as THREE.BufferAttribute;
  const nrm = g.getAttribute("normal") as THREE.BufferAttribute;
  const col = new Float32Array(pos.count * 3);
  const low = new THREE.Color("#2a434b");
  const mid = new THREE.Color("#46666f");
  const high = new THREE.Color("#2f4850");
  const deck = new THREE.Color("#6f9096");
  const c = new THREE.Color();
  for (let i = 0; i < pos.count; i++) {
    const z = pos.getZ(i);
    const nz = Math.abs(nrm.getZ(i));
    const f = Math.min(Math.max(z / 22, 0), 1);
    if (f < 0.5) c.copy(low).lerp(mid, f / 0.5);
    else c.copy(mid).lerp(high, (f - 0.5) / 0.5);
    // horizontal faces above the floor (catwalk decks, girder tops) read a little lighter
    if (nz > 0.8 && z > 1) c.lerp(deck, 0.55);
    col[i * 3] = c.r;
    col[i * 3 + 1] = c.g;
    col[i * 3 + 2] = c.b;
  }
  g.setAttribute("color", new THREE.BufferAttribute(col, 3));
  return g;
}

export function Hangar() {
  const show = useStore((s) => s.layers.hangar);
  const mode = useStore((s) => s.roofMode);
  const gltf = useGLTF(`${ASSET_BASE}/hangar/hangar.glb`);
  const geometry = useMemo(() => {
    let g: THREE.BufferGeometry | null = null;
    gltf.scene.traverse((o) => {
      if (!g && (o as THREE.Mesh).isMesh) g = (o as THREE.Mesh).geometry;
    });
    return g ? shadeHangar(g) : null;
  }, [gltf]);
  const material = useMemo(
    () =>
      new THREE.MeshStandardMaterial({
        vertexColors: true,
        side: THREE.DoubleSide,
        flatShading: true,
        metalness: 0.15,
        roughness: 0.82,
        clippingPlanes: HANGAR_PLANES,
      }),
    [],
  );
  const key = useRef("");
  useFrame(({ camera }) => {
    const parts: string[] = [];
    if (mode !== "full") parts.push("roof");
    if (mode === "cutaway") {
      const { x, y } = camera.position;
      if (x < -WALL_X - 1) parts.push("x-");
      if (x > WALL_X + 1) parts.push("x+");
      if (y < -WALL_Y - 1) parts.push("y-");
      if (y > WALL_Y + 1) parts.push("y+");
    }
    const k = parts.join(",");
    if (k === key.current) return;
    key.current = k;
    HANGAR_PLANES.length = 0;
    for (const p of parts) {
      if (p === "roof") HANGAR_PLANES.push(new THREE.Plane(new THREE.Vector3(0, 0, -1), ROOF_Z));
      if (p === "x-") HANGAR_PLANES.push(new THREE.Plane(new THREE.Vector3(1, 0, 0), WALL_X));
      if (p === "x+") HANGAR_PLANES.push(new THREE.Plane(new THREE.Vector3(-1, 0, 0), WALL_X));
      if (p === "y-") HANGAR_PLANES.push(new THREE.Plane(new THREE.Vector3(0, 1, 0), WALL_Y));
      if (p === "y+") HANGAR_PLANES.push(new THREE.Plane(new THREE.Vector3(0, -1, 0), WALL_Y));
    }
    material.needsUpdate = true;
    planesChanged();
  });
  if (!show || !geometry) return null;
  return (
    <>
      <mesh geometry={geometry} material={material} renderOrder={1} />
      <HangarDress />
    </>
  );
}

let _floorTex: THREE.CanvasTexture | null = null;
/** Painted hangar floor: sealed concrete, a 4 m grid, a parking box with bay numbers and a centre line. */
function floorTexture(): THREE.CanvasTexture {
  if (_floorTex) return _floorTex;
  const W = 80, H = 72, k = 24;
  const c = document.createElement("canvas");
  c.width = W * k;
  c.height = H * k;
  const g = c.getContext("2d")!;
  const grad = g.createRadialGradient(c.width / 2, c.height / 2, 40, c.width / 2, c.height / 2, c.width * 0.62);
  grad.addColorStop(0, "#2b3d44");
  grad.addColorStop(1, "#18262c");
  g.fillStyle = grad;
  g.fillRect(0, 0, c.width, c.height);
  // concrete slabs, 8 m joints, and faint speckle
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let i = 0; i < 9000; i++) {
    g.fillStyle = `rgba(${rnd() > 0.5 ? "255,255,255" : "0,0,0"},${0.025 + rnd() * 0.03})`;
    g.fillRect(rnd() * c.width, rnd() * c.height, 2 + rnd() * 3, 2 + rnd() * 3);
  }
  const X = (x: number) => (x + W / 2) * k;
  const Y = (y: number) => (H / 2 - y) * k;
  g.strokeStyle = "rgba(170,210,214,0.16)";
  g.lineWidth = 2;
  for (let x = -40; x <= 40; x += 4) { g.beginPath(); g.moveTo(X(x), 0); g.lineTo(X(x), c.height); g.stroke(); }
  for (let y = -36; y <= 36; y += 4) { g.beginPath(); g.moveTo(0, Y(y)); g.lineTo(c.width, Y(y)); g.stroke(); }
  // parking box (muted yellow paint), dashed centre line and bay ticks with numbers
  g.strokeStyle = "rgba(226,196,92,0.78)";
  g.lineWidth = 0.26 * k;
  g.strokeRect(X(-35), Y(31), 70 * k, 62 * k);
  g.setLineDash([2 * k, 1.5 * k]);
  g.lineWidth = 0.12 * k;
  g.strokeStyle = "rgba(226,196,92,0.6)";
  g.beginPath(); g.moveTo(X(-35), Y(0)); g.lineTo(X(35), Y(0)); g.stroke();
  g.setLineDash([]);
  g.fillStyle = "rgba(214,234,236,0.55)";
  g.font = `700 ${1.4 * k}px Arial`;
  g.textAlign = "center";
  g.textBaseline = "middle";
  let n = 21;
  for (let x = -32; x <= 32; x += 8) {
    g.fillRect(X(x) - 0.06 * k, Y(-31) - 1.6 * k, 0.12 * k, 1.6 * k);
    g.fillText(String(n++), X(x), Y(-33));
  }
  // north side bays, the same ticks mirrored
  n = 31;
  for (let x = -32; x <= 32; x += 8) {
    g.fillRect(X(x) - 0.06 * k, Y(31), 0.12 * k, 1.6 * k);
    g.fillText(String(n++), X(x), Y(33));
  }
  // clearance lines: dashed white lanes 3 m inside the parking box, and hatched keep-clear corners
  g.setLineDash([1.2 * k, 1.2 * k]);
  g.strokeStyle = "rgba(220,236,238,0.32)";
  g.lineWidth = 0.1 * k;
  g.strokeRect(X(-32), Y(28), 64 * k, 56 * k);
  g.setLineDash([]);
  g.strokeStyle = "rgba(226,196,92,0.45)";
  g.lineWidth = 0.18 * k;
  for (const [cx, cy, sx, sy] of [[-40, 36, 1, -1], [40, 36, -1, -1], [-40, -36, 1, 1], [40, -36, -1, 1]]) {
    for (let d = 1; d < 5; d += 1) {
      g.beginPath();
      g.moveTo(X(cx + sx * d), Y(cy));
      g.lineTo(X(cx), Y(cy + sy * d));
      g.stroke();
    }
  }
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  _floorTex = t;
  return t;
}

export function Floor() {
  const grid = useStore((s) => s.layers.grid);
  const tex = useMemo(() => floorTexture(), []);
  return (
    <>
      <mesh position={[0, 0, 0.012]} receiveShadow>
        <planeGeometry args={[80, 72]} />
        <meshStandardMaterial map={tex} roughness={0.78} metalness={0.05} />
      </mesh>
      {grid && (
        <gridHelper args={[80, 40, "#2c4a50", "#1c3036"]} rotation={[Math.PI / 2, 0, 0]} position={[0, 0, 0.02]} scale={[1, 1, 0.9]} />
      )}
    </>
  );
}

// ---------------------------------------------------------------- survey targets
export function Targets({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.targets);
  const gltf = useGLTF(`${ASSET_BASE}/targets/sphere145.glb`);
  const geometry = useMemo(() => {
    let g: THREE.BufferGeometry | null = null;
    gltf.scene.traverse((o) => {
      if (!g && (o as THREE.Mesh).isMesh) g = (o as THREE.Mesh).geometry;
    });
    return g as THREE.BufferGeometry | null;
  }, [gltf]);
  const sph = useRef<THREE.InstancedMesh>(null);
  const ring = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const m = new THREE.Matrix4();
    run.targets.forEach((t, i) => {
      m.makeTranslation(t.xyz[0], t.xyz[1], t.xyz[2]);
      sph.current?.setMatrixAt(i, m);
      ring.current?.setMatrixAt(i, m);
    });
    if (sph.current) sph.current.instanceMatrix.needsUpdate = true;
    if (ring.current) ring.current.instanceMatrix.needsUpdate = true;
  }, [run, geometry, show]);
  if (!show || !geometry || run.targets.length === 0) return null;
  const n = run.targets.length;
  return (
    <>
      <instancedMesh ref={sph} args={[geometry, undefined, n]}>
        <meshStandardMaterial color="#ffffff" roughness={0.4} emissive="#94a3b8" emissiveIntensity={0.4} />
      </instancedMesh>
      <instancedMesh ref={ring} args={[undefined, undefined, n]}>
        <torusGeometry args={[0.3, 0.022, 6, 28]} />
        <meshBasicMaterial color="#7dd3e0" transparent opacity={0.45} depthWrite={false} />
      </instancedMesh>
    </>
  );
}

// ---------------------------------------------------------------- point cloud
const HEIGHT_STOPS = ["#3b82f6", "#22d3ee", "#22c55e", "#f59e0b"].map((c) => new THREE.Color(c));

export function Cloud() {
  const cloud = useStore((s) => s.cloud);
  const run = useStore((s) => s.run);
  const show = useStore((s) => s.layers.cloud);
  const colorBy = useStore((s) => s.colorBy);
  const size = useStore((s) => s.pointSize);
  const geo = useMemo(() => {
    if (!cloud) return null;
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(cloud.pos, 3));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(0, 0, 15), 120);
    return g;
  }, [cloud]);
  useEffect(() => {
    if (!geo || !cloud) return;
    const col = new Float32Array(cloud.n * 3);
    if (colorBy === "sensor") {
      const pal: THREE.Color[] = [];
      for (let k = 0; k < 256; k++) pal.push(new THREE.Color(sensorColor(run, k)));
      // sensor colour, lit by height (darker low, brighter high) so the shape reads within one colour
      const span = Math.max(cloud.zmax - cloud.zmin, 1e-6);
      for (let i = 0; i < cloud.n; i++) {
        const c = pal[cloud.sensor[i]];
        const h = 0.55 + 0.6 * Math.min(Math.max((cloud.pos[i * 3 + 2] - cloud.zmin) / span, 0), 1);
        col[i * 3] = c.r * h;
        col[i * 3 + 1] = c.g * h;
        col[i * 3 + 2] = c.b * h;
      }
    } else {
      const span = Math.max(cloud.zmax - cloud.zmin, 1e-6);
      const c = new THREE.Color();
      const k = HEIGHT_STOPS.length - 1;
      for (let i = 0; i < cloud.n; i++) {
        const f = Math.min(Math.max((cloud.pos[i * 3 + 2] - cloud.zmin) / span, 0), 1) * k;
        const a = Math.min(Math.floor(f), k - 1);
        c.copy(HEIGHT_STOPS[a]).lerp(HEIGHT_STOPS[a + 1], f - a);
        col[i * 3] = c.r;
        col[i * 3 + 1] = c.g;
        col[i * 3 + 2] = c.b;
      }
    }
    geo.setAttribute("color", new THREE.BufferAttribute(col, 3));
  }, [geo, cloud, colorBy, run]);
  useEffect(() => () => geo?.dispose(), [geo]);
  // world size of one point: a little over the preview's mean spacing (so a 2 M point airliner stays a
  // cloud, not a blob), capped by the user setting
  const world = useMemo(() => {
    if (!cloud || !cloud.n) return size;
    const b = cloudBounds(cloud);
    return Math.min(Math.max(pointSpacing(cloud, b) * 0.95, 0.006), size);
  }, [cloud, size]);
  const centre = useMemo(() => (cloud && cloud.n ? cloudBounds(cloud) : null), [cloud]);
  const mat = useMemo(() => cloudMaterial(), []);
  const gl = useThree((s) => s.gl);
  useFrame(({ camera, size: vp }) => {
    updateCloudMaterial(mat, camera as THREE.PerspectiveCamera, vp.height * gl.getPixelRatio(), world, centre?.c ?? null, centre?.r ?? 0);
  });
  if (!geo || !show) return null;
  return <points geometry={geo} material={mat} frustumCulled={false} />;
}

// ---------------------------------------------------------------- lines
function useResolution(mat: LineMaterial) {
  const size = useThree((s) => s.size);
  useEffect(() => {
    mat.resolution.set(size.width, size.height);
  }, [size, mat]);
}

function Trail({ track, color, lift }: { track: Track; color: string; lift: boolean }) {
  const show = useStore((s) => s.layers.trail);
  const { line, mat, geo } = useMemo(() => {
    const geo = new LineGeometry();
    const n = track.t.length;
    const pos = new Float32Array(Math.max(n, 2) * 3);
    for (let i = 0; i < n; i++) {
      pos[i * 3] = track.p[i * 3];
      pos[i * 3 + 1] = track.p[i * 3 + 1];
      pos[i * 3 + 2] = lift ? track.p[i * 3 + 2] : 0.06; // the crane trail keeps its real height
    }
    if (n < 2) pos.fill(0);
    geo.setPositions(pos);
    const mat = new LineMaterial({ color: new THREE.Color(color).getHex(), linewidth: 3, transparent: true, opacity: 0.95, depthWrite: false });
    const line = new Line2(geo, mat);
    line.frustumCulled = false;
    return { line, mat, geo };
  }, [track, color, lift]);
  useResolution(mat);
  useEffect(() => () => { geo.dispose(); mat.dispose(); }, [geo, mat]);
  useFrame(() => {
    // number of fully elapsed segments; the partial one is drawn up to the next vertex (cheap approximation)
    const n = track.t.length;
    let lo = 0, hi = n - 1;
    const t = clock.t;
    if (t <= track.t[0]) hi = lo = 0;
    else if (t >= track.t[n - 1]) lo = hi = n - 1;
    else while (hi - lo > 1) { const m = (lo + hi) >> 1; if (track.t[m] <= t) lo = m; else hi = m; }
    (geo as unknown as { instanceCount: number }).instanceCount = Math.max(0, lo);
    line.visible = lo > 0;
  });
  if (!show) return null;
  return <primitive object={line} />;
}

export function Trails({ run }: { run: Run }) {
  return (
    <>
      {Object.values(run.tracks).map((tr) => {
        const u = run.units.find((x) => x.id === tr.unit);
        return <Trail key={tr.unit} track={tr} color={u?.color ?? "#22d3ee"} lift={u?.kind === "crane"} />;
      })}
    </>
  );
}

function PlannedLine({ pts, t0, color, crane }: { pts: Num3[]; t0: number; color: string; crane: boolean }) {
  const { line, mat, geo } = useMemo(() => {
    const geo = new LineGeometry();
    const pos = new Float32Array(pts.length * 3);
    pts.forEach((p, i) => {
      pos[i * 3] = p[0];
      pos[i * 3 + 1] = p[1];
      pos[i * 3 + 2] = p[2];
    });
    geo.setPositions(pos);
    const mat = new LineMaterial({ color: new THREE.Color(color).getHex(), linewidth: crane ? 3 : 2, dashed: true, dashSize: crane ? 1.1 : 0.7, gapSize: crane ? 0.8 : 0.5, transparent: true, opacity: 0.9, depthWrite: false });
    const line = new Line2(geo, mat);
    line.computeLineDistances();
    line.frustumCulled = false;
    return { line, mat, geo };
  }, [pts, color, crane]);
  useResolution(mat);
  useEffect(() => () => { geo.dispose(); mat.dispose(); }, [geo, mat]);
  useFrame(() => {
    line.visible = clock.t >= t0;
  });
  return <primitive object={line} />;
}

export function Planned({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.planned);
  if (!show) return null;
  return (
    <>
      {run.planned.map((p, i) => (
        <PlannedLine key={i} pts={p.pts} t0={p.t} color={run.units.find((u) => u.id === p.unit)?.color ?? "#f59e0b"} crane={p.crane} />
      ))}
    </>
  );
}

// ---------------------------------------------------------------- stations
const unitColor = (run: Run, id: string) => run.units.find((u) => u.id === id)?.color ?? "#22c55e";

export function Stations({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.stations);
  const refs = useRef<(THREE.Group | null)[]>([]);
  useFrame(() => {
    run.stations.forEach((s, i) => {
      const g = refs.current[i];
      if (g) g.visible = clock.t >= s.t - 1e-6;
    });
  });
  if (!show) return null;
  return (
    <>
      {run.stations.map((s, i) => {
        const color = unitColor(run, s.unit);
        const crane = poseIsSensorHeight(run.units.find((u) => u.id === s.unit)?.kind);
        const h = crane ? s.height : 0;
        return (
          <group key={i} ref={(g) => void (refs.current[i] = g)} position={[s.pos[0], s.pos[1], 0.05]}>
            <mesh>
              <ringGeometry args={[0.55, 0.7, 32]} />
              <meshBasicMaterial color={color} transparent opacity={0.9} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
            {crane ? (
              <>
                {/* crane station: marker at the real scanner height with a plumb line to the floor */}
                <mesh position={[0, 0, h / 2]} rotation={[Math.PI / 2, 0, 0]}>
                  <cylinderGeometry args={[0.025, 0.025, h, 6]} />
                  <meshBasicMaterial color={color} transparent opacity={0.35} depthWrite={false} />
                </mesh>
                <mesh position={[0, 0, h]} rotation={[Math.PI / 2, 0, 0]}>
                  <torusGeometry args={[0.8, 0.05, 8, 32]} />
                  <meshBasicMaterial color={color} />
                </mesh>
                <mesh position={[0, 0, h]}>
                  <octahedronGeometry args={[0.12]} />
                  <meshBasicMaterial color={color} />
                </mesh>
              </>
            ) : (
              <mesh position={[0, 0, 0.5]}>
                <octahedronGeometry args={[0.22]} />
                <meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.7} />
              </mesh>
            )}
          </group>
        );
      })}
    </>
  );
}

// ---------------------------------------------------------------- FOV wedge
function buildWedge(az0: number, az1: number, el0: number, el1: number, r: number) {
  const full = az1 - az0 >= Math.PI * 2 - 1e-3;
  const nAz = Math.min(72, Math.max(4, Math.ceil(((az1 - az0) / Math.PI) * 24)));
  const nEl = Math.min(32, Math.max(3, Math.ceil(((el1 - el0) / Math.PI) * 24)));
  const P = (az: number, el: number): [number, number, number] => [r * Math.cos(el) * Math.cos(az), r * Math.cos(el) * Math.sin(az), r * Math.sin(el)];
  const tri: number[] = [];
  const edge: number[] = [];
  const push = (...ps: [number, number, number][]) => ps.forEach((p) => tri.push(...p));
  const O: [number, number, number] = [0, 0, 0];
  const A = (i: number) => az0 + ((az1 - az0) * i) / nAz;
  const E = (j: number) => el0 + ((el1 - el0) * j) / nEl;
  for (let i = 0; i < nAz; i++) {
    for (let j = 0; j < nEl; j++) {
      push(P(A(i), E(j)), P(A(i + 1), E(j)), P(A(i + 1), E(j + 1)), P(A(i), E(j)), P(A(i + 1), E(j + 1)), P(A(i), E(j + 1)));
    }
    push(O, P(A(i), el0), P(A(i + 1), el0));
    push(O, P(A(i + 1), el1), P(A(i), el1));
    edge.push(...P(A(i), el0), ...P(A(i + 1), el0), ...P(A(i), el1), ...P(A(i + 1), el1));
  }
  if (!full) {
    for (let j = 0; j < nEl; j++) {
      push(O, P(az0, E(j + 1)), P(az0, E(j)));
      push(O, P(az1, E(j)), P(az1, E(j + 1)));
    }
    for (const a of [az0, az1]) for (const e of [el0, el1]) edge.push(0, 0, 0, ...P(a, e));
    for (let j = 0; j < nEl; j++) edge.push(...P(az0, E(j)), ...P(az0, E(j + 1)), ...P(az1, E(j)), ...P(az1, E(j + 1)));
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(tri, 3));
  const e = new THREE.BufferGeometry();
  e.setAttribute("position", new THREE.Float32BufferAttribute(edge, 3));
  return { g, e };
}

export function FovWedges({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.fov);
  const groups = useRef<Record<string, THREE.Group | null>>({});
  const flips = useRef<Record<string, THREE.Group | null>>({});
  const meshes = useRef<Record<string, { fill: THREE.Mesh | null; edge: THREE.LineSegments | null; id: number }>>({});
  // one wedge per unit AND sensor, so a multi-head crane shows one wedge per capturing head, each at its own capture origin
  const keyOf = (c: { unit: string; sensor: string }) => `${c.unit}|${c.sensor}`;
  const units = useMemo(() => [...new Set(run.captures.map(keyOf))], [run]);
  useFrame(() => {
    const t = clock.t;
    for (const u of units) {
      const g = groups.current[u];
      const flip = flips.current[u];
      const m = meshes.current[u];
      if (!g || !flip || !m || !m.fill || !m.edge) continue;
      const idx = run.captures.findIndex((c) => keyOf(c) === u && t >= c.t0 && t <= c.t1 && c.pos);
      const cap = idx >= 0 ? run.captures[idx] : null;
      if (!cap || !cap.pos || !show) {
        g.visible = false;
        continue;
      }
      if (m.id !== idx) {
        // the wedge length is illustrative (the sensor range is far larger): a crane wedge reaches the floor
        const reach = cap.inverted ? Math.min(Math.max(cap.pos[2] * 1.08, 6), 30) : 6;
        const w = buildWedge(cap.az0, cap.az1, cap.el0, cap.el1, reach);
        m.fill.geometry.dispose();
        m.edge.geometry.dispose();
        m.fill.geometry = w.g;
        m.edge.geometry = w.e;
        m.id = idx;
      }
      let yaw = cap.yaw;
      if (yaw === null) {
        const tr = run.tracks[cap.unit];
        if (tr) yaw = sampleTrack(tr, t, { x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 } as Sample).yaw;
      }
      g.visible = true;
      g.position.set(cap.pos[0], cap.pos[1], cap.pos[2]);
      g.rotation.z = yaw ?? 0;
      // inverted scanner (crane): sensor frame = world rotated by pi about X, so positive elevation looks DOWN
      flip.rotation.x = cap.inverted ? Math.PI : 0;
      const k = 0.55 + 0.25 * Math.sin(animNow() / 260);
      (m.fill.material as THREE.MeshBasicMaterial).opacity = (cap.inverted ? 0.06 : 0.085) * (k + 0.45);
    }
  });
  return (
    <>
      {units.map((u) => {
        const color = unitColor(run, u.split("|")[0]);
        return (
          <group key={u} ref={(g) => void (groups.current[u] = g)} visible={false}>
            <group ref={(g) => void (flips.current[u] = g)}>
              <mesh ref={(f) => void ((meshes.current[u] ??= { fill: null, edge: null, id: -1 }).fill = f)}>
                <bufferGeometry />
                <meshBasicMaterial color={color} transparent opacity={0.14} side={THREE.DoubleSide} depthWrite={false} />
              </mesh>
              <lineSegments ref={(l) => void ((meshes.current[u] ??= { fill: null, edge: null, id: -1 }).edge = l)}>
                <bufferGeometry />
                <lineBasicMaterial color={color} transparent opacity={0.8} />
              </lineSegments>
            </group>
          </group>
        );
      })}
    </>
  );
}

// ---------------------------------------------------------------- survey target scans
const MAX_SCAN_LINES = 80;

/**
 * While a unit does a survey target scan (resection against the survey spheres) draw thin lines from its
 * sensor to the spheres plus a ring pulse. The replay only carries the NUMBER of spheres seen, not which ones,
 * so the lines go to the n spheres nearest to the sensor.
 */
export function TargetScans({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.fov);
  const objs = useRef<Record<string, { lines: THREE.LineSegments | null; ring: THREE.Mesh | null; id: number }>>({});
  const keyOf = (x: { unit: string; sensor: string }) => `${x.unit}|${x.sensor}`;
  const units = useMemo(() => [...new Set(run.targetScans.map(keyOf))], [run]);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const geos = useMemo(() => {
    const out: Record<string, THREE.BufferGeometry> = {};
    for (const u of units) {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(new Float32Array(MAX_SCAN_LINES * 6), 3));
      g.setDrawRange(0, 0);
      out[u] = g;
    }
    return out;
  }, [units]);
  useEffect(() => () => Object.values(geos).forEach((g) => g.dispose()), [geos]);

  useFrame(() => {
    const t = clock.t;
    for (const u of units) {
      const o = objs.current[u];
      if (!o || !o.lines || !o.ring) continue;
      const unitId = u.split("|")[0];
      const idx = run.targetScans.findIndex((x) => keyOf(x) === u && t >= x.t0 && t <= x.t1);
      const info = run.units.find((x) => x.id === unitId);
      const tr = run.tracks[unitId];
      if (idx < 0 || !show || !tr) {
        o.lines.visible = false;
        o.ring.visible = false;
        continue;
      }
      const sc = run.targetScans[idx];
      sampleTrack(tr, sc.t0, tmp);
      // sensor height: crane and catwalk poses are the optical centre, a rover scanner sits 1.6 m above its floor pose
      let sx = tmp.x, sy = tmp.y;
      const sz = poseIsSensorHeight(info?.kind) ? tmp.z : tmp.z + (info?.mastZ ?? 1.6);
      if (info?.kind === "crane" && info.sensors.length > 1) {
        // a multi-head crane track is the hook: offset to this sensor's head along the carrier's local Y
        const hi = info.sensors.indexOf(sc.sensor);
        if (hi >= 0) {
          const off = (hi - (info.sensors.length - 1) / 2) * CRANE_HEAD_SPACING;
          sx -= Math.sin(tmp.yaw) * off;
          sy += Math.cos(tmp.yaw) * off;
        }
      }
      if (o.id !== idx) {
        o.id = idx;
        const order = run.targets
          .map((q) => ({ q, d: Math.hypot(q.xyz[0] - sx, q.xyz[1] - sy, q.xyz[2] - sz) }))
          .sort((a, b) => a.d - b.d)
          .slice(0, Math.min(sc.n ?? run.targets.length, MAX_SCAN_LINES, run.targets.length));
        const arr = (o.lines.geometry.getAttribute("position") as THREE.BufferAttribute).array as Float32Array;
        order.forEach(({ q }, i) => {
          arr.set([sx, sy, sz, q.xyz[0], q.xyz[1], q.xyz[2]], i * 6);
        });
        (o.lines.geometry.getAttribute("position") as THREE.BufferAttribute).needsUpdate = true;
        o.lines.geometry.setDrawRange(0, order.length * 2);
      }
      const ph = ((t - sc.t0) / Math.max(sc.t1 - sc.t0, 1e-3)) % 1;
      const pulse = (animNow() / 900) % 1;
      o.lines.visible = run.targets.length > 0;
      (o.lines.material as THREE.LineBasicMaterial).opacity = 0.12 + 0.22 * (0.5 + 0.5 * Math.sin(animNow() / 180)) + 0.08 * ph;
      o.ring.visible = true;
      o.ring.position.set(sx, sy, sz);
      o.ring.scale.setScalar(0.6 + pulse * 5);
      (o.ring.material as THREE.MeshBasicMaterial).opacity = 0.8 * (1 - pulse);
    }
  });
  return (
    <>
      {units.map((u) => {
        const color = unitColor(run, u.split("|")[0]);
        return (
          <group key={u}>
            <lineSegments ref={(l) => void ((objs.current[u] ??= { lines: null, ring: null, id: -1 }).lines = l)} geometry={geos[u]} frustumCulled={false} visible={false}>
              <lineBasicMaterial color={color} transparent opacity={0.3} depthWrite={false} />
            </lineSegments>
            <mesh ref={(m) => void ((objs.current[u] ??= { lines: null, ring: null, id: -1 }).ring = m)} visible={false} rotation={[0, 0, 0]}>
              <ringGeometry args={[0.9, 1.0, 40]} />
              <meshBasicMaterial color={color} transparent opacity={0.6} side={THREE.DoubleSide} depthWrite={false} />
            </mesh>
          </group>
        );
      })}
    </>
  );
}

// ---------------------------------------------------------------- collisions
export function Collisions({ run }: { run: Run }) {
  const show = useStore((s) => s.layers.collisions);
  const sel = useStore((s) => s.selectedCollision);
  const refs = useRef<(THREE.Group | null)[]>([]);
  useFrame(({ camera }) => {
    const now = animNow() / 1000;
    run.collisions.forEach((c, i) => {
      const g = refs.current[i];
      if (!g || !c.pos) return;
      g.visible = clock.t >= c.t;
      const d = camera.position.distanceTo(g.position);
      const k = Math.min(Math.max(d / 45, 0.7), 2.4) * (1 + 0.25 * Math.sin(now * 5));
      g.scale.setScalar(k);
    });
  });
  if (!show) return null;
  return (
    <>
      {run.collisions.map(
        (c, i) =>
          c.pos && (
            <group key={c.id} ref={(g) => void (refs.current[i] = g)} position={c.pos}>
              <mesh onClick={(e) => { e.stopPropagation(); useStore.getState().set({ selectedCollision: c.id }); }}>
                <sphereGeometry args={[0.32, 20, 16]} />
                <meshStandardMaterial color="#ef4444" emissive="#dc2626" emissiveIntensity={1.2} transparent opacity={0.85} />
              </mesh>
              <mesh>
                <ringGeometry args={[0.8, 0.95, 32]} />
                <meshBasicMaterial color="#ef4444" transparent opacity={0.8} side={THREE.DoubleSide} depthWrite={false} />
              </mesh>
              {sel === c.id && (
                <Html center distanceFactor={undefined} style={{ pointerEvents: "none" }} position={[0, 0, 1.4]}>
                  <div className="tip">
                    <b>Collision at {fmtClock(c.t)}</b>
                    <div>{c.a} vs {c.b}</div>
                    {c.message && <div className="dim">{c.message}</div>}
                  </div>
                </Html>
              )}
            </group>
          ),
      )}
    </>
  );
}

// ---------------------------------------------------------------- unit labels
export function UnitLabels({ run }: { run: Run }) {
  const refs = useRef<Record<string, THREE.Group | null>>({});
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  useFrame(() => {
    for (const u of run.units) {
      const tr = run.tracks[u.id];
      const g = refs.current[u.id];
      if (!tr || !g) continue;
      sampleTrack(tr, clock.t, tmp);
      // the crane label rides above its hook block, rovers label above the scanner
      g.position.set(tmp.x, tmp.y, u.kind === "crane" ? tmp.z + 2.6 : u.kind === "fixed" ? tmp.z + 1.2 : tmp.z + 2.2);
    }
  });
  return (
    <>
      {run.units.filter((u) => run.tracks[u.id]).map((u) => (
        <group key={u.id} ref={(g) => void (refs.current[u.id] = g)}>
          <Html center style={{ pointerEvents: "none" }}>
            <div className="unit-label" style={{ color: u.color, borderColor: u.color, background: "rgba(10,17,31,0.72)" }}>{u.id}</div>
          </Html>
        </group>
      ))}
    </>
  );
}
