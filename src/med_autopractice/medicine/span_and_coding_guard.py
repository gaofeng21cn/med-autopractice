"""Deterministic clinical modifier (ConText), character-span grounding, ICD-10 syntax,
and FHIR Bundle projection guard for Med Auto Practice (MAP).
"""
from __future__ import annotations

import re
from typing import Any

# Deterministic bilingual clinical ConText triggers
NEGATION_PATTERNS = re.compile(
    r"(?:否认|未见|未闻及|无明显|排除|除外|阴性|no\s+evidence\s+of|denies|without|ruled\s+out)",
    re.IGNORECASE,
)
UNCERTAINTY_PATTERNS = re.compile(
    r"(?:待排|疑似|考虑.{0,8}可能|不除外|性质待定|suspected|rule\s+out|possible|probable)",
    re.IGNORECASE,
)
FAMILY_HISTORY_PATTERNS = re.compile(
    r"(?:父亲|母亲|父母|家族史|兄|弟|姐|妹|子女|family\s+history\s+of)",
    re.IGNORECASE,
)
HISTORICAL_RESOLVED_PATTERNS = re.compile(
    r"(?:既往.{0,12}已愈|术后\d+年无复发|已停药|history\s+of.{0,15}resolved)",
    re.IGNORECASE,
)

# Standard WHO ICD-10 / China clinical ICD-10 code format (e.g., I10, E11.9, J44.100, C34.100x001)
ICD10_CODE_RE = re.compile(r"^[A-TV-Z][0-9][0-9A-Z](?:\.[0-9A-Za-z]{1,7})?$")



SENTENCE_BOUNDARY_RE = re.compile(r"[。；\n!?！？]")


def _local_clause_window(raw_note: str, span_start: int, span_end: int, window_chars: int) -> str:
    left_bound = max(0, span_start - window_chars)
    prefix = raw_note[left_bound:span_start]
    # Clip at the last sentence terminator before span_start so prior sentences never bleed in
    parts = SENTENCE_BOUNDARY_RE.split(prefix)
    clean_prefix = parts[-1] if parts else prefix

    right_bound = min(len(raw_note), span_end + 10)
    suffix = raw_note[span_end:right_bound]
    clean_suffix = SENTENCE_BOUNDARY_RE.split(suffix)[0] if suffix else ""
    return clean_prefix + raw_note[span_start:span_end] + clean_suffix


def classify_clinical_modifiers(context_window: str) -> list[str]:
    """Detect negation, uncertainty, family_history, or historical_resolved modifiers."""
    mods: list[str] = []
    if NEGATION_PATTERNS.search(context_window):
        mods.append("negated")
    if UNCERTAINTY_PATTERNS.search(context_window):
        mods.append("uncertain")
    if FAMILY_HISTORY_PATTERNS.search(context_window):
        mods.append("family_history")
    if HISTORICAL_RESOLVED_PATTERNS.search(context_window):
        mods.append("historical_resolved")
    return mods


def verify_extracted_diagnosis_spans(
    raw_note: str,
    extracted_items: list[dict[str, Any]],
    *,
    window_chars: int = 18,
) -> dict[str, Any]:
    """Verify exact character-offset grounding and catch modifier conflicts on active diagnoses."""
    issues: list[dict[str, Any]] = []
    verified_count = 0

    for idx, item in enumerate(extracted_items):
        span_text = str(item.get("source_quote") or item.get("span_text") or "")
        start = item.get("start_char")
        end = item.get("end_char")
        asserted_status = str(item.get("assertion_status") or "active").lower()
        icd_code = str(item.get("icd10_code") or "").strip()

        if icd_code and not ICD10_CODE_RE.match(icd_code):
            issues.append(
                {
                    "index": idx,
                    "code": "invalid_icd10_format",
                    "detail": f"Code '{icd_code}' fails deterministic ICD-10 syntax check",
                }
            )

        if isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(raw_note):
            actual = raw_note[start:end]
            if span_text and actual != span_text:
                issues.append(
                    {
                        "index": idx,
                        "code": "span_offset_mismatch",
                        "detail": f"raw_note[{start}:{end}]='{actual}' != span_text='{span_text}'",
                    }
                )
                continue
            context_slice = _local_clause_window(raw_note, start, end, window_chars)
            verified_count += 1
        elif span_text and span_text in raw_note:
            pos = raw_note.index(span_text)
            context_slice = _local_clause_window(raw_note, pos, pos + len(span_text), window_chars)
            verified_count += 1
        else:
            issues.append(
                {
                    "index": idx,
                    "code": "ungrounded_clinical_span",
                    "detail": f"Extracted item '{item.get('label') or span_text}' has no verbatim span in raw note",
                }
            )
            continue

        detected_mods = classify_clinical_modifiers(context_slice)
        if asserted_status == "active" and any(m in detected_mods for m in ("negated", "family_history", "historical_resolved")):
            issues.append(
                {
                    "index": idx,
                    "code": "active_diagnosis_modifier_conflict",
                    "detected_modifiers": detected_mods,
                    "context": context_slice,
                    "detail": f"Item asserted as active despite context modifiers {detected_mods}",
                }
            )

    return {
        "ok": len(issues) == 0,
        "item_count": len(extracted_items),
        "verified_span_count": verified_count,
        "issues": issues,
    }


def trim_fhir_bundle_for_context(bundle: dict[str, Any], *, max_entries: int = 50) -> dict[str, Any]:
    """Strip bloated narrative HTML (`text.div`), `meta.security`, and excess entries from FHIR R4 Bundles."""
    entries = bundle.get("entry") or []
    trimmed_entries: list[dict[str, Any]] = []
    for entry in entries[:max_entries]:
        res = dict(entry.get("resource") or {})
        res.pop("text", None)
        if isinstance(res.get("meta"), dict):
            res["meta"] = {k: v for k, v in res["meta"].items() if k in {"versionId", "lastUpdated"}}
        trimmed_entries.append({"resource": res})
    return {
        "resourceType": bundle.get("resourceType", "Bundle"),
        "type": bundle.get("type", "searchset"),
        "total_original_entries": len(entries),
        "retained_entries": len(trimmed_entries),
        "truncated": len(entries) > max_entries,
        "entry": trimmed_entries,
    }
