'use strict';
// No Node or Playwright installation needed on the presentation laptop.
(async()=>{
  const report={step:'boot',pass:false,taps:0};
  const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const until=async(step,read)=>{
    report.step=step;
    const deadline=performance.now()+7500;
    while(performance.now()<deadline){
      const result=read();
      if(result)return result;
      await pause(70);
    }
    throw Error('wait');
  };
  try{
    const stage=()=>document.querySelector('#screen')?.contentDocument;
    const guest=()=>stage()?.querySelector('#visitor')?.contentDocument;
    const desk=()=>stage()?.querySelector('#cashier')?.contentDocument;
    const ready=e=>{
      if(!e||e.disabled||e.hidden||!e.getClientRects().length)return false;
      const doc=e.ownerDocument,win=doc.defaultView,style=win.getComputedStyle(e);
      if(style.visibility==='hidden'||style.display==='none'||Number(style.opacity)<.1)return false;
      e.scrollIntoView({block:'center',behavior:'instant'});
      const rect=e.getBoundingClientRect();
      if(rect.width<20||rect.height<20)return false;
      const hit=doc.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2);
      return hit&&e.contains(hit)?e:false;
    };
    async function tap(doc,key,step){
      const button=await until(step,()=>ready(doc()?.querySelector(key)));
      if(doc===guest)report.taps++;
      button.click();
    }
    function input(field,value){
      field.value=value;
      field.dispatchEvent(new Event('input',{bubbles:true}));
    }
    await until('open counter',()=>desk()?.querySelector('#slot .waiting'));
    await until('first receipt',()=>guest()?.querySelector('#menu'));
    const initial=stage().querySelector('#visitor').getAttribute('src');
    await pause(890);
    await tap(guest,'[data-act=choose][data-value=cafe]','cafe button');
    await tap(guest,'[data-act=ask][data-value=DEST_03]','inquiry button');
    await tap(desk,'[data-op=yes]','acceptance');
    const digits=await until('entry number',()=>guest()?.querySelector('#entry')?.innerText.trim());
    report.entry=/^\d{6}$/.test(digits)?6:0;
    if(!report.entry)throw Error('digits');
    report.map=!!await until('map',()=>{
      // A visible map with the walk drawn: the night route stage (2026-12-16 design) or the paper street map.
      // The paper map with its trail must exist either way, because the saved PNG is drawn from it.
      const m=guest()?.querySelector('#map .streetmap'),shown=e=>e&&e.getBoundingClientRect().width>100&&e.getBoundingClientRect().height>60;
      const night=guest()?.querySelector('.stage .walk-line')?.closest('.stage');
      return m&&m.querySelector('polyline.trail')&&(shown(m)||shown(night));
    });
    input(await until('entry input',()=>ready(desk()?.querySelector('#code'))),digits);
    await tap(desk,'[data-op=check]','check in');
    input(await until('amount',()=>ready(desk()?.querySelector('#won'))),'18000');
    await tap(desk,'[data-op=pay]','payment');
    await until('payment on guest',()=>guest()?.body?.dataset.phase==='SETTLED');
    await tap(desk,'[data-op=leave]','checkout');
    await until('released table',()=>desk()?.querySelector('#slot .waiting'));
    await tap(stage,'[data-go=next]','next demonstration');
    report.new=!!await until('fresh receipt',()=>stage()?.querySelector('#visitor')?.getAttribute('src')!==initial&&guest()?.querySelector('#menu'));
    report.pass=true;report.step='done';
  }catch{report.pass=false}
  await fetch('done',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(report)});
})();
