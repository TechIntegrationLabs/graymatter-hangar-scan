"""python -m audit.cli --run <run_dir>  (exit 1 when the provenance audit fails)"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from audit.provenance import audit_run


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Provenance auditor")
    ap.add_argument("--run", required=True)
    ap.add_argument("--ply", default=None)
    a = ap.parse_args(argv)
    res = audit_run(a.run, a.ply)
    out = Path(a.run) / "audit"
    out.mkdir(parents=True, exist_ok=True)
    (out / "audit.json").write_text(json.dumps(res, indent=2, default=str))
    c = res.get("checks", {})
    rows = c.get("rows", {})
    print(
        f"audit {'PASS' if res.get('passed') else 'FAIL'}: rows={res.get('n_ply_rows')} "
        f"no_provenance={rows.get('rows_without_provenance')} mismatch={rows.get('rows_mismatch_gt_1e-5m')} "
        f"hmac_fail={c.get('hmac_and_chain', {}).get('n_hmac_failures')}"
    )
    for f in res.get("failures", []):
        print(" -", f)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
