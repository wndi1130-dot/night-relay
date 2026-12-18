'use strict';
// Regression test for a multi-store demo tablet. Never run against a live demo.
const {chromium}=require(process.env.PW_ROOT||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const base=process.env.NR_TEST_ORIGIN,out=process.env.NR_QA;
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(base||'')||process.env.NR_LAB!=='ephemeral'||!out)throw Error('Isolated rehearsal database required');
(async()=>{
  const browser=await chromium.launch({channel:'chrome',headless:true});
  const ctx=await browser.newContext({locale:'ko-KR',viewport:{width:390,height:844}});
  const page=await ctx.newPage(),errors=[],guests=[];
  page.on('pageerror',e=>errors.push(e.name));page.setDefaultTimeout(8000);
  const post=async(url,data)=>{
    const res=await ctx.request.post(base+url,{data});
    assert.equal(res.status(),200);return res.json();
  };
  async function guest(i,sid){
    const c=await browser.newContext({locale:'ko-KR'});guests.push(c);
    const t=await post('/api/pos/issue',{event_id:'desk-queue-'+i,party:2});
    const url=base+'/api/slip/'+t.token;
    const visit=async()=>await (await c.request.get(url)).json();
    const s=await visit(),shop=s.items.find(x=>x.sid===sid);assert.ok(shop);
    const response=await c.request.post(url+'/ask',{data:{party:2,sid,version:shop.version,revision:s.revision}});
    assert.equal(response.status(),200);return {visit,cancel:()=>c.request.post(url+'/cancel',{data:{}})};
  }
  const counterChoice=name=>page.locator('.others button').filter({hasText:name});
  const write=report=>fs.writeFileSync(path.join(out,'staff-queue.json'),JSON.stringify(report,null,2));
  try{
    await post('/api/ops/demo/reset-all',{scenario:'standard'});
    await page.goto(base+'/counter');await page.locator('#slot .waiting').waitFor();
    const a=await guest(1,'DEST_03'),number=page.locator('#code'),won=page.locator('#won');
    await page.locator('[data-op=yes]').click();await number.waitFor();const digits=(await a.visit()).code;
    assert.equal(digits.length,6);await number.fill(digits.slice(0,3));await number.focus();
    const b=await guest(2,'DEST_07');
    await page.locator('.others .urgent').waitFor();
    assert.equal(await number.inputValue(),digits.slice(0,3));
    assert.equal(await page.evaluate(()=>document.activeElement.id),'code');
    assert.match(await counterChoice('여름 한 컵').innerText(),/새 문의 \d+초/);
    await counterChoice('여름 한 컵').click();assert.ok(await page.locator('[data-op=yes]').isVisible());assert.equal(await number.count(),0);
    await counterChoice('저녁정원').click();assert.equal(await number.inputValue(),digits.slice(0,3));
    await b.cancel();await page.locator('.others').waitFor({state:'hidden'});
    assert.equal(await number.inputValue(),digits.slice(0,3));
    await number.fill(digits);await page.locator('[data-op=check]').click();await won.fill('18137');
    const c=await guest(3,'DEST_10');await page.locator('.others .urgent').waitFor();
    assert.equal(await won.inputValue(),'18137');await page.locator('.others .urgent').click();await page.locator('[data-op=yes]').click();
    await counterChoice('입장 대기').first().click();await number.waitFor();
    assert.equal(await number.inputValue(),'');await number.fill('101');
    await counterChoice('저녁정원').click();assert.equal(await won.inputValue(),'18137');
    await c.cancel();await page.locator('.others').waitFor({state:'hidden'});assert.equal(await won.inputValue(),'18137');
    await page.locator('[data-op=pay]').click();await page.locator('[data-op=leave]').waitFor();
    assert.equal((await a.visit()).amount,18137);
    await page.locator('[data-op=leave]').click();
    assert.equal((await (await ctx.request.get(base+'/api/pos/health')).json()).active,0);
    assert.equal(errors.length,0);
    const report={guests:3,retainedFocus:true,retainedCode:true,isolatedCode:true,retainedAmount:true,settled:18137,active:0,pageErrors:0};
    write(report);console.log(JSON.stringify(report));
  }finally{
    for(const c of guests)await c.close();
    await browser.close();
  }
})().catch(e=>{console.error(e.name,'staff flow incomplete',e.stack?.split('\n').find(s=>s.includes('cjs:'))?.match(/cjs:(\d+):/)?.[1]);process.exitCode=1});
