"""Build the BOM PDF with the appended system write-up.

    python -m bom.build_bom --out dist/BOM_F6RMWX.pdf [--runs-dir DIR] [--runs b787=<run_id> box=<run_id> ...]

Prices come from bom/items.yaml, counts from config/fleet.yaml, and every performance number comes from
<runs-dir>/<run_id>/report.json (and eval/metrics.json when present) at build time.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ROOT = Path(__file__).resolve().parent.parent
ITEMS_PATH = Path(__file__).resolve().parent / "items.yaml"
WRITEUP_PATH = ROOT / "docs" / "writeup.md"

TITLE = "Hangar Scan Challenge: bill of materials and system write-up"
UNIQUE_ID = "F6RMWX"
CANDIDATE = "Will Welsh"
SENSOR_LIMIT = 20
BANNED_CHARS = ("\u2014", "\u2013")  # em-dash, en-dash

CATEGORY_ORDER = ["platform", "sensor", "structure", "target", "compute", "network", "power", "service", "spares"]
CATEGORY_TITLE = {
    "platform": "Platforms",
    "sensor": "Perception sensors",
    "structure": "Added structures (masts, mounts, frames, standoffs)",
    "target": "Passive survey targets",
    "compute": "Compute",
    "network": "Network",
    "power": "Power and charging",
    "service": "Services and one-time costs",
    "spares": "Spares and charging",
}
LABEL_TEXT = {
    "MFR": "manufacturer",
    "RS": "reseller",
    "EST": "estimate",
    "ASM": "assumption",
}

# Palette: dark blue, cyan, green, amber, greys. No purple.
C_DARK = colors.HexColor("#12304f")
C_CYAN = colors.HexColor("#0e7490")
C_GREEN = colors.HexColor("#2f7d4f")
C_AMBER = colors.HexColor("#b45309")
C_GREY = colors.HexColor("#5b6670")
C_LIGHT = colors.HexColor("#eef2f5")
C_RULE = colors.HexColor("#c5ced6")


# --------------------------------------------------------------------------- data
@dataclass
class Item:
    id: str
    category: str
    item: str
    make_model: str
    qty_expr: str
    unit_price: float
    low: float
    high: float
    label: str
    source_url: str
    notes: str
    premium: bool = False
    sensors: int = 0
    qty: int = 0

    @property
    def ext(self) -> float:
        return self.qty * self.unit_price

    @property
    def ext_low(self) -> float:
        return self.qty * self.low

    @property
    def ext_high(self) -> float:
        return self.qty * self.high


@dataclass
class Context:
    rovers: int
    crane: int
    spheres: int
    catwalk: int = 0
    items: list[Item] = field(default_factory=list)


def load_fleet(root: Path = ROOT) -> dict:
    return yaml.safe_load((root / "config" / "fleet.yaml").read_text(encoding="utf-8"))


def count_spheres(root: Path = ROOT) -> int:
    data = yaml.safe_load((root / "config" / "survey_targets.yaml").read_text(encoding="utf-8"))
    return len(data["targets"])


def eval_qty(expr, names: dict) -> int:
    if isinstance(expr, int):
        return expr
    value = eval(str(expr), {"__builtins__": {}}, names)  # noqa: S307 - expression comes from our own yaml
    if int(value) != value or value < 0:
        raise ValueError(f"bad quantity {expr!r} -> {value!r}")
    return int(value)


def load_items(items_path: Path = ITEMS_PATH, root: Path = ROOT) -> Context:
    fleet = load_fleet(root)
    ctx = Context(rovers=int(fleet["rovers"]), crane=int(fleet["crane"]), spheres=count_spheres(root),
                  catwalk=int(fleet.get("catwalk", 0) or 0))
    names = {"rovers": ctx.rovers, "crane": ctx.crane, "spheres": ctx.spheres, "catwalk": ctx.catwalk,
             "crane_heads": ctx.crane * int(fleet.get("crane_heads", 1) or 1)}
    raw = yaml.safe_load(items_path.read_text(encoding="utf-8"))["items"]
    for r in raw:
        if r.get("omit_if_zero") and eval_qty(r["qty"], names) == 0:
            continue  # optional lines (catwalk posts) leave the default BOM unchanged
        price = float(r["unit_price"])
        ctx.items.append(
            Item(
                id=r["id"],
                category=r["category"],
                item=r["item"],
                make_model=r["make_model"],
                qty_expr=str(r["qty"]),
                unit_price=price,
                low=float(r.get("low", price)),
                high=float(r.get("high", price)),
                label=r["label"],
                source_url=r.get("source_url", ""),
                notes=" ".join(str(r.get("notes", "")).split()),
                premium=bool(r.get("premium", False)),
                sensors=int(r.get("sensors", 0)),
                qty=eval_qty(r["qty"], names),
            )
        )
    return ctx


def totals(items: list[Item]) -> tuple[float, float, float]:
    return (sum(i.ext for i in items), sum(i.ext_low for i in items), sum(i.ext_high for i in items))


def sensor_count(items: list[Item]) -> int:
    return sum(i.qty * i.sensors for i in items)


def money(x: float) -> str:
    return f"${x:,.0f}"


# ------------------------------------------------------------------------ results
def read_run(runs_dir: Path, run_id: str) -> dict:
    rdir = runs_dir / run_id
    report_path = rdir / "report.json"
    if not report_path.exists():
        raise FileNotFoundError(f"no report.json for run {run_id!r} under {runs_dir}")
    rep = json.loads(report_path.read_text(encoding="utf-8"))
    metrics = {}
    mp = rdir / "eval" / "metrics.json"
    if mp.exists():
        metrics = json.loads(mp.read_text(encoding="utf-8"))
    tm = rep.get("true_metrics") or {}
    cov = (tm.get("coverage") or metrics.get("coverage") or {})
    acc = (tm.get("accuracy") or metrics.get("accuracy") or {})
    obs = (tm.get("observable") or metrics.get("observable") or {})
    est_vals = (rep.get("coverage_estimated") or {}).get("values", {})
    est = (est_vals.get("estimated_coverage") or {}).get("estimated_fraction")
    sensors_used = rep.get("sensors_used") or []
    rovers = sum(1 for s in sensors_used if "(rover_" in s)
    crane = sum(1 for s in sensors_used if "(crane_" in s)
    catwalk = sum(1 for s in sensors_used if "(fixed_" in s)
    curve = []
    cp = rdir / "eval" / "coverage_curve.json"
    if cp.exists():
        curve = json.loads(cp.read_text(encoding="utf-8")).get("rows") or []
    return {
        "curve": curve,
        "crane_scanners": crane,
        "run_id": rep.get("run_id", run_id),
        "object": rep.get("object", "unknown"),
        "rovers": rovers,
        "crane": crane,
        "catwalk": catwalk,
        "mission_time_s": rep.get("mission_time_s"),
        "wall_clock_s": rep.get("wall_clock_s"),
        "cov3": cov.get("3mm"),
        "cov100": cov.get("100mm"),
        "cov3_obs": obs.get("coverage_3mm_over_observable"),
        "observable_fraction": obs.get("observable_fraction"),
        "rms": acc.get("rms_0_100mm_mm"),
        "gt100": acc.get("points_gt_100mm_total"),
        "points": acc.get("points_total"),
        "audit": rep.get("audit_pass"),
        "collisions": (rep.get("collisions") or {}).get("count"),
        "est_cov": est,
    }


def fleet_total(crane_heads: int, items_path: Path = ITEMS_PATH, root: Path = ROOT) -> float:
    """Point total of the configured fleet with a different number of scanners under the crane hook."""
    fleet = load_fleet(root)
    rovers, crane = int(fleet.get("rovers", 0)), int(fleet.get("crane", 0))
    names = {"rovers": rovers, "crane": crane, "spheres": count_spheres(root), "crane_heads": crane * crane_heads,
             "catwalk": int(fleet.get("catwalk", 0) or 0)}
    raw = yaml.safe_load(items_path.read_text(encoding="utf-8"))["items"]
    return float(sum(eval_qty(r["qty"], names) * float(r["unit_price"]) for r in raw))


CRANE_NOTE_UNMEASURED = (
    "The third is carried for aircraft-size objects, where the crane works for most of the mission. That choice "
    "rests on the log of the 787 run, not on a paired test, and dropping to two scanners is the first cost "
    "reduction we would try.")


def crane_pair_note(pair: list[dict] | None) -> str:
    """One paragraph comparing two runs of the same object that differ only in scanners under the hook."""
    if not pair or len(pair) != 2 or any(r.get("cov3") is None or not r.get("mission_time_s") for r in pair):
        return CRANE_NOTE_UNMEASURED
    a, b = sorted(pair, key=lambda r: r["crane_scanners"])
    na, nb = int(a["crane_scanners"]), int(b["crane_scanners"])
    if na == nb:
        return CRANE_NOTE_UNMEASURED
    ta, tb = float(a["mission_time_s"]) / 60.0, float(b["mission_time_s"]) / 60.0
    dc = 100.0 * (float(b["cov3"]) - float(a["cov3"]))
    dt = ta - tb
    obj = Path(str(a.get("object") or "the object").replace("\\", "/")).name
    text = (f"On {obj} the same fleet was run with {na} and with {nb} scanners under the hook, same seed and code: "
            f"with {na} it reaches {fmt_pct(a['cov3'])} within 3 mm in {ta:.1f} min of mission time, with {nb} it "
            f"reaches {fmt_pct(b['cov3'])} in {tb:.1f} min. The difference in hardware is "
            f"{money(fleet_total(nb) - fleet_total(na))}. ")
    if dc >= 0.5 or dt >= 0.05 * ta:
        text += f"That is the case for carrying {nb} on aircraft-size objects."
    elif dc <= -0.5 or dt <= -0.05 * ta:
        text += "The smaller cluster is the better buy on this object and is the first change we would make."
    else:
        text += ("The two are within run-to-run noise on this object, so the smaller cluster is the first cost "
                 "reduction we would make.")
    return text


def fmt_pct(x) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def fmt_time(s) -> str:
    if s is None:
        return "n/a"
    s = float(s)
    return f"{s / 60:.1f} min" if s < 5400 else f"{s / 3600:.2f} h"


def fmt_num(x, nd=2) -> str:
    return "n/a" if x is None else f"{x:.{nd}f}"


def fmt_int(x) -> str:
    return "n/a" if x is None else f"{int(x):,}"


def fmt_fleet(r: dict) -> str:
    parts = []
    if r["rovers"]:
        parts.append(f"{r['rovers']} rover" + ("s" if r["rovers"] != 1 else ""))
    if r["crane"]:
        parts.append(f"crane with {r['crane']} scanner" + ("s" if r["crane"] != 1 else ""))
    if r.get("catwalk"):
        parts.append(f"{r['catwalk']} catwalk")
    return " + ".join(parts) or "n/a"


RATIONALE_ORDER = ["V1", "H2", "H1", "V4", "V3", "V7", "V0"]


def _curve_marks(rows: list[dict], minutes=(20, 30, 45, 60, 90)) -> str:
    """Coverage within 3 mm and within 100 mm at a few fixed mission times and at the end,
    from eval/coverage_curve.json rows."""
    if not rows:
        return ""

    def one(r: dict, label: str) -> str:
        return f"{fmt_pct(r['coverage_3mm'])} and {fmt_pct(r.get('coverage_100mm'))} at {label}"

    out = []
    for m in minutes:
        near = min(rows, key=lambda r: abs(float(r["t_min"]) - m))
        if abs(float(near["t_min"]) - m) <= 1.0 and near is not rows[-1]:
            out.append(one(near, f"{m} min"))
    out.append(one(rows[-1], f"{float(rows[-1]['t_min']):.0f} min"))
    return ", ".join(out)


# ---------------------------------------------------------------------------- PDF
class TextLog:
    """Records every string handed to the PDF so tests can check it for forbidden characters."""

    def __init__(self) -> None:
        self.strings: list[str] = []

    def add(self, s: str) -> str:
        self.strings.append(s)
        return s


def check_text(s: str, where: str = "") -> str:
    for ch in BANNED_CHARS:
        if ch in s:
            raise ValueError(f"em-dash or en-dash found in text {where}: {s[:80]!r}")
    return s


def xml_escape(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def styles():
    base = getSampleStyleSheet()
    s = {}
    s["title"] = ParagraphStyle("t", parent=base["Title"], fontName="Helvetica-Bold", fontSize=20,
                                textColor=C_DARK, alignment=TA_LEFT, spaceAfter=2)
    s["sub"] = ParagraphStyle("sub", parent=base["Normal"], fontSize=9.5, leading=13, textColor=C_GREY)
    s["h1"] = ParagraphStyle("h1", parent=base["Heading1"], fontName="Helvetica-Bold", fontSize=15,
                             textColor=C_DARK, spaceBefore=6, spaceAfter=6)
    s["h2"] = ParagraphStyle("h2", parent=base["Heading2"], fontName="Helvetica-Bold", fontSize=11.5,
                             textColor=C_CYAN, spaceBefore=9, spaceAfter=3)
    s["body"] = ParagraphStyle("body", parent=base["Normal"], fontSize=9.5, leading=13.2, spaceAfter=5)
    s["bullet"] = ParagraphStyle("bullet", parent=s["body"], leftIndent=12, bulletIndent=2, spaceAfter=2)
    s["cell"] = ParagraphStyle("cell", parent=base["Normal"], fontSize=7, leading=8.6)
    s["cellb"] = ParagraphStyle("cellb", parent=s["cell"], fontName="Helvetica-Bold")
    s["cellr"] = ParagraphStyle("cellr", parent=s["cell"], alignment=2)
    s["hdr"] = ParagraphStyle("hdr", parent=s["cell"], fontName="Helvetica-Bold", textColor=colors.white)
    s["cat"] = ParagraphStyle("cat", parent=s["cell"], fontName="Helvetica-Bold", fontSize=8, textColor=C_DARK)
    s["stat_big"] = ParagraphStyle("sb", parent=base["Normal"], fontName="Helvetica-Bold", fontSize=15,
                                   leading=18, textColor=C_DARK)
    s["stat_small"] = ParagraphStyle("ss", parent=base["Normal"], fontSize=7.5, leading=9, textColor=C_GREY)
    s["src"] = ParagraphStyle("src", parent=s["cell"], fontSize=7.5, leading=9.5, spaceAfter=1)
    return s


def host(url: str) -> str:
    h = urlparse(url).netloc
    return h[4:] if h.startswith("www.") else h


class Builder:
    def __init__(self, ctx: Context, runs: list[dict], date: dt.date | None = None,
                 pair: list[dict] | None = None) -> None:
        self.ctx = ctx
        self.runs = runs
        self.pair = pair
        self.date = date or dt.date.today()
        self.st = styles()
        self.log = TextLog()

    # paragraph helpers: all text passes through the dash check and the log
    def P(self, text: str, style: str = "body") -> Paragraph:
        check_text(text, "paragraph")
        self.log.add(re.sub(r"<[^>]+>", "", text))
        return Paragraph(text, self.st[style])

    def stat(self, big: str, small: str) -> list:
        return [self.P(xml_escape(big), "stat_big"), self.P(xml_escape(small), "stat_small")]

    # ---- sections
    def title_block(self) -> list:
        c = self.ctx
        pt, lo, hi = totals(c.items)
        n_lines = len(c.items)
        flow = [
            self.P(xml_escape(TITLE), "title"),
            self.P(
                f"Unique ID <b>{UNIQUE_ID}</b>. Candidate: {CANDIDATE}. Date: {self.date.isoformat()}. "
                "Prices are in USD. They are estimates from public sources or stated assumptions, not quotes. "
                "Each price carries a source link and a label: MFR manufacturer, RS reseller, EST estimate, "
                "ASM assumption. For each premium item the Notes column gives the cost versus benefit "
                "justification. The system write-up follows the table.",
                "sub",
            ),
            Spacer(1, 4 * mm),
        ]
        no_public = [i for i in c.items if i.label in ("EST", "ASM")]
        share = sum(i.ext for i in no_public) / pt if pt else 0
        cells = [
            self.stat(money(pt), "POINT ESTIMATE"),
            self.stat(f"{money(lo)} to {money(hi)}", "RANGE"),
            self.stat(str(n_lines), "LINE ITEMS"),
            self.stat(f"{sensor_count(c.items)} of {SENSOR_LIMIT}", "PERCEPTION SENSORS (LIMIT 20)"),
            self.stat(f"{len(no_public)} lines, {100 * share:.0f}%", "NO PUBLIC PRICE (EST OR ASM), SHARE OF VALUE"),
        ]
        t = Table([cells], colWidths=[48 * mm, 62 * mm, 30 * mm, 55 * mm, 60 * mm])
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), C_LIGHT),
            ("LINEBELOW", (0, 0), (-1, -1), 1.2, C_CYAN),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 6),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        flow += [t, Spacer(1, 4 * mm)]
        flow += [self.fleet_summary(), Spacer(1, 4 * mm)]
        return flow

    def fleet_summary(self) -> Paragraph:
        c = self.ctx
        names = {}
        for i in c.items:
            if i.sensors:
                names[i.make_model] = names.get(i.make_model, 0) + i.qty * i.sensors
        sens = ", ".join(f"{n} x {m}" for m, n in names.items())
        fixed = (f"{c.catwalk} fixed scanners on posts on the existing catwalks, and " if c.catwalk else "and ")
        heads = c.crane * int(load_fleet().get("crane_heads", 1) or 1)
        return self.P(
            f"<b>Fleet.</b> {c.rovers} AgileX Ranger Mini 3.0 rovers, each carrying one scanner (a 1.6 m mast on "
            f"every other rover, a 0.65 m low mount on the rest), {fixed}"
            f"{heads} scanner{'s' if heads != 1 else ''} hung under the hook of the existing hangar crane "
            f"(the crane is existing infrastructure; only an "
            f"automation and anti-sway retrofit is priced). Perception sensors counted against the limit of "
            f"{SENSOR_LIMIT}: {sensor_count(c.items)} ({xml_escape(sens)}). The {c.spheres} passive survey spheres "
            "are not sensors and are listed as targets."
        )

    def bom_table(self) -> list:
        cols = [26 * mm, 36 * mm, 9 * mm, 20 * mm, 29 * mm, 23 * mm, 29 * mm, 101 * mm]
        hdr = ["ITEM", "MAKE AND MODEL", "QTY", "UNIT PRICE", "UNIT RANGE", "EXTENDED", "SOURCE", "NOTES"]
        rows: list[list] = [[self.P(h, "hdr") for h in hdr]]
        style_cmds: list = [
            ("BACKGROUND", (0, 0), (-1, 0), C_DARK),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, C_RULE),
            ("LEFTPADDING", (0, 0), (-1, -1), 3),
            ("RIGHTPADDING", (0, 0), (-1, -1), 3),
            ("TOPPADDING", (0, 0), (-1, -1), 2.5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5),
        ]
        cats = [c for c in CATEGORY_ORDER if any(i.category == c for i in self.ctx.items)]
        for c in self.ctx.items:
            if c.category not in cats:
                cats.append(c.category)
        for cat in cats:
            group = [i for i in self.ctx.items if i.category == cat]
            r = len(rows)
            rows.append([self.P(xml_escape(CATEGORY_TITLE.get(cat, cat).upper()), "cat")] + [""] * 7)
            style_cmds += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), C_LIGHT)]
            for i in group:
                has_range = (i.low, i.high) != (i.unit_price, i.unit_price)
                rng = f"{money(i.low)} to {money(i.high)}" if has_range else "fixed"
                src = (f'[{i.label}] <link href="{xml_escape(i.source_url)}" color="#0e7490">'
                       f"{xml_escape(host(i.source_url))}</link>")
                label_note = LABEL_TEXT.get(i.label, i.label)
                rows.append([
                    self.P(xml_escape(i.item) + (" <b>(premium)</b>" if i.premium else ""), "cell"),
                    self.P(xml_escape(i.make_model), "cell"),
                    self.P(str(i.qty), "cellr"),
                    self.P(money(i.unit_price), "cellr"),
                    self.P(rng, "cellr"),
                    self.P(f"<b>{money(i.ext)}</b>", "cellr"),
                    self.P(src + f"<br/>{label_note}", "cell"),
                    self.P(xml_escape(i.notes), "cell"),
                ])
            pt, lo, hi = totals(group)
            r = len(rows)
            rows.append([
                self.P(f"Subtotal, {xml_escape(CATEGORY_TITLE.get(cat, cat).lower())}", "cellb"), "", "", "", "",
                self.P(f"<b>{money(pt)}</b>", "cellr"),
                self.P(f"Range {money(lo)} to {money(hi)}", "cell"), "",
            ])
            style_cmds += [("SPAN", (0, r), (4, r)), ("SPAN", (6, r), (7, r)),
                           ("LINEABOVE", (0, r), (-1, r), 0.6, C_GREY)]
        pt, lo, hi = totals(self.ctx.items)
        r = len(rows)
        rows.append([
            self.P("GRAND TOTAL", "cellb"), "", "", "", "",
            self.P(f"<b>{money(pt)}</b>", "cellr"),
            self.P(f"<b>Range {money(lo)} to {money(hi)}</b>", "cell"), "",
        ])
        style_cmds += [("SPAN", (0, r), (4, r)), ("SPAN", (6, r), (7, r)),
                       ("BACKGROUND", (0, r), (-1, r), C_LIGHT), ("LINEABOVE", (0, r), (-1, r), 1.2, C_DARK)]
        r = len(rows)
        rows.append([
            self.P(f"Perception sensors: {sensor_count(self.ctx.items)} of {SENSOR_LIMIT} allowed.", "cellb"),
            "", "", "", "", "", "", "",
        ])
        style_cmds += [("SPAN", (0, r), (-1, r))]
        t = Table(rows, colWidths=cols, repeatRows=1)
        t.setStyle(TableStyle(style_cmds))
        return [t]

    def results_table(self):
        if not self.runs:
            return [self.P("Measured results are in the repository README.")]
        hdr = ["OBJECT", "FLEET", "SIM. MISSION TIME", "WALL-CLOCK TIME", "TRUE COVERAGE 3 mm",
               "TRUE COVERAGE 100 mm", "RMS 0 TO 100 mm", "POINTS BEYOND 100 mm", "ESTIMATED BY THE CONTROLLER",
               "AUDIT", "COLLISIONS"]
        rows = [[self.P(h, "hdr") for h in hdr]]
        for r in self.runs:
            rows.append([self.P(xml_escape(str(r["object"])), "cell"), self.P(fmt_fleet(r), "cell"),
                         self.P(fmt_time(r["mission_time_s"]), "cell"), self.P(fmt_time(r["wall_clock_s"]), "cell"),
                         self.P(fmt_pct(r["cov3"]), "cell"), self.P(fmt_pct(r["cov100"]), "cell"),
                         self.P("n/a" if r["rms"] is None else f"{r['rms']:.2f} mm", "cell"),
                         self.P(fmt_int(r["gt100"]), "cell"), self.P(fmt_pct(r["est_cov"]), "cell"),
                         self.P("n/a" if r["audit"] is None else ("pass" if r["audit"] else "FAIL"), "cell"),
                         self.P(fmt_int(r["collisions"]), "cell")])
        w = 273 / 11
        t = Table(rows, colWidths=[w * mm] * 11, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), C_DARK),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, C_RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return [t]

    def results_notes(self) -> list:
        if not self.runs:
            return []
        out = [self.P(
            "True coverage and RMS are evaluated against ground truth after the run, by the evaluator, which the "
            "controller never sees. The estimated coverage column is the controller's own figure, computed from "
            "its measurements during the run, and is not ground truth. It is a share of the surface the controller "
            "has seen, so it runs high on an object with surfaces no scanner could reach. Times are simulated "
            "mission time and the wall-clock time this simulation needed.")]
        for r in self.runs:
            if r["cov3_obs"] is not None:
                bp = self.P(
                    f"{xml_escape(str(r['object']))} (run {xml_escape(str(r['run_id']))}): "
                    f"{fmt_pct(r['observable_fraction'])} of the surface can be seen by any sensor; true coverage at "
                    f"3 mm over that observable part is {fmt_pct(r['cov3_obs'])}. "
                    + (f"{fmt_pct(1.0 - float(r['cov100']))} of the surface has no output point within 100 mm, "
                       "which is surface no scanner reached. " if r.get("cov100") is not None else "")
                    + f"Output cloud: {fmt_int(r['points'])} points.", "bullet")
                bp.bulletText = "\u2022"
                out.append(bp)
            marks = _curve_marks(r.get("curve") or [])
            if marks:
                cp = self.P(
                    f"{xml_escape(str(r['object']))}, true coverage within 3 mm and within 100 mm against "
                    f"simulated mission time (the points measured by each time, evaluated after the run): "
                    f"{marks}.", "bullet")
                cp.bulletText = "\u2022"
                out.append(cp)
        return out

    def rationale_table(self) -> list:
        """Measured design comparison, read from docs/rationale/results.json (built from stored runs)."""
        path = ROOT / "docs" / "rationale" / "results.json"
        if not path.exists():
            return [self.P("The measured comparison is in docs/rationale/README.md in the repository.")]
        variants = json.loads(path.read_text(encoding="utf-8")).get("variants") or {}
        order = [v for v in RATIONALE_ORDER if v in variants] + sorted(set(variants) - set(RATIONALE_ORDER))
        objects = [o for o in ("box", "vehicle", "machine")
                   if any(o in (variants[v].get("results") or {}) for v in order)]
        if not objects:
            return [self.P("The measured comparison is in docs/rationale/README.md in the repository.")]
        hdr = ["VARIANT", "SENSORS", "HARDWARE"] + [f"{o.upper()}: COVERAGE 3 mm, MISSION TIME" for o in objects]
        rows = [[self.P(h, "hdr") for h in hdr]]
        for v in order:
            x = variants[v]
            res = x.get("results") or {}
            if not res:
                continue
            cells = [self.P(xml_escape(str(x.get("label", v))), "cell"), self.P(fmt_int(x.get("sensors")), "cell"),
                     self.P(money(float(x.get("cost_usd") or 0)), "cell")]
            for o in objects:
                r = res.get(o)
                if not r:
                    cells.append(self.P("not run", "cell"))
                    continue
                txt = f"{fmt_pct(r.get('coverage_3mm'))}, {fmt_num(r.get('mission_min'), 1)} min"
                if r.get("collisions"):
                    txt += f", {int(r['collisions'])} collision" + ("s" if r["collisions"] != 1 else "")
                if r.get("audit_pass") is False:
                    txt += ", audit not passed"
                cells.append(self.P(txt, "cell"))
            rows.append(cells)
        n = len(objects)
        widths = [70 * mm, 18 * mm, 28 * mm] + [(273 - 116) / n * mm] * n
        t = Table(rows, colWidths=widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), C_DARK),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LINEBELOW", (0, 0), (-1, -1), 0.25, C_RULE),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        note = self.P(
            "One run per cell, seed 1, same code and settings for every variant. Coverage is true coverage "
            "within 3 mm from the evaluator. Hardware is the BOM point total for that fleet, shared items included.")
        return [t, Spacer(1, 1.5 * mm), note]

    # ---- write-up markdown
    def substitutions(self) -> dict:
        c = self.ctx
        return {
            "rovers": str(c.rovers),
            "crane": str(c.crane),
            "crane_scanners": str(c.crane * int(load_fleet().get("crane_heads", 1))),
            "n_spheres": str(c.spheres),
            "sensor_count": str(sensor_count(c.items)),
            "grand_total": money(totals(c.items)[0]),
            "crane_count_note": crane_pair_note(getattr(self, "pair", None)),
        }

    def inline(self, s: str) -> str:
        s = xml_escape(s)
        s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"`(.+?)`", r"<font face='Courier'>\1</font>", s)
        return s

    def writeup(self, md: str) -> list:
        subs = self.substitutions()
        flow: list = []
        para: list[str] = []

        def flush():
            if para:
                text = " ".join(para)
                for k, v in subs.items():
                    text = text.replace("{{" + k + "}}", v)
                flow.append(self.P(self.inline(text)))
                para.clear()

        for line in md.splitlines():
            ln = line.rstrip()
            if not ln:
                flush()
                continue
            if ln.startswith("# "):
                flush()
                flow.append(self.P(self.inline(ln[2:]), "h1"))
            elif ln.startswith("## "):
                flush()
                flow.append(self.P(self.inline(ln[3:]), "h2"))
            elif ln.startswith("- "):
                flush()
                text = ln[2:]
                for k, v in subs.items():
                    text = text.replace("{{" + k + "}}", v)
                p = self.P(self.inline(text), "bullet")
                p.bulletText = "\u2022"
                flow.append(p)
            elif ln.strip() == "{{results_table}}":
                flush()
                flow += self.results_table()
                flow.append(Spacer(1, 2 * mm))
            elif ln.strip() == "{{rationale_table}}":
                flush()
                flow += self.rationale_table()
                flow.append(Spacer(1, 2 * mm))
            elif ln.strip() == "{{results_notes}}":
                flush()
                flow += self.results_notes()
            else:
                para.append(ln.strip())
        flush()
        return flow

    def sources(self) -> list:
        seen: dict[str, list[str]] = {}
        for i in self.ctx.items:
            seen.setdefault(i.source_url, []).append(i.label)
        flow = [self.P("Sources", "h1")]
        flow.append(self.P(
            "One link per price basis. Labels: MFR manufacturer, RS reseller, EST estimate, ASM assumption. "
            "Links labelled EST or ASM point to the vendor family or reference the estimate was anchored to; the "
            "price itself is not published there.", "body"))
        for url, labels in sorted(seen.items(), key=lambda kv: host(kv[0])):
            tag = "/".join(sorted(set(labels)))
            link = f'<link href="{xml_escape(url)}" color="#0e7490">{xml_escape(url)}</link>'
            flow.append(self.P(f"[{tag}] {link}", "src"))
        return flow

    # ---- build
    def footer(self, canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(C_GREY)
        w, _ = landscape(A4)
        canvas.drawString(12 * mm, 7 * mm, f"{TITLE}. Unique ID {UNIQUE_ID}. Prices are estimates, not quotes.")
        canvas.drawRightString(w - 12 * mm, 7 * mm, f"Page {doc.page}")
        canvas.restoreState()

    def build(self, out: Path, writeup_path: Path = WRITEUP_PATH) -> Path:
        out.parent.mkdir(parents=True, exist_ok=True)
        doc = SimpleDocTemplate(
            str(out), pagesize=landscape(A4), leftMargin=12 * mm, rightMargin=12 * mm,
            topMargin=11 * mm, bottomMargin=13 * mm, title=TITLE, author=CANDIDATE,
            subject=f"Unique ID {UNIQUE_ID}",
        )
        story: list = []
        story += self.title_block()
        story += self.bom_table()
        story.append(KeepTogether([Spacer(1, 2 * mm)]))
        story.append(PageBreak())
        story += self.writeup(writeup_path.read_text(encoding="utf-8"))
        story.append(Spacer(1, 4 * mm))
        story += self.sources()
        for s in self.log.strings:
            check_text(s)
        doc.build(story, onFirstPage=self.footer, onLaterPages=self.footer)
        return out


def parse_runs(pairs: list[str]) -> list[tuple[str, str]]:
    out = []
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"--runs entries look like name=run_id, got {p!r}")
        k, v = p.split("=", 1)
        out.append((k, v))
    return out


def build_pdf(out: Path, runs_dir: Path | None = None, runs: list[tuple[str, str]] | None = None,
              date: dt.date | None = None, crane_pair: list[str] | None = None) -> Builder:
    ctx = load_items()
    rd = runs_dir or Path(os.environ.get("HANGAR_RUNS_DIR", "runs"))
    data = []
    for name, rid in runs or []:
        r = read_run(rd, rid)
        r["name"] = name
        data.append(r)
    pair = [read_run(rd, rid) for rid in crane_pair] if crane_pair else None
    b = Builder(ctx, data, date, pair)
    b.build(out)
    return b


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default="dist/BOM_F6RMWX.pdf")
    ap.add_argument("--runs-dir", default=None)
    ap.add_argument("--runs", nargs="*", default=[], help="name=run_id pairs")
    ap.add_argument("--crane-pair", default="",
                    help="two run ids of one object, comma-separated, that differ only in scanners under the hook")
    a = ap.parse_args(argv)
    out = Path(a.out)
    pair = [x for x in a.crane_pair.split(",") if x] or None
    b = build_pdf(out, Path(a.runs_dir) if a.runs_dir else None, parse_runs(a.runs), crane_pair=pair)
    pt, lo, hi = totals(b.ctx.items)
    print(f"wrote {out} ({out.stat().st_size / 1e6:.2f} MB); total {money(pt)} (range {money(lo)} to {money(hi)}); "
          f"sensors {sensor_count(b.ctx.items)}/{SENSOR_LIMIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
