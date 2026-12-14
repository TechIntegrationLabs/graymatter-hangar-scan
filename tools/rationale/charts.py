"""Write SVG charts from docs/rationale/results.json to web/public/rationale/.

Hand written SVG so the output is deterministic and has no font or backend dependency. With no measured
runs every chart says "No measured runs yet". Palette: blue, cyan, green, amber and greys only.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent.parent
RESULTS = ROOT / "docs" / "rationale" / "results.json"
OUT = ROOT / "web" / "public" / "rationale"

W, H = 400, 320
SH = 400  # scatter charts are taller so the many runs between 55 and 85 percent spread out
BG, GRID, AXIS, TEXT, MUTED = "#0f1a2e", "#1f3050", "#8aa0bd", "#e2e8f0", "#8aa0bd"
# The crane-scanner series (V1 three heads, H2 two, H1 one) uses cyan, light blue and light amber so the three
# stay apart from each other and from V3 blue, V4 green and V7 amber. web/src/Rationale.tsx reads these from
# rationale.json ("colors"), so the table swatches match the charts.
VARIANT_COLOR = {"V1": "#22d3ee", "H2": "#93c5fd", "H1": "#fde68a", "V4": "#22c55e", "V3": "#3b82f6", "V7": "#f59e0b",
                 "V0": "#94a3b8"}
FALLBACK = ["#22d3ee", "#22c55e", "#3b82f6", "#f59e0b", "#94a3b8", "#93c5fd", "#fde68a"]
OBJECTS = ["box", "vehicle", "machine"]
FONT = 'font-family="Inter, Segoe UI, Helvetica, Arial, sans-serif"'


def f(v: float) -> str:
    return f"{v:.1f}"


def nice_max(v: float) -> float:
    if v <= 0:
        return 1.0
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 2, 2.5, 5, 10):
        if v <= m * mag:
            return m * mag
    return 10 * mag


def points(results: dict) -> list[dict]:
    pts = []
    for vid, v in (results.get("variants") or {}).items():
        for obj, r in (v.get("results") or {}).items():
            if r.get("coverage_3mm") is None:
                continue
            pts.append({"variant": vid, "object": obj, "cov": 100.0 * r["coverage_3mm"], "min": r.get("mission_min"),
                        "cost": v.get("cost_usd")})
    return pts


def color_for(vid: str, order: list[str]) -> str:
    return VARIANT_COLOR.get(vid) or FALLBACK[order.index(vid) % len(FALLBACK)]


def variant_colors(results: dict) -> dict[str, str]:
    """Colour per measured variant, the same ones the charts use."""
    order = sorted({p["variant"] for p in points(results)})
    return {vid: color_for(vid, order) for vid in order}


def frame(title: str, body: str, height: int = H) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" {FONT} '
        f'role="img" aria-label="{escape(title)}"><title>{escape(title)}</title>'
        f'<rect width="{W}" height="{height}" rx="10" fill="{BG}"/>'
        f'<text x="14" y="22" font-size="13" font-weight="600" fill="{TEXT}">{escape(title)}</text>{body}</svg>\n'
    )


def empty(title: str) -> str:
    return frame(title, f'<text x="{W / 2}" y="{H / 2}" font-size="14" fill="{MUTED}" text-anchor="middle">'
                        "No measured runs yet</text>")


def marker(obj: str, x: float, y: float, color: str) -> str:
    if obj == "vehicle":
        return f'<rect x="{f(x - 4.5)}" y="{f(y - 4.5)}" width="9" height="9" fill="{color}"/>'
    if obj == "machine":
        return (f'<polygon points="{f(x)},{f(y - 6)} {f(x + 6)},{f(y)} {f(x)},{f(y + 6)} {f(x - 6)},{f(y)}" '
                f'fill="{color}"/>')
    return f'<circle cx="{f(x)}" cy="{f(y)}" r="5" fill="{color}"/>'


def place_labels(marks: list[tuple[float, float, str]], area: tuple[float, float, float, float]) -> list[str]:
    """Point labels that never sit on a marker or on another label.

    marks: (marker x, marker y, text); area: (left, top, right, bottom) a label must stay inside. Each label tries
    right of, left of, above and below its marker, then right and left again further up or down in 11 px steps with
    a thin leader line back to the marker. Labels are placed in order of crowding, most crowded first, so a point
    with free space nearby does not take the only slot a crowded neighbour has. If nothing fits, the label takes the
    candidate with the least overlap."""
    step, char_w, pad = 11.0, 5.6, 1.0
    left, top, right, bottom = area
    blocked = [(x - 6.5, y - 6.5, x + 6.5, y + 6.5) for x, y, _ in marks]  # every marker is an obstacle
    out = []

    def overlap(r: tuple[float, float, float, float]) -> float:
        tot = 0.0
        for q in blocked:
            w = min(r[2], q[2]) - max(r[0], q[0]) + pad
            h = min(r[3], q[3]) - max(r[1], q[1]) + pad
            if w > 0 and h > 0:
                tot += w * h
        return tot

    def crowd(m: tuple[float, float, str]) -> int:
        return -sum(1 for x, y, _ in marks if abs(x - m[0]) < 40 and abs(y - m[1]) < 22)

    for px, py, text in sorted(marks, key=lambda m: (crowd(m), m[1], m[0])):
        w = char_w * len(text)
        cands = [("start", px + 9, py + 4, False), ("end", px - 9, py + 4, False),
                 ("middle", px, py - 10, False), ("middle", px, py + 17, False)]
        for k in range(1, 13):
            for dy in (-step * k, step * k):
                cands += [("start", px + 9, py + 4 + dy, True), ("end", px - 9, py + 4 + dy, True)]
        best = None
        for anchor, x, base, lead in cands:
            lx = x - w if anchor == "end" else x - w / 2 if anchor == "middle" else x
            r = (lx, base - 9, lx + w, base + 2)
            if r[0] < left or r[2] > right or r[1] < top or r[3] > bottom:
                continue
            ov = overlap(r)
            if best is None or ov < best[0]:
                best = (ov, anchor, x, base, lead, r)
            if ov == 0:
                break
        if best is None:  # no candidate inside the area at all: plain right-hand label
            best = (0, "start", px + 9, py + 4, False, (px + 9, py - 5, px + 9 + w, py + 6))
        _, anchor, x, base, lead, r = best
        blocked.append(r)
        if lead:
            ex = r[0] - 1 if anchor == "start" else r[2] + 1
            out.append(f'<line x1="{f(px + (5 if anchor == "start" else -5))}" y1="{f(py)}" x2="{f(ex)}" '
                       f'y2="{f(base - 4)}" stroke="{MUTED}" stroke-width="0.75" opacity="0.7"/>')
        out.append(f'<text x="{f(x)}" y="{f(base)}" font-size="10" fill="{TEXT}" text-anchor="{anchor}">'
                   f"{escape(text)}</text>")
    return out


def scatter(title: str, xlabel: str, pts: list[dict], xkey: str, xscale: float, xfmt) -> str:
    pts = [p for p in pts if p.get(xkey) is not None]
    if not pts:
        return empty(title)
    order = sorted({p["variant"] for p in pts})
    x0, x1, y0, y1 = 48, W - 18, 40, SH - 80
    xmax = nice_max(max(p[xkey] for p in pts) / xscale)
    o = []
    for i in range(6):
        gy = y1 - (y1 - y0) * i / 5
        o.append(f'<line x1="{x0}" y1="{f(gy)}" x2="{x1}" y2="{f(gy)}" stroke="{GRID}"/>')
        o.append(f'<text x="{x0 - 6}" y="{f(gy + 4)}" font-size="10" fill="{MUTED}" text-anchor="end">{i * 20}%</text>')
    for i in range(5):
        gx = x0 + (x1 - x0) * i / 4
        o.append(f'<line x1="{f(gx)}" y1="{y0}" x2="{f(gx)}" y2="{y1}" stroke="{GRID}"/>')
        o.append(f'<text x="{f(gx)}" y="{y1 + 14}" font-size="10" fill="{MUTED}" text-anchor="middle">'
                 f"{xfmt(xmax * i / 4)}</text>")
    o.append(f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="{AXIS}"/>'
             f'<line x1="{x0}" y1="{y0}" x2="{x0}" y2="{y1}" stroke="{AXIS}"/>')
    o.append(f'<text x="{f((x0 + x1) / 2)}" y="{y1 + 30}" font-size="11" fill="{AXIS}" text-anchor="middle">'
             f"{escape(xlabel)}</text>")
    o.append(f'<text x="12" y="{f((y0 + y1) / 2)}" font-size="11" fill="{AXIS}" text-anchor="middle" '
             f'transform="rotate(-90 12 {f((y0 + y1) / 2)})">Coverage at 3 mm</text>')
    marks: list[tuple[float, float, str]] = []
    for p in sorted(pts, key=lambda q: (q["variant"], q["object"])):
        px = x0 + (x1 - x0) * (p[xkey] / xscale) / xmax
        py = y1 - (y1 - y0) * min(p["cov"], 100) / 100
        c = color_for(p["variant"], order)
        o.append(marker(p["object"], px, py, c))
        marks.append((px, py, f'{p["variant"]} {p["object"]}'))
    o.extend(place_labels(marks, (x0 + 2, y0 - 8, W - 4, y1 + 2)))
    # legend
    lx = 14
    for vid in order:
        o.append(f'<rect x="{lx}" y="{SH - 36}" width="10" height="10" fill="{color_for(vid, order)}"/>'
                 f'<text x="{lx + 15}" y="{SH - 27}" font-size="10" fill="{TEXT}">{escape(vid)}</text>')
        lx += 46
    lx = 14
    for obj in OBJECTS:
        o.append(marker(obj, lx + 5, SH - 13, MUTED))
        o.append(f'<text x="{lx + 15}" y="{SH - 9}" font-size="10" fill="{TEXT}">{obj}</text>')
        lx += 70
    return frame(title, "".join(o), SH)


def bars(title: str, pts: list[dict]) -> str:
    rows = [p for p in pts if p.get("cost") and p["cov"] > 0]
    if not rows:
        return empty(title)
    order = sorted({p["variant"] for p in rows})
    rows.sort(key=lambda p: (p["object"], p["cost"] / p["cov"]))
    vals = [p["cost"] / p["cov"] / 1000.0 for p in rows]  # thousand USD per covered percent
    vmax = nice_max(max(vals))
    row_h, top, left, right = 22, 38, 92, 54
    height = int(top + row_h * len(rows) + 42)
    o = []
    for i, (p, v) in enumerate(zip(rows, vals, strict=True)):
        y = top + i * row_h
        bw = (W - left - right) * v / vmax
        o.append(f'<text x="{left - 8}" y="{y + 13}" font-size="10" fill="{TEXT}" text-anchor="end">'
                 f'{escape(p["variant"])} {escape(p["object"])}</text>')
        o.append(f'<rect x="{left}" y="{y + 2}" width="{f(max(bw, 1))}" height="14" rx="2" '
                 f'fill="{color_for(p["variant"], order)}"/>')
        o.append(f'<text x="{f(left + bw + 6)}" y="{y + 13}" font-size="10" fill="{MUTED}">{v:.1f}k</text>')
    o.append(f'<text x="{left}" y="{height - 22}" font-size="10" fill="{AXIS}">'
             "Hardware cost per covered percent at 3 mm,</text>"
             f'<text x="{left}" y="{height - 8}" font-size="10" fill="{AXIS}">thousand USD. Lower is better.</text>')
    return frame(title, "".join(o), height)


def build(results: dict, out_dir: Path = OUT) -> list[Path]:
    pts = points(results)
    charts = {
        "chart-coverage-time.svg": scatter("Coverage against mission time", "Mission time, minutes", pts, "min", 1.0,
                                           lambda v: f"{v:g}"),
        "chart-coverage-cost.svg": scatter("Coverage against hardware cost", "Hardware cost, thousand USD", pts,
                                           "cost", 1000.0, lambda v: f"{v:g}"),
        "chart-cost-per-percent.svg": bars("Cost per covered percent", pts),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for name, svg in charts.items():
        p = out_dir / name
        p.write_text(svg, encoding="utf-8", newline="\n")
        paths.append(p)
    return paths


def main(results_path: Path = RESULTS, out_dir: Path = OUT) -> int:
    results = json.loads(results_path.read_text(encoding="utf-8")) if results_path.exists() else {}
    paths = build(results, out_dir)
    print(f"charts: wrote {len(paths)} SVGs to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
