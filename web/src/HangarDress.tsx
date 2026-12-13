import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { HANGAR_PLANES, onPlanesChange } from "./clip";

/**
 * Dressing on the official hangar shell, purely visual: lit wall cladding with a panel grid, light
 * fixtures with a soft wall wash, and railings on the two catwalk decks. Positions come from the hangar
 * model (inner walls at x = +-40 and y = +-36, catwalk decks at z 6.1 and 12.1 with their inner edge
 * at x = +-38.45 and y = +-34.45). Nothing here feeds the simulation or the controller.
 */
const IN_X = 40, IN_Y = 36, WALL_H = 24;
const DECKS = [6.1, 12.1];
const EDGE_X = 38.45, EDGE_Y = 34.45;

let _panel: THREE.CanvasTexture | null = null;
function panelTexture(): THREE.CanvasTexture {
  if (_panel) return _panel;
  // one tile = 8 m wide x 8 m high: four 2 m ribbed panels, a horizontal seam at 4 m
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 512;
  const g = c.getContext("2d")!;
  const grad = g.createLinearGradient(0, 0, 0, 512);
  grad.addColorStop(0, "#3d5c66");
  grad.addColorStop(1, "#2e4851");
  g.fillStyle = grad;
  g.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 4; i++) {
    const x = i * 128;
    const sh = g.createLinearGradient(x, 0, x + 128, 0);
    sh.addColorStop(0, "rgba(255,255,255,0.07)");
    sh.addColorStop(0.5, "rgba(255,255,255,0)");
    sh.addColorStop(1, "rgba(0,0,0,0.12)");
    g.fillStyle = sh;
    g.fillRect(x, 0, 128, 512);
    g.fillStyle = "rgba(10,20,24,0.55)";
    g.fillRect(x, 0, 3, 512);
    for (let r = 1; r < 8; r++) {
      g.fillStyle = "rgba(255,255,255,0.035)";
      g.fillRect(x + r * 16, 0, 2, 512);
    }
  }
  g.fillStyle = "rgba(10,20,24,0.5)";
  g.fillRect(0, 254, 512, 4);
  g.fillRect(0, 0, 512, 3);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 8;
  _panel = t;
  return t;
}

let _wash: THREE.CanvasTexture | null = null;
function washTexture(): THREE.CanvasTexture {
  if (_wash) return _wash;
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 128;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(128, 40, 4, 128, 64, 128);
  r.addColorStop(0, "rgba(210,245,236,0.55)");
  r.addColorStop(0.35, "rgba(150,215,205,0.18)");
  r.addColorStop(1, "rgba(120,190,185,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 256, 128);
  _wash = new THREE.CanvasTexture(c);
  return _wash;
}

interface Wall {
  pos: [number, number, number];
  rotZ: number;
  len: number;
}
const WALLS: Wall[] = [
  { pos: [0, -IN_Y + 0.03, WALL_H / 2], rotZ: 0, len: 2 * IN_X },
  { pos: [0, IN_Y - 0.03, WALL_H / 2], rotZ: Math.PI, len: 2 * IN_X },
  { pos: [-IN_X + 0.03, 0, WALL_H / 2], rotZ: -Math.PI / 2, len: 2 * IN_Y },
  { pos: [IN_X - 0.03, 0, WALL_H / 2], rotZ: Math.PI / 2, len: 2 * IN_Y },
];

function railGeometry(): THREE.BufferGeometry {
  const v: number[] = [];
  const seg = (a: number[], b: number[]) => v.push(...a, ...b);
  for (const z of DECKS) {
    for (const h of [1.1, 0.55, 0.12]) {
      const zz = z + h;
      seg([-EDGE_X, -EDGE_Y, zz], [EDGE_X, -EDGE_Y, zz]);
      seg([-EDGE_X, EDGE_Y, zz], [EDGE_X, EDGE_Y, zz]);
      seg([-EDGE_X, -EDGE_Y, zz], [-EDGE_X, EDGE_Y, zz]);
      seg([EDGE_X, -EDGE_Y, zz], [EDGE_X, EDGE_Y, zz]);
    }
    for (let x = -EDGE_X; x <= EDGE_X + 1e-6; x += EDGE_X / 19) {
      seg([x, -EDGE_Y, z], [x, -EDGE_Y, z + 1.1]);
      seg([x, EDGE_Y, z], [x, EDGE_Y, z + 1.1]);
    }
    for (let y = -EDGE_Y; y <= EDGE_Y + 1e-6; y += EDGE_Y / 17) {
      seg([-EDGE_X, y, z], [-EDGE_X, y, z + 1.1]);
      seg([EDGE_X, y, z], [EDGE_X, y, z + 1.1]);
    }
  }
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(v, 3));
  return g;
}

/** Deck slabs drawn as thin lit strips on the inner edge, so both catwalk levels read from across the hall. */
function deckEdges(): { p: [number, number, number]; s: [number, number, number] }[] {
  const out: { p: [number, number, number]; s: [number, number, number] }[] = [];
  for (const z of DECKS) {
    out.push({ p: [0, -EDGE_Y, z], s: [2 * EDGE_X, 0.06, 0.16] });
    out.push({ p: [0, EDGE_Y, z], s: [2 * EDGE_X, 0.06, 0.16] });
    out.push({ p: [-EDGE_X, 0, z], s: [0.06, 2 * EDGE_Y, 0.16] });
    out.push({ p: [EDGE_X, 0, z], s: [0.06, 2 * EDGE_Y, 0.16] });
  }
  return out;
}

export function HangarDress() {
  const mats = useMemo(() => {
    const tex = panelTexture();
    const walls = WALLS.map((w) => {
      const t = tex.clone();
      t.needsUpdate = true;
      t.repeat.set(w.len / 8, WALL_H / 8);
      return new THREE.MeshStandardMaterial({ map: t, roughness: 0.7, metalness: 0.2, emissive: "#16282d", emissiveMap: t, emissiveIntensity: 0.55, clippingPlanes: HANGAR_PLANES });
    });
    const rail = new THREE.LineBasicMaterial({ color: "#c8b56a", transparent: true, opacity: 0.85, clippingPlanes: HANGAR_PLANES });
    const edge = new THREE.MeshBasicMaterial({ color: "#8fb8b4", clippingPlanes: HANGAR_PLANES });
    const lamp = new THREE.MeshBasicMaterial({ color: "#f1fffb", clippingPlanes: HANGAR_PLANES, toneMapped: false });
    const wash = new THREE.MeshBasicMaterial({ map: washTexture(), transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, clippingPlanes: HANGAR_PLANES, toneMapped: false });
    return { walls, rail, edge, lamp, wash };
  }, []);
  useEffect(
    () =>
      onPlanesChange(() => {
        for (const m of [...mats.walls, mats.rail, mats.edge, mats.lamp, mats.wash]) m.needsUpdate = true;
      }),
    [mats],
  );
  const rails = useMemo(() => railGeometry(), []);
  const edges = useMemo(() => deckEdges(), []);
  // light fixtures: two rows high on every wall, 8 m apart, with a wash on the cladding below each
  const lamps = useMemo(() => {
    const out: { p: THREE.Vector3; rotZ: number }[] = [];
    for (const z of [17.5, 22]) {
      for (let x = -32; x <= 32; x += 8) {
        out.push({ p: new THREE.Vector3(x, -IN_Y + 0.25, z), rotZ: 0 });
        out.push({ p: new THREE.Vector3(x, IN_Y - 0.25, z), rotZ: Math.PI });
      }
      for (let y = -28; y <= 28; y += 8) {
        out.push({ p: new THREE.Vector3(-IN_X + 0.25, y, z), rotZ: -Math.PI / 2 });
        out.push({ p: new THREE.Vector3(IN_X - 0.25, y, z), rotZ: Math.PI / 2 });
      }
    }
    return out;
  }, []);
  const lampRef = useRef<THREE.InstancedMesh>(null);
  const washRef = useRef<THREE.InstancedMesh>(null);
  const edgeRef = useRef<THREE.InstancedMesh>(null);
  useEffect(() => {
    const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(1, 1, 1);
    const zAxis = new THREE.Vector3(0, 0, 1);
    lamps.forEach((l, i) => {
      q.setFromAxisAngle(zAxis, l.rotZ);
      m.compose(l.p, q, s);
      lampRef.current?.setMatrixAt(i, m);
      // wash plane: stood up on the wall facing into the hall (texture up = +Z), just below and in front of the lamp
      const wq = new THREE.Quaternion().setFromAxisAngle(zAxis, l.rotZ + Math.PI).multiply(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2));
      const off = new THREE.Vector3(0, 0.05, -1.6).applyAxisAngle(zAxis, l.rotZ);
      m.compose(l.p.clone().add(off), wq, s);
      washRef.current?.setMatrixAt(i, m);
    });
    edges.forEach((e, i) => {
      m.compose(new THREE.Vector3(...e.p), new THREE.Quaternion(), new THREE.Vector3(...e.s));
      edgeRef.current?.setMatrixAt(i, m);
    });
    for (const r of [lampRef, washRef, edgeRef]) if (r.current) r.current.instanceMatrix.needsUpdate = true;
  }, [lamps, edges]);
  return (
    <group>
      {WALLS.map((w, i) => (
        <mesh key={i} position={w.pos} rotation={new THREE.Euler(Math.PI / 2, 0, w.rotZ + Math.PI, "ZYX")} material={mats.walls[i]}>
          <planeGeometry args={[w.len, WALL_H]} />
        </mesh>
      ))}
      <lineSegments geometry={rails} material={mats.rail} frustumCulled={false} />
      <instancedMesh ref={edgeRef} args={[undefined, mats.edge, edges.length]} frustumCulled={false}>
        <boxGeometry args={[1, 1, 1]} />
      </instancedMesh>
      <instancedMesh ref={washRef} args={[undefined, mats.wash, lamps.length]} frustumCulled={false} renderOrder={2}>
        <planeGeometry args={[7, 5]} />
      </instancedMesh>
      <instancedMesh ref={lampRef} args={[undefined, mats.lamp, lamps.length]} frustumCulled={false}>
        <boxGeometry args={[2.8, 0.14, 0.26]} />
      </instancedMesh>
    </group>
  );
}
