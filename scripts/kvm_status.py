"""Inspect local kvm-bridge shared-service state without connecting a device or crossing venvs."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from med_autopractice.adapters.drivers.kvm_driver import (  # noqa: E402
    KVMBridgeHttpTransport,
    discover_kvm_bridge_profile,
)
from med_autopractice.adapters.ui import UIStateError  # noqa: E402


def inspect_kvm_bridge(profile: str | Path | None = None) -> dict:
    resolved = discover_kvm_bridge_profile(profile)
    if not resolved.is_file():
        return {
            "installed": False,
            "profile": str(resolved),
            "connected": False,
            "hint": "Run `kvm-bridge init --backend mock` or configure ~/.config/kvm-bridge/device.json.",
        }
    transport = KVMBridgeHttpTransport(profile=resolved)
    try:
        st = transport.status()
        return {
            "installed": True,
            "gateway_running": True,
            "profile": str(resolved),
            "backend": st.get("backend", "ip_kvm"),
            "connected": bool(st.get("connected", False)),
            "control_mode": st.get("control_mode"),
            "vision_policy": st.get("vision_policy"),
            "runtime_revision": st.get("runtime_revision"),
            "clinical_ui_qualified": False,
        }
    except UIStateError as err:
        return {
            "installed": True,
            "gateway_running": False,
            "profile": str(resolved),
            "connected": False,
            "reason": str(err),
            "clinical_ui_qualified": False,
        }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", help="Explicit kvm-bridge device.json path")
    args = parser.parse_args(argv)
    report = inspect_kvm_bridge(args.profile)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("installed") else 1


if __name__ == "__main__":
    raise SystemExit(main())
