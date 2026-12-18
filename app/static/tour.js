'use strict';
// The public entrance: one visitor plays both the guest and the shop, and the guide follows what really happened.
(()=>{
 const {el,request,text,watch}=NR,body=document.body;
 const framed=window.top!==window;
 if(framed)el('framed').hidden=false;
 const small=matchMedia('(max-width:1119px)'),box=el('qr-box');
 const current={token:body.dataset.token,printable:body.dataset.printable==='1'};
 let phase='',leg=0,arrived=0,leaving=false,away=false;      // away: another phone holds the guest side

 // step, whose turn it is, what to do now
 function plan(state,n){
   if(state==='READY')return [1,'guest',body.dataset.scene==='late'
     ?'「막차 알림」에서 「잠실」을 고르고 「카페」'
     :'「카페」를 누르고 「릴레이 시작」'];
   if(state==='REQUESTED')return n>1
     ?[3,'shop','다음 가게예요. 「받을게요」']
     :[2,'shop','「지금은 어려워요」를 눌러 보세요'];
   if(state==='SWITCHING')return [2,'','다음 가게에 묻고 있어요'];
   if(state==='HELD')return [4,'shop','손님의 번호 여섯 자리를 넣으세요'];
   if(state==='CHECKED_IN')return [4,'shop','결제 금액을 기록하세요'];
   if(state==='SETTLED')return [5,'','한 바퀴를 마쳤어요. 결제된 손님만 6%예요'];
   if(state==='EXHAUSTED')return [2,'guest','세 곳 모두 어렵대요. 다음 행동을 고르세요'];
   return [0,'','끝난 영수증이에요. 「처음부터 다시」를 누르세요'];
 }
 function look(side){
   body.dataset.side=side;
   for(const b of document.querySelectorAll('.tabs button'))b.setAttribute('aria-pressed',String(b.dataset.side===side));
   if(side==='shop')openShop();
   hint();
 }
 function hint(){
   const turn=body.dataset.turn;
   el('jump').hidden=!turn||turn===body.dataset.side;text('jump',turn==='shop'?'점주 화면으로':'손님 화면으로');
 }
 function follow(state,n){
   if(state===phase&&n===leg)return;
   const before=phase;phase=state;leg=n;
   const [step,turn,words]=plan(state,n);
   text('now-text',words);body.dataset.turn=turn;
   el('now-who').hidden=!turn;text('now-who',turn==='shop'?'점주':'손님');
   for(const li of document.querySelectorAll('#steps li')){
     const at=+li.dataset.step;
     li.classList.toggle('on',at===step);li.classList.toggle('done',at<step);
   }
   if(state==='HELD')remind();
   // The accepted moment happens on the guest side: show it before asking for the entry code.
   if(state==='HELD'&&before&&small.matches&&!away){clearTimeout(arrived);arrived=setTimeout(()=>look('guest'),500)}
   else hint();
   if(state!=='READY'){
     const scanned=box.open;spent();
     if(scanned){box.close();if(small.matches)look('shop')}      // a phone took the receipt: this screen is the shop now
   }
 }
 // One person plays both sides here, so the code need not be memorised while switching screens.
 async function remind(){
   const seen=await request('/api/slip/'+current.token).catch(()=>null);
   if(phase==='HELD'&&seen?.code)text('now-text',seen.code.slice(0,3)+' '+seen.code.slice(3)+' 넣고 「입장 확인」');
 }
 // On a phone the shop sits behind a tab: it opens once the guest screen has been drawn, not before.
 function openShop(){if(!framed&&!el('cashier').getAttribute('src'))el('cashier').src='/counter'}
 // The receipt QR works once. Wide screens show it from the start, phones fetch it when asked.
 function loadQr(){
   if(!current.printable||phase!=='READY'||el('qr').getAttribute('src'))return;
   for(const id of ['qr','qr-small']){el(id).src='/api/pos/print/'+current.token;el(id).hidden=false}
 }
 function spent(){
   for(const id of ['qr','qr-small'])el(id).hidden=true;
   text('qr-title','이미 쓴 QR이에요');text('qr-note','새 QR을 받으면 처음부터 시작해요.');el('qr-new').hidden=false;
   text('ticket-title','이미 쓴 QR이에요');text('ticket-note','새 QR은 여기를 누르세요');
 }
 window.addEventListener('message',e=>{
   if(e.origin!==location.origin||e.source!==el('visitor').contentWindow||e.data?.scene!=='night-relay')return;
   away=!!e.data.mirror;
   openShop();
   follow(e.data.state,e.data.leg||0);
 });
 document.addEventListener('click',e=>{
   const tab=e.target.closest('.tabs button');
   if(tab)look(tab.dataset.side);
   if(e.target.id==='jump')look(body.dataset.turn);
   if(e.target.closest('[data-qr]')){loadQr();box.showModal()}
   if(e.target===box||e.target.closest('[data-close]'))box.close();
 });
 if(current.printable){follow('READY',0);if(!small.matches)loadQr()}else spent();
 if(small.matches){
   el('visitor').addEventListener('load',openShop);setTimeout(openShop,4000);
   small.addEventListener('change',()=>{openShop();loadQr()});
 }else openShop();
 window.addEventListener('beforeunload',()=>{leaving=true});window.addEventListener('pageshow',()=>{leaving=false});
 // Both frames follow the demo themselves. This page only has to notice that its room is gone.
 // Gone at the very first answer means this browser keeps no cookies: reloading would never end.
 let met=false;
 watch(async()=>{
   try{await request('/api/pos/health');met=true}
   catch(e){
     if(e.key==='ROOM_GONE'&&!framed&&!leaving){
       if(met)location.replace('/');
       else{text('framed','시연에 연결하지 못했어요. 브라우저에서 쿠키를 켠 뒤 여기를 누르세요 ↗');el('framed').hidden=false}
     }
     if(e.key==='PRESENTER_ONLY')text('now-text','이 브라우저가 다른 시연에 연결됐어요. 「처음부터 다시」를 누르면 새로 시작해요.');
     throw e;
   }
 },30000,true);
})();
