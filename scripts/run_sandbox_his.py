#!/usr/bin/env python3
"""Launch the local loopback visual synthetic HIS workstation (`SYNTH-HIS`)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
for p in (ROOT, SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from examples.sandbox_his.web_app import VisualSandboxHISServer  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8780, help="Loopback port (0 for random free port)")
    parser.add_argument("--open-browser", action="store_true", help="Open in default local browser")
    args = parser.parse_args(argv)

    server = VisualSandboxHISServer()
    url = server.start(host="127.0.0.1", port=args.port)
    print(json.dumps({
        "sandbox": "SYNTH-HIS",
        "url": url,
        "recorder_events_url": url.rstrip("/") + "/api/recorder/events",
        "data_scope": "100% synthetic (SYNTH-P01 / SYNTH-E01)",
    }, ensure_ascii=False, indent=2), flush=True)
    if args.open_browser:
        webbrowser.open(url)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
