"""Keep the hosted scan backend reachable for the judging window.

The public page is static (Vercel). Uploads go to the FastAPI app on this machine through a
Cloudflare quick tunnel, whose address changes whenever the tunnel restarts. This loop:

  1. restarts the API if its health check fails,
  2. restarts the tunnel if the public address stops answering,
  3. rebuilds the static site with the new address and redeploys it,
  4. asks Windows not to sleep while it runs.

    python -m tools.hosting.keepalive --featured b787_final,vf_vehicle [--port 8011] [--once]

State (current backend address, featured runs) is kept in out/keepalive_state.json. The Vercel
project ids are read from out/vercel_project.json, which is not in the repository.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from tools.hosting.build_site import build

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "out"
STATE = OUT / "keepalive_state.json"
LOG = OUT / "keepalive.log"
URL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def log(msg: str) -> None:
    line = f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}"
    print(line, flush=True)
    try:
        OUT.mkdir(exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def healthy(base: str, timeout: float = 12.0) -> bool:
    try:
        req = urllib.request.Request(base.rstrip("/") + "/api/health", headers={"User-Agent": "hangar-keepalive"})
        with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 - our own endpoints
            return r.status == 200 and b'"ok"' in r.read(4096)
    except Exception:
        return False


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    OUT.mkdir(exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")


_MUTEX = None


def only_instance() -> bool:
    """True if no other keepalive is running. A named mutex, because a second process can bind a
    port that is already bound on Windows, so a port is not a reliable lock there."""
    global _MUTEX
    if os.name != "nt":
        return True
    import ctypes

    _MUTEX = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\HangarScanKeepalive")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def keep_awake() -> None:
    """Ask Windows not to sleep while this process lives (no effect elsewhere)."""
    if os.name == "nt":
        import ctypes

        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)  # CONTINUOUS | SYSTEM_REQUIRED


def kill_matching(image: str, needle: str) -> None:
    """Stop processes of this image whose command line contains `needle` (Windows only).

    Only our own API and tunnel are matched, never another program's tunnel."""
    if os.name != "nt":
        return
    ps = ("Get-CimInstance Win32_Process | Where-Object { $_.Name -eq '" + image + "' -and $_.CommandLine -like '*"
          + needle + "*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }")
    try:
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], stdin=subprocess.DEVNULL,  # noqa: S603, S607
                       capture_output=True, timeout=60, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        pass


def start_api(port: int, runs_dir: str) -> subprocess.Popen:
    kill_matching("python.exe", f"api.app:app --port {port}")
    env = dict(os.environ, HANGAR_RUNS_DIR=runs_dir)
    out = (OUT / "api.log").open("a", encoding="utf-8")
    return subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "api.app:app", "--port", str(port), "--log-level", "warning"],
        cwd=REPO, env=env, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


def start_tunnel(cloudflared: str, port: int, wait_s: float = 60.0) -> tuple[subprocess.Popen, str | None]:
    kill_matching("cloudflared.exe", f"127.0.0.1:{port}")
    path = OUT / "tunnel.log"
    out = path.open("w", encoding="utf-8")
    proc = subprocess.Popen(
        [cloudflared, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
        stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    t0 = time.time()
    while time.time() - t0 < wait_s:
        time.sleep(2)
        m = URL_RE.search(path.read_text(encoding="utf-8", errors="replace"))
        if m:
            return proc, m.group(0)
        if proc.poll() is not None:
            break
    return proc, None


def deploy(backend: str, featured: list[str], runs_dir: str, scope: str) -> bool:
    """Rebuild out/site for this backend address and publish it. True when the deploy command succeeded."""
    os.environ["HANGAR_RUNS_DIR"] = runs_dir
    site = build(backend, OUT / "site", featured)
    proj = OUT / "vercel_project.json"
    if not proj.is_file():
        log("no out/vercel_project.json, cannot deploy")
        return False
    (site / ".vercel").mkdir(exist_ok=True)
    (site / ".vercel" / "project.json").write_text(proj.read_text(encoding="utf-8"), encoding="utf-8")
    cmd = ["vercel", "deploy", "--prod", "--yes", "--scope", scope]
    if os.name == "nt":
        cmd = ["cmd", "/c", *cmd]
    try:
        r = subprocess.run(cmd, cwd=site, stdin=subprocess.DEVNULL, capture_output=True, text=True,  # noqa: S603
                           timeout=900, creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"deploy failed to run: {e}")
        return False
    tail = (r.stdout or "").strip().splitlines()[-1:] or (r.stderr or "").strip().splitlines()[-1:]
    log(f"deploy exit {r.returncode}: {tail[0] if tail else ''}")
    return r.returncode == 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8011)
    ap.add_argument("--featured", default="", help="comma-separated run names to bundle; default: the saved list")
    ap.add_argument("--runs-dir", default=os.environ.get("HANGAR_RUNS_DIR") or str(REPO / "runs"))
    ap.add_argument("--cloudflared", default=os.environ.get("CLOUDFLARED") or "cloudflared")
    ap.add_argument("--scope", default=os.environ.get("VERCEL_SCOPE") or "til-abs")
    ap.add_argument("--interval", type=float, default=60.0)
    ap.add_argument("--once", action="store_true", help="one pass, then exit (for testing)")
    ap.add_argument("--deploy", action="store_true",
                    help="rebuild and publish the site for the saved backend address now, then exit")
    a = ap.parse_args(argv)

    state = load_state()
    if a.featured:
        state["featured"] = [n for n in a.featured.split(",") if n]
    state.setdefault("featured", [])
    save_state(state)
    if a.deploy:
        if not state.get("backend"):
            log("no saved backend address; run the loop once first")
            return 1
        state["deployed"] = deploy(state["backend"], state["featured"], a.runs_dir, a.scope)
        state["deployed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        save_state(state)
        return 0 if state["deployed"] else 1
    if not a.once and not only_instance():
        return 0  # the scheduled task fires every few minutes; one loop is enough
    keep_awake()
    local = f"http://127.0.0.1:{a.port}"
    api_fail = pub_fail = 0
    log(f"keepalive up: port {a.port}, backend {state.get('backend')}, featured {state['featured']}")
    while True:
        # 1. the API on this machine
        if healthy(local, 30.0):
            api_fail = 0
        else:
            api_fail += 1
            if api_fail >= 3:  # three misses of 30 s each: a busy machine answers slowly, a dead one never
                log("API not answering, starting it")
                start_api(a.port, a.runs_dir)
                api_fail = 0
                time.sleep(15)
        # 2. the public address
        backend = state.get("backend")
        if backend and healthy(backend, 20.0):
            pub_fail = 0
        elif healthy(local, 30.0):
            pub_fail += 1
            if pub_fail >= 4 or not backend:
                log(f"public address {backend} not answering, starting a new tunnel")
                _, url = start_tunnel(a.cloudflared, a.port)
                pub_fail = 0
                if url:
                    for _ in range(12):  # a new quick tunnel takes a few seconds to resolve
                        if healthy(url, 20.0):
                            break
                        time.sleep(5)
                    log(f"new tunnel {url}")
                    state["backend"] = url
                    state["deployed"] = deploy(url, state["featured"], a.runs_dir, a.scope)
                    state["deployed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
                    save_state(state)
                else:
                    log("tunnel did not report an address")
        # 3. a deploy that failed earlier is retried; the featured list may have been changed by --deploy
        state = {**state, **{k: v for k, v in load_state().items() if k in ("featured", "deployed")}}
        if state.get("backend") and state.get("deployed") is False and healthy(state["backend"], 20.0):
            state["deployed"] = deploy(state["backend"], state["featured"], a.runs_dir, a.scope)
            state["deployed_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            save_state(state)
        if a.once:
            return 0
        time.sleep(a.interval)


if __name__ == "__main__":
    raise SystemExit(main())
