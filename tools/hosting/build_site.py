"""Assemble the static front door for a static host (Vercel).

The static site is the built viewer (sample replay, design rationale). Uploads and jobs run on
the scan backend, so /upload and /api redirect there and /runs is proxied for replay files.

    python -m tools.hosting.build_site --backend https://backend.example --out out/site
"""
from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def build(backend: str, out: Path) -> Path:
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
    (out / "vercel.json").write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--backend", required=True, help="public base URL of the scan backend")
    ap.add_argument("--out", default="out/site")
    a = ap.parse_args()
    print(build(a.backend, (REPO / a.out).resolve()))


if __name__ == "__main__":
    main()
