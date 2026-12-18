'use strict';
// NIGHT RELAY guest · "Glass Night" (2026-12-16). One tap picks a kind, one tap starts the relay.
// The server owns every decision (relay hops, deadlines, codes); this file only shows it.
(()=>{
  const {el,esc,clock,money,hm,request,watch,text}=NR, W=Words;
  const pack=JSON.parse(el('resources').textContent);
  const token=document.body.dataset.token, path='/api/slip/'+token;
  let state=JSON.parse(el('boot').textContent), person=state.party||2, rail=state.route||'NONE';
  const langs=['ko','en','ja','zh'];
  let lang=new URL(location.href).searchParams.get('lang');
  if(!langs.includes(lang)){
    try{lang=localStorage.getItem('night-language')}catch{}
    if(!langs.includes(lang))lang=navigator.language.slice(0,2);
    if(!langs.includes(lang))lang='en';
  }
  let view='start',kind='cafe',style='any',pace=state.pace||'fast',transport='subway',destination='',lastView='start',browsed=false;
  // 12-16: any destination (tripTarget: {name,lat,lon} or {station,name}), its tab, and where the trip screen was opened from.
  let tripTarget=null,tripMode='',tripFrom='travel',openItin=0,mapItin=0,destQuery='',destFound=null,moreChip='';
  const openWalkSteps=new Set();
  let generation=0,spin=false,prev='',map=null,times=pack.times,observer=null,online=true,failedRetry=false;
  let baseTime=performance.now(),noticeTimer=0,dialogFocus=null,lateRetry=false,clockBase=state.now;
  let checking=false,trigger='',pendingAction='',keys=false,entered=false;
  // opening: the first-open spring is still running. lastScene: a new scene enters with motion, the same scene is patched.
  // hopMemo: where the baton was, so a hop can travel from the old shop to the new one inside a patched scene.
  let opening=true,lastScene='',hopMemo=null,lastCount='',landTimer=0,exitDone=false;
  const LAND=360;   // = .live --land in slip.css: the moment a hop lands and the new count shows
  // A refusal first holds the struck name this long (= .live --hold set per hop), so it reads as 'they said no' before the
  // relay moves on by itself. Silence already gets the server's 'moved on' beat, so it hops at once.
  const HOLD_REFUSED=640;
  document.addEventListener('keydown',()=>{keys=true},true);
  document.addEventListener('pointerdown',()=>{keys=false},true);
  // Where the page is scrolled, kept from scroll events so a scene change never has to ask the layout for it.
  let scrolledY=0;addEventListener('scroll',()=>{scrolledY=window.scrollY},{passive:true});

  // ---- Sound & touch: synthesized, 0 bytes. Browsers allow audio only after the first touch.
  // Values from .spearhead/redesign-261216/MOTION_SPEC.md §6·§7: energy kept in 1–3.2 kHz so it cuts through a loud bar,
  // nothing under 400 Hz. Our own synthesis; no game or library samples.
  const EARCONS={
    tap:{osc:[{type:'triangle',f0:990,a:2,d:56,gain:.34},{type:'sine',f0:1705,a:1,d:26,gain:.133},{type:'sine',f0:2655,a:1,d:13,gain:.074}],lowpass:2600,noise:{ms:12,type:'bandpass',f:1850,q:3,a:1,d:10,gain:.414}},
    swoosh:{noise:{ms:220,type:'bandpass',f:600,f1:3200,q:1.2,a:40,d:180,gain:.28}},
    hop:{notes:[{f:1568,at:0},{f:1175,at:110}],type:'sine',partial:{type:'triangle',mult:2,gain:.25},a:3,d:160,gain:.45},
    declined:{osc:[{type:'triangle',f0:740,f1:587,sweep:140,a:5,d:220,gain:.35}],lowpass:2000},
    caught:{notes:[{f:1047,at:0},{f:1319,at:85},{f:1568,at:170,d:520}],type:'triangle',partial:{type:'sine',mult:2,gain:.3},
      a:4,d:260,gain:.55,noise:{ms:60,type:'highpass',f:6000,gain:.1}}
  };
  const HAPTICS={tap:12,hop:[18,60,18],declined:40,caught:[30,50,30,50,80]};
  const Sound=(()=>{
    let ctx=null,bus=null,voices=0;
    const muted=()=>{try{return localStorage.getItem('night-sound')==='off'}catch{return false}};
    function unlock(){
      if(ctx||muted())return;
      try{
        ctx=new (window.AudioContext||window.webkitAudioContext)();
        const comp=ctx.createDynamicsCompressor(),out=ctx.createGain();
        comp.threshold.value=-12;comp.ratio.value=4;out.gain.value=.8;
        bus=ctx.createGain();bus.connect(comp);comp.connect(out);out.connect(ctx.destination);
      }catch{ctx=null}
    }
    function env(g,t,peak,a,d){g.gain.setValueAtTime(0,t);g.gain.linearRampToValueAtTime(peak,t+a/1000);g.gain.exponentialRampToValueAtTime(.0005,t+(a+d)/1000)}
    function osc(type,f0,f1,sweep,t,a,d,gain,dest){
      const o=ctx.createOscillator(),g=ctx.createGain();o.type=type;o.frequency.setValueAtTime(f0,t);
      if(f1)o.frequency.exponentialRampToValueAtTime(f1,t+sweep/1000);
      env(g,t,gain,a,d);o.connect(g);g.connect(dest);o.start(t);o.stop(t+(a+d)/1000+.03);
    }
    function noise(n,t){
      const len=Math.ceil(ctx.sampleRate*n.ms/1000),buf=ctx.createBuffer(1,len,ctx.sampleRate),data=buf.getChannelData(0);
      for(let i=0;i<len;i++)data[i]=Math.random()*2-1;
      const s=ctx.createBufferSource(),f=ctx.createBiquadFilter(),g=ctx.createGain();
      s.buffer=buf;f.type=n.type;f.frequency.setValueAtTime(n.f,t);if(n.f1)f.frequency.exponentialRampToValueAtTime(n.f1,t+n.ms/1000);
      if(n.q)f.Q.value=n.q;env(g,t,n.gain,n.a||1,n.d||n.ms);s.connect(f);f.connect(g);g.connect(bus);s.start(t);
    }
    function render(e){
      const t=ctx.currentTime+.005;let dest=bus;
      if(e.lowpass){const f=ctx.createBiquadFilter();f.type='lowpass';f.frequency.value=e.lowpass;f.connect(bus);dest=f}
      (e.osc||[]).forEach(o=>osc(o.type,o.f0,o.f1,o.sweep,t,o.a,o.d,o.gain,dest));
      (e.notes||[]).forEach(n=>{
        const at=t+n.at/1000,d=n.d||e.d;
        osc(e.type,n.f,0,0,at,e.a,d,e.gain,dest);
        if(e.partial)osc(e.partial.type,n.f*e.partial.mult,0,0,at,e.a,d*.7,e.gain*e.partial.gain,dest);
      });
      if(e.noise)noise(e.noise,t);
    }
    return {unlock,play(name){
      if(!ctx||muted()||!EARCONS[name]||voices>=4)return;
      try{if(ctx.state==='suspended')ctx.resume();voices++;render(EARCONS[name]);setTimeout(()=>voices--,700)}catch{}
    }};
  })();
  const buzz=name=>{try{if(navigator.vibrate)navigator.vibrate(HAPTICS[name]??name)}catch{}};
  document.addEventListener('pointerdown',e=>{
    Sound.unlock();
    // Press shows on the first frame of the touch; the click (release) carries the sound.
    const b=e.target.closest?.('button,.go,a.resume');if(!b||b.disabled)return;
    b.classList.add('is-pressed');
    const up=()=>{b.classList.remove('is-pressed');removeEventListener('pointerup',up,true);removeEventListener('pointercancel',up,true)};
    addEventListener('pointerup',up,true);addEventListener('pointercancel',up,true);
  },{capture:true,passive:true});

  // ---- History (only a standalone tab owns it; the presenter's embedded phone never does).
  const trail=[{view:'start'}],pageKey=NR.uid();
  let inTab=window.top===window&&!pack.stage,depth=0,replaying=false;
  if(inTab){try{history.replaceState({nr:pageKey,n:0},'');history.scrollRestoration='manual'}catch{inTab=false}}
  function remember(layer=''){
    if(!inTab||replaying)return;
    try{history.pushState({nr:pageKey,n:depth+1},'');trail.length=++depth;
      trail.push({view,kind,style,transport,destination,trip:tripTarget,from:tripFrom,layer,phase:state.status})}catch{inTab=false}
  }
  function rewind(){if(!inTab||!depth||replaying)return;try{history.go(-depth)}catch{inTab=false}}
  window.addEventListener('popstate',event=>{
    if(!inTab||event.state?.nr!==pageKey)return;
    const frame=trail[event.state.n];if(!frame)return;
    depth=event.state.n;replaying=true;
    try{
      closeSheet(false);
      const valid=!frame.phase||frame.phase===state.status,was=view,wasTrip=tripTarget;
      view=valid?frame.view:'start';
      if(valid){kind=frame.kind||kind;style=frame.style||'any';transport=frame.transport||transport;destination=frame.destination||destination;
        tripTarget=frame.trip||tripTarget;tripFrom=frame.from||tripFrom}
      // Closing a sheet returns to the same screen: patch it in place. Replaying its entrance here was the
      // "bounce" the user saw after picking a last-train station and closing (12-16).
      display(view!==was||tripTarget!==wasTrip);
      if(valid&&['rail','cancel'].includes(frame.layer))document.querySelector('[data-act="'+frame.layer+'"]')?.click();
    }finally{replaying=false}
  });

  // ---- Words
  const pick=s=>typeof s==='string'?(s.split('|')[langs.indexOf(lang)]||s.split('|')[0]):'';
  const tr=k=>esc(pick(W[k])||k);
  const trn=(k,n)=>tr(k).replace('{n}',n);
  const raw=k=>pick(W[k])||k;            // trusted markup from words.js (<br> only)
  const shop=(sid,line=0)=>esc(pick(W.shops[sid?.slice(-2)]?.[line])||'');
  const koName=sid=>esc((W.shops[sid?.slice(-2)]?.[0]||'').split('|')[0]);
  const station=sid=>esc(pick(W.stations[sid]));
  const asset=(k,sid)=>window.Art?.icon(k,pack.art,sid)||'';
  document.addEventListener('error',e=>{
    const f=e.target?.dataset?.fallback;
    if(f&&/^(cafe|grill|zero|bar|bus|move|subway|taxi)$/.test(f))e.target.outerHTML=window.Art.icon(f);
  },true);
  // ---- City map: one Blender render of Seongsu drawn like a navigation app's 3D view (static/booth/seongsu-map.avif|webp,
  // 45 KB, 1320 px shown at 880, camera 60° down so no walking route hides behind a building) with live pins, route
  // and street names on top.
  // Projection written by .spearhead/redesign-261216/blender/seongsu_map3d.py: u=a·x+c, v=e·y+f (metres, x east, y south,
  // origin 연무장길 입구). Venue points are the route ends in atlas.json, embedded so the live scene needs no map download.
  const NIGHT={w:880,h:909.33,a:1.128205,c:428.718,e:.977054,f:488.864};
  const SPOTS={"03":[236,87],"07":[-15,-263],"10":[-95,-227],"11":[8,-329],"12":[177,65],"13":[-72,-287],"14":[97,127],"15":[263,4],
    "16":[178,-126],"17":[41,271],"18":[29,-382],"19":[180,-297],"20":[-295,142],"21":[-175,-243],"22":[290,-80],"23":[143,313]};
  const LQIP='data:image/webp;base64,UklGRrgBAABXRUJQVlA4IKwBAAAwCgCdASosAC0APu1urlGppqQipypJMB2JZwAUceA/GS3H3VabV7pfAWMBjvpF2F3YdxpgHo85xFT4gFxPIFsQl6likUIz4Ws7Jh5cpyTlVi2k8wjVNuIIT4AA/tqhtaX1uXBPtroFwpPx/0uS4yFUB4AVfDXRwWA9RtUhN5iGRGm84xzyMosOo/BMN6bHF0s4ZJpUJawmFlC8UpvFlXdre+CIhivE7leN9+Qsk2gbFLjRNUH8e619gkwtLdI6rQ4Cvo9r3mvGNw1jhqmU1fVwc43GDh8fFjB439UX+MI/I4S5ByjSiXeFSwqEJpiYdNGAOpqCzqHpX8sksmCuT3P1ErRVWxSCESsH/lAJ7Nlm2/JQpD0zW7ZyojcnzqtBSXFm70waQ+pFZek8a5GVWQouCn+L0tN8KMqhTzFK8k1aCn4b2bFeOCwDLSiVKIKM4sO/jL3QD7Pr222aJpG8hPzYT//FtCAjXqbCFGyTqEorj/yYkUtzkZuLeKmEI9La+Ka2KNdsn5NparSXunzfOD2G7OJ2I+nkkH9TcFQWumEOipKdWnruZKjW25kAAA==';
  const onImage=([x,y])=>[+(NIGHT.a*x+NIGHT.c).toFixed(1),+(NIGHT.e*y+NIGHT.f).toFixed(1)];
  const spot=sid=>sid==='HERE'?onImage([0,0]):SPOTS[sid?.slice(-2)]&&onImage(SPOTS[sid.slice(-2)]);
  let cityAsked=false,cityShown=false,cityLit=false;   // lit is rendered state, so a patch never hides the picture
  function prefetchCity(){if(cityAsked)return;cityAsked=true;const i=new Image();i.decoding='async';i.src='/static/booth/seongsu-map.avif'}
  // Fit every point inside the window with a pin's margin, lean toward the shop being asked only as far as the
  // slack allows, never past the render's edge. Returns screen size too, so overlays can avoid the pins.
  // Stage height per scene, the same numbers as slip.css (.live/.caught .stage and the short-phone block): [min, vh, max, short min, short vh].
  const STAGE_H={live:[210,.33,320,190,.30],caught:[168,.25,230,130,.19],any:[240,.44,360,200,.34]};
  function frame(points,focus,kind='any'){
    const short=innerHeight<=700,[lo,f,hi,slo,sf]=STAGE_H[kind]||STAGE_H.any;
    const W=Math.min(innerWidth,480)-40,H=short?Math.max(slo,innerHeight*sf):Math.min(hi,Math.max(lo,innerHeight*f));
    const mx=short?26:46,my=short?34:40;   // short stages keep a pin ring (about 30 px) clear of the top edge
    const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
    const x0=Math.min(...xs),x1=Math.max(...xs),y0=Math.min(...ys),y1=Math.max(...ys);
    const bw=Math.max(x1-x0,1),bh=Math.max(y1-y0,1);
    const sc=Math.max(short?.37:.42,Math.min(1.1,(W-2*mx)/bw,(H-2*my)/bh));
    const sx=Math.max(0,((W-2*mx)/sc-bw)/2),sy=Math.max(0,((H-2*my)/sc-bh)/2);
    let cx=(x0+x1)/2+Math.max(-sx,Math.min(sx,(focus[0]-(x0+x1)/2)*.6));
    let cy=(y0+y1)/2+Math.max(-sy,Math.min(sy,(focus[1]-(y0+y1)/2)*.6));
    const hw=W/2/sc,hh=H/2/sc;
    cx=Math.min(Math.max(cx,hw),NIGHT.w-hw);cy=Math.min(Math.max(cy,hh),NIGHT.h-hh);
    return {W,H,sc,short,s:sc.toFixed(3),k:(1/sc).toFixed(3),cx:Math.round(cx),cy:Math.round(cy)};
  }
  // The countdown sits in whichever corner of the window has no pin (bottom-left first).

  const cityImage='<picture><source type="image/avif" srcset="/static/booth/seongsu-map.avif"><img src="/static/booth/seongsu-map.webp" alt="" width="880" height="909" decoding="async"></picture>';
  // Street names as live text (crisp at any zoom, kept upright). Each anchor is the middle of that street's leg on a
  // walking route in atlas.json (via names), with the leg's direction: [x, y, dx, dy, name]; 성수이로 has no route leg,
  // so it sits on the nearest main-road segment. A name is dropped when it would touch a pin or the window's edge.
  const ROADNAMES=[[117.5,44,0.939,0.343,'연무장길'],[41.2,-112.7,0.337,-0.941,'연무장7길'],[34.3,-243.5,-0.937,-0.348,'아차산로'],[212.2,-39.3,0.32,-0.947,'성수이로'],[119.6,-147,0.941,0.338,'성수일로6길'],[-101.3,-210,0.35,-0.937,'연무장5길'],[249.4,45.7,0.309,-0.951,'연무장11길']];
  const STATION=[198,-182];
  function roadNames(cam,avoid=[]){
    const scr=p=>[cam.W/2+(p[0]-cam.cx)*cam.sc,cam.H/2+(p[1]-cam.cy)*cam.sc],marks=avoid.map(scr);
    const segDist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],L=dx*dx+dy*dy||1;const t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/L));
      return Math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)};
    const inWin=(q,m)=>q[0]>m&&q[0]<cam.W-m&&q[1]>m&&q[1]<cam.H-m;
    let html='';
    for(const [x,y,dx,dy,n] of ROADNAMES){
      const p=onImage([x,y]),c=scr(p);let deg=Math.atan2(NIGHT.e*dy,NIGHT.a*dx)*180/Math.PI;
      if(deg>90)deg-=180;if(deg<=-90)deg+=180;
      const half=n.length*6+4,r=deg*Math.PI/180,a=[c[0]-Math.cos(r)*half,c[1]-Math.sin(r)*half],b=[c[0]+Math.cos(r)*half,c[1]+Math.sin(r)*half];
      if(!inWin(a,8)||!inWin(b,8)||marks.some(m=>segDist(m,a,b)<24))continue;
      html+=`<span class="road-name" style="--u:${p[0]};--v:${p[1]};--r:${deg.toFixed(1)}deg"><i>${n}</i></span>`;
    }
    const st=onImage(STATION),c=scr(st);
    if(inWin(c,14)&&c[0]<cam.W-70&&!marks.some(m=>Math.hypot(m[0]-c[0],m[1]-c[1])<30||segDist(m,c,[c[0]+60,c[1]])<20))
      html+=`<span class="stn" ${at(st)}><b>2</b><i>성수역</i></span>`;
    return html;
  }
  // "You are here": the label flips to the left when the dot sits in the right part of the window.
  const meTag=(cam,p,badge='')=>`<span class="me${cam.W/2+(p[0]-cam.cx)*cam.sc>cam.W*.62?' flip':''}" ${at(p)}><i></i><small>${badge?`<em class="me-badge">${badge}</em>`:''}${tr('here')}</small></span>`;
  const CLOCK='<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="8" cy="8" r="5.6"/><path d="M8 5v3.2l2 1.4"/></svg>';
  const XMARK='<svg viewBox="0 0 16 16" width="15" height="15" aria-hidden="true"><path d="M4.2 4.2l7.6 7.6M11.8 4.2l-7.6 7.6" stroke="currentColor" stroke-width="2.8" stroke-linecap="round"/></svg>';
  const at=(p,extra='')=>`style="--u:${p[0]};--v:${p[1]}${extra}"`;
  function stage(cam,inner,overlay='',avoid=[]){
    return `<div class="stage" style="--s:${cam.s};--k:${cam.k};--cx:${cam.cx};--cy:${cam.cy}">
      <div class="city" aria-hidden="true" style="background-image:url(${LQIP})">${cityImage}${roadNames(cam,avoid)}${inner}</div>${overlay}</div>`;
  }
  // Live relay: numbered pins on the real streets, one light (the baton) flies from the shop that passed to the next.
  // The dashed cue runs from "you are here" to the shop being asked now; a shop that said no shows an × in its pin.
  function relayStage(list,idx,hop){
    const here=spot('HERE'),pts=list.map(x=>spot(x.sid)||here),cur=pts[idx]||here,from=pts[hop.from]||cur;
    const cam=frame([...pts,here],cur,'live');
    const pin=(x,i)=>`<span class="pin is-${x.s}${i===idx?' is-now':''}" ${at(pts[i])}>${i===idx?
      '<svg class="pin-ring" viewBox="0 0 64 64"><circle class="ring-bg" cx="32" cy="32" r="27"/><circle class="ring-fg" id="ring" cx="32" cy="32" r="27" pathLength="100"/></svg>':''}<b>${x.s==='no'?XMARK:x.s==='silent'?CLOCK:i+1}</b></span>`;   // no = ×, no answer = clock
    return stage(cam,`<svg class="chain" viewBox="0 0 ${NIGHT.w} ${NIGHT.h}"><polyline points="${here.join(',')} ${cur.join(',')}"/></svg>
      ${meTag(cam,here)}
      <span class="mbaton${hop.from!==hop.at?' hop-'+hop.leg%2:''}" style="--fu:${from[0]};--fv:${from[1]};--tu:${cur[0]};--tv:${cur[1]}"><i></i></span>${list.map(pin).join('')}`,
      '',[...pts,here,[here[0]+60,here[1]]]);
  }
  // Caught: the walk from here to the shop, drawn on the same night city; a dot keeps walking the route.
  function routeStage(sid){
    const here=spot('HERE'),there=spot(sid);if(!there)return '';
    const line=(map?.dest?.[sid]?.line||[[0,0],SPOTS[sid.slice(-2)]]).map(onImage);
    const cam=frame(line,there,'caught'),d='M'+line.map(p=>p.join(' ')).join('L');
    return stage(cam,`<svg class="walk" viewBox="0 0 ${NIGHT.w} ${NIGHT.h}"><path class="walk-glow" d="${d}"/><path class="walk-line" pathLength="100" d="${d}"/>
      <circle class="walker" r="5"><animateMotion dur="${Math.max(2.4,line.length*.5).toFixed(1)}s" repeatCount="indefinite" path="${d}"/></circle></svg>
      ${meTag(cam,here,'A')}<span class="pin is-goal" ${at(there)}><b>B</b></span>`,
      btn('enlarge','<span aria-hidden="true">⤢</span>','stage-zoom','',`aria-label="${tr('zoom')}"`),
      [here,[here[0]+60,here[1]],there,...line.flatMap((p,i)=>{if(!i)return [p];const q=line[i-1],n=Math.max(1,Math.ceil(Math.hypot(p[0]-q[0],p[1]-q[1])/10));return Array.from({length:n},(_,k)=>[q[0]+(k+1)/n*(p[0]-q[0]),q[1]+(k+1)/n*(p[1]-q[1])])})]);   // names never sit under the walk
  }
  const btn=(act,txt,cls='',value='',more='')=>`<button type="button" class="${cls}" data-act="${act}" data-value="${esc(value)}" ${more}>${txt}</button>`;
  const arrow=`<svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true"><path d="M3 12h17m-7-7 7 7-7 7" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  const pad=n=>String(n).padStart(2,'0');
  const when=s=>s?((parseInt(s,10)>=24?tr('nextDay')+' ':'')+pad(parseInt(s,10)%24)+s.slice(2)):'';
  const now=()=>clockBase+Math.max(0,performance.now()-baseTime)/1000;
  // The server sends whole seconds (it truncates), so one reading can be up to a second early. Re-basing on every reply
  // shook the countdown (a number showed for 0.2 s on the phone film). Keep the running clock; move it forward when a
  // reply proves it behind, and back only for a real jump (over 2.5 s, e.g. a sleeping phone or a changed clock).
  // The reply's age is taken as at most 250 ms: a slow request leg must leave the clock behind (the forward rule
  // catches up), never ahead, or the count would reach 0 before the server moves on.
  function setClock(s,rtt=0){const at=performance.now()-Math.min(rtt/2,250),ours=clockBase+Math.max(0,at-baseTime)/1000;
    if(!(s.now<ours&&ours-s.now<=2.5)){clockBase=s.now;baseTime=at}}
  function notice(msg,permanent=false){
    clearTimeout(noticeTimer);el('notice').hidden=!msg;text('notice',msg);
    if(msg&&!permanent)noticeTimer=setTimeout(()=>{el('notice').hidden=true},4200);
  }
  const connectionLabel=()=>pick(!online?(['REQUESTED','SWITCHING'].includes(state.status)?W.offlineWait:state.status==='HELD'?W.offlineHeld:W.offline):state.mirror?W.mirror:W.demo);
  function connect(ok){
    if(ok===online)return;
    online=ok;document.body.classList.toggle('unplugged',!online);
    text('real',connectionLabel());notice('');
    // the header label scrolls away: the line under the countdown / entry code says it where the eye already is, over no button
    document.querySelectorAll('[data-net]').forEach(n=>{n.textContent=online?n.dataset.on:(n.dataset.off||connectionLabel())});
    document.querySelectorAll('[data-act=ask],[data-act=cancel],[data-act=agree]').forEach(b=>b.disabled=!online);
  }
  const statusMessages={CLAIMED:'claimed',LAPSED:'expiredSlip',VOID:'void',STOPPED:'stop',WITHDRAWN:'withdrawn',
    CANCELLED:'cancelled',DECLINED:'declined',TIMED_OUT:'timed',EXPIRED:'expired',
    CHECKED_IN:'arrived',SETTLED:'paid',REFUNDED:'refund',LEFT:'left',REVIEW:'review',SKIPPED:'skipped',EXHAUSTED:'exhaustedTip'};   // after every shop said no or stayed silent: not 'the backup changed'
  const TILES=[['cafe','tCafe','hCafe'],['grill','tGrill','hGrill'],['bar','tBar','hBar'],['move','tMove','hMove']];
  const tileKind=k=>k==='bar'&&kind==='zero'?'zero':k;

  // ---- Pieces
  const receiptChip=()=>`<p class="chip-receipt"><span class="dot" aria-hidden="true"></span>${tr('slip')} · ${tr('person'+person)} · ${esc(state.clock||hm(state.issued))}</p>`;
  const PARTY=[1,2,3,4];
  // iOS segmented control: one white thumb slides over the labels and carries a dark copy of them, counter-moved so it
  // stays still: the label turns dark exactly where the thumb covers it, never ahead of it. patch() only rewrites --at.
  const segmented=(act,label,opts,cur)=>`<div class="seg" role="group" aria-label="${label}" style="--n:${opts.length};--at:${Math.max(0,opts.findIndex(o=>o[0]===cur))}"><span class="seg-thumb" aria-hidden="true"><span class="seg-clip"><span class="seg-ink">${opts.map(([,t])=>`<span><span>${t}</span></span>`).join('')}</span></span></span>${
    opts.map(([v,t,aria])=>btn(act,t,'seg-btn',v,`aria-pressed="${v===cur}"${aria?` aria-label="${aria}"`:''}`)).join('')}</div>`;
  // The control shows the short form ("2명", "2" in English) so four fit on a 320 px phone; each keeps its full name for screen readers.
  const partySwitch=()=>segmented('party',tr('party'),PARTY.map(n=>[n,trn('partyN',n),tr('person'+n)]),person);
  const railChip=()=>btn('rail',`<span>${rail==='NONE'?tr('lastAlert'):station(rail)}</span><em>${rail==='NONE'?tr('unchecked'):when(state.rail)}</em>`,'chip-rail');
  function tiles(source,first=false){
    const items=source?.items||[];
    return `<nav class="tiles" aria-label="${tr('pick')}">${TILES.map(([k,t,h],i)=>{
      const count=k==='move'?1:items.filter(x=>x.kind===k||(k==='bar'&&x.kind==='zero')).length;
      const off=source&&k!=='move'&&!count;
      // Sub-labels break only between items, never inside one ("아무 / 주소"), and balance across two lines.
      const sub=tr(h).split(/\s*[·・]\s*/).map(x=>`<span>${x}</span>`).join(' · ');
      return btn('choose',`<span class="art">${asset(k)}</span><span class="label"><b>${tr(t)}</b><small>${sub}</small></span>`,
        'tile tile-'+k+(off?' is-off':''),k,`style="--i:${i}"${off?' aria-disabled="true"':''}`);
    }).join('')}</nav>`;
  }
  // 방금 난 빈자리: the server marks a table freed by a cancellation or a no-show and puts it first in its kind.
  const freedItem=()=>state.status==='READY'?(state.items||[]).filter(x=>x.freed).sort((a,b)=>b.freed-a.freed)[0]:null;
  function freedBanner(){
    const f=freedItem();if(!f)return '';
    return btn('freed',`<span class="freed-dot" aria-hidden="true"></span><span class="freed-text"><b>${tr('freedTitle')}</b>
      <small>${shop(f.sid)} · ${trn('walkMin',f.walk)} · ${trn('tableFor',f.table)}</small></span><span class="freed-go" aria-hidden="true">→</span>`,'freed',f.sid);
  }
  // 예약 없이 들르기: places the app cannot book but can lead to (search words stay on the server).
  const MORE=[['olive','cOlive'],['daiso','cDaiso'],['store','cStore'],['pharmacy','cPharmacy'],['bottle','cBottle'],
    ['dutyfree','cDutyfree'],['food','cFood'],['search','cSearch']];
  const ICON={
    olive:'<path d="M7 9h10l-1 11H8z"/><path d="M9.5 9V7a2.5 2.5 0 0 1 5 0v2"/>',
    daiso:'<path d="M4 8h16l-1.5 11h-13z"/><path d="M8 8l2-4M16 8l-2-4"/>',
    store:'<path d="M4 10h16v10H4z"/><path d="M3 10l2-5h14l2 5"/><path d="M10 20v-5h4v5"/>',
    pharmacy:'<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M12 8v8M8 12h8"/>',
    bottle:'<path d="M10 3h4v4l2 3v10H8V10l2-3z"/><path d="M8 14h8"/>',
    dutyfree:'<path d="M4 8h16v12H4z"/><path d="M9 8V5h6v3"/><path d="M4 13h16"/>',
    food:'<path d="M7 3v8M5 3v5a2 2 0 0 0 4 0V3M7 11v10"/><path d="M17 3c-2 1-3 4-3 7h3v11"/>',
    search:'<circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/>'};
  const ico=k=>`<span class="more-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round">${ICON[k]}</svg></span>`;
  const moreChips=()=>`<div class="more-chips">${MORE.map(([k,w])=>btn('more',`${ico(k)}<b>${tr(w)}</b>`,'more-chip',k)).join('')}</div>`;
  function home(){
    return `<section class="home">
      <div class="hero">${receiptChip()}<h1 class="hero-title">${raw('tonight')}</h1><p class="hero-sub">${tr('tonightSub')}</p></div>
      <div class="horizon" aria-hidden="true"></div>
      <div class="dock${opening?' first-open':' settled'}" id="menu">
        ${state.resume?'<a class="resume" href="/resume-visit">'+tr('resumeVisit')+' ↗</a>':''}
        <div class="dock-head">${partySwitch()}${railChip()}</div>
        ${freedBanner()}
        ${tiles(null)}
        <section class="more" aria-labelledby="more-title"><h2 id="more-title" class="more-title">${tr('moreTitle')}</h2>
          <p class="more-sub">${tr('moreSub')}</p>${moreChips()}</section>
        <p class="fineprint">${tr('warning')}</p></div></section>`;
  }
  // The relay draws from the live menu (a fresh round after a failed one uses state.menu).
  const menuSource=()=>state.status==='READY'?state:state.menu||{items:[]};
  // A sub-type is a preference, never a filter: it picks who is asked first; the relay behind it stays the same kind
  // (the server keeps two backups for every sub-type and party size). Only alcohol-free is its own kind.
  function lineup(){
    const src=menuSource(),items=src.items||[];
    const want=x=>x.kind===kind;
    const exact=style!=='any'&&kind!=='zero'?items.find(x=>want(x)&&x.style===style):null;
    const first=exact||items.find(want);
    if(!first)return {src,items,first:null,chain:[],similar:false};
    const chain=(first.chain||[]).filter(h=>{const it=items.find(i=>i.sid===h.sid);return it&&want(it)});
    return {src,items,first,chain,similar:style!=='any'&&kind!=='zero'&&!exact};
  }
  const STYLES={cafe:['dessert','coffee'],grill:['pork','beef','chicken'],bar:['pub','cocktail','club']};
  const cap=s=>s[0].toUpperCase()+s.slice(1);
  const styleChip=(act,v,pressed)=>btn(act,`<b>${tr('st'+cap(v))}</b><small>${tr('st'+cap(v)+'Sub')}</small>`,'chip chip-n',v,`aria-pressed="${pressed}"`);
  function subChips(){
    const drinks=kind==='bar'||kind==='zero',list=STYLES[drinks?'bar':kind];
    if(!list)return '';
    const label=tr(drinks?'tBar':kind==='grill'?'tGrill':'tCafe');
    const chips=[styleChip('style','any',kind!=='zero'&&style==='any'),...list.map(v=>styleChip('style',v,kind!=='zero'&&style===v)),
      ...(drinks?[styleChip('drink','zero',kind==='zero')]:[])];
    return `<div class="chips style-chips" role="group" aria-label="${label}" style="--n:${chips.length}">${chips.join('')}</div>`;
  }
  function relaySheet(){
    const {src,items,first,chain,similar}=lineup();
    const stale=checking&&online;
    const stops=first?[first,...chain.map(h=>items.find(i=>i.sid===h.sid))]:[];
    // One price per kind is a relay rule (the price never rises): said once, not repeated like placeholder data.
    const one=stops.length>1&&stops.every(s=>s?.price===stops[0].price);
    const reasons=Object.values(src.blocked||{}).flat();
    const why=({HELD_BY_STALENESS:'stale',CONGESTED_ZONE:'crowd',QUIET_STOP:'stop',OUTSIDE_HOURS:'closed'})[src.reason]||(reasons.includes('NO_DESK')?'noDesk':'busy');
    const label=TILES.find(t=>t[0]===(kind==='zero'?'bar':kind));
    // Nothing can take the request: only what can still change the answer stays (party size when shops were full).
    const none=!first&&!(stale&&online),partyHelps=none&&online&&why==='busy';
    return `<section class="relay${none?' is-none':''}" aria-labelledby="relay-title"><div class="relay-card" id="relay-card"><span class="grip" aria-hidden="true"></span>
      <header class="relay-head"><span class="art small">${asset(kind)}</span><h2 id="relay-title">${tr(label?label[1]:'tCafe')}</h2><span class="party-tag">${tr('person'+person)}</span>
        ${btn('back','<span aria-hidden="true">×</span>','icon-btn','',`aria-label="${tr('back')}"`)}</header>
      ${none?(partyHelps?`<div class="opts"><div class="opt-row">${partySwitch()}</div></div>`:''):`<div class="opts">${subChips()}
        ${similar&&first?`<p class="similar" role="status">${tr('similarNear')}</p>`:''}
        ${kind==='bar'&&style==='club'?`<p class="fineprint id-check">${tr('idClub')}</p>`:''}
        <div class="pace-row"><span class="opt-label">${tr('paceShort')}</span>${segmented('pace',tr('paceLabel'),[['fast',tr('paceFastShort')],['slow',tr('paceSlowShort')]],pace)}</div></div>`}
      ${stale&&!first?`<div class="empty" role="status"><span class="spinner"></span><p>${tr('fetching')}</p></div>`:
        // A changed option keeps the old lineup on screen, dimmed, until the server answers: no spinner flash, no jump.
        // The lineup is a read-only order (who is asked first), not a list to pick from.
        first?`<ol class="lineup${stale?' is-stale':''}" aria-busy="${stale}" data-key="${esc(stops.map(s=>s.sid).join())}">${stops.map((s,i)=>`<li style="--i:${i}"><span class="n">${i+1}</span>
          <span class="who"><b>${shop(s.sid)}</b>${lang!=='ko'?`<i lang="ko">${koName(s.sid)}</i>`:''}<small class="menu">${shop(s.sid,1)}</small><small>${tr('walk')} ${s.walk}${tr('min')}${one?'':` · ₩${money(s.price)}`}${s.freed?`<span class="tag tag-freed">${tr('freedTag')}</span>`:''}</small></span></li>`).join('')}</ol>
          <p class="lead">${one?`<b class="price-one">${trn('priceEach',money(stops[0].price))}</b>`:''}${stops.length>1?trn('relayLine',stops.length):tr('relayOne')}</p>
          ${btn('ask',`<span>${tr('relayGo')}</span>${arrow}`,'go',first.sid,(!online||spin||stale?'disabled ':'')+`aria-label="${tr('relayGo')} · ${stops.map(s=>shop(s.sid)).join(' → ')}"`)}`:
        // No shop can take the request now: the same kind of place on the map, never a dead end.
        `<div class="empty none" role="status"><span class="empty-ic" aria-hidden="true">${ico('search')}</span><h3>${tr(online?why:'offline')}</h3>
          ${online?`<p>${tr(partyHelps?'partyOrMap':'mapInsteadSub')}</p>`+btn('more',`<span>${tr('mapInstead')}</span>${arrow}`,'go',
          {grill:'grill',bar:'pub'}[kind]||'cafe'):''}${btn('retry',tr('retry'),'ghost')}</div>`}
      ${none?'':`<p class="fineprint" data-net data-on="${tr('seatNote')}" data-off="${tr('offlineReady')}">${online?tr('seatNote'):tr('offlineReady')}</p>`}</div></section>`;
  }
  function nodes(){
    const order=[state.primary,...(state.chain||[])].filter(Boolean);
    const tried=state.tried||[];
    return order.map((sid,i)=>{
      const t=tried.find(x=>x.sid===sid);
      const s=!t?(i<=(state.cursor||0)&&tried.length>i?'skipped':'next'):
        t.status==='REQUESTED'?'current':t.status==='HELD'||['CHECKED_IN','SETTLED','LEFT','REFUNDED','REVIEW'].includes(t.status)?'yes':
        t.status==='DECLINED'?'no':t.status==='TIMED_OUT'?'silent':'no';
      return {sid,s};
    });
  }
  function track(list,hop){
    const label={current:'askingNow',no:'declinedShort',silent:'silentShort',next:'waitingShort',yes:'acceptedShort',skipped:'waitingShort'};
    // The baton is one light that travels from the shop that said no (or stayed silent) to the next one.
    // Its class flips between hop-0 and hop-1 per leg, so a patched node restarts the flight every hop.
    return `<ol class="track" style="--n:${list.length};--from:${hop.from};--at:${hop.at}">${list.map((x,i)=>`<li class="node is-${x.s}" style="--i:${i}">
      <span class="pip" aria-hidden="true"></span><b>${shop(x.sid)}</b><small>${tr(label[x.s])}</small></li>`).join('')}
      </ol>`;
  }
  function hopState(list){
    const at=Math.max(0,list.findIndex(x=>x.s==='current'));
    if(!hopMemo)hopMemo={at,from:at,leg:state.leg,sid:state.sid,was:'',walk:state.walk,wasWalk:0};   // reset whenever the live scene is left
    if(state.status==='REQUESTED'&&hopMemo.leg!==state.leg)
      hopMemo={...hopMemo,from:hopMemo.at,at,leg:state.leg,was:hopMemo.sid,sid:state.sid,wasWalk:hopMemo.walk,walk:state.walk,t:performance.now(),
        hold:list.find(x=>x.sid===hopMemo.sid)?.s==='silent'||calm()?0:HOLD_REFUSED};
    return hopMemo;
  }
  // One hop, one clock (--land, 420 ms): at 0 the shop that passed turns coral with an × and keeps the headline;
  // the light flies to the next pin; on landing the headline, step, walk time, pin ring and countdown change together.
  // The hop-0/hop-1 class flips per leg so the same patched nodes replay their landing on every hop.
  function live(){
    const list=nodes(),switching=state.status==='SWITCHING';
    const hop=hopState(list),idx=switching?hop.at:Math.max(0,list.findIndex(x=>x.s==='current'));
    const hopping=!!hop.was&&hop.was!==state.sid,gone=hopping?list.find(x=>x.sid===hop.was):null;
    // A refusal is coral and struck through; silence is amber and only dimmed, so the two never look the same.
    const quiet=gone?.s==='silent';
    const was=hopping?`<div class="was" aria-hidden="true"><p class="eyebrow ${quiet?'amber':'coral'}">${trn('nth',hop.from+1)} · ${tr(quiet?'silentShort':'declinedShort')}</p>
      <p class="shop-title${quiet?' is-silent':''}">${quiet?shop(hop.was):`<s>${shop(hop.was)}</s>`}</p><p class="sub">${tr('person'+person)} · ${tr('walk')} ${hop.wasWalk}${tr('min')}</p></div>`:'';
    return `<section class="live${switching?' is-switching':''}${hopping?' hop-'+hop.leg%2:''}" style="--at:${idx};--hold:${hopping?hop.hold||0:0}ms">
      <div class="live-head"><div class="now"><p class="eyebrow${switching?(list[idx]?.s==='silent'?' amber':' coral'):''}"><span class="beat" aria-hidden="true"></span>${switching?trn('nth',idx+1)+' · '+tr(list[idx]?.s==='silent'?'silentShort':'declinedShort'):trn('nth',idx+1)+' · '+tr('askingNow')}</p>
      <h1 class="shop-title">${shop(state.sid)}</h1>${lang!=='ko'?`<p class="ko" lang="ko">${koName(state.sid)}</p>`:''}
      <p class="sub">${tr('person'+person)} · ${tr('walk')} ${state.walk}${tr('min')}</p></div>${was}</div>
      ${relayStage(list,idx,hop)}
      ${list.length>1?track(list,{...hop,at:idx}):''}
      <div class="wait"><p class="wait-for">${switching?tr('nextUp'):trn('waitFor',shop(state.sid))}</p><p class="wait-count" role="timer" aria-label="${tr('timeLeft')}"><b id="remaining">–</b><small>${tr('sec')}</small></p>
        <p class="hint" data-net data-on="${tr('keepLooking')}">${online?tr('keepLooking'):connectionLabel()}</p></div>
      ${state.mirror?'':`<div class="live-actions">${btn('pivot',`${ico('search')}<span>${tr('pivotLive')}</span>`,'pivot')}${
        btn('cancel',`<span class="stop-ic" aria-hidden="true"></span><span>${tr('stopLooking')}</span>`,'stop-quiet')}</div>`}</section>`;
  }
  function caught(elapsed){
    const here=state.status==='CHECKED_IN';
    return `<section class="caught${elapsed?' is-ended':''}"${elapsed?' data-window-ended':''}>
      ${elapsed?'':'<div class="bloom" aria-hidden="true"></div>'}
      ${elapsed?`<h2 class="eyebrow amber">${tr('windowEnded')}</h2>`:`<p class="eyebrow amber">${here?tr('arrived'):tr('caught')}</p>`}
      <h1 class="shop-title">${shop(state.sid)}</h1>${lang!=='ko'?`<p class="ko" lang="ko">${koName(state.sid)}</p>`:''}
      <p class="sub">${tr('person'+person)} · ${tr('walk')} ${state.walk}${tr('min')} · ${shop(state.sid,1)}</p>
      ${elapsed?`<p class="warning">${tr('verifyEntry')}</p>`:`<div class="pass">
        <div class="pass-code"><small>${tr('enter')}</small>${state.mirror?`<b class="on-phone">${tr('onPhone')}</b>`:`<b id="entry" aria-label="${esc(state.code||'')}">${String(state.code||'').split('').map((c,i)=>`<span style="--d:${i}">${esc(c)}</span>`).join('')}</b>`}</div>
        <div class="pass-time"><small>${tr('enterIn')}</small><b id="remaining" role="timer" aria-label="${tr('timeLeft')}"></b></div></div>
        <p class="show-code" data-net data-on="${tr(state.mirror?'viewOnly':'present')}">${online?tr(state.mirror?'viewOnly':'present'):connectionLabel()}</p>`}
      ${elapsed?'':routeStage(state.sid)+`<div class="map-card joined" id="map">${drawMap()}</div>`}
      ${!elapsed&&!state.mirror?`<div class="pass-actions">${btn('save',tr('save')+' ↓','ghost')}</div><div class="release-row">${btn('cancel',tr('end'),'release-link')}</div>`:''}
      ${elapsed?travelButtons():''}</section>`;
  }
  const visited=()=>['CHECKED_IN','SETTLED','REFUNDED','LEFT','REVIEW'].includes(state.status)?state.sid:null;
  function travelButtons(){
    const selected=visited()&&rail!=='NONE'&&W.stations[rail];
    return (selected?btn('return-train',`<span>${tr('myTrain')} · ${station(rail)}</span>${arrow}`,'go soft',rail):'')+
      btn('travel',`<span>${tr(visited()?'fromShop':'tMove')}</span>${arrow}`,'go'+(selected?' ghosted':''));
  }
  function inside(){
    return `<section class="inside"><p class="eyebrow mint">${tr('arrived')}</p>
      <h1 class="shop-title">${shop(state.sid)}</h1><p class="sub big">${tr('enjoy')}</p>
      ${state.amount!=null?`<p class="sum">${tr('sum')} <b>₩${money(state.amount)}</b></p>`:''}
      ${rail!=='NONE'&&state.rail?`<div class="rail-card"><small>${tr('last')} · ${station(rail)}</small><b>${when(state.rail)}</b></div>`:''}
      ${state.status==='CHECKED_IN'?`<div class="map-card" id="map">${drawMap()}</div>`:''}
      ${travelButtons()}<p class="fineprint">${tr('warning')}</p></section>`;
  }
  function retry(){
    // Only shops that actually said no or stayed silent are listed; a stop by the guest blames no shop.
    const tried=(state.tried||[]).filter(t=>['DECLINED','TIMED_OUT'].includes(t.status));
    const n=tried.length||1;
    const head=state.status==='EXHAUSTED'?(n>1?trn('allBusy',n):tr('oneBusy')):tr(statusMessages[state.status]||'review');
    return `<section class="retry">
      ${tried.length?`<ul class="tried">${tried.map(t=>`<li class="is-${t.status==='DECLINED'?'no':t.status==='TIMED_OUT'?'silent':'no'}"><b>${shop(t.sid)}</b><small>${tr(t.status==='TIMED_OUT'?'silentShort':'declinedShort')}</small></li>`).join('')}</ul>`:''}
      <h1 class="title">${head}</h1>
      ${state.again?`<p class="sub big">${tr('tryOther')}</p><div class="dock flat">${tiles(state.menu,false)}</div>`:
        `<div class="stack">${travelButtons()}</div>`}
      <p class="fineprint">${tr('warning')}</p></section>`;
  }
  function message(){
    return `<section class="message"><div class="art">${asset('move')}</div><h1 class="title">${tr(statusMessages[state.status]||'review')}</h1>
      ${state.amount!=null?`<p class="sum">${tr('sum')} <b>₩${money(state.amount)}</b></p>`:''}
      <div class="stack">${['CLAIMED','VOID','LAPSED'].includes(state.status)?'':travelButtons()}</div><p class="fineprint">${tr('warning')}</p></section>`;
  }
  function drawMap(big=false){
    if(!map)return failedRetry?btn('map-retry',tr('retry'),'ghost'):'<div class="map-loader">A ┈┈┈ B</div>';
    const moving=view==='route',from=visited();
    return Atlas.paint(map,moving?transport:from?'subway':state.sid,lang,tr,moving?destination:null,big,state.day||'DAY',from);
  }
  const back=(label,subtitle='')=>`<div class="return">${btn('back','<span aria-hidden="true">←</span>','icon-btn','',`aria-label="${tr('back')}"`)}<b>${label}</b><span>${subtitle}</span></div>`;
  // ---- 12-16 any destination: a typed address or place, or one of the nine stations, then transit / taxi / walk.
  const startKey=()=>visited()||'ORIGIN';
  const walkMins=m=>Math.max(1,Math.round(m/75));
  const handoff=links=>window.Atlas.apps(links,tr);   // Kakao, Naver and Google, the same row as under the map
  // A row opens the route in this app (one clear action); the map-app buttons below are a labelled extra.
  const placeRow=(p,i,act)=>btn(act,`<span class="place-name">${esc(p.name)}</span>
    <span class="place-meta">${[p.kind?esc(p.kind):'',trn('walkMin',walkMins(p.m)),money(p.m)+'m'].filter(Boolean).join(' · ')}</span><span class="place-go" aria-hidden="true">${tr('guideHere')} ›</span>`,'place',String(i));
  const loadingRow=cls=>`<div class="${cls}" aria-busy="true"><span class="spinner"></span>${tr('searching')}</div>`;
  const placesCache={},placesAll=new Set();
  function placeList(chip){
    const label=tr((MORE.find(m=>m[0]===chip)||[])[1]||{cafe:'tCafe',grill:'tGrill',pub:'tBar'}[chip]||'cSearch'),got=placesCache[chip]?.data;
    const body=!placesCache[chip]?loadingRow('place-loading'):
      // Nearest first: places within 1 km (at least three); farther ones wait behind one tap.
      got?.places?.length?(()=>{const all=got.places,near=all.filter(p=>p.m<=1000),shown=placesAll.has(chip)?all:near.length>=3?near:all.slice(0,3);
        return shown.map(p=>placeRow(p,all.indexOf(p),'place')).join('')+(shown.length<all.length?btn('places-more',trn('farther',all.length-shown.length),'steps-more',chip):'')})():`<p class="place-empty">${tr('noPlaces')}</p>`;
    return `<div class="place-list" data-key="places-${esc(chip)}"><h2>${label}</h2><p class="place-sub">${tr('moreSub')}</p>
      ${body}${placesCache[chip]&&got?.links?`<p class="handoff-cap">${tr('alsoApps')}</p>${handoff(got.links)}`:''}</div>`;
  }
  async function openPlaces(chip){
    moreChip=chip;
    const fresh=placesCache[chip]&&performance.now()-placesCache[chip].at<60000&&placesCache[chip].data;
    if(!fresh)delete placesCache[chip];
    const pivoting=['REQUESTED','SWITCHING'].includes(state.status);
    sheet((pivoting?btn('cancel',tr('pivotStop'),'ghost danger wide'):'')+placeList(chip),tr('moreTitle'));
    if(fresh)return;
    let data=null;
    try{data=await request(path+'/places',{chip,start:startKey()})}catch{}
    placesCache[chip]={at:performance.now(),data};
    const box=el('sheet').querySelector(`[data-key="places-${CSS.escape(chip)}"]`);
    if(box)box.outerHTML=placeList(chip);
  }
  function searchSheet(){
    return `<div class="place-list" data-key="places-search"><h2>${tr('cSearch')}</h2>
      <form class="dest-form" data-form="dest" role="search"><input class="dest-input" type="search" name="q" maxlength="40" enterkeyhint="search"
        autocomplete="off" placeholder="${tr('destHint')}" aria-label="${tr('destHint')}"><button class="dest-go" type="submit">${tr('destGo')}</button></form></div>`;
  }
  function destResults(){
    if(destFound==null)return '';
    if(destFound==='loading')return loadingRow('place-loading');
    const list=destFound?.places||[];
    return list.length?list.map((p,i)=>placeRow(p,i,'dest-pick')).join(''):`<p class="place-empty">${tr('destNone')}</p>${handoff(destFound?.links)}`;
  }
  async function findDestination(q){
    destQuery=q;destFound='loading';display();
    let data=null;
    try{data=await request(path+'/places',{q,start:startKey()})}catch{}
    if(destQuery!==q)return;
    destFound=data||{places:[],links:null};
    if(view!=='travel'){view='travel';remember();display(true)}else display();
  }
  function transportMenu(){
    const STATIONS=Object.keys(W.stations);
    return `<section class="panel dest">${back(tr('tMove'),tr('start'))}<h1 class="title">${tr('destTitle')}</h1>
      <form class="dest-form" data-form="dest" role="search"><input class="dest-input" type="search" name="q" maxlength="40" enterkeyhint="search"
        autocomplete="off" placeholder="${tr('destHint')}" aria-label="${tr('destHint')}" value="${esc(destQuery)}"><button class="dest-go" type="submit">${tr('destGo')}</button></form>
      <div class="dest-results" aria-live="polite">${destResults()}</div>
      <h2 class="dest-quick">${tr('quickStations')}</h2>
      <div class="station-grid">${STATIONS.map(k=>btn('station-trip',`<span class="rail-num${k==='KONKUK_L7'?' line7':''}">${k==='KONKUK_L7'?7:2}</span><span>${station(k)}</span>`,'station-chip',k)).join('')}</div>
      <p class="fineprint">${tr('warning')}</p></section>`;
  }
  // Trip answers: one request per destination and start, kept 30 s on the page (the server keeps live ones 10 min).
  const tripCache={};let tripBusy=false;
  const tripKey=()=>tripTarget?JSON.stringify([tripTarget.station||'',tripTarget.lat||0,tripTarget.lon||0,startKey()]):'';
  async function loadTrip(force=false){
    if(!tripTarget||tripBusy||!online)return;
    const key=tripKey(),had=tripCache[key];
    if(had&&!force&&performance.now()-had.at<30000)return;
    tripBusy=true;
    const body=tripTarget.station?{station:tripTarget.station,start:startKey()}:
      {lat:tripTarget.lat,lon:tripTarget.lon,name:String(tripTarget.name||'').slice(0,40),start:startKey()};
    try{tripCache[key]={at:performance.now(),data:await request(path+'/trip',body)}}catch{tripCache[key]={at:performance.now(),data:null}}
    finally{
      if(key===tripKey()&&openWalkSteps.size){
        const before=had?.data?.transit,after=tripCache[key]?.data?.transit;
        for(const k of openWalkSteps){
          const i=Number(k.split('.')[0]);
          if(JSON.stringify(before?.[i])!==JSON.stringify(after?.[i]))openWalkSteps.delete(k);
        }
      }
      tripBusy=false;if(document.body.dataset.scene==='trip')display()
    }
  }
  // The Seongsu render covers about 780 m by 930 m around the first shop. A destination inside it gets the walk drawn
  // on the same night city as the shops; one outside gets the text route and the map-app buttons only.
  const KX=88275,KY=110574,O=[37.542749,127.05424];
  const toImage=([la,lo])=>onImage([(lo-O[1])*KX,(O[0]-la)*KY]);
  const inRender=p=>p[0]>12&&p[0]<NIGHT.w-12&&p[1]>12&&p[1]<NIGHT.h-12;
  function placeStage(to,walkLine){
    const v=visited(),here=v?spot(v):spot('HERE'),there=toImage([to.lat,to.lon]);
    const line=(walkLine?.length>1?walkLine.map(toImage):[here,there]);
    if(!here||![...line,there].every(inRender))return '';
    prefetchCity();
    const cam=frame([...line,there],there),d='M'+line.map(p=>p.map(n=>n.toFixed(1)).join(' ')).join('L');
    return stage(cam,`<svg class="walk" viewBox="0 0 ${NIGHT.w} ${NIGHT.h}"><path class="walk-glow" d="${d}"/><path class="walk-line" pathLength="100" d="${d}"/></svg>
      ${meTag(cam,here)}<span class="pin is-goal" ${at(there)}><b>B</b></span>`,'',[here,there,...line]);
  }
  // ---- Route overview (12-16): the whole trip on a Seoul night base, tilted like a navigation app's 3D overview.
  // Base = OpenStreetMap water, green, major roads, above-ground subway and district names (static/
  // seoul-base.json, about 87 KB gzip, fetched once when a trip opens; .spearhead/redesign-261216/map/seoul_base.py).
  // Two 2D canvases and our own projection: no WebGL, no CSS 3D. The line draws itself in once per new route.
  const RM={lat0:37.72,lon0:126.74,kx:88245.08,ky:110574,unit:10},rmJobs=new Map();let rmBase=null,rmAsk=null;
  const rmUnits=([la,lo])=>[(lo-RM.lon0)*RM.kx/RM.unit,(RM.lat0-la)*RM.ky/RM.unit];
  function rmDecode(flat){
    const a=new Float32Array(flat.length);let x=0,y=0,x0=1e9,y0=1e9,x1=-1e9,y1=-1e9;
    for(let i=0;i<flat.length;i+=2){x+=flat[i];y+=flat[i+1];a[i]=x;a[i+1]=y;x0=Math.min(x0,x);x1=Math.max(x1,x);y0=Math.min(y0,y);y1=Math.max(y1,y)}
    return {a,b:[x0,y0,x1,y1]};
  }
  function baseMap(){
    if(!rmAsk)rmAsk=fetch('/static/seoul-base.json',{cache:'force-cache'}).then(r=>r.ok?r.json():null).then(d=>{
      if(!d)return null;
      const poly=f=>{const rings=f.map(rmDecode);return {rings,b:rings.reduce((m,r)=>[Math.min(m[0],r.b[0]),Math.min(m[1],r.b[1]),Math.max(m[2],r.b[2]),Math.max(m[3],r.b[3])],[1e9,1e9,-1e9,-1e9])}};
      Object.assign(RM,{lat0:d.lat0,lon0:d.lon0,kx:d.kx,ky:d.ky,unit:d.unit});
      rmBase={water:d.water.map(poly),green:d.green.map(poly),road:d.road.map(c=>c.map(rmDecode)),rail:d.rail.map(rmDecode),labels:d.labels};
      document.querySelectorAll('.route-map[data-painted]').forEach(c=>paintRoute(c,false,true));
      return rmBase;
    }).catch(()=>null);
    return rmAsk;
  }
  function rmLegs(d,mode){
    const A=[d.from.lat,d.from.lon],B=[d.to.lat,d.to.lon],guess={k:'guess',p:[A,B]};
    if(mode==='taxi')return [d.taxi?.line?.length>1?{k:'taxi',p:d.taxi.line,c:'#FFC53D'}:guess];
    if(mode==='walk')return [d.walk?.line?.length>1?{k:'walk',p:d.walk.line}:guess];
    const t=plans(d)[mapItin];
    return t?t.legs.filter(l=>l.path?.length).map(l=>l.mode==='WALK'?{k:'walk',p:l.path}:
      {k:'ride',p:l.path,c:l.color||(l.mode==='BUS'?'#3D7BF5':'#8E8E93'),line:l.line||'',stop:l.from.name||''}):[guess];
  }
  function routeMap(d,mode){
    const legs=rmLegs(d,mode),sig=JSON.stringify([mode,mapItin,tripKey(),legs.map(l=>[l.k,l.p.length,l.p[0],l.p.at(-1)])]);
    let h=0;for(let i=0;i<sig.length;i++)h=(h*31+sig.charCodeAt(i))|0;
    const key='rm'+(h>>>0).toString(36);rmJobs.set(key,{legs,name:String(tripTarget?.name||d.to?.name||'')})   // B carries the place the guest typed, not the road address;baseMap();
    const lines=[...new Set(legs.filter(l=>l.line).map(l=>l.line))].join(' · ')||tr(mode==='taxi'?'taxi':'walk');
    return `<div class="stage route-map" role="img" aria-label="${esc((d.to?.name||'')+' · '+lines)}" data-key="${key}">
      <canvas class="rm-base" aria-hidden="true"></canvas><canvas class="rm-line" aria-hidden="true"></canvas><div class="rm-pins" aria-hidden="true"></div>
      <span class="rm-compass" aria-hidden="true"><b>N</b></span><span class="rm-credit" aria-hidden="true">© OpenStreetMap</span></div>`;
  }
  function rmCamera(legs,W,H){
    const pts=legs.flatMap(l=>l.u),s=pts[0],e=pts[pts.length-1];
    const al=Math.PI/2-Math.atan2(-(e[1]-s[1]),(e[0]-s[0])||1e-6),ca=Math.cos(al),sa=Math.sin(al);
    const rot=([x,y])=>[x*ca+y*sa,x*sa-y*ca];   // start->destination points up; the same formula undoes itself
    const r=pts.map(rot);let u0=1e9,u1=-1e9,w0=1e9,w1=-1e9;
    for(const [u,w] of r){u0=Math.min(u0,u);u1=Math.max(u1,u);w0=Math.min(w0,w);w1=Math.max(w1,w)}
    const span=Math.max(u1-u0,w1-w0,50),uc=(u0+u1)/2,wc=(w0+w1)/2,cp=Math.cos(.72),sp=Math.sin(.72),D=span*1.6;
    const pre=([u,w])=>{const dw=w-wc,z=Math.max(D*.2,D+dw*sp);return [(u-uc)/z,-dw*cp/z,D/z]};
    const box=[...r,[uc-25,wc-25],[uc+25,wc+25]].map(pre);
    const a=Math.min(...box.map(q=>q[0])),b=Math.max(...box.map(q=>q[0])),c=Math.min(...box.map(q=>q[1])),d=Math.max(...box.map(q=>q[1]));
    const L=38,R=38,T=74,B=46,F=Math.min((W-L-R)/(b-a||1),(H-T-B)/(d-c||1));
    const ox=L+((W-L-R)-F*(b-a))/2-F*a,oy=T+((H-T-B)-F*(d-c))/2-F*c;
    const proj=p=>{const q=pre(rot(p));return [ox+F*q[0],oy+F*q[1],q[2]]};
    const back=(sx,sy)=>{const px=(sx-ox)/F,py=Math.max((sy-oy)/F,-cp/sp*.94),dw=-py*D/(cp+py*sp);return rot([px*(D+dw*sp)+uc,dw+wc])};
    const corners=[[0,0],[W,0],[0,H],[W,H]].map(([x,y])=>back(x,y));
    const view=[Math.min(...corners.map(p=>p[0])),Math.min(...corners.map(p=>p[1])),Math.max(...corners.map(p=>p[0])),Math.max(...corners.map(p=>p[1]))];
    return {proj,view,horizon:oy-F*cp/sp,north:-al*180/Math.PI};
  }
  const rmHit=(a,b)=>a[0]<b[2]&&a[2]>b[0]&&a[1]<b[3]&&a[3]>b[1];
  function rmBaseDraw(g,cam,W,H,avoid){
    g.fillStyle='#0b1222';g.fillRect(0,0,W,H);
    if(rmBase){
      const v=cam.view,seen=b=>b[2]>=v[0]&&b[0]<=v[2]&&b[3]>=v[1]&&b[1]<=v[3];
      const trace=(a,close)=>{for(let i=0;i<a.length;i+=2){const q=cam.proj([a[i],a[i+1]]);i?g.lineTo(q[0],q[1]):g.moveTo(q[0],q[1])}if(close)g.closePath()};
      const fill=(list,col)=>{g.fillStyle=col;for(const f of list)if(seen(f.b)){g.beginPath();f.rings.forEach(r=>trace(r.a,true));g.fill('evenodd')}};
      fill(rmBase.green,'rgba(26,58,44,.55)');
      g.strokeStyle='#1c4478';g.lineWidth=1;fill(rmBase.water,'#10294d');
      for(const f of rmBase.water)if(seen(f.b)){g.beginPath();f.rings.forEach(r=>trace(r.a,true));g.stroke()}
      g.lineCap='round';g.lineJoin='round';
      [[2,'#2a3455',1],[1,'#38446c',1.6],[0,'#4d5b86',2.6]].forEach(([k,col,w])=>{g.strokeStyle=col;
        for(const l of rmBase.road[k])if(seen(l.b)){const z=cam.proj([(l.b[0]+l.b[2])/2,(l.b[1]+l.b[3])/2])[2];
          g.lineWidth=w*Math.min(1.5,Math.max(.55,z));g.beginPath();trace(l.a);g.stroke()}});
      g.setLineDash([3,4]);g.strokeStyle='#3f4966';g.lineWidth=1.2;for(const l of rmBase.rail)if(seen(l.b)){g.beginPath();trace(l.a);g.stroke()}g.setLineDash([]);
      g.font='600 11.5px Pretendard,"Apple SD Gothic Neo","Noto Sans KR",sans-serif';g.textAlign='center';g.textBaseline='middle';g.lineJoin='round';
      const placed=[...avoid];
      for(const [x,y,ko,en] of rmBase.labels){const q=cam.proj([x,y]);if(q[0]<20||q[0]>W-20||q[1]<H*.2||q[1]>H-20)continue;
        const name=lang==='ko'||!en?ko:en,w=g.measureText(name).width/2+4,box=[q[0]-w,q[1]-9,q[0]+w,q[1]+9];
        if(placed.some(r=>rmHit(r,box)))continue;placed.push(box);
        g.globalAlpha=Math.max(.35,Math.min(1,q[2]));g.lineWidth=3;g.strokeStyle='#0b1222';g.strokeText(name,q[0],q[1]);g.fillStyle='#8d97b8';g.fillText(name,q[0],q[1]);g.globalAlpha=1}
    }
    const fog=g.createLinearGradient(0,Math.max(0,cam.horizon),0,Math.max(H*.3,cam.horizon+H*.18));
    fog.addColorStop(0,'#0b1222');fog.addColorStop(1,'rgba(11,18,34,0)');g.fillStyle=fog;g.fillRect(0,0,W,H*.5);
  }
  function rmLineDraw(g,scr,legs,t){
    let total=0;const len=scr.map(p=>{let L=0;for(let i=1;i<p.length;i++)L+=Math.hypot(p[i][0]-p[i-1][0],p[i][1]-p[i-1][1]);total+=L;return L});
    let left=total*t;const parts=[];
    scr.forEach((p,k)=>{if(left<=0&&parts.length)return;const path=[p[0]];
      for(let i=1;i<p.length&&left>0;i++){const dd=Math.hypot(p[i][0]-p[i-1][0],p[i][1]-p[i-1][1]);
        if(dd<=left){path.push(p[i]);left-=dd}else{const f=left/dd;path.push([p[i-1][0]+(p[i][0]-p[i-1][0])*f,p[i-1][1]+(p[i][1]-p[i-1][1])*f,p[i][2]]);left=0}}
      parts.push([legs[k],path,Math.min(1.35,Math.max(.75,p.reduce((s,q)=>s+q[2],0)/p.length))])});
    const run=path=>{g.beginPath();path.forEach(([x,y],i)=>i?g.lineTo(x,y):g.moveTo(x,y))};
    g.lineCap='round';g.lineJoin='round';
    for(const [l,path,s] of parts)if(l.k!=='walk'){g.setLineDash(l.k==='guess'?[2,12*s]:[]);run(path);g.strokeStyle='#0b1222';g.lineWidth=10*s;g.stroke()}
    for(const [l,path,s] of parts)if(l.k!=='walk'){g.setLineDash(l.k==='guess'?[2,12*s]:[]);run(path);g.strokeStyle=l.c||'#FFC53D';g.lineWidth=6*s;
      g.shadowColor=g.strokeStyle;g.shadowBlur=12;g.stroke();g.shadowBlur=0}
    for(const [l,path,s] of parts)if(l.k==='walk'){g.setLineDash([.1,8*s]);run(path);g.strokeStyle='#e4e9f7';g.lineWidth=4.6*s;g.stroke()}
    g.setLineDash([]);
  }
  function paintRoute(card,animate=true,fade=false){
    const job=rmJobs.get(card.dataset.key),W=card.clientWidth,H=card.clientHeight;
    if(!job||!W||!H)return;
    const dpr=Math.min(devicePixelRatio||1,2),[cb,cl]=card.querySelectorAll('canvas');
    for(const c of [cb,cl]){c.width=Math.round(W*dpr);c.height=Math.round(H*dpr)}
    const legs=job.legs.map(l=>({...l,u:l.p.map(rmUnits)})),cam=rmCamera(legs,W,H),scr=legs.map(l=>l.u.map(cam.proj));
    // Layout before drawing: stop nodes, the start label on a free side, then stop chips. Every box, and the line
    // itself, keeps the district names off them.
    const A=scr[0][0],Bp=scr.at(-1).at(-1),box=(p,r)=>[p[0]-r,p[1]-r,p[0]+r,p[1]+r];
    const g=cl.getContext('2d');g.font='700 12px Pretendard,"Apple SD Gothic Neo","Noto Sans KR",sans-serif';
    const rides=legs.map((l,i)=>[l,scr[i]]).filter(([l])=>l.k==='ride');
    const nodes=rides.flatMap(([l,p],i)=>i===rides.length-1?[[p[0],l.c],[p.at(-1),l.c]]:[[p[0],l.c]]);
    const avoid=[box(Bp,22),box(A,12),...nodes.map(([q])=>box(q,10))],hereW=g.measureText(tr('here')).width+18;
    const side=s=>s?[A[0]-8-hereW,A[1]-11,A[0]-8,A[1]+11]:[A[0]+8,A[1]-11,A[0]+8+hereW,A[1]+11];
    const blocked=r=>r[0]<6||r[2]>W-6||nodes.some(([q])=>rmHit(box(q,9),r))||rmHit(box(Bp,20),r);
    const flip=blocked(side(false))&&!blocked(side(true));avoid.push(side(flip));
    const at=(p,extra='')=>`style="--u:${p[0].toFixed(1)};--v:${p[1].toFixed(1)};--k:1${extra}"`;
    let html=`<span class="me${flip?' flip':''}" ${at(A)}><i></i><small>${tr('here')}</small></span>`+
      nodes.map(([q,c])=>`<span class="rm-node" style="left:${q[0].toFixed(1)}px;top:${q[1].toFixed(1)}px;--c:${esc(c)}"></span>`).join('');
    rides.forEach(([l,p])=>{const q=p[0],w=g.measureText(l.stop).width+g.measureText(l.line).width+36;
      const spot=[[q[0]+13,q[1]-12],[q[0]-13-w,q[1]-12],[q[0]-w/2,q[1]-38],[q[0]-w/2,q[1]+13]]
        .map(([x,y])=>[x,y,x+w,y+24]).find(r=>r[0]>6&&r[2]<W-6&&r[1]>44&&r[3]<H-24&&!avoid.some(o=>rmHit(o,r)));
      if(spot){avoid.push(spot);html+=`<span class="rm-chip" style="left:${spot[0].toFixed(1)}px;top:${spot[1].toFixed(1)}px"><span class="rm-badge" style="--c:${esc(l.c)}">${esc(l.line)}</span>${esc(l.stop)}</span>`}});
    // B carries the destination name on the side with room, so the map reads without the list below.
    const gw=Math.min(150,g.measureText(job.name).width+16),gl=Bp[0]+20+gw>W-6;
    const gbox=gl?[Bp[0]-20-gw,Bp[1]-11,Bp[0]-20,Bp[1]+11]:[Bp[0]+20,Bp[1]-11,Bp[0]+20+gw,Bp[1]+11];
    const named=job.name&&gbox[0]>6&&!avoid.slice(1).some(o=>rmHit(o,gbox));if(named)avoid.push(gbox);
    html+=`<span class="pin is-goal" ${at(Bp)}><b>B</b>${named?`<small class="pin-name${gl?' flip':''}">${esc(job.name)}</small>`:''}</span>`;
    for(const p of scr)for(let i=1;i<p.length;i++){const n=Math.ceil(Math.hypot(p[i][0]-p[i-1][0],p[i][1]-p[i-1][1])/14);
      for(let j=0;j<=n;j++)avoid.push(box([p[i-1][0]+(p[i][0]-p[i-1][0])*j/n,p[i-1][1]+(p[i][1]-p[i-1][1])*j/n],7))}
    card.querySelector('.rm-pins').innerHTML=html;
    card.querySelector('.rm-compass b').style.transform=`rotate(${cam.north.toFixed(1)}deg)`;
    const gb=cb.getContext('2d');gb.setTransform(dpr,0,0,dpr,0,0);
    if(fade&&!calm()){cb.style.opacity=0;rmBaseDraw(gb,cam,W,H,avoid);requestAnimationFrame(()=>requestAnimationFrame(()=>{cb.style.opacity=1}))}
    else rmBaseDraw(gb,cam,W,H,avoid);
    g.setTransform(dpr,0,0,dpr,0,0);
    if(!animate||calm())rmLineDraw(g,scr,legs,1);
    else{const t0=performance.now(),step=t=>{const k=Math.min(1,(t-t0)/700);g.clearRect(0,0,W,H);rmLineDraw(g,scr,legs,1-Math.pow(1-k,3));
      if(k<1&&card.isConnected)requestAnimationFrame(step)};requestAnimationFrame(step)}
    card.dataset.painted=card.dataset.key;card.dataset.size=W+'x'+H;
  }
  function paintRoutes(){document.querySelectorAll('.route-map').forEach(c=>{if(c.dataset.painted!==c.dataset.key)paintRoute(c)})}
  let rmResize=0;
  window.addEventListener('resize',()=>{clearTimeout(rmResize);rmResize=setTimeout(()=>document.querySelectorAll('.route-map[data-painted]').forEach(c=>{
    if(c.dataset.size!==c.clientWidth+'x'+c.clientHeight)paintRoute(c,false)}),150)});
  const won=n=>trn('fareWon',money(n));
  const arriveAt=min=>trn('txArrive',NR.hm(now()+min*60));
  // Bus and subway share greens in Seoul (지선 2016, 2호선): a glyph tells them apart, as map apps do.
  const MODE_IC={BUS:'<path fill-rule="evenodd" d="M4 1h8a2 2 0 0 1 2 2v9a1 1 0 0 1-1 1v1.5a.75.75 0 0 1-1.5 0V13h-7v1.5a.75.75 0 0 1-1.5 0V13a1 1 0 0 1-1-1V3a2 2 0 0 1 2-2zM4 3.5V7h8V3.5zM5 9.5a1 1 0 1 0 0 2 1 1 0 0 0 0-2zm6 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2z"/>',SUBWAY:'<path fill-rule="evenodd" d="M5 1h6a3 3 0 0 1 3 3v6a3 3 0 0 1-2.1 2.86L13.4 15h-1.8l-1.2-2H5.6l-1.2 2H2.6l1.5-2.14A3 3 0 0 1 2 10V4a3 3 0 0 1 3-3zM4 4v3h8V4zm1 5.5a1 1 0 1 0 0 2 1 1 0 0 0 0-2zm6 0a1 1 0 1 0 0 2 1 1 0 0 0 0-2z"/>'};
  const modeIc=m=>MODE_IC[m]?`<svg class="mode-ic" viewBox="0 0 16 16" width="11" height="11" fill="currentColor" aria-hidden="true">${MODE_IC[m]}</svg>`:'';
  // Key turns only: turns and crossings always, straight stretches from 30 m (the 6 m and 11 m router fragments go).
  // Key turns only: turns always; straight stretches from 30 m; a run of crossings keeps its first and any of 15 m or more.
  const keySteps=steps=>{const out=[];for(const s of Array.isArray(steps)?steps:[]){const m=s.m>0?s.m:99;
    if(s.turn==='S'&&m<30||s.turn==='X'&&m<15&&out.at(-1)?.turn==='X')continue;out.push(s)}return out};
  function walkSteps(steps){
    steps=keySteps(steps);if(!steps.length)return '';
    return `<ol class="walk-steps">${steps.map(({t,turn})=>{
      const path=turn==='L'?'M13 14V9Q13 5 9 5H2M5 2 2 5 5 8':
        turn==='R'?'M3 14V9Q3 5 7 5H14M11 2l3 3-3 3':
        turn==='X'?'M5 2h6M4 6h8M3 10h10M2 14h12':
        'M8 14V2M3 7l5-5 5 5';
      return `<li><span class="ws-ic" aria-hidden="true"><svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="${path}"/></svg></span><span lang="ko">${esc(t)}</span></li>`;
    }).join('')}</ol>`;
  }
  function legRow(l,i,j,n){
    if(l.mode==='WALK'){
      // A walk between two rides is a transfer walk (station to station, or to the next stop) and says so.
      const between=j>0&&j<n-1;
      const summary=l.same?`<span class="leg-text">${tr('sameStop')}</span>`:
        `<span class="leg-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="16" height="16" fill="currentColor"><circle cx="13" cy="4" r="2"/><path d="M10 22l2-7 3 3v6h2v-7l-3-3 1-4 2 3h4v-2h-3l-3-5c-.5-.8-1.6-1.1-2.5-.6L7 8v5h2V9.5l1.5-.8L8 22z"/></svg></span>
        <span class="leg-text">${between?`<em class="leg-xfer">${tr('transferWalk')}</em> `:''}${trn('walkMin',l.min)} · ${money(l.m)}m${between&&l.to?.name?` · ${trn('toStop',esc(l.to.name))}`:''}</span>`;
      const cls=`leg walk${l.same?' same':''}`;
      if(!Array.isArray(l.steps)||!l.steps.length)return `<li class="${cls}">${summary}</li>`;
      const key=`${i}.${j}`,open=openWalkSteps.has(key);
      return `<li class="${cls}"><button type="button" data-act="walksteps" data-value="${key}" aria-expanded="${open}">${summary}<span aria-hidden="true">${open?'▴':'▾'}</span></button>${open?walkSteps(l.steps):''}</li>`;
    }
    const c=l.color||(l.mode==='BUS'?'#3D7BF5':'#8E8E93');
    return `<li class="leg ride ${l.mode==='SUBWAY'?'subway':'bus'}" style="--c:${esc(c)}"><span class="line-badge">${modeIc(l.mode)}${esc(l.line||'')}</span><span class="leg-kind">${esc(l.kind||'')}${l.alt?.length?`<span class="leg-alt"> · ${l.alt.map(a=>esc(a)).join(' · ')}</span>`:''}</span>
      <div class="leg-stops"><b>${trn('legBoard',esc(l.from.name))}</b><small>${trn('stopsN',l.stops)} · ${trn('txTrip',l.min)}</small><b>${trn('legAlight',esc(l.to.name))}</b></div></li>`;
  }
  function itinCard(t,i,to){
    const open=i===openItin,mapped=i===mapItin;
    // Like a map app's summary bar: each ride segment carries its line (2호선, 2016), walks stay thin dots.
    const bar=t.legs.map(l=>`<i class="${l.mode==='WALK'?'bar-walk':'bar-ride'}" style="flex:${Math.max(1,l.min)}${l.mode==='WALK'?'':';--c:'+esc(l.color||(l.mode==='BUS'?'#3D7BF5':'#8E8E93'))}">${l.mode==='WALK'?'':modeIc(l.mode)+esc(l.line||'')}</i>`).join('');
    return `<li class="itin${open?' is-open':''}${mapped?' is-mapped':''}${t.asleep?' is-asleep':''}" data-key="itin-${i}">
      <button type="button" class="itin-head" data-act="itin" data-value="${i}" aria-expanded="${open}">
        <span class="itin-min"><b>${t.min}</b><small>${tr('min')}</small></span>
        <span class="itin-meta"><span>${t.asleep?`<em class="itin-off">${tr('notRunning')}</em>`:arriveAt(t.min)}</span> · <span>${won(t.fare)}</span> · <span>${trn('txTransfer',t.transfers)}</span></span>
        ${mapped?`<span class="itin-flags"><em class="itin-mapped">${tr('onMap')}</em></span>`:''}
        <span class="itin-bar" aria-hidden="true">${bar}</span></button>
      <ol class="legs"${open?'':' hidden'}>${t.legs.map((l,j)=>legRow(l,i,j,t.legs.length)).join('')}<li class="leg end"><span class="leg-text">${esc(to.name)}</span></li></ol></li>`;
  }
  // Plans that still run come first; one that may have stopped for the night keeps its place after them.
  const plans=d=>(d?.transit||[]).map((x,i)=>[x,i]).sort((a,b)=>(a[0].asleep?1:0)-(b[0].asleep?1:0)||a[1]-b[1]).map(([x])=>x);
  // What still works right now: the taxi, one tap from the transit list (after the last trains) or a long walk.
  const taxiNow=(d,lead)=>d?.taxi?.fare?btn('trip-mode',`<span class="tn-ic" aria-hidden="true">TAXI</span><span class="tn-text"><b>${won(d.taxi.fare)} · ${trn('txTrip',d.taxi.min||0)}</b><small>${tr(lead||'taxiNow')}</small></span><span aria-hidden="true">→</span>`,'taxi-now','taxi'):'';
  function tripView(){
    const t=tripTarget||{},got=tripCache[tripKey()],d=got?.data;
    const isStation=!!t.station,name=isStation?station(t.station):esc(t.name||'');
    const modes=[['transit',tr('tMove')],['taxi',tr('taxi')],...(d?.walk?[['walk',tr('walk')]]:[])];
    const mode=modes.some(m=>m[0]===tripMode)?tripMode:(d?.transit?.length&&d.transit.every(x=>x.asleep)?'taxi':d?.walk&&(d.m||0)<=1500?'walk':'transit');
    const live=d?.source==='LIVE',late=mode==='transit'&&!!d?.transit?.some(x=>x.asleep);
    let body;
    if(!got)body=loadingRow('trip-loading');
    else if(!d)body=`<p class="trip-note">${tr('noLiveRoute')}</p>`;
    else if(mode==='taxi'){const x=d.taxi||{};body=`<div class="taxi-card"><span class="taxi-fare"><b>${won(x.fare||0)}</b></span>
        <span class="taxi-meta">${trn('txTrip',x.min||0)} · ${x.km||0}km · ${arriveAt(x.min||0)}</span>
        <span class="lt-src ${x.source==='LIVE'?'live':'est'}">${tr(x.source==='LIVE'?'liveFare':'estFare')}</span></div>${handoff(d.links?.car)}`}
    else if(mode==='walk'){
      // The first three turns show; the rest open on a tap, so a long walk never pushes the map buttons away.
      const x=d.walk,list=keySteps(x.steps),all=openWalkSteps.has('walk');
      body=(x.min>30?taxiNow(d,'walkLong'):'')+`<div class="walk-card"><b>${trn('walkMin',x.min)}</b><span>${money(x.m)}m · ${arriveAt(x.min)}</span>${walkSteps(all?list:list.slice(0,3))}${
        list.length>3?`<button type="button" class="steps-more" data-act="walksteps" data-value="walk" aria-expanded="${all}">${all?tr('fewerSteps'):trn('allSteps',list.length)}</button>`:''}</div>${handoff(d.links?.walk)}`}
    else body=(late?taxiNow(d,'asleepNote')||`<p class="trip-note amber">${tr('asleepNote')}</p>`:'')+
      (d.transit?.length?`<ol class="itins">${plans(d).map((x,i,a)=>(x.asleep&&!a[i-1]?.asleep&&i>0||x.asleep&&i===0?`<li class="itin-group">${tr('asleepTag')}</li>`:'')+itinCard(x,i,{...(d.to||{}),name:t.name||d.to?.name||''})).join('')}</ol>`:`<p class="trip-note">${tr('noLiveRoute')}</p>`)+handoff(d.links?.transit);
    const def=isStation?times?.[state.day||'DAY']?.[t.station]||[]:[];
    return `<section class="panel trip-plan${late?' is-late':''}">${back(tr(tripFrom==='travel'?'destTitle':'moreTitle'),tr('start'))}
      <div class="trip-head is-field"><span class="df-ic" aria-hidden="true"><svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg></span><h1 class="title">${name}</h1>${got?`<span class="lt-src ${live?'live':'est'}">${tr(live?'txLive':'srcEst')}</span>`:''}${btn('back',tr('change'),'dest-edit')}</div>
      ${t.addr&&!String(t.name||'').endsWith(t.addr)?`<p class="dest-addr">${esc(t.addr)}</p>`:''}
      ${isStation?liveCard()+(def[0]?`<div class="tip">${tr('aboard')} · ${tr('last')} <b>${when(def[0][1])}</b></div>`:''):''}
      ${(!isStation&&t.lat&&mode==='walk'?placeStage(t,d?.walk?.line):'')||(d?.from&&d.to?.lat?routeMap(d,mode):'')}
      ${got&&d?segmented('trip-mode',tr('tMove'),modes,mode):''}
      ${body}<p class="fineprint">${tr('warning')}</p></section>`;
  }
  function openTrip(target,from){
    tripTarget=target;tripMode='';openItin=0;mapItin=0;tripFrom=from;
    openWalkSteps.clear();
    if(target.station){transport='subway';destination=target.station}
    view='trip';remember();baseMap();display(true);loadTrip();
  }
  function stops(which){
    const set=which==='rail',head=set?tr('rail'):tr('where');
    const cur=k=>set&&k===rail?' is-current':'',mark=k=>set&&k===rail?TICK:'';
    return `<div class="station-list"><h2>${head}</h2>${set?btn(which+'-pick',`<span class="stname">${tr('none')}</span>${mark('NONE')}`,'station skip'+cur('NONE'),'NONE'):btn('custom',tr('moveOther')+' ↗','station skip')}
     ${Object.entries(W.stations).map(([k,n])=>{
        const leg=times?.[state.day||'DAY']?.[k]?.[0];
        return btn(which+'-pick',`<span class="rail-num">2</span>${k==='KONKUK_L7'?'<span class="rail-num line7">7</span>':''}<span class="stname">${esc(pick(n))}</span>
         <small>${leg&&(set||transport==='subway')?when(leg[1]):''}</small>${set?mark(k):arrow}`,'station'+cur(k),k);
     }).join('')}</div>`;
  }
  // Live transit card: Seongsu real-time arrivals + TMAP trip time from the server (keys never reach the page).
  // Falls back to the timetable below it, and says which one it is.
  const transitLive={};let transitBusy=false;
  async function loadTransit(force=false){
    if(transitBusy||transport!=='subway'||!destination||!online)return;
    const key=destination+'|'+(visited()||'ORIGIN'),had=transitLive[key];
    if(had&&!force&&performance.now()-had.at<30000)return;
    transitBusy=true;
    try{const data=await request(path+'/transit?to='+encodeURIComponent(destination)+'&start='+(visited()||'ORIGIN'));
      transitLive[key]={at:performance.now(),data}}catch{transitLive[key]={at:performance.now(),data:null}}
    finally{transitBusy=false;if(['route','trip'].includes(document.body.dataset.scene))display()}
  }
  function liveCard(){
    const got=transitLive[destination+'|'+(visited()||'ORIGIN')],d=got?.data;
    if(!got)return '<div class="live-transit is-loading" aria-busy="true"><span class="spinner"></span></div>';
    if(!d||d.source!=='LIVE')return `<p class="lt-fallback"><span class="lt-src">${tr('txTable')}</span></p>`;
    const age=(performance.now()-got.at)/1000,train=(d.subway||[])[0],trip=d.trip&&!d.trip.none?d.trip:null;
    const left=train?Math.max(0,train.sec-age):0;
    const next=!train?'':left<60?tr('txSoon'):trn('txAfter',Math.round(left/60));
    const arrive=trip?NR.hm(now()+(trip.min*60)):'';
    return `<div class="live-transit" role="status">
      <p class="lt-head"><span class="lt-src live">${tr('txLive')}</span>${tr('txNow')}</p>
      ${train?`<div class="lt-next"><b>${next}</b><span>${tr('txNext')} · ${trn('txToward',esc(d.toward||''))}${train.last?` <em class="lt-last">${tr('txLast')}</em>`:''}</span></div>`:
        `<p class="lt-none">${tr('txNoLive')}</p>`}
      ${trip?`<div class="lt-trip"><b>${trn('txArrive',arrive)}</b><span>${trn('txTrip',trip.min)} · ${trn('txTransfer',trip.transfers)}</span></div>`:''}
    </div>`;
  }
  function directions(){
    const def=times?.[state.day||'DAY']?.[destination]||[],railway=transport==='subway';
    return `<section class="panel trip">${back(tr(transport),tr('start'))}
      <div class="destination"><span class="art small">${asset(transport)}</span><h1 class="title">${station(destination)}</h1></div>
      ${railway?liveCard():''}
      <div class="tip">${railway?tr('aboard')+' · '+tr('last')+' <b>'+when(def[0]?.[1])+'</b>':tr(transport==='bus'?'busNote':'taxiNote')}</div>
      ${railway?`<p class="train-no">${def.map(l=>`${tr('train')} ${esc(l[0])} · ${when(l[1])} → ${when(l[2])}`).join('<br>'+tr('transfer')+' · '+station('KONKUK')+'<br>')}</p><p class="fineprint">${tr(({DAY:'day1',SAT:'day2',END:'day3'})[state.day]||'day1')} · ${tr('trainInfo')} · 2026.09.01</p>`:''}
      <div class="map-card" id="map">${drawMap()}</div><p class="fineprint">${tr('warning')}</p></section>`;
  }

  // ---- Render
  // Patch live DOM toward fresh markup: running animations, focus and scroll survive. A node whose tag or
  // data-key changed is replaced, so a new list still gets its entrance.
  function patch(from,to){
    if(from.nodeType!==to.nodeType||from.nodeName!==to.nodeName||
       from.nodeType===1&&from.getAttribute('data-key')!==to.getAttribute('data-key')){from.replaceWith(to);return}
    if(from.nodeType===1&&from.dataset.painted&&from.dataset.painted===from.dataset.key)return;   // a drawn route map keeps its pixels and pins
    if(from.nodeType!==1){if(from.nodeValue!==to.nodeValue)from.nodeValue=to.nodeValue;return}
    for(const a of Array.from(from.attributes))if(!to.hasAttribute(a.name))from.removeAttribute(a.name);
    for(const a of Array.from(to.attributes))if(from.getAttribute(a.name)!==a.value)from.setAttribute(a.name,a.value);
    if(from.disabled!==undefined&&from.disabled!==to.disabled)from.disabled=to.disabled;
    patchChildren(from,to);
  }
  function patchChildren(parent,fresh){
    const a=Array.from(parent.childNodes),b=Array.from(fresh.childNodes);
    b.forEach((n,i)=>i<a.length?patch(a[i],n):parent.appendChild(n));
    for(let i=b.length;i<a.length;i++)a[i].remove();
  }
  function display(reset=false){
    // The server can end or confirm a visit; a local timeout only hides the pass.
    const elapsed=state.status==='HELD'&&state.deadline>0&&now()>=state.deadline;
    const offers=view==='relay'?[menuSource().items,menuSource().revision,checking,online]:null;
    const signature=JSON.stringify([view,kind,style,pace,person,rail,lang,transport,destination,state.status,state.leg,
       view==='trip'?[tripKey(),tripCache[tripKey()]?.at,tripMode,openItin,[...openWalkSteps],transitLive[destination+'|'+(visited()||'ORIGIN')]?.at]:0,
       view==='travel'?[destQuery,destFound===null?0:destFound==='loading'?1:destFound]:0,state.status==='READY'?freedItem()?.sid:0,
       state.sid,offers,state.amount,state.source,state.day,state.clock,state.rail,state.mirror,state.deadline,state.resume,
       state.departed,elapsed,!!times,failedRetry,state.tried,state.again,
       view==='route'?[transitLive[destination+'|'+(visited()||'ORIGIN')]?.at,Math.floor(performance.now()/15000)]:0]);   // live card refresh
    if(!reset&&signature===prev)return;
    const main=el('main'),old=document.activeElement?.dataset;
    prev=signature;document.documentElement.lang=lang;text('lang-name',LANG_SHORT[lang]||lang);
    text('to-main',pick(W.skipMain));el('lang').setAttribute('aria-label',pick(W.language));
    const phase=elapsed?'windowEnded':({REQUESTED:'wait',SWITCHING:'changing',HELD:'confirm'})[state.status]||statusMessages[state.status];
    const venue=state.sid&&pick(W.shops[state.sid.slice(-2)]?.[0]);
    text('phase-tip',phase?[venue,pick(W[phase]),elapsed&&pick(W.verifyEntry)].filter(Boolean).join(' · '):'');
    text('real',connectionLabel());
    if(pack.stage&&window.parent!==window)parent.postMessage({scene:'night-relay',state:state.status,mirror:!!state.mirror,leg:state.leg},location.origin);
    const s=state.status,again=state.again&&['EXHAUSTED','CANCELLED','WITHDRAWN','STOPPED','EXPIRED'].includes(s);
    const scene=view==='trip'&&tripTarget?'trip':view==='travel'?'travel':view==='stops'?'stops':view==='route'?'route':
      s==='READY'?(view==='relay'?'relay':'start'):again&&view==='relay'?'relay':
      ['REQUESTED','SWITCHING'].includes(s)?'live':s==='HELD'?'caught':s==='CHECKED_IN'?'inside':
      ['SETTLED','REFUNDED','LEFT','REVIEW'].includes(s)?'inside':s==='EXHAUSTED'||again?'retry':'message';
    document.body.dataset.scene=scene;document.body.dataset.phase=s;
    // A new scene enters with its motion. The same scene (a poll, a chip, a hop) is patched in place,
    // so the sheet never springs up twice and the first-open rise is never cut by late data.
    const wasScene=lastScene,enter=scene!==lastScene||reset&&scene!=='live';
    // Accept: the asking layer (map, steps, count) leaves first; the code then enters on its own (no overlap frame).
    if(enter&&wasScene==='live'&&scene==='caught'&&!calm()&&!exitDone){const sec=main.querySelector('section.live');
      if(sec&&!sec.classList.contains('exiting')){sec.classList.add('exiting');document.body.dataset.scene='live';setTimeout(()=>{exitDone=true;try{display(true)}finally{exitDone=false}},150);return}}
    if(scene!=='start')opening=false;
    if(scene!=='live')hopMemo=null;
    lastScene=scene;
    const src=state.source;
    const caption=src&&['LIVE','LIVE_WEB','SNAPSHOT','UNAVAILABLE','REPLAY'].includes(src)?
      `<div class="source-caption">${esc(pick(W[src==='REPLAY'?'replay':src.startsWith('LIVE')?'observed':'historic']))}</div>`:'';
    const frag=caption+(scene==='trip'?tripView():scene==='travel'?transportMenu():scene==='stops'?`<section class="panel">${back(tr(transport),tr('start'))}${stops('station')}</section>`:
      scene==='route'?directions():scene==='relay'?(s==='READY'?home():retry())+relaySheet():scene==='live'?live():
      scene==='caught'?caught(elapsed):scene==='inside'?inside():scene==='retry'?retry():scene==='start'?home():message());
    // Accept: the map card glides from where the asking map was to its place under the code (no jump).
    const peek=enter&&opening&&scene==='start'?main.querySelector('.boot-peek')?.getBoundingClientRect():null;
    // A new scene starts at the top. Scroll before the new markup goes in, and only when the page was scrolled,
    // so a scene change never forces a layout of the fresh tree (measured: 60–200 ms on a slow phone).
    const fresh=enter||!main.firstElementChild;
    if(enter&&scrolledY>0){window.scrollTo(0,0);scrolledY=0}
    if(fresh)main.innerHTML=frag;
    // The first rise starts at the server-drawn peek (offsetTop ignores the rise transform itself).
    if(peek){const m=el('menu'),op=m?.offsetParent;if(m&&op){const top=op.getBoundingClientRect().top+m.offsetTop;
      m.style.setProperty('--rise-from',Math.max(0,peek.top-top).toFixed(1)+'px')}}
    // The same scene is patched in place. A new scene was just written whole; patching it again parsed and walked it twice.
    else if(!fresh){const t=document.createElement('template');t.innerHTML=frag;patchChildren(main,t.content)}
    if(!online)main.querySelectorAll('[data-act=ask],[data-act=cancel]').forEach(b=>b.disabled=true);
    if(enter){
      // The sections are new elements, so their entrance plays without a forced reflow. Closing an options sheet
      // returns to the screen that was already under it (home, or retry after three shops): no fade, or it blinks dark.
      main.classList.toggle('switching',!(wasScene==='relay'&&(scene==='start'||scene==='retry')));   // the sheet sits on home or on retry
      if(keys&&document.activeElement!==el('lang')){
        const heading=main.querySelector('.relay h2, .return b, h1, h2');
        if(heading){heading.tabIndex=-1;heading.focus({preventScroll:true})}
      }
    }else if(old?.act){
      const next=Array.from(main.querySelectorAll('[data-act]')).find(b=>b.dataset.act===old.act&&b.dataset.value===old.value);
      next?.focus({preventScroll:true});
    }
    // A hop lands on one clock: the new count is written at the landing frame, not at the next 250 ms tick.
    clearTimeout(landTimer);
    if(scene==='live'&&hopMemo?.t){const r=LAND+(hopMemo.hold||0)-(performance.now()-hopMemo.t);if(r>0)landTimer=setTimeout(tick,r+1)}
    paintRoutes();
    tick();
  }
  function tick(){
    const scene=document.body.dataset.scene;
    if(scene==='route'||scene==='trip'&&tripTarget?.station)loadTransit();
    if(scene==='trip')loadTrip();
    if(!state.deadline||!el('remaining'))return;
    const left=Math.max(0,state.deadline-now()),seconds=Math.ceil(left);
    const waiting=['REQUESTED','SWITCHING'].includes(state.status);
    // While the light flies to the next shop the old number stays; the new count arrives with the new name.
    const flying=waiting&&hopMemo?.t&&performance.now()-hopMemo.t<LAND+(hopMemo.hold||0);
    // SWITCHING has its own short server window: never count it, or a shop that ran out at 0 reads 0 -> 1 -> 0.
    // a shop that let its time run out reads 0, even when the server closed it a moment before this phone's clock got there
    if(state.status==='SWITCHING'&&(state.tried||[]).at(-1)?.status==='TIMED_OUT')lastCount='0';
    const held=flying||state.status==='SWITCHING';
    text('remaining',waiting?(held&&lastCount?lastCount:String(seconds)):clock(seconds));
    if(state.status==='REQUESTED'&&!flying)lastCount=String(seconds);
    const ring=el('ring');
    el('remaining').closest('.stage,.ring,.wait-count')?.classList.toggle('is-late',state.status==='REQUESTED'&&!flying&&seconds<=5&&seconds>0);
    if(ring){const total=state.status==='SWITCHING'?1:(state.reply||20);ring.style.strokeDashoffset=String(100-Math.min(100,left/total*100))}
    if(!seconds){
      if(state.status==='HELD'){closeSheet(false);notice('');display(true)}
      if(!lateRetry){lateRetry=true;observer?.queue();setTimeout(()=>lateRetry=false,1200)}
    }
  }
  function transition(to){if(to===view)return;view=to;remember();display(true)}
  function goBack(){
    if(inTab&&depth&&!replaying){history.back();return}
    view=view==='trip'?tripFrom:view==='route'?'stops':view==='stops'?'travel':view==='travel'?lastView:'start';
    display(true);
  }
  const TICK='<svg class="tick" width="22" height="22" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12.5l4.2 4.2L19 7" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
  const LANGS={ko:'한국어',en:'English',ja:'日本語',zh:'中文'},LANG_SHORT={ko:'한국어',en:'EN',ja:'日本語',zh:'中文'};
  const langList=()=>`<div class="station-list"><h2>${pick(W.language)}</h2>${Object.entries(LANGS).map(([k,n])=>
    btn('lang-pick',`<span class="stname" lang="${k}">${n}</span>${k===lang?TICK:''}`,'station'+(k===lang?' is-current':''),k,`aria-pressed="${k===lang}"`)).join('')}</div>`;
  const calm=()=>matchMedia('(prefers-reduced-motion: reduce)').matches;
  function sheet(content,label){
    delete el('sheet').dataset.closing;
    remember(trigger);dialogFocus=document.activeElement;
    el('sheet').innerHTML=`<div class="shade" data-act="close"></div><section class="drawer" role="dialog" aria-modal="true" aria-label="${label}">
      <header><span class="grip" aria-hidden="true"></span>${btn('close','×','x','',`aria-label="${tr('close')}"`)}</header>${content}</section>`;
    el('sheet').hidden=false;el('main').inert=true;el('to-main').inert=true;document.querySelector('header.mast').inert=true;
    // Focus the close button once the drawer has painted: focusing in the same task forced a layout of the new sheet
    // and delayed its first frame (measured 83 ms at 4x CPU).
    const x=el('sheet').querySelector('.x');requestAnimationFrame(()=>requestAnimationFrame(()=>{if(x.isConnected&&!el('sheet').hidden)x.focus({preventScroll:true})}));
    Sound.play('swoosh');
  }
  function closeSheet(back=true){
    const box=el('sheet');if(box.hidden||box.dataset.closing)return;
    // A tap on ×, the shade or a choice slides the drawer down first; a close the app makes on its own is instant.
    if(back&&!calm()){box.dataset.closing='1';setTimeout(()=>{if(box.dataset.closing){delete box.dataset.closing;box.hidden=true;box.replaceChildren()}},300)}
    else{box.hidden=true;box.replaceChildren()}
    el('main').inert=false;
    document.querySelector('header.mast').inert=false;el('to-main').inert=false;
    const opener=dialogFocus?.isConnected?dialogFocus:Array.from(el('main').querySelectorAll('[data-act]'))
      .find(b=>b.dataset.act===dialogFocus?.dataset?.act&&b.dataset.value===dialogFocus?.dataset?.value);
    opener?.focus({preventScroll:true});
    if(back&&inTab&&depth&&trail[depth]?.layer&&!replaying)history.back();
  }
  function feel(before,s){
    // Sound and touch follow what the server says happened, never a local guess.
    if(!before||before.status==='READY'&&s.status==='READY')return;
    if(s.status==='HELD'&&before.status!=='HELD'){Sound.play('caught');buzz('caught')}
    else if(s.status==='SWITCHING'&&before.status==='REQUESTED'){Sound.play('declined');buzz('declined')}
    else if(s.status==='REQUESTED'&&(before.status==='SWITCHING'||before.leg!==s.leg)&&before.status!=='READY'){Sound.play('hop');buzz('hop')}
    else if(s.status==='EXHAUSTED'&&before.status!=='EXHAUSTED'){Sound.play('declined');buzz('declined')}
  }
  function ingest(s,rtt){
    const before=state,changed=state.status!==s.status||state.leg!==s.leg;
    checking=false;setClock(s,rtt);state=s;
    if(s.party)person=s.party;if(s.route)rail=s.route;if(s.pace)pace=s.pace;
    // A plan screen survives a status change, except when a table was just held or an inquiry started: the code comes first.
    if(changed){closeSheet(false);if(!['route','stops','travel','trip'].includes(view)||view==='trip'&&['HELD','REQUESTED','SWITCHING'].includes(s.status)){view='start';rewind()}}
    connect(true);feel(before,s);display(changed);
    if(pendingAction){
      if(pendingAction==='cancel'&&['REQUESTED','SWITCHING','HELD'].includes(s.status))notice(pick(W.cancelUnknown));
      else if(pendingAction==='ask'&&s.status==='READY')notice(pick(W.changed));
      else notice('');
      pendingAction='';
    }
  }
  async function sync(){
    if(spin)return;
    if(['CLAIMED','VOID','LAPSED','TIMED_OUT','STOPPED','EXPIRED','DECLINED','REFUNDED','LEFT','SKIPPED'].includes(state.status)&&!state.again)return;
    const step=++generation,start=performance.now();
    try{
      const s=await request(path+'?party='+person+'&route='+encodeURIComponent(rail)+'&pace='+pace+(pack.stage?'&stage=true':''));
      if(step===generation)ingest(s,performance.now()-start);
    }catch(e){
      if(step!==generation)return;
      if(e.key==='UNKNOWN_RECEIPT'){ingest({status:'VOID',now:now()},0);return}
      connect(false);if(view==='relay')display();
      if(pendingAction)notice(pick(pendingAction==='cancel'?W.cancelUnknown:W.requestUnknown),true);
    }
  }
  async function send(action,body){
    if(spin||state.mirror)return;
    ++generation;spin=true;
    document.querySelectorAll('[data-act=ask],[data-act=agree]').forEach(b=>b.disabled=true);
    const t0=performance.now(),id=setTimeout(()=>{notice(pick(W.awaiting),true)},1400);
    let errorKey=null;
    try{
      const data=await request(path+'/'+action,body);
      notice('');if(action==='ask')ingest(data,performance.now()-t0);else closeSheet(false);
    }catch(e){
      errorKey=e.key||'NETWORK';
      if(errorKey==='NETWORK'||action==='cancel')pendingAction=action;
    }finally{
      clearTimeout(id);spin=false;closeSheet();await sync();
      if(errorKey&&online&&state.status==='READY')notice(pick(W[errorKey==='ACTIVE_EXISTS'?'otherVisit':'changed']));
      document.querySelectorAll('[data-act=ask]').forEach(b=>b.disabled=!online);
    }
  }
  let saving=false;
  async function saveOffline(){
    if(!map)await layoutReady;
    const captured=state;
    if(saving||!map||captured.mirror||captured.status!=='HELD'||now()>=captured.deadline||!/^\d{6}$/.test(captured.code))return;
    const svg=document.querySelector('#map .streetmap')?.cloneNode(true);
    if(!svg)return;
    saving=true;
    try{
      const canvas=await Atlas.ticket(map.dest[captured.sid],svg,captured,lang,person);
      if(state.status!=='HELD'||state.mirror||state.code!==captured.code||state.sid!==captured.sid||
         state.deadline!==captured.deadline||now()>=captured.deadline)return;
      const a=document.createElement('a');a.download='NightRelay-Seongsu.png';
      a.href=canvas.toDataURL('image/png');a.click();notice(pick(W.saveHint));
    }finally{saving=false}
  }
  async function loadMap(manual=false){
    await layoutReady;
    if(map)return;
    if(!window.Atlas){if(manual)location.reload();return}
    try{const [geometry,city]=await Promise.all([request('/static/atlas.json'),request('/static/city.json')]);map={...geometry,city};failedRetry=false}
    catch{failedRetry=true}
    if(el('map'))el('map').innerHTML=drawMap();
  }
  function reselect(newParty,newRail,newPace=pace){
    // Pace never changes which shops are asked; party and the home station can. Keep the lineup either way
    // (dimmed while checking) so a tap never flashes a spinner or moves the start button.
    const railChanged=newRail!==rail,shopsMayChange=newParty!==person||railChanged;
    ++generation;person=newParty;rail=newRail;pace=newPace;checking=shopsMayChange;
    if(state.status==='READY')state={...state,party:person,route:rail,...(railChanged?{rail:null}:{})};
    display();sync();
  }

  // ---- Input
  el('to-main').onclick=e=>{e.preventDefault();el('main').focus()};
  el('home').onclick=e=>{e.preventDefault();closeSheet(false);view='start';display(true);rewind()};
  document.addEventListener('keydown',e=>{
    if(el('sheet').hidden)return;
    if(e.key==='Escape')closeSheet();
    if(e.key!=='Tab')return;
    const controls=el('sheet').querySelectorAll('button:not(:disabled),a[href],input,summary');
    if(e.shiftKey&&document.activeElement===controls[0]){e.preventDefault();controls[controls.length-1].focus()}
    else if(!e.shiftKey&&document.activeElement===controls[controls.length-1]){e.preventDefault();controls[0].focus()}
  });
  document.addEventListener('click',async ev=>{
    const node=ev.target.closest('[data-act]');if(!node||spin)return;
    if(node.getAttribute('aria-disabled')==='true')return;
    const act=node.dataset.act,value=node.dataset.value;
    trigger=act;
    if(!['close','back'].includes(act))Sound.play('tap');
    buzz('tap');
    if(act==='choose'){
      if(value==='move'){lastView='start';transition('travel');return}
      kind=tileKind(value);style='any';transition('relay');Sound.play('swoosh');prefetchCity();
      if(state.status==='READY'){
        sync();
        if(!browsed&&online){browsed=true;request(path+'/browse',{}).catch(()=>{browsed=false})}
      }
    }else if(act==='freed'){
      // The freed table leads its kind on the server, so 'any' already asks it first; the owner still says yes.
      const f=(state.items||[]).find(x=>x.sid===value);if(!f)return;
      kind=f.kind;style='any';transition('relay');Sound.play('swoosh');prefetchCity();
    }
    else if(act==='party'){if(+value!==person)reselect(+value,rail)}
    else if(act==='pace'){if(value!==pace)reselect(person,rail,value)}
    else if(act==='style'){if(kind==='zero')kind='bar';style=value;display()}
    else if(act==='drink'){kind=value;style='any';display()}
    else if(act==='more'){if(value==='search')sheet(searchSheet(),tr('cSearch'));else await openPlaces(value)}
    else if(act==='pivot')sheet(btn('cancel',tr('pivotStop'),'ghost danger wide')+`<div class="place-list" data-key="pivot"><h2>${tr('moreTitle')}</h2>
      <p class="place-sub">${tr('moreSub')}</p>${moreChips()}</div>`,tr('pivot'));
    else if(act==='places-more'){placesAll.add(value);const box=el('sheet').querySelector(`[data-key="places-${CSS.escape(value)}"]`);if(box)box.outerHTML=placeList(value)}
    else if(act==='place'){
      const p=placesCache[moreChip]?.data?.places?.[+value];if(!p)return;
      closeSheet(false);openTrip({name:p.name,lat:p.lat,lon:p.lon,addr:p.addr},view==='trip'?tripFrom:view);
      if(p.m<=1500)tripMode='walk';
    }
    else if(act==='dest-pick'){
      const p=destFound?.places?.[+value];if(!p)return;
      openTrip({name:p.name,lat:p.lat,lon:p.lon,addr:p.addr},'travel');
    }
    else if(act==='station-trip'&&W.stations[value])openTrip({station:value},'travel');
    else if(act==='trip-mode'){tripMode=value;display()}
    else if(act==='itin'){openItin=openItin===+value?-1:+value;if(openItin>=0)mapItin=openItin;display()}
    else if(act==='walksteps'){if(!openWalkSteps.delete(value))openWalkSteps.add(value);display()}
    else if(act==='rail')sheet(stops('rail'),tr('lastAlert'));
    else if(act==='lang-open')sheet(langList(),pick(W.language));
    else if(act==='lang-pick'){closeSheet();if(value!==lang){lang=value;try{localStorage.setItem('night-language',lang)}catch{}
      setTimeout(display,calm()?0:310)}}   // redraw in the new language after the drawer is down, not under its slide
    else if(act==='rail-pick'){closeSheet();reselect(person,value)}
    else if(act==='ask'){
      const {src,first,chain}=lineup();
      if(!first||!online||first.sid!==value)return;
      await send('ask',{sid:first.sid,party:person,version:first.version,revision:src.revision,route:rail,
        adult:first.kind==='bar',pace,chain:chain.map(h=>({sid:h.sid,version:h.version}))});
    }else if(act==='cancel'){
      const k=state.status==='HELD'?'endCheck':'cancelCheck';
      // The two answers name what happens (keep / release), never a bare yes/no or an ambiguous 'cancel'.
      const held=state.status==='HELD';
      sheet(`<h2>${tr(k)}</h2><p class="sheet-note">${tr(held?'releaseNote':'stopNote')}</p>${btn('close',tr(held?'keepSeat':'keepSearch'),'go')}${btn('agree',tr(held?'releaseSeat':'stopSearch'),'ghost danger wide')}`,tr(k));
    }else if(act==='agree')await send('cancel',{});
    else if(act==='custom'){lastView='start';transition('travel')}   // the destination search replaced the Google link (12-16)
    else if(act==='save'){try{await saveOffline()}catch{notice(pick(W.saveError))}}
    else if(act==='close')closeSheet();
    else if(act==='enlarge')sheet(drawMap(true),tr('map'));
    else if(act==='access'){
      if(!map)await layoutReady;
      if(map)sheet(Atlas.paint(map,'subway',lang,tr,null,true,state.day,visited()),tr('walkStation'));else notice(pick(W.mapLost));
    }
    else if(act==='map-retry')await loadMap(true);
    else if(act==='back'){
      const card=view==='relay'&&document.querySelector('.relay');
      if(card&&!calm()&&!card.classList.contains('leaving')){card.classList.add('leaving');setTimeout(goBack,240)}else if(!card||calm())goBack();
    }
    else if(act==='return-train'&&visited()&&W.stations[value]){transport='subway';destination=value;lastView='start';transition('route')}
    else if(act==='travel'){lastView='start';transition('travel')}
    else if(act==='mode'){transport=value;transition('stops')}
    else if(act==='station-pick'){destination=value;transition('route')}
    else if(act==='retry')sync();
  });
  // Destination search: Enter or the button; the typed words stay on this page (never stored, never in a URL).
  document.addEventListener('submit',e=>{
    const form=e.target.closest?.('form[data-form=dest]');if(!form)return;
    e.preventDefault();
    const q=String(new FormData(form).get('q')||'').trim().slice(0,40);
    form.querySelector('input')?.blur();
    if(!q)return;
    Sound.play('tap');
    if(form.closest('#sheet')){closeSheet(false);lastView=view==='travel'?lastView:view;if(view!=='travel'){view='travel';remember();display(true)}}
    findDestination(q);
  });
  // iOS has no fallback inside a custom scheme: when the Naver app is missing the page is still here, so open the web map.
  document.addEventListener('click',e=>{
    const a=e.target.closest?.('a.handoff-btn.naver');if(!a?.getAttribute('href').startsWith('nmap:'))return;
    const web=a.dataset.web;if(!web)return;
    setTimeout(()=>{if(!document.hidden)location.href=web},1500);
  });

  // ---- Boot
  const layoutReady=new Promise(resolve=>document.addEventListener('DOMContentLoaded',()=>{
    try{const saved=JSON.parse(el('district')?.textContent||'null');if(saved?.origin&&saved.dest&&saved.city&&window.Atlas)map=saved}catch{}
    failedRetry=!map;if(el('map'))el('map').innerHTML=drawMap();resolve(!!map);
  },{once:true}));
  document.body.dataset.look='glass';
  // First open: the glass dock springs up once. Patching keeps the same node, so late data cannot cut it;
  // when it lands the class goes, the tiles become pressable, and tests read .settled.
  function settle(){
    if(!opening)return;opening=false;
    const m=el('menu');if(m){m.classList.remove('first-open');m.classList.add('settled')}
    // The scene fade is off for the first-open home only while #menu.first-open exists (slip.css :has rule). Dropping
    // that class would start the fade now and blank the finished screen for a frame, so the fade switch goes with it;
    // the next scene change sets it again.
    el('main').classList.remove('switching');
    cityShown=true;const plane=document.querySelector('.horizon .plane');
    // Save-Data: the horizon keeps its 0.4 KB blur; the 45 KB map waits until a map is actually needed
    if(plane&&!plane.firstChild&&pack.art){plane.insertAdjacentHTML('beforeend',cityImage);const img=plane.querySelector('img');
      const lit=()=>{cityLit=true;plane.classList.add('lit')};img.addEventListener('load',lit,{once:true});if(img.complete)lit()}
  }
  // The dock's own rise ends last (720 ms; the tiles' lift is done by 644 ms). Only that animation counts: a tile's
  // short fade ends first, and settling on it cut the rise mid-flight (seen on the phone at 0.2 MB/s). With reduced
  // motion the dock only fades, so that fade counts. The fallback clock starts once the dock is drawn, not at boot.
  document.addEventListener('animationend',e=>{if(e.target.id==='menu'&&(e.animationName==='dock-rise'||e.animationName==='fade'))settle()});
  display();
  if(opening)setTimeout(settle,1600);
  setInterval(tick,250);
  window.addEventListener('pageshow',tick);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)tick()});
  observer=watch(sync,5000,true);
  window.addEventListener('offline',()=>connect(false));
  window.addEventListener('online',()=>{if(!map)loadMap()});
})();
