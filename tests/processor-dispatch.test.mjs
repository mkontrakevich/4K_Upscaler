import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createHash} from 'node:crypto';
import {acquireDispatchClaim, dispatchIdentity, recordDispatchIntent, readDispatchClaim, readDispatchIntent, validDispatchState, withinDispatchGrace} from '../src/processor_dispatch.mjs';
import {dispatchFailureDiagnostic} from '../src/processor_review_recovery.mjs';
import {frameTextMask,validMaskEncoding} from '../src/text_mask_transport.mjs';

const id='11111111-2222-4333-8444-555555555555';
const source=new TextEncoder().encode('local synthetic source only');
const digest=b=>createHash('sha256').update(b).digest('hex');
const build='result-persist-r11b',instance='primary-result-persist-r11b';
const now=()=>new Date().toISOString();
const job=()=>({id,source_sha256:digest(source),bytes:source.length,source_key:'source',filename:'synthetic.jpg',status:'queued',stage:'uploaded',mode:'generative'});
const clone=x=>JSON.parse(JSON.stringify(x));

class Bucket {
  objects=new Map();
  async put(key,value,options){
    assert.equal(options.onlyIf.get('If-None-Match'),'*');
    await new Promise(resolve=>setImmediate(resolve));
    if(this.objects.has(key))return null;
    this.objects.set(key,value);return {key};
  }
  async get(key){
    if(key==='source')return {arrayBuffer:async()=>source.buffer};
    const value=this.objects.get(key);
    return value?{json:async()=>JSON.parse(value)}:null;
  }
}
function harness({response,bodySource=source,failHealth=false,failClaim=false,failIntent=false}={}){
  const bucket=new Bucket(),calls={post:0,preflight:0,health:0,settle:0,writes:0};
  let stored=job(),recovered=null;
  const get=bucket.get.bind(bucket);bucket.get=async k=>k==='source'?{arrayBuffer:async()=>bodySource.buffer}:get(k);
  const put=bucket.put.bind(bucket);bucket.put=async (...a)=>{
    if((failClaim&&a[0].endsWith('claim.json'))||(failIntent&&a[0].endsWith('intent.json'))){
      await put(...a);throw Error('simulated lost R2 response');
    }
    return put(...a);
  };
  const env={TEMP_BUFFER_R7:bucket};
  const container={fetch:async req=>{
    calls.post++;
    assert.equal(req.method,'POST');
    assert.equal(req.headers.get('x-mg4k-source-sha256'),digest(source));
    assert.deepEqual(new Uint8Array(await req.arrayBuffer()),source);
    return response?await response():Response.json({id,build_id:build,status:'queued',stage:'container_job_received'});
  }};
  const scope={acquireDispatchClaim,dispatchIdentity,recordDispatchIntent,readDispatchClaim,readDispatchIntent,validDispatchState,withinDispatchGrace,dispatchFailureDiagnostic,
    frameTextMask,validMaskEncoding,now,CONTAINER_INSTANCE_NAME:instance,CONTAINER_BUILD_ID:build,
    readJob:async()=>clone(stored),writeJob:async(e,j)=>{calls.writes++;stored=clone(j)},settleBilling:async()=>{calls.settle++},
    providerCreditPreflight:async()=>{calls.preflight++;return{ok:true}},creditAllowsGeneration:c=>c.ok,
    ensureCloudProcessor:async()=>{calls.health++;if(failHealth)throw Error('container_build_mismatch');return container},
    applyContainerState:(j,s)=>Object.assign(j,{status:s.status,stage:s.stage}),
    sha256:async s=>digest(s),bytesToBase64url:()=>'',syncJobFromContainer:async(e,j)=>{recovered=j;return j}
  };
  // Exercise the actual Worker functions with only external bindings injected,
  // not a reimplementation of the orchestration; no paid or network calls.
  const worker=readFileSync(new URL('../src/worker.js',import.meta.url),'utf8');
  const code=worker.slice(worker.indexOf('async function dispatchJobToContainer('),worker.indexOf('async function syncJobFromContainer('));
  const dispatch=new Function(...Object.keys(scope),code+'\nreturn dispatchJobToContainer;')(...Object.values(scope));
  return {dispatch:j=>dispatch(env,j,'http://loopback'),bucket,calls,stored:()=>stored,recovered:()=>recovered};
}

test('simultaneous initial and polling calls acquire one durable claim and send exactly one POST',async()=>{
  const h=harness();
  const results=await Promise.all(Array.from({length:20},()=>h.dispatch(job())));
  assert.equal(h.calls.post,1);assert.equal(h.calls.health,1);assert.equal(h.calls.preflight,1);assert.equal(h.calls.settle,0);
  assert.equal(h.stored().container_dispatched,true);
  assert.equal(results.filter(x=>x.container).length,1);
  await h.dispatch(job());assert.equal(h.calls.post,1);
});
test('source SHA mismatch never starts processor or posts; only owner settles preflight',async()=>{
  const h=harness({bodySource:new Uint8Array(source.length)});
  await Promise.all([h.dispatch(job()),h.dispatch(job())]);
  assert.equal(h.calls.post,0);assert.equal(h.calls.health,0);assert.equal(h.calls.settle,1);
  assert.equal(h.stored().diagnostic_code,'PROCESSOR_SOURCE_UNAVAILABLE');
});
test('health mismatch is failed before POST and settles once',async()=>{
  const h=harness({failHealth:true});
  await Promise.all([h.dispatch(job()),h.dispatch(job())]);
  assert.equal(h.calls.post,0);assert.equal(h.calls.settle,1);
  assert.equal(h.stored().diagnostic_code,'PROCESSOR_HEALTH_MISMATCH');
});
test('malformed success response is uncertain and cannot refund or resubmit',async()=>{
  const h=harness({response:()=>new Response('<html>proxy page</html>',{status:200})});
  await h.dispatch(job());await h.dispatch(job());
  assert.equal(h.calls.post,1);assert.equal(h.calls.settle,0);
  assert.equal(h.stored().stage,'container_dispatch_confirmation');
  assert.equal(h.stored().diagnostic_code,'CONTAINER_DISPATCH_UNCERTAIN');
});
test('ambiguous R2 claim or intent write never sends a POST or settles as a free failure',async()=>{
  for(const flags of [{failClaim:true},{failIntent:true}]){
    const h=harness(flags);
    await h.dispatch(job());await h.dispatch(job());
    assert.equal(h.calls.post,0);assert.equal(h.calls.settle,0);
  }
});
test('stale KV without attempt recovers an exact durable start intent after grace, never resends',async()=>{
  const h=harness(),identity=dispatchIdentity(job(),instance);
  const at=new Date(Date.now()-180_000).toISOString();
  await acquireDispatchClaim(h.bucket,identity,at);await recordDispatchIntent(h.bucket,identity,at);
  const result=await h.dispatch(job());
  assert.equal(h.calls.post,0);assert.equal(h.calls.settle,0);
  assert.equal(h.recovered().container_dispatch_attempted_at,at);
  assert.equal(result.job.status,'processing');
  await assert.rejects(readDispatchIntent(h.bucket,{...identity,sourceSha:'f'.repeat(64)}),/lineage/);
});
test('strict start receipt and grace',()=>{
  assert.ok(validDispatchState({id,build_id:build,status:'queued'},id,build));
  assert.ok(!validDispatchState({id,build_id:build,status:'unknown'},id,build));
  assert.ok(!validDispatchState({id:'other',build_id:build,status:'queued'},id,build));
  assert.ok(withinDispatchGrace(new Date(Date.now()-1000).toISOString()));
  assert.ok(!withinDispatchGrace(new Date(Date.now()-180000).toISOString()));
});
test('404 or unavailable processor during unconfirmed POST never restarts, refunds or marks manual retry ready',async()=>{
  for(const disconnected of [false,true]){
    const attempted=new Date(Date.now()-600_000).toISOString();
    const j={...job(),status:'processing',stage:'container_dispatch_confirmation',container_dispatch_attempted_at:attempted};
    const worker=readFileSync(new URL('../src/worker.js',import.meta.url),'utf8');
    const begin=worker.indexOf('async function syncJobFromContainer(');
    const end=worker.indexOf('\nasync function ',begin+1);
    const deny=()=>{throw Error('unexpected mutation or start')};
    const bindings={processorContainerForJob:()=>({instanceName:instance,container:{fetch:async()=>{
      if(disconnected)throw Error('disconnected');
      return Response.json({error:'job_not_found'},{status:404});
    }}}),CONTAINER_INSTANCE_NAME:instance,ensureCloudProcessor:deny,dispatchJobToContainer:deny,writeJob:deny,withinDispatchGrace};
    const sync=new Function(...Object.keys(bindings),worker.slice(begin,end)+'\nreturn syncJobFromContainer;')(...Object.values(bindings));
    const result=await sync({},j,'http://loopback');
    assert.equal(result.stage,'container_dispatch_confirmation');assert.equal(result.status,'processing');assert.equal(result.manual_retry_required,false);
  }
});
test('capacity, configuration, and mask lineage have distinct sanitized preflight diagnostics',()=>{
  assert.equal(dispatchFailureDiagnostic('Maximum number of running container instances exceeded',false).code,'PROCESSOR_CAPACITY_HOLD');
  assert.equal(dispatchFailureDiagnostic('PROCESSOR_SHARED_SECRET is not configured.',false).code,'PROCESSOR_CONFIGURATION_HOLD');
  assert.equal(dispatchFailureDiagnostic('text_mask_artifact_lineage_failed',false).code,'PROCESSOR_TEXT_MASK_LINEAGE_HOLD');
  assert.equal(dispatchFailureDiagnostic('text_mask_artifact_lineage_failed',true).code,'CONTAINER_DISPATCH_UNCERTAIN');
});
