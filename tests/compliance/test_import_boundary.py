"""Rule 7/12: controller code can never import the simulator, evaluator or auditor."""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = ("sim", "eval", "audit", "trimesh.load", "runner")


def test_import_linter_contracts_pass():
    exe = Path(sys.executable).with_name("lint-imports.exe")
    cmd = [str(exe)] if exe.exists() else [sys.executable, "-m", "importlinter.cli"]
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-2000:]


def test_controller_source_has_no_forbidden_imports_or_object_paths():
    """Static backstop independent of import-linter (catches importlib / string tricks)."""
    offenders = []
    for py in (ROOT / "controller").rglob("*.py"):
        src = py.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            else:
                continue
            for n in names:
                if n.split(".")[0] in ("sim", "eval", "audit", "runner"):
                    offenders.append(f"{py.name}: import {n}")
        for token in ("object.stl", "challenge-files", "b787", "inputs/", "__import__", "importlib"):
            if token in src:
                offenders.append(f"{py.name}: contains {token!r}")
    assert not offenders, offenders
