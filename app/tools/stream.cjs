'use strict';
// Delay the noncritical tail of a single HTML response, then cut it short on a second test.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const http=require('node:http'),path=require('node:path'),fs=require('node:fs'),assert=require('node:assert/strict');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Only an isolated rehearsal database is allowed');
const result={earlyInput:false,recovery:false,asks:0,errors:[],pass:false};
let mode,gate,local,stage='init';
const server=http.createServer((q,s)=>{
 if(!local||q.headers.host!==new URL(local).host){s.writeHead(400);s.end();return}
 const head={...q.headers,host:new URL(base).host,'accept-encoding':'identity'};
 if(head.origin)head.origin=base;
 if(q.method==='POST'&&q.url.endsWith('/ask'))result.asks++;
 const cut=mode!=='release'&&q.url.startsWith('/s/');
 const up=http.request(base+q.url,{headers:head,method:q.method},r=>{
  if(!cut){s.writeHead(r.statusCode,r.headers);r.pipe(s);return}
  const chunks=[];r.on('data',b=>chunks.push(b));
  r.on('end',()=>{
   const text=Buffer.concat(chunks).toString(),at=text.indexOf('<script type="application/json" id="district">');
   if(at<0){s.writeHead(500);s.end();return}
   const h={...r.headers};delete h['content-length'];delete h['content-encoding'];delete h['transfer-encoding'];
   s.writeHead(200,h);s.write(text.slice(0,at));
   if(mode==='delay')gate=()=>s.end(text.slice(at));
   else s.end('</body></html>');
  });
 });
 up.on('error',()=>{if(!s.headersSent)s.writeHead(503);s.end()});
 s.on('close',()=>up.destroy());q.pipe(up);
});
(async()=>{
 await new Promise((resolve,reject)=>{server.once('error',reject);server.listen(0,'127.0.0.1',resolve)});
 local='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
  const o=await browser.newPage({locale:'ko-KR'});o.setDefaultTimeout(6500);
  const post=async(h,data)=>{const r=await o.request.post(base+h,{data});assert.equal(r.status(),200);return r.json()};
  await post('/api/ops/demo/reset-all',{scenario:'standard'});
  await o.goto(base+'/counter');await o.locator('.waiting').waitFor();
  for(const key of ['delay','cut']){
   mode=key;stage=key+'-open';gate=null;
   if(key==='cut')await post('/api/pos/reopen',{});
   const x=await post('/api/pos/issue',{event_id:'paint-'+key,party:2});
   const p=await browser.newPage({viewport:{width:390,height:844},locale:'ko-KR',isMobile:true,hasTouch:true});
   p.setDefaultTimeout(8000);p.on('pageerror',e=>result.errors.push(e.name));
   await p.goto(local+'/s/'+x.token,{waitUntil:'commit'});await p.locator('[data-act=choose]').first().waitFor();
   const tap=(id,v)=>p.locator('button[data-act='+id+']'+(v?'[data-value='+v+']':'')).first().tap({timeout:5000});
   stage=key+'-cafe';
   if(key==='delay'){assert.equal(await p.evaluate(()=>document.readyState),'loading');assert.ok(gate)}
   await tap('choose','cafe');await tap('ask','DEST_03');stage=key+'-held';
   await o.locator('[data-op=yes]').click();await p.locator('#entry').waitFor();const code=await p.locator('#entry').innerText();
   if(key==='delay'){
     assert.equal(await p.evaluate(()=>document.readyState),'loading');
     await p.locator('.map-loader').waitFor();gate();await p.waitForLoadState('domcontentloaded');
     result.earlyInput=true
   }else{
     await p.locator('[data-act=map-retry]').waitFor();mode='release';
     await Promise.all([p.waitForNavigation({waitUntil:'domcontentloaded'}),tap('map-retry')]);result.recovery=true
   }
   await p.locator('#map .streetmap').waitFor({state:'attached'});
   assert.equal(await p.locator('#entry').innerText(),code);
   assert.match(await p.locator('#map').innerText(),/251 m/);
   await tap('cancel');await tap('agree');await p.locator('body[data-phase=CANCELLED]').waitFor();await p.close();
  }
  assert.equal(result.asks,2);assert.equal(result.errors.length,0);result.pass=true;
 }catch(e){console.error(stage,e.name,e.stack?.split('\n').find(s=>s.includes('cjs:'))?.match(/cjs:(\d+):/)?.[1]);process.exitCode=1}
 finally{if(gate)gate=null;await browser.close();server.closeAllConnections();server.close();fs.writeFileSync(path.join(out,'stream-test.json'),JSON.stringify(result,null,2));console.log(result)}
})().catch(e=>{console.error(e.name);server.close();process.exitCode=1});
