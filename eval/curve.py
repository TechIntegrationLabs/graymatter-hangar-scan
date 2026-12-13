"""python -m eval.curve --run <run dir> --object <stl> [--every 300] [--samples 1000000]

True coverage against mission time for one finished run (evaluator side, after the run).

For each time T it reports the share of ground-truth samples that have an output point within
3 mm (and within 100 mm) among the output points whose measurement packet ended by T. The packet
of every output row comes from the provenance file, the end time of every packet from the
simulator's timeline.

The output cloud was thinned over the whole run, so a point kept from a late packet may have
displaced an earlier one. The curve is therefore a lower bound on what a run stopped at T would
have delivered, and it meets the run's own result at the end.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

from common.ply_io import PlyReader
from eval.metrics import EXCLUDE_M, nearest_to_gt
from eval.sample import load_mesh, sample_surface

COVER_M = 0.003


def packet_end_times(run: Path) -> dict[int, float]:
    out: dict[int, float] = {}
    with open(run / "sim" / "timeline.jsonl", encoding="utf-8") as f:
        for line in f:
            if '"ev":"capture"' not in line:
                continue
            e = json.loads(line)
            out[int(e["packet_id"])] = float(e["t1"])
    return out


def coverage_curve(run: Path, obj: Path, every_s: float = 300.0, n_samples: int = 1_000_000, seed: int = 2026) -> dict:
    reader = PlyReader(run / "controller" / "object.ply")
    pid = np.load(run / "controller" / "provenance.npz")["packet_id"]
    if len(pid) != reader.n:
        raise ValueError(f"provenance rows {len(pid)} != PLY rows {reader.n}")
    t_packet = packet_end_times(run)
    ids = np.unique(pid)
    missing = [int(i) for i in ids if int(i) not in t_packet]
    if missing:
        raise ValueError(f"{len(missing)} packets have no capture event in the timeline, e.g. {missing[:5]}")
    lut = np.zeros(int(ids.max()) + 1, np.float64)
    lut[ids] = [t_packet[int(i)] for i in ids]
    t_row = lut[pid]
    xyz = reader.xyz(0, reader.n)  # 12 bytes a point: 2 GB for an aircraft-size cloud
    order = np.argsort(t_row, kind="stable")
    t_sorted = t_row[order]
    t_end = float(t_sorted[-1])
    times = list(np.arange(every_s, t_end, every_s)) + [t_end]

    gt = sample_surface(load_mesh(obj), n_samples, seed).points
    best = np.full(len(gt), np.inf)
    rows, a = [], 0
    for T in times:
        b = int(np.searchsorted(t_sorted, T, side="right"))
        if b > a:
            todo = np.nonzero(best > COVER_M)[0]  # a covered sample stays covered; far ones may get closer
            if len(todo):
                d = nearest_to_gt(gt[todo], xyz[np.sort(order[a:b])], EXCLUDE_M, dup_cap=1000).d_gt
                best[todo] = np.minimum(best[todo], d)
            a = b
        rows.append({
            "t_s": float(T),
            "t_min": float(T) / 60.0,
            "points": b,
            "coverage_3mm": float(np.mean(best <= COVER_M)),
            "coverage_100mm": float(np.mean(best <= EXCLUDE_M)),
        })
    return {
        "label": "true coverage against mission time, from points measured by each time (a lower bound)",
        "run": str(run),
        "object": str(obj),
        "n_gt_samples": int(len(gt)),
        "seed": seed,
        "rows": rows,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="True coverage against mission time for a finished run")
    ap.add_argument("--run", required=True)
    ap.add_argument("--object", required=True)
    ap.add_argument("--every", type=float, default=300.0, help="seconds of mission time between rows")
    ap.add_argument("--samples", type=int, default=1_000_000)
    ap.add_argument("--seed", type=int, default=2026)
    a = ap.parse_args(argv)
    run = Path(a.run)
    res = coverage_curve(run, Path(a.object), a.every, a.samples, a.seed)
    out = run / "eval" / "coverage_curve.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2))
    print("mission min | points | coverage@3mm | coverage@100mm")
    for r in res["rows"]:
        c3, c100 = 100 * r["coverage_3mm"], 100 * r["coverage_100mm"]
        print(f"{r['t_min']:11.1f} | {r['points']:>11,d} | {c3:11.2f}% | {c100:13.2f}%")
    print(f"written {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
