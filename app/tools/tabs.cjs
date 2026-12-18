'use strict';
// Use a disposable local database. This check resets its rehearsal data.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const browserType=require(process.env.PW_ROOT||'playwright'),engine=process.argv[2]||'chromium';
const base=process.env.NR_TEST_ORIGIN,qa=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!qa)throw Error('Isolated rehearsal database required');
const r={engine,pass:false,streams:0,errors:[],pages:[],offsite:[],status:[]};let step='start';
(async()=>{
 const b=await browserType[engine].launch({headless:true,...(engine==='chromium'?{channel:'chrome'}:{})});
 const ctx=await b.newContext({viewport:{width:1320,height:884},locale:'ko-KR',timezoneId:'Asia/Seoul'});
 const profile=await b.newContext({viewport:{width:390,height:817},locale:'ko-KR',timezoneId:'Asia/Seoul'});
 try{
   r.version=b.version();
   for(const c of [ctx,profile]){
     c.on('page',p=>{p.on('pageerror',e=>r.errors.push(e.name));p.setDefaultTimeout(9900)});
     await c.route('**/*',route=>{const u=new URL(route.request().url());if(u.origin===base||['blob:','data:'].includes(u.protocol))return route.continue();r.offsite.push(u.host);return route.abort()});
   }
   const query=async u=>(await ctx.request.get(base+u)).json();
   const post=async(u,data)=>{const res=await ctx.request.post(base+u,{data});assert.ok(res.ok());return res.json()};
   const open=async uri=>{
     const p=await ctx.newPage();const t=Date.now();
     await p.goto(base+uri,{timeout:8200,waitUntil:'domcontentloaded'});
     r.pages.push({screen:uri,ms:Date.now()-t});return p;
   };
   let owner;
   ctx.on('request',q=>{if(q.url()===base+'/api/events/stream'){r.streams++;owner=q.frame().page()}});
   const health=await query('/api/pos/health');assert.ok(!health.active&&!health.paired);
   await post('/api/ops/demo/reset-all',{scenario:'standard'});
   const stage=await open('/show');
   const panel=stage.frameLocator('#cashier');
   await stage.frameLocator('#visitor').locator('[data-value=grill]').first().waitFor();
   await panel.locator('.waiting').waitFor();
   const guest=await profile.newPage();
   const guestPath=(await stage.locator('#visitor').getAttribute('src')).split('?')[0];
   await guest.goto(base+guestPath);
   r.locks=await stage.evaluate(()=>!!navigator.locks?.request&&typeof BroadcastChannel==='function');
   step='open tabs';
   const tools=await open('/ops'),account=await open('/ops/ledger'),merchant=await open('/merchant/DEST_10');
   for(const v of ['/ops/cards','/ops/pilot','/merchant/DEST_03','/merchant/DEST_14','/ops/ledger','/counter'])await open(v);
   await merchant.locator('#desk-queue .queue-wait').waitFor();
   async function probe(p){
     const status=await p.evaluate(async()=>{const ctl=new AbortController(),id=setTimeout(()=>ctl.abort(),3000);
       try{return (await fetch('/api/pos/health',{signal:ctl.signal})).status}catch{return 0}finally{clearTimeout(id)}});
     r.status.push(status);assert.equal(status,200)
   }
   step='free HTTP slots';await probe(account);
   if(r.locks)assert.equal(r.streams,1);
   assert.equal(ctx.pages().length,10);
   step='counter and diagnostic queue';
   await guest.locator('[data-act=choose][data-value=grill]').click();
   await guest.locator('[data-act=ask][data-value=DEST_10]').click();
   await Promise.all([panel.locator('[data-op=yes]').first().waitFor(),tools.locator('#desk-queue .queue-title').filter({hasText:'연탄마루'}).waitFor(),
       merchant.locator('#desk-queue .queue-title').filter({hasText:'연탄마루'}).waitFor()]);
   const before=r.streams;
   step='close stream owner';
   assert.ok(owner);assert.equal(owner,stage);await stage.close();
   for(let i=0;i<60&&r.streams===before;i++)await account.waitForTimeout(60);
   assert.ok(r.streams>before);r.takeovers=r.streams-before;
   if(r.locks)assert.equal(r.takeovers,1);
   await probe(merchant);
   step='answer and cancel after handoff';
   await merchant.locator('[data-action=accept]').click();await guest.locator('#entry').waitFor();
   await tools.locator('#entry-code').waitFor();
   assert.equal(await tools.locator('#entry-code').inputValue(),'');
   await guest.locator('[data-act=cancel]').click();await guest.locator('[data-act=agree]').click();
   await guest.locator('body[data-phase=CANCELLED]').waitFor();
   await tools.locator('#desk-queue .queue-wait').waitFor();
   await probe(tools);
   const done=await query('/api/pos/health');assert.equal(done.active,0);assert.equal(done.paired,0);
   assert.ok(!r.errors.length&&!r.offsite.length);r.pass=true;console.log(engine,r.pages.length,r.streams,r.takeovers,r.status,r.pass);
 }finally{r.step=step;fs.mkdirSync(qa,{recursive:true});fs.writeFileSync(path.join(qa,'tabs-'+engine+'.json'),JSON.stringify(r,null,2));await b.close()}
})().catch(e=>{console.log(step,e.name,e.message.split('\n').slice(0,3).join(' ').slice(0,135));process.exitCode=1});
