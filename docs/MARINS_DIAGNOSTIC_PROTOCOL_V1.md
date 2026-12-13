# MARINS Diagnostic Protocol V1 — TECH MASTER × MG4K

2026-12-13. Goal: preserve technical measurements and the exact failure state independently of technical approval.

## Contract
- One immutable, source-bound diagnostic candidate per processing task/revision, captured before server QA. SHA-256 integrity and separate private R2 namespace. Never an approval artifact.
- Preserve processor measurements (geometry, optics, photometry, transformations, lineage, verification flags) with sensitive field filtering.
- Report task/revision, parent ID, source hash, last processing stage and progress, terminal status, failure group and detailed failed revision criteria.
- For earlier failures where no measurements exist, report the available state without inventing evidence.
- Owner-authorized read-only diagnostics endpoint and JSON export. No paid processing or generation on download.
- Acceptance and export of TIFF remain governed by verified technical QA and human approval.
- Version the protocol separately from the image processor. Maintain backward compatibility for historic records and deploy with rollback.

## Scope of current implementation
TECH MASTER only. Detailed subcriteria implemented for the revision proof; other failures retain grouped codes and archived measurements. Earlier missing measurements cannot be retroactively recovered from a rejected JPEG. This document proposes a reusable standard for other MARINS SYSTEM projects; it does not claim their migration is completed.

## Acceptance
Regression tests: rejected candidate preserved, unrelated lineage rejected, credentials removed, unauthorized access denied, tampered evidence rejected, no technical approval from diagnostic record, download control available. Verify CI, production deployment and real failed-job export separately.
