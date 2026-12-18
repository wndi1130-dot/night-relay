'use strict';
window.NR=(()=>{
  const el=id=>document.getElementById(id);
  const esc=a=>String(a??'').replace(/[&<>"']/g,c=>({'<':'&lt;','>':'&gt;','&':'&amp;','"':'&quot;',"'":'&#39;'})[c]);
  const clock=(s)=>Math.floor(s/60)+':'+String(s%60).padStart(2,'0');
  const money=n=>new Intl.NumberFormat('en-US',{maximumFractionDigits:0}).format(n);
  const hm=unix=>Number.isFinite(unix)?new Date(unix*1000+32400000).toISOString().slice(11,16):'—';
  const text=(id,val)=>{const node=el(id);if(node&&node.textContent!==String(val))node.textContent=String(val)};
  const uid=()=>[...crypto.getRandomValues(new Uint8Array(12))].map(n=>n.toString(16).padStart(2,'0')).join('');
  async function request(path,data,ms=6000){
    const ctrl=new AbortController(),timeout=setTimeout(()=>ctrl.abort(),ms);
    try{
      const resp=await fetch(path,{cache:path.startsWith('/static/')?'default':'no-store',signal:ctrl.signal,...(data===undefined?{}:
        {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)})});
      const body=await resp.json();
      if(!resp.ok)throw Object.assign(new Error(body.status||'ERROR'),{key:body.status});
      return body;
    }finally{clearTimeout(timeout)}
  }
  // A single HTTP/1 browser can run out of connections if the presenter, two frames
  // and the diagnostic tabs each own an event stream. Share only a change signal.
  // Every view still fetches its own data with its own cookies and server-side scope.
  function subscribe(changed,failed){
    if(typeof window.EventSource!=='function')return null;
    let feed=null,channel=null,unlock=null,closed=false,pending=null;
    const open=()=>{
      if(closed)return;
      // A scanned receipt may belong to another public demo than the one this browser runs itself.
      const slip=location.pathname.match(/^\/s\/([\w-]{22})$/);
      feed=new EventSource('/api/events/stream'+(slip?'?slip='+slip[1]:''));
      feed.addEventListener('refresh',()=>{if(!closed){channel?.postMessage(1);changed()}});
      feed.onerror=()=>{if(!closed)failed()};
    };
    const close=()=>{
      closed=true;pending?.abort();feed?.close();channel?.close();unlock?.();
    };
    try{
      if(navigator.locks?.request&&typeof window.BroadcastChannel==='function'){
        pending=new AbortController();
        channel=new BroadcastChannel('nr-change-v1');
        channel.onmessage=e=>{if(e.data===1&&!closed)changed()};
        navigator.locks.request('nr-change-owner-v1',{signal:pending.signal},()=>{
          if(closed)return;
          return new Promise(done=>{unlock=done;open()});
        }).catch(()=>{if(!closed){failed();close()}});
      }else open();
      return {close};
    }catch{close();return null}
  }
  function watch(sync,rate=3800,hasInitial=false){
    let stream=null,closed=false,timer=null,busy=false,again=false,hasError=false;
    function queue(){
      if(closed||document.hidden)return;
      if(busy){again=true;return}
      busy=true;
      Promise.resolve().then(sync).then(()=>{hasError=false}).catch(()=>{hasError=true}).finally(()=>{
        busy=false;clearTimeout(timer);
        if(again){again=false;timer=setTimeout(queue,80)}
        else timer=setTimeout(queue,hasError?2100:rate);
      });
    }
    function begin(){
      if(document.hidden||closed||stream)return;
      stream=subscribe(queue,()=>{hasError=true;queue()});
      // A newly rendered receipt already contains a snapshot. The first stream event
      // requests a fresh state. Poll as a fallback when the stream cannot start.
      if(hasInitial&&stream){
        hasInitial=false;timer=setTimeout(queue,rate);
      }else queue();
    }
    function pause(){if(stream)stream.close();stream=null;clearTimeout(timer)}
    const change=()=>document.hidden?pause():begin();
    document.addEventListener('visibilitychange',change);window.addEventListener('pageshow',change);
    window.addEventListener('pagehide',pause);window.addEventListener('online',queue);
    begin();
    return {queue,close:()=>{closed=true;pause();document.removeEventListener('visibilitychange',change);
      window.removeEventListener('pageshow',change);window.removeEventListener('pagehide',pause);
      window.removeEventListener('online',queue)}};
  }
  const flags={
    PAIR_FIRST:'카운터 연결 QR을 다시 찍어 주세요.',INVALID_PAIR:'이미 썼거나 만료된 연결 QR이에요.',
    REQUEST_OVER:'응답 시간이 지났어요. 표지를 세우지 마세요.',ACTIVE_EXISTS:'진행 중인 문의나 방문을 먼저 마쳐 주세요.',
    REJECTED_STORE_MISMATCH:'다른 매장의 번호예요.',INVALID_CODE:'입장 번호 여섯 자리를 다시 확인해 주세요.',
    VISIT_FINAL:'입장 이후에는 매장에서 처리해 주세요.',CODE_NOT_ACTIVE:'사용할 수 없는 입장 번호예요.',
    INVALID_HOURS:'마지막 주문과 영업 종료를 확인해 주세요.',TABLE_COMMITTED:'이미 약속한 테이블이에요.',
    QUIET_STOP:'주민 협약으로 새 접수를 중단했어요.',STALE_OFFER:'상태가 바뀌었어요. 다시 확인해 주세요.',
    DEMO_ONLY:'일반 모의 상황에서만 사용할 수 있어요.',SALE_VOID:'이미 취소한 거래예요.',
    NOT_HELD:'수락 철회 전에 현재 입장 상태를 확인해 주세요.',NOT_PRINTABLE:'이미 사용했거나 만료된 영수증이에요.',
    BALANCE_CHANGED:'잔액이 바뀌었어요. 다시 확인해 주세요.',IDEMPOTENCY_CONFLICT:'이미 다른 내용이 반영됐어요. 다시 확인해 주세요.',
    REJECTED_OVER_REFUND:'현재 잔액을 초과했어요.',REJECTED_NO_ACCRUE:'반영된 원거래를 확인해 주세요.',
    INVALID_INPUT:'입력값을 확인해 주세요.',WRONG_COUNTER:'이 매장에 연결된 기기가 아니에요.'};
  function message(e){return flags[e.key]||'연결과 현재 상태를 확인해 주세요.'}
  return {el,esc,clock,money,hm,text,request,watch,subscribe,uid,message};
})();
