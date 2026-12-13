# ruff: noqa: E501
"""Write one concept diagram per option to web/public/rationale/<id>.svg.

Each SVG shows a top view and a side view of the hangar with a neutral aircraft silhouette as the example
object, one glyph per carrier and its reach envelope. Output is deterministic. Palette: blue, cyan, green,
amber and greys only.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent.parent
OPTIONS = ROOT / "docs" / "rationale" / "options.json"
OUT = ROOT / "web" / "public" / "rationale"

W = 340
S = 3.7  # pixels per metre
HX, HY, HZ = 40.0, 36.0, 31.0  # half floor in x and y, ridge height
OX = W / 2  # screen x of hangar centre
TOP_Y0 = 34  # top of the top view
SIDE_Y0 = TOP_Y0 + 2 * HY * S + 44  # top of the side view

BG = "#0f1a2e"
LINE = "#8aa0bd"
FAINT = "#34507d"
PLANE = "#64748b"
TEXT = "#e2e8f0"
MUTED = "#8aa0bd"
COL = {
    "crane": "#3b82f6",
    "rover": "#22d3ee",
    "rover_low": "#22c55e",
    "fixed": "#94a3b8",
    "profiler": "#3b82f6",
    "tracker": "#f59e0b",
    "mirror": "#22d3ee",
    "arm": "#22c55e",
    "cable": "#f59e0b",
    "crawler": "#22c55e",
}
LABEL = {
    "crane": "Crane scanners",
    "rover": "High rover",
    "rover_low": "Low rover",
    "fixed": "Catwalk scanner",
    "profiler": "Crane profiler (sweep)",
    "tracker": "Tracker",
    "mirror": "Mirror cart",
    "arm": "Arm with camera",
    "cable": "Cable platform",
    "crawler": "Crawler",
}


def f(v: float) -> str:
    return f"{v:.1f}"


def tx(x: float) -> float:
    return OX + x * S


def ty(y: float) -> float:
    return TOP_Y0 + (HY - y) * S


def sz(z: float) -> float:
    return SIDE_Y0 + (HZ - z) * S


def line(x1, y1, x2, y2, color=LINE, w=1.2, dash=None, extra="") -> str:
    d = f' stroke-dasharray="{dash}"' if dash else ""
    return (f'<line x1="{f(x1)}" y1="{f(y1)}" x2="{f(x2)}" y2="{f(y2)}" stroke="{color}" '
            f'stroke-width="{w}"{d}{extra}/>')


def text(x, y, s, size=11, color=TEXT, anchor="start", weight="400") -> str:
    return (f'<text x="{f(x)}" y="{f(y)}" font-size="{size}" fill="{color}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{escape(s)}</text>')


def aircraft_top() -> str:
    # fuselage, swept wings, tailplane, all primitives
    fx0, fx1 = tx(-34), tx(34)
    c = ty(0)
    parts = [
        f'<rect x="{f(fx0)}" y="{f(c - 3 * S)}" width="{f(fx1 - fx0)}" height="{f(6 * S)}" rx="{f(3 * S)}"/>',
        f'<polygon points="{f(tx(4))},{f(c - 3 * S)} {f(tx(-8))},{f(ty(30))} {f(tx(-13))},{f(ty(30))} '
        f'{f(tx(-6))},{f(c - 3 * S)}"/>',
        f'<polygon points="{f(tx(4))},{f(c + 3 * S)} {f(tx(-8))},{f(ty(-30))} {f(tx(-13))},{f(ty(-30))} '
        f'{f(tx(-6))},{f(c + 3 * S)}"/>',
        f'<polygon points="{f(tx(-26))},{f(c - 3 * S)} {f(tx(-31))},{f(ty(11))} {f(tx(-34))},{f(ty(11))} '
        f'{f(tx(-31))},{f(c - 3 * S)}"/>',
        f'<polygon points="{f(tx(-26))},{f(c + 3 * S)} {f(tx(-31))},{f(ty(-11))} {f(tx(-34))},{f(ty(-11))} '
        f'{f(tx(-31))},{f(c + 3 * S)}"/>',
    ]
    return f'<g fill="{PLANE}" fill-opacity="0.45" stroke="{PLANE}" stroke-width="1">' + "".join(parts) + "</g>"


def aircraft_side() -> str:
    z0 = 1.2
    parts = [
        f'<rect x="{f(tx(-34))}" y="{f(sz(z0 + 6.5))}" width="{f(68 * S)}" height="{f(6.5 * S)}" rx="{f(3 * S)}"/>',
        f'<polygon points="{f(tx(-26))},{f(sz(z0 + 6))} {f(tx(-34))},{f(sz(17))} {f(tx(-30))},{f(sz(17))} '
        f'{f(tx(-20))},{f(sz(z0 + 6))}"/>',
        f'<rect x="{f(tx(-4))}" y="{f(sz(z0 + 2))}" width="{f(6 * S)}" height="{f(2 * S)}"/>',
        f'<rect x="{f(tx(-14))}" y="{f(sz(z0))}" width="{f(1.2 * S)}" height="{f(z0 * S)}"/>',
        f'<rect x="{f(tx(14))}" y="{f(sz(z0))}" width="{f(1.2 * S)}" height="{f(z0 * S)}"/>',
    ]
    return f'<g fill="{PLANE}" fill-opacity="0.45" stroke="{PLANE}" stroke-width="1">' + "".join(parts) + "</g>"


def hangar() -> str:
    o = []
    # top view
    o.append(f'<rect x="{f(tx(-HX))}" y="{f(ty(HY))}" width="{f(2 * HX * S)}" height="{f(2 * HY * S)}" '
             f'fill="none" stroke="{LINE}" stroke-width="1.6"/>')
    for yy in (-35.2, 35.2):  # crane runway rails
        o.append(line(tx(-HX), ty(yy), tx(HX), ty(yy), "#3b82f6", 1.4, "6 3"))
    for yy in (-33.6, 33.6):  # catwalks
        o.append(line(tx(-HX), ty(yy), tx(HX), ty(yy), PLANE, 1.4, "1.5 3"))
    o.append(aircraft_top())
    # side view
    o.append(f'<polygon points="{f(tx(-HX))},{f(sz(0))} {f(tx(-HX))},{f(sz(24))} {f(tx(0))},{f(sz(HZ))} '
             f'{f(tx(HX))},{f(sz(24))} {f(tx(HX))},{f(sz(0))}" fill="none" stroke="{LINE}" stroke-width="1.6"/>')
    o.append(line(tx(-HX), sz(0), tx(HX), sz(0), LINE, 2.0))
    o.append(line(tx(-HX), sz(20.2), tx(HX), sz(20.2), "#3b82f6", 1.4, "6 3"))
    for zz in (6, 12):
        o.append(line(tx(-HX), sz(zz), tx(-HX + 6), sz(zz), PLANE, 2.0))
        o.append(line(tx(HX - 6), sz(zz), tx(HX), sz(zz), PLANE, 2.0))
    o.append(aircraft_side())
    return "".join(o)


def reach(c: dict, color: str, clip_top: str, clip_side: str) -> str:
    r = max(float(c.get("reach_m", 0)) * S, 4.0)
    return (
        f'<circle cx="{f(tx(c["x"]))}" cy="{f(ty(c["y"]))}" r="{f(r)}" fill="{color}" fill-opacity="0.10" '
        f'stroke="{color}" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="3 3" clip-path="url(#{clip_top})"/>'
        f'<circle cx="{f(tx(c["x"]))}" cy="{f(sz(c["z"]))}" r="{f(r)}" fill="{color}" fill-opacity="0.10" '
        f'stroke="{color}" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="3 3" clip-path="url(#{clip_side})"/>'
    )


def arrow(x1, y1, x2, y2, color) -> str:
    a = math.atan2(y2 - y1, x2 - x1)
    p1 = (x2 - 7 * math.cos(a - 0.4), y2 - 7 * math.sin(a - 0.4))
    p2 = (x2 - 7 * math.cos(a + 0.4), y2 - 7 * math.sin(a + 0.4))
    return (line(x1, y1, x2, y2, color, 2.2) +
            f'<polygon points="{f(x2)},{f(y2)} {f(p1[0])},{f(p1[1])} {f(p2[0])},{f(p2[1])}" fill="{color}"/>')


def glyph(c: dict, mode: str) -> str:
    """Draw one carrier. mode is 'top' or 'side'."""
    t, color = c["type"], COL[c["type"]]
    px = tx(c["x"])
    py = ty(c["y"]) if mode == "top" else sz(c["z"])
    out = []
    if t == "crane":
        if mode == "top":
            out.append(line(px, ty(HY), px, ty(-HY), color, 3))
            out.append(f'<rect x="{f(px - 5)}" y="{f(py - 4)}" width="10" height="8" fill="{BG}" stroke="{color}" '
                       f'stroke-width="1.6"/>')
        else:
            out.append(f'<rect x="{f(px - 6)}" y="{f(sz(20.2) - 3)}" width="12" height="6" fill="{BG}" '
                       f'stroke="{color}" stroke-width="1.6"/>')
            out.append(line(px, sz(20.2) + 3, px, py - 5, color, 1.4))
        out.append(f'<polygon points="{f(px)},{f(py - 6)} {f(px + 6)},{f(py)} {f(px)},{f(py + 6)} {f(px - 6)},{f(py)}" '
                   f'fill="{color}"/>')
    elif t in ("rover", "rover_low"):
        h = 9 if t == "rover" else 7
        if mode == "top":
            out.append(f'<rect x="{f(px - h / 2)}" y="{f(py - h / 2)}" width="{h}" height="{h}" rx="2" '
                       f'fill="{color}"/>')
        else:
            floor = sz(0)
            out.append(f'<rect x="{f(px - h / 2 - 1)}" y="{f(floor - 4)}" width="{h + 2}" height="4" rx="1" '
                       f'fill="{color}"/>')
            out.append(line(px, floor - 4, px, py, color, 1.8))
            out.append(f'<circle cx="{f(px)}" cy="{f(py)}" r="3" fill="{BG}" stroke="{color}" stroke-width="1.8"/>')
    elif t == "fixed":
        d = -1 if c["x"] > 0 else 1
        out.append(f'<polygon points="{f(px)},{f(py - 6)} {f(px)},{f(py + 6)} {f(px + d * 10)},{f(py)}" fill="{color}"/>')
    elif t == "profiler":
        x2 = tx(c["sweep_to_x"])
        out.append(arrow(px, py, x2, py, color))
        out.append(f'<rect x="{f(px - 4)}" y="{f(py - 6)}" width="8" height="12" fill="{BG}" stroke="{color}" '
                   f'stroke-width="1.6"/>')
    elif t == "tracker":
        out.append(f'<circle cx="{f(px)}" cy="{f(py)}" r="6" fill="{BG}" stroke="{color}" stroke-width="1.8"/>')
        out.append(line(px - 9, py, px + 9, py, color, 1.4))
        out.append(line(px, py - 9, px, py + 9, color, 1.4))
    elif t == "mirror":
        out.append(f'<polygon points="{f(px - 7)},{f(py + 3)} {f(px - 3)},{f(py - 3)} {f(px + 7)},{f(py - 3)} '
                   f'{f(px + 3)},{f(py + 3)}" fill="{color}" fill-opacity="0.5" stroke="{color}" stroke-width="1.6"/>')
    elif t == "arm":
        out.append(f'<polyline points="{f(px)},{f(py)} {f(px + 9)},{f(py - 7)} {f(px + 17)},{f(py + 1)}" fill="none" '
                   f'stroke="{color}" stroke-width="2.6" stroke-linejoin="round"/>')
        out.append(f'<circle cx="{f(px)}" cy="{f(py)}" r="3.5" fill="{color}"/>')
        out.append(f'<circle cx="{f(px + 17)}" cy="{f(py + 1)}" r="3" fill="{BG}" stroke="{color}" stroke-width="1.6"/>')
    elif t == "cable":
        if mode == "top":
            for cx_, cy_ in ((-HX, HY), (HX, HY), (-HX, -HY), (HX, -HY)):
                out.append(line(tx(cx_), ty(cy_), px, py, color, 1.0))
        else:
            for cx_ in (-HX, HX):
                out.append(line(tx(cx_), sz(28), px, py, color, 1.0))
        out.append(f'<rect x="{f(px - 4)}" y="{f(py - 4)}" width="8" height="8" fill="{color}"/>')
    elif t == "crawler":
        out.append(f'<rect x="{f(px - 7)}" y="{f(py - 3)}" width="14" height="6" rx="3" fill="{color}"/>')
        out.append(f'<circle cx="{f(px - 4)}" cy="{f(py + 3)}" r="1.8" fill="{BG}"/>')
        out.append(f'<circle cx="{f(px + 4)}" cy="{f(py + 3)}" r="1.8" fill="{BG}"/>')
    return "".join(out)


def legend_icon(t: str, x: float, y: float) -> str:
    """Compact marker for the legend, centred on (x, y)."""
    color = COL[t]
    if t == "crane":
        return f'<polygon points="{f(x)},{f(y - 6)} {f(x + 6)},{f(y)} {f(x)},{f(y + 6)} {f(x - 6)},{f(y)}" fill="{color}"/>'
    if t in ("rover", "rover_low"):
        h = 9 if t == "rover" else 7
        return f'<rect x="{f(x - h / 2)}" y="{f(y - h / 2)}" width="{h}" height="{h}" rx="2" fill="{color}"/>'
    if t == "fixed":
        return f'<polygon points="{f(x - 4)},{f(y - 6)} {f(x - 4)},{f(y + 6)} {f(x + 6)},{f(y)}" fill="{color}"/>'
    if t == "profiler":
        return arrow(x - 7, y, x + 7, y, color)
    if t == "tracker":
        return (f'<circle cx="{f(x)}" cy="{f(y)}" r="5" fill="none" stroke="{color}" stroke-width="1.8"/>'
                + line(x - 8, y, x + 8, y, color, 1.2) + line(x, y - 8, x, y + 8, color, 1.2))
    if t == "mirror":
        return (f'<polygon points="{f(x - 7)},{f(y + 3)} {f(x - 3)},{f(y - 3)} {f(x + 7)},{f(y - 3)} '
                f'{f(x + 3)},{f(y + 3)}" fill="{color}" fill-opacity="0.5" stroke="{color}" stroke-width="1.4"/>')
    if t == "arm":
        return (f'<polyline points="{f(x - 7)},{f(y + 3)} {f(x)},{f(y - 4)} {f(x + 7)},{f(y + 2)}" fill="none" '
                f'stroke="{color}" stroke-width="2.4"/>')
    if t == "cable":
        return (line(x - 8, y - 6, x, y, color, 1.2) + line(x + 8, y - 6, x, y, color, 1.2)
                + f'<rect x="{f(x - 3)}" y="{f(y - 3)}" width="6" height="6" fill="{color}"/>')
    return f'<rect x="{f(x - 7)}" y="{f(y - 3)}" width="14" height="6" rx="3" fill="{color}"/>'


def render(opt: dict) -> str:
    carriers = opt["diagram"]["carriers"]
    kinds: list[str] = []
    counts: dict[str, int] = {}
    for c in carriers:
        counts[c["type"]] = counts.get(c["type"], 0) + 1
        if c["type"] not in kinds:
            kinds.append(c["type"])
    legend_y0 = SIDE_Y0 + HZ * S + 34
    rows = (len(kinds) + 1) // 2
    height = int(legend_y0 + rows * 20 + 30)
    title = f"Concept diagram: {opt['title']}"
    o = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {height}" width="{W}" height="{height}" '
        f'font-family="Inter, Segoe UI, Helvetica, Arial, sans-serif" role="img" aria-label="{escape(title, {chr(34): "&quot;"})}">',
        f"<title>{escape(title)}</title>",
        f'<rect width="{W}" height="{height}" rx="10" fill="{BG}"/>',
        "<defs>"
        f'<clipPath id="ct"><rect x="{f(tx(-HX))}" y="{f(ty(HY))}" width="{f(2 * HX * S)}" height="{f(2 * HY * S)}"/></clipPath>'
        f'<clipPath id="cs"><polygon points="{f(tx(-HX))},{f(sz(0))} {f(tx(-HX))},{f(sz(24))} {f(tx(0))},{f(sz(HZ))} '
        f'{f(tx(HX))},{f(sz(24))} {f(tx(HX))},{f(sz(0))}"/></clipPath></defs>',
        text(12, 20, "Top view", 12, TEXT, weight="600"),
        text(W - 12, 20, "hangar 80 x 72 m", 11, MUTED, "end"),
        text(12, SIDE_Y0 - 12, "Side view", 12, TEXT, weight="600"),
        text(W - 12, SIDE_Y0 - 12, "ridge 31 m", 11, MUTED, "end"),
        hangar(),
        text(tx(HX) - 6, ty(-HY) - 8, "example aircraft", 10, MUTED, "end"),
    ]
    for c in carriers:
        o.append(reach(c, COL[c["type"]], "ct", "cs"))
    for c in carriers:
        o.append(glyph(c, "top"))
        o.append(glyph(c, "side"))
    o.append(text(12, legend_y0 - 12, "Dashed blue: crane runway. Dotted grey: catwalks. Shaded: reach.", 10, MUTED))
    for i, k in enumerate(kinds):
        cx = 12 + (i % 2) * (W / 2)
        cy = legend_y0 + (i // 2) * 20 + 8
        o.append(legend_icon(k, cx + 9, cy))
        n = counts[k]
        o.append(text(cx + 24, cy + 4, LABEL[k] + (f" x{n}" if n > 1 else ""), 11, TEXT))
    o.append("</svg>")
    return "\n".join(o) + "\n"


def main(options_path: Path = OPTIONS, out_dir: Path = OUT) -> int:
    data = json.loads(options_path.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    for opt in data["options"]:
        (out_dir / f"{opt['id']}.svg").write_text(render(opt), encoding="utf-8", newline="\n")
    print(f"diagrams: wrote {len(data['options'])} SVGs to {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
