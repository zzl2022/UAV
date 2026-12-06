// Run against the integrated development server, including its real API proxy.
import assert from 'node:assert/strict';
import {launchIsolatedChromium} from './open_dev_browser.js';

const url=new URL(process.env.APP_URL||'http://127.0.0.1:5173');
url.searchParams.set('demo','0');
const browser=await launchIsolatedChromium({headless:true,
  args:['--no-sandbox','--enable-unsafe-swiftshader','--use-angle=swiftshader']});
try{
  const page=await browser.newPage({viewport:{width:1515,height:980}}),errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('console',message=>{
    if(message.type()==='error'||message.text().includes('任务三面板挂载失败'))errors.push(message.text());
  });
  const sites=await page.request.get(new URL('/api/sites',url).href);
  assert.equal(sites.status(),200,'custom site API must be proxied to Python');
  assert.ok(Array.isArray((await sites.json()).sites));
  const catalog=await page.request.get(new URL('/api/capabilities/catalog',url).href);
  assert.equal(catalog.status(),200,'equipment catalog must be proxied to Python');
  assert.ok((await catalog.json()).devices.optical);
  await page.goto(url.href);
  await page.waitForFunction(()=>document.documentElement.dataset.ready==='true'&&window.task3Diagnostics,
    null,{timeout:120000});
  assert.equal(await page.locator('#toggle-deployment').isEnabled(),true);
  assert.equal(await page.locator('#task3-daily-toggle').count(),1,'fleet panel must mount with the current site context');
  assert.equal(await page.evaluate(()=>window.task3Diagnostics.fleetSchedule?.status),'empty');
  await page.locator('#toggle-deployment').click();
  await page.waitForFunction(()=>window.__ac8DeploymentMenu?.isOpen());
  for(const label of ['推演输入','方案对比','盲区分析','通用规则','电磁兼容']){
    await page.locator('#ac8-deployment-menu .ac8-hud-tabs button',{hasText:label}).click();
    await page.waitForFunction(()=>window.__ac8DeploymentMenu?.isDetail());
    await page.locator('#task3-panel').waitFor({state:'visible'});
    await page.keyboard.press('Escape');
    await page.waitForFunction(()=>!window.__ac8DeploymentMenu?.isDetail());
  }
  // A Node import or production build cannot detect this development-only CJS
  // interop failure; import the actual browser module with Vite's optimizer.
  assert.equal(await page.evaluate(async()=>{
    const pdf=await import('/src/task3/deployment-pdf.js');
    return typeof pdf.exportDeploymentPdf;
  }),'function');
  assert.deepEqual(errors,[],'browser must load the third module without errors');
  console.log('PASS: API proxies, third module, all five panels and browser PDF import');
}finally{
  await browser.close();
}
