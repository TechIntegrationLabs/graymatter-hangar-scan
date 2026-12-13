import { RoundedBox } from "@react-three/drei";
import type { ThreeElements } from "@react-three/fiber";
import { useMemo } from "react";
import * as THREE from "three";

/**
 * Procedural Leica RTC series scanner, built from the datasheet envelope only (overall 120 x 240 x 230 mm,
 * optical centre 145 mm above the mount, per assets/leica_rtc/model.json). There is no public vendor CAD,
 * so this is a stand-in of the right size and layout: a base ring, a two-fork body that turns in azimuth,
 * and the rotating mirror drum between the forks on a horizontal axis (+Y). Mount plane at z = 0.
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
};

/** Lathe profile of the base ring: a tribrach-like foot with a chamfered top lip. */
function baseRing(): THREE.LatheGeometry {
  const p = [
    [0.0, 0.0], [0.068, 0.0], [0.072, 0.004], [0.072, 0.02], [0.066, 0.026], [0.062, 0.026], [0.062, 0.032], [0.058, 0.036], [0.0, 0.036],
  ].map(([r, z]) => new THREE.Vector2(r, z));
  const g = new THREE.LatheGeometry(p, 48);
  g.rotateX(Math.PI / 2); // lathe axis Y -> Z
  return g;
}

export function ScannerModel({ mirrorAngle = 0.6 }: { mirrorAngle?: number }) {
  const ring = useMemo(() => baseRing(), []);
  const { w, l, oc } = SCANNER;
  const forkY = l / 2 - 0.03; // fork centre, 60 mm thick forks at both ends of the 240 mm body
  const forkZ0 = 0.06, forkZ1 = 0.205;
  const drumR = 0.05, drumL = l - 0.12 - 0.006;
  return (
    <group>
      {/* base ring and azimuth bearing */}
      <mesh geometry={ring} material={SMAT.anod} castShadow />
      <mesh position={[0, 0, 0.0365]} material={SMAT.led}>
        <torusGeometry args={[0.06, 0.0018, 6, 48]} />
      </mesh>
      <mesh position={[0, 0, 0.042]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anodLight}>
        <cylinderGeometry args={[0.055, 0.058, 0.012, 40]} />
      </mesh>
      {/* plinth that joins the forks */}
      <RoundedBox args={[w, l, 0.026]} radius={0.01} smoothness={3} position={[0, 0, 0.061]} material={SMAT.anod} castShadow />
      {/* two forks */}
      {[-1, 1].map((s) => (
        <group key={s} position={[0, s * forkY, (forkZ0 + forkZ1) / 2]}>
          <RoundedBox args={[w, 0.06, forkZ1 - forkZ0]} radius={0.018} smoothness={4} material={SMAT.shell} castShadow />
          {/* dark inner cheek around the mirror axis bearing */}
          <mesh position={[0, -s * 0.0305, oc - (forkZ0 + forkZ1) / 2]} material={SMAT.anod}>
            <cylinderGeometry args={[0.04, 0.04, 0.002, 40]} />
          </mesh>
          {/* camera windows on the front face */}
          {[0.03, -0.012].map((dz, k) => (
            <mesh key={k} position={[w / 2 + 0.0005, 0, dz]} rotation={[0, 0, Math.PI / 2]} material={SMAT.lens}>
              <cylinderGeometry args={[0.0075, 0.0075, 0.002, 24]} />
            </mesh>
          ))}
          {/* rubber grip band */}
          <mesh position={[0, s * 0.0302, -0.04]} material={SMAT.rubber}>
            <boxGeometry args={[w * 0.82, 0.002, 0.03]} />
          </mesh>
        </group>
      ))}
      {/* carry handle across the fork tops */}
      {[-1, 1].map((s) => (
        <mesh key={`p${s}`} position={[0, s * forkY, forkZ1 + 0.008]} rotation={[Math.PI / 2, 0, 0]} material={SMAT.anod}>
          <cylinderGeometry args={[0.009, 0.009, 0.018, 16]} />
        </mesh>
      ))}
      <RoundedBox args={[0.024, 2 * forkY + 0.02, 0.012]} radius={0.005} smoothness={3} position={[0, 0, forkZ1 + 0.019]} material={SMAT.anod} />
      {/* mirror drum on the horizontal axis between the forks */}
      <group position={[0, 0, oc]} rotation={[0, mirrorAngle, 0]}>
        <mesh material={SMAT.anod}>
          <cylinderGeometry args={[drumR, drumR, drumL, 48]} />
        </mesh>
        {/* glass window band, open on one side of the drum */}
        <mesh material={SMAT.glass}>
          <cylinderGeometry args={[drumR + 0.0012, drumR + 0.0012, drumL * 0.7, 48, 1, true, -0.75, 1.5]} />
        </mesh>
        {/* the 45 degree mirror inside, seen through the window */}
        <mesh rotation={[0, 0, Math.PI / 4]} position={[0.004, 0, 0]} material={SMAT.mirror}>
          <boxGeometry args={[0.002, drumL * 0.66, drumR * 1.35]} />
        </mesh>
        {/* end caps */}
        {[-1, 1].map((s) => (
          <mesh key={s} position={[0, s * (drumL / 2 + 0.001), 0]} material={SMAT.anodLight}>
            <cylinderGeometry args={[drumR * 0.55, drumR * 0.55, 0.003, 32]} />
          </mesh>
        ))}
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
