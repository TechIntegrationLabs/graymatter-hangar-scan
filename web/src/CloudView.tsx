import { OrbitControls } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { Cloud } from "./ply";

export type CloudCam = "iso" | "top" | "side" | "under";

interface Box {
  c: THREE.Vector3;
  size: THREE.Vector3;
  r: number;
}

function bounds(cloud: Cloud): Box {
  const lo = new THREE.Vector3(Infinity, Infinity, Infinity);
  const hi = new THREE.Vector3(-Infinity, -Infinity, -Infinity);
  const step = Math.max(1, Math.floor(cloud.n / 50000));
  const v = new THREE.Vector3();
  for (let i = 0; i < cloud.n; i += step) {
    v.set(cloud.pos[i * 3], cloud.pos[i * 3 + 1], cloud.pos[i * 3 + 2]);
    lo.min(v);
    hi.max(v);
  }
  const size = hi.clone().sub(lo);
  return { c: lo.clone().add(hi).multiplyScalar(0.5), size, r: Math.max(size.length() / 2, 0.05) };
}

const STOPS = ["#1f6f74", "#3fb8a6", "#7ef5c9", "#e6fff6"].map((c) => new THREE.Color(c));

function Points({ cloud, box }: { cloud: Cloud; box: Box }) {
  const geo = useMemo(() => {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.BufferAttribute(cloud.pos, 3));
    const col = new Float32Array(cloud.n * 3);
    const z0 = box.c.z - box.size.z / 2;
    const span = Math.max(box.size.z, 1e-6);
    const c = new THREE.Color();
    const k = STOPS.length - 1;
    for (let i = 0; i < cloud.n; i++) {
      const f = Math.min(Math.max((cloud.pos[i * 3 + 2] - z0) / span, 0), 1) * k;
      const a = Math.min(Math.floor(f), k - 1);
      c.copy(STOPS[a]).lerp(STOPS[a + 1], f - a);
      col.set([c.r, c.g, c.b], i * 3);
    }
    g.setAttribute("color", new THREE.BufferAttribute(col, 3));
    g.boundingSphere = new THREE.Sphere(box.c.clone(), box.r * 1.5);
    return g;
  }, [cloud, box]);
  useEffect(() => () => geo.dispose(), [geo]);
  // point size in world units: about the mean spacing of the preview so the surface reads as solid
  const size = Math.max(box.r / 260, 0.0025);
  return (
    <points geometry={geo}>
      <pointsMaterial size={size} sizeAttenuation vertexColors />
    </points>
  );
}

function Rig({ box, view }: { box: Box; view: CloudCam }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const ctl = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const size = useThree((s) => s.size);
  useEffect(() => {
    const d = (box.r / Math.tan((camera.fov * Math.PI) / 360)) * (size.width < size.height ? 1.7 : 1.15);
    const c = box.c;
    const dir =
      view === "top" ? new THREE.Vector3(0, -0.001, 1) : view === "side" ? new THREE.Vector3(0, -1, 0.08) : view === "under" ? new THREE.Vector3(0.25, -0.35, -1) : new THREE.Vector3(-0.7, -0.85, 0.55);
    camera.position.copy(c).add(dir.normalize().multiplyScalar(d));
    camera.near = d / 200;
    camera.far = d * 10;
    camera.updateProjectionMatrix();
    ctl.current?.target.copy(c);
    ctl.current?.update();
  }, [box, view, camera, size.width, size.height]);
  return <OrbitControls ref={ctl} makeDefault enableDamping dampingFactor={0.12} />;
}

export default function CloudView({ cloud, view }: { cloud: Cloud; view: CloudCam }) {
  const box = useMemo(() => bounds(cloud), [cloud]);
  return (
    <Canvas camera={{ fov: 35, up: [0, 0, 1], position: [-5, -5, 3] }} dpr={[1, 2]} gl={{ antialias: true, alpha: true, preserveDrawingBuffer: true }}>
      <Points cloud={cloud} box={box} />
      <Rig box={box} view={view} />
    </Canvas>
  );
}
