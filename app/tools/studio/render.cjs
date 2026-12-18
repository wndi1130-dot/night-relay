/* Local offline art direction tool. Node + playwright, three@0.180.0. No runtime JS library. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),{chromium}=require(process.env.PW_ROOT||'playwright');
const deps=path.resolve(require.resolve('three'),'../..');
const names=process.argv.slice(2).filter(name=>/^(bus|taxi|subway|grill|cafe|bar|zero|bell)$/.test(name));
const out=path.join(__dirname,'renders');
fs.mkdirSync(out,{recursive:true});
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true,args:['--use-angle=swiftshader','--enable-unsafe-swiftshader']});
  try{
    const page=await browser.newPage({viewport:{width:1270,height:736}});
    page.on('pageerror',e=>console.error('Studio',e.message.slice(0,172)));
    await page.route('**/*',async route=>{
      const u=new URL(route.request().url());
      if(u.origin!=='http://studio-art.test')return route.abort();
      const src=u.pathname;
      if(src==='/')return route.fulfill({contentType:'text/html',body:`<!doctype html>
      <meta charset="utf-8"><title>서울 밤의 작은 조각들</title>
      <style>body{background:#faf6e9;display:grid;grid-template-columns:repeat(4,1fr);margin:0;padding:18px;font-family:Arial,sans-serif}
      div{height:332px;box-sizing:border-box;padding:18px 8px;border-bottom:1px solid #23283f;border-right:1px solid #23283f}img{width:100%;height:255px;object-fit:contain}b{font-size:13px;letter-spacing:.06em;color:#26314a}</style>
      <script type=importmap>{"imports":{"three":"/three/build/three.module.js","three/addons/":"/three/examples/jsm/"}}</script>
      <script type=module src="/model.js"></script>`});
      if(src==='/model.js')return route.fulfill({path:path.join(__dirname,'model.js'),contentType:'application/javascript'});
      if(src.startsWith('/three/')&&src.endsWith('.js')){
        const file=path.resolve(deps,src.slice(7));if(file.startsWith(deps+path.sep)&&fs.existsSync(file))return route.fulfill({path:file,contentType:'application/javascript'});
      }
      return route.abort();
    });
    await page.goto('http://studio-art.test/');
    await page.waitForFunction(()=>typeof window.buildArt==='function',null,{timeout:20000});
    for(const name of names.length?names:['cafe','grill','bar','bus','subway','taxi','zero','bell']){
      const item=await page.evaluate(n=>window.buildArt(n),name);
      for(const key of ['small','poster']){
        const data=Buffer.from(item[key].split(',')[1],'base64');
        const file=path.join(out,name+(key==='poster'?'-large':'')+'.webp');
        fs.writeFileSync(file,data);
        if(key==='small')console.log(name,data.length);
      }
    }
    await page.evaluate(()=>Promise.all(Array.from(document.images,i=>i.decode())));
    await page.screenshot({path:path.join(out,'board.png')});
  }finally{await browser.close()}
})().catch(e=>{console.error(e.message.slice(0,420));process.exitCode=1});
