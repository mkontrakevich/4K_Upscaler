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
