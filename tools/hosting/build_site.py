"""Assemble the static front door for a static host (Vercel).

The static site is the built viewer (sample replay, design rationale). Uploads and jobs run on
the scan backend, so /upload and /api redirect there and /runs is proxied for replay files.

    python -m tools.hosting.build_site --backend https://backend.example --out out/site
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
# the same small read-only artifacts the API serves under /runs/<name>/
RUN_FILES = ("replay.json", "report.json", "controller/object_preview.ply", "eval/metrics.json",
             "eval/coverage_curve.json", "eval/regions.csv", "audit/audit.json", "controller/export_stats.json")


def add_featured(out: Path, runs_dir: Path, names: list[str]) -> None:
    """Copy finished runs into the site so their results do not depend on the backend being up."""
    rows = []
    for name in names:
        src = runs_dir / name
        if not (src / "replay.json").is_file():
            print(f"skip {name}: no replay.json")
            continue
        for rel in RUN_FILES:
            if (src / rel).is_file():
                dst = out / "featured" / name / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src / rel, dst)
        rep = json.loads((src / "report.json").read_text(encoding="utf-8")) if (src / "report.json").is_file() else {}
        met = src / "eval" / "metrics.json"
        cov = json.loads(met.read_text(encoding="utf-8")).get("coverage_3mm") if met.is_file() else None
        day = dt.date.fromtimestamp((src / "replay.json").stat().st_mtime).isoformat()
        rows.append({"name": name, "run": f"./featured/{name}/", "object": Path(str(rep.get("object", ""))).name,
                     "coverage_3mm": cov, "date": day})
    (out / "featured").mkdir(exist_ok=True)
    index = {"runs": rows, "bom": (out / "BOM_F6RMWX.pdf").is_file()}
    (out / "featured" / "index.json").write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")


def build(backend: str, out: Path, featured: list[str] | None = None) -> Path:
    backend = backend.rstrip("/")
    dist = REPO / "web" / "dist"
    if not (dist / "index.html").is_file():
        raise SystemExit("web/dist is missing: run `npm run build` in web/ first")
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(dist, out)
    cfg = {
        "cleanUrls": False,
        "redirects": [
            {"source": "/upload", "destination": f"{backend}/upload", "permanent": False},
            {"source": "/api/:path*", "destination": f"{backend}/api/:path*", "permanent": False},
        ],
        "rewrites": [{"source": "/runs/:path*", "destination": f"{backend}/runs/:path*"}],
        "headers": [{"source": "/(.*)", "headers": [{"key": "X-Content-Type-Options", "value": "nosniff"}]}],
    }
    bom = REPO / "dist" / "BOM_F6RMWX.pdf"  # the viewer links ./BOM_F6RMWX.pdf when the host serves it
    if bom.is_file():
        shutil.copyfile(bom, out / bom.name)
    if featured:
        add_featured(out, Path(os.environ.get("HANGAR_RUNS_DIR", REPO / "runs")), featured)
    (out / "vercel.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", required=True, help="public base URL of the scan backend")
    ap.add_argument("--out", default="out/site")
    ap.add_argument("--featured", default="", help="comma-separated finished run names to bundle")
    a = ap.parse_args()
    print(build(a.backend, (REPO / a.out).resolve(), [n for n in a.featured.split(",") if n]))


if __name__ == "__main__":
    main()
