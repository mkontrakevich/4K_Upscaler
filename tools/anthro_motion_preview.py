"""Synthetic-only visual preview. No photographs, external generator or personal data."""
import json
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
from mg_anthro_engine import reconstruct
from mg_surface_engine import build_surface
from mg_view_engine import surface_digest
from mg_motion_engine import local_control,motion_sequence

def synthetic_fixture():
    y,x=np.indices((96,96))
    mask=((x-48)/36)**2+((y-46)/43)**2<=1
    points=dict(forehead=(48,14),nasion=(48,31),nose_tip=(49,45),
        subnasale=(48,52),lip_center=(48,60),chin=(48,80),
        left_cheek=(18,44),right_cheek=(78,44),left_eye=(32,33),
        right_eye=(65,34),left_jaw=(25,66),right_jaw=(72,66))
    field=reconstruct(points,mask)
    # Authored, explicitly synthetic color chart with facial feature markers.
    im=Image.new("RGB",(96,96),(20,28,40)); d=ImageDraw.Draw(im)
    d.ellipse((12,3,84,89),fill=(191,154,127))
    d.ellipse((23,27,42,38),fill=(235,227,217))
    d.ellipse((55,28,75,39),fill=(235,227,217))
    d.ellipse((29,29,36,37),fill=(64,85,91)); d.ellipse((61,30,68,38),fill=(64,85,91))
    d.arc((25,19,42,27),190,350,fill=(60,48,41),width=2)
    d.arc((54,20,73,28),190,350,fill=(60,48,41),width=2)
    d.line([(48,34),(44,46),(49,49),(55,46)],fill=(115,83,70),width=1)
    d.line([(37,60),(48,62),(59,60)],fill=(99,52,55),width=2)
    d.ellipse((25,47,27,49),fill=(109,77,65))
    rgb=np.asarray(im)
    return field,build_surface(field,rgb)

def main():
    out=Path("anthro-preview"); out.mkdir(exist_ok=True)
    field,s=synthetic_fixture()
    p=s.source_xy
    protected=(p[:,1]<48)|(p[:,1]>77)|(abs(p[:,0]-48)>24)
    smile=sum(local_control(s,center_xy=(cx,60),radius_px=12,
                 displacement=(0,.022,0),protected=protected) for cx in (37,59))
    controls={"mouth_corners_up":smile}
    states=[]
    for i in range(13):
        t=i/12
        states.append({"pose":(float(18*np.sin(2*np.pi*t)),float(3*np.sin(2*np.pi*t)),0),
                       "coefficients":{"mouth_corners_up":float(np.sin(np.pi*t)**2)}})
    frames=[]; meta=[]
    for frame,proof in motion_sequence(s,controls,protected=protected,states=states,
          camera=dict(size=(112,112),pixels_per_unit=field.face_width_px,
                      center_xy=(56,52))):
        rgba=Image.fromarray(frame.rgba,"RGBA")
        bg=Image.new("RGBA",rgba.size,(30,40,52,255)); bg.alpha_composite(rgba)
        frames.append(bg.convert("RGB").resize((336,336),Image.Resampling.NEAREST))
        meta.append(proof)
    frames[0].save(out/"synthetic_motion.gif",save_all=True,append_images=frames[1:],
                   duration=180,loop=0,disposal=2)
    sheet=Image.new("RGB",(5*168,214),(24,30,40))
    draw=ImageDraw.Draw(sheet)
    draw.text((10,7),"MG MOTION ENGINE / SYNTHETIC FIXTURE / NOT A REAL FACE",fill=(235,240,246))
    for j,k in enumerate((0,3,6,9,12)):
        sheet.paste(frames[k].resize((168,168)),(j*168,24))
        draw.text((j*168+6,195),f"yaw {meta[k]['pose'][0]:+.0f} / exp {meta[k]['coefficients']['mouth_corners_up']:.2f}",fill=(235,240,246))
    sheet.save(out/"contact_sheet.png")
    assert meta[0]["master_sha256"]==surface_digest(s)==meta[-1]["master_sha256"]
    assert np.array_equal(np.asarray(frames[0]),np.asarray(frames[-1]))
    (out/"manifest.json").write_text(json.dumps({"synthetic":True,"identity_verified":False,
        "anatomical_motion_verified":False,"frames":meta},indent=2),encoding="utf-8")
    print(json.dumps({"synthetic_preview_frames":len(frames),"master_sha256":surface_digest(s),
                      "return_to_source_exact":True}))

if __name__=="__main__":
    main()
