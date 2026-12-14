"""Fill the results block of README.md from stored run artifacts.

    python -m tools.readme_results --runs "Boeing 787-10 sample=b787_final" "Vehicle=vf_vehicle" ...

Each value is read from the run's report.json (which embeds the evaluator's metrics). Nothing is
typed by hand: a run that is missing is listed as missing, not filled in.
"""
from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path

from benchmarks.run_suite import row_from_report, runs_dir

REPO = Path(__file__).resolve().parents[1]
BEGIN, END = "<!-- RESULTS:BEGIN -->", "<!-- RESULTS:END -->"
COLS = [("object", "Object"), ("cov_3mm_pct", "Coverage within 3 mm"),
        ("cov_3mm_of_observable_pct", "Of observable surface"), ("cov_100mm_pct", "Within 100 mm"),
        ("rms_0_100_mm", "RMS error"), ("mission_min", "Mission time (simulated)"), ("wall_min", "Wall clock"),
        ("points", "Output points"), ("collisions", "Collisions"), ("audit_pass", "Audit")]
# the directories a scan executes; documents, hosting tools and packaging are not in this list
PIPELINE = ["sim", "controller", "eval", "audit", "runner", "config", "contracts", "common", "recorder"]
FREEZE_TAG = "v-full"


def same_pipeline_as_tag(commits: set[str]) -> bool:
    """True when every listed commit has the same scan pipeline as the freeze tag."""
    for c in commits:
        if not c:
            return False
        r = subprocess.run(["git", "diff", "--quiet", FREEZE_TAG, c, "--", *PIPELINE], cwd=REPO,  # noqa: S603, S607
                           capture_output=True)
        if r.returncode != 0:
            return False
    return bool(commits)


def cell(key: str, v) -> str:
    if v is None:
        return "n/a"
    if key.endswith("_pct"):
        return f"{v:.1f}%"
    if key == "rms_0_100_mm":
        return f"{v:.2f} mm"
    if key in ("mission_min", "wall_min"):
        return f"{v:.1f} min"
    if key == "points":
        return f"{int(v):,}"
    if key == "audit_pass":
        return "pass" if v else "FAIL"
    return str(v)


def block(pairs: list[tuple[str, str]]) -> str:
    rows, commits, fleets, missing = [], set(), set(), []
    for label, run in pairs:
        p = runs_dir() / run / "report.json"
        if not p.is_file():
            missing.append(run)
            continue
        rep = json.loads(p.read_text(encoding="utf-8"))
        r = row_from_report(label, rep)
        r["run"] = run
        rows.append(r)
        commits.add(str(r.get("commit") or "")[:7])
        fleets.add(r.get("sensors"))
    out = ["**Measured results.** One run per object, seed 1, default settings, no per-object tuning. "
           "Every number is read from the run's stored `report.json`; coverage and error come from the "
           "evaluator, which runs only after the controller has exited.", "",
           "| " + " | ".join(h for _, h in COLS) + " |", "|" + "---|" * len(COLS)]
    for r in rows:
        out.append("| " + " | ".join(cell(k, r.get(k)) for k, _ in COLS) + " |")
    out += ["", f"Fleet in every row: {', '.join(str(f) for f in sorted(x for x in fleets if x))} perception sensors "
                "(limit 20). \"Of observable surface\" leaves out what no sensor could see, such as the face an "
                "object rests on. Wall clock is this development machine (four cores from 2014).",
            f"Runs: {', '.join('`' + r['run'] + '`' for r in rows)}. " + (
                f"Code: the scan pipeline of every run is identical to tag `{FREEZE_TAG}`."
                if same_pipeline_as_tag(commits) else
                f"Code: commits {', '.join('`' + c + '`' for c in sorted(commits) if c)}.")]
    if missing:
        out.append(f"Not yet run: {', '.join('`' + m + '`' for m in missing)}.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--runs", nargs="+", required=True, metavar="LABEL=RUN")
    ap.add_argument("--readme", default=str(REPO / "README.md"))
    ap.add_argument("--print", action="store_true", help="print the block, do not write")
    a = ap.parse_args(argv)
    pairs = [tuple(x.split("=", 1)) for x in a.runs]
    text = block(pairs)
    if a.print:
        print(text)
        return 0
    p = Path(a.readme)
    s = p.read_text(encoding="utf-8")
    i, j = s.index(BEGIN), s.index(END)
    p.write_text(s[: i + len(BEGIN)] + "\n" + text + "\n" + s[j:], encoding="utf-8", newline="\n")
    print(f"wrote {len(pairs)} rows to {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
