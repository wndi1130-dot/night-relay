'use strict';
// Isolated client-clock test. No host time changes. A server visit can be valid, or already used,
// while the disconnected browser has stopped showing its timer.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,firefox,webkit}=require(process.env.PW_ROOT||'playwright');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA,engine=process.argv[2]||'chromium';
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
if(!['chromium','firefox','webkit'].includes(engine))throw Error('Unknown browser');
const summary={method:'Offline guest with virtual browser time only. Live local clerk and database. No host clock change.',engine,cases:[],errors:[],outbound:[],passed:false};
const plan=[['ko-KR','map',false],['en-US','cancel',true],['ja-JP','page',true],['zh-CN','map',false]];
fs.mkdirSync(out,{recursive:true});
const report=path.join(out,'window-end-'+engine+'.json');
const note=()=>fs.writeFileSync(report,JSON.stringify(summary,null,2));
let step='start';
(async()=>{
 const b=await ({chromium,firefox,webkit}[engine]).launch({headless:true,...(engine==='chromium'?{channel:'chrome'}:{})});
 summary.version=b.version();
 let current,shop,privateLink;
 const options={hasTouch:true,...(engine==='firefox'?{}:{isMobile:true}),timezoneId:'Asia/Seoul'};
 const req=async(u,x)=>{const res=x?await shop.request.post(base+u,{data:x}):await shop.request.get(base+u);
   assert.equal(res.status(),200);return res.json()};
 try{
  shop=await b.newPage({...options,viewport:{width:393,height:758},locale:'ko-KR'});shop.setDefaultTimeout(11000);
  const h=await req('/api/pos/health');assert.ok(!h.active&&!h.paired&&h.source==='DEMO');
  await req('/api/ops/demo/reset-all',{scenario:'standard'});await shop.goto(base+'/counter');await shop.locator('.waiting').waitFor();
  for(const [locale,layer,used] of plan){
   step='new-visit';const lang=locale.slice(0,2);
   await req('/api/pos/reopen',{});
   const p=current=await b.newPage({...options,viewport:{width:lang==='ko'?320:390,height:lang==='ko'?568:844},locale});
   p.setDefaultTimeout(8900);
   p.on('pageerror',err=>summary.errors.push(err.name));
   p.on('request',r=>{if(new URL(r.url()).origin!==base)summary.outbound.push(new URL(r.url()).host)});
   await p.clock.install();
   const issue=await req('/api/pos/issue',{event_id:'end-'+engine+'-'+Date.now(),party:2});
   privateLink='/api/slip/'+issue.token;
   await p.goto(base+'/s/'+issue.token);await p.locator('[data-act=choose][data-value=cafe]').tap();
   await p.locator('[data-act=ask][data-value=DEST_03]').tap();await shop.locator('[data-op=yes]').tap();
   await p.locator('#entry').waitFor();await p.locator('#map .streetmap').waitFor({state:'attached'});
   const code=await p.locator('#entry').innerText();assert.match(code,/^\d{6}$/);
   if(layer==='map')await p.locator('[data-act=enlarge]').first().tap();   // the map window and the map card both offer it
   if(layer==='cancel')await p.locator('[data-act=cancel]').tap();
   if(layer!=='page')await p.locator('[role=dialog]').waitFor();
   step='disconnect';await p.context().setOffline(true);await p.locator('body.unplugged').waitFor();
   if(used){
    await shop.locator('#code').fill(code);await shop.locator('[data-op=check]').tap();await shop.locator('#won').waitFor()
   }
   step='elapsed';await p.clock.fastForward(902000);
   await p.locator('[data-window-ended]').waitFor();
   const snap=await p.evaluate(()=>{
     const q=s=>document.querySelector(s),t=k=>Words[k].split('|')[['ko','en','ja','zh'].indexOf(document.documentElement.lang)];
     return {lang:document.documentElement.lang,
       header:q('[data-window-ended] h2')?.innerText===t('windowEnded'),
       status:q('#phase-tip').textContent.includes(t('verifyEntry')),
       visible:q('[data-window-ended] .warning')?.innerText===t('verifyEntry'),
       closed:q('#sheet').hidden&&!q('[role=dialog]')&&!q('main').inert,
       noMap:!q('#entry,#map,.streetmap,[data-act=cancel],[data-act=save],a[data-external=map]'),
       canMove:!!q('[data-act=travel]')&&!q('[data-act=travel]').disabled,
       overflow:document.documentElement.scrollWidth-innerWidth};
   });
   assert.ok(snap.lang===lang&&snap.header&&snap.status&&snap.visible&&snap.closed&&snap.noMap&&snap.canMove&&!snap.overflow);
   assert.ok(!(await p.locator('body').innerText()).includes(code));
   if(process.env.NR_PROOF_IMAGES==='1')await p.screenshot({path:path.join(out,engine+'-'+lang+'-elapsed.png'),fullPage:true});
   step='persist-expired';
   for(const to of [lang==='ko'?'en':'ko',lang]){await p.locator('#lang').tap();await p.locator('#sheet [data-act=lang-pick][data-value='+to+']').tap();await p.locator('#sheet').waitFor({state:'hidden'})}   // the language sheet (12-16)
   assert.equal(await p.locator('#entry,.streetmap,[data-act=save]').count(),0);
   if(layer==='map'){await p.goBack();await p.goForward();assert.equal(await p.locator('#sheet .streetmap,.streetmap').count(),0)}
   const server=(await req('/api/pos/health')).active;assert.equal(server,1);
   step='verify-server';await p.context().setOffline(false);
   await p.locator('body:not(.unplugged)').waitFor({timeout:15300});
   if(used){
    await p.locator('body[data-phase=CHECKED_IN]').waitFor();assert.equal(await p.locator('#entry').count(),0);
    await shop.locator('[data-op=leave]').tap();await p.locator('body[data-phase=LEFT]').waitFor();
   }else{
    await p.locator('#entry').waitFor();assert.equal(await p.locator('#entry').innerText(),code);
    await p.locator('[data-act=cancel]').tap();await p.locator('[data-act=agree]').tap();
    await p.locator('body[data-phase=CANCELLED]').waitFor();
   }
   assert.equal((await req('/api/pos/health')).active,0);
   const ledger=await req('/api/ops/ledger');assert.ok(ledger.balanced&&!ledger.payment_net);
   summary.cases.push({...snap,layer,preservedServerVisit:true,serverOnReturn:used?'CHECKED_IN':'HELD',activeAfter:0,net:0});note();
   privateLink=null;await p.context().close();current=null;
  }
  assert.ok(!summary.errors.length&&!summary.outbound.length);summary.passed=true;
 }catch(err){summary.failure={step,kind:err.name,line:err.stack.split('\n').find(x=>x.includes('window-end.cjs:'))?.match(/cjs:(\d+):/)?.[1]};process.exitCode=1}
 finally{
  if(current)await current.context().setOffline(false).catch(()=>{});
  if(current&&privateLink)await current.request.post(base+privateLink+'/cancel',{data:{}}).catch(()=>{});
  if(current&&shop&&await shop.locator('#won').isVisible().catch(()=>false))await shop.locator('[data-op=leave]').tap().catch(()=>{});
  await b.close();note();console.log(JSON.stringify({engine,passed:summary.passed,cases:summary.cases.length,error:summary.failure}));
 }
})().catch(err=>{console.log('stopped',step,err.name);process.exitCode=1});
