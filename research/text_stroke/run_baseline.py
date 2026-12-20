from pathlib import Path
import json
import subprocess
import sys
import tempfile
import time
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]

def main(manifest_path, output):
    output.mkdir(parents=True,exist_ok=True)
    records=json.loads(manifest_path.read_text())["records"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        for rec in records:
            with Image.open(manifest_path.parent/rec["source"]) as im:
                source=im.convert("RGB")
                x0,y0,x1,y1=rec["support_box_px"]
                # Controlled oracle crop: segmenter quality only, not OCR recall.
                left=max(0,x0-12);top=max(0,y0-12)
                right=min(source.width,x1+12);bottom=min(source.height,y1+12)
                crop=source.crop((left,top,right,bottom)).convert("RGBA")
                w,h=crop.size
                support=np.zeros((h,w),np.uint8)
                support[y0-top:y1-top,x0-left:x1-left]=1
                support.tofile(tmp/"support.raw")
                np.asarray(crop,dtype=np.uint8).tofile(tmp/"rgba.raw")
                started=time.monotonic()
                subprocess.run(["node",str(HERE/"baseline.mjs"),str(REPO/"site/index.html"),
                    str(tmp/"rgba.raw"),str(tmp/"support.raw"),str(w),str(h),str(tmp/"mask.raw")],check=True)
                m=np.fromfile(tmp/"mask.raw",np.uint8).reshape(h,w)
                full=Image.new("L",source.size);full.paste(Image.fromarray(m),(left,top))
                full.save(output/(rec["id"]+".png"))
                print(rec["id"],"baseline_seconds",round(time.monotonic()-started,3))

if __name__=="__main__":
    main(Path(sys.argv[1]),Path(sys.argv[2]))
