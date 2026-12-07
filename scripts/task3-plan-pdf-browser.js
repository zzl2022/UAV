import assert from 'node:assert/strict';
import {mkdir,writeFile,readFile} from 'node:fs/promises';
import {spawn,execFileSync} from 'node:child_process';
import {once} from 'node:events';
import {createInterface} from 'node:readline';
import {join} from 'node:path';
import {preview} from 'vite';
import {chromium} from 'playwright-core';
import {openSceneMenu,closeSceneMenu} from './city_menu_helper.js';

const python=process.env.PLAN_EXPORT_PYTHON??(process.platform==='win32'?'.venv/Scripts/python.exe':'.venv/bin/python');
let api,browser,server;
try{
 let baseURL=process.env.APP_URL;
 if(!baseURL){
  api=spawn(python,['-u','-c',[
   'from http.server import ThreadingHTTPServer',
   'from backend.server import make_handler',
   'from backend.capabilities import CapabilityService',
   'from backend.sites import SiteService',
   'server=ThreadingHTTPServer(("127.0.0.1",0),make_handler(CapabilityService(),SiteService()))',
   'print(server.server_port,flush=True)',
   'server.serve_forever()',
  ].join('\n')],{windowsHide:true,stdio:['ignore','pipe','inherit']});
  const lines=createInterface({input:api.stdout});
  const [port]=await Promise.race([once(lines,'line'),once(api,'exit').then(()=>{throw Error('本机测试后端启动失败');})]);
  if(!/^\d+$/.test(port))throw Error('没有取得测试服务端口');
  const target='http://127.0.0.1:'+port;
  server=await preview({preview:{host:'127.0.0.1',port:0,proxy:{'/api':{target},'/api/export':{target},'/api/sites':{target}}}});
  baseURL=`http://127.0.0.1:${server.httpServer.address().port}`;
 }
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH??'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
 const errors=[],page=await browser.newPage({viewport:{width:1440,height:960}});
 page.on('pageerror',e=>{errors.push(e.message);console.error(e.message);});
 const unavailableOnly=process.argv.includes('--unavailable-only');
 const dir='artifacts/task3/plan-pdf-v2',onlyScene=process.argv.find(arg=>arg.startsWith('--scene='))?.split('=')[1];
 let checks={};
 if(!unavailableOnly){await mkdir(dir,{recursive:true});if(onlyScene)checks=JSON.parse(await readFile(join(dir,'checks.json'),'utf8'));}
 for(const [scene,spacing] of [['recon',500],['wuxi',400]]){
  if(onlyScene&&scene!==onlyScene)continue;
  await page.goto(`${baseURL}/?intro=0&demo=0`);
  await page.waitForFunction(()=>window.task3Diagnostics);
  if(scene!=='recon'){
   await openSceneMenu(page,'scene');await page.selectOption('#model-select',scene);
   await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&!document.querySelector('#model-select').disabled,scene,{timeout:120000});
   await closeSceneMenu(page);
  }
  await page.locator('#toggle-deployment').click();await page.locator('#ac8-deployment-menu [data-page=input]').click();
  await page.locator('#task3-scope-width').fill(scene==='recon'?'1500':'1600');
  await page.locator('#task3-scope-depth').fill(scene==='recon'?'1000':'1200');
  await page.locator('#task3-spacing').fill(String(spacing));await page.locator('[data-sub=generate]').click();
  const brief=page.locator('#task3-export-brief');assert.ok(await brief.isDisabled());
  await page.locator('#task3-run-side').click();
  console.log(scene,'等待当前运行快照');
  for(let step=0;step<20;step++){
   const finished=await page.waitForFunction(()=>window.task3Diagnostics?.ready&&!window.task3Diagnostics.busy||
    document.querySelector('#task3-status-side')?.dataset.tone==='error',null,{timeout:30000,polling:300})
    .then(()=>true,error=>{if(error.name==='TimeoutError')return false;throw error;});
   if(finished)break;
   console.log(scene,await page.locator('#task3-status-side').textContent());
  }
  if(!await page.evaluate(()=>window.task3Diagnostics.ready)){
   throw Error(await page.locator('#task3-status-side').innerText());
  }
  console.log(scene,'开始验证按钮');
  if(scene==='wuxi'){
   const alternate=await page.locator('#task3-plan').evaluate(select=>[...select.options].find(option=>option.value!==select.value)?.value);
   assert.ok(alternate,'第二张地图应具备可切换的方案');
   await page.locator('#task3-plan').selectOption(alternate,{force:true});
   await page.waitForFunction(id=>window.task3Diagnostics.planId===id,alternate);
  }
  if(process.argv.includes('--multi')){
   await page.locator('#ac8-deployment-menu [data-page="plans"]').evaluate(button=>button.click());
   await page.waitForTimeout(300);
   const boxes=page.locator('#task3-plans-table input[data-brief-plan-id]');
   const total=await boxes.count();
   for(let index=0;index<total;index++){
    await boxes.nth(index).evaluate(input=>{
     if(!input.checked){input.checked=true;input.dispatchEvent(new Event('change',{bubbles:true}));}
    });
   }
   await page.waitForFunction(count=>window.task3Diagnostics?.briefPlanIds?.length===count,total,{timeout:30000});
  }
  assert.equal(await page.locator('#task3-export-pdf').isHidden(),true,'方案生成页不应显示详细版PDF入口');
  assert.equal(await page.locator('#task3-export-brief').isHidden(),true,'方案生成页不应显示精简版PDF入口');
  await page.locator('#ac8-deployment-menu [data-page="plans"]').evaluate(button=>button.click());
  await page.waitForTimeout(400);
  const selectedPlanIds=await page.evaluate(()=>window.task3Diagnostics?.briefPlanIds??[]);
  assert.ok(selectedPlanIds.length>=1,'导出前应至少勾选一套方案');
  if(unavailableOnly){
   const downloads=[];
   page.on('download',file=>downloads.push(file.suggestedFilename()));
   await page.route('**/api/export/plan',route=>route.abort('connectionrefused'));
   for(const [id,version] of [['task3-export-pdf','integrated-v3.0'],['task3-export-brief','brief-v2.0']]){
    const [request]=await Promise.all([
     page.waitForRequest(req=>req.method()==='POST'&&req.url().endsWith('/api/export/plan')),
     page.locator('#'+id).click(),
    ]);
    assert.equal(request.postDataJSON().templateVersion,version);
    await page.waitForFunction(()=>document.querySelector('#task3-status-side').textContent.includes('无法连接后端排版服务')&&!document.querySelector('#task3-export-pdf').disabled);
   }
   assert.deepEqual(downloads,[]);
   console.log('两个正式按钮均显示服务连接错误，下载数为 0。');
   break;
  }
  for(const [id,kind] of [['task3-export-brief','brief'],['task3-export-pdf','full']]){
   const waiting=page.waitForEvent('download',{timeout:180000});
   waiting.catch(()=>{});
   const failure=page.waitForFunction(()=>document.querySelector('#task3-status-side')?.dataset.tone==='error',null,{timeout:180000})
    .then(()=>page.locator('#task3-status-side').innerText()).then(message=>{throw Error('界面导出失败：'+message);});
   failure.catch(()=>{});
   const [response]=await Promise.all([
    Promise.race([page.waitForResponse(r=>r.url().endsWith('/api/export/plan'),{timeout:180000}),failure]),
    page.locator('#'+id).click(),
   ]);
   const request=response.request().postDataJSON();
   if(!response.ok()){
    await writeFile(join(dir,`${scene}-${kind}-failed-request.json`),JSON.stringify(request,null,2));
    throw Error('导出失败 '+response.status()+' '+await response.text());
   }
   const file=await waiting;
   const path=join(dir,file.suggestedFilename());
   await file.saveAs(path);
   assert.deepEqual(request.selectedPlanIds,selectedPlanIds);
   assert.deepEqual(request.report.plans.map(plan=>plan.id),selectedPlanIds);
   assert.equal(response.headers()['x-plan-template'],request.templateVersion);
   const deviceIds=kind==='brief'?request.review.briefCoverageByPlan[selectedPlanIds[0]].deviceIds
    :request.report.plans[0].devices.map(device=>device.id);
   if(kind==='full'){
    assert.equal(request.review.deviceEvidence,undefined);
    assert.equal(request.review.platformViews,undefined);
   }
   const platformIds=[];
   await writeFile(join(dir,`${scene}-${kind}-request.json`),JSON.stringify(request,null,2));
   let checked;
   if(kind==='brief'){
    const checkOutput=execFileSync(python,['-X','utf8','-c',[
     'import json,sys',
     'from backend.plan_export.platform_payload import payload_from_platform',
     'from backend.plan_export.brief_content import verify_brief_pdf',
     'data=json.load(sys.stdin)',
     'ctx=payload_from_platform(data["request"])',
     'pages=verify_brief_pdf(data["path"],ctx)',
     'print(json.dumps({"pages":pages,"images":1+2*len(ctx["briefModules"]),"coverageImages":2*len(ctx["briefModules"]),"coverImages":1,"deviceIds":ctx["selectedPlanIds"]}))',
    ].join('\n')],{encoding:'utf8',input:JSON.stringify({request,path})});
    checked=JSON.parse(checkOutput.trim().split(/\r?\n/).at(-1));
   }else{
    const checkOutput=execFileSync(python,['-X','utf8','scripts/check_full_v3_pdf.py'],{
     encoding:'utf8',input:JSON.stringify({path,scene,kind,name:request.report.plans[0].name,
      runId:request.run.runId,sceneName:request.sceneName,deviceIds,selectedPlanIds:request.selectedPlanIds}),
    });
    checked=JSON.parse(checkOutput.trim().split(/\r?\n/).at(-1));
   }
   checks[scene]??={};checks[scene][kind]=checked;
   await writeFile(join(dir,'checks.json'),JSON.stringify(checks,null,2));
   console.log(scene,kind,path,JSON.stringify(checked));
  }
  await page.locator('#ac8-deployment-menu [data-page="input"]').evaluate(button=>button.click());
  await page.waitForTimeout(200);
  await page.locator('[data-sub=scope]').click();await page.locator('#task3-spacing').fill('700');await page.locator('[data-sub=generate]').click();assert.ok(await brief.isDisabled());
 }
 assert.deepEqual(errors,[]);
}finally{await browser?.close();await server?.close();api?.kill();}
