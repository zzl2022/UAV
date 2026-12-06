import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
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
let server;
try{
 let url=process.env.APP_URL?.replace(/\/$/,'');
 if(!url){
  if(process.argv.includes('--preview'))server=await preview({root,preview:{host:'127.0.0.1',port:0}});
  else{server=await createServer({root,server:{host:'127.0.0.1',port:0},logLevel:'error'});await server.listen();}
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
  if(await menu.locator('.ac8-hud-back').isVisible())await menu.locator('.ac8-hud-back').click();
  await menu.locator('[data-page="'+id+'"]').click();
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
 assert.match(await referenceText(),/直线几何代理/);assert.match(await referenceText(),/未证明全局最优/);
 async function referenceText(){return body.locator('.fleet-reference').innerText();}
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
 assert.equal(await roster.locator('.fleet-crew-table tbody tr').count(),3);
 await roster.locator('.fleet-crew-settings > summary').click();
 await roster.locator('.fleet-start').fill('23:30');await roster.locator('.fleet-hours').fill('9');await waitCount(1);
 schedule=await current();assert.equal(schedule.parameters.startMinute,1410);assert.equal(schedule.durationSeconds,32400);
 assert.equal(await roster.locator('.fleet-crew-table tbody tr').count(),2);assert.match(await roster.locator('.fleet-crew-table').innerText(),/次日 04:00/);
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
 await play.click();await count.fill('1');await waitCount(1);
 await page.locator('#task3-daily-toggle').click();assert.equal(await bar.isVisible(),false);await page.waitForFunction(()=>window.task3Diagnostics.fleetSchedule?.map.vehicleCount===0,null,{timeout:10000});diag=await diagnostics();assert.equal(diag.map.vehicleCount,0);assert.equal(diag.map.visible,false);assert.deepEqual(diag.workers,{baseline:false,solve:false});
 await page.locator('#task3-daily-toggle').click();await waitCount(1);
 await count.fill('0');await waitCount(0);schedule=await current();assert.equal(schedule.usedVehicleCount,0);assert.equal(schedule.coverage.everCoveredCount,0);assert.equal(schedule.coverage.remainingSampleIds.length,original.blind);
 assert.equal(await roster.isVisible(),false);assert.match(await status.innerText(),new RegExp('从未服务 '+original.blind+' 个'));assert.equal(await bar.isVisible(),false);
 await toggle.check();await page.waitForFunction(()=>window.task3Diagnostics.mobileRepair&&!window.task3Diagnostics.busy,null,{timeout});
 const deployed=await read(),summary=deployed.mobile;assert.equal(summary.beforeBlindCount,original.blind);assert.equal(summary.afterBlindCount,deployed.blind);
 assert.ok(summary.selected.every(row=>Array.isArray(row.coverSampleIds)));assert.deepEqual(new Set(summary.selected.flatMap(row=>row.coverSampleIds)),new Set(summary.coveredSampleIds));
 for(const row of summary.selected)assert.ok(row.newlyCoveredSampleIds.every(id=>row.coverSampleIds.includes(id)));
 console.log(JSON.stringify({scene:sceneId,initialBlind:original.blind,remainingBlind:deployed.blind,addedVehicles:summary.addedDeviceCount,theoreticalVehicles:(await current())?.theoreticalVehicleCount??null}));
 await count.fill('1');await waitCount(1);schedule=await current();assert.equal(schedule.coverage.totalBlindCount,original.blind);assert.deepEqual(auditFleetSchedule(schedule),[]);
 await toggle.uncheck();assert.deepEqual(await read(),original);
 await page.locator('[data-sub="blind"]').click();
 const condition=page.locator('#task3-condition');await condition.selectOption({index:1});
 const changed=await read();await page.locator('[data-sub="mobile"]').click();await waitCount(1);schedule=await current();
 assert.equal(schedule.coverage.totalBlindCount,changed.blind);assert.equal(schedule.identity.conditionId,await condition.inputValue());assert.deepEqual(auditFleetSchedule(schedule),[]);
 assert.deepEqual(errors,[]);
 console.log(JSON.stringify({result:'PASS',scene:sceneId,multiVehicle,checks:['finite-vehicle schedule','real coverage recomputation','fleet Three.js layer','unified timeline','backward seek','zero vehicles','mobile summary','cleanup','condition change'],viewports:['1500×1000','390×844'],pageErrors:errors}));
}catch(error){
 console.error('Fleet panel:',await page.locator('.task3-fleet-status').textContent({timeout:1000}).catch(()=>''),errors);
 throw error;
}finally{await browser.close();await server?.close();}
