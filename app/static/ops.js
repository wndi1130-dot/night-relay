import {$,api,bindLive,watch,button,label,esc,text,toast,num,won,sourceLabel,paperReader} from './common.js';
import {act,setQueue,liveClock,listEvents} from './tickets.js';

let state,selected='ORIG_01',evidence,settingsRevision;
const readPaper=paperReader($('qr-code'),$('qr-note'));
const dayName={DAY:'평일',SAT:'토요일',END:'일·공휴일'};
const put=(k,html)=>{const el=$(k);if(el&&el.dataset.last!==html){el.innerHTML=html;el.dataset.last=html}};
function updateLink(){
  $('separate').href='/r/'+selected;
  if(!$('qr-view').hidden)readPaper();
}
function mode(name){
  $('scan').setAttribute('aria-selected',String(name==='scan'));$('try').setAttribute('aria-selected',String(name==='try'));
  $('guest-preview').hidden=name==='scan';$('qr-view').hidden=name!=='scan';
  if(name==='scan')readPaper();
}
function metrics(){
  const s=state.stats,brk=s.guards;
  const v=[['문의 팀',s.teams],['자리 확정',s.holds],['입장',s.arrivals],['유효 결제',s.paid]];
  put('metrics',`<div class="funnel-cols">${v.map(([k,n])=>`<div><b>${num(n)}</b><span>${k}</span></div>`).join('')}</div>`);
  put('losses',`<p class="small">문의 ${s.attempts}회 · 대체 ${s.relayed}회 포함 · 노트북 실험 합산</p>
   <div class="loss-row">${[['거절',s.declines],['무응답',s.timeouts],['미도착',s.no_shows],['취소',s.cancelled]].map(([k,n])=>`<span>${k} <b>${n}</b></span>`).join('')}</div>
   <details><summary>첫 조회에서 제외한 이유</summary><p class="small">주문 마감 ${brk.LAST_ORDER||0} · 귀가 제약 ${brk.LAST_TRANSIT_RISK||0} · 혼잡 ${brk.CONGESTED_ZONE||0}</p><p class="small muted">브라우저와 출발점별 첫 조회에 포함된 가상 가게 수예요. 사유는 겹칠 수 있어요.</p></details>`);
  text('net',won(state.trial_balance.payment_net));
}
function comparison(){
  const c=state.comparison,t=c.checks.find(r=>r.route==='JAMSIL');
  const over=t.wait_margin<0;
  text('comparison-time',`저녁정원 · ${dayName[c.day]} ${c.start} 수락 가정`);
  const line=over?`잠실행에 <b>${-t.wait_margin}분 부족</b>`:
    !c.order_ok||!c.finish_ok?'가게 마감이 더 빨라요':`잠실행까지 <b>${t.wait_margin}분 여유</b>`;
  const reason=over?`이 조건이면 ${t.latest_start}까지 수락해야 해요.`:
    !c.order_ok||!c.finish_ok?'마지막 주문이나 체류 시간을 넘겨요.':'도착할 역과 요일에 따라 달라져요.';
  put('route-insight',`<div class="insight ${over?'late':''}"><div class="eyebrow">시간표로 계산한 예시</div><strong>${line}</strong>
     <div class="route-strip"><span>입장<br><b>15</b></span><i>+</i><span>체류<br><b>${c.stay}</b></span><i>+</i><span>역 도보<br><b>${c.station_walk}</b></span><i>+</i><span>여유<br><b>10</b></span><i>=</i><span>필요<br><b>${c.minutes_needed}분</b></span></div>
     <p class="small">승차 준비 ${c.ready} · 잠실행 ${t.last}<br>${reason}</p></div>`);
  const rail=r=>`<div class="destination"><span>${r.station}</span><span>${r.last}</span>
   <b class="${r.wait_margin<0?'negative':'positive'}">${r.wait_margin<0?Math.abs(r.wait_margin)+'분 부족':r.wait_margin+'분 여유'}</b></div>`;
  put('rail-list',`<div class="row"><h3>성수역에서</h3><small>막차 제약 ${c.transit_blocked} / 9</small></div>`+c.checks.slice(0,3).map(rail).join(''));
  const stops=evidence?.bus.stops||[];
  put('all-routes',c.checks.slice(3).map(rail).join('')+`<p class="small muted">강남구청은 건대입구에서 10분 환승 가정. 나머지는 직통이에요.</p><h4>N62 · 정류소별 막차 미확인</h4>${stops.map(b=>`<p class="small">${b.towards} 방면 · ${b.name} (${b.ars})</p>`).join('')}<p class="small muted">차고지 막차를 역 출발 시각으로 쓰지 않아요.</p>`);
}
function dataCard(){
  if(!evidence)return;
  const area=evidence.areas['3110131'];
  put('bars',[['커피·음료',area.coffee],['호프·간이주점',area.pub],['골목 전체',area.all]].map(([k,r])=>`<div class="index-bar"><div class="row"><span>${k}</span><b>${r.hourly_index.toFixed(2)}</b></div><div><span style="width:${r.hourly_index/1.4}%"></span></div></div>`).join(''));
  const rows=Object.entries(evidence.window).map(([k,v])=>`<div class="row window-line"><span>${dayName[k]}</span><b>${v.transit_blocked} / ${v.combinations}건</b></div>`).join('');
  put('window-test',rows);
  const s=state.gate_snapshot.source_mode==='REPLAY'?state.gate_snapshot:state.latest_observation;
  const forecast=evidence.forecast;
  put('sample',s?`<h2 class="sample-number">${num(s.pop_min)}~${num(s.pop_max)}<small>명</small></h2><p class="small">인구 ${esc(s.congest_lvl)} · 상권 ${esc(s.commercial||'미확인')}<br>인구 기준 ${esc(s.ppltn_time)} KST</p>
    <div class="small muted">${s.source==='PUBLIC_WEB'?'서울시 공개 화면':'서울시 Open API'} · 상권은 상대 활성도예요.<br>12/18 맑음 가정 예보 · 20시 ${forecast.levels[4]} / 23시 ${forecast.levels[5]}<br>예보 확인 12/15 · 실제 혼잡 판단과 구분</div>`:'<p>확인된 관측이 없어요.</p>');
}
function conditions(){
  const c=state.settings; text('mode-label',sourceLabel(state.gate_snapshot));
  const demo=c.source==='DEMO';
  const switches=[['force_congested','혼잡 경보'],['force_stale_16m','관측 16분 지연'],['quiet_stop','주민 협약 중단']];
  put('switches',switches.map(([key,title])=>`<button class="switch" type="button" data-action="switch" data-value="${key}" aria-pressed="${c[key]}" ${!demo&&key!=='quiet_stop'?'disabled':''}><span>${title}</span><i></i></button>`).join(''));
  if(settingsRevision!==c.revision){
    settingsRevision=c.revision;
    $('ops-day').value=c.day;$('clock-input').value=c.sim_clock_hhmm;$('quiet-end').value=c.quiet_deadline;
    $('ops-day').disabled=$('clock-input').disabled=!demo;
    document.querySelectorAll('[data-action=source]').forEach(b=>b.setAttribute('aria-pressed',b.dataset.value===c.source));
  }
  put('shop-grid',state.stores.filter(s=>!s.receipt_only).map(s=>`<a href="/merchant/${s.store_id}" class="store-item"><b>${esc(s.name)}</b><span>${s.last_order} 주문 마감</span><span>${esc(label(s.mode))}</span><small>${esc(s.gates.block_reasons.map(label).join(' · ')||'조건 통과')}</small></a>`).join(''));
}
async function load(){
  state=await api('/api/ops/state?origin='+selected);
  if(!evidence)evidence=await api('/api/ops/evidence');
  updateLink();setQueue(state);metrics();comparison();conditions();dataCard();listEvents(state.events);
}
const refresh=bindLive(load);liveClock();
$('origin').onchange=async e=>{selected=e.target.value;$('guest-preview').src='/r/'+selected;updateLink();refresh()};
async function reset(scenario){
  if((state.stats.attempts||state.settings.quiet_stop)&&!confirm('이 체험의 문의·입장·모의 원장을 초기화할까요? 관측 자료와 별도 실증표는 유지해요.'))return;
  await api('/api/ops/demo/reset-all',{scenario});
  $('guest-preview').src='/r/'+selected;
  mode('try');
  text('race-result',scenario==='race'?'준비 완료 · 10초 안에 입장하는 시험이에요.':'시험 준비를 누르면 직전 체험 기록이 초기화돼요.');
  toast(scenario==='late'?'토요일 22:25 · 잠실까지 4분이 모자라요.':'시연을 다시 시작해요.');
}
watch(async(action,key)=>{
 if(action==='scan'||action==='try'){mode(action);return}
 if(!state)return;
 try{
   if(await act(action,key))return;
   if(action==='idle'||action==='empty'||action==='prepare'){await reset(({idle:'standard',empty:'empty',prepare:'race'})[action]);return}
   if(action==='late'){
     if(state.settings.source!=='DEMO'){toast('모의 상황에서 눌러 주세요.');return}
     await api('/api/ops/faults',{sim_clock_hhmm:'22:25',day:'SAT'});
     toast('토요일 22:25 · 저녁정원에서 잠실까지 4분이 부족해요.');return
   }
   if(action==='switch'){
     if(key==='quiet_stop'&&!state.settings.quiet_stop&&!confirm('진행 중인 문의와 미입장 약속까지 중단할까요?'))return;
     await api('/api/ops/faults',{[key]:!state.settings[key]});
   }
   if(action==='clock'){
     await api('/api/ops/faults',{sim_clock_hhmm:$('clock-input').value,day:$('ops-day').value,quiet_deadline:$('quiet-end').value});
     toast('조건을 바꿨어요.');
   }
   if(action==='source'){await api('/api/ops/faults',{source:key});toast('새로 받는 문의에 적용했어요.')}
   if(action==='capture'){
     text('capture-state','성수카페거리 관측을 확인하고 있어요…');
     try{let r=await api('/api/ops/observe',{channel:key},42000);
       text('capture-state',(r.status==='CACHED'?'최근 1분 안에 받은 값 · ':'저장 완료 · ')+r.observation.ppltn_time+' 기준. 적용하려면 아래 최신 관측 검사를 선택하세요.');
     }catch(e){text('capture-state','갱신 실패 · 저장 자료를 유지해요.');throw e}
   }
   if(action==='race'){
     const r=await api('/api/ops/demo/run-contention',{});
     put('race-result',r.results.map((t,i)=>`<p class="notice">팀 ${i+1} · ${esc(t.details.item.name)} · ${t.fallback_used?'차선 배정':'선점 성공'}<br>입장 번호 ${esc(t.checkin_code)}</p>`).join(''));
   }
 }finally{await refresh()}
});
