import json

import yaml

from tools.rationale.collect import collect, fleet_cost


def _make_run(root, name, cov=0.8, passed=True):
    d = root / name
    (d / "eval").mkdir(parents=True)
    (d / "audit").mkdir()
    (d / "report.json").write_text(json.dumps({
        "run_id": name + "-abc", "mission_time_s": 600.0, "wall_clock_s": 90.0,
        "collisions": {"count": 0, "items": []}, "audit_pass": False,
        "sensors_used": ["tls_0: x", "tls_1: y"],
    }), encoding="utf-8")
    (d / "eval" / "metrics.json").write_text(json.dumps({
        "coverage": {"3mm": cov}, "accuracy": {"rms_0_100mm_mm": 0.5},
        "observable": {"coverage_3mm_over_observable": 0.99},
    }), encoding="utf-8")
    (d / "audit" / "audit.json").write_text(json.dumps({"passed": passed}), encoding="utf-8")


def test_collect_reads_runs_and_skips_missing(tmp_path):
    runs = tmp_path / "runs"
    _make_run(runs, "fake_box")
    manifest = tmp_path / "runs.yaml"
    manifest.write_text(yaml.safe_dump({"variants": {
        "VX": {"label": "Fake", "fleet": {"rovers": 2, "crane": 1, "crane_heads": 1, "catwalk": 0},
               "runs": {"box": "fake_box", "vehicle": "does_not_exist"}},
    }}), encoding="utf-8")
    res = collect(manifest, runs)
    v = res["variants"]["VX"]
    assert list(v["results"]) == ["box"]
    r = v["results"]["box"]
    assert r["coverage_3mm"] == 0.8
    assert r["observable_pct"] == 0.99
    assert r["rms_mm"] == 0.5
    assert r["mission_min"] == 10.0
    assert r["wall_s"] == 90.0
    assert r["audit_pass"] is True  # audit.json wins over the report flag
    assert r["collisions"] == 0
    assert r["run_id"] == "fake_box-abc"
    assert v["cost_usd"] > 0
    assert v["sensors"] == 3
    assert len(res["warnings"]) == 1 and "vehicle" in res["warnings"][0]


def test_fleet_cost_catwalk_adds_one_rtc500_each():
    base = fleet_cost({"rovers": 4, "crane": 1, "crane_heads": 3, "catwalk": 0})
    plus = fleet_cost({"rovers": 4, "crane": 1, "crane_heads": 3, "catwalk": 2})
    assert plus["sensors"] == base["sensors"] + 2
    assert plus["cost_usd"] > base["cost_usd"]
    assert base["sensors"] == 7
    none = fleet_cost({"rovers": 4, "crane": 0, "crane_heads": 0, "catwalk": 0})
    assert none["cost_usd"] < base["cost_usd"]
