"""Export the datasheet values the viewer's Inspection tab shows to web/public/specs.json.

Reads config/sensors.yaml and config/platforms.yaml (read only) and keeps only the fields the
page displays, each with the source URL it came from. Run before `npm run build`:

    python -m tools.hosting.export_specs [--out web/public/specs.json]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> dict:
    return yaml.safe_load((REPO / "config" / name).read_text(encoding="utf-8"))


def _scanner(key: str, s: dict) -> dict:
    res = s.get("resolution", {})
    rng = s.get("range", {})
    fov = s.get("fov", {})
    noise = s.get("noise", {})
    rate = s.get("rate", {})
    power = s.get("power", {})
    return {
        "key": key,
        "product": s.get("product"),
        "datasheet": s.get("datasheet"),
        "fov_h_deg": fov.get("horizontal_deg"),
        "fov_v_deg": fov.get("vertical_deg"),
        "range_min_m": rng.get("min_m"),
        "range_max_m": rng.get("max_m"),
        "target_range_max_m": rng.get("target_detection_max_m"),
        "spacing_settings_mm_at_10m": res.get("settings_mm_at_10m"),
        "finest_step_rad": res.get("finest_step_rad"),
        "area_scan_step_rad": res.get("area_scan_step_rad"),
        "points_per_s": rate.get("points_per_s"),
        "full_dome_s_at_6mm": rate.get("full_dome_s_at_6mm"),
        "range_noise": noise.get("range_noise_mm"),
        "range_accuracy": noise.get("range_accuracy"),
        "angular_accuracy_arcsec": noise.get("angular_accuracy_arcsec"),
        "realism_factor": s.get("sim", {}).get("realism_factor"),
        "battery": power.get("battery"),
        "runtime_h": power.get("runtime_h"),
        "charge_h": power.get("charge_h"),
        "mass_kg": s.get("mass_kg"),
    }


def build() -> dict:
    sensors = _load("sensors.yaml")["sensors"]
    plats = _load("platforms.yaml")["platforms"]
    rm = plats["ranger_mini"]
    cr = plats["hangar_crane"]
    mounts = rm.get("sensor_mast", {}).get("mounts", [])
    cw = (plats.get("installed") or {}).get("catwalk_scanner") or {}
    return {
        "generated_from": ["config/sensors.yaml", "config/platforms.yaml"],
        "scanners": {k: _scanner(k, v) for k, v in sensors.items()},
        "rover": {
            "product": rm.get("product"),
            "datasheet": rm.get("datasheet"),
            "source": rm.get("source"),
            "price_usd": rm.get("price_usd"),
            "footprint_m": rm.get("footprint_m"),
            "ground_clearance_m": rm.get("ground_clearance_m"),
            "payload_kg": rm.get("payload_kg"),
            "max_speed_mps": rm.get("max_speed_mps"),
            "max_accel_mps2": rm.get("max_accel_mps2"),
            "runtime_h": rm.get("runtime_h"),
            "charge_h": rm.get("charge_h"),
            "mounts": [
                {"name": m.get("name"), "height_m": m.get("height_m"), "el_floor_deg": m.get("el_floor_deg")}
                for m in mounts
            ],
        },
        "crane": {
            "product": cr.get("product"),
            "note": cr.get("note"),
            "bridge_speed_mps": cr.get("bridge_speed_mps"),
            "trolley_speed_mps": cr.get("trolley_speed_mps"),
            "hoist_speed_mps": cr.get("hoist_speed_mps"),
            "accel_mps2": cr.get("accel_mps2"),
            "head_min_z": cr.get("head_min_z"),
            "sensor_head_drop_m": cr.get("sensor_head_drop_m"),
            "sway_amplitude_m": cr.get("sway_amplitude_m"),
        },
        "catwalk": {
            "product": cw.get("product"),
            "post_height_m": cw.get("post_height_m"),
            "mounts": [{"name": m.get("name"), "xyz": m.get("xyz")} for m in cw.get("mounts", [])],
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default="web/public/specs.json")
    a = ap.parse_args()
    out = (REPO / a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main()
