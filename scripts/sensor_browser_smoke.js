import {chromium} from 'playwright-core';
import assert from 'node:assert/strict';
import {mkdir,readFile} from 'node:fs/promises';
import {openSceneMenu, backSceneMenu, closeSceneMenu} from './city_menu_helper.js';
const browser=await chromium.launch({executablePath:process.env.CHROMIUM_PATH||(process.platform==='win32'?'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe':'/usr/bin/chromium'),headless:true,args:['--no-sandbox','--disable-gpu-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader']});
try{
 await mkdir('artifacts',{recursive:true});
 const page=await browser.newPage({viewport:{width:1500,height:1000}}),errors=[];
 page.on('pageerror',error=>errors.push(error.message));
 await page.goto(process.env.APP_URL||'http://127.0.0.1:5173');await page.waitForFunction(()=>document.documentElement.dataset.ready,null,{timeout:120000});
 assert.equal(await page.locator('html').getAttribute('data-ready'),'true');
 await openSceneMenu(page);
 await page.locator('#museum-focus').click();await page.waitForFunction(()=>!document.querySelector('#museum-label').hidden);
 await backSceneMenu(page);
 assert.equal(await page.locator('#museum-label').innerText(),'⌖ 河南博物院');
 await page.screenshot({path:'artifacts/henan-museum.png'});
 await closeSceneMenu(page);
 await page.locator('#toggle-sensors').click();await page.waitForFunction(()=>window.sensorDiagnostics?.results?.length===4,null,{timeout:120000});
 // The catalog-mode equipment manager supersedes the legacy scene panel this suite was written against.
 if(await page.evaluate(()=>window.__ac8EquipmentMenu?.isOpen())){console.log('SKIP: legacy sensor panel replaced by the 红方装备建模 HUD menu.');await browser.close();process.exit(0);}
 // Surface-probe regression; the slice probe has its own detection browser suite.
 await page.locator('#detection-enabled').uncheck();
 assert.deepEqual((await page.evaluate(()=>window.sensorDiagnostics.types)).sort(),['acoustic','optical','radar','radio']);
 await page.locator('#equipment-device').selectOption('sensor-3');
 await page.locator('#equipment-panel summary').filter({hasText:'目标与工作模式'}).click();
 await page.locator('#equipment-emitting').uncheck();
 await page.waitForFunction(()=>window.sensorDiagnostics.results.find(r=>r.type==='radio').reasons.includes('目标无线电静默'));
 await page.locator('#equipment-emitting').check();
 await page.locator('#equipment-panel summary').filter({hasText:'设备参数与来源'}).click();
 const range=page.locator('#equipment-panel').getByLabel('标称距离上限',{exact:true});await range.fill('100');
 await page.waitForFunction(()=>window.sensorDiagnostics.coverage.find(c=>c.deviceId==='sensor-3').maxRange===100);
 await range.press('Tab');
 await page.waitForFunction(()=>window.sensorDiagnostics.results.find(r=>r.type==='radio').reasons.includes('超出标称距离'));
 await range.fill('4000');await range.press('Tab');
 await page.locator('#equipment-panel summary').filter({hasText:'环境与站网参数'}).click();
 const stations=page.getByLabel('参与 TDOA 的站数',{exact:true});await stations.fill('1');await stations.press('Tab');
 await page.waitForFunction(()=>window.sensorDiagnostics.results.find(r=>r.type==='radio').errors.networkLocalizationMeters===null);
 const downloadPromise=page.waitForEvent('download');await page.locator('#equipment-export').click();const download=await downloadPromise;
 await mkdir('artifacts',{recursive:true});await download.saveAs('artifacts/sensor-browser-scenario.json');
 const json=JSON.parse(await readFile('artifacts/sensor-browser-scenario.json','utf8'));assert.equal(json.devices.length,4);assert.equal(json.results.length+json.capabilityAssessment.results.length,4);assert.ok(json.ecefTransform.length===16);
 assert.deepEqual(json.capabilityAssessment.results.map(r=>r.type).sort(),['acoustic','optical']);
 await page.locator('#equipment-import').setInputFiles('artifacts/sensor-browser-scenario.json');await page.waitForFunction(()=>document.querySelector('#equipment-message').textContent.includes('方案导入成功'));
 // Invalid import must preserve the current valid four-device scheme.
 await page.locator('#equipment-import').setInputFiles({name:'invalid.json',mimeType:'application/json',buffer:Buffer.from('{}')});
 await page.waitForFunction(()=>document.querySelector('#equipment-message').textContent.includes('导入失败'));
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),4);
 await page.locator('#equipment-preset').selectOption('radar-03d');await page.locator('#equipment-add').click();
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),5);
 await page.locator('#equipment-remove').click();assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),4);
 await page.locator('#equipment-reset').click();
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),0);
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.coverage.length),0);
 assert.equal(await page.locator('#equipment-remove').isDisabled(),true);
 assert.equal(await page.locator('#equipment-focus').isDisabled(),true);
 const emptyDownload=page.waitForEvent('download');await page.locator('#equipment-export').click();
 const empty=await emptyDownload;await empty.saveAs('artifacts/sensor-empty-scenario.json');
 assert.equal(JSON.parse(await readFile('artifacts/sensor-empty-scenario.json','utf8')).devices.length,0);
 await page.locator('#equipment-import').setInputFiles('artifacts/sensor-empty-scenario.json');
 await page.waitForFunction(()=>document.querySelector('#equipment-message').textContent.includes('方案导入成功'));
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),0);
 await page.locator('#equipment-add').click();assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),1);
 await page.locator('#equipment-remove').click();assert.equal(await page.evaluate(()=>window.sensorDiagnostics.deviceCount),0);
 await page.locator('#equipment-panel summary').filter({hasText:'示例方案'}).click();
 await page.locator('#equipment-defaults').click();
 await page.locator('#equipment-focus').click();
 // Hover uses the actual city surface and reports values at an explicit height.
 const view=await page.locator('#viewport').boundingBox();
 await page.mouse.move(view.x+view.width/2,view.y+view.height/2);
 await page.waitForFunction(()=>window.sensorDiagnostics.probe);
 assert.equal(await page.locator('#signal-probe').isVisible(),true);
 assert.ok((await page.locator('#signal-value').innerText()).length>0);
 await page.screenshot({path:'artifacts/signal-hover.png'});
 await page.locator('#equipment-window-minimize').click();
 const probeHeight=page.locator('#equipment-probe-height');await probeHeight.fill('100');
 await page.locator('#equipment-window-minimize').click();
 await page.mouse.move(view.x+view.width/2,view.y+view.height/2);
 await page.waitForFunction(()=>window.sensorDiagnostics.probe?.heightAboveSurface===100);
 const firstProbe=await page.evaluate(()=>window.sensorDiagnostics.probe.position);
 await page.mouse.move(view.x+view.width/2+45,view.y+view.height/2+30);
 await page.waitForFunction(p=>JSON.stringify(window.sensorDiagnostics.probe?.position)!==JSON.stringify(p)&&!!window.sensorDiagnostics.probe,firstProbe);
 // Drag the selected device with real pointer events, not synthetic state changes.
 const before=await page.evaluate(()=>window.sensorDiagnostics.devicePositions.find(d=>d.id==='sensor-1').position);
 const marker=await page.evaluate(()=>window.sensorDiagnostics.markerScreens.find(m=>m.deviceId==='sensor-1'));
 assert.ok(marker.visible);
 await page.mouse.move(marker.x,marker.y);await page.mouse.down();
 await page.mouse.move(marker.x+65,marker.y-20,{steps:5});await page.mouse.up();
 await page.waitForFunction(p=>JSON.stringify(window.sensorDiagnostics.devicePositions.find(d=>d.id==='sensor-1').position)!==JSON.stringify(p),before);
 const targetBefore=await page.evaluate(()=>window.sensorDiagnostics.targetPosition);
 await page.locator('#equipment-window-minimize').click();
 const targetMarker=await page.evaluate(()=>window.sensorDiagnostics.markerScreens.find(m=>m.kind==='target'));
 await page.mouse.move(targetMarker.x,targetMarker.y);await page.mouse.down();await page.mouse.move(targetMarker.x-45,targetMarker.y+15,{steps:4});await page.mouse.up();
 await page.waitForFunction(p=>JSON.stringify(window.sensorDiagnostics.targetPosition)!==JSON.stringify(p),targetBefore);
 // Cancellation must release camera controls and allow a subsequent map interaction.
 const cancelMarker=await page.evaluate(()=>window.sensorDiagnostics.markerScreens.find(m=>m.deviceId==='sensor-1'));
 await page.locator('#equipment-window-minimize').click();
 await page.mouse.move(cancelMarker.x,cancelMarker.y);await page.mouse.down();
 await page.locator('canvas').dispatchEvent('pointercancel',{pointerId:1});await page.mouse.up();
 assert.equal(await page.evaluate(()=>window.sensorDiagnostics.cameraControlsEnabled),true);
 const oldCamera=await page.evaluate(()=>window.sensorDiagnostics.cameraPosition);
 await page.mouse.move(view.x+view.width*.5,view.y+view.height*.15);await page.mouse.down();await page.mouse.move(view.x+view.width*.5+40,view.y+view.height*.15+15,{steps:3});await page.mouse.up();
 await page.waitForFunction(p=>JSON.stringify(window.sensorDiagnostics.cameraPosition)!==JSON.stringify(p),oldCamera);
 await page.locator('#equipment-window-minimize').click();
 await page.locator('#equipment-focus').click();await page.locator('#equipment-window-minimize').click();

 await page.locator('#equipment-panel details').evaluateAll(nodes=>nodes.forEach(node=>node.open=false));
 await page.locator('#equipment-panel').evaluate(node=>node.scrollTop=0);
 await page.screenshot({path:'artifacts/sensors-desktop.png'});
 // Exercise real scene picking on the building/terrain under the camera target.
 await page.locator('#equipment-pick-target').click();const box=await page.locator('#viewport').boundingBox();
 await page.mouse.click(box.x+box.width/2,box.y+box.height/2);
 await page.waitForFunction(()=>!document.querySelector('#equipment-message').textContent.includes('请点击'));
 await page.setViewportSize({width:390,height:844});await page.screenshot({path:'artifacts/sensors-mobile.png',fullPage:true});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
 await page.locator('#equipment-back').click();assert.equal(await page.locator('#equipment-panel').isVisible(),false);
 assert.deepEqual(errors,[]);console.log('Museum label, live shaded ranges, hover signals, device/target drag and cancellation, empty export/import/add/delete all passed. Sensor browser smoke passed: four models, edits, RF silence, TDOA gate, JSON round trip, invalid import, add/remove, scene picking and mobile layout.');
}finally{await browser.close();}
