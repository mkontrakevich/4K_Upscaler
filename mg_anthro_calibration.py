"""Experimental population geometry calibration; no real data or trained weights bundled.
Input: 66 true CT-derived distances for each independent subject, not approximations.
Coordinates: x image-left to right, y down, z anterior, outer-eye span = 1.
Frontal features assume registered orthographic projections. Not an identity verifier.
"""
import numpy as np

LANDMARKS = ("se","exL","exR","prn","acL","acR","sn","ls","li","sto","chL","chR")
I = {name:i for i,name in enumerate(LANDMARKS)}
PAIRS = tuple((a,b) for i,a in enumerate(LANDMARKS) for b in LANDMARKS[i+1:])

def distance_matrix(pairs):
    """Explicit named pairs; never infer workbook column order."""
    if set(pairs) != set(PAIRS):
        raise ValueError("all 66 canonical pairs required")
    d = np.zeros((12,12))
    for (a,b),value in pairs.items():
        v = float(value)
        if not np.isfinite(v) or v <= 0:
            raise ValueError("finite positive distances required")
        d[I[a],I[b]] = d[I[b],I[a]] = v
    return d

def reconstruct_landmarks(d, max_relative_rmse=.025):
    """Classical MDS with an explicit distance fit gate and anatomical axes.
    A full distance matrix determines shape up to rigid motion and reflection.
    This yields sparse landmarks only, not a dense facial surface.
    """
    d = np.asarray(d,dtype=float)
    if (d.shape != (12,12) or not np.isfinite(d).all()
        or not np.allclose(d,d.T) or not np.allclose(np.diag(d),0)
        or np.any(d[np.triu_indices(12,1)] <= 0)):
        raise ValueError("invalid distance matrix")
    if not 0 < max_relative_rmse <= .1:
        raise ValueError("invalid residual gate")
    j = np.eye(12)-np.ones((12,12))/12
    eig, vec = np.linalg.eigh(-.5*j@(d*d)@j)
    if eig[-3] <= eig[-1]*1e-8:
        raise ValueError("degenerate 3D geometry")
    xyz = vec[:,-3:]*np.sqrt(eig[-3:])
    fit = np.linalg.norm(xyz[:,None]-xyz[None,:],axis=-1)
    span = d[I["exL"],I["exR"]]
    rmse = float(np.sqrt(np.mean((fit-d)**2))/span)
    if rmse > max_relative_rmse:
        raise ValueError("distance residual exceeds gate")
    # Canonical frame uses outer-eye axis and sellion -> stomion.
    origin = (xyz[I["exL"]]+xyz[I["exR"]])/2
    x = xyz[I["exR"]]-xyz[I["exL"]]
    x /= np.linalg.norm(x)
    y = xyz[I["sto"]]-xyz[I["se"]]
    y -= x*np.dot(x,y)
    if np.linalg.norm(y) < span*.05:
        raise ValueError("degenerate vertical axis")
    y /= np.linalg.norm(y)
    z = np.cross(x,y)
    q = (xyz-origin)@np.column_stack((x,y,z))/span
    # Resolve global reflection with anterior nasal tip relative to sellion.
    delta = q[I["prn"],2]-q[I["se"],2]
    if abs(delta) < .02:
        raise ValueError("anterior direction ambiguous")
    if delta < 0:
        q[:,2] *= -1
    return q,rmse

def frontal_features(xy):
    """Canonical 12x2 frontal input in same axis convention as above."""
    p = np.asarray(xy,dtype=float)
    if p.shape != (12,2) or not np.isfinite(p).all():
        raise ValueError("finite frontal coordinates required")
    origin = (p[I["exL"]]+p[I["exR"]])/2
    x = p[I["exR"]]-p[I["exL"]]
    span = np.linalg.norm(x)
    if span <= 1e-9:
        raise ValueError("degenerate eye span")
    x /= span
    y = np.array([-x[1],x[0]])
    if np.dot(p[I["sto"]]-p[I["se"]],y) <= .05*span:
        raise ValueError("frontal ordering or registration invalid")
    return ((p-origin)@np.column_stack((x,y))/span).ravel()

def evaluate_population(subjects, seed=42, ridge=.1):
    """Research benchmark only, with distinct subject IDs and fixed 60/20/20 split.
    Fit on train; calibrate per-landmark absolute-error bounds on calibration;
    evaluate once on held-out subjects against mean-depth baseline.
    Return aggregate metrics only; no individual geometry or model export.
    """
    if len(subjects) < 60 or not np.isfinite(ridge) or ridge <= 0:
        raise ValueError("at least 60 independent subjects and positive ridge required")
    ids = [s[0] for s in subjects]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate subject IDs")
    # Sort IDs to make split independent of source row ordering.
    ordered = sorted(subjects,key=lambda s:s[0])
    q = np.stack([reconstruct_landmarks(s[1])[0] for s in ordered])
    X = np.stack([frontal_features(p[:,:2]) for p in q])
    Y = q[:,:,2]
    n = len(q)
    order = np.random.default_rng(seed).permutation(n)
    train,cal,test = np.split(order,[int(.6*n),int(.8*n)])
    mean = X[train].mean(axis=0)
    scale = np.maximum(X[train].std(axis=0),.01)
    Z = (X-mean)/scale
    A = Z[train]
    baseline = Y[train].mean(axis=0)
    coef = np.linalg.solve(A.T@A+ridge*np.eye(A.shape[1]),A.T@(Y[train]-baseline))
    pred = baseline+Z@coef
    # Finite-sample split conformal per-coordinate marginal error bounds.
    # This is not a simultaneous face-level bound or a guarantee on real photos.
    scores = np.abs(pred[cal]-Y[cal])
    k = int(np.ceil((len(cal)+1)*.9))
    if k > len(cal):
        raise ValueError("calibration sample too small")
    bound = np.sort(scores,axis=0)[k-1]
    err = pred[test]-Y[test]
    base_err = baseline-Y[test]
    return {"train_n":len(train),"calibration_n":len(cal),"test_n":len(test),
            "rmse":float(np.sqrt(np.mean(err**2))),
            "baseline_rmse":float(np.sqrt(np.mean(base_err**2))),
            "landmark_mae":dict(zip(LANDMARKS,np.mean(np.abs(err),axis=0).tolist())),
            "marginal_90pct_bound":dict(zip(LANDMARKS,bound.tolist())),
            "heldout_coordinate_coverage":float(np.mean(np.abs(err)<=bound)),
            "units":"outer_eye_span","domain":"orthographic_CT_landmarks",
            "identity_verified":False}
