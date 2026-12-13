"""Controller process entry point: python -m controller.main --endpoint tcp://... --out <dir>

Receives no object path. Talks to the simulator only through contracts over ZeroMQ.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from common.transport import Client


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--endpoint", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--config", default=None, help="override mission.yaml")
    a = ap.parse_args(argv)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    log_f = open(out / "controller.log", "a", encoding="utf-8")

    def log(msg: str):
        line = f"{time.strftime('%H:%M:%S')} {msg}"
        print(line, flush=True)
        log_f.write(line + "\n")
        log_f.flush()

    cfg = None
    if a.config:
        import yaml

        cfg = yaml.safe_load(Path(a.config).read_text())
    from controller.mission import Mission

    client = Client(a.endpoint)
    try:
        Mission(client, out, cfg=cfg, log=log).run()
    except Exception as e:  # always tell the sim to finish so the run directory is complete
        log(f"[error] {type(e).__name__}: {e}")
        import traceback

        log_f.write(traceback.format_exc())
        try:
            from contracts.messages import Finish

            client.call(Finish(reason=f"controller error: {type(e).__name__}"))
        except Exception:
            pass
        return 1
    finally:
        client.close()
        log_f.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
