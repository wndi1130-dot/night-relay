'use strict';
// Functional workload for a dedicated local rehearsal server. Never leaves loopback.
const fs=require('fs'),path=require('path'),http=require('http'),assert=require('assert/strict');
const {setTimeout:delay}=require('node:timers/promises');
const site=process.env.NR_TEST_ORIGIN,run=process.argv[2]||'q1',root=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(site||''))throw Error('Choose a dedicated local rehearsal server.');
if(process.env.NR_LAB!=='ephemeral'||!root||!/^q\d+$/.test(run||''))throw Error('isolated rehearsal only');
const out=path.join(root,'workload-'+run+'.json');if(fs.existsSync(out))throw Error('already exists');
const result={method:'Single Windows loopback demo, private test DB. HTTP clients, one test clerk, 40 event streams and 40 requests distributed evenly across eight simulated stores per round. Three consecutive rounds. No real payments.',pass:false,rounds:[],sse:{started:0,initial:0,ended:0,errors:0,minSignals:null,maxSignals:null},http:{},stage:'setup'};
const api=async (url,data,cookie)=>{
 const r=await fetch(site+url,{headers:{'content-type':'application/json',...(cookie?{cookie}:{})},method:data?'POST':'GET',body:data?JSON.stringify(data):undefined,signal:AbortSignal.timeout(18000)});
 const body=r.headers.get('content-type')?.includes('json')?await r.json():await r.text();
 result.http[r.status]=(result.http[r.status]||0)+1;
 return {code:r.status,cookie:r.headers.get('set-cookie')?.split(';')[0],body}
};
const series=(n,fn)=>Promise.all(Array.from({length:n},(_,i)=>fn(i)));
const rows=[],clients=[];
const startStream=i=>new Promise((resolve,reject)=>{
 const info={signals:0,waiting:true};rows[i]=info;
 const req=http.get(site+'/api/events/stream',{agent:false},res=>{
  if(res.statusCode!==200){reject(Error('stream unavailable'));return}
  result.sse.started++;
  res.setEncoding('utf8');let buffered='';
  res.on('data',d=>{
    buffered+=d;while(buffered.includes('\n\n')){
      const border=buffered.indexOf('\n\n'),one=buffered.slice(0,border);buffered=buffered.slice(border+2);
      if(one.includes('event: refresh')){info.signals++;if(info.waiting){info.waiting=false;result.sse.initial++;resolve()}}
    }
  });
  res.on('error',()=>{if(!done)result.sse.errors++});
  res.on('close',()=>{if(!done)result.sse.ended++})
 });clients.push(req);req.on('error',e=>{if(!done){result.sse.errors++;reject(e)}})
});
const save=()=>fs.writeFileSync(out,JSON.stringify(result,null,2));
const batch=async(n,f)=>{
 const points=[],t=performance.now();const r=await series(n,async i=>{const a=performance.now(),x=await f(i);points.push(Math.round(performance.now()-a));return x});points.sort((a,b)=>a-b);
 return [r,{requests:n,median:points[Math.ceil(n/2)-1],p95:points[Math.ceil(n*.95)-1],max:points.at(-1),elapsed:Math.round(performance.now()-t)}];
};
const stats=async url=>{const x=await api(url);assert.equal(x.code,200);return x.body};
const shops=['03','07','10','11','12','13','14','15'].map(n=>'DEST_'+n);let done=false,heart=0;
const t0=Date.now();
(async()=>{
 // The preceding isolated burst can leave a non-repeating staff heartbeat for up to 14 seconds.
 // Allow it to age out without forcing a disconnect or clearing previous transactions.
 let old=await stats('/api/pos/health');
 if(old.online.length&&!old.active&&!old.paired)console.log('Waiting for the previous rehearsal desk to go offline.');
 for(let count=0;old.online.length&&!old.active&&!old.paired&&count<16;count++){
  await delay(1000);old=await stats('/api/pos/health');
 }
 result.waitForDeskMs=Date.now()-t0;
 assert.ok(!old.active&&!old.paired&&old.native);
 const first=await stats('/api/ops/ledger'),events=await stats('/api/ops/events.csv');
 if(first.payment_net!==0||old.online.length||/\b(?:ISSUED|REQUESTED|SETTLED)\b/.test(events))throw Error('Fresh rehearsal data required.');
 assert.equal((await api('/api/pos/reopen',{})).code,200);
 const desk=await api('/api/counter/state');assert.ok(desk.cookie);const A=desk.cookie;
 const clerk=async()=>{const r=await api('/api/counter/state',null,A);assert.equal(r.code,200);return r.body};
 const act=(target,action,b={})=>api('/api/counter/act',{sid:target.sid,res:target.res,action,...b},A);
 result.stage='event listeners';
 await Promise.race([series(40,startStream),delay(18000,0,{ref:false}).then(()=>{throw Error('events timeout')})]);
 for(let z=1;z<=3;z++){
   if(z>1)assert.equal((await api('/api/pos/reopen',{})).code,200);
   const round={number:z};result.rounds.push(round);
   result.stage='issue';assert.equal((await clerk()).current.length,0);heart++;
   const issued=await series(40,i=>api('/api/pos/issue',{event_id:'test-table-'+z+'-'+i,party:2}));
   assert.equal(new Set(issued.map(x=>x.body.token)).size,40);
   const bills=issued.map(x=>x.body.token),visits=await series(40,i=>api('/s/'+bills[i]));
   assert.ok(visits.every(v=>v.code===200&&v.cookie));assert.equal(new Set(visits.map(v=>v.cookie)).size,40);
   const guest=(i,body=null,tail='')=>api('/api/slip/'+bills[i]+tail,body,visits[i].cookie);
   const states=await series(40,i=>guest(i));assert.ok(states.every(e=>e.body.status==='READY'&&e.body.items.length===8));
   const asks=states.map(({body:r},i)=>{const x=r.items.find(a=>a.sid===shops[i%8]);return {sid:x.sid,version:x.version,revision:r.revision,party:2,adult:x.kind==='bar',consent:false}});
   result.stage='contention';
   const [answers,bench]=await batch(40,i=>guest(i,asks[i],'/ask'));
   round.requestMs=bench;const winners=new Map();
   answers.forEach(({body:b,code},i)=>{
     if(code===200){assert.equal(b.status,'REQUESTED');assert.equal(b.sid,shops[i%8]);assert.equal(winners.has(b.sid),false);winners.set(b.sid,i)}
     else{assert.equal(code,409);assert.equal(b.status,'NOT_AVAILABLE')}
   });
   round.acceptedRequests=winners.size;round.conflicts=answers.filter(x=>x.code===409).length;
   assert.equal(winners.size,8);assert.equal(round.conflicts,32);
   const waiting=(await clerk()).current;assert.equal(waiting.length,8);heart++;
   assert.ok(waiting.every(v=>v.status==='REQUESTED'));
   {
     const after=await series(40,i=>guest(i));
     assert.equal(after.filter(v=>v.body.status==='READY'&&v.body.items.length===0&&!v.body.code).length,32);
     assert.equal(after.filter(v=>v.body.status==='REQUESTED').length,8);
   }
   result.stage='two replies for each inquiry';
   const accepted=await series(16,i=>act(waiting[i%8],'yes'));
   assert.equal(accepted.filter(r=>r.code===200&&r.body.status==='HELD').length,8);
   assert.equal(accepted.filter(r=>r.code===409).length,8);
   const held=(await clerk()).current;heart++;assert.ok(held.length===8&&held.every(v=>v.status==='HELD'));
   const totals=await stats('/api/ops/ledger');assert.equal(totals.payment_net,148000*(z-1));assert.ok(totals.balanced);
   const cards=await series(8,i=>guest(winners.get(held[i].sid)));
   const numbers=cards.map(c=>c.body.code);assert.ok(numbers.every(n=>/^\d{6}$/.test(n)));assert.equal(new Set(numbers).size,8);round.uniqueCodes=8;
   result.stage='check-in';
   const entered=await series(8,i=>act(held[i],'check',{code:numbers[i]}));assert.ok(entered.every(r=>r.code===200&&r.body.status==='CHECKED_IN'));
   result.stage='duplicate payment';
   const [paid,bench2]=await batch(24,i=>act(held[i%8],'pay',{amount:15000+1000*shops.indexOf(held[i%8].sid)}));
   round.payMs=bench2;round.paymentResponses=paid.reduce((a,x)=>{a[x.code]=(a[x.code]||0)+1;return a},{});
   assert.ok(paid.every(x=>x.code===200));const settled=await stats('/api/ops/ledger');
   assert.ok(settled.balanced);assert.equal(settled.payment_net,148000*z);assert.equal(settled.fees,8880*z);
   const checked=await series(8,i=>guest(winners.get(shops[i])));
   assert.ok(checked.every(({body:v},i)=>v.status==='SETTLED'&&v.amount===15000+1000*i&&!v.code));
   result.stage='leave';
   const cleared=await series(8,i=>act(held[i],'leave'));assert.ok(cleared.every(x=>x.code===200));
   assert.equal((await clerk()).current.length,0);heart++;
   const data=await stats('/api/ops/events.csv');
   const count=k=>(data.match(new RegExp('\\b'+k+'\\b','g'))||[]).length;
   const ledger={paid:count('SETTLED'),held:count('HELD'),checked:count('CHECKED_IN'),leaves:count('TABLE_CLEARED'),request:count('REQUESTED')};
   round.cumulative={net:settled.payment_net,fees:settled.fees,balanced:settled.balanced,csv:ledger};
   assert.ok(Object.values(ledger).every(n=>n===z*8));
   const health=await stats('/api/pos/health');assert.ok(!health.active&&health.native);round.active=health.active;
   save();console.log('round',z,'total',round.cumulative,'asking',round.requestMs);
 }
 await delay(900);result.sse.minSignals=Math.min(...rows.map(x=>x.signals));result.sse.maxSignals=Math.max(...rows.map(x=>x.signals));
 assert.ok(result.sse.started===40&&result.sse.initial===40&&!result.sse.ended&&!result.sse.errors&&result.sse.minSignals>3);
 assert.equal(result.http[500]||0,0);result.totalMs=Date.now()-t0;
 result.pass=true;result.stage='complete';result.counterReads=heart;console.log('streams',JSON.stringify(result.sse),'http',JSON.stringify(result.http));
})().catch(e=>{result.failure={name:e.name,line:e.stack?.split('\n').find(s=>s.includes('table-load.cjs:'))?.match(/cjs:(\d+):/)?.[1]};console.log('failed',result.stage,result.failure);process.exitCode=1}).finally(()=>{done=true;for(const req of clients)req.destroy();save()});
