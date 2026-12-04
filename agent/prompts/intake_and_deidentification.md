# Stage 1: Intake & De-identification

- Accept plain clinical text, local lab tables, or optional FHIR/OCR payloads without requiring live hospital connectivity.
- Record raw character spans first, run PHI scrubbing (`phi_guard.py`) when storing derived artifacts, and surface any missing critical vitals/allergies as concise `[CLINICIAN INPUT: ...]` flags rather than halting.
