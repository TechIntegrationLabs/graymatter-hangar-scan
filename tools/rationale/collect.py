"""Collect measured results for the design rationale page.

    python -m tools.rationale.collect [--manifest docs/rationale/runs.yaml] [--out docs/rationale/results.json]

The manifest maps variant ids to finished run directories under HANGAR_RUNS_DIR (default ./runs).
Missing runs are skipped with a warning and never invented. Hardware cost reuses the BOM pricing in
bom/items.yaml, so the page and the submitted BOM can not drift apart.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import yaml

from bom.build_bom import ITEMS_PATH, ROOT, count_spheres, eval_qty

MANIFEST = ROOT / "docs" / "rationale" / "runs.yaml"
RESULTS = ROOT / "docs" / "rationale" / "results.json"

CATWALK_NOTE = (
    "A catwalk unit is priced as one Leica RTC500 only. bom/items.yaml has no catwalk mount item, "
    "so mount and cabling cost is not included."
)
SHARED_NOTE = "Cost is the BOM total for the fleet, including shared items (survey spheres, edge PC, network)."


def _read_json(path: Path) -> dict | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def fleet_cost(fleet: dict, items_path: Path = ITEMS_PATH, root: Path = ROOT) -> dict:
    """Price a fleet dict {rovers, crane, crane_heads, catwalk} from bom/items.yaml."""
    rovers = int(fleet.get("rovers", 0))
    crane = int(fleet.get("crane", 0))
    heads = int(fleet.get("crane_heads", 0))
    catwalk = int(fleet.get("catwalk", 0))
    names = {"rovers": rovers, "crane": crane, "spheres": count_spheres(root), "crane_heads": crane * heads}
    raw = yaml.safe_load(items_path.read_text(encoding="utf-8"))["items"]
    total = 0.0
    sensors = 0
    rtc500 = None
    for r in raw:
        qty = eval_qty(r["qty"], names)
        total += qty * float(r["unit_price"])
        sensors += qty * int(r.get("sensors", 0))
        if r["id"] == "rtc500":
            rtc500 = float(r["unit_price"])
    if catwalk:
        if rtc500 is None:
            raise ValueError("bom/items.yaml has no rtc500 item to price catwalk units")
        total += catwalk * rtc500
        sensors += catwalk
    return {"cost_usd": round(total, 2), "sensors": sensors, "cost_note": CATWALK_NOTE if catwalk else SHARED_NOTE}


def read_run(runs_dir: Path, run: str) -> dict:
    rdir = runs_dir / run
    rep = _read_json(rdir / "report.json")
    if rep is None:
        raise FileNotFoundError(f"no report.json in {rdir}")
    metrics = _read_json(rdir / "eval" / "metrics.json") or {}
    audit = _read_json(rdir / "audit" / "audit.json")
    tm = rep.get("true_metrics") or {}
    cov = tm.get("coverage") or metrics.get("coverage") or {}
    acc = tm.get("accuracy") or metrics.get("accuracy") or {}
    obs = tm.get("observable") or metrics.get("observable") or {}
    mission_s = rep.get("mission_time_s")
    passed = audit.get("passed") if audit is not None else rep.get("audit_pass")
    return {
        "run": run,
        "run_id": rep.get("run_id", run),
        "coverage_3mm": cov.get("3mm"),
        "observable_pct": obs.get("coverage_3mm_over_observable"),
        "rms_mm": acc.get("rms_0_100mm_mm"),
        "mission_min": None if mission_s is None else round(mission_s / 60.0, 2),
        "wall_s": rep.get("wall_clock_s"),
        "sensors_in_run": len(rep.get("sensors_used") or []) or None,
        "collisions": (rep.get("collisions") or {}).get("count"),
        "audit_pass": passed,
    }


def collect(manifest_path: Path = MANIFEST, runs_dir: Path | None = None, items_path: Path = ITEMS_PATH,
            root: Path = ROOT) -> dict:
    if runs_dir is None:
        runs_dir = Path(os.environ.get("HANGAR_RUNS_DIR") or "runs")
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8")) or {}
    warnings: list[str] = []
    variants: dict[str, dict] = {}
    for vid, spec in (manifest.get("variants") or {}).items():
        fleet = dict(spec.get("fleet") or {})
        cost = fleet_cost(fleet, items_path, root)
        results: dict[str, dict] = {}
        for obj, run in (spec.get("runs") or {}).items():
            try:
                rec = read_run(runs_dir, run)
            except (FileNotFoundError, json.JSONDecodeError) as e:
                msg = f"{vid}/{obj}: run {run} skipped, no readable report ({type(e).__name__})"
                warnings.append(msg)
                print(f"warning: {msg}", file=sys.stderr)
                continue
            rec["sensors"] = cost["sensors"]
            results[obj] = rec
        variants[vid] = {"label": spec.get("label", vid), "fleet": fleet, **cost, "results": results}
    return {"variants": variants, "warnings": warnings}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=MANIFEST)
    ap.add_argument("--out", type=Path, default=RESULTS)
    ap.add_argument("--runs-dir", type=Path, default=None)
    a = ap.parse_args(argv)
    res = collect(a.manifest, a.runs_dir)
    a.out.write_text(json.dumps(res, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    n = sum(len(v["results"]) for v in res["variants"].values())
    print(f"results: {n} runs found, {len(res['warnings'])} skipped -> {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
