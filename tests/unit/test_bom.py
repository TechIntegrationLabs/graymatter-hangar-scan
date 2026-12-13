import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from bom import build_bom as bb

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("—", "–")


@pytest.fixture(scope="module")
def ctx():
    return bb.load_items()


def test_items_load_and_totals(ctx):
    assert len(ctx.items) >= 15
    pt, lo, hi = bb.totals(ctx.items)
    assert 0 < lo <= pt <= hi
    assert pt == pytest.approx(sum(i.qty * i.unit_price for i in ctx.items))
    for i in ctx.items:
        assert i.low <= i.unit_price <= i.high, i.id
    ids = [i.id for i in ctx.items]
    assert len(ids) == len(set(ids))


def test_counts_follow_fleet_yaml(ctx):
    fleet = yaml.safe_load((ROOT / "config" / "fleet.yaml").read_text(encoding="utf-8"))
    by_id = {i.id: i for i in ctx.items}
    assert by_id["ranger_mini"].qty == fleet["rovers"]
    assert by_id["rtc500"].qty == fleet["rovers"]
    assert by_id["rtc700"].qty == fleet["crane"] * fleet.get("crane_heads", 1)
    assert by_id["spheres"].qty == ctx.spheres


def test_counts_change_with_fleet(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "fleet.yaml").write_text("rovers: 3\ncrane: 1\n", encoding="utf-8")
    (tmp_path / "config" / "survey_targets.yaml").write_text(
        "targets:\n- {id: a, xyz: [0, 0, 0]}\n- {id: b, xyz: [1, 0, 0]}\n", encoding="utf-8")
    c = bb.load_items(root=tmp_path)
    by_id = {i.id: i for i in c.items}
    assert by_id["ranger_mini"].qty == 3
    assert by_id["spheres"].qty == 2
    assert bb.sensor_count(c.items) == 4


def test_sensor_count_within_limit(ctx):
    n = bb.sensor_count(ctx.items)
    assert 1 <= n <= bb.SENSOR_LIMIT
    # passive spheres are not sensors
    assert all(i.sensors == 0 for i in ctx.items if i.category == "target")


def test_every_item_has_source_and_label(ctx):
    for i in ctx.items:
        assert i.source_url.startswith("https://"), i.id
        assert i.label in bb.LABEL_TEXT, i.id


def test_premium_items_have_justification(ctx):
    premium = [i for i in ctx.items if i.premium]
    assert {"rtc500", "rtc700"} <= {i.id for i in premium}
    for i in ctx.items:
        if i.premium or i.unit_price >= 10000:
            assert i.premium, f"{i.id} costs over 10k and must be flagged premium"
        if i.premium:
            assert len(i.notes) > 200 and "Justification" in i.notes, i.id


def test_source_text_has_no_dashes(ctx):
    texts = [yaml.dump(yaml.safe_load((ROOT / "bom" / "items.yaml").read_text(encoding="utf-8")), allow_unicode=True),
             (ROOT / "docs" / "writeup.md").read_text(encoding="utf-8")]
    for t in texts:
        for ch in FORBIDDEN:
            assert ch not in t


def _fake_run(root: Path, rid: str):
    d = root / rid
    (d / "eval").mkdir(parents=True)
    rep = {
        "run_id": rid, "object": "thing.stl", "mission_time_s": 600.0, "wall_clock_s": 100.0,
        "collisions": {"count": 0, "items": []},
        "coverage_estimated": {"values": {"estimated_coverage": {"estimated_fraction": 0.9}}},
        "true_metrics": {"coverage": {"3mm": 0.5, "100mm": 0.6},
                         "accuracy": {"rms_0_100mm_mm": 0.4, "points_gt_100mm_total": 0, "points_total": 10},
                         "observable": {"coverage_3mm_over_observable": 0.8, "observable_fraction": 0.7}},
        "audit_pass": True,
        "sensors_used": ["tls_0: a (rover_0)", "tls_1: b (crane_0)"],
    }
    (d / "report.json").write_text(json.dumps(rep), encoding="utf-8")
    return rid


def test_read_run(tmp_path):
    rid = _fake_run(tmp_path, "r1")
    r = bb.read_run(tmp_path, rid)
    assert r["cov3"] == 0.5 and r["rovers"] == 1 and r["crane"] == 1 and r["audit"] is True
    with pytest.raises(FileNotFoundError):
        bb.read_run(tmp_path, "missing")


def test_pdf_builds_small_and_dash_free(tmp_path):
    runs = tmp_path / "runs"
    rid = _fake_run(runs, "r1")
    out = tmp_path / "bom.pdf"
    b = bb.build_pdf(out, runs, [("thing", rid)])
    assert out.exists()
    assert out.stat().st_size < 10 * 1024 * 1024
    assert out.read_bytes()[:5] == b"%PDF-"
    joined = "\n".join(b.log.strings)
    assert "F6RMWX" in joined and "Will Welsh" in joined
    assert "50.0%" in joined  # measured value injected from the run artifact
    for ch in FORBIDDEN:
        assert ch not in joined
    if shutil.which("pdftotext"):
        cmd = ["pdftotext", "-enc", "UTF-8", str(out), "-"]
        txt = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8").stdout
        for ch in FORBIDDEN:
            assert ch not in txt
    assert not re.search(r"\{\{|\}\}", joined), "unreplaced placeholder"


def test_pdf_without_runs_points_to_readme(tmp_path):
    b = bb.build_pdf(tmp_path / "b.pdf", tmp_path, [])
    assert any("repository README" in s for s in b.log.strings)


def test_dash_check_rejects():
    with pytest.raises(ValueError):
        bb.check_text("a — b")


def test_catwalk_units_add_scanners_and_posts(tmp_path, ctx):
    assert "catwalk_mount" not in {i.id for i in ctx.items}  # default fleet: BOM unchanged
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "fleet.yaml").write_text("rovers: 1\ncrane: 0\ncatwalk: 2\n", encoding="utf-8")
    (tmp_path / "config" / "survey_targets.yaml").write_text("targets:\n- {id: a, xyz: [0, 0, 0]}\n", encoding="utf-8")
    c = bb.load_items(root=tmp_path)
    by_id = {i.id: i for i in c.items}
    assert by_id["rtc500"].qty == 3 and by_id["catwalk_mount"].qty == 2
    assert by_id["geb_spare"].qty == 2  # catwalk scanners are mains powered: no spare batteries
    assert bb.sensor_count(c.items) == 3
