# Clinical Safety, PHI Boundary & Elastic Integration Policy

1. **PHI Confinement & Span Offsets**: Preserve character offsets on source clinical text prior to de-identification; never leak raw patient identifiers outside confined local storage.
2. **Clause-Bounded Modifier Fidelity**: Distinguish active patient findings from negated (`否认`/`无`/`denies`), uncertain (`待排`/`rule out`), historical (`既往`), and family-history (`家族史`) mentions before structuring problems or ICD-10 codes.
3. **Draft-Only Clinical Boundary**: All diagnostic, documentation, and order outputs remain **physician-reviewed pended drafts**; never execute autonomous order signing or external EHR commits.
4. **Elastic Source Openness**: Run cleanly over plain pasted notes, local CSV/JSON labs, or optional FHIR/OCR adapters without blocking when hospital endpoints are offline.
