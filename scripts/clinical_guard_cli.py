#!/usr/bin/env python3
"""CLI wrapper for Med Auto Practice deterministic clinical span, ICD-10, and FHIR guard."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "src") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "src"))

from med_autopractice.medicine.span_and_coding_guard import (  # noqa: E402
    trim_fhir_bundle_for_context,
    verify_extracted_diagnosis_spans,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="MAP Deterministic Clinical Guard CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_sp = sub.add_parser("verify-spans", help="Verify extracted diagnoses against raw note offsets & modifiers")
    p_sp.add_argument("--note", required=True, type=Path)
    p_sp.add_argument("--items", required=True, type=Path)

    p_fh = sub.add_parser("trim-fhir", help="Trim bloated FHIR R4 Bundle JSON for safe LLM context")
    p_fh.add_argument("--bundle", required=True, type=Path)
    p_fh.add_argument("--max-entries", type=int, default=50)

    args = parser.parse_args(argv)
    if args.cmd == "verify-spans":
        note = args.note.read_text(encoding="utf-8")
        items = json.loads(args.items.read_text(encoding="utf-8"))
        rep = verify_extracted_diagnosis_spans(note, items)
        print(json.dumps(rep, indent=2, ensure_ascii=False))
        return 0 if rep["ok"] else 1

    bundle = json.loads(args.bundle.read_text(encoding="utf-8"))
    print(json.dumps(trim_fhir_bundle_for_context(bundle, max_entries=args.max_entries), indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
