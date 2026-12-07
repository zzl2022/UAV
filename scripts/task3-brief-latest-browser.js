import assert from 'node:assert/strict';
import {mkdir,readdir,rm,writeFile} from 'node:fs/promises';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createServer as createNetServer} from 'node:net';
import {createServer} from 'vite';
import {launchIsolatedChromium} from './open_dev_browser.js';
import {openSceneMenu,closeSceneMenu} from './city_menu_helper.js';
import {planExportFilename,selectBriefDevicePair} from '../src/task3/plan-export-payload.js';
import {auditFleetSchedule} from '../src/task3/fleet-schedule.js';
import {TASK3_VERSION} from '../src/task3/constants.js';

const root=fileURLToPath(new URL('..',import.meta.url));
const dailyMode=process.argv.includes('--daily');
const dailyScene=process.env.TASK3_MAP_ID??'recon';
assert.ok(!dailyMode||['recon','wuxi'].includes(dailyScene),'日常 PDF 验收地图须为 recon 或 wuxi');
const configurations=dailyMode?[[dailyScene,Number(process.env.TASK3_SPACING??500),400]]:[['recon',500,400],['wuxi',400,500]];
const out=dailyMode?'artifacts/task3/brief-latest-daily':'artifacts/task3/brief-latest';
const expectationPath='artifacts/task3/brief-latest-daily.expected.json';
await rm(out,{recursive:true,force:true});
await mkdir(out,{recursive:true});
let server,browser,api;
const results=[];
const clock=(schedule,seconds)=>{
 const total=schedule.parameters.startMinute*60+seconds,day=Math.floor(total/86400),minute=Math.floor(total%86400/60);
 return `${day?'次日':''}${String(Math.floor(minute/60)).padStart(2,'0')}:${String(minute%60).padStart(2,'0')}`;
};
const repairResult=repair=>repair.status==='covered'&&repair.afterBlindCount===0?'当前采样盲点已消除':repair.status==='partial'?'部分补盲':repair.status;
async function startCurrentApi(){
 const port=await new Promise((resolve,reject)=>{const probe=createNetServer();probe.once('error',reject);probe.listen(0,'127.0.0.1',()=>{const value=probe.address().port;probe.close(error=>error?reject(error):resolve(value));});});
 const python=fileURLToPath(new URL(process.platform==='win32'?'../.venv/Scripts/python.exe':'../.venv/bin/python',import.meta.url));
 const child=spawn(python,['-u','backend/server.py','--port',String(port)],{cwd:root,env:{...process.env,PYTHONIOENCODING:'utf8'},stdio:['ignore','pipe','pipe']});
 let log='',startupError=null;child.on('error',error=>{startupError=error;});
 for(const stream of [child.stdout,child.stderr])stream.on('data',chunk=>{log=(log+chunk.toString()).slice(-8000);});
 const url=`http://127.0.0.1:${port}`,deadline=Date.now()+45000;
 while(Date.now()<deadline){
  if(startupError)throw startupError;
  if(child.exitCode!==null||child.signalCode!==null)throw Error(`当前源码后端提前退出：${log}`);
  try{const response=await fetch(url+'/api/export/plan/health',{signal:AbortSignal.timeout(1500)});if(response.ok){const health=await response.json();if(health.ok)return {child,url,log:()=>log};}}catch{}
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
 for(const [scene,spacing,alternateSpacing] of configurations){
  let downloaded=null,dailyEvidence=null;
  for(const currentSpacing of [spacing,alternateSpacing]){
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
   await page.locator('#task3-scope-width').fill(scene==='recon'?'1500':'1600');
   await page.locator('#task3-scope-depth').fill(scene==='recon'?'1000':'1200');
   await page.locator('#task3-spacing').fill(String(currentSpacing));
   await page.locator('[data-sub=generate]').click();
   assert.equal(await page.locator('#task3-export-brief').isDisabled(),true);
   await page.locator('#task3-run-side').click();
   await page.waitForFunction(()=>window.task3Diagnostics?.ready&&!window.task3Diagnostics.busy||
    document.querySelector('#task3-status-side')?.dataset.tone==='error',null,{timeout:300000,polling:300});
   if(!await page.evaluate(()=>window.task3Diagnostics?.ready))throw Error(await page.locator('#task3-status-side').innerText());
   if(dailyMode){
    if(await page.evaluate(()=>window.__ac8DeploymentMenu.isDetail()))await page.locator('#ac8-deployment-menu .ac8-hud-back').click();
    await page.locator('#ac8-deployment-menu [data-page=blindspots]').click();await page.locator('[data-sub=mobile]').click();
    const before=await page.evaluate(()=>({planId:window.task3Diagnostics.planId,runId:window.__task3Run.runId,conditionId:window.task3Diagnostics.condition,blind:window.task3Diagnostics.blindStats.total}));
    assert.ok(before.blind>0,`${scene} 日常 PDF 工况必须有真实待补盲点`);
    await page.locator('#task3-mobile-repair').check();
    await page.waitForFunction(identity=>{const repair=window.__task3Report?.mobileRepair;return !window.task3Diagnostics.busy&&document.querySelector('#task3-mobile-repair').checked&&repair?.basePlanId===identity.planId&&repair?.conditionId===identity.conditionId;},before,{timeout:300000});
    const repair=await page.evaluate(()=>structuredClone(window.__task3Report.mobileRepair));
    assert.ok(['covered','partial'].includes(repair.status),'常规移动补盲必须形成真实结果');
    assert.ok(repair.addedDeviceCount>0&&repair.selected.length===repair.addedDeviceCount,'必须实际新增经复核的警车设备');
    assert.ok(repair.beforeBlindCount===before.blind&&repair.afterBlindCount<repair.beforeBlindCount,'补盲前后盲点必须来自真实运行且确有改善');
    await page.locator('#task3-daily-toggle').click();await page.getByLabel('可用警车数量 / 辆').fill('1');
    await page.waitForFunction(identity=>{const schedule=window.__task3FleetSchedule,d=window.task3Diagnostics.fleetSchedule;return schedule&&['scheduled','partial'].includes(schedule.status)&&schedule.usedVehicleCount>0&&schedule.identity.runId===identity.runId&&schedule.identity.planId===identity.planId&&schedule.identity.conditionId===identity.conditionId&&!d.workers.baseline&&!d.workers.solve;},before,{timeout:300000});
    const schedule=await page.evaluate(()=>structuredClone(window.__task3FleetSchedule));
    assert.deepEqual(auditFleetSchedule(schedule),[]);assert.ok(schedule.vehicles.every(vehicle=>vehicle.events.length>0));
    assert.equal(await page.locator('.fleet-timetable tbody tr').count(),schedule.vehicles.reduce((sum,vehicle)=>sum+vehicle.events.length,0));
    dailyEvidence={repair,schedule};
   }
   if(await page.evaluate(()=>window.__ac8DeploymentMenu.isDetail()))await page.locator('#ac8-deployment-menu .ac8-hud-back').click();
   await page.locator('#ac8-deployment-menu [data-page=plans]').click();
   const activePlanId=await page.evaluate(()=>window.task3Diagnostics.planId);
   const planIds=dailyMode?[activePlanId]:await page.locator('#task3-plan').evaluate(select=>[...select.options].map(option=>option.value));
   for(const planId of planIds){
    if(await page.locator('#task3-plan').inputValue()!==planId){
     await page.locator('#task3-plan').selectOption(planId);await page.waitForFunction(id=>window.task3Diagnostics.planId===id,planId);
    }
    for(const checkbox of await page.locator('[data-brief-plan-id]').all())await checkbox.setChecked(await checkbox.getAttribute('data-brief-plan-id')===planId);
    assert.equal(await page.locator('#task3-export-brief').isDisabled(),false,'单方案勾选后精简版按钮必须可用');
    let exportRequest=null;
    const onRequest=request=>{if(request.method()==='POST'&&request.url().endsWith('/api/export/plan'))exportRequest=request;};
    page.on('request',onRequest);
    const waiting=page.waitForEvent('download',{timeout:180000});waiting.catch(()=>{});
    const failure=page.waitForFunction(()=>document.querySelector('#task3-status-side')?.dataset.tone==='error',null,{timeout:180000})
     .then(()=>page.locator('#task3-status-side').innerText());
    try{
     const outcome=await Promise.race([
      waiting.then(file=>({file})),failure.then(message=>({message})),
      page.locator('#task3-export-brief').click().then(()=>new Promise(()=>{})),
     ]);
     if(outcome.message){
      if(exportRequest){const payload=exportRequest.postDataJSON();console.error('导出身份诊断',JSON.stringify({expected:dailyEvidence?.schedule.identity??null,exported:payload.review?.daily?.identity??null,request:{runId:payload.run?.runId,planId:payload.activePlanId,conditionId:payload.conditionId,reportPlanId:payload.report?.plans?.[0]?.id}}));}
      if(/合法设备对|至少两台/.test(outcome.message))continue;throw Error(outcome.message);
     }
     assert.ok(exportRequest,'实际下载必须来自后端导出请求');
     const request=exportRequest.postDataJSON(),coverage=request.review.briefCoverageByPlan[planId];
     assert.equal(request.kind,'brief');assert.equal(request.activePlanId,planId);assert.deepEqual(request.selectedPlanIds,[planId]);
     assert.equal(coverage.deviceIds.length,2);assert.equal(coverage.sampleCount,request.report.sampling.samples.length);
     for(const id of coverage.deviceIds)assert.equal(coverage.masks[id].length,coverage.sampleCount);
     const selected=selectBriefDevicePair(request.report.plans[0],request.report.sampling.bounds.core);
     assert.deepEqual(coverage.deviceIds,selected.deviceIds,'前端请求必须采用确定性设备对');
     if(dailyMode){
      const daily=request.review.daily,expected=dailyEvidence.schedule,repair=request.report.plans[0].derivation;
      assert.ok(daily&&['scheduled','partial'].includes(daily.status)&&daily.vehicles.length>0,'切换导出页后必须保留有效日常排班');
      assert.deepEqual(daily.identity,expected.identity);assert.equal(daily.usedVehicleCount,expected.usedVehicleCount);
      assert.deepEqual(daily.vehicles,expected.vehicles,'导出请求必须逐车逐事件使用刚生成的真实排班');
      for(const key of ['conditionId','beforeBlindCount','addedDeviceCount','afterBlindCount','status'])assert.deepEqual(repair[key],dailyEvidence.repair[key],`表3输入 ${key} 必须来自本次补盲`);
     }else assert.equal(request.review.daily,null,'无日常对照不得混入排班');
     const filename=planExportFilename({sceneName:request.sceneName,kind:'brief',plans:request.report.plans});
     assert.equal(outcome.file.suggestedFilename(),filename);
     const path=join(out,filename);await outcome.file.saveAs(path);
     await mkdir(out+'-requests',{recursive:true});
     await writeFile(join(out+'-requests',filename+'.json'),JSON.stringify(request));
     downloaded={scene,spacing:currentSpacing,planId,deviceIds:selected.deviceIds,angleDeg:selected.angleDeg,filename,path};
     break;
    }finally{page.off('request',onRequest);}
   }
   if(downloaded)break;
  }
  assert.ok(downloaded,`${scene} 在两组真实参数及全部已生成方案中均无合法设备对`);
  if(dailyMode){
   const {repair,schedule}=dailyEvidence;
   const scheduleRows=schedule.vehicles.flatMap(vehicle=>vehicle.events.map(event=>{
    const dwell=event.kind==='dwell',target=dwell?event.siteId:`${event.fromSiteId}→${event.toSiteId}`;
    return [vehicle.id,clock(schedule,event.startSecond),clock(schedule,event.endSecond),dwell?'停留':'转移',target,String(dwell?event.blindSampleIds.length:0)];
   }));
   await writeFile(expectationPath,JSON.stringify({filename:downloaded.filename,scene,runId:schedule.identity.runId,planId:schedule.identity.planId,conditionId:schedule.identity.conditionId,repairRow:[repair.conditionId,String(repair.beforeBlindCount),String(repair.addedDeviceCount),String(repair.afterBlindCount),repairResult(repair)],scheduleRows},null,2));
  }
  results.push(downloaded);console.log(JSON.stringify({...downloaded,mobileRepair:dailyEvidence?{before:dailyEvidence.repair.beforeBlindCount,after:dailyEvidence.repair.afterBlindCount,added:dailyEvidence.repair.addedDeviceCount}:null,dailyVehicles:dailyEvidence?.schedule.usedVehicleCount??0}));
 }
 assert.deepEqual(pageErrors,[],'浏览器不得出现 pageerror');
 const files=(await readdir(out)).sort(),expected=results.map(result=>result.filename).sort();
 assert.deepEqual(files,expected,`${out} 只能包含实际下载的 PDF`);
 console.log(JSON.stringify({ok:true,mode:dailyMode?'daily':'no-daily-control',baseURL,apiURL:api?.url??'由明确 APP_URL 实例提供',files:results,pageErrors},null,2));
}finally{
 if(browser)await browser.close();await server?.close();
 if(api&&api.child.exitCode===null&&api.child.signalCode===null){const exited=new Promise(resolve=>api.child.once('exit',resolve));api.child.kill();await exited;}
}
