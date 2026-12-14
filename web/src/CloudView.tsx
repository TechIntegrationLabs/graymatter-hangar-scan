import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { cloudMaterial, updateCloudMaterial } from "./cloudMaterial";
import { cloudBounds, fitCamera, pointSpacing, type FitBox } from "./frame";
import type { Cloud } from "./ply";
import { CANVAS_DPR, CAPTURE, FRAMELOOP, applyOrbit } from "./capture";

export type CloudCam = "iso" | "top" | "side" | "under";

type Box = FitBox;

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
  // world size of a point: about the mean spacing; the shader thins and shades it so structure shows
  const world = Math.max(pointSpacing(cloud, box) * 1.05, 0.0015);
  const mat = useMemo(() => cloudMaterial(), []);
  useEffect(() => () => mat.dispose(), [mat]);
  const gl = useThree((s) => s.gl);
  useFrame(({ camera, size: vp }) => {
    updateCloudMaterial(mat, camera as THREE.PerspectiveCamera, vp.height * gl.getPixelRatio(), world, box.c, box.r);
  });
  return <points geometry={geo} material={mat} />;
}

function Rig({ box, view }: { box: Box; view: CloudCam }) {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const ctl = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const size = useThree((s) => s.size);
  const base = useRef({ dist: 0, dir: new THREE.Vector3(), target: new THREE.Vector3() });
  useEffect(() => {
    const dir =
      view === "top" ? new THREE.Vector3(0, -0.03, 1) : view === "side" ? new THREE.Vector3(0, -1, 0.06) : view === "under" ? new THREE.Vector3(0.2, -0.3, -1) : new THREE.Vector3(-0.75, -0.9, 0.55);
    const f = fitCamera(camera, box, dir, size.width / Math.max(size.height, 1), 0.8);
    camera.position.copy(f.pos);
    camera.near = f.dist / 200;
    camera.far = f.dist * 20;
    camera.updateProjectionMatrix();
    if (ctl.current) {
      ctl.current.target.copy(f.target);
      ctl.current.update();
    }
    camera.lookAt(f.target);
    base.current.dist = f.dist;
    base.current.dir.copy(dir);
    base.current.target.copy(f.target);
  }, [box, view, camera, size.width, size.height]);
  useFrame(() => {
    if (applyOrbit(camera, base.current.target, base.current.dist, base.current.dir)) {
      // keep the clip planes around the object at any orbit distance
      const d = camera.position.distanceTo(base.current.target);
      camera.near = d / 200;
      camera.far = d * 20;
      camera.updateProjectionMatrix();
    }
  }, CAPTURE ? -1 : 0);
  return <OrbitControls ref={ctl} makeDefault enabled={!CAPTURE} enableDamping dampingFactor={0.12} />;
}

export default function CloudView({ cloud, view }: { cloud: Cloud; view: CloudCam }) {
  const box = useMemo(() => cloudBounds(cloud), [cloud]);
  return (
    <Canvas camera={{ fov: 35, up: [0, 0, 1], position: [-5, -5, 3] }} dpr={CANVAS_DPR} frameloop={FRAMELOOP} gl={{ antialias: true, alpha: true, preserveDrawingBuffer: true }}>
      <Points cloud={cloud} box={box} />
      <Rig box={box} view={view} />
    </Canvas>
  );
}
