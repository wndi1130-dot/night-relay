'use strict';
// Stable hit areas, labels, keyboard paths and scene reflow on a disposable demo workstation.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
const look=process.env.NR_LOOK||'print';
if(!['print','night','sun'].includes(look))throw Error('Unknown theme');
const toneReport=process.env.NR_CONTRAST==='1'?require('./tones.cjs'):null;
const screens=[[320,568],[360,640],[390,844],[412,818],[434,647],[490,683],[520,671],[568,320],[600,360],[667,375],[740,360],[844,390],[1024,768],[1366,768]];
function measure(){
 const visible=n=>!!(n.offsetWidth&&n.offsetHeight)&&!n.closest('[inert]')&&!n.matches('.skip-to:not(:focus)');
 const buttons=[...document.querySelectorAll('button,a[href],input,select,summary')].filter(visible);
 const issues=[],refs=[],miss=[];
 const inline=e=>e.id||e.dataset.act||e.dataset.op||e.className||e.tagName;
 const hit=e=>{const r=e.getBoundingClientRect();return [Math.round(r.width),Math.round(r.height)]};
 for(const x of buttons){
   const [w,h]=hit(x);
   if(w<44||h<44)issues.push([inline(x),w,h]);
   if(!(x.getAttribute('aria-label')||x.getAttribute('aria-labelledby')||x.innerText.trim()||x.labels?.length))miss.push(inline(x));
 }
 for(const node of document.querySelectorAll('main *,.drawer *')){
   if(!visible(node)||node.closest('svg,.map-tile,.sr-only,.others,.primary-art,script')||node.classList.contains('shade'))continue;
   const r=node.getBoundingClientRect();
   if(r.width>2&&(r.x< -1.5||r.right>innerWidth+1.5))refs.push(inline(node));
 }
 const q=sel=>document.querySelector(sel)?.getBoundingClientRect(),title=q('h1'),train=q('.night-train');
 const menu=[...document.querySelectorAll('.choice')];
 return {width:innerWidth,height:innerHeight,x:document.documentElement.scrollWidth-innerWidth,small:issues,over:refs,missing:miss.length,labels:miss,controls:buttons.length,
   maxChoice:menu.length?Math.round(Math.max(...menu.map(n=>n.getBoundingClientRect().bottom))):null,
   firstAsk:document.querySelector('[data-act=ask]')?Math.round(q('[data-act=ask]').bottom):null,
   train:title&&train?Math.round((train.top-title.bottom)*10)/10:null}
}
(async()=>{
 const browser=await chromium.launch({channel:'chrome',headless:true});
 const result={look,tones:[],scenes:[],keyboard:{},errors:[],browser:browser.version(),screen_reader_audio:false};
 let phase='init';
 try{
  const open=async (mobile=false,size={width:390,height:844})=>{
   const p=await browser.newPage({viewport:size,locale:'ko-KR',timezoneId:'Asia/Seoul',isMobile:mobile,hasTouch:mobile,deviceScaleFactor:1,reducedMotion:'reduce'});
   p.setDefaultTimeout(7500);p.on('pageerror',e=>result.errors.push(e.name));return p;
  };
  const owner=await open(false,{width:320,height:640});
  const post=async(url,data)=>{
    const t=await owner.request.post(base+url,{data});assert.equal(t.status(),200);return t.json()
  };
  await post('/api/ops/demo/reset-all',{scenario:'standard'});await owner.goto(base+'/counter');await owner.locator('.waiting').waitFor();
  const snapshot=async(p,name)=>{
   phase=name;
   await p.evaluate(async()=>{await document.fonts.ready;await Promise.all([...document.images].map(x=>x.decode().catch(()=>{})));await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))});
   const row={scene:name,...await p.evaluate(measure)};
   result.scenes.push(row);
   if(toneReport)result.tones.push(await toneReport(p,name));
   if(process.env.NR_SCREENSHOTS==='all'||row.x>0||row.small.length||row.over.length||row.missing){
    await p.screenshot({path:path.join(out,'handset-'+name+'.png'),animations:'disabled',fullPage:true});
   }
  };
  const tap=(p,key,val)=>p.locator('button[data-act='+key+']'+(val?'[data-value='+val+']':'')).first().tap();
  const head=await post('/api/pos/issue',{event_id:'case-wall',party:2});
  for(const lang of ['ko','en','ja','zh']){
    const p=await open(true);
    const target=base+'/s/'+head.token+'?lang='+lang+'&look='+look;
    await p.goto(target);
    await p.locator('.choice').first().waitFor();
    for(const [width,height] of screens){
      const key=lang+'-'+width;
      await p.setViewportSize({width,height});await snapshot(p,key);
      if(![320,390,520].includes(width))continue;
      await tap(p,'choose','cafe');await p.locator('[data-act=ask]').first().waitFor();
      await snapshot(p,key+'-offers');
      assert.equal(await p.locator('[data-act=consent]').count(),0);
      assert.equal(await p.locator('[data-relay=y]').count(),0);
      await tap(p,'back');await p.locator('.choice').first().waitFor();await tap(p,'consent');
      await tap(p,'choose','cafe');await p.locator('[data-relay=y]').first().waitFor();
      await snapshot(p,key+'-alternate');await tap(p,'consent');
      assert.equal(await p.locator('[data-act=consent]').count(),0);
      assert.equal(await p.locator('[data-relay=y]').count(),0);
      await tap(p,'rail');await snapshot(p,key+'-train-list');
      if(toneReport){
        await p.locator('.drawer').evaluate(el=>{el.scrollTop=el.scrollHeight});
        await p.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
        result.tones.push(await toneReport(p,key+'-train-list-bottom'));
      }
      await tap(p,'close');
      await p.waitForFunction(()=>history.state?.n===1);
      await tap(p,'back');await p.locator('.choice').first().waitFor();await tap(p,'choose','bar');
      await snapshot(p,key+'-adult');await tap(p,'drink','zero');await snapshot(p,key+'-zero');
      await tap(p,'back');await p.locator('.choice').first().waitFor();await tap(p,'choose','move');
      await snapshot(p,key+'-transport');await tap(p,'mode','subway');
      await snapshot(p,key+'-stops');await tap(p,'station-pick','KONKUK_L7');
      await snapshot(p,key+'-transfer');await p.locator('.itinerary summary').tap();
      assert.equal(await p.locator('details[open] .rail-code').count(),6);
      assert.deepEqual(await p.locator('details[open] .rail-code').allInnerTexts(),['211','212','727','728','729','730']);
      await snapshot(p,key+'-train-times');await p.locator('#home').tap();await p.waitForFunction(()=>history.state?.n===0);
      assert.equal(await p.locator('[data-act=consent]').getAttribute('aria-checked'),'false');
    }
    await p.close();
  }
  const wide=await open(false,{width:320,height:568}),proof=result.keyboard;
  const move=async(p,sel,activate=true)=>{
   phase='keys '+sel;
   for(let i=0;i<=32;i++){
     if(await p.evaluate(s=>document.activeElement.matches(s),sel)){
       if(activate)await p.keyboard.press('Enter');return;
     }
     await p.keyboard.press('Tab');
   }
   throw Error('Unreachable keyboard target');
  };
  await wide.goto(base+'/s/'+head.token+'?look='+look);await wide.locator('.choice').first().waitFor();
  await move(wide,'#to-main');await move(wide,'[data-act=choose][data-value=cafe]');
  await wide.locator('[data-act=ask]').first().waitFor();
  const snapshotAX=await wide.locator('body').ariaSnapshot();
  assert.ok(snapshotAX.includes('여기 문의 · 저녁정원')&&snapshotAX.includes('여기 문의 · 여름 한 컵'));proof.distinctActions=true;
  await move(wide,'[data-act=rail]');await wide.locator('.drawer').waitFor();
  await wide.keyboard.press('Shift+Tab');assert.ok(await wide.evaluate(()=>document.activeElement.matches('[data-act=rail-pick]')));
  await wide.keyboard.press('Tab');assert.ok(await wide.evaluate(()=>document.activeElement.matches('.x')));
  await wide.keyboard.press('Escape');await wide.waitForFunction(()=>history.state?.n===1);
  assert.equal(await wide.evaluate(()=>document.activeElement.dataset.act),'rail');proof.trapAndReturn=true;
  await move(wide,'[data-act=ask][data-value=DEST_03]');
  await owner.locator('[data-op=yes]').waitFor();await snapshot(owner,'shop-request');
  await move(owner,'[data-op=yes]');await wide.locator('#entry').waitFor();
  const secret=await wide.locator('#entry').innerText();assert.equal(secret.length,6);
  await snapshot(wide,'ko-320-map');await snapshot(owner,'shop-code');
  await move(wide,'[data-act=enlarge]');await snapshot(wide,'ko-320-expanded');
  await wide.keyboard.press('Escape');await wide.waitForFunction(()=>history.state?.n===0);
  assert.equal(await wide.evaluate(()=>document.activeElement.dataset.act),'enlarge');
  const timer=await owner.locator('#seconds').getAttribute('role');
  assert.equal(timer,'timer');assert.equal(await owner.locator('#slot').getAttribute('aria-live'),null);
  const msg=await owner.locator('#arrival').innerText();assert.ok(msg.includes('수락 완료')&&!msg.includes(secret));
  await move(owner,'#code',false);await owner.keyboard.type('123');await owner.keyboard.press('Enter');
  await owner.locator('#field-issue').waitFor();assert.equal(await owner.locator('#code').getAttribute('aria-invalid'),'true');
  assert.equal(await owner.locator('#code').getAttribute('aria-describedby'),'field-issue');proof.validation=true;
  await owner.keyboard.press('Control+a');await owner.keyboard.type(secret);await owner.keyboard.press('Enter');
  await owner.locator('#won').waitFor();await snapshot(owner,'shop-payment');
  await move(owner,'#won',false);await owner.keyboard.press('Control+a');await owner.keyboard.type('18000');await owner.keyboard.press('Enter');
  // The seated view already has a 'leave without payment' control. Wait for the paid view.
  await owner.locator('#slot .paid [data-op=leave]').waitFor();
  assert.ok((await owner.locator('#slot .paid h1').innerText()).includes('18,000'));
  await snapshot(owner,'shop-checkout');
  await move(owner,'[data-op=leave]');await owner.locator('.waiting').waitFor();
  proof.completed=true;proof.timers='quiet';proof.settled=(await (await owner.request.get(base+'/api/ops/ledger')).json()).payment_net;
  const fail=result.scenes.filter(r=>r.x!==0||r.small.length||r.missing||r.over.length||r.train<0||(r.maxChoice&&r.maxChoice>r.height+1));
  console.log('pages',result.scenes.length,'flags',fail.length,fail.slice(0,8).map(r=>[r.scene,r.x,r.small,r.over,r.missing,r.train,r.maxChoice]));
  if(toneReport){
    const flagged=result.tones.flatMap(r=>r.offenders);
    console.log('low contrast candidates',flagged.length,'in',result.tones.length,'checks');
    assert.equal(flagged.filter(r=>!r.guess).length,0);
  }
  assert.equal(fail.length,0);assert.equal(proof.settled,18000);assert.equal(result.errors.length,0);result.passed=true;
 }catch(e){console.error('last step',phase,e.name,e.stack?.split('\n').find(s=>s.includes('cjs:'))?.match(/cjs:(\d+):/)?.[1]);process.exitCode=1}
 finally{fs.writeFileSync(path.join(out,'handset.json'),JSON.stringify(result,null,2));console.log(result.keyboard);await browser.close()}
})().catch(e=>{console.error(e.name);process.exitCode=1});
