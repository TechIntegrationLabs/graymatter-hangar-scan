import { OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Suspense, useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { useModels } from "./assets";
import { poseIsSensorHeight, sampleTrack, type Run, type Sample } from "./model";
import { Cloud, Collisions, FovWedges, Floor, Hangar, Planned, Stations, TargetScans, Targets, Trails, UnitLabels } from "./Overlays";
import { Robots } from "./Robots";
import { clock, useStore } from "./store";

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
  const preset = useStore((s) => s.camPreset);
  const nonce = useStore((s) => s.camNonce);
  const tmp = useMemo<Sample>(() => ({ x: 0, y: 0, z: 0, yaw: 0, cum: 0, vx: 0, vy: 0 }), []);
  const prev = useRef(new THREE.Vector3());
  const picked = useStore((s) => s.followUnit);
  const followUnit = picked && run.tracks[picked] ? picked : run.units.find((u) => u.kind === "rover" && run.tracks[u.id])?.id ?? run.units.find((u) => run.tracks[u.id])?.id;
  const followZ = (tmp: Sample) => (poseIsSensorHeight(run.units.find((u) => u.id === followUnit)?.kind) ? tmp.z : 0.9);

  useEffect(() => {
    const c = controls.current;
    if (!c) return;
    const narrow = window.innerWidth < 760;
    if (preset === "overview") {
      camera.position.set(narrow ? -70 : -52, narrow ? -90 : -66, narrow ? 62 : 44);
      c.target.set(0, 0, 6);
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
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [preset, nonce, run, followUnit]);

  useFrame(() => {
    const c = controls.current;
    if (!c || preset !== "follow" || !followUnit) return;
    sampleTrack(run.tracks[followUnit], clock.t, tmp);
    const nx = tmp.x, ny = tmp.y, nz = followZ(tmp);
    camera.position.x += nx - prev.current.x;
    camera.position.y += ny - prev.current.y;
    camera.position.z += nz - prev.current.z;
    c.target.set(nx, ny, nz);
    prev.current.set(nx, ny, nz);
  });
  return <OrbitControls ref={controls} makeDefault enableDamping dampingFactor={0.12} maxDistance={260} minDistance={1.5} maxPolarAngle={Math.PI * 0.499 + 0.0} />;
}

function World({ run }: { run: Run }) {
  const models = useModels();
  return (
    <>
      <color attach="background" args={["#0a111f"]} />
      <fog attach="fog" args={["#0a111f", 160, 420]} />
      <hemisphereLight args={["#bcd3f5", "#0b1220", 1.0]} position={[0, 0, 1]} />
      <directionalLight position={[-30, -40, 60]} intensity={1.6} />
      <directionalLight position={[40, 30, 25]} intensity={0.5} color="#9ec5ff" />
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
      dpr={[1, 2]}
      gl={{ antialias: true, powerPreference: "high-performance", preserveDrawingBuffer: true }}
      onCreated={({ gl }) => {
        gl.localClippingEnabled = true;
      }}
    >
      <World run={run} />
    </Canvas>
  );
}
