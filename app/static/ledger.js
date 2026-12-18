import {$,api,esc,num,won,id,text,watch,bindLive,toast} from './common.js';
const accounts={RECEIVABLE:'수용 가게 미수금',PAYABLE:'송객 가게 지급 예정','REVENUE:PLATFORM':'운영 몫'};
let current,chosen,version,busy=false;
function table(titles,rows){return `<div class="table-scroll"><table><thead><tr>${titles.map(x=>'<th>'+esc(x)+'</th>').join('')}</tr></thead><tbody>${rows.map(r=>'<tr>'+r.map(s=>'<td>'+esc(s)+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`}
function display(data){
 current=data;
 const orders=data.orders.filter(o=>o.state==='POSTED'&&o.res_id);
 if(!orders.some(o=>o.order_id===chosen))chosen=orders[0]?.order_id;
 $('summary').innerHTML=[['매장 확인 순액',won(data.payment_net)],['6% 후불 가정',won(data.fees)],['4% 송객 가게',won(data.sender)],['차액 · 운영 몫',won(data.retained)]].map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('');
 text('balance-check',data.balanced?'차변 = 대변':'불일치');
 $('order-list').innerHTML=orders.length?`<label for="order-select">주문 선택</label><select class="wide" id="order-select">${orders.map(o=>`<option value="${esc(o.order_id)}" ${chosen===o.order_id?'selected':''}>${esc(o.dest)} · ${esc(o.order_id.slice(-6))} · 잔액 ${won(o.remaining)}</option>`).join('')}</select>`:'<p class="muted">기록한 주문이 없어요.</p>';
 if($('order-select'))$('order-select').onchange=e=>{chosen=e.target.value};
 $('refund-panel').hidden=!orders.length;
 $('trial').innerHTML=table(['계정','차변','대변','순잔액'],[...data.accounts.map(a=>[accounts[a.account],num(a.debit),num(a.credit),num(a.balance)]),['합계',num(data.total_debit),num(data.total_credit),num(data.total_debit-data.total_credit)]])+`<p class="notice">역송객 기장 보류 ${data.held_count}건 · 통화 원</p>`;
 $('journal').innerHTML=table(['주문','이벤트','계정','차변','대변'],data.lines.map(l=>[l.oid.slice(-6),l.kind==='REFUND'?'취소':'확인',accounts[l.account],num(l.debit),num(l.credit)]));
}
const refresh=bindLive(async()=>{const d=await api('/api/ops/ledger');const sig=JSON.stringify(d);if(sig!==version){version=sig;display(d)}});
function renderAblation(d){
 const names=['평점 순 추천','좌석 한도 적용','공공 조건 추가','손익 조건·목적 변경'];
 $('ablation').innerHTML=table(['비교 조건','요청','성사','초과 배정','막차 위반','혼잡 위반','지연 보류','하루 모형 순증액'],d.modes.map((r,i)=>[names[i],num(r.total_requests),num(r.total_fulfilled),num(r.overbooking_crashes),num(r.transit_violations),num(r.congestion_violations),num(r.held_by_staleness),won(Math.round(r.avg_nightly_net_new_krw))]));
 text('batch-label',d.nights+'일 × 100팀 · '+(d.recomputed?'HiGHS 재계산':'저장된 결과')+' · 고정 난수 '+d.seed);
}
function margin(){
 const m=Number($('margin').value),q=Number($('increment').value);
 if(m<1||m>100||q<0||q>100||!$('increment').value){text('margin-result','범위를 확인해 주세요.');return}
 const value=Math.round(18000*q*m/10000-1080);
 $('margin-result').innerHTML=`<div class="inline-foot"><span>손익분기 ${(600/m).toFixed(2)}%</span><b class="${value>0?'positive':'negative'}">${won(value)} / 건</b></div>`;
}
let sequence=0;
async function extension(){
 const seq=++sequence;
 if(!$('parties').checkValidity()||!$('parties').value){text('extension','1~100팀을 입력해 주세요.');return}
 const data=await api('/api/ops/extension-check?store_id='+$('venue').value+'&expected_parties='+Number($('parties').value));
 if(seq===sequence)$('extension').innerHTML=`<div class="inline-foot">추가 비용을 뺀 뒤 <b class="${data.profitable?'positive':'negative'}">${won(data.net_after_cost)}</b></div>`;
}
for(const k of ['margin','increment'])$(k).oninput=margin;
for(const k of ['venue','parties'])$(k).oninput=()=>extension().catch(()=>toast('조건을 확인해 주세요.'));
margin();extension();api('/api/ops/ablation').then(renderAblation);
watch(async (action,value)=>{
 if(action==='batch'){
   if(busy)return;busy=true;text('batch-label','동일 조건으로 계산하고 있어요…');
   try{renderAblation(await api('/api/ops/ablation/run',{nights:Number(value)},98000))}catch(e){text('batch-label','계산 실패 · 앞선 표를 유지했어요.');throw e}finally{busy=false}
   return;
 }
 const order=current.orders.find(o=>o.order_id===chosen);if(!order)return;
 if(action==='dupe'||action==='loop'){
   const r=await api('/api/ops/ledger/test-'+(action==='dupe'?'duplicate':'collusion'),{});
   text('test-info',r.status==='DUPLICATE_IGNORED'?'같은 요청이어서 추가로 기록하지 않았어요.':'24시간 안에 역방향 송객이 있어 기장을 보류했어요.');
 }else{
   const amount=action==='full'?order.remaining:Number($('refund-amount').value);
   if(!Number.isSafeInteger(amount)||amount<1){toast('취소할 금액을 확인하세요.');return}
   if(action==='full'&&!confirm('이 시연 건의 잔액 전체를 취소할까요?'))return;
   const r=await api('/api/ops/ledger/refund',{order_id:order.order_id,idempotency_key:'refund:'+order.order_id+':'+order.refunded+':'+amount,amount_krw:amount,sender_store:order.sender,dest_store:order.dest});
   text('test-info',r.status==='DUPLICATE_IGNORED'?'이미 처리한 환불이에요.':won(amount)+' 취소 · 잔액 '+won(r.remaining_krw));
 }
 await refresh();
});
