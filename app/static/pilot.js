import {$,api,esc,won,toast,errorMessage} from './common.js';
const fields={total_teams:'계산 팀',issued_teams:'안내 팀',arrivals:'도착 팀',valid_payments:'유효 결제 팀',total_sales:'수용점 총매출(원)',refunds:'환불(원)',extra_cost:'추가 비용(원)',open_minutes:'영업 합계(분)',walkins_lost:'현장 손님 거절(팀)',incidents:'중단 사유(건)'};
let report;
function fill(){
 const row=report.rows.find(r=>r.night===$('date-select').value);
 for(const k in fields)$(k).value=row[k]??'';
}
function render(data){
 report=data;
 const before=$('date-select').value;
 $('date-select').innerHTML=data.rows.map(r=>`<option value="${r.night}">${r.night} · ${r.arm==='QR'?'QR 안내':'구두 안내'} · ${r.pair}번 짝 ${r.net!=null?'✓':''}</option>`).join('');
 if(before)$('date-select').value=before;
 $('pilot-fields').innerHTML=Object.entries(fields).map(([k,label])=>`<label>${esc(label)}<input id="${k}" name="${k}" type="number" min="0" required step="1" max="10000000000"></label>`).join('');
 $('pilot-totals').innerHTML=[['저장한 날짜',data.filled+'/28일'],['비교 가능',data.pairs+'/14쌍'],['QR일 − 구두일 평균',data.mean_difference==null?'미산출':won(data.mean_difference)],['양측 p값',data.p_two_sided==null?'14쌍 필요':data.p_two_sided.toFixed(4)]].map(([k,v])=>`<div><span>${k}</span><b>${v}</b></div>`).join('');
 let html='<table><thead><tr><th>짝</th><th>QR일</th><th>구두일</th><th>차이</th></tr></thead><tbody>';
 for(let i=1;i<=14;i++){
  const pair=data.rows.filter(r=>r.pair===i);
  const a=pair.find(r=>r.arm==='QR'),b=pair.find(r=>r.arm==='VOICE');
  html+=`<tr><td>${i}</td><td>${a.net!=null?won(a.net):a.night.slice(5)}</td><td>${b.net!=null?won(b.net):b.night.slice(5)}</td><td>${a.net!=null&&b.net!=null?won(a.net-b.net):'—'}</td></tr>`;
 }
 $('pilot-table').innerHTML=html+'</tbody></table>';fill();
}
$('date-select').onchange=fill;
$('pilot-form').onsubmit=async e=>{
 e.preventDefault();
 const night=$('date-select').value;
 if(report.rows.find(r=>r.night===night).net!=null&&!confirm('기존에 연습한 일별 수치를 교체할까요?'))return;
 const values=Object.fromEntries(Object.keys(fields).map(k=>[k,Number($(k).value)]));
 try{render(await api('/api/ops/pilot',{night,values}));toast('연습한 수치를 이 컴퓨터에 저장했어요.')}catch(e){toast(errorMessage(e))}
};
api('/api/ops/pilot').then(render).catch(e=>toast(errorMessage(e)));
