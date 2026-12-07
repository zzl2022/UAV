import assert from 'node:assert/strict';
import {execFileSync,spawn} from 'node:child_process';
import {mkdir,readdir,rm,writeFile} from 'node:fs/promises';
import {createServer as createNetServer} from 'node:net';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {createServer} from 'vite';
import {openSceneMenu,closeSceneMenu} from './city_menu_helper.js';
import {launchIsolatedChromium} from './open_dev_browser.js';
import {briefDocumentTitle,briefPlanDisplayName,planExportFilename,selectBriefDevicePair} from '../src/task3/plan-export-payload.js';
import {TASK3_VERSION} from '../src/task3/constants.js';

const root=fileURLToPath(new URL('..',import.meta.url));
const out=join(root,'artifacts','task3','brief-modular');
const scene=process.env.TASK3_MAP_ID??'recon';
const labels=['1-plan','2-plans','3-plans'];
await mkdir(out,{recursive:true});
for(const label of labels)await rm(join(out,label),{recursive:true,force:true});
let server,browser,api;

async function startCurrentApi(){
 const port=await new Promise((resolve,reject)=>{const probe=createNetServer();probe.once('error',reject);probe.listen(0,'127.0.0.1',()=>{const value=probe.address().port;probe.close(error=>error?reject(error):resolve(value));});});
 const python=fileURLToPath(new URL(process.platform==='win32'?'../.venv/Scripts/python.exe':'../.venv/bin/python',import.meta.url));
 const child=spawn(python,['-u','backend/server.py','--port',String(port)],{cwd:root,env:{...process.env,PYTHONIOENCODING:'utf8'},stdio:['ignore','pipe','pipe']});
 let log='',startupError=null;child.on('error',error=>{startupError=error;});
 for(const stream of [child.stdout,child.stderr])stream.on('data',chunk=>{log=(log+chunk.toString()).slice(-12000);});
 const url=`http://127.0.0.1:${port}`,deadline=Date.now()+45000;
 while(Date.now()<deadline){
  if(startupError)throw startupError;
  if(child.exitCode!==null||child.signalCode!==null)throw Error(`当前源码后端提前退出：${log}`);
  try{const response=await fetch(url+'/api/export/plan/health',{signal:AbortSignal.timeout(1500)});if(response.ok){const health=await response.json();assert.equal(health.templateVersions.brief,'brief-v2.0');if(health.ok)return {child,url,log:()=>log};}}catch{}
  await new Promise(resolve=>setTimeout(resolve,200));
 }
 child.kill();throw Error(`当前源码后端启动超时：${log}`);
}

try{
 if(!process.env.APP_URL){
  api=await startCurrentApi();process.env.CAPABILITY_API_URL=api.url;
  server=await createServer({root,server:{host:'127.0.0.1',port:0},logLevel:'error'});await server.listen();
 }
 const baseURL=process.env.APP_URL?.replace(/\/$/,'')??`http://127.0.0.1:${server.httpServer.address().port}`;
 browser=await launchIsolatedChromium({headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']});
 const page=await browser.newPage({viewport:{width:1440,height:960}}),pageErrors=[];
 page.on('pageerror',error=>pageErrors.push(error.message));
 await page.goto(`${baseURL}/?intro=0&demo=0`);
 await page.waitForFunction(()=>window.task3Diagnostics,null,{timeout:120000});
 assert.equal(await page.evaluate(()=>window.task3Diagnostics.version),TASK3_VERSION,'APP_URL 必须提供当前源码版本');
 if(scene!=='recon'){
  await openSceneMenu(page,'scene');await page.selectOption('#model-select',scene);
  await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&!document.querySelector('#model-select').disabled,scene,{timeout:120000});
  await closeSceneMenu(page);
 }
 await page.locator('#toggle-deployment').click();
 await page.locator('#ac8-deployment-menu [data-page=input]').click();
 await page.locator('#task3-scope-width').fill(process.env.TASK3_SCOPE_WIDTH??(scene==='recon'?'1500':'1600'));
 await page.locator('#task3-scope-depth').fill(process.env.TASK3_SCOPE_DEPTH??(scene==='recon'?'1000':'1200'));
 await page.locator('#task3-spacing').fill(process.env.TASK3_SPACING??(scene==='recon'?'500':'400'));
 await page.locator('[data-sub=generate]').click();
 await page.locator('#task3-run-side').click();
 await page.waitForFunction(()=>window.task3Diagnostics?.ready&&!window.task3Diagnostics.busy||document.querySelector('#task3-status-side')?.dataset.tone==='error',null,{timeout:300000,polling:300});
 if(!await page.evaluate(()=>window.task3Diagnostics?.ready))throw Error(await page.locator('#task3-status-side').innerText());
 if(await page.evaluate(()=>window.__ac8DeploymentMenu.isDetail()))await page.locator('#ac8-deployment-menu .ac8-hud-back').click();
 await page.locator('#ac8-deployment-menu [data-page=plans]').click();
 const boxes=await page.locator('[data-brief-plan-id]').all();
 const planIds=[];
 for(const box of boxes)planIds.push(await box.getAttribute('data-brief-plan-id'));
 assert.equal(planIds.length,3,'平台 fixture 必须实际生成经济型、均衡型、增强型三套方案');
 const active=await page.locator('#task3-plan').inputValue();
 assert.deepEqual(await page.locator('[data-brief-plan-id]:checked').evaluateAll(items=>items.map(item=>item.dataset.briefPlanId)),[active],'新报告只默认勾选当前方案');
 const alternate=planIds.find(id=>id!==active);
 await page.locator(`[data-brief-plan-id="${alternate}"]`).check();
 const retained=await page.locator('[data-brief-plan-id]:checked').evaluateAll(items=>items.map(item=>item.dataset.briefPlanId));
 await page.locator('#task3-plan').selectOption(alternate);
 await page.waitForFunction(id=>window.task3Diagnostics.planId===id,alternate);
 assert.deepEqual(await page.locator('[data-brief-plan-id]:checked').evaluateAll(items=>items.map(item=>item.dataset.briefPlanId)),retained,'切换当前方案和重渲染不得丢失勾选');
 for(const box of await page.locator('[data-brief-plan-id]').all())await box.uncheck();
 assert.equal(await page.locator('#task3-export-brief').isDisabled(),true);
 assert.match(await page.locator('#task3-brief-selection-status').innerText(),/至少勾选/);
 assert.equal(await page.locator('#task3-export-pdf').isDisabled(),true,'完整版与精简版都按方案对比表勾选，零勾选时同时禁用');

 const manifest={scene,baseURL,cases:[]};
 for(let count=1;count<=3;count++){
  const selectedIds=planIds.slice(0,count);
  for(const box of await page.locator('[data-brief-plan-id]').all())await box.setChecked(selectedIds.includes(await box.getAttribute('data-brief-plan-id')));
  assert.equal(await page.locator('#task3-export-brief').isDisabled(),false);
  const responsePromise=page.waitForResponse(response=>response.url().endsWith('/api/export/plan')&&response.request().method()==='POST',{timeout:300000});
  const downloadPromise=page.waitForEvent('download',{timeout:300000});downloadPromise.catch(()=>{});
  await page.locator('#task3-export-brief').click();
  const response=await responsePromise,request=response.request().postDataJSON();
  if(!response.ok())throw Error(`精简版 ${count} 方案导出失败 ${response.status()}：${await response.text()}`);
  assert.equal(request.templateVersion,'brief-v2.0');
  assert.deepEqual(request.selectedPlanIds,selectedIds,'后端请求顺序必须与方案对比表一致');
  assert.deepEqual(request.report.plans.map(plan=>plan.id),selectedIds);
  assert.deepEqual(Object.keys(request.review.briefCoverageByPlan),selectedIds);
  const expectedTitle=briefDocumentTitle(request.sceneName,request.report.plans);
  const expectedFilename=planExportFilename({sceneName:request.sceneName,kind:'brief',plans:request.report.plans});
  const modules=[];
  for(const modulePlan of request.report.plans){
   const coverage=request.review.briefCoverageByPlan[modulePlan.id];
   const selected=selectBriefDevicePair(modulePlan,request.report.sampling.bounds.core);
   assert.equal(coverage.planId,modulePlan.id);
   assert.equal(coverage.runId,request.run.runId);
   assert.equal(coverage.conditionId,request.conditionId);
   assert.deepEqual(coverage.deviceIds,selected.deviceIds,'每方案必须独立采用确定性合法设备对');
   assert.equal(coverage.sampleCount,request.report.sampling.samples.length);
   for(const id of selected.deviceIds)assert.equal(coverage.masks[id].length,coverage.sampleCount,'不得伪造或缩短真实掩膜');
   const rays=coverage.rays;
   assert.ok(rays&&rays.method.includes('query.trace')&&rays.method.includes('evaluate'),'连续覆盖必须复用 query.trace/evaluate');
   assert.equal(rays.angularStepDeg,1.8);assert.ok(rays.radialStepM>=10&&rays.radialStepM<=25);
   assert.deepEqual(Object.keys(rays.devices).sort(),[...selected.deviceIds].sort());
   for(const id of selected.deviceIds){
    const meta=rays.devices[id],sampleAgls=new Set(request.report.sampling.samples.map(sample=>sample.agl));
    assert.equal(meta.deviceId,id);assert.ok(meta.rays.length>0&&meta.rays.length<=400);
    assert.ok(sampleAgls.has(meta.heightM),'图题高度层必须来自当前真实采样层');
    assert.ok(meta.rays.some(ray=>Array.isArray(ray.segments)&&ray.segments.length),`设备 ${id} 连续区间为空`);
    for(const ray of meta.rays)for(const [start,end] of ray.segments)
     assert.ok(start>=0&&start<end&&end<=meta.maxRangeM+.1,'连续区间必须有序且不越界');
   }
   console.log(JSON.stringify({planId:modulePlan.id,radial:{elapsedMs:rays.elapsedMs,evaluationCount:rays.evaluationCount,rayCount:rays.rayCount,heightM:rays.heightM,radialStepM:rays.radialStepM,angularStepDeg:rays.angularStepDeg}}));
   modules.push({id:modulePlan.id,name:briefPlanDisplayName(modulePlan),deviceIds:selected.deviceIds});
  }
  const file=await downloadPromise;
  assert.equal(file.suggestedFilename(),expectedFilename);
  const directory=join(out,labels[count-1]);await mkdir(directory,{recursive:true});
  const path=join(directory,expectedFilename);await file.saveAs(path);
  assert.deepEqual(await readdir(directory),[expectedFilename],'每个下载目录只能包含本次预期 PDF');
  await mkdir(join(out,'requests'),{recursive:true});
  const requestPath=join('requests',`${count}-plans.json`);
  await writeFile(join(out,requestPath),JSON.stringify(request));
  manifest.cases.push({count,selectedIds,title:expectedTitle,filename:expectedFilename,path:join(labels[count-1],expectedFilename),requestPath,sceneName:request.sceneName,runId:request.run.runId,conditionId:request.conditionId,modules});
  console.log(JSON.stringify({count,title:expectedTitle,path}));
 }
 assert.deepEqual(pageErrors,[],'浏览器不得出现 pageerror');
 await writeFile(join(out,'expected.json'),JSON.stringify(manifest,null,2));
 const python=fileURLToPath(new URL(process.platform==='win32'?'../.venv/Scripts/python.exe':'../.venv/bin/python',import.meta.url));
 const checked=execFileSync(python,['-X','utf8','scripts/check_brief_modular.py'],{cwd:root,encoding:'utf8'});
 console.log(checked);
 console.log(JSON.stringify({ok:true,scene,baseURL,apiURL:api?.url??'由明确 APP_URL 实例提供',pageErrors},null,2));
}finally{
 if(browser)await browser.close();await server?.close();
 if(api&&api.child.exitCode===null&&api.child.signalCode===null){const exited=new Promise(resolve=>api.child.once('exit',resolve));api.child.kill();await exited;}
}
