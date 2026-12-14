"""Fail unless a finished scan produced a stitched PLY that passed the audit.

    python -m tools.ci.check_run <run dir> [--min-coverage 0.5]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("run")
    ap.add_argument("--min-coverage", type=float, default=0.5, help="true coverage within 3 mm, 0 to 1")
    a = ap.parse_args(argv)
    run = Path(a.run)
    ply = run / "controller" / "object.ply"
    report = json.loads((run / "report.json").read_text(encoding="utf-8"))
    metrics = json.loads((run / "eval" / "metrics.json").read_text(encoding="utf-8"))
    audit = json.loads((run / "audit" / "audit.json").read_text(encoding="utf-8"))
    cov = float(metrics["coverage_3mm"])
    n_coll = int(report["collisions"]["count"])
    print(f"ply {ply.stat().st_size} bytes, {audit['n_ply_rows']} rows")
    print(f"coverage within 3 mm {100 * cov:.1f}%, mission {report['mission_time_s'] / 60:.1f} min, "
          f"wall {report['wall_clock_s'] / 60:.1f} min, collisions {n_coll}, "
          f"audit {'pass' if audit['passed'] else 'FAIL'}")
    problems = []
    if not ply.is_file() or ply.stat().st_size < 1000:
        problems.append("no stitched PLY")
    if not audit["passed"]:
        problems.append(f"audit failed: {audit['failures'][:3]}")
    if cov < a.min_coverage:
        problems.append(f"coverage {cov:.3f} below {a.min_coverage}")
    if n_coll:
        problems.append(f"{n_coll} collisions")
    for p in problems:
        print("PROBLEM:", p)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
