"""Conservative source-bound local SIGN contour classification (review only).

No synthetic glyph, morphological fill, global threshold relaxation or
automatic acceptance. A manually traced envelope bounds the search; actual
RGB16 foreground and negative seeds determine connected evidence. All
unresolved envelope pixels are uncertainty, not confident background.
"""
from __future__ import annotations
import numpy as np
from PIL import Image,ImageDraw
from spatial.sign_witness_audit import sha,canonical_sha,require,is_sha,validate_masks

MAX_REGIONS=16
MAX_PIXELS=131072
MAX_DISTANCE=8500.0 # RGB16 euclidean, fixed for all patches
MIN_MARGIN=1800.0
def _polygon(points,w,h):
    require(isinstance(points,list) and 3<=len(points)<=128 and all(isinstance(p,list) and len(p)==2 and
      all(type(v) is int for v in p) and 0<=p[0]<w and 0<=p[1]<h for p in points),'CONTOUR_POLYGON_HOLD')
    return points
def _raster(polys,box):
    l,t,r,b=box;im=Image.new('1',(r-l,b-t));d=ImageDraw.Draw(im)
    for p in polys:d.polygon([(x-l,y-t) for x,y in p],fill=1)
    return np.asarray(im).copy()
def _wire_scope(paths,box,envelope):
    """Native pixel centers within a manually traced wire, clipped to this sign."""
    l,t,r,b=box
    require(isinstance(paths,list) and len(paths)<=8,'CONTOUR_WIRE_LIMIT')
    scope=np.zeros_like(envelope)
    for path in paths:
        require(isinstance(path,dict) and set(path)=={'points','radius'} and
            type(path['radius']) is int and 1<=path['radius']<=8,'CONTOUR_WIRE_RADIUS')
        points=path['points']
        require(isinstance(points,list) and 2<=len(points)<=32 and all(
            isinstance(p,list) and len(p)==2 and all(type(v) is int for v in p)
            and l<=p[0]<r and t<=p[1]<b for p in points),'CONTOUR_WIRE_BOUNDS')
        hit=np.zeros_like(scope)
        radius=path['radius']
        for (x,y),(xx,yy) in zip(points,points[1:]):
            dx,dy=xx-x,yy-y
            require(dx or dy,'CONTOUR_WIRE_SEGMENT')
            left,right=max(l,min(x,xx)-radius),min(r,max(x,xx)+radius+1)
            top,bottom=max(t,min(y,yy)-radius),min(b,max(y,yy)+radius+1)
            v,u=np.ogrid[top:bottom,left:right]
            a=np.clip(((u-x)*dx+(v-y)*dy)/(dx*dx+dy*dy),0,1)
            hit[top-t:bottom-t,left-l:right-l]|=np.hypot(u-x-a*dx,v-y-a*dy)<=radius
        require(np.any(hit&envelope),'CONTOUR_WIRE_MISS')
        scope|=hit&envelope
    return scope

def _seed_connected(classified,seeds):
    # Four-neighbour reachability only. Never bridge a masked wire diagonally.
    h,w=classified.shape
    selected=np.zeros_like(classified)
    stack=list(seeds)
    while stack:
        x,y=stack.pop()
        if 0<=x<w and 0<=y<h and classified[y,x] and not selected[y,x]:
            selected[y,x]=True
            stack.extend(((x-1,y),(x+1,y),(x,y-1),(x,y+1)))
    return selected

def _seed_rows(rgb,rows,box,minimum=3,maximum=64):
    l,t,r,b=box;seen=set();coords=[];colors=[]
    require(isinstance(rows,list) and minimum<=len(rows)<=maximum,'CONTOUR_SEED_COUNT_HOLD')
    for s in rows:
        require(isinstance(s,dict) and type(s.get('x')) is int and type(s.get('y')) is int,'CONTOUR_SEED_COORD_HOLD')
        x,y=s['x'],s['y'];v=s.get('rgb16')
        require(l<=x<r and t<=y<b and (x,y) not in seen and isinstance(v,list) and len(v)==3
          and all(type(z) is int and 0<=z<=65535 for z in v) and v==rgb[y,x].tolist(),'CONTOUR_SEED_SOURCE_HOLD')
        seen.add((x,y));coords.append((x-l,y-t));colors.append(v)
    return coords,np.asarray(colors,np.float32)
def _nearest(rgb,seeds):
    best=np.full(rgb.shape[:2],np.inf,np.float32)
    for col in seeds:
        best=np.minimum(best,np.sum((rgb-col)**2,axis=2))
    return np.sqrt(best)
def _tip_evidence(rgb,reg,box,envelope,unknown,pos,neg,dp,dn,classified):
    """Local source samples for soft star tips. They never start a component."""
    require(reg.get('kind')=='star','CONTOUR_TIP_KIND_HOLD')
    tips,colors=_seed_rows(rgb,reg['tipSamples'],box,minimum=1,maximum=10)
    require(not set(tips).intersection(pos+neg),'CONTOUR_TIP_DUPLICATE_HOLD')
    l,t,_,_=box
    h,w=envelope.shape
    for (x,y),color in zip(tips,colors):
        require(envelope[y,x] and not unknown[y,x] and dn[y,x]-dp[y,x]>=MIN_MARGIN,
                'CONTOUR_TIP_SCOPE_OR_CONTRAST_HOLD')
        # A local colour must satisfy the same distance threshold. Also retain
        # the original core-vs-background margin and every ambiguity exclusion.
        ys=slice(max(0,y-4),min(h,y+5))
        xs=slice(max(0,x-4),min(w,x+5))
        v,u=np.ogrid[ys,xs]
        tile=rgb[t+ys.start:t+ys.stop,l+xs.start:l+xs.stop].astype(np.float32)
        distance=np.linalg.norm(tile-color,axis=2)
        classified[ys,xs]|=(((u-x)**2+(v-y)**2<=16) & envelope[ys,xs] &
            ~unknown[ys,xs] & (distance<=MAX_DISTANCE) &
            (dn[ys,xs]-np.maximum(dp[ys,xs],distance)>=MIN_MARGIN))
    return tips

def apply_contour_patch(rgb,mask,risk,patch,master_sha,job,rev):
    validate_masks(rgb,mask,risk);h,w=mask.shape
    require(isinstance(patch,dict) and patch.get('schema')=='mg4k-sign-contour-patch-v1'
      and patch.get('status')=='REVIEW_ONLY_UNVERIFIED' and patch.get('masterSha')==master_sha and is_sha(master_sha)
      and patch.get('jobId')==job and type(rev) is int and rev>=1 and type(patch.get('revision')) is int and patch['revision']==rev
      and patch.get('size')==[w,h] and patch.get('baseMaskSha')==sha(mask.tobytes()) and patch.get('baseUncertaintySha')==sha(risk.tobytes()),
      'CONTOUR_PATCH_LINEAGE_HOLD')
    regions=patch.get('regions');require(isinstance(regions,list) and 1<=len(regions)<=MAX_REGIONS,'CONTOUR_REGION_COUNT_HOLD')
    m=mask.copy();u=risk.copy();seen=np.zeros(mask.shape,bool);ids=set();details=[];total=0
    for reg in regions:
        require(isinstance(reg,dict) and isinstance(reg.get('id'),str) and 1<=len(reg['id'])<=80 and reg['id'] not in ids
          and reg.get('kind') in ('letter','wave','star'),'CONTOUR_REGION_LABEL_HOLD')
        ids.add(reg['id']);poly=_polygon(reg.get('envelope'),w,h);box=reg.get('sampleBox')
        require(isinstance(box,list) and len(box)==4 and all(type(v) is int for v in box),'CONTOUR_BOX_HOLD')
        l,t,r,b=box
        require(0<=l<r<=w and 0<=t<b<=h and (r-l)*(b-t)<=65536 and all(l<=x<r and t<=y<b for x,y in poly),'CONTOUR_BOX_HOLD')
        crop=rgb[t:b,l:r];require(reg.get('sampleSha')==sha(crop.astype('<u2',copy=False).tobytes()),'CONTOUR_SAMPLE_HASH_HOLD')
        ambiguous=reg.get('ambiguous',[])
        require(isinstance(ambiguous,list) and len(ambiguous)<=32,'CONTOUR_AMBIGUITY_LIMIT')
        ambiguous=[_polygon(p,w,h) for p in ambiguous]
        require(all(l<=x<r and t<=y<b for p in ambiguous for x,y in p),'CONTOUR_AMBIGUITY_BOX_HOLD')
        envelope=_raster([poly],box);unknown=_raster(ambiguous,box)&envelope
        wire=_wire_scope(reg.get('wirePaths',[]),box,envelope)
        unknown|=wire
        n=int(envelope.sum());total+=n
        require(n>=8 and total<=MAX_PIXELS and not np.any(seen[t:b,l:r]&envelope),'CONTOUR_SCOPE_OVERLAP_OR_SIZE_HOLD')
        seen[t:b,l:r]|=envelope
        pos,pc=_seed_rows(rgb,reg.get('positiveSeeds'),box);neg,nc=_seed_rows(rgb,reg.get('negativeSeeds'),box)
        require(not set(pos)&set(neg) and all(envelope[y,x] and not unknown[y,x] for x,y in pos),'CONTOUR_SEED_SCOPE_HOLD')
        require(not any(wire[y,x] for x,y in neg),'CONTOUR_WIRE_NEGATIVE_CONFLICT')
        image=crop.astype(np.float32);dp=_nearest(image,pc);dn=_nearest(image,nc)
        classified=envelope & ~unknown & (dp<=MAX_DISTANCE) & (dn-dp>=MIN_MARGIN)
        # Exact negative seeds cannot be promoted. All positive seeds must have
        # separating colour evidence; conflicting visual seeds fail closed.
        for x,y in neg:classified[y,x]=False
        require(all(classified[y,x] for x,y in pos),'CONTOUR_SEED_CLASS_CONFLICT_HOLD')
        tips=(_tip_evidence(rgb,reg,box,envelope,unknown,pos,neg,dp,dn,classified)
              if 'tipSamples' in reg else [])
        selected=_seed_connected(classified,pos)
        require(all(selected[y,x] for x,y in tips),'CONTOUR_TIP_DISCONNECTED_HOLD')
        # No hole fill/dilation. Every unsupported/ambiguous envelope pixel
        # becomes uncertainty, including former foreground; outside unchanged.
        new_m=m[t:b,l:r];new_u=u[t:b,l:r]
        new_m[envelope]=selected[envelope].astype(np.uint8)*255
        new_u[envelope]=(~selected[envelope]).astype(np.uint8)*255
        for x,y in neg:
            if envelope[y,x]:new_m[y,x]=new_u[y,x]=0
        details.append(dict(id=reg['id'],kind=reg['kind'],envelopePixels=n,foregroundPixels=int(selected.sum()),
            uncertaintyPixels=int(np.count_nonzero(new_u[envelope])),explicitNegativeInside=sum(bool(envelope[y,x]) for x,y in neg),
            positiveSeedCount=len(pos),negativeSeedCount=len(neg)))
    require(np.array_equal(m[~seen],mask[~seen]) and np.array_equal(u[~seen],risk[~seen]),'CONTOUR_OUTSIDE_SCOPE_HOLD')
    validate_masks(rgb,m,u)
    a=int(np.count_nonzero((m==255)&(mask==0)));r=int(np.count_nonzero((m==0)&(mask==255)))
    ua=int(np.count_nonzero((u==255)&(risk==0)));ur=int(np.count_nonzero((u==0)&(risk==255)))
    proof=dict(schema='mg4k-sign-contour-proof-v1',status='REVIEW_ONLY_UNVERIFIED',handoffEligible=False,scope='SOURCE_RGB16_SEEDED_CONTOUR_ONLY',
        patchSha=canonical_sha(patch),baseMaskSha=patch['baseMaskSha'],baseUncertaintySha=patch['baseUncertaintySha'],
        maskSha=sha(m.tobytes()),uncertaintySha=sha(u.tobytes()),regionCount=len(regions),scopePixels=total,
        baseForegroundPixels=int(np.count_nonzero(mask)),baseUncertaintyPixels=int(np.count_nonzero(risk)),
        addedForeground=a,removedForeground=r,addedUncertainty=ua,clearedUncertainty=ur,regions=details)
    return m,u,proof

def valid_contour_proof(p,mask_sha,risk_sha,fg,risk,pixels):
    if not isinstance(p,dict):return False
    keys=('regionCount','scopePixels','baseForegroundPixels','baseUncertaintyPixels','addedForeground','removedForeground','addedUncertainty','clearedUncertainty')
    if not all(type(p.get(k)) is int and p[k]>=0 for k in keys):return False
    n,s,bf,bu,a,r,ua,ur=[p[k] for k in keys]
    rows=p.get('regions')
    if not isinstance(rows,list) or len(rows)!=n:return False
    fields=('envelopePixels','foregroundPixels','uncertaintyPixels','explicitNegativeInside','positiveSeedCount','negativeSeedCount')
    ids=set();count=0;region_fg=region_risk=0
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get('id'),str) or not 1<=len(row['id'])<=80 or row['id'] in ids or row.get('kind') not in ('letter','wave','star') or not all(type(row.get(k)) is int and row[k]>=0 for k in fields):return False
        en,f,u,z,ps,ns=[row[k] for k in fields]
        if not (en>=8 and f+u+z==en and 3<=ps<=64 and 3<=ns<=64 and f>=ps and z<=ns):return False
        ids.add(row['id']);count+=en;region_fg+=f;region_risk+=u
    return (p.get('schema')=='mg4k-sign-contour-proof-v1' and p.get('status')=='REVIEW_ONLY_UNVERIFIED' and p.get('handoffEligible') is False
        and p.get('scope')=='SOURCE_RGB16_SEEDED_CONTOUR_ONLY' and all(is_sha(p.get(k)) for k in ('patchSha','baseMaskSha','baseUncertaintySha'))
        and p.get('maskSha')==mask_sha and p.get('uncertaintySha')==risk_sha and 1<=n<=MAX_REGIONS and 8<=s<=MAX_PIXELS and count==s
        and s<=pixels and bf+bu<=pixels and fg+risk<=pixels and region_fg<=fg and region_risk<=risk
        and a+r<=s and ua+ur<=s and r<=bf and ur<=bu and bf+a-r==fg and bu+ua-ur==risk
        and (p['baseMaskSha']!=mask_sha)==(a+r>0) and (p['baseUncertaintySha']!=risk_sha)==(ua+ur>0))
