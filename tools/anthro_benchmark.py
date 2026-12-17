"""Run research benchmark in memory. No subject records or fitted weights exported."""
import hashlib
import io
import json
from openpyxl import load_workbook
from tools.anthro_source_audit import get,files_from,DATASET,audit_xlsx
from mg_anthro_calibration import PAIRS,distance_matrix,reconstruct_landmarks,evaluate_population

SHA256 = "69601c1b93a60a84ea8c2dc0a84e50cab12f376c8a371dc9c4d77cb38d2b9c6f"
EXPECTED = [50,48,48,47,49,48,49,49]
LABELS = [a+"-"+b for a,b in PAIRS]

def acquire():
    files = files_from(json.loads(get(f"https://data.mendeley.com/public-api/datasets/{DATASET}/files?folder_id=root&version=1")))
    if len(files)!=1:
        raise ValueError("unexpected source file count")
    info = files[0]["content_details"]
    if info.get("sha256_hash") != SHA256:
        raise ValueError("source version/hash changed")
    blob = get(info["download_url"])
    if hashlib.sha256(blob).hexdigest()!=SHA256:
        raise ValueError("source hash mismatch")
    audit_xlsx(blob)
    return blob

def parse(blob):
    wb=load_workbook(io.BytesIO(blob),read_only=True,data_only=True)
    records=[]; rejected={}; all_ids=set(); repeated_cross_sheet_headers=0
    try:
        sheets=[s for s in wb if s.title.lower().strip().endswith("_k")]
        if len(sheets)!=8 or [s.max_column-1 for s in sheets]!=EXPECTED:
            raise ValueError("known sheet dimensions differ from published source")
        for i,s in enumerate(sheets):
            rows=list(s.iter_rows(values_only=True))
            if len(rows)!=67 or [row[0] for row in rows[1:]]!=LABELS:
                raise ValueError("measurement label order differs from reviewed schema")
            seen=set()
            for j in range(1,len(rows[0])):
                header=rows[0][j]
                if header is None or str(header).strip()=="" or str(header) in seen:
                    raise ValueError("missing or duplicate subject header within known sheet")
                seen.add(str(header))
                if str(header) in all_ids:
                    repeated_cross_sheet_headers+=1
                all_ids.add(str(header))
                # Published sheets correspond to disjoint groups of participants.
                # Use ephemeral row position as the split key, not demographic fields.
                try:
                    d=distance_matrix({pair:row[j] for pair,row in zip(PAIRS,rows[1:])})
                    reconstruct_landmarks(d)
                except (ValueError,TypeError,np.linalg.LinAlgError) as e:
                    # Do not log exception strings containing raw measurement data.
                    key=type(e).__name__
                    rejected[key]=rejected.get(key,0)+1
                    continue
                records.append((f"{i:02d}-{j:03d}",d))
    finally:
        wb.close()
    if len(records)+sum(rejected.values())!=388:
        raise ValueError("subject count mismatch")
    # Disjoint groups are stated by the authors. Repeated headers across sheets
    # are treated as unresolved linkage, never silently accepted for evaluation.
    print(json.dumps({"source_subjects":388,"accepted":len(records),"rejected":rejected,
                      "cross_sheet_header_repetitions":repeated_cross_sheet_headers}))
    if repeated_cross_sheet_headers:
        raise ValueError("cross-sheet subject headers repeat: review linkage")
    if len(records)<350:
        raise ValueError("excessive exclusions: review source before benchmark")
    return records

import numpy as np
from mg_anthro_camera import benchmark_camera

def main():
    records=parse(acquire())
    metrics=evaluate_population(records,seed=42,ridge=.1)
    metrics["source_sha256"]=SHA256
    metrics["relative_rmse_improvement"]=1-metrics["rmse"]/metrics["baseline_rmse"]
    print("ANTHRO_REAL_BENCHMARK="+json.dumps(metrics,sort_keys=True,allow_nan=False))
    print("ANTHRO_CAMERA_BENCHMARK="+json.dumps(benchmark_camera(records),sort_keys=True,allow_nan=False))

if __name__=="__main__":
    main()
