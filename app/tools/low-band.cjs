'use strict';
// Browser rehearsal of a complete transaction under limited bandwidth and lost action replies.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
const time=()=>Math.round(performance.now()),n=Math.max(1,Math.min(10,Number(process.env.NR_FULL_TRIALS||5)));
const log={network:{down_Bps:200000,up_Bps:100000,delay_ms:180},independentMobileContexts:true,tries:[],errors:[],flags:{},external:[],passed:false};
let scene='start';
const save=()=>fs.writeFileSync(path.join(out,'low-band.json'),JSON.stringify(log,null,2));
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});log.browser=b.version();
 try{
   const open=async(special=false)=>{
     const ctx=await b.newContext({viewport:{width:390,height:844},locale:'ko-KR',isMobile:true,hasTouch:true,deviceScaleFactor:2,timezoneId:'Asia/Seoul',...(special?{extraHTTPHeaders:{'Save-Data':'on'}}:{})});
     if(special)await ctx.addInitScript(()=>{Object.defineProperty(globalThis,'WebAssembly',{value:undefined,configurable:true});delete globalThis.EventSource});
     const page=await ctx.newPage();page.setDefaultTimeout(10500);
     page.on('pageerror',e=>log.errors.push(e.name));
     page.on('request',r=>{if(r.url().startsWith('http')&&new URL(r.url()).origin!==base)log.external.push(new URL(r.url()).host)});
     const c=await ctx.newCDPSession(page);await c.send('Network.enable');
     const slow=()=>c.send('Network.emulateNetworkConditions',{offline:false,latency:180,downloadThroughput:200000,uploadThroughput:100000,connectionType:'cellular3g'});
     await slow();return {page,ctx,slow}
   };
   const o=await open(),cash=o.page;const act=x=>cash.locator('[data-op='+x+']').first().tap();
   const admin=async(h,body)=>{const r=await cash.request.post(base+h,{data:body});assert.equal(r.status(),200);return r.json()};
   await admin('/api/ops/demo/reset-all',{scenario:'standard'});
   await cash.goto(base+'/counter');await cash.locator('.waiting').waitFor();
   for(let i=0;i<n+2;i++){
     const saving=i===n,lost=i===n+1;
     scene='open-'+i;if(i)await admin('/api/pos/reopen',{});
     const a=await open(saving),p=a.page;
     try{
      let posts=0,voids=0,extraImagesBefore=0,stage='cover';
      p.on('request',r=>{
        let part=new URL(r.url()).pathname;
        if(r.method()==='POST'&&part.endsWith('/ask'))posts++;
        if(r.method()==='POST'&&part.endsWith('/cancel'))voids++;
        // stein is the drinks tile's own art on the first screen (figures.js), so only the shop-detail pictures count here
        if(stage==='cover'&&/\/static\/art\/(gelato|parfait|highball|hearth|pastry)/.test(part))extraImagesBefore++;
      });
      if(lost){
        await p.route('**/api/slip/*/ask',async r=>{const res=await r.fetch();assert.equal(res.status(),200);await r.abort('connectionreset')},{times:1});
        await p.route('**/api/slip/*/cancel',r=>r.abort('connectionreset'),{times:1});
      }
      const tap=x=>p.locator('button[data-act='+x+']').first().tap();
      const sale=await admin('/api/pos/issue',{event_id:'low-band-'+i,party:2});
      const t0=time();await p.goto(base+'/s/'+sale.token,{waitUntil:'domcontentloaded'});
      await p.waitForFunction(()=>document.querySelectorAll('[data-act=choose]').length===4&&document.querySelector('#menu').getAnimations().every(a=>a.playState==='finished'));
      const t1=time();assert.equal(extraImagesBefore,0);
      if(saving){assert.equal(await p.locator('#menu [data-act=choose] img').count(),0);assert.equal(await p.locator('#menu [data-act=choose] svg').count(),4);   // night-glass tiles (was .choice)
        assert.equal(await p.locator('.horizon .plane img').count(),0);log.flags.saveData=true}
      stage='offers';await p.locator('[data-value=cafe][data-act=choose]').tap();await p.locator('[data-act=ask]').first().waitFor();
      const t2=time();scene='ask-'+i;
      await tap('ask');await Promise.all([cash.locator('[data-op=yes]').waitFor(),p.locator('body[data-phase=REQUESTED]').waitFor()]);
      const t3=time();assert.equal(posts,1);
      scene='accept-'+i;await act('yes');await Promise.all([cash.locator('#code').waitFor(),p.locator('#entry').waitFor(),p.locator('.streetmap').waitFor({state:'attached'})]);
      const t4=time();const digits=await p.locator('#entry').innerText();assert.match(digits,/^\d{6}$/);
      if(lost){
        log.flags.missingResponseRecovered=true;
        scene='lost-cancel';
        await tap('cancel');await tap('agree');
        await p.locator('#notice').filter({hasText:'취소가 확인되지'}).waitFor();
        assert.equal((await p.locator('body').getAttribute('data-phase')),'HELD');
        log.flags.noFalseCancellation=true;
        await tap('cancel');await tap('agree');await p.locator('body[data-phase=CANCELLED]').waitFor();
        assert.equal(voids,2);assert.equal(posts,1);log.flags.cancellationRetriedExplicitly=true;
        assert.equal((await (await cash.request.get(base+'/api/pos/health')).json()).active,0);
        continue
      }
      if(i===0){
        scene='offline-image';
        await a.ctx.setOffline(true);await p.locator('body.unplugged').waitFor();
        assert.equal(await p.locator('#entry').innerText(),digits);
        assert.equal(await p.locator('[data-act=cancel]').isDisabled(),true);
        const dl=p.waitForEvent('download',{timeout:6500});await tap('save');const image=await dl;
        const f=await image.path();assert.ok(fs.statSync(f).size>45000);await image.delete();log.flags.offlinePassSaved=true;
        await a.ctx.setOffline(false);await a.slow();
        await p.locator('body:not(.unplugged)').waitFor();
      }
      scene='enter-'+i;await cash.locator('#code').fill(digits);await act('check');await cash.locator('#won').fill('18000');await act('pay');
      await p.locator('body[data-phase=SETTLED]').waitFor();await act('leave');await cash.locator('.waiting').waitFor();
      if(saving)log.flags.noWasmOrEvents=true;
      else log.tries.push({menuReady:t1-t0,tapToList:t2-t1,askToBoth:t3-t2,acceptToMap:t4-t3,totalToMap:t4-t0});
      save()
     }finally{await a.ctx.close()}
   }
   scene='verify';
   const ledger=await (await cash.request.get(base+'/api/ops/ledger')).json();
   assert.equal(ledger.payment_net,(n+1)*18000);assert.equal(ledger.balanced,true);
   log.paymentCount=n+1;assert.equal(log.external.length,0);assert.equal(log.errors.length,0);assert.equal(log.tries.length,n);
   log.results={};for(const k of Object.keys(log.tries[0])){const seq=log.tries.map(x=>x[k]).sort((x,y)=>x-y);log.results[k]={min:seq[0],median:seq[Math.floor(seq.length/2)],max:seq.at(-1)}}
   log.passed=true;
 }catch(e){console.error('stage',scene,e.name,e.stack?.split('\n').find(s=>s.includes('cjs:'))?.match(/cjs:(\d+):/)?.[1]);process.exitCode=1}
 finally{save();console.log('result',log.passed,log.results,log.flags);await b.close()}
})().catch(e=>{console.error(e.name);process.exitCode=1});
