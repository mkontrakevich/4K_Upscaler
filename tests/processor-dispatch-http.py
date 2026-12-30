"""Real loopback HTTP admission/regression, with paid pipeline disabled."""
import base64, hashlib, http.client, io, json, os, socket, sys, tempfile, threading, time, types, unittest, uuid, zlib
from pathlib import Path
from PIL import Image
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

class DispatchHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        os.environ["MG4K_JOBS_ROOT"]=cls.tmp.name+"/jobs"
        os.environ["MG4K_EDITORIAL_TECH_ROOT"]=cls.tmp.name+"/editorial"
        os.environ["MG4K_CONTAINER_BUILD_ID"]="result-persist-r11b"
        # This test cannot execute the bridge, even if an accidental path calls it.
        bridge=types.ModuleType("cloudflare_bridge")
        def deny(name): raise AssertionError("Paid bridge forbidden: "+name)
        bridge.__getattr__=deny
        sys.modules["cloudflare_bridge"]=bridge
        import cloud_processor_service as svc
        cls.svc=svc;cls.received=[]
        def fake_process(job_id):
            cls.received.append(job_id)
            svc._set_state(job_id,status="failed",stage="test_terminal_no_generation")
        svc._process_job=fake_process
        cls.server=svc.ThreadingHTTPServer(("127.0.0.1",0),svc.ProcessorHandler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.port=cls.server.server_port
        buf=io.BytesIO()
        Image.new("RGB",(1024,256),(70,100,130)).save(buf,format="PNG")
        cls.source=buf.getvalue()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join();cls.tmp.cleanup()
    def headers(self,source=None):
        source=source if source is not None else self.source
        return {"Content-Type":"image/png","x-mg4k-source-size":str(len(source)),
            "x-mg4k-source-sha256":hashlib.sha256(source).hexdigest(),
            "x-mg4k-filename":"synthetic.png","x-mg4k-mode":"generative"}
    def request(self,id,body,headers):
        c=http.client.HTTPConnection("127.0.0.1",self.port,timeout=10)
        try:
            c.request("POST",f"/jobs/{id}/start",body=body,headers=headers)
            r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def wait_terminal(self,id):
        deadline=time.monotonic()+3
        while time.monotonic()<deadline:
            state=self.svc._public_state(id)
            if state and state["stage"]=="test_terminal_no_generation":return
            time.sleep(.01)
        self.fail("runner did not execute")
    def test_exact_native_mask_http_admission(self):
        id=str(uuid.uuid4());mask=np.random.default_rng(42).integers(0,2,(256,1024),dtype=np.uint8)
        entry=dict(w=1024,h=256,b=base64.b64encode(np.packbits(mask).tobytes()).decode())
        prefix=base64.b64encode(zlib.compress(json.dumps([entry]).encode()))
        self.assertGreater(len(prefix),6000)
        h=self.headers();h.update({"x-mg4k-mode":"selective_text_lock","x-mg4k-text-regions":"[[0,0,10000,10000]]",
            "x-mg4k-mask-transport":"source-prefix-v1","x-mg4k-mask-size":str(len(prefix)),"x-mg4k-mask-sha256":hashlib.sha256(prefix).hexdigest()})
        status,_=self.request(id,prefix+self.source,h);self.assertEqual(status,202)
        self.wait_terminal(id)
        state=self.svc._JOBS[id]
        self.assertEqual(Path(state["source_path"]).read_bytes(),self.source)
        [decoded]=self.svc.decode_text_masks(state["text_mask"],[[0,0,10000,10000]])
        self.assertTrue(np.array_equal(np.asarray(decoded)>0,mask>0))
        self.assertEqual(self.received.count(id),1)
    def test_concurrent_upload_and_terminal_replay(self):
        id=str(uuid.uuid4());h=self.headers()
        # First request sends headers but deliberately stalls mid-body.
        c=socket.create_connection(("127.0.0.1",self.port),timeout=10)
        try:
            headers="".join(f"{k}: {v}\r\n" for k,v in h.items())
            c.sendall((f"POST /jobs/{id}/start HTTP/1.1\r\nHost: localhost\r\nContent-Length: {len(self.source)}\r\n"+headers+"\r\n").encode()+self.source[:10])
            deadline=time.monotonic()+3
            while id not in self.svc._STARTING and time.monotonic()<deadline:time.sleep(.01)
            self.assertIn(id,self.svc._STARTING)
            status,payload=self.request(id,self.source,h)
            self.assertEqual((status,payload["error"]),(409,"job_admission_already_exists"))
            c.sendall(self.source[10:]);resp=http.client.HTTPResponse(c);resp.begin();self.assertEqual(resp.status,202);resp.read()
        finally:c.close()
        self.wait_terminal(id)
        status,payload=self.request(id,self.source,h)
        self.assertEqual((status,payload["status"]),(200,"failed"))
        status,payload=self.request(id,b"other",self.headers(b"other"))
        self.assertEqual((status,payload["error"]),(409,"job_source_mismatch"))
        self.assertEqual(self.received.count(id),1)
        self.assertEqual(Path(self.svc._JOBS[id]["source_path"]).read_bytes(),self.source)
        # Simulate the in-memory state being lost but local admission persisting.
        with self.svc._STATE_LOCK:self.svc._JOBS.pop(id)
        status,payload=self.request(id,self.source,h)
        self.assertEqual((status,payload["error"]),(409,"job_admission_already_exists"))
        self.assertEqual(self.received.count(id),1)
    def test_mismatch_and_missing_hash_reject_before_runner(self):
        for _ in range(12):
            id=str(uuid.uuid4());h=self.headers();h["x-mg4k-source-sha256"]="f"*64
            self.assertEqual(self.request(id,self.source,h)[0],409)
            self.assertNotIn(id,self.svc._JOBS);self.assertNotIn(id,self.received)
            # Cleanup is part of the HTTP admission contract: once the error
            # response is observable no partial source may remain on disk.
            self.assertFalse(list((Path(self.tmp.name)/"jobs"/id).rglob("*.upload-partial")))
        h=self.headers();del h["x-mg4k-source-sha256"]
        self.assertEqual(self.request(id,self.source,h)[0],400)
        self.assertNotIn(id,self.received)
if __name__=="__main__":unittest.main()

