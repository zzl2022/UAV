import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {mkdir} from 'node:fs/promises';
import {createServer as createNetServer} from 'node:net';
import {fileURLToPath} from 'node:url';
import {chromium} from 'playwright-core';
import {createServer,preview} from 'vite';
import {auditFleetSchedule,recalculateFleetSchedule,fleetScheduleAt} from '../src/task3/fleet-schedule.js';
import {TASK3_VERSION} from '../src/task3/constants.js';
import {openSceneMenu,closeSceneMenu} from './city_menu_helper.js';

const root=fileURLToPath(new URL('..',import.meta.url));
const sceneId=process.env.TASK3_MAP_ID??'recon';
assert.ok(['recon','wuxi'].includes(sceneId),'车队验收地图须为 recon 或 wuxi');
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH??'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
 args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const page=await browser.newPage({viewport:{width:1500,height:1000},reducedMotion:'reduce'}),errors=[];
page.on('pageerror',e=>errors.push(e.message));
const timeout=300000;
let server,api;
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
  try{const response=await fetch(url+'/api/export/plan/health',{signal:AbortSignal.timeout(1500)});if(response.ok)return {child,url,log:()=>log};}catch{}
  await new Promise(resolve=>setTimeout(resolve,200));
 }
 child.kill();throw Error(`当前源码后端启动超时：${log}`);
}
try{
 let url=process.env.APP_URL?.replace(/\/$/,'');
 if(!url){
  api=await startCurrentApi();process.env.CAPABILITY_API_URL=api.url;
  if(process.argv.includes('--preview'))server=await preview({root,preview:{host:'127.0.0.1',port:0}});
  else{server=await createServer({root,server:{host:'127.0.0.1',port:0,hmr:false},logLevel:'error'});await server.listen();}
  url='http://127.0.0.1:'+server.httpServer.address().port;
 }
 await page.goto(url+'/?intro=0&demo=0');
 await page.waitForFunction(()=>window.task3Diagnostics,null,{timeout});
 assert.equal(await page.evaluate(()=>window.task3Diagnostics.version),TASK3_VERSION,'APP_URL 必须提供当前源码版本');
 if(sceneId!=='recon'){
  await openSceneMenu(page,'scene');await page.selectOption('#model-select',sceneId);
  await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&!document.querySelector('#model-select').disabled,sceneId,{timeout:180000});
  await closeSceneMenu(page);
 }
 await page.locator('#toggle-deployment').click();
 const menu=page.locator('#ac8-deployment-menu');
 async function open(id){
  // The back button may still be fading after the menu has returned to its list.
  await page.waitForFunction(()=>window.__ac8DeploymentMenu?.isOpen());
  if(await page.evaluate(()=>window.__ac8DeploymentMenu.isDetail())){
   await menu.locator('.ac8-hud-back').click();
   await page.waitForFunction(()=>!window.__ac8DeploymentMenu.isDetail());
  }
  await menu.locator('[data-page="'+id+'"]').click();
  await page.waitForFunction(id=>window.__ac8DeploymentMenu.active()===id,id);
 }
 await open('input');
 await page.locator('#task3-max-devices').fill('4');
 await page.locator('#task3-spacing').fill('550');
 await page.locator('[data-sub="generate"]').click();await page.locator('#task3-run-side').click();
 await page.waitForFunction(()=>window.task3Diagnostics.ready&&!window.task3Diagnostics.busy,null,{timeout});
 await open('blindspots');await page.locator('[data-sub="mobile"]').click();
 await page.locator('#task3-daily-toggle').click();
 const count=page.getByLabel('可用警车数量 / 辆'),toggle=page.locator('#task3-mobile-repair');
 const body=page.locator('#task3-daily-body'),status=body.locator('.task3-fleet-status'),roster=body.locator('.fleet-roster');
 const read=()=>page.evaluate(()=>{
  const d=window.task3Diagnostics;
  return {devices:d.plans.find(p=>p.id===d.planId).devices,blind:d.blindStats.total,mobile:d.mobileRepair};
 });
 const current=()=>page.evaluate(()=>window.__task3FleetSchedule);
 const diagnostics=()=>page.evaluate(()=>window.task3Diagnostics.fleetSchedule);
 const original=await read();assert.ok(original.blind>0,'测试工况需有未覆盖采样点');
 await count.fill('-1');assert.match(await status.innerText(),/非负整数/);
 await count.fill('2');await count.fill('1');
 const waitCount=n=>page.waitForFunction(n=>document.querySelector('.task3-fleet-status').textContent.includes('可用 '+n+' 辆')&&window.__task3FleetSchedule?.availableVehicleCount===n,n,{timeout});
 await waitCount(1);
 assert.equal(await toggle.isChecked(),false);assert.deepEqual(await read(),original,'独立调度不得改写原方案或完全补盲状态');
 assert.match(await status.innerText(),/使用 1 辆/);assert.match(await status.innerText(),/理论最少需要|最少车数尚未证明/);
 let schedule=await current();assert.equal(schedule.schema,'fleet-schedule/1');assert.equal(schedule.availableVehicleCount,1);assert.ok(schedule.usedVehicleCount<=1);
 assert.deepEqual(auditFleetSchedule(schedule),[]);assert.deepEqual(recalculateFleetSchedule(schedule),schedule.coverage);
 assert.equal(schedule.identity.planId,await page.evaluate(()=>window.task3Diagnostics.planId));assert.equal(schedule.identity.conditionId,await page.evaluate(()=>window.task3Diagnostics.condition));
 assert.equal(schedule.optimization.globalOptimalProven,false);assert.equal(schedule.dataSources.roads.used,false);assert.equal(schedule.dataSources.demand.used,false);
 assert.equal(schedule.dataSources.roads.routeKind,'straight-line-geometric-proxy');assert.equal(schedule.dataSources.travelTime.source,'generic-scheduling-assumption');assert.match(schedule.optimization.note,/全局最优/);
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.map.vehicleCount===window.__task3FleetSchedule?.usedVehicleCount&&window.task3Diagnostics.fleetSchedule.timeline.key,null,{timeout});
 let diag=await diagnostics();assert.equal(diag.map.layerName,'Task3_Current_Fleet_Schedule');assert.equal(diag.map.visible,true);assert.equal(diag.map.vehicleCount,schedule.usedVehicleCount);
 assert.equal(diag.map.routeCount,schedule.vehicles.flatMap(vehicle=>vehicle.events).filter(event=>event.kind==='transfer').length);
 assert.equal(await roster.locator('.fleet-timetable tbody tr').count(),schedule.vehicles.reduce((sum,vehicle)=>sum+vehicle.events.length,0),'每辆车全部停留/转移节点均应列出');
 const bar=page.locator('#task3-fleet-playback-bar'),play=bar.getByRole('button'),range=bar.getByRole('slider'),speed=bar.getByRole('combobox');
 assert.equal(await play.textContent(),'播放');
 await speed.selectOption('60');await play.click();assert.equal(await play.textContent(),'暂停');await page.waitForTimeout(350);await play.click();
 assert.ok((await diagnostics()).timeline.elapsed>0,'统一时间轴应推进当前方案动画');
 await range.fill('0');await page.waitForFunction(()=>Math.abs(window.task3Diagnostics.fleetSchedule.timeline.elapsed)<.2,null,{timeout:10000});
 schedule=await current();const expectedInitial=fleetScheduleAt(schedule,0);diag=await diagnostics();
 assert.deepEqual(new Set(diag.timeline.activeEventIds),new Set(expectedInitial.activeEventIds));assert.deepEqual(new Set(diag.map.coveredBlindSampleIds),new Set(expectedInitial.coveredBlindSampleIds));
 assert.equal(await roster.locator('.fleet-timetable tr.is-active').count(),expectedInitial.activeEventIds.length);
 assert.equal(Number(await body.locator('.fleet-live-coverage').getAttribute('data-covered-count')),expectedInitial.coveredBlindSampleIds.length);
 const transfer=schedule.vehicles.flatMap(vehicle=>vehicle.events).find(event=>event.kind==='transfer');
 if(transfer){
  const at=Math.round((transfer.departureSecond+transfer.travelSeconds/2)*10)/10,expected=fleetScheduleAt(schedule,at);await range.fill(String(at));
  await page.waitForFunction(at=>Math.abs(window.task3Diagnostics.fleetSchedule.timeline.elapsed-at)<.2,at,{timeout:10000});diag=await diagnostics();
  assert.equal(diag.timeline.movingVehicleCount,expected.movingVehicleCount);assert.deepEqual(new Set(diag.map.coveredBlindSampleIds),new Set(expected.coveredBlindSampleIds));
  const actual=diag.map.vehicles.find(vehicle=>vehicle.id===expected.vehicles[0].vehicleId);expected.vehicles[0].position.forEach((value,index)=>assert.ok(Math.abs(actual.position[index]-value)<1e-5));
 }
 await range.fill('10');await page.waitForFunction(()=>Math.abs(window.task3Diagnostics.fleetSchedule.timeline.elapsed-10)<.2,null,{timeout:10000});
 assert.deepEqual(new Set((await diagnostics()).timeline.activeEventIds),new Set(fleetScheduleAt(await current(),10).activeEventIds),'倒退拖动须恢复同一逐车事件与盲点状态');
 await body.locator('.fleet-start').fill('23:30');await body.locator('.fleet-duration').fill('9');await body.locator('.fleet-dwell').fill('2');
 await page.waitForFunction(()=>window.__task3FleetSchedule?.parameters?.startMinute===1410&&window.__task3FleetSchedule?.durationSeconds===32400,null,{timeout:180000});
 schedule=await current();assert.equal(schedule.parameters.startMinute,1410);assert.equal(schedule.durationSeconds,32400);assert.equal(schedule.parameters.dwellSeconds,7200);
 const dwells=schedule.vehicles.flatMap(vehicle=>vehicle.events).filter(event=>event.kind==='dwell');assert.ok(dwells.every(event=>event.endSecond-event.startSecond<=7200+1e-6));
 await range.fill(String(schedule.durationSeconds));await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule.timeline.elapsed===32400,null,{timeout:10000});
 assert.match(await bar.innerText(),/本次调度结束/);
 const dir=`artifacts/task3/fleet-timeline-review/${sceneId}`;await mkdir(dir,{recursive:true});
 for(const [width,height] of [[1500,1000],[390,844]]){
  await page.setViewportSize({width,height});const bounds=await bar.boundingBox();assert.ok(bounds&&bounds.x>=0&&bounds.x+bounds.width<=width&&bounds.y+bounds.height<=height);
  assert.ok(await bar.evaluate(el=>el.scrollWidth<=el.clientWidth));assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
  await bar.screenshot({path:dir+'/timeline-'+width+'.png'});
 }
 await page.setViewportSize({width:1500,height:1000});
 await count.fill('2');await waitCount(2);schedule=await current();
 assert.equal(schedule.availableVehicleCount,2);assert.ok(schedule.usedVehicleCount>=2,`${sceneId} 多车动画工况必须真实使用至少两辆警车`);
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.map.vehicleCount===window.__task3FleetSchedule?.usedVehicleCount,null,{timeout});
 await speed.selectOption('60');await play.click();await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule.timeline.elapsed>0,null,{timeout:10000});
 const multiVehicle=await page.evaluate(()=>({used:window.__task3FleetSchedule.usedVehicleCount,layerVehicles:window.task3Diagnostics.fleetSchedule.map.vehicleCount,positions:window.task3Diagnostics.fleetSchedule.map.vehicles.map(vehicle=>({id:vehicle.id,position:vehicle.position})),elapsed:window.task3Diagnostics.fleetSchedule.timeline.elapsed}));
 assert.equal(multiVehicle.layerVehicles,multiVehicle.used);assert.ok(new Set(multiVehicle.positions.map(vehicle=>vehicle.id)).size>=2);
 await play.click();
 const mainDemo=body.locator('.fleet-main-demo'),mainHint=body.locator('.fleet-main-demo-hint');
 await page.waitForFunction(()=>{const el=document.querySelector('.fleet-main-demo');return el&&!el.disabled&&window.__task3FleetSchedule?.usedVehicleCount>0;},null,{timeout});
 assert.equal(await mainDemo.isChecked(),false);assert.match(await mainHint.innerText(),/已开启|可开启|生成/);
 await mainDemo.check();
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.mainDemo?.enabled===true&&!document.querySelector('#task3-fleet-playback-bar').hidden&&window.task3Diagnostics.fleetSchedule?.map.visible,null,{timeout});
 assert.equal(await bar.isVisible(),true);assert.equal(await body.locator('.task3-fleet-status').isVisible(),true);
 await speed.selectOption('60');await play.click();
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.timeline?.playing&&window.task3Diagnostics.fleetSchedule.timeline.elapsed>0,null,{timeout:10000});
 // 离开警车模块：主页面时间轴与图层必须继续存在。
 await open('plans');
 await page.waitForFunction(()=>window.task3Diagnostics.activeTab==='plans'&&!document.querySelector('#task3-fleet-playback-bar').hidden&&window.task3Diagnostics.fleetSchedule?.map.visible,null,{timeout});
 // 收起整个任务三侧边栏后，主页面时间轴与车辆仍继续。
 await page.evaluate(()=>window.__ac8HudMenus?.find(menu=>menu.kind==='deployment')?.close?.());
 await page.waitForFunction(()=>!window.__ac8HudMenus?.find(menu=>menu.kind==='deployment')?.isOpen(),null,{timeout:10000});
 await page.waitForTimeout(300);
 assert.equal(await bar.isVisible(),true);assert.equal(await page.evaluate(()=>window.task3Diagnostics.fleetSchedule?.map.visible),true);
 const beforeSidebarClose=await page.evaluate(()=>window.task3Diagnostics.fleetSchedule.timeline.elapsed);
 await page.waitForTimeout(600);
 assert.ok(await page.evaluate(before=>window.task3Diagnostics.fleetSchedule.timeline.elapsed>before,beforeSidebarClose),'收起侧边栏后时间轴仍须推进');
 await page.evaluate(()=>document.getElementById('toggle-deployment').click());
 await page.waitForFunction(()=>window.__ac8HudMenus?.find(menu=>menu.kind==='deployment')?.isOpen(),null,{timeout:10000});
 await open('plans');
 const transferWindows=schedule.vehicles.map(vehicle=>vehicle.events.filter(event=>event.kind==='transfer').map(event=>[event.startSecond,event.endSecond]));
 let bothMovingTime=null,oneMovingTime=null;
 for(let second=1;second<=schedule.durationSeconds;second++){
  const moving=transferWindows.filter(windows=>windows.some(([start,end])=>second>=start&&second<end)).length;
  if(moving&&oneMovingTime===null)oneMovingTime=second;
  if(moving>=2){bothMovingTime=second;break;}
 }
 const seekTime=bothMovingTime??oneMovingTime??0;
 await range.fill(String(seekTime));
 await page.waitForFunction(second=>Math.abs(window.task3Diagnostics.fleetSchedule?.timeline.elapsed-second)<.5,seekTime,{timeout:10000});
 const expectedAtSeek=fleetScheduleAt(schedule,seekTime);diag=await diagnostics();
 assert.equal(diag.timeline.movingVehicleCount,expectedAtSeek.movingVehicleCount);
 if(bothMovingTime!==null)assert.ok(diag.timeline.movingVehicleCount>=2,'主页面应同时显示至少两辆运动中警车');
 await page.screenshot({path:dir+'/main-demo-two-moving.png'});
 assert.deepEqual(await speed.locator('option').allTextContents(),['1×','60×','600×']);
 await speed.selectOption('60');await play.click();await page.waitForTimeout(900);await play.click();
 await page.waitForTimeout(400);const paused=await diagnostics();assert.ok(Math.abs(paused.timeline.elapsed-seekTime)>.2,'主页面时间轴应真实推进');
 await page.waitForTimeout(500);assert.ok(Math.abs((await diagnostics()).timeline.elapsed-paused.timeline.elapsed)<2,'暂停后时间不得继续推进');
 await range.fill('0');await page.waitForFunction(()=>Math.abs(window.task3Diagnostics.fleetSchedule.timeline.elapsed)<.3,null,{timeout:10000});
 diag=await diagnostics();const initial=fleetScheduleAt(schedule,0);
 diag.map.vehicles.forEach(vehicle=>{const expected=initial.vehicles.find(item=>item.vehicleId===vehicle.id);expected.position.forEach((value,index)=>assert.ok(Math.abs(vehicle.position[index]-value)<1e-5));});
 await range.fill(String(seekTime));await page.waitForFunction(second=>Math.abs(window.task3Diagnostics.fleetSchedule.timeline.elapsed-second)<.5,seekTime,{timeout:10000});
 // 收起任务三的日常部署面板：调度和动画均不得被销毁。
 await open('blindspots');
 await page.locator('[data-sub="mobile"]').click();
 if(!(await body.isVisible()))await page.locator('#task3-daily-toggle').click();
 await page.locator('#task3-daily-toggle').click();assert.equal(await body.isVisible(),false);
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.mainDemo.enabled===true&&!document.querySelector('#task3-fleet-playback-bar').hidden&&window.task3Diagnostics.fleetSchedule?.map.visible,null,{timeout});
 await open('plans');
 await page.waitForFunction(()=>!document.querySelector('#task3-fleet-playback-bar').hidden&&window.__task3FleetSchedule?.usedVehicleCount>0,null,{timeout});
 // 关闭主页面演示：只隐藏动画层，调度保留供精简版/完整版导出。
 await open('blindspots');
 await page.locator('[data-sub="mobile"]').click();
 if(!(await body.isVisible()))await page.locator('#task3-daily-toggle').click();
 await mainDemo.uncheck();
 await open('plans');
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.timeline.visible===false&&window.task3Diagnostics.fleetSchedule?.map.visible===false,null,{timeout});
 const retained=await page.evaluate(()=>({schedule:window.__task3FleetSchedule?.usedVehicleCount??null,main:window.task3Diagnostics.fleetSchedule?.mainDemo}));
 assert.ok(retained.schedule>=2,'关闭主页面演示不得删除有效调度');assert.equal(retained.main.enabled,false);
 await open('blindspots');
 await page.locator('[data-sub="mobile"]').click();
 if(!(await body.isVisible()))await page.locator('#task3-daily-toggle').click();
 await count.fill('1');await waitCount(1);
 await count.fill('0');await waitCount(0);schedule=await current();assert.equal(schedule.usedVehicleCount,0);assert.equal(schedule.coverage.everCoveredCount,0);assert.equal(schedule.coverage.remainingSampleIds.length,original.blind);
 assert.equal(await roster.isVisible(),false);assert.match(await status.innerText(),new RegExp('未服务 '+original.blind+' 个'));assert.equal(await bar.isVisible(),false);
 assert.equal(await mainDemo.isDisabled(),true);assert.match(await mainHint.innerText(),/未使用车辆/);
 await toggle.check();await page.waitForFunction(()=>window.task3Diagnostics.mobileRepair&&!window.task3Diagnostics.busy,null,{timeout});
 const deployed=await read(),summary=deployed.mobile;assert.equal(summary.beforeBlindCount,original.blind);assert.equal(summary.afterBlindCount,deployed.blind);
 assert.ok(summary.selected.every(row=>Array.isArray(row.coverSampleIds)));assert.deepEqual(new Set(summary.selected.flatMap(row=>row.coverSampleIds)),new Set(summary.coveredSampleIds));
 for(const row of summary.selected)assert.ok(row.newlyCoveredSampleIds.every(id=>row.coverSampleIds.includes(id)));
 console.log(JSON.stringify({scene:sceneId,initialBlind:original.blind,remainingBlind:deployed.blind,addedVehicles:summary.addedDeviceCount,theoreticalVehicles:(await current())?.theoreticalVehicleCount??null}));
 await count.fill('1');await waitCount(1);schedule=await current();assert.equal(schedule.coverage.totalBlindCount,original.blind);assert.deepEqual(auditFleetSchedule(schedule),[]);
 await toggle.uncheck();assert.deepEqual(await read(),original);
 await page.locator('[data-sub="blind"]').click();
 const condition=page.locator('#task3-condition');await condition.selectOption({index:1});
 await page.waitForFunction(()=>window.__task3FleetSchedule===null&&window.task3Diagnostics.fleetSchedule?.map.vehicleCount===0,null,{timeout:10000});
 const changed=await read();await page.locator('[data-sub="mobile"]').click();await waitCount(1);schedule=await current();
 assert.equal(schedule.coverage.totalBlindCount,changed.blind);assert.equal(schedule.identity.conditionId,await condition.inputValue());assert.deepEqual(auditFleetSchedule(schedule),[]);
 // 关闭主页面动画后导出完整版，日常排班仍须来自同一份有效调度。
 await open('plans');
 const exportResponse=page.waitForResponse(response=>response.url().endsWith('/api/export/plan')&&response.request().method()==='POST',{timeout:300000});
 const downloadPromise=page.waitForEvent('download',{timeout:300000});downloadPromise.catch(()=>{});
 await page.locator('#task3-export-pdf').click();
 const response=await exportResponse;
 if(!response.ok())throw Error(`完整版导出失败 ${response.status()}：${await response.text()}`);
 const payload=response.request().postDataJSON();
 assert.equal(payload.review.daily?.schema,'fleet-schedule/1','完整版请求必须仍携带日常排班');
 assert.equal(payload.review.daily.identity.planId,await page.evaluate(()=>window.task3Diagnostics.planId));
 assert.equal(payload.review.daily.identity.conditionId,await condition.inputValue());
 assert.ok(payload.review.daily.usedVehicleCount>=1);
 const exported=await downloadPromise,suggested=exported.suggestedFilename();
 assert.match(suggested,/（详细版）（/,'完整版下载文件名必须使用详细版动态标题');
 const exportPath=dir+'/'+suggested;await exported.saveAs(exportPath);
 // 切换方案后旧车辆与旧时间轴必须释放。
 await open('plans');
 const planSelect=page.locator('#task3-plan'),currentPlanId=await page.evaluate(()=>window.task3Diagnostics.planId);
 const otherPlan=await planSelect.locator('option').evaluateAll((options,current)=>options.map(option=>option.value).find(value=>value!==current),currentPlanId);
 assert.ok(otherPlan,'方案对比表需至少两套方案以验证切换清理');
 await planSelect.selectOption(otherPlan);
 await page.waitForFunction(id=>window.task3Diagnostics.planId===id,otherPlan,{timeout});
 await page.waitForFunction(()=>window.__task3FleetSchedule===null&&window.task3Diagnostics.fleetSchedule?.map.vehicleCount===0&&window.task3Diagnostics.fleetSchedule?.timeline.visible===false&&window.task3Diagnostics.fleetSchedule?.mainDemo.enabled===false,null,{timeout});
 // 重新求解必须停止旧动画并释放旧车辆。
 await open('blindspots');
 await page.locator('[data-sub="mobile"]').click();
 if(!(await body.isVisible()))await page.locator('#task3-daily-toggle').click();
 await waitCount(1);
 await mainDemo.check();
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.mainDemo.enabled===true,null,{timeout:10000});
 await open('input');
 await page.locator('[data-sub="generate"]').click();
 await page.locator('#task3-run-side').click();
 await page.waitForFunction(()=>window.task3Diagnostics.busy,null,{timeout:10000});
 await page.waitForFunction(()=>window.__task3FleetSchedule===null&&window.task3Diagnostics.fleetSchedule?.map.vehicleCount===0&&window.task3Diagnostics.fleetSchedule?.timeline.visible===false&&window.task3Diagnostics.fleetSchedule?.mainDemo.enabled===false,null,{timeout:timeout});
 await page.waitForFunction(()=>window.task3Diagnostics.ready&&!window.task3Diagnostics.busy,null,{timeout});
 // 切换地图后旧车辆与旧时间轴必须释放。
 await page.evaluate(()=>window.__ac8HudMenus?.find(menu=>menu.kind==='deployment')?.close?.());
 await page.waitForFunction(()=>!window.__ac8HudMenus?.find(menu=>menu.kind==='deployment')?.isOpen(),null,{timeout:10000});
 await page.waitForTimeout(600);
 const targetScene=sceneId==='recon'?'wuxi':'recon';
 await openSceneMenu(page,'scene');await page.selectOption('#model-select',targetScene);
 await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&!document.querySelector('#model-select').disabled,targetScene,{timeout:180000});
 await closeSceneMenu(page);
 await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.map.vehicleCount===0&&window.task3Diagnostics.fleetSchedule?.timeline.visible===false&&window.task3Diagnostics.fleetSchedule?.mainDemo.enabled===false,null,{timeout});
 assert.deepEqual(errors,[]);
 console.log(JSON.stringify({result:'PASS',scene:sceneId,multiVehicle,exportPath,checks:['finite-vehicle schedule','real coverage recomputation','fleet Three.js layer','main-page demo decoupled from panel','two moving vehicles after leaving module','sidebar collapse retains playback','play/pause/speed/backward seek','collapse retains schedule','export daily schedule after animation off','plan/condition/re-solve/map cleanup','unified timeline','zero vehicles','mobile summary','cleanup'],viewports:['1500×1000','390×844'],pageErrors:errors}));
}catch(error){
 console.error('Fleet panel:',await page.locator('.task3-fleet-status').textContent({timeout:1000}).catch(()=>''),errors);
 throw error;
}finally{
 await browser.close();await server?.close();
 if(api&&api.child.exitCode===null&&api.child.signalCode===null){const exited=new Promise(resolve=>api.child.once('exit',resolve));api.child.kill();await exited;}
}
