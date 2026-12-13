import { useGLTF } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { ASSET_BASE, type LeicaModel, type RangerModel } from "./assets";
import { sampleTrack, type CaptureEv, type Run, type Sample, type UnitInfo } from "./model";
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
  crane: new THREE.MeshStandardMaterial({ color: "#f59e0b", metalness: 0.3, roughness: 0.5 }),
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
  const mastH = mast.top_z_above_floor - mast.bottom_z_above_floor;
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
        <meshBasicMaterial color="#22d3ee" transparent opacity={0.85} depthWrite={false} side={THREE.DoubleSide} />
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
      <group position={[0, 0, mast.top_z_above_floor]}>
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

export function CraneModel({ unit, run }: { unit: UnitInfo; run: Run }) {
  const ref = useRef<THREE.Group>(null);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const track = run.tracks[unit.id];
  useFrame(() => {
    if (!ref.current || !track) return;
    sampleTrack(track, clock.t, tmp);
    ref.current.position.set(tmp.x, tmp.y, tmp.z);
  });
  return (
    <group ref={ref}>
      <mesh material={MAT.crane}>
        <boxGeometry args={[1.6, 1.6, 0.9]} />
      </mesh>
      <mesh position={[0, 0, 0.9]} material={MAT.leica}>
        <boxGeometry args={[0.15, 0.24, 0.23]} />
      </mesh>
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
          <CraneModel key={u.id} unit={u} run={run} />
        ) : ranger && leica ? (
          <RoverModel key={u.id} unit={u} run={run} ranger={ranger} leica={leica} />
        ) : null,
      )}
    </>
  );
}
