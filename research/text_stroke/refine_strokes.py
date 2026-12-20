"""Experimental CRAFT-guided stroke refinement.

A learned region map supplies spatial evidence, not the finished mask.
Foreground/background estimation happens on the unmodified source raster.
This is not yet a production segmenter; false character detections need
independent semantic review before compositing.
"""
from __future__ import annotations

import cv2
import numpy as np


def detect_boxes(region, affinity, peak=.65, low=.25):
    count, labels, stats, _ = cv2.connectedComponentsWithStats(
        ((region >= low) | (affinity >= .4)).astype(np.uint8), connectivity=4)
    boxes = []
    for i in range(1, count):
        x,y,w,h,area = map(int, stats[i])
        if area >= 5 and float(region[labels == i].max(initial=0)) >= peak:
            boxes.append([x,y,x+w,y+h])
    return boxes


def trim_structural_tail(mask, prior, width, height):
    if height < 14 or width < 2.4 * height:
        return None
    counts = (mask > 0).sum(axis=1)
    core_counts = (prior >= .60).sum(axis=1)
    strong = np.where(core_counts >= max(2, .12 * core_counts.max(initial=0)))[0]
    if not len(strong):
        return None
    upper = strong[-1]
    for yy in range(upper+1, min(len(counts)-3, upper+max(5, round(.38*height)))):
        if max(counts[yy:yy+2]) > max(3, .18 * counts.max(initial=0)):
            continue
        tail = mask[yy+2:] > 0
        if not tail.any():
            continue
        evidence = prior[yy+2:][tail]
        if (counts[yy+2:].max(initial=0) >= .42*width
                and float(evidence.mean()) < .27 and float(evidence.max()) < .60):
            mask[yy:] = 0
            return int(yy)
    return None


def refine_region(image, region, box):
    H,W = region.shape
    x,y,x1,y1 = map(int, box)
    if not 0 <= x < x1 <= W or not 0 <= y < y1 <= H:
        raise ValueError("invalid_region")
    height,width = y1-y,x1-x
    pad = max(4, round(height*.4))
    X,Y = max(0,x-pad),max(0,y-pad)
    X1,Y1 = min(W,x1+pad),min(H,y1+pad)
    crop = image[Y:Y1,X:X1]
    p = region[Y:Y1,X:X1]
    lum = cv2.cvtColor(crop, cv2.COLOR_RGB2GRAY).astype(np.float32)
    k = max(3, min(41, 2*round(max(2,height*.33))+1))
    ker = cv2.getStructuringElement(cv2.MORPH_ELLIPSE,(k,k))
    dark = cv2.morphologyEx(lum,cv2.MORPH_BLACKHAT,ker)
    light = cv2.morphologyEx(lum,cv2.MORPH_TOPHAT,ker)
    inside = np.zeros(p.shape,bool)
    inside[max(0,y-Y-2):min(Y1-Y,y1-Y+2),max(0,x-X-2):min(X1-X,x1-X+2)] = True
    support = inside & (p >= .08)
    core = inside & (p >= .4)
    empty = np.zeros(p.shape,np.uint8)
    if not core.any():
        return X,Y,empty,None
    candidates = []
    for polarity,con in [("dark",dark),("light",light)]:
        hi=float(np.quantile(con[core],.90))
        peak=float(np.quantile(con[core],.98))
        if hi<3 and peak<5:
            continue
        full=max(hi,float(np.quantile(con[core],.995))*.98)
        threshold=max(2.5,full*.49)
        raw=(con>=threshold)&support
        n,labels,stats,_=cv2.connectedComponentsWithStats(raw.astype(np.uint8),connectivity=8)
        m=empty.copy()
        for i in range(1,n):
            bx,by,bw,bh,area=map(int,stats[i])
            q=labels==i
            if area<2 and height>8:
                continue
            if float(p[q].max(initial=0))<.42:
                continue
            if bw>max(height*4,width*.7) and bh<max(2,height*.13):
                continue
            if float(p[q].mean())<.24:
                continue
            m[q]=255
        occupied=m>0
        if not occupied.any():
            continue
        occ=float(occupied.sum()/max(1,support.sum()))
        strength=float(np.median(con[occupied]))
        prior=float(p[occupied].mean())
        bg_samples=inside & (p<.24)
        if int(bg_samples.sum())<8:
            bg_samples=inside
        bg=float(np.median(lum[bg_samples]))
        direction=1 if polarity=="light" else -1
        distance=float(np.median((lum[occupied]-bg)*direction))
        score=max(.01,distance)*prior*(1-min(.95,occ))*np.sqrt(max(1,strength))
        candidates.append((score,m,dict(polarity=polarity,threshold=threshold,
            occ=occ,strength=strength,prior=prior,full=full)))
    if not candidates:
        return X,Y,empty,None
    _,m,desc=max(candidates,key=lambda v:v[0])
    tail=trim_structural_tail(m,p,width,height)
    if tail is not None:
        desc["trimmed_structural_tail"]=tail+Y
    return X,Y,m,desc


def refine(image, region, affinity, boxes=None):
    if image.ndim!=3 or image.shape[2]!=3 or image.dtype!=np.uint8:
        raise ValueError("invalid_source_raster")
    if image.shape[:2]!=region.shape or region.shape!=affinity.shape:
        raise ValueError("score_geometry_mismatch")
    if not np.isfinite(region).all() or not np.isfinite(affinity).all():
        raise ValueError("invalid_score_maps")
    boxes=detect_boxes(region,affinity) if boxes is None else boxes
    mask=np.zeros(region.shape,np.uint8)
    records=[]
    for box in boxes:
        x,y,m,info=refine_region(image,region,box)
        h,w=m.shape
        np.maximum(mask[y:y+h,x:x+w],m,out=mask[y:y+h,x:x+w])
        records.append(dict(box_px=box,mask_pixels=int((m>0).sum()),refinement=info))
    return mask,records
