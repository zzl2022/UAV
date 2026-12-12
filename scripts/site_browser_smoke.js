import {chromium} from 'playwright-core';
import assert from 'node:assert/strict';
import {mkdir} from 'node:fs/promises';
import {openSceneMenu, closeSceneMenu} from './city_menu_helper.js';
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',headless:true,args:['--no-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader']});
try{
 await mkdir('artifacts',{recursive:true});
 const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[],imageryResponses=[];
 page.on('pageerror',error=>errors.push(error.message));
 page.on('response',response=>{if(/zhengzhou-imagery\.jpg/.test(response.url()))imageryResponses.push(response.status());});
 const base=(process.env.APP_URL||'http://127.0.0.1:5173').replace(/\/$/,'');
 await page.goto(`${base}/index.html`,{timeout:120000});
 await page.waitForFunction(()=>document.documentElement.dataset.ready==='true',null,{timeout:180000});
 await openSceneMenu(page,'scene');
 const sites=[
  ['shenzhen','深圳国际交流中心'],
  ['wuxi','无锡市市民中心'],
  ['hangzhou','杭州萧山机场航站楼'],
  ['zhengzhou-school','郑州城铁交通学校'],
  ['zhengzhou','郑州站'],
 ];
 for(const [site,coreName] of sites){
  await page.selectOption('#model-select',site);
  await page.waitForFunction(id=>window.cityDiagnostics?.modelMode===id&&window.cityDiagnostics.models?.[id]?.loaded===true,site,{timeout:600000});
  const model=await page.evaluate(id=>window.cityDiagnostics.models[id],site);
  assert.ok(model.buildingCount>0,`${site} has no buildings`);
  assert.ok(Number.isFinite(model.maxHeight)&&model.maxHeight>0);
  const neighbors=await page.evaluate(()=>window.cityDiagnostics.coreNeighbors??0);
  assert.equal(neighbors,0,`${site} should not highlight core neighbors`);
  const core=await page.locator('#core-label').innerText();
  assert.ok(core.includes(coreName),`${site} core label ${core}`);
  const coreButton=page.locator('#select-core-buildings');
  assert.equal(await coreButton.isDisabled(),false,`${site} core editor should be enabled`);
  await coreButton.click();
  await page.locator('#custom-core-panel').waitFor({state:'visible'});
  await page.waitForFunction(()=>/已选 \d+ 栋/.test(document.querySelector('#custom-core-count')?.textContent??''),null,{timeout:120000});
  assert.match(await page.locator('#custom-core-count').innerText(),/已选 \d+ 栋/);
  await page.locator('#custom-core-panel [data-cancel]').click();
  await page.locator('#custom-core-panel').waitFor({state:'hidden'});
  await page.locator('#core-focus').click();
  await closeSceneMenu(page);
  await page.waitForTimeout(900);
  await page.screenshot({path:`artifacts/site-${site}-model.png`});
  await openSceneMenu(page,'scene');
  console.log(`${site}:`,model,'core:',core);
 }
 assert.ok(imageryResponses.includes(200),'Zhengzhou imagery should load successfully');
 // Switching back to the reconstructed Zhengzhou model must restore its own statistics.
 await page.selectOption('#model-select','recon');
 await page.waitForFunction(()=>window.cityDiagnostics?.modelMode==='recon'&&!document.querySelector('#model-select').disabled,null,{timeout:120000});
 assert.equal(await page.locator('#count').innerText(),'15,889');
 assert.equal(await page.locator('#height').innerText(),'136');
 assert.equal(await page.locator('#select-core-buildings').isDisabled(),false,'recon core editor should be enabled');
 await page.locator('#select-core-buildings').click();
 await page.locator('#custom-core-panel').waitFor({state:'visible'});
 await page.waitForFunction(()=>/已选 \d+ 栋/.test(document.querySelector('#custom-core-count')?.textContent??''),null,{timeout:120000});
 await page.locator('#custom-core-panel [data-cancel]').click();
 assert.deepEqual(errors,[]);
 console.log('GBA site browser smoke passed:',await page.evaluate(()=>window.cityDiagnostics));
}finally{await browser.close();}
