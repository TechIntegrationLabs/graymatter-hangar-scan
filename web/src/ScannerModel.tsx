import { RoundedBox } from "@react-three/drei";
import type { ThreeElements } from "@react-three/fiber";
import * as THREE from "three";
import { CRANE_HEAD_SPACING } from "./model";

/**
 * Shared scanner hardware for the Mission scene (Robots.tsx) and the Inspection studio (Studio.tsx), so the
 * two views cannot drift apart.
 *
 * ScannerModel is a procedural Leica RTC series scanner built from the datasheet envelope only (overall
 * 120 x 240 x 230 mm, optical centre 145 mm above the mount, per assets/leica_rtc/model.json). There is no
 * public vendor CAD, so it is a stand-in of the right size and layout: a base ring, a two-fork body that
 * turns in azimuth (group passed to `upperRef`), and the mirror drum between the forks that spins about the
 * horizontal +Y axis (group passed to `mirrorRef`). Mount plane at z = 0.
 */
export const SCANNER = { w: 0.12, l: 0.24, h: 0.23, oc: 0.145 };

export const SMAT = {
  shell: new THREE.MeshPhysicalMaterial({ color: "#e8edef", metalness: 0.05, roughness: 0.34, clearcoat: 0.6, clearcoatRoughness: 0.25 }),
  anod: new THREE.MeshStandardMaterial({ color: "#252c30", metalness: 0.72, roughness: 0.3 }),
  anodLight: new THREE.MeshStandardMaterial({ color: "#59646a", metalness: 0.7, roughness: 0.34 }),
  rubber: new THREE.MeshStandardMaterial({ color: "#16191b", metalness: 0, roughness: 0.85 }),
  glass: new THREE.MeshPhysicalMaterial({ color: "#0d1a1e", metalness: 0.3, roughness: 0.04, clearcoat: 1, transparent: true, opacity: 0.62 }),
  mirror: new THREE.MeshPhysicalMaterial({ color: "#d8eef0", metalness: 1, roughness: 0.03 }),
  lens: new THREE.MeshPhysicalMaterial({ color: "#09141a", metalness: 0.4, roughness: 0.05, clearcoat: 1 }),
  led: new THREE.MeshBasicMaterial({ color: "#7ef5c9", toneMapped: false }),
  steel: new THREE.MeshStandardMaterial({ color: "#5d6a70", metalness: 0.6, roughness: 0.4 }),
  dark: new THREE.MeshStandardMaterial({ color: "#2b3438", metalness: 0.25, roughness: 0.55 }),
  alu: new THREE.MeshStandardMaterial({ color: "#a9b3b8", metalness: 0.7, roughness: 0.32 }),
  accent: new THREE.MeshStandardMaterial({ color: "#2fae93", metalness: 0.3, roughness: 0.45 }),
};

/** Geometries shared by every scanner instance (one GPU buffer each, however many scanners are on stage). */
const GEO = (() => {
  const p = [
    [0.0, 0.0], [0.068, 0.0], [0.072, 0.004], [0.072, 0.02], [0.066, 0.026], [0.062, 0.026], [0.062, 0.032], [0.058, 0.036], [0.0, 0.036],
  ].map(([r, z]) => new THREE.Vector2(r, z));
  const ring = new THREE.LatheGeometry(p, 40);
  ring.rotateX(Math.PI / 2); // lathe axis Y -> Z
  const drumR = 0.05, drumL = SCANNER.l - 0.126;
  return {
    ring,
    led: new THREE.TorusGeometry(0.06, 0.0018, 6, 40),
    bearing: new THREE.CylinderGeometry(0.055, 0.058, 0.012, 32).rotateX(Math.PI / 2),
    cheek: new THREE.CylinderGeometry(0.04, 0.04, 0.002, 32),
    lens: new THREE.CylinderGeometry(0.0075, 0.0075, 0.002, 20).rotateZ(Math.PI / 2),
    grip: new THREE.BoxGeometry(SCANNER.w * 0.82, 0.002, 0.03),
    post: new THREE.CylinderGeometry(0.009, 0.009, 0.018, 12).rotateX(Math.PI / 2),
    drum: new THREE.CylinderGeometry(drumR, drumR, drumL, 40),
    window: new THREE.CylinderGeometry(drumR + 0.0012, drumR + 0.0012, drumL * 0.7, 40, 1, true, -0.75, 1.5),
    mirror: new THREE.BoxGeometry(0.002, drumL * 0.66, drumR * 1.35),
    cap: new THREE.CylinderGeometry(drumR * 0.55, drumR * 0.55, 0.003, 28),
    drumL,
  };
})();

type GroupRef = (g: THREE.Group | null) => void;

export function ScannerModel({ upperRef, mirrorRef, mirrorAngle = 0.6 }: { upperRef?: GroupRef; mirrorRef?: GroupRef; mirrorAngle?: number }) {
  const { w, l, oc } = SCANNER;
  const forkY = l / 2 - 0.03; // fork centre, 60 mm thick forks at both ends of the 240 mm body
  const forkZ0 = 0.06, forkZ1 = 0.205;
  const fz = (forkZ0 + forkZ1) / 2;
  return (
    <group>
      {/* base ring and status light stay still; everything above turns in azimuth */}
      <mesh geometry={GEO.ring} material={SMAT.anod} />
      <mesh geometry={GEO.led} material={SMAT.led} position={[0, 0, 0.0365]} />
      <group ref={upperRef}>
        <mesh geometry={GEO.bearing} material={SMAT.anodLight} position={[0, 0, 0.042]} />
        <RoundedBox args={[w, l, 0.026]} radius={0.01} smoothness={2} position={[0, 0, 0.061]} material={SMAT.anod} />
        {[-1, 1].map((s) => (
          <group key={s} position={[0, s * forkY, fz]}>
            <RoundedBox args={[w, 0.06, forkZ1 - forkZ0]} radius={0.018} smoothness={3} material={SMAT.shell} />
            <mesh geometry={GEO.cheek} material={SMAT.anod} position={[0, -s * 0.0305, oc - fz]} />
            <mesh geometry={GEO.lens} material={SMAT.lens} position={[w / 2 + 0.0005, 0, 0.03]} />
            <mesh geometry={GEO.lens} material={SMAT.lens} position={[w / 2 + 0.0005, 0, -0.012]} />
            <mesh geometry={GEO.grip} material={SMAT.rubber} position={[0, s * 0.0302, -0.04]} />
            <mesh geometry={GEO.post} material={SMAT.anod} position={[0, 0, forkZ1 - fz + 0.008]} />
          </group>
        ))}
        <RoundedBox args={[0.024, 2 * forkY + 0.02, 0.012]} radius={0.005} smoothness={2} position={[0, 0, forkZ1 + 0.019]} material={SMAT.anod} />
        {/* mirror drum on the horizontal axis between the forks; spins about +Y */}
        <group position={[0, 0, oc]}>
          <group ref={mirrorRef} rotation={[0, mirrorAngle, 0]}>
            <mesh geometry={GEO.drum} material={SMAT.anod} />
            <mesh geometry={GEO.window} material={SMAT.glass} />
            <mesh geometry={GEO.mirror} material={SMAT.mirror} rotation={[0, 0, Math.PI / 4]} position={[0.004, 0, 0]} />
            <mesh geometry={GEO.cap} material={SMAT.anodLight} position={[0, GEO.drumL / 2 + 0.001, 0]} />
            <mesh geometry={GEO.cap} material={SMAT.anodLight} position={[0, -GEO.drumL / 2 - 0.001, 0]} />
          </group>
        </group>
      </group>
    </group>
  );
}

/** Hex nut on an axis (+Y by default). */
export function Nut({ r = 0.012, t = 0.01, ...rest }: { r?: number; t?: number } & ThreeElements["mesh"]) {
  return (
    <mesh {...rest} material={SMAT.anodLight}>
      <cylinderGeometry args={[r, r, t, 6]} />
    </mesh>
  );
}

function Bolts({ at, cols, rows, dy, dz, flip = false }: { at: [number, number, number]; cols: number; rows: number; dy: number; dz: number; flip?: boolean }) {
  const out: React.ReactNode[] = [];
  for (let i = 0; i < cols; i++)
    for (let j = 0; j < rows; j++)
      out.push(<Nut key={`${i}-${j}`} r={0.011} t={0.012} position={[at[0], at[1] + (i - (cols - 1) / 2) * dy, at[2] + (j - (rows - 1) / 2) * dz]} rotation={[0, 0, flip ? -Math.PI / 2 : Math.PI / 2]} />);
  return <>{out}</>;
}

/** Heights in the crane carrier frame (origin at the heads' optical centre, z up). */
export const CRANE_RIG = {
  beamZ: 0.8, // spreader centre line
  blockZ: 1.42, // hook block centre
  blockTop: 1.65, // where the hoist ropes leave the block
  mountZ: SCANNER.oc, // inverted scanner mount plane
};

/**
 * The crane's scanner carrier: hook block with sheave and bolted side plates, a shackle, and (for more than
 * one head) a stiffened I-beam spreader with one bolted hanger per head; each RTC hangs upside down with its
 * optical centre at z = 0. Head i sits at y = (i - (n - 1) / 2) * CRANE_HEAD_SPACING, as in the replay. The
 * exact shape of block and beam is illustrative; head spacing and optical centre heights are data.
 */
export function CraneCarrier({ heads, upperRef, mirrorRef, ropes = 0 }: { heads: number; upperRef?: (i: number) => GroupRef; mirrorRef?: (i: number) => GroupRef; ropes?: number }) {
  const ys = Array.from({ length: heads }, (_, i) => (i - (heads - 1) / 2) * CRANE_HEAD_SPACING);
  const { beamZ, blockZ, mountZ } = CRANE_RIG;
  const beamL = (heads - 1) * CRANE_HEAD_SPACING + 0.5;
  const hangerTop = heads > 1 ? beamZ - 0.09 : blockZ - 0.42;
  const plateGap = 0.16;
  return (
    <group>
      {ropes > 0 &&
        [-0.11, 0.11].map((y) => (
          <mesh key={y} position={[0, y, CRANE_RIG.blockTop + ropes / 2]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.steel}>
            <cylinderGeometry args={[0.009, 0.009, ropes, 8]} />
          </mesh>
        ))}
      {/* sheave between the side plates */}
      <group position={[0, 0, blockZ + 0.12]}>
        <mesh rotation={[0, 0, Math.PI / 2]} material={SMAT.steel}>
          <cylinderGeometry args={[0.1, 0.1, plateGap - 0.03, 32]} />
        </mesh>
        <mesh rotation={[0, Math.PI / 2, 0]} material={SMAT.anod}>
          <torusGeometry args={[0.105, 0.016, 10, 40]} />
        </mesh>
        <mesh rotation={[0, 0, Math.PI / 2]} material={SMAT.anodLight}>
          <cylinderGeometry args={[0.022, 0.022, plateGap + 0.09, 16]} />
        </mesh>
      </group>
      {[-1, 1].map((s) => (
        <group key={s}>
          <RoundedBox args={[0.035, 0.34, 0.42]} radius={0.012} smoothness={2} position={[s * (plateGap / 2 + 0.0175), 0, blockZ]} material={SMAT.dark} />
          <mesh position={[s * (plateGap / 2 + 0.036), 0, blockZ - 0.06]} material={SMAT.accent}>
            <boxGeometry args={[0.002, 0.3, 0.05]} />
          </mesh>
          <Bolts at={[s * (plateGap / 2 + 0.041), 0, blockZ - 0.14]} cols={3} rows={2} dy={0.1} dz={0.05} flip={s < 0} />
          <Nut r={0.03} t={0.02} position={[s * (plateGap / 2 + 0.05), 0, blockZ + 0.12]} rotation={[0, 0, Math.PI / 2]} />
        </group>
      ))}
      <RoundedBox args={[plateGap + 0.07, 0.2, 0.07]} radius={0.015} smoothness={2} position={[0, 0, blockZ - 0.24]} material={SMAT.anod} />
      <mesh position={[0, 0, blockZ - 0.38]} rotation={[0, Math.PI / 2, 0]} material={SMAT.steel}>
        <torusGeometry args={[0.065, 0.016, 10, 28]} />
      </mesh>
      {heads > 1 && (
        <group position={[0, 0, beamZ]}>
          <mesh position={[0, 0, 0.075]} material={SMAT.steel}>
            <boxGeometry args={[0.16, beamL, 0.016]} />
          </mesh>
          <mesh position={[0, 0, -0.075]} material={SMAT.steel}>
            <boxGeometry args={[0.16, beamL, 0.016]} />
          </mesh>
          <mesh material={SMAT.steel}>
            <boxGeometry args={[0.012, beamL, 0.134]} />
          </mesh>
          {[-1, 1].map((s) => (
            <mesh key={s} position={[0, s * (beamL / 2 + 0.006), 0]} material={SMAT.anod}>
              <boxGeometry args={[0.17, 0.012, 0.17]} />
            </mesh>
          ))}
          {Array.from({ length: Math.floor(beamL / 0.3) }, (_, i) => -beamL / 2 + 0.15 + i * 0.3).map((y) => (
            <mesh key={y} position={[0, y, 0]} material={SMAT.steel}>
              <boxGeometry args={[0.15, 0.008, 0.134]} />
            </mesh>
          ))}
          <RoundedBox args={[0.02, 0.12, 0.14]} radius={0.008} smoothness={2} position={[0, 0, 0.15]} material={SMAT.anod} />
          <mesh position={[0, 0, 0.17]} rotation={[0, 0, Math.PI / 2]} material={SMAT.anodLight}>
            <cylinderGeometry args={[0.014, 0.014, 0.06, 12]} />
          </mesh>
        </group>
      )}
      {ys.map((y, i) => (
        <group key={i}>
          {heads > 1 && (
            <>
              <RoundedBox args={[0.13, 0.1, 0.03]} radius={0.006} smoothness={2} position={[0, y, beamZ - 0.098]} material={SMAT.anod} />
              <Nut r={0.01} t={0.012} position={[-0.04, y, beamZ - 0.116]} rotation={[Math.PI / 2, 0, 0]} />
              <Nut r={0.01} t={0.012} position={[0.04, y, beamZ - 0.116]} rotation={[Math.PI / 2, 0, 0]} />
            </>
          )}
          <mesh position={[0, y, (hangerTop + mountZ) / 2 - 0.01]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.alu}>
            <cylinderGeometry args={[0.022, 0.022, Math.max(hangerTop - mountZ - 0.03, 0.02), 12]} />
          </mesh>
          <mesh position={[0, y, mountZ + 0.008]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anod}>
            <cylinderGeometry args={[0.075, 0.075, 0.016, 28]} />
          </mesh>
          {/* inverted head: mount plane at +mountZ, optical centre at z = 0 */}
          <group position={[0, y, mountZ]} rotation={[Math.PI, 0, 0]}>
            <ScannerModel upperRef={upperRef?.(i)} mirrorRef={mirrorRef?.(i)} />
          </group>
        </group>
      ))}
    </group>
  );
}

/**
 * Fixed catwalk unit: a steel post with a foot plate standing on the catwalk deck, the scanner on top.
 * Frame origin at the optical centre (the unit pose); the post runs `postH` below the mount plane.
 */
export function FixedMount({ postH, upperRef, mirrorRef }: { postH: number; upperRef?: GroupRef; mirrorRef?: GroupRef }) {
  const mountZ = -SCANNER.oc;
  return (
    <group>
      <mesh position={[0, 0, mountZ - postH / 2]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.steel}>
        <cylinderGeometry args={[0.045, 0.05, postH, 16]} />
      </mesh>
      <mesh position={[0, 0, mountZ - 0.01]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anod}>
        <cylinderGeometry args={[0.075, 0.075, 0.02, 28]} />
      </mesh>
      <RoundedBox args={[0.4, 0.4, 0.03]} radius={0.008} smoothness={2} position={[0, 0, mountZ - postH + 0.015]} material={SMAT.dark} />
      {[-1, 1].flatMap((sx) => [-1, 1].map((sy) => <Nut key={`${sx}${sy}`} r={0.014} t={0.012} position={[sx * 0.16, sy * 0.16, mountZ - postH + 0.036]} rotation={[Math.PI / 2, 0, 0]} />))}
      {/* two gussets so the post reads as a welded stand */}
      {[0, Math.PI / 2].map((r) => (
        <mesh key={r} position={[0, 0, mountZ - postH + 0.11]} rotation={[0, 0, r]} material={SMAT.steel}>
          <boxGeometry args={[0.26, 0.01, 0.16]} />
        </mesh>
      ))}
      <group position={[0, 0, mountZ]}>
        <ScannerModel upperRef={upperRef} mirrorRef={mirrorRef} />
      </group>
    </group>
  );
}
