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


## GEOMETRY EXPERIENCE V1 — implementation

Each new adaptive processor run creates a common post-optics comparison
preview (maximum edge 1800 px) and a real preview of each transformed
raster **returned to the adaptive orchestrator**, even when a later
primary-track gate rejects it. A no-transform attempt is recorded with
its reason and no fabricated picture. Internal solver trials that never
leave the solver are not individually imaged by this revision.

The immutable per-job experience record is indexed by original SHA-256 in
private R2. It carries file-content engine fingerprint, detector settings,
optical proof, coordinate basis, matrix, measured track membership, residuals,
preview checksums, and reconstructed validity-mask checksum. A checkpoint
after adaptive geometry can be recovered when subsequent processing fails.
Terminal failures and archive errors are recorded separately. Artifact
failure is explicit and is not an approval or a reason to synthesize an image.
Rejected previews are review-size JPEGs, not additional full TIFF masters.

The owner-only experience UI compares a candidate against its own post-optics
reference under the same display curve. User assessment is an append-only,
SHA-bound observation and does not approve the master. Historical final
decisions retain their existing immutable gate. Older jobs are not retroactively
represented as having a candidate archive.

History is source-bound and authorized by existing owner session or inherited
job access. The latest approved compatible retry profile can be prioritized
after the standard analysis if the optical proof hash, dimensions and
coordinate basis match. No prior matrix is applied; all current geometry
gates remain. The bounded history scan reads up to 300 same-source entries,
with 12 previous runs and up to 30 current feedback events in the UI.
No model fine-tuning or automatic generalization from unverified assessments.

GEO-001 real-image CI uses the protected RAW and historical V10 preview only
in a trusted same-repository runner. It verifies source/output and candidate
checksums, compares features against the historical reference, and writes
the report and review JPEGs to a versioned private R2 namespace. No private
images or reports are uploaded as artifacts of the public GitHub repository.
Feature comparison is observational because optical calibration and crop
differ; the visual acceptance gate is not bypassed.
