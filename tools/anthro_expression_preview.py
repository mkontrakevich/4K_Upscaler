"""Generate a synthetic expression reference sheet and audit manifest."""
import json
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from tools.anthro_motion_preview import synthetic_fixture
from mg_expression_engine import build_expression_rig,neutral_coefficients,pose_expression
from mg_view_engine import render,surface_digest

def main():
    out=Path("anthro-preview"); out.mkdir(exist_ok=True)
    field,s=synthetic_fixture()
    points=dict(brow_outer_L=(25,23),brow_inner_L=(41,23),
        brow_inner_R=(56,24),brow_outer_R=(72,24),mouth_L=(37,60),
        mouth_R=(59,60),eye_L=(32,33),eye_R=(65,34),nasion=(48,31),
        nose_tip=(49,45),lip_center=(48,60),chin=(48,80))
    rig=build_expression_rig(s,points)
    specs=[("Neutral",{},0),("AU1 (inner brows)",{"AU1_L":1,"AU1_R":1},0),
           ("AU2 (outer brows)",{"AU2_L":1,"AU2_R":1},0),
           ("AU12 (corners)",{"AU12_L":1,"AU12_R":1},0),
           ("Asymmetric",{"AU1_L":1,"AU12_R":1},0),
           ("Combined",dict.fromkeys(neutral_coefficients(),1.),0),
           ("Combined + yaw",dict.fromkeys(neutral_coefficients(),1.),15),
           ("Neutral restored",{},0)]
    frames=[]; meta=[]
    for label,active,yaw in specs:
        c=neutral_coefficients(); c.update(active)
        q,proof=pose_expression(s,rig,c)
        view=render(q,size=(112,112),pixels_per_unit=field.face_width_px,
                    center_xy=(56,52),yaw=yaw)
        img=Image.new("RGBA",(112,112),(30,40,52,255))
        img.alpha_composite(Image.fromarray(view.rgba,"RGBA"))
        frames.append(img.convert("RGB").resize((224,224),Image.Resampling.NEAREST))
        meta.append(dict(proof,label=label,coefficients=c,yaw=yaw))
    sheet=Image.new("RGB",(4*224,2*260+36),(24,30,40))
    d=ImageDraw.Draw(sheet)
    d.text((10,10),"MG EXPRESSION ENGINE  /  SYNTHETIC TEST CHART  /  NOT A REAL FACE",fill=(235,240,246))
    for j,(im,record) in enumerate(zip(frames,meta)):
        x=(j%4)*224; y=(j//4)*260+36
        sheet.paste(im,(x,y))
        d.text((x+10,y+232),record["label"],fill=(235,240,246))
    sheet.save(out/"expression_sheet.png")
    assert np.array_equal(np.asarray(frames[0]),np.asarray(frames[-1]))
    assert surface_digest(s)==rig.master_sha256
    (out/"expression_manifest.json").write_text(json.dumps({
        "synthetic":True,"identity_verified":False,"anatomical_motion_verified":False,
        "master_sha256":rig.master_sha256,"support_radii_px":dict(rig.support_radii_px),
        "neutral_return_exact":True,"states":meta},indent=2),encoding="utf-8")
    print(json.dumps({"expression_states":len(frames),"neutral_return_exact":True,
                      "master_sha256":rig.master_sha256}))
if __name__=="__main__":
    main()
