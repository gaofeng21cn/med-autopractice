#!/usr/bin/env python3
"""Interactive and CLI setup wizard (`map_init.py`) for Med Auto Practice."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from med_autopractice.workflows.onboarding import MAPOnboardingWizard, PATTERN_FILES  # noqa: E402


def _interactive_prompt(wizard: MAPOnboardingWizard) -> int:
    status = wizard.inspect_status()
    print("=== Med Auto Practice (MAP) 快速初始化向导 ===")
    print("请选择您的起步方式（输入 1 / 2 / 3，直接回车默认选 2）：")
    for idx, ch in enumerate(status["onboarding_choices"], start=1):
        print(f"  {idx}. {ch['title']} —— {ch['description']}")
    raw = input("\n您的选择 [2]: ").strip() or "2"
    if raw == "1":
        res = wizard.init_tier0_draft()
    elif raw == "3":
        site_id = input("请输入站点代号（仅保存在本机仓库外，例如 my-ward-test）[ward-pilot]: ").strip() or "ward-pilot"
        channel = input("接入通道 (ip_kvm / browser_cdp / windows_uia) [ip_kvm]: ").strip() or "ip_kvm"
        pattern = input(f"界面形态 ({'/'.join(PATTERN_FILES)}) [win32_cs]: ").strip() or "win32_cs"
        res = wizard.init_tier2_hospital(site_id, channel=channel, ui_pattern=pattern)
    else:
        res = wizard.init_tier1_sandbox()
    print("\n" + json.dumps(res, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--tier",
        choices=("status", "tier0", "sandbox", "hospital", "qualify"),
        help="Non-interactive onboarding action",
    )
    parser.add_argument("--site-id", default="ward-pilot", help="Site ID for --tier hospital")
    parser.add_argument("--channel", choices=("ip_kvm", "browser_cdp", "windows_uia"), default="ip_kvm")
    parser.add_argument("--ui-pattern", choices=tuple(PATTERN_FILES), default="win32_cs")
    parser.add_argument("--site-dir", type=Path, default=None, help="Explicit private site directory outside Git")
    parser.add_argument("--config-root", type=Path, default=None, help="Override ~/.config/med-auto-practice")
    args = parser.parse_args(argv)

    wizard = MAPOnboardingWizard(config_root=args.config_root)
    if args.tier is None:
        if sys.stdin.isatty():
            return _interactive_prompt(wizard)
        print(json.dumps(wizard.inspect_status(), ensure_ascii=False, indent=2))
        return 0

    if args.tier == "status":
        res = wizard.inspect_status()
    elif args.tier == "tier0":
        res = wizard.init_tier0_draft()
    elif args.tier == "sandbox":
        res = wizard.init_tier1_sandbox(site_dir=args.site_dir)
    elif args.tier == "hospital":
        res = wizard.init_tier2_hospital(
            args.site_id,
            channel=args.channel,
            ui_pattern=args.ui_pattern,
            site_dir=args.site_dir,
        )
    else:
        res = wizard.qualify_site_status(site_dir=args.site_dir)

    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
