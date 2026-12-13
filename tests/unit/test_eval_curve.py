"""Coverage against mission time: points count from the moment their packet ended."""
import json

import numpy as np
import trimesh

from common.ply_io import PlyWriter
from eval.curve import coverage_curve


def test_curve_counts_points_from_their_packet_time(tmp_path):
    # a 1 m square plate; packet 0 (ends t=100) measured the x<0.5 half, packet 1 (t=200) the rest
    mesh = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], faces=[[0, 1, 2], [0, 2, 3]])
    obj = tmp_path / "plate.stl"
    mesh.export(obj)
    g = np.arange(0.001, 1.0, 0.002)
    X, Y = np.meshgrid(g, g)
    pts = np.c_[X.ravel(), Y.ravel(), np.zeros(X.size)].astype(np.float32)
    pid = (pts[:, 0] >= 0.5).astype(np.int64)
    perm = np.random.default_rng(0).permutation(len(pts))  # rows of a real export are not in time order
    pts, pid = pts[perm], pid[perm]
    run = tmp_path / "run"
    (run / "controller").mkdir(parents=True)
    (run / "sim").mkdir()
    with PlyWriter(run / "controller" / "object.ply") as w:
        w.write(pts, 0)
    np.savez(run / "controller" / "provenance.npz", packet_id=pid, index=np.arange(len(pid), dtype=np.int32))
    with open(run / "sim" / "timeline.jsonl", "w", encoding="utf-8") as f:
        f.write(json.dumps({"ev": "pose", "t": 0.0}) + "\n")
        for k, t1 in ((0, 100.0), (1, 200.0)):
            ev = {"ev": "capture", "t0": t1 - 50, "t1": t1, "packet_id": k}
            f.write(json.dumps(ev, separators=(",", ":")) + "\n")
    res = coverage_curve(run, obj, every_s=50.0, n_samples=20000)
    by_t = {round(r["t_s"]): r for r in res["rows"]}
    assert by_t[50]["points"] == 0 and by_t[50]["coverage_3mm"] == 0.0
    assert abs(by_t[100]["coverage_3mm"] - 0.5) < 0.02 and by_t[100]["coverage_100mm"] > 0.55
    assert abs(by_t[150]["coverage_3mm"] - 0.5) < 0.02
    assert by_t[200]["coverage_3mm"] > 0.999 and by_t[200]["points"] == len(pts)
    cov = [r["coverage_3mm"] for r in res["rows"]]
    assert cov == sorted(cov)
