'use strict';
// A different measurement from latency.cjs. Leave the opening animation uninterrupted.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const target=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(target||'')||process.env.NR_LAB!=='ephemeral')throw Error('Isolated rehearsal database required');
const n=Number(process.env.NR_RUNS||25);
const rate=(a,p)=>[...a].sort((a,b)=>a-b)[Math.max(0,Math.ceil(a.length*p)-1)];
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});const results=[];
 try{
  let owner=await b.newPage();await owner.request.post(target+'/api/ops/demo/reset-all',{data:{scenario:'standard'}});
  await owner.goto(target+'/counter');await owner.locator('.waiting').waitFor();
  for(let i=0;i<n+1;i++){
    const zoom=i===n;
    const ctx=await b.newContext({viewport:{width:390,height:844},hasTouch:true,isMobile:true,deviceScaleFactor:2,
      locale:'ko-KR',timezoneId:'Asia/Seoul',reducedMotion:zoom?'reduce':'no-preference'});
    const user=await ctx.newPage();user.setDefaultTimeout(7800);
    try{
      const issued=await owner.request.post(target+'/api/pos/issue',{data:{event_id:'motion-'+i,party:2}});
      const {token}=await issued.json();
      const wire=await ctx.newCDPSession(user);
      await wire.send('Network.enable');
      await wire.send('Network.emulateNetworkConditions',{offline:false,latency:180,downloadThroughput:200000,uploadThroughput:100000,connectionType:'cellular3g'});
      await user.addInitScript(()=>{
       window.measureMove={};
       for(const evt of ['animationstart','animationcancel','animationend'])addEventListener(evt,e=>{
        if(e.animationName==='dock-rise'){   // night-glass dock: its 720 ms rise ends last (tiles are done by 644 ms)
          window.measureMove[evt]=Math.round(performance.now());
          if(evt==='animationend')window.measureMove.duration=e.elapsedTime*1000;
        }
       },true)
      });
      await user.goto(target+'/s/'+token,{waitUntil:'domcontentloaded'});
      if(!zoom)await user.waitForFunction(()=>window.measureMove.animationend>0);
      await user.evaluate(()=>Promise.all([document.fonts.ready,...Array.from(document.querySelectorAll('#menu img'),e=>e.decode().catch(()=>{}))]));
      const timing=await user.evaluate(()=>({...window.measureMove,ready:Math.round(performance.now()),
          media:matchMedia('(prefers-reduced-motion:reduce)').matches,
          buttons:document.querySelectorAll('[data-act=choose]').length,
          timing:getComputedStyle(document.querySelector('#menu')).animationDuration,settled:!!document.querySelector('#menu.settled')}));
      if(zoom){assert.equal(timing.animationstart,undefined);assert.equal(timing.media,true)}
      else {assert.equal(timing.duration,720);assert.equal(timing.media,false);assert.ok(!timing.animationcancel)}
      assert.equal(timing.buttons,4);
      await user.locator('[data-act=choose][data-value=cafe]').tap();await user.locator('[data-act=ask]').first().waitFor();
      timing.list=await user.evaluate(()=>Math.round(performance.now()));
      results.push(timing);fs.writeFileSync(path.join(out,'motion-raw.json'),JSON.stringify(results,null,2))
    }finally{await ctx.close()}
  }
  const info={n,version:b.version(),bytesPerSecond:200000,latency:180,css:720,reduced:results.at(-1)};
  for(const key of ['animationstart','animationend','ready','list']){
    const a=results.slice(0,n).map(row=>row[key]);info[key]=[rate(a,.50),rate(a,.95),Math.max(...a)];
  }
  fs.writeFileSync(path.join(out,'motion.json'),JSON.stringify(info,null,2));console.log(JSON.stringify(info))
 } finally{await b.close()}
})().catch(e=>{console.error(e.message.slice(0,230));process.exitCode=1});
