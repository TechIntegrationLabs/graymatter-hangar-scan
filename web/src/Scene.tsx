import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { useModels } from "./assets";
import { poseIsSensorHeight, sampleTrack, type Num3, type Run, type Sample } from "./model";
import { Cloud, Collisions, FovWedges, Floor, Hangar, Planned, Stations, TargetScans, Targets, Trails, UnitLabels } from "./Overlays";
import { Robots } from "./Robots";
import { boxOf, cloudBounds, fitCamera, type FitBox } from "./frame";
import type { Cloud as CloudData } from "./ply";
import { CANVAS_DPR, CAPTURE, FRAMELOOP, applyOrbit } from "./capture";
import { PRESENT } from "./present";
import { clock, useStore } from "./store";

const ISO_DIR = new THREE.Vector3(-0.62, -0.72, 0.5);

/** Box around the measured object and every station the units occupied (xy), from the floor to the object top. */
function workBox(run: Run, cloud: CloudData | null): FitBox | null {
  const lo = new THREE.Vector3(Infinity, Infinity, 0), hi = new THREE.Vector3(-Infinity, -Infinity, 2);
  let near = (_: Num3) => true;
  if (cloud && cloud.n > 0) {
    const b = cloudBounds(cloud);
    lo.min(b.lo);
    hi.max(b.hi);
    // calibration stations at the hall corners are not where the work happened: keep the stations
    // within a few object radii (at least 12 m) of the object
    const reach = Math.max(b.r * 3, 12);
    near = (p) => Math.hypot(p[0] - b.c.x, p[1] - b.c.y) <= reach;
  }
  for (const st of run.stations) {
    if (!near(st.pos)) continue;
    lo.x = Math.min(lo.x, st.pos[0] - 1.5);
    lo.y = Math.min(lo.y, st.pos[1] - 1.5);
    hi.x = Math.max(hi.x, st.pos[0] + 1.5);
    hi.y = Math.max(hi.y, st.pos[1] + 1.5);
  }
  if (!isFinite(lo.x)) return null;
  lo.z = Math.min(lo.z, 0);
  return boxOf(lo, hi);
}

function Ticker() {
  const last = useRef(0);
  useFrame((_, dt) => {
    const st = useStore.getState();
    const run = st.run;
    if (!run) return;
    if (st.playing) {
      clock.t += Math.min(dt, 0.1) * st.speed;
      if (clock.t >= run.duration) {
        clock.t = run.duration;
        st.setPlaying(false);
      }
    }
    const now = performance.now();
    if (now - last.current > 90) {
      last.current = now;
      if (Math.abs(st.uiTime - clock.t) > 1e-6) st.tickUi(clock.t);
    }
  });
  return null;
}

function CameraRig({ run }: { run: Run }) {
  const controls = useRef<React.ComponentRef<typeof OrbitControls>>(null);
  const camera = useThree((s) => s.camera);
  const size = useThree((s) => s.size);
  const preset = useStore((s) => s.camPreset);
  const nonce = useStore((s) => s.camNonce);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const prev = useRef(new THREE.Vector3());
  // capture mode: the framing distance and direction the preset chose, for setOrbit
  const base = useRef(0);
  const baseDir = useRef(new THREE.Vector3());
  const picked = useStore((s) => s.followUnit);
  const followUnit = picked && run.tracks[picked] ? picked : run.units.find((u) => u.kind === "rover" && run.tracks[u.id])?.id ?? run.units.find((u) => run.tracks[u.id])?.id;
  const cloudN = useStore((s) => s.cloud?.n ?? 0);
  const followZ = (tmp: Sample) => (poseIsSensorHeight(run.units.find((u) => u.id === followUnit)?.kind) ? tmp.z : 0.9);

  useEffect(() => {
    const c = controls.current;
    if (!c) return;
    const narrow = window.innerWidth < 760;
    const aspect = size.width / Math.max(size.height, 1);
    const cam = camera as THREE.PerspectiveCamera;
    const place = (b: FitBox, fill: number) => {
      const f = fitCamera(cam, b, ISO_DIR, aspect, fill);
      camera.position.copy(f.pos);
      c.target.copy(f.target);
    };
    if (preset === "overview") {
      // a small object: frame the object and the ground the units covered; a large one (the 787): the hall
      const work = workBox(run, useStore.getState().cloud);
      if (work && Math.max(work.size.x, work.size.y) < 48) place(work, 0.86);
      else {
        camera.position.set(narrow ? -70 : -52, narrow ? -90 : -66, narrow ? 62 : 44);
        c.target.set(0, 0, 6);
      }
    } else if (preset === "object") {
      // frame the measured preview cloud (the controller's own points, not ground truth)
      const cl = useStore.getState().cloud;
      if (cl && cl.n > 0) {
        const b = cloudBounds(cl);
        place(b.r < 2.5 ? boxOf(b.c.clone().subScalar(1.4), b.c.clone().addScalar(1.4)) : b, 0.8);
      }
    } else if (preset === "top") {
      camera.position.set(0, -0.5, narrow ? 140 : 105);
      c.target.set(0, 0, 0);
    } else if (preset === "follow" && followUnit) {
      sampleTrack(run.tracks[followUnit], clock.t, tmp);
      const fz = followZ(tmp);
      c.target.set(tmp.x, tmp.y, fz);
      const k = poseIsSensorHeight(run.units.find((u) => u.id === followUnit)?.kind) ? 2.2 : 1;
      camera.position.set(tmp.x - 5 * k, tmp.y - 5 * k, fz + 2.6 * k);
      prev.current.set(tmp.x, tmp.y, fz);
    }
    c.update();
    base.current = camera.position.distanceTo(c.target);
    baseDir.current.copy(camera.position).sub(c.target);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset, nonce, run, followUnit, cloudN]);

  // in capture mode this runs before every other frame callback, so the hangar cutaway and labels see this frame's camera
  useFrame(() => {
    const c = controls.current;
    if (!c) return;
    if (preset === "follow" && followUnit) {
      sampleTrack(run.tracks[followUnit], clock.t, tmp);
      const nx = tmp.x, ny = tmp.y, nz = followZ(tmp);
      camera.position.x += nx - prev.current.x;
      camera.position.y += ny - prev.current.y;
      camera.position.z += nz - prev.current.z;
      c.target.set(nx, ny, nz);
      prev.current.set(nx, ny, nz);
    }
    applyOrbit(camera, c.target, base.current, baseDir.current);
  }, CAPTURE ? -1 : 0);
  // capture mode: no user input, so the controls stay disabled (no damping updates, no extra frames)
  return <OrbitControls ref={controls} makeDefault enabled={!CAPTURE} autoRotate={PRESENT && !CAPTURE} autoRotateSpeed={0.35} enableDamping dampingFactor={0.12} maxDistance={260} minDistance={1.5} maxPolarAngle={Math.PI * 0.499 + 0.0} />;
}

function World({ run }: { run: Run }) {
  const models = useModels();
  return (
    <>
      <fog attach="fog" args={["#0f1d23", 140, 330]} />
      <hemisphereLight args={["#d6eef0", "#0b141a", 0.95]} position={[0, 0, 1]} />
      <ambientLight intensity={0.18} color="#bfe9e2" />
      <directionalLight position={[-30, -40, 60]} intensity={1.5} color="#f4fbff" />
      <directionalLight position={[40, 30, 25]} intensity={0.45} color="#9ff3d8" />
      <Floor />
      <Suspense fallback={null}>
        <Hangar />
        <Targets run={run} />
        <Robots run={run} ranger={models?.ranger ?? null} leica={models?.leica ?? null} />
      </Suspense>
      <Cloud />
      <Trails run={run} />
      <Planned run={run} />
      <Stations run={run} />
      <FovWedges run={run} />
      <TargetScans run={run} />
      <Collisions run={run} />
      <UnitLabels run={run} />
      <CameraRig run={run} />
      <Ticker />
    </>
  );
}

export default function Scene({ run }: { run: Run }) {
  return (
    <Canvas
      camera={{ position: [-52, -66, 44], fov: 45, near: 0.1, far: 700, up: [0, 0, 1] }}
      dpr={CANVAS_DPR}
      frameloop={FRAMELOOP}
      gl={{ antialias: true, alpha: true, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      onCreated={({ gl }) => {
        gl.localClippingEnabled = true;
      }}
    >
      <World run={run} />
    </Canvas>
  );
}
