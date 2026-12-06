import {chromium} from 'playwright-core';
import {resolve} from 'node:path';
import {fileURLToPath} from 'node:url';

export function chromiumExecutablePath(){
  return process.env.CHROMIUM_PATH||(process.platform==='win32'
    ? 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe' : '/usr/bin/chromium');
}

// chromium.launch uses an isolated temporary user-data-dir and never attaches to
// a browser that the user already has open.
export function launchIsolatedChromium(options={}){
  return chromium.launch({...options,executablePath:chromiumExecutablePath()});
}

async function openDevBrowser(url){
  const browser=await launchIsolatedChromium({headless:false});
  let closePromise;
  const close=()=>closePromise??=browser.close();
  try{
    const page=await browser.newPage();
    await page.goto(url);
    await new Promise(resolveClosed=>{
      browser.once('disconnected',resolveClosed);
      const shutdown=()=>{void close().then(resolveClosed);};
      process.once('SIGINT',shutdown);
      process.once('SIGTERM',shutdown);
    });
  }finally{
    await close();
  }
}

if(process.argv[1]&&resolve(process.argv[1])===fileURLToPath(import.meta.url)){
  const url=process.argv[2];
  if(!url)throw new Error('用法：node scripts/open_dev_browser.js <url>');
  await openDevBrowser(url);
}
