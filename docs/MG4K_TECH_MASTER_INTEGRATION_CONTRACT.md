# MG 4K — TECH MASTER integration contract

Status: production integration contract  
Product flow: `SOURCE → TECH MASTER → MG4K → INSPECTION → FINAL`

## Product principle

MG 4K increases image quality while preserving the visual identity and factual content of SOURCE.

TECH MASTER and MG4K are one user workflow but remain two independent processing engines:

- **TECH MASTER** corrects measurable capture defects without generative reconstruction.
- **MG4K** performs source-faithful generative reconstruction only after the technical source is approved.

The engines must not be merged into one opaque operation.

## Stage 1 — SOURCE

The original upload remains immutable and SHA-256 traceable.

Historical RAW/V10 assets remain immutable evidence.

Current TECH MASTER intake supports two truthful source classes:

- CAMERA RAW: ARW / DNG / NEF / CR2 / CR3 / RAF / ORF / RW2, up to 90 MiB, SHA-256 verified before processing and developed through rawpy 0.28.0 / LibRaw into a genuine 16-bit RGB technical master;
- RASTER: JPEG / PNG / WebP up to 8 MiB. An 8-bit raster may be stored in a 16-bit TIFF container, but the system must never claim recovered sensor precision.

Large RAW uploads use a separate binary streaming path into R2 and are streamed from R2 to the isolated TECH container. They must not be buffered as a normal multipart image upload.

### Universal optical profile contract

Optical correction is selected from camera/lens metadata, not from the file extension.

The current intake recognizes camera RAW families including ARW, DNG, NEF/NRW, CR2/CR3, RAF, ORF, RW2, PEF, SRW, 3FR, IIQ and X3F. Rendered JPEG/PNG/WebP sources remain supported.

TECH MASTER uses the bundled Lensfun profile database when camera, lens and focal metadata resolve to one verified profile. Optical stages are independent:

- lens distortion;
- lateral chromatic aberration (TCA);
- vignetting.

For linear camera RAW, all three calibrated stages may run. For rendered nonlinear JPEG/PNG/WebP, profile-backed geometric distortion may run when EXIF is trustworthy, but TCA and vignetting remain HOLD because applying their linear-domain calibration after rendering would be technically unsafe.

A missing or ambiguous profile never triggers guessed coefficients. The corresponding stage is HOLD.

Profile vignetting is safety-bounded: the calibrated gain is reduced when necessary to stay within the configured amplification and highlight-clipping limits. This is recorded in QA evidence and still requires human visual review.

## Stage 2 — TECH MASTER

Required properties:

- no HDR;
- no virtual exposures;
- no generative image creation;
- geometry/perspective corrections only where supported by measured evidence;
- camera RAW development with camera white balance and no automatic brightness/HDR fusion;
- technical exposure / white balance / geometry tools already present in the TECH engine;
- 16-bit TIFF technical master;
- SOURCE ↔ TECH visual comparison;
- explicit human QA;
- APPROVE or REWORK decision.

Generative MG4K handoff remains blocked until human QA approval.

## Stage 3 — MG4K

The approved TECH MASTER is imported as the new MG4K SOURCE only through the server-verified Editorial/Tech Master lineage contract.

Import requirements include:

- stage = `MG4K_MASTER_IMPORTED`;
- master bit depth = 16;
- locked lineage = true;
- approved master SHA-256 is verified server-side;
- mandatory scene identity locks are applied;
- import itself does not start a paid generation.

MG4K then performs:

`AI SOURCE PROFILE → lock profile → source-faithful DONOR → SOURCE FIDELITY gates`.

## Stage 4 — INSPECTION

The existing V8.8.1 visual inspection system is mandatory and must not be removed during integration:

- SIDE;
- SPLIT;
- DIFF;
- BLINK;
- synchronized zoom/pan;
- absolute difference;
- edge difference;
- heatmap;
- defect overlay.

Automatic fidelity gates do not replace human visual QA.

## Stage 5 — FINAL

FINAL requires explicit human decision.

Actions remain:

- approve;
- reject;
- regenerate;
- save RESULT;
- open RESULT/archive.

A verified accepted DONOR may become FINAL without post-acceptance SOURCE blending.

## Integration rule for MARINS unified systems

A shell, navigation, branding layer or common project dashboard may change presentation, but it must not remove or bypass any of the following:

1. immutable SOURCE lineage;
2. TECH MASTER no-HDR technical processing;
3. TECH human QA;
4. server-verified TECH → MG4K handoff;
5. AI SOURCE PROFILE and SOURCE FIDELITY;
6. full visual INSPECTION;
7. explicit FINAL human decision.

The canonical MG4K visual-review reference remains the protected reference branch:
`reference/mg4k-upscaler-golden-r10.3`.


## Photometry — low-key architecture candidate (2026-12-13)

Technical processing completion is not a quality score. Report each operation
as APPLIED, HOLD or not performed, independently of workflow progress.

The V3 bounded global photometry candidate uses a source-bound architectural
semantic classification or, only when no semantic classification is available,
strong measured architectural evidence (confidence >= 0.90, >= 5 vertical
tracks, >= 8 horizontal lines). The latter is a hypothesis, not a confirmed
scene type and grants no geometry authority.

A low-key tonal distribution triggers a conservative global exposure search
(+0.15 to +0.50 EV) using recorded signal headroom, with full-pixel clipping
rejection. Preserve black and already clipped samples; preserve the mixed
lighting color, exclude geometry padding, and do not perform HDR fusion,
local tone mapping or reconstruction. Ambiguous scenes continue to HOLD.
Report tonal zone fractions, scene basis, attempted gain, actual gain, clipping
and explicit HOLD reason. No claim of calibrated color temperature or measured
noise: these need separate validation and a subsequent version.

The production release requires green CI and real-image visual acceptance.
Geometry and Canvas Fill contracts are unchanged.

## Session header standard

Every project session header links to the current production build,
canonical repository, current integration contract, diagnostic protocol
and latest verified deployment; progress is an acceptance estimate unless
backed by an explicit measured acceptance ledger.


## FRONTAL LOCK V2 — 2026-12-14

- Balance supporting horizontal levels in every AUTO_FRONT fit. The existing
  explicit upper/lower correction feedback and strict revision gate remain.
- Recheck the rendered candidate (excluding neutral padding) in upper, middle,
  lower regions independently. A pooled score is insufficient. Report the
  90th percentile of distinct-level angle errors; 0.70 degrees is the review
  threshold, not a physical reconstruction guarantee. Missing support is
  UNVERIFIED. Independent regional regression >0.15 degrees with an
  out-of-tolerance candidate rejects the extra automatic horizontal warp;
  retain the previously accepted spatial candidate where possible.
- Measure local pixel-space homography Jacobian singular-value ratios across
  the frame, separately inside and outside a known/inferred main plane if
  available. Review thresholds p90 1.25, peak 1.50 are heuristics, not calibrated
  physical-proportion proof. Never use an inferred line-grid rectangle as a
  known facade dimension. The physical proportion status remains UNVERIFIED
  until trusted camera calibration or independent metric references are added.
- Final review is observation-only. Warnings remain visible during human QA.
  Existing integrity, geometry safety, warning consent, Canvas Fill masking,
  no HDR and no unapproved MG4K handoff are unchanged.
- Preserve immutable source/parent/revision/master identity and the final
  frontal review with human decisions. This is a labelled observation archive,
  not automatic retraining, and not a cross-project search/index service.
- Actual facade and known-dimension visual acceptance remain required.


## Adaptive TECH MASTER — 2026-12-14

- Initial automatic geometry processing uses at most three candidate analyses:
  STANDARD, SHADOW_DETAIL and LONG_STRUCTURAL_LINES. Additional profiles use
  analysis-only luminance/contrast and detector parameters. All spatial
  candidates start from the same post-optics pixels; no cumulative warps,
  no generated detail, no HDR fusion.
- Retry on unsafe, inconclusive or partially corrected geometry where eligible.
  Protect declared non-architectural scenes. If frontal intent was not
  confirmed, additional candidates may not force frontal rectification.
  Existing solver safety/QA limits are not relaxed.
- Select the first candidate that passes existing solver checks and an
  additional cross-check against the primary set of at least six distributed
  independent vertical tracks. Require median residual <= 0.65 degrees and
  at least 30% improvement, with no material p90 deterioration. If a
  previous partial frontal result exists, do not replace it with a merely
  vertical-only or inferior result. If no candidate passes, preserve the
  previous safe result and explain why. An independent physical scene
  classification or guaranteed recovery is not inferred from these profiles.
- Publish a visible per-operation report: source integrity, RAW development,
  lens correction, chromatic aberration, vignette, scene, verticals,
  perspective, retry outcome, light, color, TIFF, Canvas Fill, visual review.
  Workflow progress is completion, not a quality grade. A geometrically
  unconfirmed but valid TIFF is a draft available for review/download, not a
  verified final master or a grant of MG4K handoff. Preserve all existing
  authorization, visual review and generation gates.
- Do not display a frontal rework control for ANGLE or UNKNOWN. On a
  supported perspective shot, reprocess without forcing frontal alignment.
- Control case DSC09818.ARW: historical measured 4.7187-degree tilt,
  UNKNOWN classification, unstable VP, lens correction applied; 0 EV
  additional photometric correction. A new real-image run and visual
  acceptance are required; synthetic tests cannot establish actual recovery.
