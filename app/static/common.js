import './kit.js';
export const $=id=>document.getElementById(id);
export const esc=s=>String(s??'').replace(/[&<>"']/g,x=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[x]));
export const num=n=>Number(n||0).toLocaleString('ko-KR');
export const won=n=>num(n)+'원';
export const stamp=n=>new Date(n*1000).toLocaleTimeString("en-GB",{timeZone:'Asia/Seoul',hour12:false});
export const timer=n=>[Math.floor(Math.max(0,n)/60),Math.max(0,n)%60].map(x=>String(x).padStart(2,'0')).join(':');
export const id=()=>Array.from(crypto.getRandomValues(new Uint8Array(12)),x=>x.toString(16).padStart(2,'0')).join('');
export function set(id,value) {const el=$(id);if(el&&el.innerHTML!==value)el.innerHTML=value;}
export function text(id,value){const el=$(id);if(el&&el.textContent!==String(value))el.textContent=value;}
let tid;
export function toast(t){text('toast',t);$('toast').hidden=false;clearTimeout(tid);tid=setTimeout(()=>$('toast').hidden=true,4600);}
export const failures={
  NO_RESERVATION:'종료되었거나 초기화된 요청이에요.',NO_POSTED_ORDER:'먼저 점주 화면에서 결제 확인을 한 건 입력하세요.',
  INVALID_CODE:'입장 번호를 확인해 주세요.',CODE_NOT_ACTIVE:'만료됐거나 이미 쓴 번호예요.',REJECTED_STORE_MISMATCH:'다른 매장에 발급한 번호예요.',
  REQUEST_OVER:'이 문의는 이미 끝났어요.',ACTIVE_EXISTS:'진행 중인 문의나 약속을 먼저 마쳐 주세요.',
  PREPARE_RACE:'경합 준비를 먼저 누르세요.',STALE_OFFER:'점포 상태가 바뀌었어요. 다시 확인하세요.',
  TABLE_COMMITTED:'약속한 테이블은 입장 또는 종료 후 바꿀 수 있어요.',QUIET_STOP:'상생 중단을 해제한 뒤 다시 시도해 주세요.',
  PENDING_DECISION:'대기 중인 문의에 먼저 답하세요.',INVALID_HOURS:'마지막 주문과 영업 종료 시각을 확인하세요.',
  INVALID_INPUT:'입력값의 형식과 범위를 확인하세요.',IDEMPOTENCY_CONFLICT:'같은 번호로 다른 금액을 입력할 수 없어요.',
  REJECTED_OVER_REFUND:'남은 결제액보다 큰 금액은 취소할 수 없어요.',REJECTED_NO_ACCRUE:'원거래를 확인할 수 없어요.',
  INCONSISTENT_PILOT_ROW:'계산 ≥ 안내 ≥ 도착 ≥ 유효 결제, 총매출 ≥ 환불인지 확인해 주세요.',
  PUBLIC_MAP_UNAVAILABLE:'서울시 공개 화면을 확인할 수 없어요. 기존 자료는 그대로 보관합니다.',
  CAPTURE_FAILED:'관측을 완료하지 못했어요. 새 관측값을 사용하지 않습니다.', CAPTURE_BUSY:'이미 갱신 중이에요.',
  API_OPT_IN_REQUIRED:'서울시 인증키와 HTTP 사용 설정이 필요해요. 공개 화면 조회는 키 없이 가능합니다.',
  CHECKIN_REQUIRED:'먼저 입장 번호를 확인하세요.',WRONG_AREA:'성수카페거리 자료가 아니어서 적용하지 않았어요.',
  BATCH_BUSY:'다른 계산이 진행 중이에요.',SIMULATION_FAILED:'모형 계산이 실패했어요. 이전 결과를 유지합니다.',
  DEMO_ONLY:'모의 상황에서만 바꿀 수 있어요.', DB_UNAVAILABLE:'잠시 후 다시 시도해 주세요.'};
export async function api(path,body,timeout=12000){
  const c=new AbortController(),t=setTimeout(()=>c.abort(),timeout);
  try{
    const res=await fetch(path,{signal:c.signal,cache:'no-store',...(body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});
    const data=await res.json();
    if(!res.ok)throw Object.assign(new Error(failures[data.status]||data.status||'확인할 수 없어요.'),{status:data.status,payload:data});
    return data;
  }finally{clearTimeout(t)}
}
// Always refer to an issued, usable one-time receipt. Neither an A4 preview nor the
// research screen creates a new sale, and neither serves the retired /r/ QR to phones.
export function paperReader(image,note,print){
  let revision=0;
  const clear=msg=>{
    image.hidden=true;image.removeAttribute('src');
    if(print)print.disabled=true;
    note.textContent=msg;
    return false;
  };
  return async()=>{
    const seq=++revision;
    try{
      const r=await api('/api/pos/paper',undefined,3600);
      if(seq!==revision)return false;
      if(r.local)return clear('휴대폰 연결 모드에서 영수증을 발급해 주세요.');
      if(!r.token)return clear('발급 화면에서 새 영수증을 받으세요.');
      const src='/api/pos/print/'+r.token;
      if(image.getAttribute('src')!==src){
        clear('유효한 QR을 확인하고 있어요.');image.src=src;
      }
      await image.decode();
      if(seq!==revision)return false;
      image.hidden=false;if(print)print.disabled=false;
      note.textContent=r.party+'명 · 첫 문의 '+stamp(r.until).slice(0,5)+'까지 · 일회용';
      return true;
    }catch{if(seq===revision)clear('연결과 사용 여부를 다시 확인하고 있어요.');return false}
  };
}
export function bindLive(refresh){
  let pending=false,closed=false,retry=false,events,refreshId;
  const load=async()=>{
    if(closed)return;
    if(pending){retry=true;return}
    pending=true;
    try{await refresh()}catch(e){if($('network'))text('network','다시 연결 중')}finally{pending=false;if(retry){retry=false;queueMicrotask(load)}}
  };
  function disconnect(){
    closed=true;events?.close();events=null;clearInterval(refreshId);refreshId=null;
  }
  function connect(){
    if(document.hidden||refreshId)return;
    closed=false;
    events=window.NR.subscribe(()=>{text('network','로컬 연결됨');load()},()=>text('network','다시 연결 중'));
    refreshId=setInterval(load,events?5500:1600);
    load();
  }
  addEventListener('pagehide',disconnect);
  addEventListener('pageshow',connect);
  document.addEventListener('visibilitychange',()=>document.hidden?disconnect():connect());
  connect();return load;
}
export function sourceLabel(obs){
  return ({SIMULATION:'모의 상황',FAULT_INJECTION:'장애 시험',REPLAY:'12/15 자료 재생',SNAPSHOT:'저장 관측',LIVE_WEB:'서울시 공개 화면',LIVE:'서울시 API',UNAVAILABLE:'관측 없음'})[obs?.source_mode]||'확인 중';
}
export const names={REQUESTED:'답변 대기',HELD:'입장 대기',CHECKED_IN:'이용 중',SETTLED:'결제 확인',REVIEW:'기장 보류',REFUNDED:'전액 환불',CANCELLED:'취소',TIMED_OUT:'무응답',EXPIRED:'미도착',DECLINED:'거절',STOPPED:'안내 중단',OPEN:'경합 시험',ASK:'문의 가능',CLOSED:'닫힘',OCCUPIED:'이용 중',READY:'시작',VIEW:'계산대 진입',OBSERVED:'공공자료 갱신',FAULTS_CHANGED:'조건 변경',COLLUSION_HELD:'순환 보류',SEATS_UPDATED:'자리 변경',TABLE_CLEARED:'퇴점',LEFT:'결제 없이 퇴점'};
export const reasons={LAST_ORDER:'주문 마감',CLOSE_RISK:'체류 시간 부족',LAST_TRANSIT_RISK:'막차 여유 부족',NO_SEATS:'이미 약속한 자리',NOT_OPEN:'접수 종료',KILLSWITCH_PAUSED:'손익 가정 미달',ALCOHOL:'주점 제외',CONGESTED_ZONE:'지역 혼잡 경보',HELD_BY_STALENESS:'관측 지연 또는 미확인',QUIET_STOP:'주민 협약 중단',OUTSIDE_HOURS:'야간 운영 전',ALREADY_ASKED:'다른 팀 문의 중',NO_STOP_TIME:'정류소 시각 미확인'};
export const label=e=>reasons[e]||names[e]||e;
export function errorMessage(e){return !e.status?'연결을 확인한 뒤 다시 시도해 주세요.':(failures[e.status]||label(e.status))}
export function button(text,action,value='',cls='soft'){return `<button type="button" data-action="${action}" data-value="${esc(value)}" class="${cls}">${esc(text)}</button>`;}
export function watch(handler){
  document.addEventListener('click',async e=>{
    const b=e.target.closest('button[data-action]');
    if(!b||b.disabled)return;
    b.disabled=true;
    try{await handler(b.dataset.action,b.dataset.value,b)}catch(err){toast(errorMessage(err))}finally{b.disabled=false}
  });
}
export function updateTimers(){
  const update=()=>document.querySelectorAll('[data-due]').forEach(el=>{
    const n=Math.max(0,Math.ceil((Number(el.dataset.due)-Date.now())/1000));
    el.textContent=timer(n);
    el.classList.toggle('urgent',n<10);
  });
  update();return setInterval(update,250);
}
