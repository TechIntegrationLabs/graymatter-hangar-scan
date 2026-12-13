"""Run orchestrator: sim + controller + evaluator + auditor, then merge report.json / replay.json.

    python -m runner.scan <object.stl> --out <run_dir> [--seed 0] [--rovers N] [--crane 0|1]
                          [--catwalk 0..6] [--no-eval]
                          [--sim-module M] [--ctrl-module M]

Only this process, the simulator, the evaluator and the auditor ever see the object path. The
controller is started with an environment scrubbed of any variable whose value contains it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_REPLAY_FRAMES = 20_000
MAX_REPLAY_BYTES = 45_000_000
KEEP_EVENT_TYPES = {"capture", "collision", "start", "finish", "dock", "target_scan"}


# ----------------------------------------------------------------------------- helpers
def runs_root() -> Path:
    return Path(os.environ.get("HANGAR_RUNS_DIR") or "runs")


def resolve_run_dir(out: str) -> Path:
    p = Path(out)
    return p if p.is_absolute() else runs_root() / p


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(1 << 24):
            h.update(b)
    return h.hexdigest()


def scrubbed_env(secret_paths: list[str]) -> dict[str, str]:
    needles = set()
    for sp in secret_paths:
        for v in (
            sp,
            str(Path(sp).resolve()),
            sp.replace("\\", "/"),
            str(Path(sp).resolve()).replace("\\", "/"),
            str(Path(sp).resolve()).replace("/", "\\"),
        ):
            if v:
                needles.add(v.lower())
    out = {}
    for k, v in os.environ.items():
        vl = v.lower().replace("\\\\", "\\")
        if any(n in vl or n in vl.replace("\\", "/") for n in needles):
            continue
        out[k] = v
    return out


def _tee(proc: subprocess.Popen, log_path: Path, tag: str, quiet: bool) -> threading.Thread:
    def run():
        with open(log_path, "wb") as log:
            assert proc.stdout is not None
            for line in iter(proc.stdout.readline, b""):
                log.write(line)
                log.flush()
                if not quiet:
                    sys.stdout.write(f"[{tag}] " + line.decode("utf-8", "replace"))
                    sys.stdout.flush()

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def _load_json(path: Path):
    """(value, reason). Never raises."""
    try:
        if not path.exists():
            return None, f"missing: {path.name}"
        return json.loads(path.read_text()), None
    except Exception as e:  # noqa: BLE001
        return None, f"unreadable {path.name}: {type(e).__name__}: {e}"


def _load_jsonl(path: Path) -> list[dict]:
    out = []
    if not path.exists():
        return out
    for ln in path.read_text(errors="replace").splitlines():
        ln = ln.strip()
        if ln:
            try:
                out.append(json.loads(ln))
            except json.JSONDecodeError:
                pass
    return out


def _field(src, *names):
    if not isinstance(src, dict):
        return None
    for n in names:
        if n in src:
            return src[n]
    return None


# ----------------------------------------------------------------------------- merge
def _versions() -> dict:
    v = {"python": platform.python_version(), "platform": platform.platform()}
    for mod in ("numpy", "scipy", "trimesh", "open3d", "zmq"):
        try:
            v[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001
            v[mod] = None
    try:
        from contracts.messages import CONTRACT_VERSION

        v["contract"] = CONTRACT_VERSION
    except Exception:  # noqa: BLE001
        v["contract"] = None
    try:
        v["git_commit"] = (
            subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                timeout=10,
            ).stdout.strip()
            or None
        )
    except Exception:  # noqa: BLE001
        v["git_commit"] = None
    return v


def build_report(run_dir: Path, info: dict) -> dict:
    missing: dict[str, str] = {}

    def grab(path: Path, key: str):
        val, why = _load_json(path)
        if why:
            missing[key] = why
        return val

    sim_rep = grab(run_dir / "sim" / "sim_report.json", "sim_report")
    ctl_rep = grab(run_dir / "controller" / "controller_report.json", "controller_report")
    metrics = None if info.get("no_eval") else grab(run_dir / "eval" / "metrics.json", "eval_metrics")
    if info.get("no_eval"):
        missing["eval_metrics"] = "evaluation skipped (--no-eval)"
    audit = grab(run_dir / "audit" / "audit.json", "audit")
    colls = _load_jsonl(run_dir / "sim" / "collisions.jsonl")
    if metrics is not None and "error" in metrics:
        missing["eval_metrics"] = metrics["error"]
        metrics = None
    sensors = _field(ctl_rep, "sensors_used") or _field(sim_rep, "sensors_used")
    if sensors is None:
        missing["sensors_used"] = "neither controller_report.json nor sim_report.json lists sensors_used"
    mission = _field(sim_rep, "mission_time_s", "mission_time")
    if mission is None:
        missing["mission_time_s"] = missing.get("sim_report", "not present in sim_report.json")
    est = None
    if ctl_rep is not None:
        est = {"label": "estimated by controller", "values": ctl_rep}
    true = None
    if metrics is not None:
        true = {
            "label": "evaluated after run",
            "coverage": metrics.get("coverage"),
            "accuracy": metrics.get("accuracy"),
            "duplicates_uniformity": metrics.get("duplicates_uniformity"),
            "observable": metrics.get("observable"),
            "regions": metrics.get("regions"),
            "metrics_path": "eval/metrics.json",
        }
    return {
        "run_id": info["run_id"],
        "object": Path(info["object"]).name,
        "object_sha256": info.get("object_sha256"),
        "seed": info["seed"],
        "mission_time_s": mission,
        "wall_clock_s": info.get("wall_clock_s"),
        "wall_clock_breakdown_s": info.get("breakdown"),
        "collisions": {"count": len(colls), "items": colls},
        "coverage_estimated": est,
        "true_metrics": true,
        "audit_pass": None if audit is None else bool(audit.get("passed")),
        "audit_failures": None if audit is None else audit.get("failures"),
        "sensors_used": sensors,
        "unit_time_s": _field(ctl_rep, "unit_time_s"),
        "quality_profile": _field(ctl_rep, "quality_profile"),
        "stations": _field(ctl_rep, "stations"),
        "exit_codes": info.get("exit_codes"),
        "versions": _versions(),
        "null_reasons": missing,
    }


def _decimate(events: list[dict], cap: int) -> list[dict]:
    if len(events) <= cap:
        return events
    keep = [e for e in events if str(e.get("type") or e.get("kind")) in KEEP_EVENT_TYPES]
    rest = [e for e in events if str(e.get("type") or e.get("kind")) not in KEEP_EVENT_TYPES]
    room = max(0, cap - len(keep))
    if rest and room:
        step = int(len(rest) / room) + 1
        rest = rest[::step]
    else:
        rest = []
    merged = keep + rest
    merged.sort(key=lambda e: e.get("t", 0.0) if isinstance(e.get("t", 0.0), int | float) else 0.0)
    return merged[:cap]


def _fleet_defaults(repo_root: Path = REPO_ROOT) -> dict:
    """Fleet size from config/fleet.yaml (falls back to one rover, no crane)."""
    out = {"rovers": 1, "crane": 0, "crane_heads": 1, "catwalk": 0}
    try:
        import yaml

        d = yaml.safe_load((repo_root / "config" / "fleet.yaml").read_text(encoding="utf-8")) or {}
        out.update({k: int(d[k]) for k in out if k in d})
    except (OSError, ValueError, TypeError):
        pass
    return out


def _normalise_timeline(events: list[dict], mast_z: float = 1.60) -> list[dict]:
    """Simulator timeline -> viewer events (type, t, unit, xyz, yaw; captures with duration + window)."""
    out, last, mast = [], {}, {}
    for e in events:
        ev = e.get("ev") or e.get("type") or e.get("kind")
        unit = e.get("unit")
        pose = e.get("pose")
        if ev == "init" and e.get("mast_z"):
            mast[unit] = float(e["mast_z"])  # rovers carry the scanner at different heights
        if isinstance(pose, list) and len(pose) >= 6:
            last[unit] = pose
        if ev in ("pose", "init", "move_start", "move_end", "dock") and isinstance(pose, list):
            n = {"type": "pose", "t": e.get("t", 0.0), "unit": unit, "yaw": pose[5],
                 "xyz": [pose[0], pose[1], pose[2] if e.get("kind") == "crane" or abs(pose[2]) > 1 else 0.0]}
            out.append(n)
            if ev != "pose":
                n2 = {"type": {"init": "start"}.get(ev, ev), "t": e.get("t", 0.0), "unit": unit}
                if ev == "init" and unit in mast:
                    n2["mast_z"] = mast[unit]
                out.append(n2)
        elif ev == "capture":
            p = last.get(unit, [0, 0, 0, 0, 0, 0])
            z = p[2] if abs(p[2]) > 1 else mast.get(unit, mast_z)
            o = e.get("origin")  # where the instrument really was (several heads share one carrier)
            if isinstance(o, list) and len(o) == 3:
                p = [o[0], o[1], o[2], 0.0, 0.0, p[5]]
                z = o[2]
            out.append({"type": "capture", "t": e.get("t1"), "t_start": e.get("t0"), "t_end": e.get("t1"),
                        "duration_s": (e.get("t1", 0) - e.get("t0", 0)), "unit": unit, "sensor_id": e.get("sensor"),
                        "packet_id": e.get("packet_id"), "n_points": e.get("n_points"),
                        "window": [*e.get("az", [0, 0]), *e.get("el", [0, 0]), e.get("step")],
                        "pose": [p[0], p[1], z, 0.0, 0.0, p[5]]})
        elif ev == "targets":
            out.append({"type": "target_scan", "t": e.get("t1"), "t_start": e.get("t0"), "unit": unit,
                        "sensor_id": e.get("sensor"), "n": e.get("n")})
        elif ev == "collision":
            out.append({"type": "collision", "t": e.get("t"), "unit": unit, "a": e.get("part"), "b": e.get("other"),
                        "xyz": e.get("position"), "message": f"{e.get('part')} touched {e.get('other')}"})
        else:
            n = dict(e)
            n["type"] = ev
            out.append(n)
    return out


def _normalise_collisions(colls: list[dict]) -> list[dict]:
    return [{"t": c.get("t"), "unit": c.get("unit"), "a": c.get("part"), "b": c.get("other"),
             "xyz": c.get("position"), "penetration_m": c.get("penetration"),
             "message": f"{c.get('part')} touched {c.get('other')}"} for c in colls]


def build_replay(run_dir: Path, repo_root: Path = REPO_ROOT) -> dict:
    timeline = _normalise_timeline(_load_jsonl(run_dir / "sim" / "timeline.jsonl"))
    plan = _load_jsonl(run_dir / "controller" / "plan.jsonl")
    colls = _load_jsonl(run_dir / "sim" / "collisions.jsonl")
    targets = None
    try:
        import yaml

        targets = yaml.safe_load((repo_root / "config" / "survey_targets.yaml").read_text())
        targets = {"targets": targets.get("targets"), "diameter_m": targets.get("diameter_m")}
    except Exception:  # noqa: BLE001
        pass
    captures = [e for e in timeline if str(e.get("type") or e.get("kind")) == "capture"]
    preview = run_dir / "controller" / "object_preview.ply"
    cap = MAX_REPLAY_FRAMES
    while True:
        replay = {
            "version": 1,
            "timeline": _decimate(timeline, cap),
            "timeline_total_events": len(timeline),
            "planned_paths": plan,
            "targets": targets,
            "collisions": _normalise_collisions(colls),
            "captures": captures,
            "cloud_preview": "controller/object_preview.ply" if preview.exists() else None,
        }
        blob = json.dumps(replay, default=str)
        if len(blob) <= MAX_REPLAY_BYTES or cap < 200:
            return replay
        cap //= 2


# ----------------------------------------------------------------------------- main
def _terminate(p: subprocess.Popen, grace: float = 5.0) -> None:
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(grace)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def run(args) -> int:
    t_start = time.time()
    obj = Path(args.object).resolve()
    if not obj.exists():
        print(f"object not found: {obj}", file=sys.stderr)
        return 2
    run_dir = resolve_run_dir(args.out).resolve()
    for sub in ("sim", "controller", "eval", "audit"):
        (run_dir / sub).mkdir(parents=True, exist_ok=True)
    port = free_port()
    endpoint = f"tcp://127.0.0.1:{port}"
    py = sys.executable
    sim_cmd = [
        py,
        "-m",
        args.sim_module,
        "--object",
        str(obj),
        "--run",
        str(run_dir / "sim"),
        "--endpoint",
        endpoint,
        "--seed",
        str(args.seed),
        "--rovers",
        str(args.rovers),
        "--crane",
        str(args.crane),
        "--crane-heads",
        str(args.crane_heads),
        "--catwalk",
        str(args.catwalk),
    ]
    ctl_cmd = [py, "-m", args.ctrl_module, "--endpoint", endpoint, "--out", str(run_dir / "controller")]
    base_env = dict(os.environ, PYTHONUNBUFFERED="1")
    base_env["PYTHONPATH"] = str(REPO_ROOT) + os.pathsep + base_env.get("PYTHONPATH", "")
    ctl_env = scrubbed_env([str(obj), args.object])
    ctl_env["HANGAR_PROFILE"] = getattr(args, "quality", "full")
    ctl_env.update(PYTHONUNBUFFERED="1", PYTHONPATH=str(REPO_ROOT))
    info = {
        "run_id": f"{run_dir.name}-{uuid.uuid4().hex[:8]}",
        "object": str(obj),
        "seed": args.seed,
        "object_sha256": sha256_file(obj),
        "no_eval": args.no_eval,
        "exit_codes": {},
    }

    t0 = time.time()
    sim = subprocess.Popen(
        sim_cmd, cwd=REPO_ROOT, env=base_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    th_sim = _tee(sim, run_dir / "sim" / "console.log", "sim", args.quiet)
    time.sleep(args.sim_warmup)
    ctl = subprocess.Popen(
        ctl_cmd, cwd=REPO_ROOT, env=ctl_env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )
    th_ctl = _tee(ctl, run_dir / "controller" / "console.log", "ctrl", args.quiet)
    try:
        ctl.wait(timeout=args.ctrl_timeout)
    except subprocess.TimeoutExpired:
        print("controller timeout, killing", file=sys.stderr)
        _terminate(ctl)
        info["exit_codes"]["controller_timeout"] = True
    info["exit_codes"]["controller"] = ctl.returncode
    try:
        sim.wait(timeout=args.sim_grace)
    except subprocess.TimeoutExpired:
        print(f"sim did not exit within {args.sim_grace}s grace, killing", file=sys.stderr)
        _terminate(sim)
        info["exit_codes"]["sim_killed"] = True
    info["exit_codes"]["sim"] = sim.returncode
    th_sim.join(5)
    th_ctl.join(5)
    t_run = time.time() - t0

    t1 = time.time()
    eval_ply = run_dir / "controller" / "object.ply"
    if not args.no_eval:
        r = subprocess.run(
            [
                py,
                "-m",
                "eval.cli",
                "--object",
                str(obj),
                "--ply",
                str(eval_ply),
                "--out",
                str(run_dir / "eval"),
            ],
            cwd=REPO_ROOT,
            env=base_env,
            capture_output=True,
            text=True,
        )
        (run_dir / "eval" / "console.log").write_text(r.stdout + r.stderr)
        info["exit_codes"]["eval"] = r.returncode
        if not args.quiet:
            print(r.stdout, end="")
    t_eval = time.time() - t1
    t2 = time.time()
    r = subprocess.run(
        [py, "-m", "audit.cli", "--run", str(run_dir)],
        cwd=REPO_ROOT,
        env=base_env,
        capture_output=True,
        text=True,
    )
    (run_dir / "audit" / "console.log").write_text(r.stdout + r.stderr)
    info["exit_codes"]["audit"] = r.returncode
    if not args.quiet:
        print(r.stdout, end="")
    t_audit = time.time() - t2

    info["wall_clock_s"] = round(time.time() - t_start, 3)
    info["breakdown"] = {
        "sim_and_controller": round(t_run, 3),
        "eval": round(t_eval, 3),
        "audit": round(t_audit, 3),
    }
    try:
        report = build_report(run_dir, info)
    except Exception as e:  # noqa: BLE001
        report = {"run_id": info["run_id"], "error": f"report merge failed: {type(e).__name__}: {e}"}
    (run_dir / "report.json").write_text(json.dumps(report, indent=2, default=str))
    try:
        replay = build_replay(run_dir)
    except Exception as e:  # noqa: BLE001
        replay = {"error": f"replay merge failed: {type(e).__name__}: {e}"}
    (run_dir / "replay.json").write_text(json.dumps(replay, default=str))
    print(f"run {run_dir} done in {info['wall_clock_s']:.1f}s -> report.json, replay.json")
    ok = info["exit_codes"].get("controller") == 0 and info["exit_codes"].get("audit") == 0
    return 0 if ok else 1


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Run one full simulated hangar scan")
    ap.add_argument("object")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=0)
    fleet = _fleet_defaults()
    ap.add_argument("--rovers", type=int, default=fleet["rovers"], help="default from config/fleet.yaml")
    ap.add_argument("--crane", type=int, default=fleet["crane"], help="default from config/fleet.yaml")
    ap.add_argument("--crane-heads", type=int, default=fleet["crane_heads"],
                    help="scanners under the crane hook; default from config/fleet.yaml")
    ap.add_argument("--catwalk", type=int, default=fleet["catwalk"], choices=range(0, 7), metavar="0..6",
                    help="fixed scanners on posts on the hangar catwalks (config/platforms.yaml, installed); "
                         "default from config/fleet.yaml")
    ap.add_argument("--no-eval", action="store_true")
    ap.add_argument("--quality", choices=["full", "fast"], default="full",
                    help="full = 3 mm scan (default); fast = coarse preview, see config/mission.yaml profiles")
    ap.add_argument("--sim-module", default="sim.server")
    ap.add_argument("--ctrl-module", default="controller.main")
    ap.add_argument("--ctrl-timeout", type=float, default=6 * 3600)
    ap.add_argument("--sim-grace", type=float, default=60.0)
    ap.add_argument(
        "--sim-warmup",
        type=float,
        default=1.0,
        help="seconds to let the sim bind before the controller starts",
    )
    ap.add_argument("--quiet", action="store_true")
    return run(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
