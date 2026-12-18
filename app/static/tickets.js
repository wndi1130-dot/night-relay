import {$,esc,api,text,button,num,won,toast,id,label,timer,stamp,sourceLabel} from './common.js';
let previous='',current=null,lastState,localStore=null,deadline=0;
export const order=(res)=>'O-'+res;
export function setQueue(state,store=null){
  lastState=state;localStore=store;
  const list=state.reservations.filter(r=>!store||r.dest===store);
  list.sort((a,b)=>Number(b.status==='REQUESTED')-Number(a.status==='REQUESTED')||b.created-a.created);
  const sel=list.find(r=>r.res_id===current&&r.status==='REQUESTED')||list[0];
  current=sel?.res_id||null;
  const sid=sel?.dest||store||'DEST_03',shop=state.stores.find(s=>s.store_id===sid);
  if($('merchant-link'))$('merchant-link').href='/merchant/'+sid;
  text('source-state',sourceLabel(state.gate_snapshot)+' · '+state.clock+' · '+({DAY:'평일',SAT:'토요일',END:'일·공휴일'})[state.day]);
  text('store-condition',label(shop.mode));
  text('status-note',(shop.valid_to?'접수 만료 '+stamp(shop.valid_to)+' · ':'')+(state.stop?label(state.stop):shop.gates.block_reasons.map(label).join(' · ')||'현재 2인 문의 가능'));
  const sig=JSON.stringify([list.map(r=>[r.res_id,r.status,r.amount]),state.settings.revision,shop.mode,shop.version,state.stop]);
  if(sig===previous)return;
  previous=sig;
  let body='';
  if(sel){
    const v=sel,req=v.status==='REQUESTED',held=v.status==='HELD',here=v.status==='CHECKED_IN';
    deadline=Date.now()+v.remaining_sec*1000;
    const caption=`<div class="row ticket-head"><span class="live-pill">${label(v.status)}</span>
    ${v.expires?`<b id="shop-clock">${timer(v.remaining_sec)}</b>`:''}</div>
    <h2 class="queue-title">${esc(shop.name)} · ${v.party}명</h2><p>${esc(shop.offer)} · ${v.details.item.walk_min}분 거리</p>`;
    if(req){
      body=caption+`<p class="notice">테이블을 확인하고 표지를 세워 주세요.<br>수락하면 이 팀만 15분간 입장할 수 있어요.</p>
      <div class="rail-actions">${button('수락하기','accept',v.res_id,'primary grow')}${button('지금은 어려워요','decline',v.res_id)}</div>`;
    }else if(held){
      body=caption+`<div class="entry-form"><label for="entry-code">손님 화면의 입장 번호 6자리</label><div class="rail-actions"><input type="text" id="entry-code" placeholder="000000" inputmode="numeric" autocomplete="off" maxlength="8">${button('입장 확인','confirm',v.res_id,'primary')}</div></div>
        <p class="small muted">다른 팀이나 만료된 번호는 받지 않아요.</p>`;
    }else if(here){
      body=caption+`<div class="entry-form"><label for="amount">매장 직접 결제 확인 · 체험용 금액(원)</label><div class="rail-actions"><input type="number" id="amount" value="${shop.price*v.party}" min="1" max="100000000">${button('결제 기록','pay',v.res_id,'primary')}</div></div>
       ${button('결제 없이 퇴점','release',v.res_id,'text-button')}`;
    }else{
      body=caption+`<div class="notice">매장 입력 잔액 <strong>${won(v.amount)}</strong><br>실제 매출과 추가 소비는 미확인이에요.</div><div class="rail-actions">${button('퇴점 · 표지 회수','release',v.res_id,'primary')}<a href="/ops/ledger" class="sub-link">정산 보기 ↗</a></div>`;
    }
    if(list.length>1)body+=`<div class="waiting-list">다른 팀 ${list.slice(1).map(r=>`<a href="/merchant/${r.dest}">${esc(r.details.item.name)} · ${label(r.status)}</a>`).join('')}</div>`;
  }else{
    const off=shop.mode==='CLOSED';
    body=`<div class="queue-wait"><div class="signal"><i></i><i></i><i></i></div><h2>${state.stop?esc(label(state.stop)):off?'이 테이블은 닫혔어요':'문의가 오면 여기에 떠요'}</h2>
      <p>${store?'손님이 먼저 요청할 때만 응답하세요.':state.stop?'아래에서 시연 조건을 바꿀 수 있어요.':'손님 화면에서 원하는 가게에 문의를 보내 보세요.'}</p></div>
      ${off&&!state.stop?button(shop.name+' 다시 열기','reopen',sid,'soft wide'):''}
      ${!store?'<div class="steps-text"><b>1</b> 문의 <span>›</span><b>2</b> 수락 <span>›</span><b>3</b> 입장 <span>›</span><b>4</b> 확인</div>':''}`;
  }
  $('desk-queue').innerHTML=body;
}
export function liveClock(){
  setInterval(()=>{const t=$('shop-clock');if(t){const v=Math.max(0,Math.ceil((deadline-Date.now())/1000));t.textContent=timer(v);t.classList.toggle('urgent',v<=8)}},250);
  document.addEventListener('keydown',e=>{if(e.key!=='Enter')return;const name=e.target.id==='entry-code'?'confirm':e.target.id==='amount'?'pay':'';if(name)document.querySelector('[data-action="'+name+'"]')?.click()});
}
export function listEvents(events){
  if(!$('events'))return;
  $('events').innerHTML=events.map(e=>`<div class="event-row"><time>${stamp(e.at)}</time><b>${esc(label(e.kind))}</b><span>${esc(e.store||'')}</span><span>${esc(e.note)}</span></div>`).join('')||'<p class="muted">아직 기록이 없어요.</p>';
}
export async function act(action,res){
  if(!['reopen','ask-open','close','accept','decline','confirm','pay','release'].includes(action))return false;
  const v=lastState.reservations.find(x=>x.res_id===res);
  const sid=localStore||v?.dest||res;
  const shop=lastState.stores.find(x=>x.store_id===sid);
  if(['reopen','ask-open','close'].includes(action)){
    const payload={store_id:sid,mode:action==='close'?'CLOSED':'ASK',set_seats:2,version:shop.version};
    if(action==='ask-open'){payload.last_order=$('last-order').value;payload.close=$('closing').value}
    await api('/api/merchant/seats',payload);
    toast(action==='close'?'문의를 닫았어요.':'문의 접수를 열었어요. 빈자리는 수락할 때 확정해요.');
  }else if(action==='accept'||action==='decline'){
    const r=await api('/api/merchant/decision',{store_id:sid,res_id:res,accept:action==='accept'});
    toast(r.status==='HELD'?'손님 화면에 번호를 보냈어요.':r.status==='STOPPED'?'조건이 바뀌어 중단했어요.':'문의에 답했어요.');
  }else if(action==='confirm'){
    await api('/api/merchant/checkin',{store_id:sid,checkin_code:$('entry-code').value.trim()});toast('입장 확인 완료');
  }else if(action==='pay'){
    const amount=Number($('amount').value);
    if(!Number.isSafeInteger(amount)||amount<1){toast('결제액을 원 단위로 입력하세요.');return true}
    await api('/api/merchant/settle',{store_id:sid,res_id:res,order_id:order(res),amount_krw:amount,idempotency_key:'pay:'+res});
    toast('가상 결제 확인을 기록했어요. 금액은 청구되지 않아요.');
  }else if(action==='release'){
    if(v.status==='CHECKED_IN'&&!confirm('결제 없이 퇴점 처리할까요?'))return true;
    await api('/api/merchant/release',{store_id:sid,res_id:res});toast('표지를 회수해 주세요. 다시 열기 전에는 닫혀 있어요.');
  }
  return true;
}
