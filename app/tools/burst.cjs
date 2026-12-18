'use strict';
// Local rehearsal only. Fresh test database and no outside traffic.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const site=process.env.NR_TEST_ORIGIN,root=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(site||'')||!root||process.env.NR_LAB!=='ephemeral')throw Error('Set up an isolated rehearsal server.');
const result={origin:'loopback-only',simulation:true};
const req=async(route,data,cookie)=>{
 const r=await fetch(site+route,{headers:{...(cookie?{cookie}:{}),...(data?{'content-type':'application/json'}:{})},...(data?{method:'POST',body:JSON.stringify(data)}:{}),signal:AbortSignal.timeout(15000)});
 const content=r.headers.get('content-type')||'';
 return {code:r.status,b:content.includes('application/json')?await r.json():await r.text(),cookie:(r.headers.get('set-cookie')||'').split(';')[0]};
};
const many=(n,f)=>Promise.all(Array.from({length:n},(_,i)=>f(i)));
const measure=async (n,f)=>{
 let start=performance.now(),times=[];let items=await many(n,async i=>{let t=performance.now(),x=await f(i);times.push(Math.round(performance.now()-t));return x});
 times.sort((a,b)=>a-b);
 return [items,{n,p50:times[Math.ceil(n*.5)-1],p95:times[Math.ceil(n*.95)-1],max:times.at(-1),all:Math.round(performance.now()-start)}]
};
(async()=>{
 const clear=async()=>assert.equal((await req('/api/ops/demo/reset-all',{scenario:'standard'})).code,200);
 await clear();await req('/api/counter/state');
 const [issued,ts]=await measure(40,i=>req('/api/pos/issue',{event_id:'rush-'+i,party:2}));
 assert.ok(issued.every(x=>x.code===200));assert.equal(new Set(issued.map(x=>x.b.token)).size,40);result.issued=ts;
 const [visits,vs]=await measure(40,async i=>req('/s/'+issued[i].b.token));assert.ok(visits.every(x=>x.code===200&&x.b.includes('night')&&x.cookie));
 result.open=vs;assert.equal(new Set(visits.map(x=>x.cookie)).size,40);
 const [states,gs]=await measure(40,i=>req('/api/slip/'+issued[i].b.token,null,visits[i].cookie));
 assert.ok(states.every(x=>x.code===200&&x.b.status==='READY'&&x.b.items.some(k=>k.sid==='DEST_03')));result.state=gs;
 const specs=states.map((row,i)=>{let item=row.b.items.find(k=>k.sid==='DEST_03');return {version:item.version,sid:item.sid,party:2,revision:row.b.revision}});
 const [asked,as]=await measure(40,i=>req('/api/slip/'+issued[i].b.token+'/ask',specs[i],visits[i].cookie));
 result.action=as;result.http=asked.reduce((a,x)=>({...a,[x.code]:(a[x.code]||0)+1}),{});result.attempts=asked.reduce((a,x)=>({...a,[x.b.status]:(a[x.b.status]||0)+1}),{});
 assert.equal(asked.filter(x=>x.b.status==='REQUESTED').length,1);assert.equal(asked.filter(x=>x.code===409).length,39);
 const index=asked.findIndex(x=>x.b.status==='REQUESTED');const {b:desk}=await req('/api/counter/state');assert.equal(desk.current.length,1);
 const alive=await req('/health');assert.equal(alive.code,200);result.healthy=alive.b.service==='night-relay';
 const target=desk.current[0];
 const answers=await many(6,()=>req('/api/counter/act',{sid:target.sid,res:target.res,action:'yes'}));
 result.accepted=answers.map(a=>a.code);assert.equal(result.accepted.filter(x=>x===200).length,1);assert.ok(answers.every(a=>a.code===409||a.code===200));
 const final=await req('/api/slip/'+issued[index].b.token,null,visits[index].cookie);assert.equal(final.b.status,'HELD');assert.equal(final.b.code.length,6);
 const check=await req('/api/counter/state');assert.equal(check.b.current.length,1);assert.equal(check.b.current[0].status,'HELD');result.after=check.b.current.length;
 const revenue=await req('/api/ops/ledger');assert.equal(revenue.b.payment_net,0);assert.equal(revenue.b.fees,0);result.onHoldAmount=0;
 const cancel=await req('/api/slip/'+issued[index].b.token+'/cancel',{},visits[index].cookie);assert.equal(cancel.b.status,'CANCELLED');
 const left=await req('/api/counter/state');assert.equal(left.b.current.length,0);result.active=left.b.current.length;
 await clear();result.pass=true;
})().catch(e=>{console.error(e.message.slice(0,150));process.exitCode=1}).finally(()=>{fs.writeFileSync(path.join(root,'burst.json'),JSON.stringify(result,null,2));console.log(JSON.stringify(result))});
