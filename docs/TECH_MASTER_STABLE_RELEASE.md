# TECH MASTER × MG4K — Stable release contract

2026-12-13

Objective: stabilize the existing workflow before extending it to other projects.

## Single processing route
Original (immutable) → source preview → scene/optics/geometry analysis → bounded photometry and range statistics → TECH TIFF 16-bit → human Split review → Canvas Fill if required → human fill review → immutable final TIFF → MG4K handoff → explicit artistic processing → final review/export.

## Single current QA policy
MARINS_TECH_QA_V1 is used by the processor-output receiver before storing the technical TIFF and again by the API before approving or transferring it. Older unversioned masters keep the legacy compatibility gate. Unsupported explicit policy versions fail closed. R2 checksums and TIFF signatures remain separate storage integrity checks. Diagnostics are archived before validation and cannot authorize export.

## Release acceptance
- Existing CI including geometry, photometry, Canvas Fill and handoff fixtures.
- Current shared contract tested with valid and invalid records and legacy compatibility.
- Production browser synthetic fixture: empty state, upload, processing, Split, diagnostic export, approval, 16-bit TIFF download, handoff without paid generation, restoration and 390px workspace.
- Real architectural/interior/RAW photographs and paid end-to-end generation require separate visual acceptance. No claim that these have passed from synthetic tests alone.
- Publish only after CI passes; retain previous Cloudflare deployment for rollback. Never modify historic originals or approved TIFFs.

## Scope
This release applies to TECH MASTER × MG4K only. No other MARINS projects are changed.
