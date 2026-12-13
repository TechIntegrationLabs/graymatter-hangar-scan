import { useGLTF } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { ASSET_BASE, type LeicaModel, type RangerModel } from "./assets";
import { CRANE_HEAD_SPACING, FIXED_POST_HEIGHT, sampleTrack, type CaptureEv, type Run, type Sample, type UnitInfo } from "./model";
import { clock, useStore } from "./store";

const wrapPi = (a: number) => {
  while (a > Math.PI) a -= 2 * Math.PI;
  while (a < -Math.PI) a += 2 * Math.PI;
  return a;
};

const MAT = {
  base: new THREE.MeshStandardMaterial({ color: "#cbd5e1", metalness: 0.2, roughness: 0.55 }),
  steer: new THREE.MeshStandardMaterial({ color: "#94a3b8", metalness: 0.4, roughness: 0.5 }),
  wheel: new THREE.MeshStandardMaterial({ color: "#1e293b", metalness: 0.1, roughness: 0.85 }),
  mast: new THREE.MeshStandardMaterial({ color: "#94a3b8", metalness: 0.5, roughness: 0.4 }),
  leica: new THREE.MeshStandardMaterial({ color: "#f1f5f9", metalness: 0.1, roughness: 0.5 }),
  leicaBase: new THREE.MeshStandardMaterial({ color: "#334155", metalness: 0.2, roughness: 0.6 }),
  mirror: new THREE.MeshStandardMaterial({ color: "#22d3ee", metalness: 0.9, roughness: 0.2, emissive: "#0e7490", emissiveIntensity: 0.5 }),
};

function geom(url: string): THREE.BufferGeometry {
  const g = useGLTF(url);
  let out: THREE.BufferGeometry | null = null;
  g.scene.traverse((o) => {
    if (!out && (o as THREE.Mesh).isMesh) out = (o as THREE.Mesh).geometry;
  });
  return out ?? new THREE.BufferGeometry();
}

interface Pose {
  base: THREE.Group | null;
  steer: THREE.Group[];
  wheel: THREE.Group[];
  upper: THREE.Group | null;
  mirror: THREE.Group | null;
  root: THREE.Group | null;
  ring: THREE.Mesh | null;
}

export function RoverModel({ unit, run, ranger, leica }: { unit: UnitInfo; run: Run; ranger: RangerModel; leica: LeicaModel }) {
  const refs = useRef<Pose>({ base: null, steer: [], wheel: [], upper: null, mirror: null, root: null, ring: null });
  const state = useRef({ steer: 0, upperAng: 0, capIdx: 0 });
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const caps = useMemo(() => run.captures.filter((c) => c.unit === unit.id), [run, unit.id]);
  const track = run.tracks[unit.id];

  const baseG = geom(`${ASSET_BASE}/ranger_mini/${ranger.base_mesh}`);
  const steerG = geom(`${ASSET_BASE}/ranger_mini/steering_wheel.glb`);
  const wheelG = geom(`${ASSET_BASE}/ranger_mini/wheel_v3.glb`);
  const lBase = geom(`${ASSET_BASE}/leica_rtc/rtc_base.glb`);
  const lUpper = geom(`${ASSET_BASE}/leica_rtc/rtc_upper.glb`);
  const lMirror = geom(`${ASSET_BASE}/leica_rtc/rtc_mirror.glb`);

  const steerJ = ranger.joints.filter((j) => j.type === "revolute");
  const wheelJ = ranger.joints.filter((j) => j.type === "continuous");
  const mast = ranger.mast;
  // mount plane of the scanner: from this rover's own mast height when the run states it
  const topZ = unit.mastZ ? Math.max(unit.mastZ - leica.optical_centre_above_mount_m, mast.bottom_z_above_floor + 0.02) : mast.top_z_above_floor;
  const mastH = topZ - mast.bottom_z_above_floor;
  const mirrorOrigin = leica.links.find((l) => l.name === "rtc_mirror")?.joint?.origin ?? [0, 0, leica.optical_centre_above_mount_m];

  useFrame(({ camera }) => {
    const r = refs.current;
    if (!r.root) return;
    if (!track) {
      r.root.visible = false;
      return;
    }
    const t = clock.t;
    sampleTrack(track, t, tmp);
    r.root.visible = true;
    r.root.position.set(tmp.x, tmp.y, tmp.z);
    r.root.rotation.z = tmp.yaw;

    // steering follows the direction of motion expressed in the body frame
    const sp = Math.hypot(tmp.vx, tmp.vy);
    const s = state.current;
    if (sp > 0.02) {
      let rel = wrapPi(Math.atan2(tmp.vy, tmp.vx) - tmp.yaw);
      if (rel > Math.PI / 2) rel -= Math.PI;
      else if (rel < -Math.PI / 2) rel += Math.PI;
      s.steer += wrapPi(rel - s.steer) * 0.25;
    }
    const spin = tmp.cum / 0.1;
    r.steer.forEach((g) => (g.rotation.z = s.steer));
    r.wheel.forEach((g) => (g.rotation.y = spin));

    // scanner: rotate about z while a capture is in progress, mirror drum spins about y
    let active: CaptureEv | null = null;
    for (const c of caps) {
      if (t >= c.t0 && t <= c.t1) {
        active = c;
        break;
      }
    }
    if (r.upper) {
      if (active) s.upperAng = ((t - active.t0) / 3.0) * Math.PI * 2;
      r.upper.rotation.z = s.upperAng;
    }
    if (r.mirror) r.mirror.rotation.y = active ? t * 60 : t * 0.5;

    // far-away visibility beacon
    if (r.ring) {
      const d = camera.position.distanceTo(r.root.position);
      const k = Math.min(Math.max(d / 18, 1), 6);
      r.ring.scale.set(k, k, 1);
      r.ring.rotation.z = -tmp.yaw;
    }
  });

  const rpy = (j: { mesh_rpy?: [number, number, number] }) => j.mesh_rpy ?? [0, 0, 0];
  return (
    <group ref={(g) => void (refs.current.root = g)}>
      <mesh ref={(m) => void (refs.current.ring = m)} position={[0, 0, 0.04]}>
        <ringGeometry args={[0.85, 1.0, 40]} />
        <meshBasicMaterial color={unit.color} transparent opacity={0.85} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      <group position={[0, 0, ranger.base_link_height_m]} ref={(g) => void (refs.current.base = g)}>
        <mesh geometry={baseG} material={MAT.base} position={ranger.base_mesh_origin} castShadow />
        {steerJ.map((j, i) => (
          <group key={j.name} position={j.origin} ref={(g) => void (g && (refs.current.steer[i] = g))}>
            <mesh geometry={steerG} material={MAT.steer} position={j.mesh_origin ?? [0, 0, 0]} />
            {wheelJ[i] && (
              <group position={wheelJ[i].origin} ref={(g) => void (g && (refs.current.wheel[i] = g))}>
                <mesh geometry={wheelG} material={MAT.wheel} rotation={rpy(wheelJ[i])} />
              </group>
            )}
          </group>
        ))}
      </group>
      <mesh position={[0, 0, mast.bottom_z_above_floor + mastH / 2]} rotation={[Math.PI / 2, 0, 0]} material={MAT.mast}>
        <cylinderGeometry args={[mast.radius, mast.radius, mastH, 16]} />
      </mesh>
      <group position={[0, 0, topZ]}>
        <mesh geometry={lBase} material={MAT.leicaBase} />
        <group ref={(g) => void (refs.current.upper = g)}>
          <mesh geometry={lUpper} material={MAT.leica} />
          <group position={mirrorOrigin} ref={(g) => void (refs.current.mirror = g)}>
            <mesh geometry={lMirror} material={MAT.mirror} position={[0, 0, -mirrorOrigin[2]]} />
          </group>
        </group>
      </group>
    </group>
  );
}

// Fixed scanner on a short steel post on a catwalk deck. The unit pose is the scanner's optical centre, so the
// mount plane sits optical_centre_above_mount_m below it and the post runs from the deck up to that plane.
// The scanner never moves: it only spins while one of its captures is running, like the other units.
export function FixedModel({ unit, run, leica }: { unit: UnitInfo; run: Run; leica: LeicaModel }) {
  const refs = useRef<{ upper: THREE.Group | null; mirror: THREE.Group | null; root: THREE.Group | null }>({ upper: null, mirror: null, root: null });
  const spin = useRef(0);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const track = run.tracks[unit.id];
  const caps = useMemo(() => run.captures.filter((c) => c.unit === unit.id), [run, unit.id]);
  const lBase = geom(`${ASSET_BASE}/leica_rtc/rtc_base.glb`);
  const lUpper = geom(`${ASSET_BASE}/leica_rtc/rtc_upper.glb`);
  const lMirror = geom(`${ASSET_BASE}/leica_rtc/rtc_mirror.glb`);
  const mirrorOrigin = leica.links.find((l) => l.name === "rtc_mirror")?.joint?.origin ?? [0, 0, leica.optical_centre_above_mount_m];
  const post = useMemo(() => new THREE.MeshStandardMaterial({ color: "#64748b", metalness: 0.6, roughness: 0.4 }), []);

  useFrame(() => {
    const r = refs.current;
    if (!r.root) return;
    if (!track) {
      r.root.visible = false;
      return;
    }
    const t = clock.t;
    sampleTrack(track, t, tmp);
    r.root.visible = true;
    r.root.position.set(tmp.x, tmp.y, tmp.z);
    r.root.rotation.z = tmp.yaw;
    let active: CaptureEv | null = null;
    for (const c of caps) {
      if (t >= c.t0 && t <= c.t1) {
        active = c;
        break;
      }
    }
    if (r.upper) {
      if (active) spin.current = ((t - active.t0) / 3.0) * Math.PI * 2;
      r.upper.rotation.z = spin.current;
    }
    if (r.mirror) r.mirror.rotation.y = active ? t * 60 : t * 0.5;
  });

  // local frame: origin at the optical centre
  const mountZ = -leica.optical_centre_above_mount_m;
  const postH = Math.max(FIXED_POST_HEIGHT - leica.optical_centre_above_mount_m, 0.05);
  return (
    <group ref={(g) => void (refs.current.root = g)}>
      <mesh position={[0, 0, mountZ - postH / 2]} rotation={[Math.PI / 2, 0, 0]} material={post}>
        <cylinderGeometry args={[0.05, 0.05, postH, 12]} />
      </mesh>
      <mesh position={[0, 0, mountZ - postH + 0.02]} material={post}>
        <boxGeometry args={[0.4, 0.4, 0.04]} />
      </mesh>
      <group position={[0, 0, mountZ]}>
        <mesh geometry={lBase} material={MAT.leicaBase} />
        <group ref={(g) => void (refs.current.upper = g)}>
          <mesh geometry={lUpper} material={MAT.leica} />
          <group position={mirrorOrigin} ref={(g) => void (refs.current.mirror = g)}>
            <mesh geometry={lMirror} material={MAT.mirror} position={[0, 0, -mirrorOrigin[2]]} />
          </group>
        </group>
      </group>
    </group>
  );
}

// Crane geometry (metres). The bridge spans the hangar in Y and travels in X; the unit pose is the scanner
// optical centre, which hangs HOOK_ABOVE_SCANNER below the hook block (RTC700 mounted upside down).
const BRIDGE = { halfSpan: 35, beamZ: 20.6, beamH: 1.2, beamW: 0.5, beamGap: 0.9, trolleyZ: 21.5 };
const MOUNT_ABOVE_OPTICAL = 0.145; // inverted: mount plane sits above the optical centre
const HOOK_ABOVE_SCANNER = 0.9;

export function CraneModel({ unit, run, leica }: { unit: UnitInfo; run: Run; leica: LeicaModel }) {
  const refs = useRef<{
    bridge: THREE.Group | null; trolley: THREE.Group | null; cable: THREE.Mesh | null; hook: THREE.Group | null;
    plumb: THREE.Mesh | null; spreader: THREE.Group | null; ring: THREE.Mesh | null;
    heads: (THREE.Group | null)[]; uppers: (THREE.Group | null)[]; mirrors: (THREE.Group | null)[];
  }>({ bridge: null, trolley: null, cable: null, hook: null, plumb: null, spreader: null, ring: null, heads: [], uppers: [], mirrors: [] });
  // one scanner head per sensor id (a single id keeps the original single-head model)
  const nHeads = Math.max(unit.sensors.length, 1);
  const multi = nHeads > 1;
  const headY = useMemo(() => Array.from({ length: nHeads }, (_, i) => (i - (nHeads - 1) / 2) * CRANE_HEAD_SPACING), [nHeads]);
  const spin = useRef<number[]>([]);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const track = run.tracks[unit.id];
  const caps = useMemo(() => run.captures.filter((c) => c.unit === unit.id), [run, unit.id]);
  const mat = useMemo(() => new THREE.MeshStandardMaterial({ color: unit.color, metalness: 0.3, roughness: 0.5 }), [unit.color]);
  const steel = useMemo(() => new THREE.MeshStandardMaterial({ color: "#64748b", metalness: 0.6, roughness: 0.4 }), []);
  const ghost = useMemo(() => new THREE.MeshBasicMaterial({ color: unit.color, transparent: true, opacity: 0.28, depthWrite: false }), [unit.color]);

  const lBase = geom(`${ASSET_BASE}/leica_rtc/rtc_base.glb`);
  const lUpper = geom(`${ASSET_BASE}/leica_rtc/rtc_upper.glb`);
  const lMirror = geom(`${ASSET_BASE}/leica_rtc/rtc_mirror.glb`);
  const mirrorOrigin = leica.links.find((l) => l.name === "rtc_mirror")?.joint?.origin ?? [0, 0, leica.optical_centre_above_mount_m];

  useFrame(({ camera }) => {
    const r = refs.current;
    if (!track || !r.heads[0]) return;
    const t = clock.t;
    sampleTrack(track, t, tmp);
    const { x, y, z } = tmp;
    if (r.bridge) r.bridge.position.x = x;
    if (r.trolley) r.trolley.position.set(x, y, BRIDGE.trolleyZ);
    const hookBottom = z + HOOK_ABOVE_SCANNER;
    const hookTop = hookBottom + 0.4;
    if (r.hook) r.hook.position.set(x, y, hookBottom);
    if (r.cable) {
      const len = Math.max(BRIDGE.trolleyZ - hookTop, 0.01);
      r.cable.scale.y = len;
      r.cable.position.set(x, y, hookTop + len / 2);
    }
    // inverted scanner: sensor frame = world rotated by pi about X, then the unit yaw about Z
    const cy = Math.cos(tmp.yaw), sy = Math.sin(tmp.yaw);
    if (r.spreader) r.spreader.rotation.z = tmp.yaw;
    for (let i = 0; i < nHeads; i++) {
      const h = r.heads[i];
      if (!h) continue;
      const off = headY[i];
      h.position.set(x - sy * off, y + cy * off, z + MOUNT_ABOVE_OPTICAL);
      h.rotation.set(Math.PI, 0, tmp.yaw, "ZYX");
    }
    if (r.plumb) {
      r.plumb.scale.y = Math.max(z, 0.01);
      r.plumb.position.set(x, y, z / 2);
    }
    for (let i = 0; i < nHeads; i++) {
      // the capturing head spins; a capture whose sensor id matches no head spins every head
      let active: CaptureEv | null = null;
      for (const c of caps) {
        if (t >= c.t0 && t <= c.t1 && (!multi || c.sensor === unit.sensors[i] || !unit.sensors.includes(c.sensor))) { active = c; break; }
      }
      const up = r.uppers[i], mi = r.mirrors[i];
      if (up) {
        if (active) spin.current[i] = ((t - active.t0) / 3.0) * Math.PI * 2;
        up.rotation.z = spin.current[i] ?? 0;
      }
      if (mi) mi.rotation.y = active ? t * 60 : t * 0.5;
    }
    if (r.ring) {
      const d = camera.position.distanceTo(r.ring.position.set(x, y, 0.04));
      const k = Math.min(Math.max(d / 18, 1), 6);
      r.ring.scale.set(k, k, 1);
    }
  });

  const half = BRIDGE.halfSpan;
  const spanLen = half * 2;
  return (
    <group>
      {/* floor beacon + plumb line so the height of the hanging scanner is readable */}
      <mesh ref={(m) => void (refs.current.ring = m)}>
        <ringGeometry args={[0.85, 1.0, 40]} />
        <meshBasicMaterial color={unit.color} transparent opacity={0.85} depthWrite={false} side={THREE.DoubleSide} />
      </mesh>
      <mesh ref={(m) => void (refs.current.plumb = m)} rotation={[Math.PI / 2, 0, 0]} material={ghost}>
        <cylinderGeometry args={[0.04, 0.04, 1, 6]} />
      </mesh>

      {/* bridge: two girders spanning Y, end trucks, travels in X */}
      <group ref={(g) => void (refs.current.bridge = g)}>
        {[-1, 1].map((sx) => (
          <mesh key={sx} position={[sx * BRIDGE.beamGap, 0, BRIDGE.beamZ]} material={mat}>
            <boxGeometry args={[BRIDGE.beamW, spanLen, BRIDGE.beamH]} />
          </mesh>
        ))}
        {[-1, 1].map((sy) => (
          <mesh key={sy} position={[0, sy * (half + 0.2), BRIDGE.beamZ]} material={steel}>
            <boxGeometry args={[BRIDGE.beamGap * 2 + 1.4, 1.4, 1.5]} />
          </mesh>
        ))}
      </group>

      {/* trolley, hoist cable, hook block, bracket */}
      <group ref={(g) => void (refs.current.trolley = g)}>
        <mesh material={steel}>
          <boxGeometry args={[BRIDGE.beamGap * 2 + 1.0, 1.6, 0.6]} />
        </mesh>
      </group>
      <mesh ref={(m) => void (refs.current.cable = m)} rotation={[Math.PI / 2, 0, 0]} material={steel}>
        <cylinderGeometry args={[0.03, 0.03, 1, 6]} />
      </mesh>
      <group ref={(g) => void (refs.current.hook = g)}>
        <mesh position={[0, 0, 0.2]} material={mat}>
          <boxGeometry args={[0.5, 0.4, 0.4]} />
        </mesh>
        {!multi && (
          /* bracket from the hook block down to the scanner mount plane */
          <mesh position={[0, 0, -(HOOK_ABOVE_SCANNER - MOUNT_ABOVE_OPTICAL) / 2]} rotation={[Math.PI / 2, 0, 0]} material={steel}>
            <cylinderGeometry args={[0.03, 0.03, HOOK_ABOVE_SCANNER - MOUNT_ABOVE_OPTICAL, 8]} />
          </mesh>
        )}
        {multi && (
          /* spreader beam under the hook block (turns with the carrier yaw), one drop rod per head */
          <group ref={(g) => void (refs.current.spreader = g)}>
            <mesh position={[0, 0, -0.1]} material={steel}>
              <boxGeometry args={[0.22, (nHeads - 1) * CRANE_HEAD_SPACING + 0.8, 0.16]} />
            </mesh>
            {headY.map((hy, i) => {
              const rod = HOOK_ABOVE_SCANNER - MOUNT_ABOVE_OPTICAL - 0.18;
              return (
                <mesh key={i} position={[0, hy, -0.18 - rod / 2]} rotation={[Math.PI / 2, 0, 0]} material={steel}>
                  <cylinderGeometry args={[0.03, 0.03, rod, 8]} />
                </mesh>
              );
            })}
          </group>
        )}
      </group>

      {/* RTC700 hanging upside down at the unit pose (optical centre) */}
      {headY.map((_, i) => (
        <group key={i} ref={(g) => void (refs.current.heads[i] = g)}>
          <mesh geometry={lBase} material={MAT.leicaBase} />
          <group ref={(g) => void (refs.current.uppers[i] = g)}>
            <mesh geometry={lUpper} material={MAT.leica} />
            <group position={mirrorOrigin} ref={(g) => void (refs.current.mirrors[i] = g)}>
              <mesh geometry={lMirror} material={MAT.mirror} position={[0, 0, -mirrorOrigin[2]]} />
            </group>
          </group>
        </group>
      ))}
    </group>
  );
}

export function Robots({ run, ranger, leica }: { run: Run; ranger: RangerModel | null; leica: LeicaModel | null }) {
  const show = useStore((s) => s.layers.robots);
  if (!show) return null;
  return (
    <>
      {run.units.map((u) =>
        u.kind === "crane" ? (
          leica ? <CraneModel key={u.id} unit={u} run={run} leica={leica} /> : null
        ) : u.kind === "fixed" ? (
          leica ? <FixedModel key={u.id} unit={u} run={run} leica={leica} /> : null
        ) : ranger && leica ? (
          <RoverModel key={u.id} unit={u} run={run} ranger={ranger} leica={leica} />
        ) : null,
      )}
    </>
  );
}
