import { Environment, Lightformer, OrbitControls, useGLTF } from "@react-three/drei";
import { StableHtml as Html } from "./StableHtml";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { ASSET_BASE, useModels, type LeicaModel, type RangerModel } from "./assets";
import { CANVAS_DPR, CAPTURE, FRAMELOOP, applyOrbit } from "./capture";
import type { UnitType } from "./derive";
import { CRANE_HEAD_SPACING, FIXED_POST_HEIGHT } from "./model";
import { CraneCarrier, FixedMount, SCANNER, SMAT, ScannerModel } from "./ScannerModel";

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
  /** secondary label, hidden on phones where the stage is too narrow for every label */
  minor?: boolean;
}

function Callout({ c }: { c: CalloutDef }) {
  return (
    <Html position={c.at} zIndexRange={[20, 0]} style={{ pointerEvents: "none" }}>
      <div className={`co ${c.side}${c.minor ? " minor" : ""}`}>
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

/** Crane carrier (hook block, spreader, inverted heads) shared with the Mission scene. */
function CraneCluster({ heads, opticalZ }: { heads: number; opticalZ: number }) {
  return (
    <group position={[0, 0, opticalZ]}>
      <CraneCarrier heads={heads} ropes={1.3} />
    </group>
  );
}

/** A short run of catwalk deck with its guard rail, and the fixed scanner post bolted to it. */
function Catwalk({ deckZ }: { deckZ: number }) {
  const len = 2.4, w = 1.1, railH = 1.1;
  const posts = [-len / 2, 0, len / 2];
  return (
    <group>
      {/* deck grating and its edge channel */}
      <mesh position={[0, 0, deckZ - 0.02]} material={M.dark} castShadow>
        <boxGeometry args={[w, len, 0.04]} />
      </mesh>
      {[-1, 1].map((s) => (
        <mesh key={s} position={[s * (w / 2 + 0.01), 0, deckZ - 0.08]} material={M.steel}>
          <boxGeometry args={[0.02, len, 0.16]} />
        </mesh>
      ))}
      {Array.from({ length: 11 }, (_, i) => -len / 2 + 0.1 + i * 0.22).map((y) => (
        <mesh key={y} position={[0, y, deckZ + 0.001]} material={M.steel}>
          <boxGeometry args={[w - 0.02, 0.012, 0.004]} />
        </mesh>
      ))}
      {/* guard rail on the hall side: posts, top rail, mid rail, kick plate */}
      {posts.map((y) => (
        <mesh key={y} position={[w / 2 - 0.03, y, deckZ + railH / 2]} rotation={[Math.PI / 2, 0, 0]} material={M.accent}>
          <cylinderGeometry args={[0.02, 0.02, railH, 12]} />
        </mesh>
      ))}
      {[railH, railH * 0.5].map((z) => (
        <mesh key={z} position={[w / 2 - 0.03, 0, deckZ + z]} material={M.accent}>
          <cylinderGeometry args={[0.018, 0.018, len, 12]} />
        </mesh>
      ))}
      <mesh position={[w / 2 - 0.03, 0, deckZ + 0.075]} material={M.accent}>
        <boxGeometry args={[0.008, len, 0.15]} />
      </mesh>
      <group position={[-0.1, 0, deckZ + FIXED_POST_HEIGHT]}>
        <FixedMount postH={Math.max(FIXED_POST_HEIGHT - SCANNER.oc, 0.05)} />
      </group>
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
  /** vertical view offset on wide screens, fraction of the height (negative moves the model down) */
  dy?: number;
  /** camera distance factor on phones (default 1.5) */
  kn?: number;
}

function Rig({ f }: { f: Framing }) {
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  const base = useRef({ dist: 0, dir: new THREE.Vector3(), target: new THREE.Vector3() });
  useEffect(() => {
    const narrow = size.width < size.height * 0.9;
    const k = narrow ? f.kn ?? 1.5 : 1.28;
    // shift the projection so the model sits right of the title on wide screens and below it on phones
    const cam = camera as THREE.PerspectiveCamera;
    if (narrow) cam.setViewOffset(size.width, size.height, 0, -size.height * 0.1, size.width, size.height);
    else cam.setViewOffset(size.width, size.height, -size.width * 0.13, size.height * (f.dy ?? -0.03), size.width, size.height);
    cam.updateProjectionMatrix();
    camera.position.set(f.target[0] + (f.cam[0] - f.target[0]) * k, f.target[1] + (f.cam[1] - f.target[1]) * k, f.target[2] + (f.cam[2] - f.target[2]) * k);
    camera.lookAt(...f.target);
    base.current.target.set(...f.target);
    base.current.dir.copy(camera.position).sub(base.current.target);
    base.current.dist = base.current.dir.length();
  }, [f, camera, size.width, size.height]);
  useFrame(() => {
    applyOrbit(camera, base.current.target, base.current.dist, base.current.dir);
  }, CAPTURE ? -1 : 0);
  return <OrbitControls makeDefault enabled={!CAPTURE} target={f.target} autoRotate={!CAPTURE} autoRotateSpeed={0.55} enableDamping enablePan={false} minDistance={0.8} maxDistance={9} maxPolarAngle={Math.PI * 0.62} />;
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
      { id: "axis", label: "Mirror axis", at: [0, 0.12 * k, z0 + 0.145 * k], side: "right" },
      { id: "fork", label: "Rotating fork housing", at: [0, -0.09 * k, z0 + 0.205 * k], side: "left" },
      { id: "cam", label: "Camera windows", at: [0.06 * k, -0.09 * k, z0 + 0.12 * k], side: "left" },
      { id: "base", label: "Base ring and status light", at: [0.06 * k, 0, z0 + 0.03 * k], side: "left" },
    ];
  } else if (type === "crane") {
    const z = 1.25;
    parts = (
      <>
        <CraneCluster heads={heads} opticalZ={z} />
        <SurveySphere at={[0.55, 1.05, 0.62]} stand={0.5} />
      </>
    );
    const yEnd = ((heads - 1) / 2) * CRANE_HEAD_SPACING;
    cs = [
      { id: "hook", label: "Hook block and sheave", at: [0.11, 0, z + 1.5], side: "left" },
      { id: "beam", label: "Spreader beam", at: [0, yEnd + 0.25, z + 0.85], side: "right" },
      { id: "head", label: `Inverted heads (x${heads})`, at: [0.06, yEnd, z + oc * 0.6], side: "right" },
      { id: "mirror", label: "Mirror axis", at: [0, -yEnd, z], side: "left" },
      { id: "sphere", label: "Survey sphere, 145 mm", at: [0.55, 1.05, 0.62], side: "left", minor: true },
    ];
  } else if (type === "fixed") {
    const deckZ = 0.25;
    const oz = deckZ + FIXED_POST_HEIGHT;
    parts = (
      <>
        <Catwalk deckZ={deckZ} />
        <SurveySphere at={[0.2, -0.85, deckZ + 1.2]} stand={1.2 - 0.06} />
      </>
    );
    cs = [
      { id: "head", label: "Scanner head, RTC500", at: [-0.1, 0, oz + 0.05], side: "left" },
      { id: "mirror", label: "Mirror axis", at: [-0.1, 0.1, oz], side: "right" },
      { id: "post", label: "Steel post, bolted to deck", at: [-0.1, 0, deckZ + 0.7], side: "left" },
      { id: "rail", label: "Catwalk guard rail", at: [0.52, -0.9, deckZ + 1.1], side: "right" },
      { id: "sphere", label: "Survey sphere", at: [0.2, -0.85, deckZ + 1.2], side: "left", minor: true },
    ];
  } else {
    // survey sphere on a stand behind the rover, placed so its label clears the other callouts
    const sphere: [number, number, number] = type === "high" ? [-0.7, 0.25, Math.max(mastZ * 0.75, 0.95)] : [0.05, 0.8, 0.95];
    const topZ = Math.max(mastZ - oc, ranger.mast.bottom_z_above_floor + 0.02);
    parts = (
      <>
        <Rover ranger={ranger} leica={leica} mastZ={mastZ} />
        <SurveySphere at={sphere} stand={sphere[2] - 0.06} />
      </>
    );
    cs = [
      { id: "head", label: "Scanner head", at: [0, 0, topZ + 0.2], side: "left" },
      { id: "mirror", label: "Mirror axis", at: [0, 0, mastZ], side: "right" },
      type === "high"
        ? { id: "mast", label: `Mast, ${mastZ.toFixed(2)} m optical centre`, at: [0, 0, (ranger.mast.bottom_z_above_floor + topZ) / 2], side: "right" }
        : { id: "mast", label: "Low mount riser", at: [0, 0, (ranger.mast.bottom_z_above_floor + topZ) / 2], side: "right" },
      { id: "base", label: "Rover base", at: [-0.3, 0, ranger.base_link_height_m + 0.02], side: "left" },
      { id: "sphere", label: "Survey sphere", at: sphere, side: type === "high" ? "left" : "right", minor: true },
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
    // scanner close-up: aim at the middle of the 4x head and stand, so it sits centred in the stage
    if (type === "scanner") return { target: [0.05, 0, 0.74], cam: [3.4, -3.75, 2.05], dy: 0, kn: 1.15 };
    if (type === "crane") return { target: [0.1, 0.05, 1.85], cam: [3.75, -3.95, 3.05] };
    if (type === "fixed") return { target: [0.1, 0, 1.05], cam: [3.5, -3.8, 2.6], kn: 1.7 };
    if (type === "high") return { target: [0.1, 0.1, 0.82], cam: [3.0, -3.35, 1.85] };
    return { target: [0.15, 0.1, 0.42], cam: [2.0, -2.2, 1.25] };
  }, [type]);
  return (
    <Canvas camera={{ fov: 32, up: [0, 0, 1], near: 0.05, far: 60 }} dpr={CANVAS_DPR} frameloop={FRAMELOOP} gl={{ antialias: true, alpha: true, preserveDrawingBuffer: true }}>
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
