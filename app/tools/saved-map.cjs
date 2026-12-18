'use strict';
// Browser canvas regression. Use a disposable local server. Never writes live codes or URLs.
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const host=process.env.NR_TEST_ORIGIN,dir=process.env.NR_QA,engine=process.argv[2]||'chromium';
const browser=require(process.env.PW_ROOT||'playwright');
if(!/^http:\/\/127\.0\.0\.1:18\d{3}$/.test(host||'')||process.env.NR_LAB!=='ephemeral'||!dir)
  throw Error('Use an isolated rehearsal database and output folder');
if(!['chromium','webkit','firefox'].includes(engine))throw Error('Unknown browser');
const target=path.join(dir,'saved-map-'+engine+'.json');
const report={engine,version:null,mode:'offline canvas, simulated codes and deadlines',count:0,external:0,errors:0,
  size:[1080,1800],cases:[],passed:false};
async function draw({sid,lang,index}){
  const districts=JSON.parse(document.getElementById('district').textContent);
  const tr=k=>Words[k].split('|')[['ko','en','ja','zh'].indexOf(lang)];
  const d=districts.dest[sid],panel=document.createElement('div');
  panel.innerHTML=Atlas.paint(districts,sid,lang,tr,null,false,'DAY');
  const before=index%2===0,time=before?'21:53':'00:06',date=before?'12.15':'12.16';
  const deadline=Date.parse('2026-'+date.replace('.','-')+'T'+time+':11+09:00')/1000;
  const layout={sid,code:before?'838688':'001722',deadline,walk:4};
  const proto=CanvasRenderingContext2D.prototype,paint=proto.fillText,calls=[];
  proto.fillText=function(s){calls.push(String(s));return paint.apply(this,arguments)};
  let c;
  try{c=await Atlas.ticket(d,panel.querySelector('.streetmap'),layout,lang,before?2:1)}
  finally{proto.fillText=paint}
  const p=c.getContext('2d');
  function nonempty(x,y,w,h,test=(r,g,b)=>r<143&&g<143&&b<143){
    const data=p.getImageData(x,y,w,h).data;
    let n=0;
    for(let i=0;i<data.length;i+=4)if(test(data[i],data[i+1],data[i+2]))n++;
    return n;
  }
  // B's place: the corner (two streets), the street (one), or for an unnamed alley the shop's own name, as atlas.js draws it
  const roads=d.cross.slice(0,2),named=Words.shops[sid.slice(-2)]?.[0]?.split('|')||[];
  const local=roads.join(' × ')||named[0];
  return {
    sid,lang,size:[c.width,c.height],offline:!navigator.onLine,
    content:[date,time,layout.code,d.metres+' m',local,tr('mapHint'),tr('saveHint')].every(v=>calls.includes(v)),
    roman:roads.length?calls.some(v=>(roads.length<2||v.includes(' × '))&&/(ro|gil)\b/i.test(v)&&!/[가-힣]/.test(v)):calls.includes(named[1]),
    drawn:{
      code:nonempty(40,529,557,139,(r,g,b)=>r<90&&g<120&&b>130),
      time:nonempty(661,536,268,129),date:nonempty(920,475,119,58),
      path:nonempty(49,692,982,652,(r,g,b)=>r<80&&g<120&&b>165),
      start:nonempty(116,1370,702,80),end:nonempty(115,1457,918,61),
      secondLine:nonempty(115,1519,918,56),
      warning:nonempty(50,1661,980,58,(r,g,b)=>r>120&&g<100&&b<100)
    }
  };
}
(async()=>{
  const b=await browser[engine].launch({headless:true,...(engine==='chromium'?{channel:'chrome'}:{})});
  report.version=b.version();
  try{
    const page=await b.newPage({locale:'ko-KR',timezoneId:'Asia/Seoul',viewport:{width:390,height:844},
      hasTouch:true,...(engine!=='firefox'?{isMobile:true}:{})});
    page.on('pageerror',()=>report.errors++);
    await page.route('**/*',route=>{
      if(new URL(route.request().url()).origin===host)return route.continue();
      report.external++;return route.abort();
    });
    const r=await page.request.post(host+'/api/pos/issue',{data:{event_id:'drawing-'+engine+'-'+Date.now(),party:2}});
    assert.equal(r.status(),200);
    const receipt=await r.json();
    await page.goto(host+'/s/'+receipt.token);await page.locator('[data-act=choose]').first().waitFor();   // night-glass menu tiles (was .choice)
    await page.evaluate(()=>document.fonts.ready);
    const ids=await page.evaluate(()=>Object.keys(JSON.parse(document.getElementById('district').textContent).dest).filter(x=>x.startsWith('DEST_')));
    assert.ok(ids.length>=8,'venues '+ids.length);   // 16 venues since the 12-16 catalogue; every one is drawn
    await page.context().setOffline(true);
    await page.locator('body.unplugged').waitFor({timeout:8500});
    for(const sid of ids)for(const lang of ['ko','en','ja','zh']){
      const c=await page.evaluate(draw,{sid,lang,index:report.count++});
      assert.deepEqual(c.size,report.size);
      assert.ok(c.offline&&c.content&&c.roman,'missing passage or date in '+sid+'/'+lang);
      for(const [region,n] of Object.entries(c.drawn))assert.ok(n>250,'empty pixels in '+region+' '+sid+'/'+lang);
      report.cases.push({sid,lang,drawn:c.drawn});
    }
    await page.context().setOffline(false);
    assert.equal(report.count,ids.length*4);assert.equal(report.external,0);assert.equal(report.errors,0);
    report.passed=true;
  }finally{
    await b.close();
    fs.mkdirSync(dir,{recursive:true});
    fs.writeFileSync(target,JSON.stringify(report,null,2));
    console.log(JSON.stringify({...report,cases:undefined}));
  }
})().catch(e=>{console.error(e.name,e.name==='AssertionError'?e.message.slice(0,135):'drawing test failed');process.exitCode=1});
