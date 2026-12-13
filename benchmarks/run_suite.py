"""Run the scan pipeline over a folder of objects and tabulate the stored results.

    python -m benchmarks.run_suite --objects <dir> --tag <name> [--seed 1] [--only a,b] [--collect-only]

Each object becomes run `<tag>_<object>` under HANGAR_RUNS_DIR. Every number in the table is read
back from that run's report.json (true metrics come from the evaluator, after the controller exits).
Writes <runs>/<tag>_results.json and .md.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def runs_dir() -> Path:
    return Path(os.environ.get("HANGAR_RUNS_DIR") or REPO / "runs")


def row_from_report(name: str, rep: dict) -> dict:
    tm = rep.get("true_metrics") or {}
    cov, acc = tm.get("coverage", {}), tm.get("accuracy", {})
    obs, dup = tm.get("observable", {}), tm.get("duplicates_uniformity", {})
    est = (rep.get("coverage_estimated") or {}).get("values", {})
    return {
        "object": name,
        "run_id": rep.get("run_id"),
        "commit": (rep.get("versions") or {}).get("git_commit"),
        "seed": rep.get("seed"),
        "sensors": len(rep.get("sensors_used") or []),
        "stations": est.get("stations"),
        "mission_min": round(rep["mission_time_s"] / 60, 1) if rep.get("mission_time_s") else None,
        "wall_min": round(rep["wall_clock_s"] / 60, 1) if rep.get("wall_clock_s") else None,
        "cov_3mm_pct": _pct(cov.get("3mm")),
        "cov_100mm_pct": _pct(cov.get("100mm")),
        "observable_pct": _pct(obs.get("observable_fraction")),
        "cov_3mm_of_observable_pct": _pct(obs.get("coverage_3mm_over_observable")),
        "rms_0_100_mm": _r(acc.get("rms_0_100mm_mm")),
        "p95_mm": _r(acc.get("p95_mm")),
        "points": acc.get("points_total"),
        "points_gt_100mm": acc.get("points_gt_100mm_total"),
        "duplicates_pct": _pct(dup.get("duplicate_fraction_lt_0p5mm")),
        "nn_spacing_mm": _r(dup.get("nn_spacing_median_mm")),
        "estimated_cov_pct": _pct((est.get("estimated_coverage") or {}).get("estimated_fraction")),
        "collisions": (rep.get("collisions") or {}).get("count"),
        "audit_pass": rep.get("audit_pass"),
    }


def _pct(v):
    return None if v is None else round(100 * float(v), 2)


def _r(v):
    return None if v is None else round(float(v), 3)


COLS = [("object", "Object"), ("sensors", "Sensors"), ("stations", "Stations"), ("mission_min", "Mission min (sim)"),
        ("wall_min", "Wall min"), ("cov_3mm_pct", "True cov 3 mm %"), ("cov_3mm_of_observable_pct", "Of observable %"),
        ("cov_100mm_pct", "True cov 100 mm %"), ("rms_0_100_mm", "RMS mm"), ("points_gt_100mm", "Pts >100 mm"),
        ("duplicates_pct", "Dup %"), ("collisions", "Collisions"), ("audit_pass", "Audit")]


def to_markdown(rows: list[dict]) -> str:
    out = ["| " + " | ".join(h for _, h in COLS) + " |", "|" + "---|" * len(COLS)]
    for r in rows:
        out.append("| " + " | ".join("n/a" if r.get(k) is None else str(r[k]) for k, _ in COLS) + " |")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--objects", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--collect-only", action="store_true", help="do not run, only tabulate existing runs")
    a = ap.parse_args(argv)
    only = {s for s in a.only.split(",") if s}
    stls = [p for p in sorted(Path(a.objects).glob("*.stl")) if not only or p.stem in only]
    rows, failed = [], []
    for p in stls:
        run = f"{a.tag}_{p.stem}"
        rep_path = runs_dir() / run / "report.json"
        if not a.collect_only and not rep_path.exists():
            rc = subprocess.call([sys.executable, "-m", "runner.scan", str(p), "--out", run, "--seed", str(a.seed),
                                  "--quiet"], cwd=REPO)
            if rc != 0:
                failed.append((p.stem, rc))
        if rep_path.exists():
            rows.append(row_from_report(p.stem, json.loads(rep_path.read_text())))
            print(json.dumps(rows[-1]), flush=True)
        else:
            failed.append((p.stem, "no report"))
    out = runs_dir() / f"{a.tag}_results"
    out.with_suffix(".json").write_text(json.dumps({"rows": rows, "failed": failed}, indent=1))
    out.with_suffix(".md").write_text(to_markdown(rows))
    print(to_markdown(rows))
    if failed:
        print("FAILED:", failed)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
