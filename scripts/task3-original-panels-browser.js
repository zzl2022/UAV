import assert from 'node:assert/strict';
import {mkdir,writeFile} from 'node:fs/promises';
import {chromium} from 'playwright-core';
import {preview} from 'vite';
import {openSceneMenu} from './city_menu_helper.js';

const server=process.env.APP_URL?null:await preview({preview:{host:'127.0.0.1',port:0}});
const url=process.env.APP_URL??'http://127.0.0.1:'+server.httpServer.address().port;
const out='artifacts/task3/original-panel-check';
await mkdir(out,{recursive:true});
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH??'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
const page=await browser.newPage({viewport:{width:1440,height:960}});
const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto(url+'/?intro=0&demo=0');
 await page.waitForFunction(()=>window.task3Diagnostics,null,{timeout:120000});
 await page.locator('#toggle-deployment').click();
 const menu=page.locator('#ac8-deployment-menu');
 async function open(id){
  if(await menu.locator('.ac8-hud-back').isVisible())await menu.locator('.ac8-hud-back').click();
  await menu.locator('[data-page="'+id+'"]').click();
 }
 await open('blindspots');
 await page.locator('[data-sub=mobile]').click();
 await page.locator('#task3-daily-toggle').click();
 const daily=page.locator('#task3-daily-toggle + div');
 await daily.getByText('当前地图没有已载入的历史班次', {exact:false}).waitFor();
 const testDate='2018-01-01T00:00:';
 const sample={schema:'fleet-history/1',site:'recon',deidentified:true,shifts:[{vehicle:'测试记录',start:testDate+'00Z',end:testDate+'10Z',segments:[[{time:testDate+'00Z',position:[0,0,0]},{time:testDate+'03Z',position:[1,0,0]}],[{time:testDate+'08Z',position:[3,0,0]}]]}]};
 await daily.locator('[type=file]').setInputFiles({name:'test.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(sample))});
 await daily.getByRole('button',{name:'测试记录'}).click();
 const slider=daily.locator('[type=range]');
 await slider.fill('5000');assert.match(await daily.locator('output').innerText(),/没有定位/);
 await slider.fill('0');await daily.getByRole('button',{name:'播放',exact:true}).click();
 await page.waitForFunction(()=>Number(document.querySelector('#task3-daily-toggle + div [type=range]').value)>0);
 await open('input');await page.locator('#task3-spacing').fill('650');
 await page.locator('[data-sub=generate]').click();
 await page.locator('#task3-run-side').click();
 await page.waitForFunction(()=>window.task3Diagnostics?.ready&&!window.task3Diagnostics.busy,null,{timeout:360000});
 // A legacy record with an automatically altered segment must block both entry points.
 await page.locator('[data-sub=threat]').click();
 const original=await page.evaluate(()=>{
  const r=window.__task3Report,id=window.__task3Export().activePlanId,s=r.threatsByPlan[id].single;
  window.testOriginalSingle=s;r.threatsByPlan[id].single={...s,custom:true,routes:[{repairs:1}]};
  return id;
 });
 await page.locator('#task3-threat').selectOption('single');
 await page.waitForFunction(()=>document.querySelector('#ac8-sim-start').disabled);
 assert.match(await page.locator('#task3-threat-coordinate-hint').innerText(),/阻止播放/);
 assert.ok(await page.locator('#task3-threat-azimuths').isDisabled());
 await page.evaluate(id=>{window.__task3Report.threatsByPlan[id].single=window.testOriginalSingle;delete window.testOriginalSingle;},original);
 await page.locator('#task3-threat').selectOption('single');
 await open('rules');await page.locator('.task3-rule').first().waitFor();
 assert.equal(await page.locator('.task3-rule').count(),9);
 await open('plans');await page.getByText('当前方案设备（类型 / 型号）',{exact:true}).click();
 const choices=page.locator('#task3-device-list input');
 assert.ok(await choices.count()>1);
 // Exercise the production POST payload and then the normal offline PDF fallback.
 let last;
 await page.route('**/api/export/plan/health',route=>route.fulfill({json:{ok:true,converters:['soffice']}}));
 await page.route('**/api/export/plan',async route=>{
  last=route.request().postDataJSON();
  await route.fulfill({status:503,json:{error:'offline renderer test'}});
 });
 for(const [i,kind,id] of [[0,'brief','task3-export-brief'],[1,'full','task3-export-pdf']]){
  if(i)await choices.nth(0).uncheck();
  await choices.nth(i).check();
  const selected=await choices.nth(i).getAttribute('data-device-id');
  const [file]=await Promise.all([page.waitForEvent('download',{timeout:180000}),page.locator('#'+id).click()]);
  await file.saveAs(out+'/'+kind+'.pdf');
  assert.equal(last.kind,kind);const views=last.review.deviceViews[last.activePlanId];
  assert.deepEqual(Object.keys(views),[selected]);assert.notEqual(views[selected].top,views[selected].image);
  await writeFile(out+'/'+kind+'-payload.json',JSON.stringify(last));
  const rendered=await page.evaluate(()=>window.__task3DeploymentPlans.flatMap(m=>m.examples.map(e=>e.deviceId)));
  assert.deepEqual(rendered,[selected]);console.log(kind,selected,'captured and exported');
 }
 await page.evaluate(()=>window.__ac8DeploymentMenu.close());
 await openSceneMenu(page,'scene');
 await page.selectOption('#model-select','wuxi');
 await page.waitForFunction(()=>window.cityDiagnostics?.modelMode==='wuxi'&&!document.querySelector('#model-select').disabled,null,{timeout:120000});
 await page.waitForFunction(()=>!window.__task3Report&&document.querySelector('#task3-export-brief').disabled);
 assert.deepEqual(errors,[]);
 console.log('Original panels, archive gap, selection changes and both PDF downloads passed');
}catch(error){
 console.error('Panel status:',await page.locator('#task3-status-side').textContent({timeout:2000}).catch(()=>'unavailable'),errors);
 throw error;
}finally{await browser.close();await server?.close();}
