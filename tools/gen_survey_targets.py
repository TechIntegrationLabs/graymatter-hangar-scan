"""Generate config/survey_targets.yaml: the published, surveyed reference network (Layer 0).

Targets are 145 mm scanning spheres on wall standoffs (centre 0.10 m off the inner wall).
Coordinates written here are the SURVEYED values the controller may use. The simulator
places the physical spheres at surveyed + N(0, survey_sigma) with its own seed, so the
survey error is part of the simulated world, never known to the controller.
"""
from pathlib import Path

import numpy as np
import yaml

from common.hangar_map import HangarMap

OFF = 0.10
X, Y = 40.0, 36.0
HEIGHTS = [1.5, 3.2, 9.0, 15.0]  # below deck 1, under deck 1, between decks, above deck 2
SPACING = 6.0
SURVEY_SIGMA = 0.0005  # [ASM] 0.5 mm per axis: network surveyed with a laser tracker


def main():
    hm = HangarMap()
    tg = []
    for z in HEIGHTS:
        for x in np.arange(-X + 3, X - 2.9, SPACING):
            tg.append((x, -Y + OFF, z))
            tg.append((x, Y - OFF, z))
        for y in np.arange(-Y + 3, Y - 2.9, SPACING):
            tg.append((-X + OFF, y, z))
            tg.append((X - OFF, y, z))
    tg = np.array(tg)
    # keep only targets with free space around them (not inside stairs/brackets)
    d = hm.distance(tg)
    tg = tg[(d > 0.085) & (d < 0.12)]
    out = {
        "description": "Surveyed reference spheres (Tiger Supplies 145 mm) on wall standoffs. "
        "Fiducials: not sensors (FAQ). Shown in viewer and BOM.",
        "product": "Tiger Supplies 707-6-M-TS 145 mm magnetic scanning sphere",
        "diameter_m": 0.145,
        "survey_sigma_m": SURVEY_SIGMA,
        "survey_method": "[ASM] laser-tracker survey of the network, 0.5 mm/axis 1-sigma",
        "targets": [
            {"id": f"T{i:03d}", "xyz": [round(float(a), 4) for a in p]} for i, p in enumerate(tg)
        ],
    }
    Path("config/survey_targets.yaml").write_text(yaml.safe_dump(out, sort_keys=False))
    print(len(tg), "targets")


if __name__ == "__main__":
    main()
