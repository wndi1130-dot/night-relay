'use strict';
(()=>{
 const {el,request,text,hm,watch,uid,message}=NR;
 let current=null,inFlight=false,spec=null,health,key='',generation=0,booting=false,started=false;
 const stateKey='night.rehearsal.v1';
 function persist(value){
   try{if(value)sessionStorage.setItem(stateKey,JSON.stringify(value));else sessionStorage.removeItem(stateKey)}catch{}
 }
 function previous(){
   try{return JSON.parse(sessionStorage.getItem(stateKey)||'null')}catch{return null}
 }
 const loop=document.body.dataset.loop==='1', dialog=el('pair-dialog');
 const look=new URL(location.href).searchParams.get('look');
 let timer;
 function flash(msg){
   clearTimeout(timer);text('notice',msg);el('notice').hidden=!msg;timer=setTimeout(()=>el('notice').hidden=true,4800)
 }
 function show(r){
   current=r;persist({sale:r.sale});el('headcount').value=String(r.party);
   const url='/s/'+r.token+'?stage=true'+(look?'&look='+encodeURIComponent(look):'');
   el('visitor').src=url;el('link').href=url;text('timestamp','발급 '+hm(r.issued));
   text('printed',r.party+'명');el('qr').hidden=loop||!r.printable;
   if(!loop&&r.printable)el('qr').src='/api/pos/print/'+r.token;
   else el('qr').removeAttribute('src');
   text('fine','첫 문의 '+hm(r.until)+'까지 · 한 번만 사용');
   el('paper-status').hidden=true;
   el('pc-open').hidden=!loop;el('pc-open').href=url;
   text('who','손님');
   text('paper-status','');
   el('paper-status').classList.remove('stamped');
   document.body.classList.remove('invalid');
   if(!r.printable){current.used=true;paperNote('기존 거래 확인 중')}
 }
 function paperNote(msg,phase,second){
   el('pc-open').hidden=true;el('qr').hidden=true;el('paper-status').hidden=false;
   const steps=['REQUESTED','HELD','CHECKED_IN','SETTLED'],n=steps.indexOf(phase);
   const node=el('paper-status');node.classList.toggle('stamped',n>=0);
   if(n<0){text('paper-status',msg);return}
   node.dataset.step=String(n);
   node.innerHTML=`<span class="ring"><small>${second?'02 &nbsp; / &nbsp; 대체 매장':'01 &nbsp; / &nbsp; 첫 매장'}</small>
     <b>${msg}</b><span class="dots">${steps.map((_,i)=>`<i class="${i<=n?'filled':''}"></i>`).join('')}</span></span>`;
   text('fine',['점주가 답할 때까지 잠시 기다려요','입장 번호는 손님 화면에서 확인해요','도착을 확인한 뒤 결제 기록을 남겨요','시연용 원장에 한 건만 남겼어요'][n]);
 }
 window.addEventListener('message',e=>{
   if(e.origin!==location.origin||e.source!==el('visitor').contentWindow||e.data?.scene!=='night-relay'||!current)return;
   if(el('visitor').contentWindow.location.pathname!=='/s/'+current.token)return;
   if(e.data.mirror)text('who','손님 · 폰 연결');
   if(e.data.state==='READY')return;
   current.used=true;
   paperNote(({REQUESTED:'자리 문의 중',SWITCHING:'다음 매장 확인 중',HELD:'도착지 안내',CHECKED_IN:'입장 확인',SETTLED:'결제 기록',VOID:'취소된 영수증',LAPSED:'문의 기한 만료',DECLINED:'매장 응답 · 불가',TIMED_OUT:'응답 기한 만료',CANCELLED:'손님이 취소했어요',WITHDRAWN:'매장 사정으로 취소',REFUNDED:'전액 환불',EXPIRED:'입장 기한 만료',STOPPED:'접수 중단',LEFT:'퇴점 완료',SKIPPED:'대체 문의 중단'})[e.data.state]||'사용한 영수증',e.data.state,e.data.leg===2);
 });
 async function issue(scenario=''){
   if(inFlight||booting)return false;
   inFlight=true;
   const retry=!!spec;
   if(!spec)spec={event_id:'test-'+uid(),party:+el('headcount').value,...(scenario?{scenario}:{origin:'ORIG_01'})};
   const sent=spec;persist({pending:sent});
   try{
      const r=await request(sent.scenario?'/api/pos/round':'/api/pos/issue',sent);
      show(r);spec=null;started=true;
      if(retry)flash('응답을 받지 못한 직전 거래부터 확인했어요.');
      return !retry;
   }catch(e){
      if(e.key&&e.key!=='DB_UNAVAILABLE'){
        spec=null;persist(current?{sale:current.sale}:null);flash(message(e));
      }else flash('발급 결과 확인 필요 · 다시 누르면 같은 거래로 확인해요.');
      return false;
   }
   finally{inFlight=false}
 }
 async function restore(){
   if(started||inFlight||booting)return;
   booting=true;
   const last=previous(),sale=last?.pending?.event_id||last?.sale;
   try{
      const {receipt:r}=await request('/api/pos/resume',sale?{event_id:sale}:{});
      started=true;
      if(r){show(r);return}
      if(last?.pending){
        spec=last.pending;paperNote('발급 결과 미확인');
        flash('새 QR을 누르면 같은 거래로 확인해요.');return;
      }
      if(sale){persist(null);paperNote('종료된 거래 · 새 QR 발급');return}
   }catch{paperNote('기존 거래 확인 중');return}
   finally{booting=false}
   await issue();
 }
 async function retirePair(){
   const old=key;key='';el('pair-img').hidden=true;generation++;
   if(old)await request('/api/pos/pair-close',{key:old});
 }
 async function newPair(){
   if(!dialog.open)dialog.showModal();
   const releasing=retirePair(),version=generation;
   text('pair-state','새 코드 준비 중');await releasing;
   if(!dialog.open||version!==generation)return;
   if(loop){text('pair-state','현재는 노트북 전용이에요. 휴대폰 연결 실행 파일을 여세요.');return}
   const data=await request('/api/pos/pair',{scope:el('scope').value});
   if(!dialog.open||version!==generation){await request('/api/pos/pair-close',{key:data.key});return}
   key=data.key;el('pair-img').src='/api/pos/pair/'+key;
   el('pair-img').hidden=false;
   text('pair-state','한 번만 사용 · '+hm(data.expires)+'까지');
 }
 dialog.addEventListener('close',()=>retirePair().catch(()=>flash('연결 코드 해제를 확인하지 못했어요. 코드 기한은 3분이에요.')));
 window.addEventListener('pagehide',()=>{
   if(key)fetch('/api/pos/pair-close',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key}),keepalive:true}).catch(()=>{});
 });
 el('scope').onchange=()=>newPair().catch(e=>flash(message(e)));
 async function sync(){
   try{
    health=await request('/api/pos/health');
    document.querySelector('[data-go=recover]').hidden=health.active===0;
    const replay=({REPLAY_CITY:'21:04:36',REPLAY_PAST:'21:20:08'})[health.source];
    text('present',(replay?'12/15 자료 재생 '+replay:health.source==='DEMO'?'모의 '+health.clock:'관측 대조')+' · 가상 영수증');
    text('connection',(health.online.length?'● 접수대 연결':'접수대 대기')+(health.paired?' · 점주 폰 '+health.paired+'대':'')+' · '+(loop?'노트북 전용':document.body.dataset.net==='1'?'인터넷':'사설망'));
    if(!started)await restore();
    if(dialog.open&&!loop&&key){
      const requested=key,reply=await request('/api/pos/pair-state',{key:requested});
      if(key===requested&&reply.status!=='WAITING'){
        el('pair-img').hidden=true;
        text('pair-state',reply.status==='CONNECTED'?'점주 폰 연결됨 · 이 창을 닫으세요.':
          reply.status==='PAIRED'?'연결 완료 · 점주 폰에서 접수 화면을 열어 두세요.':'코드 기한이 지났어요. 새 코드를 받으세요.');
      }
    }
    if(el('guide').open)await report();
    if(current&&!current.used&&health.now>=current.until)paperNote('문의 기한 만료 · 새 QR 발급');
   }catch{text('connection','연결을 다시 확인하고 있어요.')}
 }
 async function report(){
   const r=await request('/api/pos/report');
   text('team-summary','가상 영수증 '+r.teams+'팀 · 문의 '+r.attempts+'회 · 첫 수락 '+r.first_accepted+
     '팀 · 대체 수락 '+r.relayed_accepted+'팀 · 입장 '+r.arrivals+'팀 · 유효 결제 '+r.paid+
     '팀 · 모의 순액 '+NR.money(r.net_krw)+'원 · 매장 철회 '+r.withdrawn+'건');
 }
 el('guide').addEventListener('toggle',()=>{if(el('guide').open)report().catch(()=>text('team-summary','기록을 다시 확인해 주세요.'))});
 document.addEventListener('click',async e=>{
   const b=e.target.closest('[data-go]');if(!b||b.disabled)return;
   const op=b.dataset.go;b.disabled=true;
   try{
     if(op==='issue')await issue();
     if(op==='recover'&&!inFlight&&!booting){
       if(spec){flash('발급 결과를 먼저 확인해 주세요.');return}
       inFlight=true;
       try{
         const {receipt:r}=await request('/api/pos/resume',{active:true});
         if(r){show(r);window.scrollTo(0,0)}
         else flash('진행 중인 방문이 없어요.');
       }finally{inFlight=false}
     }
     if(op==='next'&&await issue('normal'))flash('평일 21:20 · 접수를 열고 새 영수증을 발급했어요.');
     if(op==='pair')await newPair();
     if(op==='close')dialog.close();
     if(op==='unpair'&&confirm('점주 폰 연결을 모두 해제할까요?')){
       await request('/api/pos/unpair',{});key='';generation++;el('pair-img').hidden=true;text('pair-state','연결을 해제했어요.');
     }
     if(op==='print'){
       if(loop){flash('휴대폰 연결 모드에서 인쇄해야 QR을 사용할 수 있어요.');return}
       if(!current||el('qr').hidden||!el('qr').naturalWidth){flash('새 영수증을 먼저 발급해 주세요.');return}
       const sale=current.sale;
       const result=await request('/api/pos/resume',{event_id:sale});
       if(!result.receipt?.printable||current?.sale!==sale||el('qr').hidden){flash('이미 사용했거나 만료된 영수증이에요.');return}
       window.print();
     }
     if(op==='void'&&current&&confirm('사용 전 영수증과 대기·입장 약속을 취소할까요?')){
       await request('/api/pos/void/'+current.token,{});
       paperNote('취소된 영수증');
       document.body.classList.add('invalid');current=null;persist(null);
     }
     if(op==='open'){await request('/api/pos/reopen',{});flash('비어 있는 가상 매장의 접수를 열었어요. 이제 새 QR을 발급하세요.')}
     if(['late','normal','city','past'].includes(op)){
       if(!await issue(op))return;
       window.scrollTo(0,0);
       flash(({late:'손님 화면의 막차 알림에서 잠실을 누르세요.',normal:'평일 밤으로 돌아왔어요.',
         city:'12월 15일 자료 재생 · 4분 36초 경과. 카페를 눌러 보세요.',
         past:'같은 자료 재생 · 20분 8초 경과. 카페를 눌러 보세요.'})[op]);
     }
   }catch(err){flash(message(err))}
   finally{b.disabled=false;sync()}
 });
 watch(sync,4200);restore();
})();
