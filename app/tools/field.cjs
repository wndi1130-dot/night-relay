'use strict';
// Requires a disposable local rehearsal server. Destroys its simulation data only.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium,webkit,firefox}=require(process.env.PW_ROOT||'playwright');
const base=process.env.NR_TEST_ORIGIN, out=process.env.NR_QA,engine=process.argv[2]||'chromium';
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
const kind={chromium,webkit,firefox}[engine];assert.ok(kind);
const store=path.join(out,'field-'+engine);fs.mkdirSync(store,{recursive:true});
const log={engine,pass:false,offsite:[],errors:[],cases:[],proofs:[]};
const save=()=>fs.writeFileSync(path.join(store,'field.json'),JSON.stringify(log,null,2));
let step='startup';
(async()=>{
  const b=await kind.launch({headless:true,...(engine==='chromium'?{channel:'chrome'}:{})});log.version=b.version();
  const open=async (width,height,locale='ko-KR')=>{
    const c=await b.newContext({locale,viewport:{width,height},timezoneId:'Asia/Seoul',
      ...(width<500?{hasTouch:true,...(engine==='firefox'?{}:{isMobile:true})}:{})});
    const p=await c.newPage();p.setDefaultTimeout(11000);
    p.on('pageerror',e=>log.errors.push(e.name+' '+String(e.message).split('/')[0].slice(0,70)));
    await c.route('**/*',r=>{const u=new URL(r.request().url());
      if(['data:','blob:'].includes(u.protocol)||u.origin===base)return r.continue();
      log.offsite.push(u.host);return r.abort()});
    return p
  };
  let host,phone,card,read;
  try{
    host=await open(1440,944);read=async(u,body)=>{
      const res=body?await host.request.post(base+u,{data:body}):await host.request.get(base+u);
      assert.ok(res.ok(),u.split('/').slice(0,3).join('/')+' '+res.status());return res.json()
    };
    const snap=async(p,k)=>{if(process.env.NR_PROOF_IMAGES!=='1')return;
      await p.waitForTimeout(365);await p.screenshot({path:path.join(store,k+'.png')});log.proofs.push(k)};
    const shape=async p=>assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'page width '+step);
    const start=await read('/api/pos/health');assert.equal(start.active,0);assert.equal(start.paired,0);
    await read('/api/ops/demo/reset-all',{scenario:'standard'});
    const op=k=>host.locator('[data-go='+k+']');
    const desk=host.frameLocator('#cashier'),preview=host.frameLocator('#visitor');
    const action=(id,src=desk)=>src.locator('[data-op='+id+']').first();
    const visitor=()=>host.locator('#visitor').getAttribute('src');
    const guest=(name,v)=>phone.locator('[data-act='+name+']'+(v?'[data-value='+v+']':'')).first();
    const state=async name=>phone.locator('body[data-phase="'+name+'"]').waitFor();
    const arrive=async()=>{
      const code=await phone.locator('#entry').innerText();assert.ok(/^[0-9]{6}$/.test(code));
      await desk.locator('#code').fill(code);await action('check').click();
      await state('CHECKED_IN');await desk.locator('#won').waitFor();
    };
    const go=async(name)=>{
      const prior=await visitor();
      if(!await op(name).isVisible())await host.locator('#guide summary').click();
      await op(name).click();
      await host.waitForFunction(old=>document.querySelector('#visitor').getAttribute('src')!==old,prior);
      await preview.locator('[data-value=cafe]').first().waitFor();
    };
    const freshPhone=async(lang='ko',size=390)=>{
      if(phone)await phone.context().close();
      phone=await open(size,818,({ko:'ko-KR',en:'en-US',ja:'ja-JP',zh:'zh-CN'})[lang]);
      const target=(await visitor()).split('?')[0];
      await phone.goto(base+target+'?lang='+lang);
      await state('READY');await guest('choose','cafe').waitFor();
    };
    const shop=async(sid='DEST_03',category='cafe')=>{
      await guest('choose',category).click();await guest('ask',sid).click();await state('REQUESTED');
      await action('yes').waitFor();await action('yes').click();await state('HELD');
    };
    step='presenter reload';
    let issued=0;host.on('request',r=>{if(['/api/pos/issue','/api/pos/round'].includes(new URL(r.url()).pathname))issued++});
    await host.goto(base+'/show');await preview.locator('[data-value=cafe]').first().waitFor();
    await desk.locator('.waiting').first().waitFor();const first=await visitor();
    await host.reload();await preview.locator('[data-value=cafe]').first().waitFor();
    assert.equal(await visitor(),first);assert.equal(issued,1);log.reload=true;
    const local=(await read('/api/pos/paper')).local;
    if(!local){
      step='A4 print and QR';
      card=await open(1030,900);
      await card.goto(base+'/ops/cards');await card.locator('#code-img').waitFor();
      const img=await card.locator('#code-img').getAttribute('src');
      assert.ok(img.endsWith(first.split('?')[0].split('/').at(-1))&&img.includes('/api/pos/print/'));
      assert.ok(!await card.locator('#print').isDisabled());await snap(card,'paper-card');
      if(engine==='chromium')await card.pdf({path:path.join(store,'print-A4.pdf'),printBackground:true,preferCSSPageSize:true});
      const ops=await open(1440,940);await ops.goto(base+'/ops');await ops.locator('#scan').click();
      await ops.locator('#qr-code').waitFor();assert.equal(await ops.locator('#qr-code').getAttribute('src'),img);
      await ops.context().close();log.a4Same=true;
    }
    step='staff withdrawal';
    await freshPhone('ja',360);await guest('consent').click();await shop();
    if(card){
      await card.locator('#code-img').waitFor({state:'hidden'});assert.ok(await card.locator('#print').isDisabled());
      await card.context().close();card=null;log.a4Invalidated=true;
    }
    await preview.locator('.on-phone').waitFor();assert.equal(await preview.locator('#entry').count(),0);
    await op('next').click();await host.locator('#notice').filter({hasText:'진행 중'}).waitFor();assert.equal(await visitor(),first);
    await host.reload();await preview.locator('.on-phone').waitFor();assert.equal(await visitor(),first);
    assert.ok(await host.locator('#qr').isHidden());assert.equal(issued,2);
    host.once('dialog',d=>d.dismiss());await action('withdraw').click();await action('withdraw').waitFor();
    assert.equal((await read('/api/pos/health')).active,1);
    host.once('dialog',d=>d.accept());await action('withdraw').click();await state('WITHDRAWN');
    assert.equal(await phone.locator('#entry,.streetmap,[data-act=save]').count(),0);
    assert.ok((await phone.locator('main').innerText()).includes('お店の都合'));await shape(phone);await snap(phone,'withdrawn');
    assert.equal((await read('/api/pos/report')).withdrawn,1);
    log.withdrawn=true;
    step='public data replay';
    for(const [key,age,count] of [['city',276,2],['past',1208,0]]){
      await go(key);await freshPhone('ko');await guest('choose','cafe').click();
      const latest=await read('/api/ops/state');
      assert.equal(latest.gate_snapshot.source_mode,'REPLAY');
      assert.equal(latest.gate_snapshot.age_sec,age);
      await phone.locator('.source-caption').filter({hasText:'재생'}).waitFor();
      if(count)await guest('ask').waitFor();else await phone.locator('.empty h2').filter({hasText:'오래'}).waitFor();
      assert.equal(await phone.locator('[data-act=ask]').count(),count);
      await shape(phone);await snap(phone,key);
      if(count){
        await guest('ask','DEST_03').click();await action('yes').click();await state('HELD');
        await guest('cancel').click();await guest('agree').click();await state('CANCELLED');
      }else await desk.locator('#slot').filter({hasText:'관측 기한'}).waitFor();
      log.cases.push({key,age,count});
    }
    step='last train and return path';
    await go('late');await freshPhone('en',375);
    await guest('rail').click();await guest('rail-pick','JAMSIL').click();
    await guest('choose','cafe').click();await guest('ask','DEST_07').waitFor();
    assert.equal(await phone.locator('[data-act=ask]').count(),1);
    await guest('ask','DEST_07').click();await action('yes').click();await state('HELD');
    await arrive();await phone.locator('#map .map-copy').filter({hasText:'228 m'}).waitFor();
    const fromShop='37.545119,127.054066';
    const link=async o=>decodeURIComponent(await o.locator('[data-external=map]').first().getAttribute('href'));
    assert.ok((await link(phone)).includes(fromShop));await snap(phone,'walk-back');await shape(phone);
    await guest('return-train').click();await phone.locator('.tip').filter({hasText:'23:42'}).waitFor();
    await guest('access').click();await phone.locator('#sheet .map-copy').filter({hasText:'228 m'}).waitFor();
    assert.ok((await link(phone.locator('#sheet'))).includes(fromShop));await snap(phone,'walk-dialog');
    await phone.locator('#sheet .x').click();await phone.locator('#sheet').waitFor({state:'hidden'});
    await phone.locator('#home').click();await desk.locator('#won').fill('18000');await action('pay').click();await state('SETTLED');
    await guest('travel').click();await guest('mode','taxi').click();await guest('station-pick','JAMSIL').click();
    assert.ok((await link(phone)).includes(fromShop));await shape(phone);
    await guest('back').click();await guest('custom').click();
    await phone.locator('#custom-place').fill('Seoul Station');
    assert.equal(new URL(await phone.locator('#custom-route').getAttribute('href')).searchParams.get('origin'),fromShop);
    await phone.locator('#sheet .x').click();await phone.locator('#home').click();
    log.journey={departure:'second venue',stationWalk:228,train:'23:42',custom:true,taxi:true};
    step='two corrections on the same payment';
    const refund=async(root,value)=>{
      await root.locator('summary').first().click();
      await root.locator('[name=refund]').first().fill(value);
      host.once('dialog',d=>d.accept());await action('refund',root).click();
    };
    await refund(desk.locator('#slot'),'2000');
    await desk.locator('#slot h1').filter({hasText:'16,000'}).waitFor();
    await phone.locator('.ticket-footer').filter({hasText:'16,000'}).waitFor();
    await action('leave').click();await desk.locator('.waiting').waitFor();
    await desk.locator('#choices').click();await action('history').click();
    await desk.locator('#history summary').first().waitFor();await refund(desk.locator('#history'),'16000');
    await state('REFUNDED');await desk.locator('#history').filter({hasText:'전액 환불 완료'}).waitFor();
    await desk.locator('#choices').click();
    let r=await read('/api/pos/report');
    assert.equal(r.teams,3);assert.equal(r.attempts,3);assert.equal(r.paid,0);assert.equal(r.refund_krw,18000);assert.equal(r.net_krw,0);
    const ledger=await read('/api/ops/ledger');assert.ok(ledger.balanced);assert.equal(ledger.fees,0);
    assert.equal(ledger.lines.length,9);log.refund={first:2000,afterExit:16000,net:r.net_krw,fees:ledger.fees};
    step='restore an active claim when scanning a second receipt';
    await go('next');await freshPhone('zh',360);await shop('DEST_10','grill');
    const linkA=new URL(phone.url()).pathname;
    await go('issue');const second=(await visitor()).split('?')[0];assert.notEqual(linkA,second);
    await phone.goto(base+second);await phone.locator('a[href="/resume-visit"]').first().click();await state('HELD');
    assert.equal(new URL(phone.url()).pathname,linkA);await guest('cancel').click();await guest('agree').click();
    await state('CANCELLED');log.recoveredClaim=true;
    step='final state';
    await go('next');const health=await read('/api/pos/health');assert.equal(health.active,0);assert.equal(health.paired,0);
    assert.equal(health.source,'DEMO');assert.equal(health.clock,'21:20');
    r=await read('/api/pos/report');assert.equal(r.teams,4);assert.equal(r.withdrawn,1);assert.equal(r.cancelled,2);
    assert.equal(log.errors.length,0);assert.equal(log.offsite.length,0);log.final=r;log.pass=true;
    console.log(JSON.stringify({engine,passed:log.pass,teams:r.teams,received:r.net_krw,cases:log.cases,errors:log.errors.length}));
  } finally{save();await b.close()}
})().catch(e=>{log.step=step;log.problem=e.name+': '+e.message.split('\n')[0].slice(0,132);
  console.log(step,log.problem,e.stack?.split('\n').filter(l=>l.includes('field.cjs:')).slice(-2).map(s=>s.split('field.cjs:').at(-1)));
  save();process.exitCode=1});
