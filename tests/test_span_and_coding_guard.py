from __future__ import annotations

import json
from pathlib import Path

from med_autopractice.medicine.span_and_coding_guard import (
    trim_fhir_bundle_for_context,
    verify_extracted_diagnosis_spans,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_stage_manifest_is_wired_into_v2_package() -> None:
    pkg = json.loads((REPO_ROOT / "opl-package.json").read_text(encoding="utf-8"))
    stages_ref = pkg["provides"]["agent"]["stages_ref"]
    manifest_path = REPO_ROOT / stages_ref.lstrip("./")
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["stages"]) == 4


def test_span_and_modifier_guard_catches_negation_and_family_history() -> None:
    note = "患者主诉反复咳嗽3天。否认胸痛及咯血。家族史：父亲患冠心病。出院诊断：急性支气管炎。"
    good_start = note.index("急性支气管炎")
    good_end = good_start + len("急性支气管炎")

    ok_report = verify_extracted_diagnosis_spans(
        note,
        [
            {
                "label": "急性支气管炎",
                "span_text": "急性支气管炎",
                "start_char": good_start,
                "end_char": good_end,
                "assertion_status": "active",
                "icd10_code": "J20.9",
            }
        ],
    )
    assert ok_report["ok"] is True

    bad_report = verify_extracted_diagnosis_spans(
        note,
        [
            {"label": "胸痛", "span_text": "胸痛", "assertion_status": "active", "icd10_code": "R07.4"},
            {"label": "冠心病", "span_text": "冠心病", "assertion_status": "active", "icd10_code": "BAD_CODE"},
        ],
    )
    assert bad_report["ok"] is False
    codes = {x["code"] for x in bad_report["issues"]}
    assert "active_diagnosis_modifier_conflict" in codes
    assert "invalid_icd10_format" in codes


def test_fhir_bundle_trimmer_strips_narrative_html() -> None:
    bundle = {
        "resourceType": "Bundle",
        "type": "searchset",
        "entry": [
            {
                "resource": {
                    "resourceType": "Observation",
                    "id": "obs-1",
                    "text": {"status": "generated", "div": "<div>Huge HTML block</div>"},
                    "meta": {"versionId": "2", "security": [{"code": "R"}]},
                    "valueQuantity": {"value": 6.1, "unit": "mmol/L"},
                }
            }
        ],
    }
    trimmed = trim_fhir_bundle_for_context(bundle)
    res = trimmed["entry"][0]["resource"]
    assert "text" not in res
    assert res["meta"] == {"versionId": "2"}
