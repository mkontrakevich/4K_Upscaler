"""Camera robustness experiment on CT landmark geometry.
No biometric matching, no demographic features, no persisted subject records.
Distances are expressed in outer-eye spans. Projection parameters are simulated,
not estimates of any actual photograph. Test scenarios are fixed in advance.
"""
import numpy as np
from mg_anthro_calibration import I, LANDMARKS, frontal_features, reconstruct_landmarks

ACTIVE = np.array([i for i,n in enumerate(LANDMARKS) if n not in ("exL","exR")])
SCENARIOS = (
    ("orthographic", None, 0, 0, 0.),
    ("perspective_far", 15., 0, 0, 0.),
    ("perspective_close", 5., 0, 0, 0.),
    ("yaw_5", 10., 5, 0, 0.),
    ("yaw_10_pitch_5", 10., 10, 5, 0.),
    ("landmark_noise", 10., 0, 0, .005),
    ("combined", 5., 10, 5, .01),
)

def project(points, distance=None, yaw=0., pitch=0., noise=0., rng=None):
    """Pinhole projection; rotation about canonical eye midpoint."""
    p=np.asarray(points,dtype=float)
    if p.shape!=(12,3) or not np.isfinite(p).all():
        raise ValueError("invalid canonical landmarks")
    if not np.isfinite([yaw,pitch,noise]).all() or noise<0:
        raise ValueError("invalid camera parameters")
    a,b=np.deg2rad([yaw,pitch])
    ry=np.array([[np.cos(a),0,np.sin(a)],[0,1,0],[-np.sin(a),0,np.cos(a)]])
    rx=np.array([[1,0,0],[0,np.cos(b),-np.sin(b)],[0,np.sin(b),np.cos(b)]])
    q=p@(rx@ry).T
    if distance is None:
        xy=q[:,:2].copy()
    else:
        if not np.isfinite(distance) or distance<=0 or np.min(distance-q[:,2])<=0:
            raise ValueError("camera intersects surface")
        xy=q[:,:2]*distance/(distance-q[:,2,None])
    if noise:
        if rng is None: raise ValueError("explicit RNG required")
        xy+=rng.normal(0,noise,xy.shape)
    return xy

def features(q,scenario,seed):
    _,distance,yaw,pitch,noise=scenario
    rng=np.random.default_rng(seed)
    return np.stack([frontal_features(project(p,distance,yaw,pitch,noise,rng)) for p in q])

def fit_model(X,Y,ridge=.1):
    mean=X.mean(axis=0)
    scale=np.maximum(X.std(axis=0),.01)
    A=(X-mean)/scale
    base=Y.mean(axis=0)
    coef=np.linalg.solve(A.T@A+ridge*np.eye(A.shape[1]),A.T@(Y-base))
    return mean,scale,base,coef

def predict(model,X):
    mean,scale,base,coef=model
    return base+(X-mean)/scale@coef

def benchmark_camera(subjects,seed=42):
    if len(subjects)<60 or len({s[0] for s in subjects})!=len(subjects):
        raise ValueError("distinct subject sample required")
    q=np.stack([reconstruct_landmarks(s[1])[0] for s in sorted(subjects,key=lambda s:s[0])])
    n=len(q)
    train,cal,test=np.split(np.random.default_rng(seed).permutation(n),[int(.6*n),int(.8*n)])
    y=q[:,:,2][:,ACTIVE]
    clean=features(q,SCENARIOS[0],seed)
    clean_model=fit_model(clean[train],y[train])
    # Augment only training subjects. No test subject or test target in fitting.
    aug=[]
    for i,sc in enumerate(SCENARIOS):
        aug.append(features(q[train],sc,seed+100+i))
        if sc[2] or sc[3]:
            aug.append(features(q[train],(sc[0],sc[1],-sc[2],-sc[3],sc[4]),seed+200+i))
    robust=fit_model(np.concatenate(aug),np.tile(y[train],(len(aug),1)))
    baseline=y[train].mean(axis=0)
    base_rmse=float(np.sqrt(np.mean((baseline-y[test])**2)))
    results={}
    for i,sc in enumerate(SCENARIOS):
        xc=features(q[cal],sc,seed+1000+i)
        xt=features(q[test],sc,seed+2000+i)
        def score(model):
            error=predict(model,xt)-y[test]
            scores=np.abs(predict(model,xc)-y[cal])
            k=int(np.ceil((len(cal)+1)*.9))
            if k>len(cal): raise ValueError("calibration sample too small")
            bound=np.sort(scores,axis=0)[k-1]
            return {"rmse":float(np.sqrt(np.mean(error**2))),
                    "mae":float(np.mean(np.abs(error))),
                    "marginal_coverage":float(np.mean(np.abs(error)<=bound)),
                    "per_landmark_mae":dict(zip([LANDMARKS[j] for j in ACTIVE],np.mean(np.abs(error),axis=0).tolist()))}
        results[sc[0]]={"clean_model":score(clean_model),"augmented_model":score(robust)}
    return {"train_n":len(train),"calibration_n":len(cal),"test_n":len(test),
            "baseline_rmse":base_rmse,"evaluated_landmarks":10,
            "units":"outer_eye_span","domain":"simulated_camera_CT_landmarks",
            "scenarios":results,"identity_verified":False}
