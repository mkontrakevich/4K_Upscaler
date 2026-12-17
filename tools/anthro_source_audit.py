"""Read-only source audit. Never print subject values or persist raw data.
Only public publisher URLs, no tokens, no deployment.
"""
import hashlib
import io
import json
import re
import urllib.request
import urllib.parse
import zipfile
from pathlib import PurePosixPath
from openpyxl import load_workbook

DATASET = "cnc2j4h26b"
MAX = 20 * 1024 * 1024
HOSTS = {"data.mendeley.com", "api.data.mendeley.com", "api.mendeley.com"}

def allowed(url):
    p = urllib.parse.urlsplit(url)
    return p.scheme == "https" and (p.hostname in HOSTS or
            (p.hostname or "").endswith(".s3.amazonaws.com") or
            bool(re.fullmatch(r"[a-z0-9.-]+\.s3[.-][a-z0-9-]+\.amazonaws\.com", p.hostname or ""))) and not p.username and not p.password

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise ValueError("unexpected redirect host: "+str(urllib.parse.urlsplit(newurl).hostname))
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def get(url):
    if not allowed(url):
        raise ValueError("unexpected source host")
    req = urllib.request.Request(url, headers={"Accept":"application/json, application/octet-stream, */*",
                                               "User-Agent":"MG-Anthro-Research/0.3"})
    with urllib.request.build_opener(SafeRedirect()).open(req, timeout=25) as r:
        data = r.read(MAX+1)
        if len(data)>MAX:
            raise ValueError("source exceeds audit bound")
        return data

def files_from(obj):
    if isinstance(obj,list):
        return obj
    if isinstance(obj,dict):
        for key in ("files","items","data","results"):
            if isinstance(obj.get(key),list):
                return obj[key]
    raise ValueError("unsupported metadata shape")

def audit_xlsx(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        if sum(x.file_size for x in archive.infolist()) > MAX*5:
            raise ValueError("uncompressed workbook too large")
    wb = load_workbook(io.BytesIO(blob), read_only=True, data_only=True)
    try:
        # Only dimensions and counts; do not print cells or subject labels.
        sheets = []
        for i,s in enumerate(wb):
            if (s.max_row or 0)>10000 or (s.max_column or 0)>2000:
                raise ValueError("sheet exceeds audit bound")
            # Count recognized measurement / provenance header tokens only.
            # Never log original labels or values, including subject IDs.
            counts = {"known":0,"approximation":0}
            for row in s.iter_rows(min_row=1,max_row=min(s.max_row or 1,6),values_only=True):
                for value in row:
                    if isinstance(value,str):
                        t=value.strip().lower()
                        if t.endswith("_k"): counts["known"]+=1
                        if t.endswith("_r"): counts["approximation"]+=1
            # Only sheet provenance suffix and measurement labels from first column.
            # Never read or log subject-column identifiers.
            suffix = s.title.lower().strip().rsplit("_",1)[-1]
            provenance = {"k":"known","r":"approximation"}.get(suffix,"unknown")
            labels=[]
            if s.max_row == 67:
                for (value,) in s.iter_rows(min_row=2,max_row=67,min_col=1,max_col=1,values_only=True):
                    labels.append(str(value)[:80] if isinstance(value,str) and re.fullmatch(r"[a-zA-Z0-9 ._()/-]{1,80}",value) else "<unrecognized>")
            sheets.append({"sheet_index":i,"rows":s.max_row,"columns":s.max_column,"provenance":provenance,"measurement_labels":labels if i==1 else [],"label_set_sha256":hashlib.sha256(json.dumps(labels).encode()).hexdigest(),"header_token_counts":counts})
        return sheets
    finally:
        wb.close()

def main():
    endpoints = [
        f"https://data.mendeley.com/public-api/datasets/{DATASET}/files?folder_id=root&version=1",
        f"https://api.data.mendeley.com/datasets/publics/{DATASET}/files?version=1",
        f"https://data.mendeley.com/public-api/datasets/{DATASET}/files?version=1",
        f"https://data.mendeley.com/public-api/datasets/{DATASET}?version=1",
    ]
    files = None
    for i,url in enumerate(endpoints):
        try:
            obj = json.loads(get(url))
            print(json.dumps({"metadata_endpoint":i,"shape":type(obj).__name__,"keys":sorted(obj.keys())[:30] if isinstance(obj,dict) else []}))
            files = files_from(obj)
            print(json.dumps({"metadata_endpoint":i,"files":len(files)}))
            if files:
                break
        except Exception as e:
            print(json.dumps({"metadata_endpoint":i,"error":type(e).__name__,"http_code":getattr(e,"code",None),"reason":str(e) if type(e) is ValueError else None}))
    if not files:
        raise SystemExit("No public file metadata available")
    count = 0
    for i,f in enumerate(files):
        if not isinstance(f,dict):
            continue
        name = f.get("filename") or f.get("name") or ""
        suffix = PurePosixPath(name).suffix.lower()
        info = f.get("content_details") or {}
        url = info.get("download_url") or f.get("download_url")
        if suffix != ".xlsx" or not isinstance(url,str):
            print(json.dumps({"file_index":i,"suffix":suffix,"download_link_available":bool(url)}))
            continue
        blob = get(url)
        digest = hashlib.sha256(blob).hexdigest()
        expected = info.get("sha256_hash")
        if expected and digest.lower() != str(expected).lower():
            raise ValueError("publisher checksum mismatch")
        print(json.dumps({"file_index":i,"format":"xlsx","sha256":digest,"publisher_hash_match":bool(expected),
                          "bytes":len(blob),"sheets":audit_xlsx(blob)}))
        count += 1
    if not count:
        raise SystemExit("No inspectable XLSX found; review publisher metadata")

if __name__ == "__main__":
    main()
