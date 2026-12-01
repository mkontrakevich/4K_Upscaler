"""Offline research harness only. Never invoked by the production Worker.

Generate synthetic tests with exact glyph labels, or evaluate masks on
approved originals. A synthetic pass never constitutes photographic acceptance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

TARGET_PRECISION = .98
TARGET_RECALL = .98


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_binary(path):
    with Image.open(path) as im:
        a = np.asarray(im.convert("L"))
    if not np.isin(a, [0, 255]).all():
        raise ValueError(f"non_binary_mask:{Path(path).name}")
    return a == 255


def metrics(truth, predicted, structure):
    if truth.shape != predicted.shape or truth.shape != structure.shape:
        raise ValueError("mask_geometry_mismatch")
    truth, predicted, structure = map(lambda x: np.asarray(x, dtype=bool), (truth, predicted, structure))
    if np.any(truth & structure):
        raise ValueError("reference_structure_overlaps_text")
    tp = int(np.count_nonzero(truth & predicted))
    fp = int(np.count_nonzero(~truth & predicted))
    fn = int(np.count_nonzero(truth & ~predicted))
    structural_fp = int(np.count_nonzero(structure & predicted))
    precision = tp / (tp + fp) if tp + fp else (1.0 if not truth.any() else 0.0)
    recall = tp / (tp + fn) if tp + fn else 1.0
    iou = tp / (tp + fp + fn) if tp + fp + fn else 1.0
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 1.0
    return dict(tp=tp, fp=fp, fn=fn, structural_fp=structural_fp,
                precision=precision, recall=recall, iou=iou, f1=f1,
                passed=bool(precision >= TARGET_PRECISION and recall >= TARGET_RECALL and structural_fp == 0))


def synthetic(out):
    out.mkdir(parents=True, exist_ok=True)
    records = []
    for name, fontname, fg, bg, label, size in [
        ("roof_cursive", "DejaVuSerif-Italic.ttf", (22, 38, 63), (177, 209, 239), "Marins Park Hotel", 63),
        ("facade_small", "DejaVuSans.ttf", (230, 219, 170), (47, 49, 53), "РЕСТОРАН  •  HOTEL", 23),
        ("thin_sign", "DejaVuSans-ExtraLight.ttf", (28, 41, 54), (190, 216, 238), "HOTEL", 74),
    ]:
        w, h = 1024, 288
        image = Image.new("RGB", (w, h), bg)
        glyph = Image.new("L", (w, h))
        structure = Image.new("L", (w, h))
        font = ImageFont.truetype(fontname, size)
        gd, sd = ImageDraw.Draw(glyph), ImageDraw.Draw(structure)
        pos = (70, 57)
        gd.text(pos, label, font=font, fill=255)
        bbox = glyph.getbbox()
        # The facade beam deliberately approaches the text and lies within
        # an expanded contextual OCR crop. It is not part of the glyph label.
        beam_y = min(h - 70, bbox[3] + 8)
        sd.rectangle((34, beam_y, 985, beam_y + 12), fill=255)
        sd.rectangle((34, beam_y + 14, 985, beam_y + 17), fill=255)
        for x in range(72, 980, 100):
            sd.rectangle((x, beam_y + 24, x + 7, h - 10), fill=255)
        image.paste(fg, (0, 0, w, h), structure)
        image.paste(fg, (0, 0, w, h), glyph)
        truth = glyph.point(lambda x: 255 if x >= 128 else 0)
        structure = structure.point(lambda x: 255 if x >= 128 else 0)
        source = out / (name + ".png")
        gt = out / (name + ".truth.png")
        st = out / (name + ".structure.png")
        image.save(source); truth.save(gt); structure.save(st)
        # Oracle detector support: isolates segmentation behavior from OCR.
        # The context includes the adjacent beam as a challenging false positive.
        x0, y0, x1, y1 = bbox
        region = [max(0, x0-24), max(0, y0-24), min(w, x1+24), min(h, beam_y+20)]
        records.append(dict(id=name, source=source.name, source_sha256=sha(source),
                            truth=gt.name, truth_sha256=sha(gt), structure=st.name,
                            structure_sha256=sha(st), width=w, height=h,
                            provenance="synthetic_exact_labels", support_box_px=region))
    manifest = dict(version=1, acceptance_eligible=False, records=records)
    (out/"manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def evaluate(manifest_path, predictions):
    root = manifest_path.parent
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    results = []
    for rec in manifest["records"]:
        for field in ("source", "truth", "structure"):
            if sha(root/rec[field]) != rec[field+"_sha256"]:
                raise ValueError("reference_hash_mismatch:"+rec["id"])
        truth = read_binary(root/rec["truth"])
        structural = read_binary(root/rec["structure"])
        if truth.shape != (rec["height"],rec["width"]):
            raise ValueError("reference_geometry_mismatch")
        prediction = predictions/(rec["id"]+".png")
        mask = read_binary(prediction)
        results.append(dict(id=rec["id"], prediction_sha256=sha(prediction),
                            **metrics(truth, mask, structural)))
    return dict(acceptance_eligible=bool(manifest.get("acceptance_eligible", False)),
                passed_all=all(r["passed"] for r in results), records=results)


def selftest():
    gt=np.array([[1,1,0,0],[0,0,0,0]],bool)
    st=np.array([[0,0,1,1],[0,0,0,0]],bool)
    pred=np.array([[1,0,1,0],[0,0,0,0]],bool)
    m=metrics(gt,pred,st)
    assert (m["tp"],m["fp"],m["fn"],m["structural_fp"]) == (1,1,1,1)
    assert m["precision"] == m["recall"] == .5 and not m["passed"]
    assert metrics(gt,gt,st)["passed"]
    try:
        metrics(gt,np.zeros((3,4),bool),st)
    except ValueError:
        pass
    else:
        raise AssertionError("dimension guard")
    print("TEXT_STROKE_METRICS_SELFTEST_OK")


if __name__ == "__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--generate",type=Path)
    p.add_argument("--manifest",type=Path)
    p.add_argument("--predictions",type=Path)
    p.add_argument("--output",type=Path)
    p.add_argument("--selftest",action="store_true")
    args=p.parse_args()
    if args.selftest: selftest()
    if args.generate: synthetic(args.generate)
    if args.manifest and args.predictions:
        report=evaluate(args.manifest,args.predictions)
        data=json.dumps(report,indent=2)
        print(data)
        if args.output: args.output.write_text(data,encoding="utf-8")
