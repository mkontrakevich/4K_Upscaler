# MG ANTHRO KNOWLEDGE BASE — v0.2
Verified 2026-12-17. Attribution: dataset authors as listed below. No raw subject records copied into repository.

## Sources
- Simmons-Ehrhardt TL, Parks CL, Monson KL (2022), Data in Brief 43:108334, https://doi.org/10.1016/j.dib.2022.108334. CC BY 4.0 article. Methods and Tables 1–3 define measurements; no facial images are provided.
- Monson K, Simmons-Ehrhardt T (2022), Facial Interlandmark distances on CT soft tissue models of 388 living persons, v1, https://doi.org/10.17632/cnc2j4h26b.1, CC BY 4.0 (publisher dataset page verified). Dataset B: 66 pairwise 3D distances among 12 surface landmarks. Individual columns in worksheets; _k denotes CT-derived known geometry, _r denotes ReFace approximations. Use only _k; never train on ReFace reconstructions. Workbook not yet inspected.
- Monson K, Simmons-Ehrhardt T (2022), Cranial interlandmark distances from CT bone models of 330 living persons, v1, https://doi.org/10.17632/byr94xy7mv.1, CC BY 4.0 (dataset page verified). Counts differ across dataset title, description and article (330/303/287); reconcile actual rows and inclusion criteria before use. Not a direct facial-depth target.
- Monson K, Parks C (2022), Tissue depths on CT facial models and on ReFace approximations, v1, https://doi.org/10.17632/pss59h29nb.1, CC BY 4.0 (dataset page verified). 25 positions, 14 midline and 11 bilateral, CT and approximation values. Bone-to-skin tissue depth is not camera-axis surface depth. Do not equate.
- Farkas LG (1994), Anthropometry of the Head and Face, 2nd ed. Landmark definitions referenced by the above article. No licensed book contents copied.
- License: https://creativecommons.org/licenses/by/4.0/. Attribution and indication of changes required. Privacy and data protection remain separate from copyright licensing.

## Landmark contract (dataset B)
se sellion; exL/exR exocanthion; prn pronasale; acL/acR alar curvature; sn subnasale; ls labiale superior; li labiale inferior; sto stomion; chL/chR cheilion. 66 unordered pairs. Do not identify arbitrary prototype cheek or chin points with these landmarks. No jaw or skull outline can be recovered from these 12 alone.

## Math
Classical MDS: B = -0.5 J D^2 J; reconstruct three positive eigencomponents, assess distance residual, reject degenerate geometries. Canonical eye axis, sellion-to-stomion vertical axis; resolve reflection using nasal tip. Normalize by outer eye span. Derive frontal x/y predictors and z targets in this frame. Synthetic orthographic projection is not a real camera measurement; validate transfer using independent consenting captures with camera calibration.

## Calibration gate
- Obtain publisher original files; record exact version, sha256, workbook/sheet/header mapping, unit definitions, known-vs-approximation provenance, missingness and duplicates; do not silently guess cell layout or join subjects across sources.
- Work only with necessary geometry; exclude sex, ancestry, identifiers from predictors. No cross-person identification, demographic inference or persistent individual templates.
- Train/calibration/test by distinct subject, fixed seed; compare with mean baseline, report normalized RMSE, per-landmark MAE and uncertainty coverage; never tune on test.
- Current module returns aggregate metrics only. 90% interval is marginal per coordinate, not whole-face confidence. Synthetic tests do not establish clinical or production validity.
- Validate canonicalization and projection transfer with independent real photos. Before integrating with height field, align landmark definitions, scale (outer-eye span vs cheek width), coordinate datum, uncertainty model. Keep heuristic priors marked uncalibrated until real benchmark demonstrates benefit.
- Raw workbooks have not been obtained/parsed this session: dataset landing pages accessible, public API file-list request inaccessible. No scientific coefficients claimed fitted. No paid licenses or API calls in the module; NumPy dependency remains.
