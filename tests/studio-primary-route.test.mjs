import test from "node:test";
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";
const main=readFileSync("site/index.html","utf8");
const shell=readFileSync("site/unified-workflow.js","utf8");
const mainExpr=main.match(/const STUDIO_PATH=(.*);/)[1];
const shellExpr=shell.match(/^if\(!\((.*)\)\)return;$/m)[1];
for(const [pathname,search,want] of [["/","",true],["/studio","",true],["/studio/","",true],["/","?mode=generative",false],["/","?editorial_import=example",false],["/index.html","?unified=1",true],["/index.html","",false]]){
 test(pathname+search,()=>{for(const exp of [mainExpr,shellExpr])assert.equal(vm.runInNewContext(exp,{location:{pathname,search},URLSearchParams}),want);});
}
test("reserve link and gated handoff retained",()=>{assert.match(shell,/old.href="\/\?mode=generative"/);assert.match(main,/MG4KStudioSourceAllowed/);assert.match(shell,/data.stage!=="MG4K_MASTER_IMPORTED"/);});
