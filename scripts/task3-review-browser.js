import {mkdir,readFile} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import assert from 'node:assert/strict';
import {createServer} from 'vite';
import {chromium} from 'playwright-core';
import {matchDisplayRules} from '../src/task3/display-rules.js';
import {TASK3_VERSION} from '../src/task3/constants.js';
import {openSceneMenu,closeSceneMenu} from './city_menu_helper.js';

const root=fileURLToPath(new URL('..',import.meta.url));
const book=JSON.parse(await readFile(new URL('../public/data/cross-map-deployment-rules.json',import.meta.url),'utf8'));
assert.equal(book.acceptedRules.length,9);
assert.equal(book.displayRules?.length,9);
const scenes=(process.env.TASK3_MAP_IDS??'recon,wuxi').split(',').map(id=>id.trim()).filter(Boolean);
assert.ok(scenes.length>=2&&scenes.every(id=>['recon','wuxi'].includes(id)),'规则验收至少明确指定 recon,wuxi 中的两个地图');
let server,browser;
try{
 if(!process.env.APP_URL){server=await createServer({root,server:{host:'127.0.0.1',port:0},logLevel:'error'});await server.listen();}
 const baseURL=process.env.APP_URL??`http://127.0.0.1:${server.httpServer.address().port}`;
 browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH??'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',headless:true,args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']});
 const page=await browser.newPage({viewport:{width:1440,height:960}}),errors=[],results=[];
 page.on('pageerror',error=>{errors.push(error.message);console.error(error.message);});
 await mkdir('artifacts/task3/rule-review',{recursive:true});
 const open=async id=>{
  if(await page.evaluate(()=>window.__ac8DeploymentMenu.isDetail()))await page.locator('#ac8-deployment-menu .ac8-hud-back').click();
  await page.locator('#ac8-deployment-menu [data-page="'+id+'"]').click();
  await page.waitForFunction(id=>window.task3Diagnostics.activeTab===id,id);
 };
 const waitReport=()=>page.waitForFunction(()=>window.task3Diagnostics.ready&&!window.task3Diagnostics.busy&&!window.task3Diagnostics.staleResult,null,{timeout:300000});
 const verifyRules=async(scene,label)=>{
  await page.locator('.task3-rule').first().waitFor({state:'visible'});
  assert.equal(await page.locator('.task3-rule').count(),9,`${scene} 必须显示九条规则`);
  assert.equal(await page.locator('.task3-rule > details').count(),9,`${scene} 本轮适用设备详情应各出现一次`);
  assert.equal(await page.locator('.rule-evidence-columns > details').count(),18,`${scene} 每规则应保留本轮依据与历史记录`);
  const snapshot=await page.evaluate(()=>{const {report,activePlanId,buildings}=window.__task3Export();return {report,run:window.__task3Run,activePlanId,buildings};});
  const viewSelect=page.locator('#ac8-deployment-menu .task3-pane:visible label select');
  const viewedPlanId=await viewSelect.count()?await viewSelect.inputValue():snapshot.activePlanId;
  const plan=snapshot.report.plans.find(item=>item.id===viewedPlanId);assert.ok(plan);
  const expected=matchDisplayRules(book.displayRules,snapshot.report,plan,snapshot.run,snapshot.buildings);
  const realIds=new Set(plan.devices.map(device=>device.id).filter(Boolean));
  const rows=[];
  for(const [index,want] of expected.entries()){
   const section=page.locator('.task3-rule').nth(index),heading=section.locator('h4');
   assert.equal(await section.isVisible(),true,`${scene} ${want.rule.id} 不可见`);
   assert.match(await heading.innerText(),new RegExp(`^${want.rule.id} · `));
   assert.equal(await section.getAttribute('data-rule-status'),want.status,`${scene} ${want.rule.id} 状态`);
   const text=await section.innerText();assert.ok(text.includes(`本轮状态：${want.status}`),`${scene} ${want.rule.id} 状态文案`);
   const evidence=section.locator('.rule-evidence-columns > details').first();
   const associated=await evidence.locator('ul > li').allTextContents();
   assert.equal(associated.length,want.deviceIds.length,`${scene} ${want.rule.id} 关联设备数`);
   for(const id of want.deviceIds){
    assert.ok(realIds.has(id),`${scene} ${want.rule.id} 关联了非当前方案设备 ${id}`);
    assert.ok(associated.some(row=>row.includes(` · ${id} · `)),`${scene} ${want.rule.id} DOM 缺少真实设备 ${id}`);
   }
   if(want.deviceIds.length){
    assert.equal(want.status,'已匹配',`${scene} ${want.rule.id} 有真实关联时必须已匹配`);
    assert.ok(want.caseRunIds.length>0&&want.caseRunIds.every(Boolean),`${scene} ${want.rule.id} 缺案例 runId`);
    assert.ok(text.includes(`案例 runId：${want.caseRunIds.join(' → ')}`),`${scene} ${want.rule.id} 案例 runId 不符`);
   }else{
    assert.notEqual(want.status,'已匹配',`${scene} ${want.rule.id} 不得以 0 关联冒充已匹配`);
    assert.ok(text.includes(`本轮 runId：${want.runId??'未记录'} · 未形成匹配案例`),`${scene} ${want.rule.id} 缺本轮 runId 或零案例说明`);
    assert.match(await evidence.textContent(),/本轮关联设备为 0；此状态不构成已验证案例。/);
   }
   const applicable=section.locator(':scope > details');assert.match(await applicable.locator('summary').innerText(),new RegExp(`按设备类型和配置适用（${want.applicableIds.length} 台）`));
   rows.push({id:want.rule.id,status:want.status,runId:want.runId,caseRunIds:want.caseRunIds,deviceIds:want.deviceIds,applicableCount:want.applicableIds.length});
  }
  for(const id of ['R5','R6'])assert.equal(rows.find(row=>row.id===id).status,'本轮未触发',`${scene} ${id} 默认工况不应触发`);
  assert.equal(rows.find(row=>row.id==='R9').status,'缺少C01设置',`${scene} R9 缺少架设高度设置时应如实标记`);
  await page.locator('#ac8-deployment-menu').screenshot({path:`artifacts/task3/rule-review/${scene}-${label}.png`});
  return {scene,planId:plan.id,runId:snapshot.run.runId,rules:rows};
 };
 for(const [sceneIndex,scene] of scenes.entries()){
  await page.goto(`${baseURL}/?intro=0&demo=0`);
  await page.waitForFunction(()=>window.task3Diagnostics,null,{timeout:60000});
  assert.equal(await page.evaluate(()=>window.task3Diagnostics.version),TASK3_VERSION,'APP_URL 必须提供当前源码版本');
  if(scene!=='recon'){
   await openSceneMenu(page,'scene');await page.selectOption('#model-select',scene);
   await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&!document.querySelector('#model-select').disabled,scene,{timeout:180000});
   await closeSceneMenu(page);
  }
  await page.locator('#toggle-deployment').click();
  await open('rules');await page.locator('.task3-rule').first().waitFor();
  assert.equal(await page.locator('.task3-rule').count(),9);assert.equal(await page.locator('.task3-rule > details').count(),0);
  assert.equal(await page.locator('.rule-evidence-columns > details').count(),18);
  assert.deepEqual(await page.locator('.task3-rule').evaluateAll(nodes=>nodes.map(node=>node.dataset.ruleStatus)),Array(9).fill('待推演'));
  await open('input');
  await page.locator('#task3-scope-width').fill('900');await page.locator('#task3-scope-depth').fill('900');await page.locator('#task3-spacing').fill('100');
  await page.locator('[data-sub="generate"]').click();await page.locator('#task3-run-side').click();
  await open('rules');await waitReport();
  const current=await verifyRules(scene,'current');
  const select=page.locator('#ac8-deployment-menu .task3-pane:visible label select');
  if(await select.count()&&await select.locator('option[value=economy]').count()){
   await select.selectOption('economy');const economy=await verifyRules(scene,'economy');
   assert.equal(economy.planId,'economy');current.economy=economy.rules;
  }
  if(sceneIndex===0){
   await open('plans');
   const warningPlan=await page.evaluate(()=>{const {report}=window.__task3Export();return report.plans.find(p=>report.emc[p.id].counts.warning>0)?.id;});
   if(warningPlan)await page.locator('#task3-plan').selectOption(warningPlan);
   await open('emc');await page.locator('#task3-emc h4').first().waitFor();assert.match(await page.locator('#task3-emc').innerText(),/严重问题与处置/);
   if(warningPlan){await page.locator('#task3-repair-warnings').click();await waitReport();await page.getByRole('heading',{name:'提示修复前后对比'}).waitFor();assert.match(await page.locator('#task3-emc').innerText(),/提示修复前后对比/);}
   await open('blindspots');await page.locator('[data-sub="mobile"]').click();await page.locator('#task3-daily-toggle').click();
   const panel=page.locator('section').filter({has:page.locator('#task3-daily-toggle')});
   const count=panel.getByLabel('可用警车数量 / 辆'),capacityStatus=panel.locator('.task3-fleet-status');
   await count.fill('0');await page.waitForFunction(()=>document.querySelector('.task3-fleet-status')?.textContent.includes('可用 0 辆'),null,{timeout:180000});assert.match(await capacityStatus.innerText(),/可用 0 辆/);
   await count.fill('-1');assert.match(await capacityStatus.innerText(),/非负整数/);
   await count.fill('1');
   await page.waitForFunction(()=>{const s=document.querySelector('#task3-daily-toggle')?.parentElement?.querySelector('[role=status]')?.textContent??'';return s.includes('可用 1 辆')||s.includes('计算前后剩余');},null,{timeout:180000});
   const solved=await page.evaluate(()=>new Promise((resolve,reject)=>{
    const worker=new Worker(new URL('src/task3/fleet-worker.js',document.baseURI),{type:'module'});worker.onmessage=e=>{worker.terminate();resolve(e.data);};worker.onerror=e=>reject(Error(e.message));
    worker.postMessage({available:1,totalCars:2,groups:[{cars:[0],count:3},{cars:[0,1],count:5},{cars:[1],count:2}]});
   }));
   assert.deepEqual(solved.result,{covered:8,total:10,used:1,reachable:10,ceilingCars:2,minimumProven:true,optimal:true,selectedVehicleIndices:[0]});
   assert.equal(await page.locator('#task3-mobile-repair').isChecked(),false);
   await open('input');await page.locator('#task3-spacing').fill('99');await open('rules');
   assert.equal(await page.locator('.task3-rule > details').count(),0);assert.deepEqual(await page.locator('.task3-rule').evaluateAll(nodes=>nodes.map(node=>node.dataset.ruleStatus)),Array(9).fill('待推演'));
   await page.setViewportSize({width:390,height:844});await page.locator('.task3-rule').first().waitFor({state:'visible',timeout:10000});
   assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'390px 规则页不得横向溢出');
   current.warningRepairExercised=!!warningPlan;current.fleetWorker=true;current.staleAndMobile=true;
  }
  results.push(current);console.log(JSON.stringify({scene,result:'PASS',runId:current.runId,statuses:Object.fromEntries(current.rules.map(row=>[row.id,row.status])),matched:Object.fromEntries(current.rules.filter(row=>row.deviceIds.length).map(row=>[row.id,row.deviceIds]))}));
 }
 assert.deepEqual(errors,[]);console.log(JSON.stringify({result:'PASS',maps:results,pageErrors:errors},null,2));
}finally{if(browser)await browser.close();await server?.close();}
