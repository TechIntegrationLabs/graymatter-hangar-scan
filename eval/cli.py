"""python -m eval.cli --object <stl> --ply <ply> --out <dir> [--seed 2026] [--samples N]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Independent hangar-scan evaluator")
    ap.add_argument("--object", required=True)
    ap.add_argument("--ply", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=2026)
    ap.add_argument("--samples", type=int, default=None)
    ap.add_argument("--tile-threshold", type=int, default=None, help="points above which tiling is used")
    a = ap.parse_args(argv)
    from eval.metrics import evaluate, summary_lines

    kw = {}
    if a.tile_threshold:
        kw["tile_threshold"] = a.tile_threshold
    try:
        m = evaluate(a.object, a.ply, a.out, seed=a.seed, n_samples=a.samples, **kw)
    except Exception as e:  # write a machine-readable failure so the runner can merge it
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=True)
        (out / "metrics.json").write_text(json.dumps({"error": f"{type(e).__name__}: {e}"}, indent=2))
        print(f"eval failed: {e}", file=sys.stderr)
        return 2
    print("\n".join(summary_lines(m)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
