"""Config loading for the simulator (reads config/*.yaml; never object geometry)."""
from __future__ import annotations

from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]
CONFIG_DIR = REPO / "config"


def load_yaml(name: str) -> dict:
    return yaml.safe_load((CONFIG_DIR / name).read_text(encoding="utf-8"))


def load_all() -> dict:
    return {
        "sensors": load_yaml("sensors.yaml")["sensors"],
        "platforms": load_yaml("platforms.yaml")["platforms"],
        "targets": load_yaml("survey_targets.yaml"),
    }
