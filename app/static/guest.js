import {$,esc,num,api,toast,id,bindLive,timer} from './common.js';
const origin=document.body.dataset.origin, url=new URL(location.href);
const routeKeys=['GANGNAM','JAMSIL','HONGDAE','EULJIRO','WANGSIMNI','SINSEOL','KONKUK','SINDORIM','KONKUK_L7'];
const languages=['ko','en','ja','zh'];
let lang=url.searchParams.get('lang')||localStorage.getItem('nr-lang')||navigator.language.slice(0,2);
if(!languages.includes(lang))lang='ko';
let msg,party=2,day='',route='JAMSIL',result=null,visit=null,focus=null,version=0;
if(window.parent!==window)document.body.classList.add('embedded');
let offset=0,sendBusy=false,refresh,previous='',ticketKey='',pendingKey=null,connected=true;
const kitchen=location.pathname.split('/').pop();
function t(key,params={}){let a=msg[key]||key;for(const [k,v]of Object.entries(params))a=a.replaceAll('{'+k+'}',String(v));return esc(a)}
const minutes=n=>n+' '+t('min');
function clockMark(code){return ['LIVE','LIVE_WEB'].includes(code)?t('sourceLive'):code==='REPLAY'?'12/15 · '+t('sourceCache'):code==='SNAPSHOT'?t('sourceCache'):t('sourceDemo')}
const station=key=>key==='KONKUK_L7'?msg.extraStation:msg.stations[routeKeys.indexOf(key)];
const shortTime=time=>time?.slice(0,5)||'–';
const option=(val,txt)=>`<option value="${val}">${esc(txt)}</option>`;
const icon=`<svg width="62" height="47" aria-hidden="true" viewBox="0 0 80 60" fill="none"><g stroke="currentColor" stroke-linecap="round" stroke-linejoin="round" stroke-width="3"><path d="M23 25h34M40 25v25m-12 0h24M8 18l3 17h14v15M11 35v15m61-32-3 17H55v15m14-15v15"/><path d="M33 14h11v6H33zM45 15h4v3h-4M35 8l1-4m5 4 1-4"/></g></svg>`;

async function language(l){
  const pack=await api('/static/'+l+'.json');
  lang=l;msg=pack;document.documentElement.lang=l;$('language').value=l;
  $('disclaimer').textContent=msg.sim;
  $('day-label').textContent=msg.day;$('station-label').textContent=msg.arrive;
  $('day').innerHTML=['DAY','SAT','END'].map(k=>option(k,msg[k])).join('');
  $('route').innerHTML=routeKeys.map(k=>option(k,station(k))).join('');
  $('route').value=route;
  $('party').setAttribute('aria-label',msg.people);
  previous='';ticketKey='';
  render();
}
function heading(){
  const dataSource=clockMark(result?.gate_snapshot.source_mode);
  $('greeting').innerHTML=`<div class="guest-kicker"><span>SEONGSU · ${esc(kitchen.slice(-2))}</span>
  <span>${dataSource} · ${esc(result?.sim_clock_hhmm||'')}</span></div>
  <h1>${t('title')}</h1><p>${t('sub')}</p>`;
  $('party').innerHTML=[1,2].map(i=>`<button type="button" data-party="${i}" aria-pressed="${party===i}">${i===1?t('one'):t('two')}</button>`).join('');
  $('day').value=day||result?.day||'DAY';$('route').value=route;
  $('day').disabled=!!result && !['SIMULATION','FAULT_INJECTION'].includes(result.gate_snapshot.source_mode);
}
function showChoices(){
  heading();
  if(!result){$('options').innerHTML=`<p class="notice">${t(connected?'wait':'error')}</p>`;return}
  const rail=result.transit_cutoff;
  $('last').innerHTML=`<span class="rail">2</span><strong>${t('last',{time:(rail.next_day?t('next')+' ':'')+rail.last_departure_hhmm})}</strong> <span>→ ${esc(station(rail.route_id))}</span>${rail.legs.length>1?`<small>${t('transfer')}</small>`:''}`;
  const card=(r,i)=>{
    const [name,drink]=msg.shops[r.shop_index];
    return `<article class="shop ${i?'':'best'}">
      <div class="shop-head"><div><div class="eyebrow">${String(i+1).padStart(2,'0')} &nbsp;·&nbsp; ${t('pill')}</div>
      <h2>${esc(name)}</h2></div><span class="shop-picture">${icon}</span></div>
      <p class="offer">${esc(drink)} <b>${t('price',{n:num(r.est_ticket_krw)})}</b></p>
      <div class="trip-line"><span>${t('walk',{n:r.walk_min})}</span><span>${t('stay',{n:r.stay_min})}</span><span>${t('toStation',{n:r.station_walk_min})}</span></div>
      <div class="fine"><span>${t('limit',{time:r.last_order_hhmm})}</span><strong>${t('extra',{n:r.transit_margin_min})}</strong></div>
      <button class="${i?'soft':'primary'} wide" data-pick="${r.store_id}" ${sendBusy?'disabled':''}>${r.inquiry?t('ask'):t('quick')} <span>↗</span></button></article>`};
  const list=result.recommendations;
  const late=result.candidates.find(c=>c.store_id==='DEST_03'&&c.block_reasons.includes('LAST_TRANSIT_RISK'));
  const flag=late&&result.status==='OK'?`<div class="notice warn">${esc(msg.shops[3][0])} · ${t('lateRoute',{n:-late.transit_margin_min})}</div>`:'';
  const lost={HELD_BY_STALENESS:'stale',CONGESTED_ZONE:'block',QUIET_STOP:'paused',OUTSIDE_HOURS:'closed'}[result.status]||'unavailable';
  $('options').innerHTML=flag+(list.length?`<p class="guest-hint">${t(list[0].inquiry?'askhint':'sim')}</p>${list.map(card).join('')}`:`<div class="empty-guest">${icon}<h2>${t(lost)}</h2><button class="soft" id="retry">${t('refresh')}</button></div>`);
  $('guest-foot').innerHTML=`${t('safe')}<br>${t('charge')}<br>${t('schedule')}`;
}
function left(){return Math.max(0,Math.ceil((visit.expires*1000-Date.now()-offset)/1000))}
function showVisit(){
  const r=visit, row=r.details.item, s=r.status, waiting=s==='REQUESTED', held=s==='HELD', current=waiting||held;
  const key={REQUESTED:'asking',HELD:'hold',CANCELLED:'canceled',EXPIRED:'expired',TIMED_OUT:'timed',CHECKED_IN:'checkin',SETTLED:'paid',REFUNDED:'refund',LEFT:'gone',DECLINED:'decline',STOPPED:'paused',REVIEW:'end'}[s]||'end';
  const [title,offer]=msg.shops[row.shop_index], step=waiting?1:held?2:3;
  const success=['CHECKED_IN','SETTLED','REFUNDED'].includes(s);
  $('ticket').innerHTML=`<div class="ticket-title"><span>${clockMark(r.source_mode)} · ${esc(r.details.time)}</span><b>${t('step2')} / ${esc(station(r.details.transit.route_id))}</b></div>
  <article class="pass ${held?'arrive':''}">
   <div class="steps">${[1,2,3].map(i=>`<i class="${step>=i?'filled':''}"></i>`).join('')}</div>
   <div class="pass-inner"><span class="eyebrow">NIGHT RELAY &nbsp; / &nbsp; ${t('step2')}</span><h1>${t(key)}</h1>
   <div class="shop-name">${esc(title)}</div><p>${esc(offer)} · ${t('walk',{n:row.walk_min})}</p>
   ${current?`<div class="timeblock"><small>${waiting?t('waittime'):t('timeLeft')}</small><strong class="count" id="remaining">${timer(left())}</strong></div>`:''}
   ${held?`<div class="entry-box"><span>${t('code')}</span><strong>${esc(r.checkin_code)}</strong></div><p>${t('show')}<br>${t('quiet')}</p>`:''}
   ${waiting?`<p class="waiting-copy">${t('before')}<br>${t('noHold')}</p>`:''}
   ${r.amount!==null?`<div class="timeblock"><span>${t('money')}</span><strong>₩${num(r.amount)}</strong></div>`:''}
   ${current?`<button class="ticket-cancel" id="cancel">${waiting?t('confirm'):t('cancel')}</button>`:s==='CHECKED_IN'?`<p>${t('pay')}</p>`:`<button class="primary wide" id="back">${t(success?'reserveAgain':'other')}</button>`}
   </div></article>
   <p class="notice" id="disconnected" ${connected?'hidden':''}>${t('previous')}</p>
   <p class="guest-hint">${current?t('tips'):t('sim')}</p>`;
  $('guest-foot').innerHTML=`${t('pay')}<br>${t('schedule')}`;
}
function render(){
  if(!msg)return;
  $('selection').hidden=!!visit;$('ticket').hidden=!visit;
  if(visit){
    let signature=[lang,visit.status,visit.res_id,visit.amount,visit.expires].join('/');
    if(signature!==ticketKey){ticketKey=signature;showVisit();window.scrollTo(0,0)}
    if($('disconnected'))$('disconnected').hidden=connected;
  }else{
    ticketKey='';
    const sig=JSON.stringify([lang,route,party,day,result?.day,result?.revision,result?.recommendations,result?.status,result?.gate_snapshot?.ppltn_time,connected]);
    if(previous!==sig){previous=sig;showChoices()}
  }
}
function setVisit(v){
  visit=v;focus=v?.res_id??null;
  if(v){offset=1000*v.server_time-Date.now();sessionStorage.setItem('nr-visit',v.res_id)}
  else {sessionStorage.removeItem('nr-visit');previous=''}
  render();
}
function args(){return {origin_store_id:origin,party_size:party,transit_dest:route,day:day||null,lang}}
async function sync(){
  if(!msg||sendBusy)return;
  const op=++version;
  try{
    if(focus){
      const next=await api('/api/relay/status/'+encodeURIComponent(focus));
      if(op===version){connected=true;setVisit(next)}
    }else{
      const next=await api('/api/relay/recommend',args());
      if(op===version){
        const sourceChanged=result&&next.revision!==result.revision;
        result=next;connected=true;
        if(sourceChanged&&day&&window.parent!==window){day='';await sync();return}
        render();
      }
    }
  }catch(e){
    if(op!==version)return;
    if(e.status==='NO_RESERVATION'){setVisit(null);await sync()}
    else{connected=false;render()}
  }
}
function change(){pendingKey=null;result=null;version++;previous='';render();sync()}
$('language').onchange=async e=>{const value=e.target.value;localStorage.setItem('nr-lang',value);await language(value)};
$('party').onclick=e=>{const b=e.target.closest('[data-party]');if(b&&!sendBusy){party=+b.dataset.party;change()}};
$('day').onchange=e=>{day=e.target.value;change()};
$('route').onchange=e=>{route=e.target.value;change()};
document.addEventListener('click',async e=>{
  const b=e.target.closest('button');if(!b||sendBusy)return;
  if(b.id==='back'){setVisit(null);change();return}
  if(b.id==='retry'){sync();return}
  if(!b.dataset.pick&&b.id!=='cancel')return;
  if(b.id==='cancel'&&!confirm(msg.release))return;
  sendBusy=true;b.disabled=true;version++;
  try{
    if(b.dataset.pick){
      const picked=result.recommendations.find(x=>x.store_id===b.dataset.pick);
      if(!picked)return;
      if(!pendingKey||pendingKey.store!==picked.store_id)pendingKey={store:picked.store_id,key:id()};
      const v=await api('/api/relay/hold',{...args(),dest_store_id:picked.store_id,version:picked.version,revision:result.revision,request_id:pendingKey.key});
      pendingKey=null;setVisit(v);
    }else setVisit(await api('/api/relay/cancel/'+focus,{}));
  }catch(err){
    if(err.status)pendingKey=null;
    try{const self=await api('/api/relay/self');if(self.visit)setVisit(self.visit)}catch{}
    toast(msg[({SOLD_OUT:'sold',STALE_OFFER:'changed',TOO_MANY_REQUESTS:'tooOften'})[err.status]||'error']);
  }finally{sendBusy=false;b.disabled=false;sync()}
});
let refreshing=false;
setInterval(()=>{
  if(!visit?.expires||!$('remaining'))return;
  const n=left();$('remaining').textContent=timer(n);
  if(n===0&&!refreshing){
    refreshing=true;
    if(visit.status==='HELD')$('ticket').querySelector('.entry-box')?.setAttribute('hidden','');
    sync().finally(()=>setTimeout(()=>refreshing=false,1000));
  }
},250);
async function boot(){
  await language(lang);
  try{
    const old=sessionStorage.getItem('nr-visit'), self=await api('/api/relay/self');
    if(old)focus=old;
    else if(self.visit&&!['REFUNDED','SETTLED','REVIEW'].includes(self.visit.status))setVisit(self.visit);
  } catch{connected=false}
  refresh=bindLive(sync);
}
boot().catch(()=>toast('다시 연결해 주세요 · Please reconnect'));
