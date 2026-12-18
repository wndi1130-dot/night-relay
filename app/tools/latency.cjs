'use strict';
// Run only against a dedicated rehearsal database on loopback.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=process.env.NR_TEST_ORIGIN;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(root||'')||process.env.NR_LAB!=='ephemeral')throw Error('Isolated rehearsal database required');
const out=process.env.NR_QA; const run=process.argv[2]||'perf';
const hold=ms=>new Promise(resolve=>setTimeout(resolve,ms));
const count=Number(process.env.NR_RUNS||20);
const sample=(p,d)=>fs.writeFileSync(path.join(out,p+'.json'),JSON.stringify(d,null,2));
const pct=(values,p)=>[...values].sort((a,b)=>a-b)[Math.ceil(values.length*p)-1];
const ms=()=>performance.now();
let all=[];
async function perf(browser){
 const desk=await browser.newContext({locale:'ko-KR',viewport:{width:410,height:820}});
 const req=desk.request;
 const pc=await desk.newPage();
 pc.setDefaultTimeout(8000);
 await req.post(root+'/api/ops/demo/reset-all',{data:{scenario:'standard'}});
 await pc.goto(root+'/counter');await pc.locator('.waiting').waitFor();
 let results=[];
 const execute=async(i,warm,context,user,cdp,slip)=>{
    const errs=[];
    const report=e=>errs.push(e.message);
    user.on('pageerror',report);
    if(!warm){
      await cdp.send('Network.enable');
      await cdp.send('Network.emulateNetworkConditions',{offline:false,latency:180,downloadThroughput:200000,uploadThroughput:100000,connectionType:'cellular3g'});
    }
    const t0=ms();
    await user.goto(root+'/s/'+slip.token+(process.env.NR_ART==='inline'?'?art=inline':''),{waitUntil:'domcontentloaded'});
    await user.waitForFunction(()=>{
      const a=[...document.querySelectorAll('[data-act="choose"]')];
      return a.length===4&&a.every(b=>{
        const r=b.getBoundingClientRect();
        return r.top>=0&&r.bottom<=innerHeight&&b.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2))&&!b.disabled
      })&&document.body.dataset.rust==='ok';
    });
    const t1=ms();
    const perf=await user.evaluate(async()=>{
      const images=[...document.querySelectorAll('.choices img')];
      await Promise.all(images.map(img=>img.decode()));
      await document.fonts.ready;
      const nav=performance.getEntriesByType('navigation')[0],rs=performance.getEntriesByType('resource');
      return {illustrated:Math.round(performance.now()),images:images.length,firstPaint:Math.round(performance.getEntriesByName('first-contentful-paint')[0]?.startTime||0),
       wire:rs.reduce((sum,x)=>sum+x.transferSize,nav.transferSize),navSize:nav.transferSize,
       code:rs.filter(x=>/\.(css|woff2|wasm|js|svg|webp|json)$/.test(x.name)).reduce((a,b)=>a+b.transferSize,nav.transferSize),
       initialResponse:Math.round(nav.responseStart),duration:Math.round(performance.now()),
       overflow:document.documentElement.scrollWidth>innerWidth,animated:document.querySelector('#menu')?.getAnimations().map(a=>a.effect.getTiming().duration)};
    });
    await user.locator('[data-act=choose][data-value=cafe]').tap({timeout:5500});
    await user.locator('[data-act=ask]').first().waitFor();
    const t2=ms();
    const line={run:i,warm,visible:Math.round(t1-t0),tappable:Math.round(t2-t0),...perf,errors:errs};
    assert.equal(perf.overflow,false);assert.equal(perf.images,4); assert.equal(errs.length,0);assert.ok(perf.code<200000);
    results.push(line);sample('perf-'+run+'-raw',results);user.off('pageerror',report);
 };
 try{
  for(let i=0;i<count;i++){
    const c=await browser.newContext({locale:'ko-KR',timezoneId:'Asia/Seoul',viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:2});
    try{
      const user=await c.newPage();user.setDefaultTimeout(9000);const cdp=await c.newCDPSession(user);
      for(const warm of [false,true]){
        const receipt=await (await req.post(root+'/api/pos/issue',{data:{event_id:'bench-'+run+'-'+i+'-'+(warm?'warm':'cold'),party:2}})).json();
        await execute(i,warm,c,user,cdp,receipt);
      }
    }finally{await c.close()}
  }
 }finally{await desk.close()}
 const stats={version:browser.version(),rtt_ms:180,down_Bps:200000,up_Bps:100000};
 for(const warm of [false,true]){
  const rows=results.filter(r=>r.warm===warm);
  const data={n:rows.length};
  for(const k of ['firstPaint','tappable','visible','illustrated','wire','code','initialResponse']){
    const vs=rows.map(r=>r[k]);data[k]=[pct(vs,.5),pct(vs,.95),Math.max(...vs)];
  }
  stats[warm?'warm':'cold']=data;
 }
 sample('perf-'+run,stats);console.log(JSON.stringify(stats));
}
(async()=>{const b=await chromium.launch({channel:'chrome',headless:true});try{await perf(b)}finally{await b.close()}})().catch(e=>{console.error(e.stack);process.exitCode=1});
