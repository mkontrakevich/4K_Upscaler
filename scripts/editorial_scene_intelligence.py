"""Semantic evidence is a hypothesis, never geometry authority.
ROI is a normalized rectangle in the supplied original image. Transform the
rectangle with the same candidate homography; remeasure detected lines inside
its polygon. No model coordinates are used as warp anchors.
"""
import math
import cv2
import numpy as np

def scene_advice(record, source_sha):
    if not isinstance(record,dict) or record.get("policy")!="GEOMETRY_INTELLIGENCE_V2" or record.get("status")!="READY" or record.get("source_sha256")!=source_sha:
        return None
    s=record.get("scene")
    if not isinstance(s,dict):return None
    conf=s.get("confidence")
    if not isinstance(conf,(int,float)) or not math.isfinite(conf) or not .8<=conf<=1:return {"mode":"PRESERVE_DEPTH","type":"UNKNOWN","reason":"SEMANTIC_UNCERTAIN"}
    typ=s.get("type");intent=s.get("intent")
    if typ in ("FRONTAL","PSEUDO_FRONTAL") and intent=="RECTIFY_MAIN_PLANE":
        roi=s.get("roi")
        if not isinstance(roi,list) or len(roi)!=4 or not all(isinstance(x,(int,float)) and math.isfinite(x) and 0<=x<=1 for x in roi):return None
        x,y,u,v=roi
        if u-x<.18 or v-y<.18:return None
        return {"mode":"MAIN_PLANE","type":typ,"roi":roi}
    if intent=="PRESERVE_DEPTH" and typ in ("ANGLE","AXIAL_INTERIOR","PERSPECTIVE_INTERIOR","STAGE","PANORAMA","PORTRAIT","REPORTAGE","LANDSCAPE"):
        return {"mode":"PRESERVE_DEPTH","type":typ}
    return {"mode":"PRESERVE_DEPTH","type":"UNKNOWN","reason":"SEMANTIC_UNCERTAIN"}

def constrain_front_evidence(analysis, advice, width, height, matrix=None):
    if not advice:return analysis
    out={**analysis,"scene":dict(analysis.get("scene") or {})}
    mode=advice["mode"]
    if mode=="PRESERVE_DEPTH":
        out["scene"]["intent"]="ANGLE" if advice["type"]=="ANGLE" else "UNKNOWN"
        return out
    x,y,u,v=advice["roi"]
    scale=np.array([width,height],float)
    polygon=np.array([[x,y],[u,y],[u,v],[x,v]],float)*scale
    if matrix is not None:
        polygon=cv2.perspectiveTransform(polygon.reshape(-1,1,2),np.asarray(matrix,float)).reshape(-1,2)
    if not np.all(np.isfinite(polygon)):
        out["scene"]["intent"]="UNKNOWN";return out
    polygon=np.float32(polygon)
    def inside(items):
        chosen=[]
        for item in items or []:
            p=item.get("xyxy_norm")
            if not isinstance(p,list) or len(p)!=4:continue
            pp=np.asarray(p,float).reshape(2,2)*scale
            if all(cv2.pointPolygonTest(polygon,tuple(map(float,q)),False)>=0 for q in (pp[0],pp[1],pp.mean(axis=0))):
                chosen.append(item)
        return chosen
    axis=analysis.get("axis_diagnostic_lines") or {}
    horizontal=inside(analysis.get("frontal_horizontal_lines") or axis.get("horizontal"))
    vertical=inside(axis.get("vertical"))
    # Require distributed, independently detected support inside the main plane;
    # the existing pencil fit and post-warp QA impose additional constraints.
    def distinct(items,vertical_axis):
        seen=[]
        for item in items:
            p=item["xyxy_norm"];a,b,c,d=p
            pos=(a+c)*.5 if vertical_axis else (b+d)*.5
            if all(abs(pos-z)>.012 for z in seen):seen.append(pos)
        return seen
    vs=distinct(vertical,True);hs=distinct(horizontal,False)
    vspan=max(vs)-min(vs) if vs else 0
    hspan=max(hs)-min(hs) if hs else 0
    sufficient=len(vs)>=5 and vspan>=.18 and len(hs)>=4 and hspan>=.18 and len(horizontal)>=8
    out["scene"]["intent"]="FRONT_CANDIDATE" if sufficient else "UNKNOWN"
    out["frontal_horizontal_lines"]=horizontal
    out["axis_diagnostic_lines"]={**axis,"horizontal":horizontal}
    out["semantic_plane_evidence"]={"vertical_tracks":len(vs),"horizontal_levels":len(hs),"horizontal_lines":len(horizontal),"sufficient":sufficient}
    return out
