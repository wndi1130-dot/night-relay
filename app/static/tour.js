'use strict';
// The public entrance: one visitor plays both the guest and the shop, and the guide follows what really happened.
(()=>{
 const {el,request,text,watch}=NR,body=document.body;
 const framed=window.top!==window;
 if(framed)el('framed').hidden=false;
 const small=matchMedia('(max-width:1119px)'),phone=document.querySelector('details.phone');
 const current={token:body.dataset.token,printable:body.dataset.printable==='1'};
 let phase='',leg=0,arrived=0,leaving=false;

 // step, whose turn it is, what to do now
 function plan(state,n){
   if(state==='READY')return [1,'guest',body.dataset.scene==='late'
     ?'손님 화면에서 막차 알림을 눌러 「잠실」을 고르고, 「카페」를 눌러 보세요.'
     :'손님 화면에서 「카페」를 누르고 「릴레이 시작」을 누르세요.'];
   if(state==='REQUESTED')return n>1
     ?[3,'shop','다음 가게로 저절로 넘어갔어요. 점주 화면에서 「받을게요」를 누르세요.']
     :[2,'shop','점주 화면에 문의가 왔어요. 「지금은 어려워요」를 눌러 보세요.'];
   if(state==='SWITCHING')return [2,'','다음 가게에 묻고 있어요.'];
   if(state==='HELD')return [4,'shop','손님 화면에 약도와 번호가 열렸어요. 점주 화면에 여섯 자리를 넣으세요.'];
   if(state==='CHECKED_IN')return [4,'shop','입장을 확인했어요. 점주 화면에서 결제 금액을 기록하세요.'];
   if(state==='SETTLED')return [5,'','한 바퀴를 마쳤어요. 결제가 확인된 손님만 수수료 대상으로 남아요.'];
   if(state==='EXHAUSTED')return [2,'guest','세 곳이 모두 받지 못했어요. 손님 화면에서 다음 행동을 고르세요.'];
   return [0,'','이 영수증은 여기서 끝났어요. 「처음부터 다시」를 누르면 새로 시작해요.'];
 }
 function look(side){
   body.dataset.side=side;
   for(const b of document.querySelectorAll('.tabs button'))b.setAttribute('aria-pressed',String(b.dataset.side===side));
   if(side==='shop')openShop();
   hint();
 }
 function hint(){
   const turn=body.dataset.turn,away=turn&&turn!==body.dataset.side;
   el('jump').hidden=!away;text('jump',turn==='shop'?'점주 화면으로':'손님 화면으로');
 }
 function follow(state,n){
   if(state===phase&&n===leg)return;
   const before=phase;phase=state;leg=n;
   const [step,turn,words]=plan(state,n);
   text('now-text',words);body.dataset.turn=turn;
   for(const li of document.querySelectorAll('#steps li')){
     const at=+li.dataset.step;
     li.classList.toggle('on',at===step);li.classList.toggle('done',at<step);
   }
   if(state==='HELD')remind();
   // The accepted moment happens on the guest side: show it before asking for the entry code.
   if(state==='HELD'&&before&&small.matches){clearTimeout(arrived);arrived=setTimeout(()=>look('guest'),500)}
   else hint();
   if(state!=='READY'){el('qr').hidden=true;text('qr-note','이 영수증은 이미 썼어요. 「처음부터 다시」를 누르면 새 QR이 나와요.')}
 }
 // One person plays both sides here, so the code need not be memorised while switching screens.
 async function remind(){
   const seen=await request('/api/slip/'+current.token).catch(()=>null);
   if(phase==='HELD'&&seen?.code)text('now-text','약도와 번호가 열렸어요. 점주 화면에 '+seen.code.slice(0,3)+' '+seen.code.slice(3)+' 번을 넣고 「입장 확인」을 누르세요.');
 }
 // On a phone the shop sits behind a tab: it opens once the guest screen has been drawn, not before.
 function openShop(){if(!framed&&!el('cashier').getAttribute('src'))el('cashier').src='/counter'}
 function loadQr(){
   if(!phone.open||!current.printable||phase!=='READY'||el('qr').getAttribute('src'))return;
   el('qr').src='/api/pos/print/'+current.token;el('qr').hidden=false;
 }
 window.addEventListener('message',e=>{
   if(e.origin!==location.origin||e.source!==el('visitor').contentWindow||e.data?.scene!=='night-relay')return;
   if(e.data.mirror)text('qr-note','폰이 손님으로 연결됐어요.');
   openShop();
   follow(e.data.state,e.data.leg||0);
 });
 document.addEventListener('click',e=>{
   const tab=e.target.closest('.tabs button');
   if(tab)look(tab.dataset.side);
   if(e.target.id==='jump')look(body.dataset.turn);
 });
 phone.addEventListener('toggle',loadQr);
 if(current.printable){
   text('qr-note','폰 카메라로 찍으면 폰이 손님이 되고, 이 화면의 점주가 답해요. 한 번만 쓸 수 있어요.');
   follow('READY',0);
 }
 if(small.matches){
   el('visitor').addEventListener('load',openShop);setTimeout(openShop,4000);
   small.addEventListener('change',openShop);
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
