import { useEffect, useState } from "react";

export interface RangerJoint {
  name: string;
  type: string;
  origin: [number, number, number];
  axis?: [number, number, number];
  mesh?: string;
  mesh_origin?: [number, number, number];
  mesh_rpy?: [number, number, number];
  wheel_radius?: number;
}
export interface RangerModel {
  base_link_height_m: number;
  base_mesh: string;
  base_mesh_origin: [number, number, number];
  joints: RangerJoint[];
  mast: { bottom_z_above_floor: number; top_z_above_floor: number; radius: number };
}
export interface LeicaModel {
  proxy?: boolean;
  optical_centre_above_mount_m: number;
  links: { name: string; mesh: string; joint?: { origin: [number, number, number] } }[];
}

export const ASSET_BASE = "./assets";

export function useModels() {
  const [m, setM] = useState<{ ranger: RangerModel; leica: LeicaModel } | null>(null);
  useEffect(() => {
    let live = true;
    Promise.all([
      fetch(`${ASSET_BASE}/ranger_mini/model.json`).then((r) => r.json()),
      fetch(`${ASSET_BASE}/leica_rtc/model.json`).then((r) => r.json()),
    ])
      .then(([ranger, leica]) => live && setM({ ranger, leica }))
      .catch(() => live && setM(null));
    return () => {
      live = false;
    };
  }, []);
  return m;
}
