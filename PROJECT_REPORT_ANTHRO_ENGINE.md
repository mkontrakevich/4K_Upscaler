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

## Update — scientific calibration infrastructure v0.2
- Verified CC BY 4.0 dataset landing pages and article 10.1016/j.dib.2022.108334. Source registry, attribution, 12-landmark definitions, known-vs-approximation distinction, geometry and validation protocol: ANTHRO_KNOWLEDGE_BASE.md (b2add1726c24c9b903e5581f31eb5adf3cf7d06a).
- New distance-geometry and population benchmark module mg_anthro_calibration.py (937c57dcec5d43b5fb00dba4fe6aebd5bc984ff0): classical MDS, residual and degeneracy checks, canonical axes, frontal feature extraction, subject-separated ridge benchmark vs mean baseline, marginal calibration error bounds, aggregate metrics only.
- Five synthetic calibration tests (cc317852ea19cecd251cb190375a382aa13e591c); expanded CI (a9aaca83095bf77672d590cece7670f6febed162), run 50067698792 completed successfully: compilation and all 11 synthetic tests passed.
- Blocker: raw source workbooks not yet retrieved or parsed. No real-data benchmark or fitted coefficients. Existing height field still uses explicitly marked engineering priors. Dataset B supports sparse midface geometry, not full skull or chin; scale and landmark mapping required before integration. Actual photo perspective and independent validation remain essential.
- Readiness estimate: 30% of first-stage 2.5D research MVP, not accuracy. Main and production unchanged.

## Update — source acquisition v0.3
- Reverified dataset B (DOI 10.17632/cnc2j4h26b.1) and article 10.1016/j.dib.2022.108334. No real-data calibration yet.
- Added tools/anthro_source_audit.py (4ae6d367ffbb497f025ad3e7870fc4b007c4c9f4) and isolated read-only workflow .github/workflows/anthro-source-audit.yml (87e714711fa80f1cb643e6540be8abed6020b54b). Bounded downloads, HTTPS/host checks, temporary in-memory workbook inspection, SHA-256, dimensions only; no individual geometry in logs or repo.
- First audit run 50068572882 failed: both metadata endpoints returned unsupported shape or another ValueError. Added explicit root-folder query and documented public API endpoint with diagnostic keys and reason (92eec3dab705d218e3e8f37b7dcb7f5a4fb246b0). Second run 50068704093 not yet concluded at report writing.
- Publisher API documentation: https://data.mendeley.com/api/docs/ (public dataset file endpoints list OAuth2; no attempt to bypass authentication).
- Preserve current 30% MVP estimate until source data and real benchmark are verified. No production changes.

## Source acquisition — verified milestone
- Run 50068704093 obtained one file metadata record from publisher root-folder endpoint, but rejected an unexpected redirect. Added bounded HTTPS regional S3 support, publisher SHA-256 verification (7367b683755c592c621fe2faccc0730bffdc3d59).
- Run 50068935033 succeeded: original XLSX 418956 bytes, SHA-256 69601c1b93a60a84ea8c2dc0a84e50cab12f376c8a371dc9c4d77cb38d2b9c6f, matches publisher checksum.
- Run 50069079934 confirmed 17 worksheets (1 documentation + 8 CT known + 8 ReFace approximations), 66 exact row labels matching PAIRS, 388 expected known subject columns, consistent label hash. No individual data retained in repo or logs.
- Added real-data benchmark tools/anthro_benchmark.py (4307d93f538cd36fcdcae623cb3b6f3f9d30ddfa) and workflow (44c0612359b95f6b201dae4df9a757e0b5ba2b6c); validates pinned hash, workbook labels and count, excludes approximations, validates complete per-subject distances, checks repeated IDs, runs fixed split and aggregate-only metrics. Run 50069292066 queued at update. Actual scientific result not yet confirmed.
- Readiness: 35% first-stage research MVP; acquisition blocker resolved, calibration and real-photo transfer validation still open. Production unchanged.

## Real-data benchmark — verified v0.3
- Run 50069292066, job 154360239720: success. Source: pinned publisher XLSX above; all 388 CT-derived subjects accepted, zero rejected, zero repeated cross-sheet headers. ReFace excluded. Fixed split 232 train / 78 calibration / 78 test.
- Mean-depth baseline RMSE 0.04121851168063822 vs ridge prediction RMSE 0.03428883104412473 (units of canonical outer-eye span), relative reduction 16.8120593%. Empirical marginal coordinate coverage 90.7051282% for nominal 90% interval.
- Nose tip MAE 0.03507152930643436 eye spans; subnasale 0.03438943914130637; upper lip 0.02872162272502204; lower lip 0.028322002903252878; mouth corners 0.03122608158380956 and 0.03249412360957636. These are aggregate normalized errors, not identity accuracy or mm measurements.
- Important: input XY is orthographic projection of reconstructed CT landmark data, not a raw photo. Eye anchors are zero by construction; overall RMSE/coverage include these trivial coordinates. Next benchmark must report nontrivial points separately, robustness to perspective and measurement noise, independent real-image holdout. No fitted weights exported or integrated into Height Engine. No assertion of full facial geometry or identity verification.
- Research MVP readiness ~40% (engineering estimate). Existing Upscaler and main branch unchanged.

## Camera robustness experiment v0.4
- Implemented mg_anthro_camera.py (0aad1c15d773633155597cd53a0d59117a87b75d), synthetic projection and regression tests (45ff71cfcaa479b96801f19389e88116b703ed2f).
- Pinhole simulation at relative camera distances 15, 10 and 5 outer-eye spans, yaw 5/10 degrees, pitch 5 degrees, noise standard deviation 0.005/0.01 eye spans; seven predeclared scenarios. No real camera calibration yet.
- Compare clean ridge model vs camera-augmented training on same subject split; augmentation only on train; exclude two eye anchors fixed by canonicalization. Calibrate per-coordinate marginal intervals separately for each simulated scenario; scenario must be known, not a universal uncertainty guarantee.
- Benchmark entrypoint 021b3b9a35cbb70f84675b1a0262eac97fa0e28a (run 50077132984); isolated CI 1f703ca574efa1afb643a8a3137f0173ddf96e40 (run 50077163897). Both runs completed successfully; 15 synthetic tests passed; real-data camera benchmark completed (job 154387708693).
- Same previously evaluated test cohort reused for exploratory robustness comparison. Not an untouched confirmatory holdout. No fitted model release; independent external photo/scan cohort needed.
- Production and Height Engine unchanged. Readiness updated to ~45% of first-stage research MVP (engineering estimate, not identity accuracy).

### Verified camera results (10 nontrivial landmarks; RMSE in outer-eye spans)
| Scenario | Clean training | Augmented training |
|---|---:|---:|
| Orthographic | 0.03756153 | 0.03693878 |
| Far perspective | 0.03805366 | 0.03698584 |
| Close perspective | 0.03996161 | 0.03738178 |
| Yaw 5 deg | 0.03941515 | 0.03750802 |
| Yaw 10 + pitch 5 deg | 0.03992798 | 0.03753913 |
| Landmark noise | 0.03960348 | 0.03778579 |
| Combined | 0.04517825 | 0.03887472 |
Mean baseline RMSE 0.04515262. Augmented model improves clean training in all seven predefined scenarios. Combined scenario: 13.95% relative error reduction compared with clean model, 13.90% vs mean baseline. 232/78/78 split unchanged; scenario-conditioned empirical marginal coverage ranges 88.21–91.92%. These are exploratory simulations on CT-derived geometry, not photographs or an independent external cohort. Do not select thresholds on this reused test cohort. No trained coefficients saved, no dense geometry, no production deployment. Next: freeze experimental configuration, implement explicit calibrated-anchor interface and obtain independent consenting paired photos/3D or profile measurements; validate camera normalization and uncertainty before integrating calibrated depth into Height Engine.

## MG SURFACE ENGINE v0.5 — visible surface prototype
- mg_surface_engine.py (0f3e5355bc81d0861afae01d8a1c5bc9f5047575, d618c90806b5b201bb4536ea38b4f06017a65d62): triangulates only complete visible 2x2 pixel cells; source-pixel coordinates, exact vertex RGB, normalized UVs, area-weighted normals, per-vertex depth uncertainty. Bounds on image size; no triangles bridging missing pixels; no hidden anatomy generated. Rebuild validator detects modified geometry, RGB, UV, topology or normals relative to supplied field and registered image.
- Registered depth interface: requires explicit matching face-width scale, cheek-plane datum, crop origin and provenance; integer-pixel anchors; local interpolated depth corrections and conservative heuristic uncertainty; refuses inconsistent registration and invalidates earlier holdout evidence. It does NOT derive the transform from outer-eye-span coordinates or import trained coefficients automatically; marginal statistical bounds are not standard deviations.
- Four new synthetic tests in tests/test_mg_anthro_surface.py (782596c16fd9e8d827ecc3ba2f5b2df5a2e959df, 6bfb695912578c4969068bafce1b432ce0401e75); CI commit 5deb510967eecf6454bc12c6fe7039265d0215e3; run 50078826510 completed successfully: compilation and 19 synthetic tests passed.
- Input RGB registration is a caller precondition, not established from dimensions alone. RGB contains original illumination, not intrinsic albedo. Open 2.5D height surface, not a closed head model or validated 3D scan; no renderer, automatic landmark extraction, learned coefficient export, real-image test, or motion/animation.
- Research MVP readiness ~50% (engineering estimate, not identity accuracy). Next: add deterministic rendering of visible triangles and geometry/source-reference integrity tests; register CT and photo coordinate conventions explicitly; validate on independent paired real photos and calibrated depth references before enabling product use. No main/production changes.

## MG VIEW ENGINE v0.6 — visible-surface reference rendering
- Added mg_view_engine.py (1f9b63c92fb3ec6a76b270939fe9484db4511174): bounded CPU orthographic triangle rasterizer, rigid yaw/pitch/roll, front-face culling, z-buffer occlusion, barycentric RGB and heuristic uncertainty interpolation, transparent unsupported pixels, depth/triangle maps, bounded reference frame iterator with fixed mesh SHA-256 integrity checks. No generator or hidden-surface synthesis.
- Six new tests (a85f441ad7046f2b947fe9c7cf35fc5e2d07b616), CI 9bc4654676703515a39b2332565cfaba15540a49. First run 50099469089: 24/25 passed; exact frontal coverage failed because float32 source XY can shift triangle boundaries beyond raster tolerance. Fixed mesh coordinate precision to float64 (9e9ff446023f9cdd3c88e5ce14ff44855d38e02d), no relaxation of the test. Rerun 50099618903 completed successfully: all 25 tests passed, including original exact frontal coverage criterion.
- Rotated render is a projection of estimated open surface, not a reconstruction of actual unseen areas; RGB retains baked lighting. No perspective render, facial expression rig, real-photo validation, automatic camera/landmark registration, model coefficient integration, MP4 encoder or production release. The mesh fingerprint proves data immutability, not likeness.
- Readiness ~55% of first-stage research MVP (engineering estimate, not identity accuracy). Next: create synthetic rendered-frame acceptance artifact, then real-photo calibrated input and independent profile checks; only then evaluate animation and video reference effectiveness. Main and production unchanged.

## MG MOTION ENGINE v0.7 — independent local expression states
- mg_motion_engine.py (1fd22ca3eb2e0242f410f8aac544577060bfdd39): compact-support per-vertex displacement controls, explicit protected mask and master SHA-256, independent states, bounded coefficients/displacement, rejection of local foldover and excessive edge distortion, recomputed normals; topology, UV, source coordinates, color and uncertainty arrays preserved. These are engineering gates, not anatomical evidence. Authored controls required.
- Five synthetic tests (176fc66a4a72aad282f3e9d20fcc3c1796d04121), including neutral-state exactness, protected geometry, independent buffers, invalid controls and foldover rejection, return to source.
- Synthetic preview script (90816a93bc974455661c8053c1ed7fe9bdb14341): authored nonhuman-data color chart, 13 frames of camera rotation and mouth-corner lift, GIF, contact sheet and per-frame manifest. CI commit fea782311eb86a3c4ab8bb17af8665b5b71c73ef; run 50100513416 completed successfully, logs confirm 30/30 tests, 13 preview frames and exact return to source. Artifact 17137709717 (67964 bytes), https://github.com/mkontrakevich/4K_Upscaler/actions/runs/50100513416/artifacts/17137709717, expires 2026-12-24. Artifact generation verified; human visual inspection not performed in this session. Master SHA-256 6dd2c5ab3ab7b73f0378757b0676c75b60d7fe496988682f42d391fd9072bb82.
- No real photograph, no scientific calibration of muscle movement, no automatic expression inference, no mouth interior, teeth or blinking, no MP4 or generator integration. Fixed neutral geometry fingerprint is not evidence that posed appearances preserve human likeness. No production changes.
- Research MVP readiness ~60% (engineering estimate, not identity accuracy). Next gate: inspect synthetic rendered artifact, obtain independently acquired consenting frontal/profile inputs with landmark registration; verify model coefficients and dense shape accuracy; only then validate anatomical rig and video conditioning.

## 2026-12-18 — MG EXPRESSION ENGINE v0.8
- Added mg_expression_engine.py: six independent image-side controls inspired by publicly described action units AU1 (medial brow rise), AU2 (lateral brow rise), AU12 (mouth corner rise/outward movement); independently authored displacement fields. Scientific reference: systematic review, DOI 10.3389/fpsyg.2020.00920 (2020). No FACS manual, licensed pretrained weights or third-party code incorporated; gains, protection radii and support sizes are experimental engineering choices, not empirical muscle parameters.
- Twelve explicitly registered neutral frontal pixel landmarks; verify original source XY mapping, relative order, visible vertex membership and non-overlapping center identity. Fixed eye/nose/chin/lip-center neighborhoods; compact support ends before protected discs and other control centers. Reuse v0.7 deformation and distortion gates; each state is derived independently from neutral master, never accumulated.
- Local tests on Python with NumPy 2.3.5, Pillow 13.0.0: all 35 passed, including 64 binary coefficient combinations on one synthetic source, independent center displacement, fixed geometry, exact zero pose and rejected bad registration. This does not imply continuous-domain, population, or likeness validation.
- tools/anthro_expression_preview.py: eight synthetic chart render states with audit manifest; exact neutral return; visually inspected locally, including v0.7 sheet. Expressions subtle at 96px resolution and rotated/interpolated appearance shows some blur. Not a real face, realistic muscle simulation, or evidence of recognition. CI updated to generate both sheets.
- Research MVP readiness ~65% (engineering estimate, not identity accuracy). Main and production unchanged. Next mandatory gate: registered real photograph/independently acquired profile or scan with informed permission, explicit alignment and validation. No real-photo intake automation, empirical anatomical motion fit, calibrated depth coefficient integration, teeth/eyelid reconstruction or generator conditioning yet. Do not rely on synthetic output for production identity preservation.

- Verified GitHub Actions run 50254052151 on commit d34cfb89024b5efa63182920dddf38aa3cf7e0f2: success; both previews generated and uploaded. Artifact 17206784027 (83604 bytes), https://github.com/mkontrakevich/4K_Upscaler/actions/runs/50254052151/artifacts/17206784027, expires 2026-12-25. CI plus local test evidence; no production deployment.
