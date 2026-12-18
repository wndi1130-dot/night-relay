'use strict';
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
(async()=>{
 const b=await chromium.launch({channel:'chrome',headless:true});
 const result={scene:[],recovered:[],posts:0,output:'incomplete',errors:[]},log=(s)=>{result.scene.push(s)};
 try{
   const counter=await b.newPage({locale:'ko-KR'});
   const user=await b.newPage({locale:'ko-KR',viewport:{width:390,height:844},isMobile:true,hasTouch:true,deviceScaleFactor:1});
   const post=async(url,data)=>{const r=await counter.request.post(base+url,{data});assert.equal(r.status(),200);return r.json()};
   for(const p of [user,counter]){p.setDefaultTimeout(6500);p.on('pageerror',e=>result.errors.push(e.name))}
   user.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/ask'))result.posts++});
   await post('/api/ops/demo/reset-all',{scenario:'standard'});await counter.goto(base+'/counter');await counter.locator('.waiting').waitFor();
   await user.goto(base+'/health');
   const t=await post('/api/pos/issue',{event_id:'gesture-test',party:2});
   await user.goto(base+'/s/'+t.token);
   const tap=(act,value)=>user.locator('[data-act='+act+']'+(value?'[data-value='+value+']':'')).first().tap();
   const scene=async(view,drawer=false,phase='READY')=>{
     await user.waitForFunction(([view,drawer,phase])=>document.body.dataset.scene===view&&document.body.dataset.phase===phase&&!!document.querySelector('.drawer')===drawer,[view,drawer,phase]);
     assert.equal(new URL(user.url()).pathname,'/s/'+t.token);
     assert.ok(await user.evaluate(()=>Object.keys(history.state||{}).every(k=>['n','nr'].includes(k))));
     log(view+'/'+phase+(drawer?'+drawer':''))
   };
   await scene('start');await tap('choose','cafe');await tap('rail');await scene('offers',true);
   await user.goBack();await scene('offers');
   await user.goForward();await scene('offers',true);
   await tap('rail-pick','JAMSIL');await scene('offers');
   await user.locator('[data-act=ask]').first().waitFor();assert.ok((await user.locator('.trip-toggle').innerText()).includes('잠실'));
   await user.goBack();await scene('start');
   await tap('choose','move');await scene('travel');
   await tap('mode','subway');await scene('stops');await tap('station-pick','KONKUK_L7');await scene('route');
   await tap('enlarge');await scene('route',true);await user.goBack();await scene('route');
   await tap('back');await scene('stops');
   await user.goBack();await scene('travel');
   await tap('mode','taxi');await scene('stops');await tap('custom');await scene('stops',true);
   await user.locator('#custom-place').fill('서울역');const maps=new URL(await user.locator('#custom-route').getAttribute('href'));
   assert.equal(maps.searchParams.get('destination'),'서울역');assert.equal(maps.searchParams.get('travelmode'),'driving');
   await user.keyboard.press('Escape');await scene('stops');await user.locator('#home').tap();await scene('start');
   await tap('choose','cafe');await scene('offers');await tap('ask','DEST_03');await scene('start',false,'REQUESTED');
   await user.waitForFunction(()=>history.state?.n===0);
   await tap('cancel');await scene('start',true,'REQUESTED');await user.goBack();await scene('start',false,'REQUESTED');
   await counter.locator('[data-op=yes]').click();await scene('start',false,'HELD');
   const entry=await user.locator('#entry').innerText();
   await tap('enlarge');await scene('start',true,'HELD');await user.goBack();await scene('start',false,'HELD');
   assert.equal(await user.locator('#entry').innerText(),entry);
   await tap('cancel');await tap('agree');await scene('start',false,'CANCELLED');
   await user.waitForFunction(()=>history.state?.n===0);assert.equal(result.posts,1);
   await user.goBack();assert.equal(new URL(user.url()).pathname,'/health');result.homeLeavesReceipt=true;
   await post('/api/ops/demo/reset-all',{scenario:'standard'});
   for(const [l,tx] of [['ko','새 영수증'],['en','new receipt'],['ja','新しいレシート'],['zh','新小票']]){
      await user.setViewportSize({width:320,height:568});
      const r=await user.goto(base+'/s/'+t.token+'?lang='+l);assert.equal(r.status(),404);
      assert.ok((await user.locator('body').innerText()).includes(tx));assert.equal(await user.locator('nav a').count(),4);
      assert.ok(await user.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await user.screenshot({path:path.join(out,'rescan-'+l+'.png'),animations:'disabled',fullPage:true});
      result.recovered.push(l);
   }
   assert.equal(result.errors.length,0);result.output='passed';
 }finally{
   fs.writeFileSync(path.join(out,'guest-back.json'),JSON.stringify(result,null,2));
   console.log(result.output,result.scene.length,result.scene.at(-1),result.posts,result.recovered);
   await b.close();
 }
})().catch(e=>{console.error(e.name,e.stack?.split('\n').find(s=>s.includes('cjs:'))?.match(/cjs:(\d+):/)?.[1]);process.exitCode=1});
