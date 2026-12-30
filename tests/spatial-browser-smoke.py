"""Loopback-only Chromium smoke of the real TECH MASTER page and Web Worker.

Default fixture: generated checker pixels + synthetic 3D Gaussian scene, not
a reconstruction. Optional private files permit identical local real-photo QA.
No backend session, production calls, deployment, or paid requests.
"""
import argparse, functools, hashlib, http.server, json, tempfile, threading, zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
from PIL import Image

ROOT=Path(__file__).resolve().parents[1]
def sha(b):return hashlib.sha256(b).hexdigest()

class QuietServer(http.server.SimpleHTTPRequestHandler):
    def log_message(self,*args):pass

def fixture(directory):
    w,h=24,16
    im=Image.new("RGB",(w,h));rgb=[((x*43+y*9)%256,(x*13+y*51)%256,(x*17+y*21)%256) for y in range(h) for x in range(w)]
    im.putdata(rgb);source=directory/"synthetic.png";im.save(source)
    source_sha=sha(source.read_bytes());fx=fy=22;cx=(w-1)/2;cy=(h-1)/2
    splats=[]
    for y in range(h):
        for x in range(w):
            z=1 if x<w//2 else 3;s=.55*z/fx
            splats.append(dict(mean=[(x-cx)*z/fx,(y-cy)*z/fy,z],covariance=[[s*s,0,0],[0,s*s,0],[0,0,s*s*.08]],rgb=list(rgb[y*w+x]),opacity=.98,sourcePixel=[x,y],depthEdge=x==w//2))
    scene=directory/"synthetic-scene.json";scene.write_text(json.dumps(dict(schema="mg4k-gaussian-visible-v1",status="REVIEW_ONLY",sourceSha=source_sha,sourceSize=[w,h],metricScaleVerified=False,opticsVerified=False,model=dict(id="depth-anything/Depth-Anything-V2-Small-hf",revision="5426e4f0f36572d16453bbda7a8389317b1bef99",weightsSha="3152477ce0d8d6978d76b995120de97cb5b928701fd0f817769f59e249a16b70",license="Apache-2.0"),width=w,height=h,intrinsics=dict(fx=fx,fy=fy,cx=cx,cy=cy),splats=splats)))
    mask=directory/"synthetic.bin";mask.write_bytes(bytes(255 if 4<=x<8 and 4<=y<12 else 0 for y in range(h) for x in range(w)))
    meta=directory/"synthetic-mask.json";meta.write_text(json.dumps(dict(schema="mg4k-source-protection-v1",coordinateSpace="exif-oriented-source-pixels",status="REVIEW_ONLY_UNVERIFIED",sourceSha=source_sha,maskSha=sha(mask.read_bytes()),transportSha="a"*64,foreground=255,width=w,height=h)))
    return source,scene,mask,meta

def master_fixture(directory):
    # Synthetic RGB16 TIFF, real native grid, deliberately not a reconstruction.
    import numpy as np,tifffile
    source,scene,mask,meta=fixture(directory)
    with Image.open(source) as image:rgb=np.asarray(image,dtype=np.uint16)*257
    master=directory/"synthetic-master.tif";tifffile.imwrite(master,rgb,photometric="rgb")
    master_sha=sha(master.read_bytes());w,h=rgb.shape[1],rgb.shape[0]
    scene_data=json.loads(scene.read_text());scene_data["sourceSha"]=master_sha;scene.write_text(json.dumps(scene_data))
    manifest=json.loads(meta.read_text());manifest["sourceSha"]=master_sha;meta.write_text(json.dumps(manifest))
    uncertainty=directory/"synthetic.uncertain.bin";uncertainty.write_bytes(bytes(255 if 12<=x<16 and 4<=y<12 else 0 for y in range(h) for x in range(w)))
    context=directory/"synthetic.context.json";job="11111111-2222-4333-8444-555555555555";original_sha=sha(source.read_bytes())
    context.write_text(json.dumps(dict(job_id=job,revision_num=1,source_sha256=original_sha,technical_master_ready=True,approval=dict(decision="APPROVED"),technical_qa=dict(job_id=job,source_sha256=original_sha,master_sha256=master_sha,master_bit_depth=16,technical_status="TECHNICAL_QA_PASS",HDR_applied=False,generative_processing=False,width=w,height=h,master_bytes=master.stat().st_size))))
    proof=directory/"synthetic.direct.json";proof.write_text(json.dumps(dict(schema="mg4k-master-direct-mask-v1",status="REVIEW_ONLY_UNVERIFIED",handoffEligible=False,jobId=job,revision=1,jobSourceSha=original_sha,masterSha=master_sha,width=w,height=h,maskSha=sha(mask.read_bytes()),uncertaintySha=sha(uncertainty.read_bytes()),guideSha="a"*64,transportSha=manifest["transportSha"],foregroundPixels=32,uncertainPixels=32,fullRasterExactReplay=False,method="DIRECT_GUIDED_MASTER_GRID")))
    return (master,scene,mask,meta),(context,uncertainty,proof)

def bound_fixture(directory):
    # Synthetic stand-in for a locally produced source-bound display. It
    # exercises the exact BOUND_DISPLAY contract without a private photograph.
    source,scene,mask,meta=fixture(directory)
    w,h=24,16;display_sha=sha(source.read_bytes());original_sha="c"*64;master_sha="d"*64
    job="aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee";revision=3
    data=json.loads(scene.read_text())
    data.update(handoffEligible=False,inputApproval="PENDING",reconstructionLineage=dict(
        schema="mg4k-reconstruction-lineage-v1",receiptSha="e"*64,originalSha=original_sha,
        technicalMasterSha=master_sha,displaySha=display_sha,displayPolicy="MANUAL_SOURCE_BOUND_DISPLAY_V1",
        technicalMasterSize=[w,h],manualDisplayApproval="PENDING",approvalArtifactSha=None,
        approvalIdentityVerified=False))
    scene.write_text(json.dumps(data,separators=(",",":")))
    context=directory/"bound.context.json"
    context.write_text(json.dumps(dict(job_id=job,revision_num=revision,source_sha256=original_sha,
        technical_master_ready=True,technical_qa=dict(job_id=job,source_sha256=original_sha,
        master_sha256=master_sha,master_bit_depth=16,technical_status="TECHNICAL_QA_PASS",
        HDR_applied=False,generative_processing=False,width=w,height=h,master_bytes=197_684_640))))
    risk=directory/"bound.uncertainty.bin"
    risk.write_bytes(bytes(255 if x==w//2 else 0 for y in range(h) for x in range(w)))
    receipt=directory/"bound.uncertainty.json"
    receipt.write_text(json.dumps(dict(schema="mg4k-reconstruction-uncertainty-v1",
        status="REVIEW_ONLY_UNVERIFIED",handoffEligible=False,semanticProtectionVerified=False,
        hiddenGeometryVerified=False,method="NEAREST_SOURCE_CELL_DEPTH_EDGE_V1",
        sceneSha=sha(scene.read_bytes()),jobId=job,revision=revision,
        contextSourceSha=original_sha,contextMasterSha=master_sha,sourceSha=display_sha,
        reconstructionLineageSha="e"*64,inputApproval="PENDING",width=w,height=h,
        gridWidth=w,gridHeight=h,uncertaintySha=sha(risk.read_bytes()),uncertainPixels=h)))
    return (source,scene,mask,meta),(context,risk,receipt)

def run_bound(files,bundle,browser_executable):
    source,scene,_,_=map(Path,files);context_path,risk,receipt=map(Path,bundle)
    ctx=json.loads(context_path.read_text());scene_data=json.loads(scene.read_text())
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(QuietServer,directory=str(ROOT/"site")))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f"http://127.0.0.1:{server.server_port}";blocked=[];errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=browser_executable,args=["--no-sandbox","--disable-dev-shm-usage"])
            bc=browser.new_context(viewport={"width":1440,"height":1080},service_workers="block")
            bc.route("**/*",lambda route: route.continue_() if route.request.url.startswith(base+"/") and route.request.method=="GET" and not route.request.url.startswith(base+"/api/") else (blocked.append((route.request.method,route.request.url)),route.abort()))
            page=bc.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(base+"/editorial-photo.html")
            page.evaluate("(d)=>window.dispatchEvent(new CustomEvent('mg4k-spatial-context',{detail:d}))",ctx)
            panel=page.locator("#spatial-review");expect(panel).to_be_visible();panel.locator("summary").click()
            def select():
                for id,path in (("spatial-source",source),("spatial-scene",scene),
                                ("spatial-uncertainty",risk),("spatial-master-receipt",receipt)):
                    page.locator("#"+id).set_input_files(str(path))
                assert page.locator("#spatial-mask").evaluate("(e)=>e.files.length")==0
                assert page.locator("#spatial-mask-meta").evaluate("(e)=>e.files.length")==0
            select();start=len(blocked);page.locator("#spatial-load").click()
            expect(page.locator("#spatial-status")).to_contain_text("Source-bound display",timeout=60000)
            expect(page.locator("#spatial-meta")).to_contain_text("Неопределённость глубины Gaussian")
            expect(page.locator("#spatial-camera")).to_be_visible()
            first=page.locator("#spatial-camera").evaluate("(c)=>c.toDataURL()")
            page.locator('[data-pose="yaw"]').fill("8")
            page.wait_for_function("(old)=>document.getElementById('spatial-camera').toDataURL()!==old",arg=first,timeout=60000)
            page.locator('[data-pose="pivot"]').fill("2");page.locator('[data-pose="focal"]').fill("1.12")
            expect(page.locator("#spatial-receipt")).to_be_enabled(timeout=60000)
            with page.expect_download() as downloaded:page.locator("#spatial-receipt").click()
            result=json.loads(Path(downloaded.value.path()).read_text())
            assert result["sceneSourceKind"]=="BOUND_DISPLAY" and result["inputApproval"]=="PENDING"
            assert result["handoffEligible"] is False and result["sourceProtectionSha"] is None
            assert result["sourceUncertaintySha"]==sha(risk.read_bytes())
            assert result["uncertaintyKind"]=="RECONSTRUCTION_DEPTH_EDGE"
            assert result["pixelCounts"]["unverified"]==result["pixelCounts"]["total"]
            assert result["pixelCounts"]["projectedUncertainty"]>0
            # Same bytes become invalid as soon as the job revision changes.
            stale={**ctx,"revision_num":ctx["revision_num"]+1}
            page.evaluate("(d)=>window.dispatchEvent(new CustomEvent('mg4k-spatial-context',{detail:d}))",stale)
            panel.locator("summary").click();select();page.locator("#spatial-load").click()
            expect(page.locator("#spatial-status")).to_contain_text("RECONSTRUCTION_UNCERTAINTY_LINEAGE_HOLD",timeout=60000)
            expect(page.locator("#spatial-camera")).to_be_hidden()
            assert not blocked[start:] and not errors
            print(json.dumps({"result":"PASS","fixture":"synthetic-bound-display","revision_bound":True,
                "mask_inputs_empty":True,"camera_changed":True,"projected_uncertainty":result["pixelCounts"]["projectedUncertainty"],
                "handoff_eligible":result["handoffEligible"],"network_requests_after_load":len(blocked[start:]),
                "page_errors":len(errors)},ensure_ascii=False))
            browser.close()
    finally:server.shutdown();server.server_close();thread.join(timeout=3)

def run(files,browser_executable,private_screenshot=None,real=False,master_bundle=None):
    source,scene,mask,meta=map(Path,files)
    source_sha=sha(source.read_bytes());scene_data=json.loads(scene.read_text())
    master_context,uncertainty,proof=map(Path,master_bundle) if master_bundle else (None,None,None)
    ctx=json.loads(master_context.read_text()) if master_context else None
    job_id=ctx["job_id"] if ctx else "local-browser-fixture"
    revision=ctx["revision_num"] if ctx else 1
    original_sha=ctx["source_sha256"] if ctx else source_sha
    spatial_approved=bool(ctx and ctx.get("approval",{}).get("decision")=="APPROVED")
    server=http.server.ThreadingHTTPServer(("127.0.0.1",0),functools.partial(QuietServer,directory=str(ROOT/"site")))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f"http://127.0.0.1:{server.server_port}"
    blocked=[];errors=[]
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=browser_executable,args=["--no-sandbox","--disable-dev-shm-usage"])
            context=browser.new_context(viewport={"width":1440,"height":1080},service_workers="block")
            context.route("**/*",lambda route: route.continue_() if route.request.url.startswith(base+"/") and route.request.method=="GET" and not route.request.url.startswith(base+"/api/") else (blocked.append((route.request.method,route.request.url)),route.abort()))
            page=context.new_page();page.on("pageerror",lambda e:errors.append(str(e)))
            page.goto(base+"/editorial-photo.html")
            panel=page.locator("#spatial-review")
            expect(panel).to_be_hidden()
            expect(page.locator("#spatial-controls input")).to_have_count(10)
            def set_job(job=job_id,revision=revision,source_hash=original_sha,**extras):
                data=dict(ctx or {})
                data.update(job_id=job,revision_num=revision,source_sha256=source_hash,**extras)
                # Same event and contract as the real intake state. Test-only
                # fixture, not a server job or an approved technical master.
                page.evaluate("(d)=>window.dispatchEvent(new CustomEvent('mg4k-spatial-context',{detail:d}))", data)
            def open_panel():
                expect(panel).to_be_visible()
                panel.locator("summary").click()
                expect(page.locator("#spatial-source")).to_be_visible()
            def select_files(manifest=meta,src=source,receipt_path=proof,risk_path=uncertainty):
                entries=[("spatial-source",src),("spatial-scene",scene),("spatial-mask",mask),("spatial-mask-meta",manifest)]
                if ctx:entries.extend([("spatial-uncertainty",risk_path),("spatial-master-receipt",receipt_path)])
                for id,path in entries:
                    page.locator("#"+id).set_input_files(str(path))
            def gates():
                return page.evaluate("()=>['intake-approve','intake-handoff'].map(id=>{const e=document.getElementById(id);return [e.disabled,e.hidden]})")
            def frame(id="spatial-camera"):
                return page.locator("#"+id).evaluate("(c)=>c.toDataURL()")
            set_job()
            open_panel();initial_gates=gates()
            select_files();start=len(blocked);page.locator("#spatial-load").click()
            expect(page.locator("#spatial-status")).to_contain_text("REVIEW ONLY",timeout=60000)
            expect(page.locator("#spatial-camera")).to_be_visible()
            assert page.locator("#spatial-camera").evaluate("(c)=>[c.width,c.height]")==[scene_data["width"],scene_data["height"]]
            assert frame("spatial-identity")==frame()
            first=frame()
            def receipt():
                expect(page.locator("#spatial-receipt")).to_be_enabled(timeout=60000)
                with page.expect_download() as downloaded:page.locator("#spatial-receipt").click()
                result=json.loads(Path(downloaded.value.path()).read_text())
                assert result["status"]=="REVIEW_ONLY_UNVERIFIED" and not result["handoffEligible"]
                assert result["sceneSha"]==sha(scene.read_bytes()) and result["sourceProtectionSha"]==sha(mask.read_bytes()) and result["sceneSourceSha"]==source_sha
                assert result["pixelCounts"]["unverified"]==result["pixelCounts"]["total"]
                group=result["riskBreakdown"]["projectedProtection"]
                assert sum(group.values())==result["pixelCounts"]["projectedProtection"]
                assert sum(group.values())-group["unflagged"]==result["pixelCounts"]["protectionRiskOverlap"]
                assert len(result["bufferSha"]["riskCause"])==64
                assert result["jobId"]==job_id and result["revision"]==revision
                if ctx:
                    assert result["sceneSourceKind"]=="TECH_MASTER" and result["contextMasterApproved"]==spatial_approved
                    assert result["sourceUncertaintySha"]==sha(uncertainty.read_bytes())
                    assert result["masterMaskReceiptSha"]==sha(proof.read_bytes())
                    assert result["uncertaintyKind"]=="DIRECT_CONTOUR"
                    assert result["bufferSha"]["projectedUncertainty"]
                return result
            identity_receipt=receipt()
            owners=identity_receipt["nativeOwnership"]
            framing=page.locator("#spatial-meta")
            assert owners["status"]=="REVIEW_ONLY_UNVERIFIED"
            assert owners["retained"]==mask.read_bytes().count(255)
            assert owners["collisionLoss"]==owners["contested"]==0
            expect(framing).to_contain_text("При совпадении проекций потеряно 0")
            expect(framing).to_contain_text(f"Защищённые точки ({mask.read_bytes().count(255)}): за кадром 0")
            expect(framing).to_contain_text("Перекрытия не проверены")
            page.locator("#spatial-overlay").select_option("causes")
            expect(page.locator("#spatial-meta + div")).to_contain_text("оба признака")
            page.locator("#spatial-overlay").select_option("both")
            expect(page.locator("#spatial-meta + div")).to_be_hidden()
            # Actual canvas changes, not merely labels or slider values.
            def motion(field,value):
                last=frame()
                page.locator(f'[data-pose="{field}"]').fill(str(value))
                page.wait_for_function("(old)=>document.getElementById('spatial-camera').toDataURL()!==old",arg=last,timeout=60000)
            # Individually check all controls, including optical shift and
            # pivot interacting with non-zero yaw. Avoid exceeding CPU budget.
            for field,value in [("yaw",8),("pitch",-3),("roll",4),("pivot",2),("tx",.05),("ty",.05),("tz",.05),("sx",3),("sy",2),("focal",1.12)]:
                motion(field,value)
            assert frame("spatial-identity")==first
            pose_receipt=receipt()
            owners=pose_receipt["nativeOwnership"]
            assert owners["retained"]+owners["collisionLoss"]==pose_receipt["nativeFraming"]["inFrame"]
            assert pose_receipt["requestedPose"]==dict(yaw=8,pitch=-3,roll=4,pivot=[0,0,2],translation=[.05,.05,.05],shift=[3,2],focalScale=1.12)
            assert pose_receipt["bufferSha"]["rgba"]!=identity_receipt["bufferSha"]["rgba"]
            assert pose_receipt["bufferSha"]["projectedProtection"]!=identity_receipt["bufferSha"]["projectedProtection"]
            if ctx:
                assert pose_receipt["bufferSha"]["projectedUncertainty"]!=identity_receipt["bufferSha"]["projectedUncertainty"]
                page.locator("#spatial-overlay").select_option("uncertainty")
                risk_frame=frame()
                page.locator("#spatial-overlay").select_option("none");assert frame()!=risk_frame
                page.locator("#spatial-overlay").select_option("both")
                if spatial_approved:
                    expect(page.locator("#spatial-bundle")).to_be_enabled()
                    with page.expect_download() as downloaded:page.locator("#spatial-bundle").click()
                    with zipfile.ZipFile(downloaded.value.path()) as archive:
                        assert set(archive.namelist())=={"mg4k-spatial-local-staging-bundle.json","pose-receipt.generated.json","unknown-mask.generated.bin"}
                        staging=json.loads(archive.read("mg4k-spatial-local-staging-bundle.json"))
                        archived_pose=json.loads(archive.read("pose-receipt.generated.json"))
                        unknown_mask=archive.read("unknown-mask.generated.bin")
                    assert staging["status"]=="LOCAL_ONLY_NOT_UPLOADED"
                    assert not staging["uploadAuthorized"] and not staging["handoffEligible"] and not staging["approvalRequested"]
                    assert staging["jobId"]==job_id and staging["revision"]==revision
                    assert staging["registrationRequest"]["scene"]["sha256"]==sha(scene.read_bytes())
                    assert staging["registrationRequest"]["protectionMask"]["sha256"]==sha(mask.read_bytes())
                    assert staging["registrationRequest"]["protectionReceipt"]["sha256"]==sha(proof.read_bytes())
                    assert staging["registrationRequest"]["uncertainty"]["sha256"]==sha(uncertainty.read_bytes())
                    assert staging["registrationRequest"]["unknownPixels"]==pose_receipt["pixelCounts"]["unknown"]
                    assert archived_pose==staging["generated"]["poseReceipt"]
                    assert len(unknown_mask)==pose_receipt["pixelCounts"]["total"]
                    assert unknown_mask.count(255)==pose_receipt["pixelCounts"]["unknown"]
                    assert set(unknown_mask)<=set((0,255))
                    assert sha(unknown_mask)==pose_receipt["bufferSha"]["unknown"]
                    assert staging["registrationRequest"]["unknownMask"]["sha256"]==sha(unknown_mask)
                    assert staging["generated"]["poseReceipt"]["bufferSha"]["rgba"]==pose_receipt["bufferSha"]["rgba"]
                    expect(page.locator("#spatial-status")).to_contain_text("Файлы не загружены")
                else:expect(page.locator("#spatial-bundle")).to_be_disabled()
            assert gates()==initial_gates
            if private_screenshot:panel.screenshot(path=str(private_screenshot))
            page.locator("#spatial-optical-center").click()
            optical=receipt()
            assert optical["requestedPose"]==dict(pose_receipt["requestedPose"],pivot=[0,0,0],translation=[0,0,0])
            assert optical["nativeDepthSensitivity"]["oneOrMore"]==0
            assert sum(optical["nativeDepthSensitivity"].values())==mask.read_bytes().count(255)
            assert frame("spatial-identity")==first and gates()==initial_gates
            # The fixed dock is intentionally preserved. Controls must remain
            # reachable at desktop and mobile using normal document scrolling.
            for viewport in ({"width":1440,"height":1080},{"width":390,"height":844}):
                page.set_viewport_size(viewport)
                for field in ("yaw","focal"):
                    slider=page.locator(f'[data-pose="{field}"]')
                    slider.evaluate("(el)=>el.scrollIntoView({block:'center'})")
                    # Scroll to the center of the *usable* document viewport,
                    # not to the center of the fixed action dock.
                    slider.evaluate("""(el)=>{const rect=el.getBoundingClientRect(),dock=document.getElementById('tech-control-dock').getBoundingClientRect();window.scrollBy(0,(rect.top+rect.bottom)/2-dock.top/2)}""")
                    page.wait_for_function("""(field)=>{const e=document.querySelector('[data-pose="'+field+'"]'),r=e.getBoundingClientRect(),dock=document.getElementById('tech-control-dock').getBoundingClientRect();const hit=document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2);return r.top>=0&&r.bottom<=dock.top&&hit===e}""",arg=field)
            page.set_viewport_size({"width":1440,"height":1080})
            previous=frame();page.locator("#spatial-overlay").select_option("none");page.wait_for_function("(old)=>document.getElementById('spatial-camera').toDataURL()!==old",arg=previous)
            page.locator("#spatial-overlay").select_option("both")
            page.locator("#spatial-reset").click()
            page.wait_for_function("(old)=>document.getElementById('spatial-camera').toDataURL()===old",arg=first,timeout=60000)
            # Revision invalidation clears local File objects and both frames.
            set_job(job_id,revision+1)
            expect(page.locator("#spatial-camera")).to_be_hidden();expect(page.locator("#spatial-identity")).to_be_hidden()
            assert page.locator("#spatial-source").evaluate("(e)=>e.files.length")==0
            expect(page.locator("#spatial-receipt")).to_be_disabled()
            open_panel();select_files()
            if ctx:
                page.locator("#spatial-load").click()
                expect(page.locator("#spatial-status")).to_contain_text("MASTER_MASK_RECEIPT_LINEAGE_HOLD",timeout=60000)
                expect(page.locator("#spatial-camera")).to_be_hidden()
            # A different source SHA (new context) must never be treated as
            # the previous image because it has the same width/height.
            set_job("other-local-fixture",source_hash="b"*64,technical_master_ready=False);open_panel();select_files();page.locator("#spatial-load").click()
            expect(page.locator("#spatial-status")).to_contain_text("HOLD",timeout=60000)
            expect(page.locator("#spatial-camera")).to_be_hidden()
            set_job(job_id,revision if ctx else 3);open_panel()
            badmeta=dict(json.loads(meta.read_text()));badmeta["width"]+=1
            select_files()
            page.locator("#spatial-mask-meta").set_input_files({"name":"bad.json","mimeType":"application/json","buffer":json.dumps(badmeta).encode()})
            page.locator("#spatial-load").click();expect(page.locator("#spatial-status")).to_contain_text("PROTECTION_LINEAGE_HOLD",timeout=60000)
            expect(page.locator("#spatial-camera")).to_be_hidden()
            # Mutated uncertainty with unchanged receipt must fail before rendering.
            if ctx:
                select_files()
                badrisk=bytearray(uncertainty.read_bytes());badrisk[0]=255-badrisk[0]
                page.locator("#spatial-uncertainty").set_input_files({"name":"bad.bin","mimeType":"application/octet-stream","buffer":bytes(badrisk)})
                page.locator("#spatial-load").click();expect(page.locator("#spatial-status")).to_contain_text("MASTER_MASK_RECEIPT_LINEAGE_HOLD",timeout=60000)
                expect(page.locator("#spatial-camera")).to_be_hidden()
            # Replay valid then close; no stale canvas after context removal.
            select_files();page.locator("#spatial-load").click();expect(page.locator("#spatial-status")).to_contain_text("REVIEW ONLY",timeout=60000)
            panel.locator("summary").click()
            expect(page.locator("#spatial-camera")).to_be_hidden()
            page.evaluate("()=>window.dispatchEvent(new CustomEvent('mg4k-spatial-context',{detail:{}}))")
            expect(panel).to_be_hidden()
            assert gates()==initial_gates
            assert not blocked[start:],f"Unexpected nonlocal/API requests after load: {blocked[start:]}"
            assert not errors,errors
            print(json.dumps({"result":"PASS","fixture":"private-real" if real else "synthetic","master_bundle":bool(ctx),"local_staging_bundle":spatial_approved,"width":scene_data["width"],"height":scene_data["height"],"source_sha":source_sha,"controls":10,"camera_changed":True,"identity_unchanged":True,"stale_revision_cleared":True,"invalid_source_and_native_mask_rejected":True,"approval_handoff_unchanged":True,"desktop_mobile_controls_hit_test":True,"network_requests_after_load":len(blocked[start:]),"page_errors":len(errors),"receipt_identity_counts":identity_receipt["pixelCounts"],"receipt_pose_counts":pose_receipt["pixelCounts"],"receipt_scene_sha":pose_receipt["sceneSha"],"receipt_pose_sha":pose_receipt["bufferSha"]["rgba"]},ensure_ascii=False))
            browser.close()
    finally:server.shutdown();server.server_close();thread.join(timeout=3)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--browser-executable");p.add_argument("--source");p.add_argument("--scene");p.add_argument("--mask");p.add_argument("--meta");p.add_argument("--private-screenshot");p.add_argument("--master-context");p.add_argument("--uncertainty");p.add_argument("--master-receipt")
    a=p.parse_args();files=[a.source,a.scene,a.mask,a.meta]
    if any(files) and not all(files):p.error("all four local files required")
    bundle=[a.master_context,a.uncertainty,a.master_receipt]
    if any(bundle) and (not all(bundle) or not all(files)):p.error("all three master artifacts plus four source files required")
    with tempfile.TemporaryDirectory() as td:
        if all(files):run(files,a.browser_executable,a.private_screenshot,True,bundle if all(bundle) else None)
        else:
            folder=Path(td);run(fixture(folder),a.browser_executable)
            master_dir=folder/"master";master_dir.mkdir()
            mf,mb=master_fixture(master_dir);run(mf,a.browser_executable,master_bundle=mb)
            bound_dir=folder/"bound";bound_dir.mkdir()
            bf,bb=bound_fixture(bound_dir);run_bound(bf,bb,a.browser_executable)

