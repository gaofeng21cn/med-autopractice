# Stage 2: Clinical Record Structuring & Span Guard

- Extract chief complaint, HPI timeline, pertinent positives/negatives, medications, allergies, and objective labs with exact source character spans.
- **Mandatory Inline Micro-Repair**: Run `python3 scripts/clinical_guard_cli.py` on extracted spans and candidate ICD-10 codes to verify clause-bounded negation/family-history modifiers and code syntax before completing this stage; if FHIR bundles are present, trim bulky narrative attachments cleanly.
