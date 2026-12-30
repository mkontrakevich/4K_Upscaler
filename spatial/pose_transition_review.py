"""Separate pre-existing inferred depth risk from new camera-induced losses.

Source-grid diagnostic only: a risk flag disappearing is NOT clearance.
Each comparison independently validates both multiscale pairs and binds the
same source, mask, job, revision, ordered scene identities and grid sizes.
"""
from __future__ import annotations
import json
import numpy as np
from spatial.pose_multiscale_review import compare, sha, require

def transition(identity_receipts,identity_fates,pose_receipts,pose_fates,
               protection,uncertainty,master,*,legacy_grids=None):
    base,br=compare(identity_receipts,identity_fates,protection,uncertainty,master,legacy_grids=legacy_grids)
    moved,mr=compare(pose_receipts,pose_fates,protection,uncertainty,master,legacy_grids=legacy_grids)
    require(all(br[k]==mr[k] for k in ('jobId','revision','masterSha','width','height','sourceProtectionSha','sourceUncertaintySha')),
            'TRANSITION_LINEAGE_HOLD')
    require(br['sceneSha']==mr['sceneSha'] and br['gridSizes']==mr['gridSizes'],
            'TRANSITION_SCENE_GRID_HOLD')
    for b,p in zip(map(json.loads,identity_receipts),map(json.loads,pose_receipts)):
        q=b['requestedPose']
        require(all(q[k]==0 for k in ('yaw','pitch','roll')) and q['focalScale']==1
                and all(v==0 for k in ('translation','shift') for v in q[k]),
                'TRANSITION_IDENTITY_HOLD')
        if legacy_grids is None:
            require(b['nativeSourceIntrinsics']==p['nativeSourceIntrinsics']
                    and b['nativeSourceIntrinsics']==b['nativeTargetIntrinsics'],
                    'TRANSITION_INTRINSICS_HOLD')
    arr=lambda x:np.frombuffer(x,np.uint8)==255
    a,b=arr(base['riskEither']),arr(moved['riskEither'])
    loss=arr(moved['lostEither']);u=arr(uncertainty);m=arr(protection)
    require(not arr(base['lostEither']).any(),'TRANSITION_IDENTITY_LOSS_HOLD')
    # Four disjoint risk transitions cover every sample. Loss partition is
    # separate; source uncertainty and all prior risks are never cleared.
    flags=dict(persistentRisk=a&b,newPoseRisk=~a&b,
               disappearedRiskUnverified=a&~b,cleanBothUnverified=~a&~b,
               lostPreviouslyRisky=loss&a,lostPreviouslyUnflagged=loss&~a,
               lostEither=loss,conservativeRisk=a|b|u)
    require(np.array_equal(flags['lostPreviouslyRisky']|flags['lostPreviouslyUnflagged'],loss),
            'TRANSITION_LOSS_ACCOUNTING_HOLD')
    counts={name:{**{k:int(np.count_nonzero(v&s)) for k,v in flags.items()},
                 'total':int(s.sum())}
            for name,s in [('all',np.ones_like(m)),('protected',m),('uncertain',u)]}
    for c in counts.values():
        require(sum(c[k] for k in ('persistentRisk','newPoseRisk','disappearedRiskUnverified','cleanBothUnverified'))==c['total'],
                'TRANSITION_RISK_ACCOUNTING_HOLD')
    buffers={k:(v.astype(np.uint8)*255).tobytes() for k,v in flags.items()}
    return buffers,dict(schema='mg4k-native-pose-transition-v1',status='REVIEW_ONLY_UNVERIFIED',
        handoffEligible=False,geometryVerified=False,metricScaleVerified=False,opticsVerified=False,
        masterSha=br['masterSha'],jobId=br['jobId'],revision=br['revision'],width=br['width'],height=br['height'],
        sourceProtectionSha=br['sourceProtectionSha'],sourceUncertaintySha=br['sourceUncertaintySha'],
        gridSizes=br['gridSizes'],gridEvidence=br['gridEvidence'],intrinsicsEvidence=br['intrinsicsEvidence'],
        sceneSha=br['sceneSha'],identityReceiptSha=br['inputReceiptSha'],poseReceiptSha=mr['inputReceiptSha'],
        unverifiedPixels=br['unverifiedPixels'],bufferSha={k:sha(v) for k,v in buffers.items()},counts=counts)
