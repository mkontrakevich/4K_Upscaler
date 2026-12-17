# MG Identity Engine — 2026-12-17

Goal: preserve the appearance of each person while improving image quality.

## Verified milestone
- Prototype engine: b803a25c23b9c5cbb81f692967f6878db3498fe6.
- Server-side hard identity prompt and experimental multi-reference payload: 08105a082f7bbfc99ad3616e1316d23f04813585.
- Five synthetic tests: 1b59c792e5ea523c9753f06111e6406cc8f196a3.
- Isolated CI: 0085b0c5b5f5886b6e03e1765254a59cd58dff48.
- CI run 49997644222: success, including Python compilation and five synthetic tests.

## Release gates
1. Production face detector and coverage tests, including profile, small, occluded and group faces. Current frontal Haar detector is a prototype. Four face crops maximum is a provisional request limit, not a confirmed provider maximum.
2. Actual provider multi-reference contract test, without extra retries or unexpected billing.
3. Independent local structural QA and safe source recovery integration, with alignment verification and human review. Current pixel guard is standalone, not an identity-recognition score.
4. Integration with UI routing and existing TECH MASTER / text protection / R2 output persistence. Existing full-frame PORTRAIT LOCK remains fallback.
5. Real-image acceptance and successful production deployment. Do not enable experimental mode until gates are satisfied.

Status: feature branch only. No deployment of new engine. No persistent face database or recognition template. No demonstrated identity-preservation percentage.


## Update 2026-12-17 — selective recovery integration
- Original-source crop references: e0b11deab3fe0b1397b9b29c67babc6f5ab58fa5.
- Spatial face-proposal consistency and lossless PNG recovery proof: 1d958260228b5539f8b2e195b4a5b903c2a0e877.
- Container integration before review and exact reviewed-artifact persistence: 102eeb1bd0b380dd2d6088a6cf7072cad8aea5bc.
- Seven synthetic Python tests passed: workflow run 50016196799, commit 45c12a20bb94d3755f062bf2633b93a0537549b2.
- Explicit job opt-in, disabled by default, excludes editorial and hard text-lock jobs: 5bacfe1d1a1b88b016f130d1b6d5a82aaeb511ac and b75117f98f937380ed90885a27f60f70b158f7e9.
- Worker checks source/result digests, requires explicit approval, preserves proof in archive manifest: b67c2e7e3450a473b1212cea70eeb8458d5da992.
- Additional Worker contract tests and expanded isolated CI: ab2046e133332988744b2852b35368d2a5d2cf1f. Latest run not yet confirmed at time of writing.
- Face-proposal overlap is a layout check, not an independent identity similarity measurement. No detector completeness claim. A failed gate holds the trial; automatic fallback orchestration and production UI remain unimplemented.
- Full scene camera QA is a prerequisite; local face layout is not dense landmark registration. Real-image visual acceptance, profile/small/occluded face detector coverage, provider contract and full persistence/billing E2E remain release blockers.
- Production unchanged; previous full-frame portrait lock remains available. Do not merge or enable experimental mode before acceptance.
