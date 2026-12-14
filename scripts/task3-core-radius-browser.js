import assert from 'node:assert/strict';
import {chromium} from 'playwright-core';
import {createServer} from 'vite';
import {TASK3_DEFAULT_SETTINGS} from '../src/task3/scope.js';

let server,browser;
try{
 let url=process.env.APP_URL;
 if(!url){
  server=await createServer({server:{host:'127.0.0.1',port:0,hmr:false},logLevel:'error'});
  await server.listen();
  url='http://127.0.0.1:'+server.httpServer.address().port;
 }
 browser=await chromium.launch({
  executablePath:process.env.CHROMIUM_PATH??(process.platform==='win32'?'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe':'/usr/bin/chromium'),
  args:['--enable-unsafe-swiftshader','--use-angle=swiftshader']
 });
 const page=await browser.newPage({viewport:{width:1440,height:960}}),errors=[];
 page.on('pageerror',err=>errors.push(err.message));
 await page.goto(url+'/?intro=0&demo=0');
 await page.waitForFunction(()=>window.task3Diagnostics,null,{timeout:90000});
 await page.locator('#toggle-deployment').click();
 await page.locator('#ac8-deployment-menu [data-page="input"]').click();
 const tab=id=>page.locator('#task3-panel [data-sub="'+id+'"]').click();
 const radius=page.locator('#task3-core-radius');
 await radius.waitFor({state:'visible'});
 assert.equal(await radius.count(),1);
 assert.equal(await radius.inputValue(),String(TASK3_DEFAULT_SETTINGS.coreRadius));
 for(const value of ['','99','3001','100','3000','425.5']){
  await radius.fill(value);
  assert.equal(await radius.getAttribute('aria-invalid'),String(!value||Number(value)<100||Number(value)>3000));
 }
 await tab('weights');
 assert.equal(await radius.isVisible(),false);
 await page.locator('#task3-weights-defaults').click();
 assert.equal(await radius.inputValue(),'425.5');
 await tab('scope');
 await radius.fill('99');
 await page.locator('#task3-scope-defaults').click();
 assert.equal(await radius.inputValue(),String(TASK3_DEFAULT_SETTINGS.coreRadius));
 assert.equal(await radius.getAttribute('aria-invalid'),null);
 await page.locator('#task3-scope-width').fill('600');
 await page.locator('#task3-scope-depth').fill('600');
 await page.locator('#task3-spacing').fill('300');
 await page.locator('#task3-max-devices').fill('8');
 await radius.fill('425');
 await tab('generate');
 await page.locator('#task3-run-side').click();
 await page.waitForFunction(()=>!window.task3Diagnostics.busy&&(window.task3Diagnostics.ready||window.task3Diagnostics.lastError),null,{timeout:180000});
 const values=await page.evaluate(()=>[window.task3Diagnostics.lastError,window.task3Diagnostics.inputSummary?.settings.coreRadius,window.__task3Report?.settings.coreRadius]);
 assert.deepEqual(values,[null,425,425]);
 await tab('scope');
 await radius.fill('500');
 assert.equal(await page.evaluate(()=>window.task3Diagnostics.staleResult),true);
 assert.deepEqual(errors,[]);
 console.log('PASS: core radius scope, limits, independent resets, request/report and stale state.');
}finally{
 await browser?.close();
 await server?.close();
}
