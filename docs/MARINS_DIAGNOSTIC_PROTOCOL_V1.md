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


## FRONTAL LOCK V2 extension — 2026-12-14

New processor measurement `final_frontal_review` includes policy, final-pixel
upper/middle/lower regional angular evidence (status, distinct levels,
segment count, p90), review scope, local projective deformation metrics
(whole frame / main plane / outside plane where available), heuristic
thresholds and warnings. Unavailable or failed measurements are explicitly
UNVERIFIED; they do not prove physical proportions or invalidate a good TIFF.
Historical records may omit this extension. Existing immutable
`technical/decision.json` records carry the optional
`frontal_review_context` alongside source SHA-256, master SHA-256, revision,
decision and structured feedback. No extra access rights, mutable approvals,
automatic training or paid processing are granted by the extension.


## Adaptive geometry and visible stage report

Optional processor field `adaptive_geometry_review` records policy,
max_attempts, actual attempt_count, selected_attempt, candidate profiles,
scene hypotheses, vertical track count, measured tilt, solver decisions
and residuals, primary-track cross-check and selection reasons. Every
retry starts from the same post-optics image. A selected initial
unchanged draft is not represented as a successful correction. The
owner-only status API exposes `processing_summary` with operation-specific
statuses and human-readable reasons; progress and quality are separate.
Records produced by older processors without retry history must not
claim retries were executed. Existing checksummed diagnostic archives
remain the forensic source; the visible report does not replace them.
