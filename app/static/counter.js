'use strict';
(()=>{
  const {el,esc,clock,money,request,watch,text,message}=NR;
  const local=document.body.dataset.pc==='1';
  const scoped=location.hash.slice(1);
  if(scoped)history.replaceState(null,'',location.pathname);
  if(window.parent!==window)document.body.classList.add('inset');
  let data,active=null,deadline=0,mutating=false,ready=false,sound=false,player,selected='',old='',last='',listing='';
  let listener,revision=0,hintTimer,live=true,latestAt=0,finishedAt=0;
  let pin=null,shown='',seenRequests=new Set(),keys=false;
  let payments=[],paymentEpoch=0;
  document.addEventListener('keydown',()=>{keys=true},true);
  document.addEventListener('pointerdown',()=>{keys=false},true);
  function inputIssue(id,description){
    const field=el(id),issue=el('field-issue');
    if(!field||!issue){flash(description);return}
    field.setAttribute('aria-invalid','true');field.setAttribute('aria-describedby','field-issue');
    issue.hidden=false;text('field-issue',description);field.focus();
  }
  // Keep unfinished input on this device and only for the same active visit and phase.
  const edits=new Map();
  function keepEntry(e){
    const field=e.target;
    if(!active||!['code','won'].includes(field.id))return;
    pin={res:active.res,status:active.status};
    if(e.type==='input'){
      edits.set(active.res,{status:active.status,id:field.id,value:field.value});
      field.removeAttribute('aria-invalid');field.removeAttribute('aria-describedby');
      if(el('field-issue')){el('field-issue').hidden=true;text('field-issue','')}
    }
  }
  el('slot').addEventListener('focusin',keepEntry);
  el('slot').addEventListener('input',keepEntry);
  const labels={ASK:'문의 받는 중',HELD:'자리 확보',CLOSED:'접수 마침',OCCUPIED:'이용 중',OPEN:'시험 중'};
  const historyLabel={STORE_WITHDRAWN:'수락 철회 · 표지 회수',TIMED_OUT:'시간 초과 · 접수 종료',EXPIRED:'미도착 · 표지 회수',CANCELLED:'취소됨 · 표지 확인',
      STOPPED:'접수 중단 · 표지 확인',DECLINED:'거절 · 접수 종료',TABLE_CLEARED:'퇴점 · 표지 회수',RELAY_SENT:'대체 문의 도착',RELAY_SKIPPED:'대체 조건 변경'};
  const badge=s=>`<span class="tag">${esc(s)}</span>`;
  const action=(act,label,cls='',value='')=>`<button type="button" data-op="${act}" data-value="${esc(value)}" class="${cls}" ${mutating?'disabled':''}>${label}</button>`;
  function flash(s,sticky=false){
    clearTimeout(hintTimer);el('note').hidden=!s;text('note',s);
    if(!sticky)hintTimer=setTimeout(()=>el('note').hidden=true,5200);
  }
  function play(reverse=false){
    if(!player||!sound)return;
    const tones=reverse?[740,494,370]:[494,740];
    for(let i=0;i<tones.length;i++){
      const o=player.createOscillator(),g=player.createGain(),start=player.currentTime+i*.13;
      o.type='sine';o.frequency.value=tones[i];
      g.gain.setValueAtTime(.0001,start);g.gain.exponentialRampToValueAtTime(.105,start+.015);
      g.gain.exponentialRampToValueAtTime(.0001,start+.25);
      o.connect(g).connect(player.destination);o.start(start);o.stop(start+.32);
    }
  }
  el('sound').onclick=async()=>{
    try{
      if(!player)player=new (window.AudioContext||window.webkitAudioContext)();
      await player.resume();sound=!sound;el('sound').setAttribute('aria-pressed',String(sound));
      text('sound',sound?'● 소리 켜짐':'소리 켜기');play();
      if(sound&&'wakeLock' in navigator){
        try{await navigator.wakeLock.request('screen')}catch{}
      }
    } catch{flash('기기 소리 설정을 확인해 주세요. 화면 알림은 계속 표시돼요.')}
  };
  function takeover(){
    payments=[];paymentEpoch++;el('list').replaceChildren();listing='';
    edits.clear();pin=null;shown='';seenRequests.clear();selected='';
    ready=false;active=null;deadline=0;document.body.dataset.stage='lost';
    el('choices').hidden=true;el('list').hidden=true;
    text('health','연결 필요');el('slot').innerHTML=`<section class="waiting"><span class="dial">↘</span><h1>점주 전용 QR을 <br>찍어 주세요.</h1><p>노트북에서 ‘점주 폰 연결’을 열면 <br>3분간 쓸 수 있는 QR이 나와요.</p></section>`;
    el('pending-list').replaceChildren();el('recent').replaceChildren();listener?.close();
  }
  function correction(item){
    const balance=item.remaining;
    if(!balance)return '<span>전액 환불 완료</span>';
    return `<details class="settings" data-refund="${esc(item.res)}">
      <summary>모의 환불 · 잔액 ${money(balance)}원</summary>
      <label>환불할 금액 (원)<input type="text" name="refund" inputmode="numeric" maxlength="9" autocomplete="off"></label>
      <div class="buttons"><button type="button" class="neutral" data-op="refund" data-value="${esc(item.res)}"
        aria-label="${esc(item.name)} 모의 환불 확인">환불 확인</button></div></details>`;
  }
  async function paymentHistory(){
    const id=++paymentEpoch;
    const result=await request('/api/counter/payments');
    if(id!==paymentEpoch||!ready||el('list').hidden)return;
    payments=result.items;
    el('history').innerHTML=payments.length?payments.map(item=>{
      const at=new Date((item.at+32400)*1000).toISOString().slice(5,19).replace('T',' ');
      return `<article class="settings"><b>${esc(item.name)}</b> · ${money(item.amount)}원
        <p>${at} · ${esc(item.res.slice(-5))}</p>${correction(item)}</article>`
    }).join(''):'<p>이 접수대에서 처리한 영수증 결제가 없어요.</p>';
  }
  function manage(){
    const sig=JSON.stringify(data.stores);
    if(listing===sig)return;
    listing=sig;payments=[];paymentEpoch++;
    el('list').innerHTML=action('history','담당 매장 최근 모의 결제·환불 12건','neutral block')+
      '<section id="history" aria-live="polite"></section>'+
      `<p>한 가게에 2인 테이블 한 개씩만 연결해요. <br>접수를 열면 60분 후 자동으로 닫혀요.</p>`+
      data.stores.map(v=>`<article class="settings" data-shop="${v.sid}"><div><b>${esc(v.name)}</b> <i>${v.renew_pair?'연결 갱신 필요':v.mode==='ASK'&&!v.inquiry_window?'신규 문의 마감':labels[v.mode]}</i></div>
      ${['CLOSED','ASK'].includes(v.mode)?`<div class="hours"><label>주문 마감<input type="text" inputmode="numeric" value="${v.last}" maxlength="5" name="order"></label>
      <label>영업 종료<input type="text" inputmode="numeric" value="${v.close}" maxlength="5" name="close"></label></div>
      <div class="buttons">${action('open',v.mode==='CLOSED'?'다시 열기':v.inquiry_window||v.renew_pair?'시간 적용':'한 시간 더','go',v.sid)}
      ${v.mode==='ASK'?action('pause','접수 중지','neutral',v.sid):''}</div>`:'<small>현재 방문이 끝나면 수정할 수 있어요.</small>'}</article>`).join('')+action('collapse','접수 화면으로','neutral block');
  }
  function revealMenu(show){
    if(!show){payments=[];paymentEpoch++;el('history')?.replaceChildren()}
    el('list').hidden=!show;el('choices').setAttribute('aria-expanded',String(show));
    text('choices',show?'관리 닫기 ×':'접수 관리 ↗');
    if(show)manage();
  }
  el('choices').onclick=()=>revealMenu(el('list').hidden);
  function desk(v){
    const req=v.status==='REQUESTED',held=v.status==='HELD',checked=v.status==='CHECKED_IN';
    const bar=`<div class="cn-line"><span></span></div>`;
    const cap=`<div class="kind">${badge(req?(v.leg===2?'두 번째 가게 요청':'새 문의'):held?'수락 완료':checked?'입장 완료':v.status==='REFUNDED'?'환불 확인':'결제 확인')}
        <span>${esc(v.name)}</span></div>`;
    const info=`<div class="from"><strong>${v.party}<small>명</small></strong>
       <p><b>${esc(v.origin)}</b>에서 <br>걸어서 약 ${v.walk}분</p></div>`;
    if(req)return `<section class="coupon request">${cap}${info}
       <div class="left"><strong id="seconds" role="timer" aria-label="응답까지 남은 초">${v.reply||''}</strong><b>초 안에 <br>답해 주세요</b></div>${bar}
       <p>빈 테이블이 있으면 수락해 주세요. <br>확정 후 15분 동안 한 팀만 받아요.</p>
       <div class="buttons answer">${action('yes','받을게요 ↗','go')+action('no','지금은 어려워요','neutral')}</div></section>`;
    if(held)return `<section class="coupon accepted">${cap}
       <h1>${v.party}인석에 <br>표지를 세워요.</h1>
       <div class="left"><strong id="seconds" role="timer" aria-label="입장까지 남은 시간"></strong><b>남은 시간</b></div>${bar}
       <label class="formlabel" for="code">손님 화면의 입장 번호 6자리</label>
       <div class="buttons inline"><input type="text" autocomplete="off" id="code" inputmode="numeric" pattern="[0-9]{6}" maxlength="6" placeholder="000000">
       ${action('check','입장 확인','go')}</div><div class="field-issue" id="field-issue" hidden></div>
       ${action('withdraw','매장 사정으로 수락 철회','plain',v.res)}</section>`;
    if(checked)return `<section class="coupon seated">${cap}<h1>${v.party}명 입장했어요.</h1>
       <p>표지를 회수해 주세요. <br>매장 직접 결제 확인 입력 · 시연 전용</p>
       <label for="won" class="formlabel">확인한 금액 (원)</label><div class="buttons inline">
       <input type="number" min="1" max="100000000" step="1" inputmode="numeric" id="won" value="${v.suggested}">${action('pay','결제 기록','go')}</div>
       <div class="field-issue" id="field-issue" hidden></div>
       ${action('leave','결제 없이 퇴점','plain')}</section>`;
    return `<section class="coupon paid">${cap}<h1>${money(v.amount)}원</h1>
        <p>실제 결제 없이 입력한 금액이에요. <br>손님이 떠나면 테이블을 정리해 주세요.</p>${action('leave','퇴점 확인','go block')}
        ${v.status==='REVIEW'?'':correction({...v,remaining:v.amount})}</section>`;
  }
  function render(){
    const entries=data.current,choice=entries.find(a=>a.res===selected);
    for(const [res,draft] of edits){
      if(!entries.some(x=>x.res===res&&x.status===draft.status))edits.delete(res);
    }
    if(pin&&(!choice||pin.res!==choice.res||pin.status!==choice.status))pin=null;
    const waiting=entries.filter(a=>a.status==='REQUESTED');
    const v=pin?choice:(waiting.length&&choice?.status!=='REQUESTED'?waiting[0]:choice||entries[0]);
    active=v||null;selected=v?.res||'';
    deadline=v?.deadline?finishedAt+Math.max(0,v.deadline-data.now)*1000:0;
    el('choices').hidden=false;
    if(!el('list').hidden)manage();
    const registered=data.stores.filter(s=>s.inquiry_window).length;
    const closing=!registered&&data.stores.some(s=>s.mode==='ASK');
    const renew=closing&&data.stores.some(s=>s.renew_pair);
    const headline=data.stores.length===1?data.stores[0].name:'성수 · 가상 매장 '+data.stores.length+'곳';
    text('shop-title',data.replay_at?'12/15 재생 · '+data.replay_at.slice(11):headline);
    text('health',live?'연결됨':'연결 확인');text('clock-hm',new Date(data.now*1000+9*3600*1000).toISOString().slice(11,16));
    const recent=data.events[0];
    const stamp=recent?[recent.at,recent.sid,recent.kind].join('-'):'';
    const historic=recent?data.stores.find(s=>s.sid===recent.sid)?.name:null;
    const lostTable=recent&&['EXPIRED','STOPPED','CANCELLED','STORE_WITHDRAWN'].includes(recent.kind)&&data.now-recent.at<120&&
       data.stores.find(s=>s.sid===recent.sid)?.mode==='CLOSED';
    if(stamp!==last){
      if(lostTable&&last!=='')play(true);
      last=stamp;el('recent').innerHTML=recent?`<div class="latest"><span>최근 기록</span><b>${esc(historic)} · ${esc(historyLabel[recent.kind])}</b></div>`:'';
    }
    const signature=JSON.stringify([v,entries.map(k=>[k.res,k.status]),registered,closing,renew,!!lostTable,stamp,live,data.gate,data.replay_at]);
    if(signature===old)return;
    old=signature;
    document.body.dataset.stage=v?v.status:lostTable?'retrieve':'idle';
    el('pending-list').innerHTML=entries.length>1?`<div class="others" role="group" aria-label="진행 중인 방문">${entries.map(other=>{
      const urgent=other.status==='REQUESTED';
      const stage=urgent?'새 문의':other.status==='HELD'?'입장 대기':other.status==='CHECKED_IN'?'결제 전':'정리';
      return `<button type="button" data-op="focus" data-value="${esc(other.res)}" aria-pressed="${other===v}" class="${other===v?'chosen':urgent?'urgent':''}">
        <b>${esc(other.name)}</b> ${stage}${urgent?' <span data-until="'+other.deadline+'" aria-hidden="true"></span>':''}</button>`;
    }).join('')}</div>`:'';
    const added=waiting.find(x=>!seenRequests.has(x.res));
    seenRequests=new Set(waiting.map(x=>x.res));
    if(added){
      play();revealMenu(false);
      if(v?.res===added.res)window.scrollTo(0,0);
      else text('arrival',added.name+' 새 문의가 왔어요. 위에서 가게를 고르세요.');
    }else if(!waiting.length)text('arrival','');
    document.title=waiting.length?'('+waiting.length+') '+waiting[0].name+' · 새 문의':'매장 접수 · 나이트 릴레이';
    if(!live)return;
    const panel=v?JSON.stringify(v):'';
    if(v&&shown===panel){tick();return}
    const moveFocus=keys&&el('list').hidden&&
      (el('slot').contains(document.activeElement)||document.activeElement===document.body);
    shown=panel;
    if(v){
      el('slot').innerHTML=desk(v);
      const edit=edits.get(v.res);
      if(edit&&edit.status===v.status&&el(edit.id))el(edit.id).value=edit.value;
      const stateText={REQUESTED:'새 문의 · '+(v.reply>=60?Math.round(v.reply/60)+'분':(v.reply||20)+'초')+' 이내 응답',HELD:'수락 완료 · 표지를 세워 주세요',CHECKED_IN:'입장 완료',SETTLED:'결제 기록 완료',REFUNDED:'환불 확인'};
      text('arrival',[v.name,v.party+'명',stateText[v.status]].filter(Boolean).join(' · '));
      if(moveFocus)(el('code')||el('won')||el('slot').querySelector('button'))?.focus({preventScroll:true});
    }
    else if(data.gate){
      const why=({HELD_BY_STALENESS:'관측 기한이 지났어요.',QUIET_STOP:'주민 협약에 따라 멈췄어요.',
        CONGESTED_ZONE:'혼잡으로 멈췄어요.',OUTSIDE_HOURS:'접수 시간이 아니에요.'})[data.gate]||'접수 조건을 확인해요.';
      el('slot').innerHTML=`<section class="waiting"><span class="wait-sub">${esc(headline)}</span><h1>새 문의를 <br>멈췄어요.</h1>
        <p>${why} <br>${data.replay_at?'과거 관측 재생 중 · 새 요청 0건':'조건이 맞으면 접수를 재개할 수 있어요.'}</p></section>`;
    }else if(lostTable){
      text('arrival',historic+' · '+historyLabel[recent.kind]);
      el('slot').innerHTML=`<section class="coupon clear">${badge(historyLabel[recent.kind])}<h1>${esc(historic)} <br>표지를 확인해요.</h1><p>이전 약속은 끝났어요. 테이블을 비워 두었다면 표지를 회수해 주세요.</p>${action('open','회수 후 다시 열기','go block',recent.sid)}</section>`;
    }else{
      el('slot').innerHTML=`<section class="waiting">
       <div class="desk-bell" aria-hidden="true"><img width="150" height="103" alt="" src="/static/art/bell.webp"></div>
       <span class="wait-sub">${registered?'접수 가능 · '+registered+'곳':'접수 가능한 가게 없음'}</span>
       <h1>${registered?'새 문의를 <br>기다리고 있어요.':renew?'점주 연결이 <br>곧 끝나요.':closing?'새 문의를 <br>마감했어요.':'접수를 먼저 <br>열어 주세요.'}</h1>
       <p>${registered?'이 화면을 켜 두세요. <br>문의가 오면 20초~1분 안에 답해 주세요.':renew?'노트북에서 ‘점주 폰 연결’을 열고 <br>새 QR을 찍어 주세요.':closing?'남은 시간이 30초보다 짧아요. <br>계속 받으려면 접수를 다시 열어 주세요.':'테이블이 비면 접수 관리에서 열어 주세요.'}</p>
       ${!registered&&!renew?action('manage','접수 관리','go block'):''}</section>`;
    }
    tick();
  }
  function tick(){
    for(const indicator of document.querySelectorAll('.others [data-until]')){
      const left=Math.max(0,Math.ceil(+indicator.dataset.until-data.now-(performance.now()-finishedAt)/1000));
      const next=left+'초';
      if(indicator.textContent!==next)indicator.textContent=next;
    }
    const num=el('seconds');
    if(!num||!deadline)return;
    const n=Math.max(0,Math.ceil((deadline-performance.now())/1000));
    const req=active?.status==='REQUESTED';
    text('seconds',req?String(n).padStart(2,'0'):clock(n));
    document.querySelector('.cn-line span')?.style.setProperty('transform','scaleX('+Math.min(1,n/(req?(active?.reply||20):900))+')');
    if(!n){
      document.querySelectorAll('[data-op=yes],[data-op=check],[data-op=withdraw]').forEach(b=>b.disabled=true);
      if(latestAt<performance.now()-900){latestAt=performance.now();listener?.queue()}
    }
  }
  async function refresh(){
    if(mutating||document.hidden)return;
    const seq=++revision,requestStart=performance.now();
    try{
      const next=await request('/api/counter/state',undefined,5000);
      if(seq!==revision)return;
      if(!live)flash('');
      finishedAt=(requestStart+performance.now())/2;
      live=true;data=next;ready=true;document.body.classList.remove('lost');render();
    }catch(e){
      if(seq!==revision)return;
      if(e.key==='PAIR_FIRST'){takeover();return}
      live=false;ready=false;old='';shown='';deadline=0;document.body.classList.add('lost');text('health','오프라인');
      el('slot').innerHTML='<section class="waiting"><h1>응답을 잠시 <br>멈췄어요.</h1><p>연결되면 현재 상태를 다시 불러와요.</p></section>';
      el('pending-list').replaceChildren();revealMenu(false);el('choices').hidden=true;
      flash('연결이 끊겼어요. 상태를 확인하기 전에는 표지를 세우지 마세요.',true);
    }
  }
  function setBusy(on){
    mutating=on;document.querySelectorAll('button[data-op]').forEach(b=>b.disabled=on);
  }
  async function handle(op,value,button){
    if(!ready||!live||mutating)return;
    if(op==='focus'){
      const target=data.current.find(x=>x.res===value);if(!target)return;
      pin={res:value,status:target.status};selected=value;revealMenu(false);render();
      return;
    }
    if(op==='manage'||op==='collapse'){revealMenu(op==='manage');return}
    const v=active;
    let body,path;
    if(op==='history'){
      try{await paymentHistory()}catch(e){flash(message(e))}
      return;
    }
    if(op==='refund'){
      const fromList=el('list').contains(button);
      const item=fromList?payments.find(x=>x.res===value):
        v?.res===value&&v.status==='SETTLED'?{...v,remaining:v.amount}:null;
      if(!item||!item.remaining)return;
      const input=button.closest('[data-refund]')?.querySelector('[name=refund]');
      const valueText=input?.value.trim()||'';
      if(!/^[0-9]{1,9}$/.test(valueText)||+valueText<1||+valueText>item.remaining){
        flash('1원부터 현재 잔액까지 입력해 주세요.');input?.focus();return;
      }
      if(!confirm(item.name+' · 모의 결제 '+money(+valueText)+'원을 환불할까요?\n환불 후 잔액 '+money(item.remaining-Number(valueText))+'원'))return;
      path='/api/counter/refund';
      body={sid:item.sid,res:item.res,amount:Number(valueText),expected:item.remaining};
    }else if(op==='pause'||op==='open'){
      const shop=data.stores.find(s=>s.sid===value);if(!shop)return;
      const row=el('list').querySelector('[data-shop="'+value+'"]');
      body={sid:value,version:shop.version,mode:op==='pause'?'CLOSED':'ASK'};
      if(row&&op==='open'&&!el('list').hidden){
        body.last=row.querySelector('[name=order]').value;body.close=row.querySelector('[name=close]').value;
      }
      path='/api/counter/duty';
    }else{
      if(!v)return;
      if(op==='withdraw'&&(v.res!==value||v.status!=='HELD'||
          !confirm(v.name+' · 이미 수락한 '+v.party+'명에게 자리를 제공할 수 없나요?\n입장 번호가 취소되고 매장 철회로 기록돼요. 다른 가게에 자동 문의하지 않아요.')))return;
      body={sid:v.sid,res:v.res,action:op};path='/api/counter/act';
      if(op==='check'){
        body.code=el('code').value.trim();
        if(!/^\d{6}$/.test(body.code)){inputIssue('code','번호 여섯 자리를 입력해 주세요.');return}
      }
      if(op==='pay'){
        body.amount=Number(el('won').value);
        if(!Number.isSafeInteger(body.amount)||body.amount<1||body.amount>100000000){inputIssue('won','1원부터 1억 원까지 정수로 입력해 주세요.');return}
      }
    }
    ++revision;setBusy(true);flash('서버 확인 중…',true);
    try{
      const answer=await request(path,body);
      if(op==='refund')flash((answer.status==='DUPLICATE_IGNORED'?'이미 반영된 환불이에요.':'모의 환불 완료.')+' 잔액 '+money(answer.remaining_krw)+'원');
      else if(answer.status==='WITHDRAWN')flash('수락을 철회했어요. 표지를 회수해 주세요.');
      else if(answer.status==='STOPPED')flash('조건이 바뀌어 중단했어요. 표지를 세우지 마세요.');
      else if(op==='open'||op==='pause'){flash(op==='open'?'한 시간 동안 접수해요.':'접수를 닫았어요.');revealMenu(false)}
      else {flash('');if(op==='yes')play()}
    }catch(e){
      if(e.key==='INVALID_CODE')inputIssue('code',message(e));
      else if(e.key==='INVALID_AMOUNT')inputIssue('won',message(e));
      else flash(e.key?message(e):'서버 응답을 확인 중이에요. 중복해서 누르지 마세요.');
    }
    finally{
      setBusy(false);await refresh();
      if(op==='refund'&&!el('list').hidden&&ready)await paymentHistory().catch(()=>flash('접수 관리에서 환불 잔액을 다시 확인해 주세요.'));
    }
  }
  document.addEventListener('click',e=>{const b=e.target.closest('[data-op]');if(b&&!b.disabled)handle(b.dataset.op,b.dataset.value,b)});
  document.addEventListener('keydown',e=>{if(e.key==='Enter'&&['code','won'].includes(e.target.id))handle(e.target.id==='code'?'check':'pay')});
  const away=()=>{if(ready)fetch('/api/counter/away',{method:'POST',keepalive:true}).catch(()=>{})};
  document.addEventListener('visibilitychange',()=>{if(document.hidden)away()});
  window.addEventListener('pagehide',away);
  setInterval(tick,250);
  (async()=>{
    if(scoped){
      try{await request('/api/counter/join',{key:scoped})}
      catch(e){takeover();flash(message(e),true);return}
    }
    listener=watch(refresh,3400);
  })();
})();
