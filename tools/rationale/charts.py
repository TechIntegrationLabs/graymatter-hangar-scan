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
BG, GRID, AXIS, TEXT, MUTED = "#0f1a2e", "#1f3050", "#8aa0bd", "#e2e8f0", "#8aa0bd"
VARIANT_COLOR = {"V1": "#22d3ee", "V4": "#22c55e", "V3": "#3b82f6", "V7": "#f59e0b", "V0": "#94a3b8"}
FALLBACK = ["#22d3ee", "#22c55e", "#3b82f6", "#f59e0b", "#94a3b8"]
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


def place_labels(labels: list[tuple[float, float, float, str, str]], top: float, bottom: float) -> list[str]:
    """Point labels that do not overprint: a label that would collide with one already placed moves down
    (or up near the axis) in 11 px steps. Points sharing an x value, such as one variant's objects at one
    cost, get a readable stack instead of a smudge."""
    step, char_w = 11.0, 5.6
    placed: list[tuple[float, float, float]] = []  # (x left, x right, baseline y)
    out = []
    for x, px, y, anchor, text in sorted(labels, key=lambda q: (q[2], q[0])):
        w = char_w * len(text)
        lx, rx = (x - w, x) if anchor == "end" else (x, x + w)

        def hits(yy: float, lx: float = lx, rx: float = rx) -> bool:
            return any(lx < r and rx > lft and abs(yy - py) < step for lft, r, py in placed)

        yy = y
        for k in range(1, 16):
            if not hits(yy):
                break
            down, up = y + step * k, y - step * k
            yy = down if down <= bottom and not hits(down) else up if up >= top and not hits(up) else down
        placed.append((lx, rx, yy))
        if abs(yy - y) > step / 2:  # moved off its marker: a thin leader line keeps the pairing readable
            out.append(f'<line x1="{f(px)}" y1="{f(y - 4)}" x2="{f(x)}" y2="{f(yy - 4)}" stroke="{MUTED}" '
                       'stroke-width="0.75" opacity="0.7"/>')
        out.append(f'<text x="{f(x)}" y="{f(yy)}" font-size="10" fill="{TEXT}" text-anchor="{anchor}">'
                   f"{escape(text)}</text>")
    return out


def scatter(title: str, xlabel: str, pts: list[dict], xkey: str, xscale: float, xfmt) -> str:
    pts = [p for p in pts if p.get(xkey) is not None]
    if not pts:
        return empty(title)
    order = sorted({p["variant"] for p in pts})
    x0, x1, y0, y1 = 48, W - 18, 40, H - 80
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
    labels: list[tuple[float, float, float, str, str]] = []  # (left, right, baseline y, anchor, text)
    for p in sorted(pts, key=lambda q: (q["variant"], q["object"])):
        px = x0 + (x1 - x0) * (p[xkey] / xscale) / xmax
        py = y1 - (y1 - y0) * min(p["cov"], 100) / 100
        c = color_for(p["variant"], order)
        o.append(marker(p["object"], px, py, c))
        anchor, dx = ("end", -9) if px > x1 - 50 else ("start", 9)
        text = f'{p["variant"]} {p["object"]}'
        labels.append((px + dx, px, py + 4, anchor, text))
    o.extend(place_labels(labels, y0 + 4, y1 + 4))
    # legend
    lx = 14
    for vid in order:
        o.append(f'<rect x="{lx}" y="{H - 36}" width="10" height="10" fill="{color_for(vid, order)}"/>'
                 f'<text x="{lx + 15}" y="{H - 27}" font-size="10" fill="{TEXT}">{escape(vid)}</text>')
        lx += 46
    lx = 14
    for obj in OBJECTS:
        o.append(marker(obj, lx + 5, H - 13, MUTED))
        o.append(f'<text x="{lx + 15}" y="{H - 9}" font-size="10" fill="{TEXT}">{obj}</text>')
        lx += 70
    return frame(title, "".join(o))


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
