# MG ANTHRO ENGINE — 2026-12-17
Goal: reconstruct a source-grounded visible 2.5D face surface from a frontal photograph, optionally refine it with a real profile, and eventually generate a controlled 3D reference sequence. Part of MG Identity Engine, not an independent production service.

## Implemented
- Dedicated experimental branch from feature/mg-identity-engine; no main changes or release requested.
- mg_anthro_engine.py: 12 named frontal surface anchors, relative face-width units, independently authored depth priors, bounded visible mask, inverse-distance depth interpolation, heuristic uncertainty map, optional registered midline profile constraints, XYZ output.
- Independent-profile scoring refuses to score an anchor already fitted using that profile.
- No external pretrained weights or third-party anthropometric dataset; NumPy is a dependency.
- Engine commit 6484d37d6c9c24043f5529b21741f9a6af284284; six synthetic test cases e56b2be2fc8dec6a7f4ccefc8745ec77433b02c2; isolated non-deploying CI 9fdf650c2b075f940995ed7daf6c45ea031901ce.

## Limitations
Inputs are explicit pixel landmarks and a boolean visible mask, not a raw photo. Profile constraints require prior camera/scale/datum registration. Depth values are heuristic hypotheses, not derived from published anthropometric data. Uncertainty is not calibrated. No skull reconstruction, photometric estimation, facial identity verification, texture projection, 3D animation or automatic detector. A frontal photo cannot uniquely determine depth. Synthetic tests validate numerical behavior only, not the appearance of actual people.

## Release gates
1. Establish lawful reusable craniofacial surface measurements and data rights; use measured conditional morphology with uncertainty instead of engineering priors. Do not infer ethnicity or hidden skeletal anatomy as fact.
2. Implement frontal landmark and mask extraction and quality gates; registered profile extraction with camera calibration, perspective handling and a common relative coordinate datum.
3. Fit geometry with robust reprojection loss, source constraints and optional photometric consistency; preserve asymmetry; confidence map distinguishes visible from inferred surfaces.
4. Evaluate blinded held-out profile landmarks and independent consenting multi-view/3D reference captures; report normalized error, uncertainty coverage, failure rates, and improvement over baseline. No training on holdout.
5. Produce textured surface and target renders; add identity-contract integration and review; no automatically accepted face reconstruction.
6. Only after validated real-image results, consider UI and production integration; keep existing strict portrait lock intact.

Privacy: process reference data only for its intended task; no persistent biometric identity registry; require informed consent and retention/deletion controls for permanent character assets.

Project readiness: initial numerical prototype, approximately 25% of first-stage 2.5D research MVP (not overall product or reconstruction accuracy). CI run 50065830799 completed successfully: Python compilation and six synthetic tests passed (workflow commit 9fdf650c2b075f940995ed7daf6c45ea031901ce).
