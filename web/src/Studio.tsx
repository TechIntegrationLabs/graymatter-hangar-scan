import { Environment, Html, Lightformer, OrbitControls, RoundedBox, useGLTF } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo } from "react";
import * as THREE from "three";
import { ASSET_BASE, useModels, type LeicaModel, type RangerModel } from "./assets";
import type { UnitType } from "./derive";
import { CRANE_HEAD_SPACING } from "./model";
import { Nut, SMAT, ScannerModel } from "./ScannerModel";

// Studio render of the real product models (AgileX Ranger Mini URDF meshes, Leica RTC datasheet-dimension
// proxy, 145 mm survey sphere) on a light background, with callout labels anchored to the parts.

function geom(url: string): THREE.BufferGeometry {
  const g = useGLTF(url);
  let out: THREE.BufferGeometry | null = null;
  g.scene.traverse((o) => {
    if (!out && (o as THREE.Mesh).isMesh) out = (o as THREE.Mesh).geometry;
  });
  return out ?? new THREE.BufferGeometry();
}

const M = {
  body: new THREE.MeshStandardMaterial({ color: "#eef2f3", metalness: 0.08, roughness: 0.42 }),
  dark: new THREE.MeshStandardMaterial({ color: "#2b3438", metalness: 0.25, roughness: 0.55 }),
  mirror: new THREE.MeshStandardMaterial({ color: "#1c3d44", metalness: 0.9, roughness: 0.14, emissive: "#0b3b36", emissiveIntensity: 0.25 }),
  chassis: new THREE.MeshStandardMaterial({ color: "#c7cfd3", metalness: 0.35, roughness: 0.45 }),
  steer: new THREE.MeshStandardMaterial({ color: "#8d989e", metalness: 0.5, roughness: 0.4 }),
  tyre: new THREE.MeshStandardMaterial({ color: "#1f2427", metalness: 0.05, roughness: 0.9 }),
  alu: new THREE.MeshStandardMaterial({ color: "#a9b3b8", metalness: 0.7, roughness: 0.32 }),
  steel: new THREE.MeshStandardMaterial({ color: "#5d6a70", metalness: 0.6, roughness: 0.4 }),
  sphere: new THREE.MeshStandardMaterial({ color: "#ffffff", metalness: 0.0, roughness: 0.35 }),
  accent: new THREE.MeshStandardMaterial({ color: "#2fae93", metalness: 0.3, roughness: 0.45 }),
};

export interface CalloutDef {
  id: string;
  label: string;
  at: [number, number, number];
  side: "left" | "right";
}

function Callout({ c }: { c: CalloutDef }) {
  return (
    <Html position={c.at} zIndexRange={[20, 0]} style={{ pointerEvents: "none" }}>
      <div className={`co ${c.side}`}>
        <i className="dot" />
        <b className="ln" />
        <span className="tx">{c.label}</span>
      </div>
    </Html>
  );
}

function Leica({ inverted = false }: { leica?: LeicaModel; inverted?: boolean }) {
  return (
    <group rotation={inverted ? [Math.PI, 0, 0] : [0, 0, 0]}>
      <ScannerModel />
    </group>
  );
}

function SurveySphere({ at, stand }: { at: [number, number, number]; stand: number }) {
  const g = geom(`${ASSET_BASE}/targets/sphere145.glb`);
  return (
    <group position={at}>
      <mesh geometry={g} material={M.sphere} castShadow />
      {stand > 0 && (
        <>
          <mesh position={[0, 0, -stand / 2 - 0.06]} rotation={[Math.PI / 2, 0, 0]} material={M.steel}>
            <cylinderGeometry args={[0.012, 0.012, stand, 10]} />
          </mesh>
          <mesh position={[0, 0, -stand - 0.06]} rotation={[Math.PI / 2, 0, 0]} material={M.dark}>
            <cylinderGeometry args={[0.12, 0.14, 0.02, 24]} />
          </mesh>
        </>
      )}
    </group>
  );
}

/** Rover with the scanner on its mast (high) or on a short riser (low). Returns callouts in model space. */
function Rover({ ranger, leica, mastZ }: { ranger: RangerModel; leica: LeicaModel; mastZ: number }) {
  const baseG = geom(`${ASSET_BASE}/ranger_mini/${ranger.base_mesh}`);
  const steerG = geom(`${ASSET_BASE}/ranger_mini/steering_wheel.glb`);
  const wheelG = geom(`${ASSET_BASE}/ranger_mini/wheel_v3.glb`);
  const steerJ = ranger.joints.filter((j) => j.type === "revolute");
  const wheelJ = ranger.joints.filter((j) => j.type === "continuous");
  const mast = ranger.mast;
  const topZ = Math.max(mastZ - leica.optical_centre_above_mount_m, mast.bottom_z_above_floor + 0.02);
  const mastH = topZ - mast.bottom_z_above_floor;
  return (
    <group>
      <group position={[0, 0, ranger.base_link_height_m]}>
        <mesh geometry={baseG} material={M.chassis} position={ranger.base_mesh_origin} castShadow />
        {steerJ.map((j, i) => (
          <group key={j.name} position={j.origin}>
            <mesh geometry={steerG} material={M.steer} position={j.mesh_origin ?? [0, 0, 0]} />
            {wheelJ[i] && (
              <group position={wheelJ[i].origin}>
                <mesh geometry={wheelG} material={M.tyre} rotation={wheelJ[i].mesh_rpy ?? [0, 0, 0]} />
              </group>
            )}
          </group>
        ))}
      </group>
      <mesh position={[0, 0, mast.bottom_z_above_floor + mastH / 2]} rotation={[Math.PI / 2, 0, 0]} material={M.alu}>
        <cylinderGeometry args={[Math.max(mast.radius, 0.03), Math.max(mast.radius, 0.03), mastH, 20]} />
      </mesh>
      <group position={[0, 0, topZ]}>
        <Leica />
      </group>
    </group>
  );
}

/** Bolt heads in a grid on a plate face that looks along +X (or -X with flip). */
function Bolts({ at, cols, rows, dy, dz, flip = false }: { at: [number, number, number]; cols: number; rows: number; dy: number; dz: number; flip?: boolean }) {
  const out: React.ReactNode[] = [];
  for (let i = 0; i < cols; i++)
    for (let j = 0; j < rows; j++)
      out.push(<Nut key={`${i}-${j}`} r={0.011} t={0.012} position={[at[0], at[1] + (i - (cols - 1) / 2) * dy, at[2] + (j - (rows - 1) / 2) * dz]} rotation={[0, 0, flip ? -Math.PI / 2 : Math.PI / 2]} />);
  return <>{out}</>;
}

/**
 * Three inverted RTC700 heads on a spreader under the crane hook block (same spacing and heights as the
 * replay). The block, sheave, shackle and I-beam spreader are drawn as engineered parts for the studio
 * view; their exact shape is illustrative, only the head spacing and optical centre heights are data.
 */
function CraneCluster({ leica, heads, opticalZ }: { leica: LeicaModel; heads: number; opticalZ: number }) {
  const ys = Array.from({ length: heads }, (_, i) => (i - (heads - 1) / 2) * CRANE_HEAD_SPACING);
  const oc = leica.optical_centre_above_mount_m;
  const beamZ = opticalZ + 0.8; // spreader centre line
  const beamL = (heads - 1) * CRANE_HEAD_SPACING + 0.5;
  const blockZ = beamZ + 0.62; // hook block centre
  const mountZ = opticalZ + oc; // inverted scanner mount plane
  const hangerTop = beamZ - 0.09;
  const plateGap = 0.16;
  return (
    <group>
      {/* wire ropes up to the trolley */}
      {[-0.11, 0.11].map((y) => (
        <mesh key={y} position={[0, y, blockZ + 0.85]} rotation={[Math.PI / 2, 0, 0]} material={M.steel}>
          <cylinderGeometry args={[0.009, 0.009, 1.3, 10]} />
        </mesh>
      ))}
      {/* sheave between the side plates */}
      <group position={[0, 0, blockZ + 0.12]}>
        <mesh rotation={[0, 0, Math.PI / 2]} material={M.steel}>
          <cylinderGeometry args={[0.1, 0.1, plateGap - 0.03, 40]} />
        </mesh>
        <mesh rotation={[0, Math.PI / 2, 0]} material={SMAT.anod}>
          <torusGeometry args={[0.105, 0.016, 12, 48]} />
        </mesh>
        <mesh rotation={[0, 0, Math.PI / 2]} material={SMAT.anodLight}>
          <cylinderGeometry args={[0.022, 0.022, plateGap + 0.09, 20]} />
        </mesh>
      </group>
      {/* side plates with bolts, axle nuts and a mint safety band */}
      {[-1, 1].map((s) => (
        <group key={s}>
          <RoundedBox args={[0.035, 0.34, 0.42]} radius={0.012} smoothness={3} position={[s * (plateGap / 2 + 0.0175), 0, blockZ]} material={M.dark} castShadow />
          <mesh position={[s * (plateGap / 2 + 0.036), 0, blockZ - 0.06]} material={M.accent}>
            <boxGeometry args={[0.002, 0.3, 0.05]} />
          </mesh>
          <Bolts at={[s * (plateGap / 2 + 0.041), 0, blockZ - 0.14]} cols={3} rows={2} dy={0.1} dz={0.05} flip={s < 0} />
          <Nut r={0.03} t={0.02} position={[s * (plateGap / 2 + 0.05), 0, blockZ + 0.12]} rotation={[0, 0, Math.PI / 2]} />
        </group>
      ))}
      {/* lower crosshead and shackle down to the spreader lug */}
      <RoundedBox args={[plateGap + 0.07, 0.2, 0.07]} radius={0.015} smoothness={3} position={[0, 0, blockZ - 0.24]} material={SMAT.anod} castShadow />
      <mesh position={[0, 0, blockZ - 0.38]} rotation={[0, Math.PI / 2, 0]} material={M.steel}>
        <torusGeometry args={[0.065, 0.016, 12, 32, Math.PI * 2]} />
      </mesh>
      {/* spreader: I-beam with end plates, a centre lifting lug and one hanger per head */}
      <group position={[0, 0, beamZ]}>
        <mesh position={[0, 0, 0.075]} material={M.steel} castShadow>
          <boxGeometry args={[0.16, beamL, 0.016]} />
        </mesh>
        <mesh position={[0, 0, -0.075]} material={M.steel} castShadow>
          <boxGeometry args={[0.16, beamL, 0.016]} />
        </mesh>
        <mesh material={M.steel}>
          <boxGeometry args={[0.012, beamL, 0.134]} />
        </mesh>
        {[-1, 1].map((s) => (
          <mesh key={s} position={[0, s * (beamL / 2 + 0.006), 0]} material={SMAT.anod}>
            <boxGeometry args={[0.17, 0.012, 0.17]} />
          </mesh>
        ))}
        {/* stiffeners every 300 mm */}
        {Array.from({ length: Math.floor(beamL / 0.3) }, (_, i) => -beamL / 2 + 0.15 + i * 0.3).map((y) => (
          <mesh key={y} position={[0, y, 0]} material={M.steel}>
            <boxGeometry args={[0.15, 0.008, 0.134]} />
          </mesh>
        ))}
        <RoundedBox args={[0.02, 0.12, 0.14]} radius={0.008} smoothness={2} position={[0, 0, 0.15]} material={SMAT.anod} />
        <mesh position={[0, 0, 0.17]} rotation={[0, 0, Math.PI / 2]} material={SMAT.anodLight}>
          <cylinderGeometry args={[0.014, 0.014, 0.06, 16]} />
        </mesh>
      </group>
      {ys.map((y, i) => (
        <group key={i}>
          {/* bolted clamp under the bottom flange */}
          <RoundedBox args={[0.13, 0.1, 0.03]} radius={0.006} smoothness={2} position={[0, y, beamZ - 0.098]} material={SMAT.anod} />
          {[-0.04, 0.04].map((dx) => (
            <Nut key={dx} r={0.01} t={0.012} position={[dx, y, beamZ - 0.116]} rotation={[Math.PI / 2, 0, 0]} />
          ))}
          {/* hanger tube and the scanner mounting plate */}
          <mesh position={[0, y, (hangerTop + mountZ) / 2 - 0.01]} rotation={[Math.PI / 2, 0, 0]} material={M.alu}>
            <cylinderGeometry args={[0.022, 0.022, hangerTop - mountZ - 0.03, 16]} />
          </mesh>
          <mesh position={[0, y, mountZ + 0.008]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anod}>
            <cylinderGeometry args={[0.075, 0.075, 0.016, 32]} />
          </mesh>
          <group position={[0, y, mountZ]}>
            <Leica leica={leica} inverted />
          </group>
        </group>
      ))}
    </group>
  );
}

let _shadow: THREE.CanvasTexture | null = null;
function shadowTex() {
  if (_shadow) return _shadow;
  const c = document.createElement("canvas");
  c.width = c.height = 256;
  const g = c.getContext("2d")!;
  const r = g.createRadialGradient(128, 128, 8, 128, 128, 128);
  r.addColorStop(0, "rgba(20,30,35,0.42)");
  r.addColorStop(0.55, "rgba(20,30,35,0.16)");
  r.addColorStop(1, "rgba(20,30,35,0)");
  g.fillStyle = r;
  g.fillRect(0, 0, 256, 256);
  _shadow = new THREE.CanvasTexture(c);
  return _shadow;
}

interface Framing {
  target: [number, number, number];
  cam: [number, number, number];
}

function Rig({ f }: { f: Framing }) {
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  useEffect(() => {
    const narrow = size.width < size.height * 0.9;
    const k = narrow ? 1.5 : 1.28;
    // shift the projection so the model sits right of the title on wide screens and below it on phones
    const cam = camera as THREE.PerspectiveCamera;
    if (narrow) cam.setViewOffset(size.width, size.height, 0, -size.height * 0.1, size.width, size.height);
    else cam.setViewOffset(size.width, size.height, -size.width * 0.13, -size.height * 0.03, size.width, size.height);
    cam.updateProjectionMatrix();
    camera.position.set(f.target[0] + (f.cam[0] - f.target[0]) * k, f.target[1] + (f.cam[1] - f.target[1]) * k, f.target[2] + (f.cam[2] - f.target[2]) * k);
    camera.lookAt(...f.target);
  }, [f, camera, size.width, size.height]);
  return <OrbitControls makeDefault target={f.target} autoRotate autoRotateSpeed={0.55} enableDamping enablePan={false} minDistance={0.8} maxDistance={9} maxPolarAngle={Math.PI * 0.62} />;
}

export type StudioType = UnitType | "scanner";

function Model({ type, heads, mastZ, callouts }: { type: StudioType; heads: number; mastZ: number; callouts: boolean }) {
  const models = useModels();
  if (!models) return null;
  const { ranger, leica } = models;
  const oc = leica.optical_centre_above_mount_m;
  let parts: React.ReactNode;
  let cs: CalloutDef[];
  if (type === "scanner") {
    // one head at 4x scale on a short stand, so the parts read at product-shot size
    parts = (
      <group scale={4} position={[0, 0, 0.32]}>
        <ScannerModel />
        <mesh position={[0, 0, -0.04]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anod}>
          <cylinderGeometry args={[0.03, 0.045, 0.08, 32]} />
        </mesh>
      </group>
    );
    const k = 4, z0 = 0.32;
    cs = [
      { id: "mirror", label: "Rotating mirror drum", at: [0.05 * k, 0, z0 + 0.12 * k], side: "right" },
      { id: "axis", label: "Mirror axis, 145 mm above mount", at: [0, 0.12 * k, z0 + 0.145 * k], side: "right" },
      { id: "fork", label: "Fork housing, turns 360 deg", at: [0, -0.09 * k, z0 + 0.205 * k], side: "left" },
      { id: "cam", label: "Camera windows", at: [0.06 * k, -0.09 * k, z0 + 0.12 * k], side: "left" },
      { id: "base", label: "Base ring and status light", at: [0.06 * k, 0, z0 + 0.03 * k], side: "left" },
    ];
  } else if (type === "crane") {
    const z = 1.25;
    parts = (
      <>
        <CraneCluster leica={leica} heads={heads} opticalZ={z} />
        <SurveySphere at={[0.55, 1.05, 0.62]} stand={0.5} />
      </>
    );
    const yEnd = ((heads - 1) / 2) * CRANE_HEAD_SPACING;
    cs = [
      { id: "hook", label: "Hook block and sheave", at: [0.11, 0, z + 1.5], side: "left" },
      { id: "beam", label: "Spreader beam", at: [0, yEnd + 0.25, z + 0.85], side: "right" },
      { id: "head", label: `Scanner head, inverted (x${heads})`, at: [0.06, -yEnd, z + oc * 0.6], side: "left" },
      { id: "mirror", label: "Mirror axis", at: [0, yEnd, z], side: "right" },
      { id: "sphere", label: "Survey sphere, 145 mm", at: [0.55, 1.05, 0.62], side: "left" },
    ];
  } else {
    const topZ = Math.max(mastZ - oc, ranger.mast.bottom_z_above_floor + 0.02);
    parts = (
      <>
        <Rover ranger={ranger} leica={leica} mastZ={mastZ} />
        <SurveySphere at={[0.75, 0.55, Math.max(mastZ * 0.75, 0.55)]} stand={Math.max(mastZ * 0.75, 0.55) - 0.06} />
      </>
    );
    cs = [
      { id: "head", label: "Scanner head", at: [0, 0, topZ + 0.2], side: "left" },
      { id: "mirror", label: "Mirror axis", at: [0, 0, mastZ], side: "right" },
      type === "high"
        ? { id: "mast", label: "Mast, 1.60 m optical centre", at: [0, 0, (ranger.mast.bottom_z_above_floor + topZ) / 2], side: "left" }
        : { id: "mast", label: "Low mount riser", at: [0, 0, (ranger.mast.bottom_z_above_floor + topZ) / 2], side: "left" },
      { id: "base", label: "Rover base", at: [-0.3, 0, ranger.base_link_height_m + 0.02], side: "left" },
      { id: "sphere", label: "Survey sphere, 145 mm", at: [0.75, 0.55, Math.max(mastZ * 0.75, 0.55)], side: "right" },
    ];
  }
  return (
    <>
      {parts}
      {callouts && cs.map((c) => <Callout key={c.id} c={c} />)}
    </>
  );
}

export default function Studio({ type, heads, mastZ, callouts = true }: { type: StudioType; heads: number; mastZ: number; callouts?: boolean }) {
  const f: Framing = useMemo(() => {
    if (type === "scanner") return { target: [0.05, 0, 0.62], cam: [2.6, -2.9, 1.65] };
    if (type === "crane") return { target: [0.1, 0.05, 1.95], cam: [3.3, -3.5, 3.0] };
    if (type === "high") return { target: [0.15, 0.1, 0.85], cam: [2.6, -2.9, 1.75] };
    return { target: [0.15, 0.1, 0.42], cam: [2.0, -2.2, 1.25] };
  }, [type]);
  return (
    <Canvas camera={{ fov: 32, up: [0, 0, 1], near: 0.05, far: 60 }} dpr={[1, 2]} gl={{ antialias: true, alpha: true, preserveDrawingBuffer: true }}>
      <hemisphereLight args={["#ffffff", "#aeb6ba", 0.9]} />
      <ambientLight intensity={0.35} />
      <directionalLight position={[3, -4, 6]} intensity={2.4} />
      <directionalLight position={[-4, 3, 3]} intensity={0.9} color="#dff5ff" />
      <directionalLight position={[0, 5, 1]} intensity={0.5} />
      {/* soft studio reflections from local light panels (no downloaded HDR) */}
      <Environment resolution={128} frames={1}>
        <Lightformer form="rect" intensity={2.2} position={[0, 0, 6]} scale={[8, 8, 1]} />
        <Lightformer form="rect" intensity={1.4} position={[5, -4, 2]} rotation={[0, Math.PI / 2, 0]} scale={[6, 3, 1]} />
        <Lightformer form="rect" intensity={0.8} position={[-5, 3, 2]} rotation={[0, -Math.PI / 2, 0]} scale={[6, 3, 1]} color="#dff5ff" />
        <Lightformer form="ring" intensity={1.2} position={[0, -6, 3]} scale={2} />
      </Environment>
      <mesh position={[0, 0, 0.002]}>
        <planeGeometry args={[3.2, 3.2]} />
        <meshBasicMaterial map={shadowTex()} transparent depthWrite={false} />
      </mesh>
      <Suspense fallback={null}>
        <Model type={type} heads={heads} mastZ={mastZ} callouts={callouts} />
      </Suspense>
      <Rig f={f} />
    </Canvas>
  );
}
