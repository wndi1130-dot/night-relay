'use strict';
window.Atlas=(()=>{
  const {esc}=NR;
  const view=(d,zoom)=> {
    const xs=d.line.map(a=>a[0]),ys=d.line.map(a=>a[1]);
    const box=[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)];
    const w=Math.max(zoom?405:450,(box[2]-box[0])+130,(box[3]-box[1]+118)*(zoom?1.1:1.51));
    const h=w/(zoom?1.1:1.51);
    return {w,h,x:(box[0]+box[2]-w)/2,y:(box[1]+box[3]-h)/2};
  };
  const roman={'성수이로':'Seongsui-ro','성수일로':'Seongsuil-ro','연무장':'Yeonmujang','아차산로':'Achasan-ro','뚝섬로':'Ttukseom-ro'};
  function street(n,l){
    if(!n)return '';
    if(l==='ko')return n;
    let value=n;
    for(const [kr,en] of Object.entries(roman))value=value.replace(kr,en);
    return value.replace(/(\d+)가길/g,' $1ga-gil').replace(/(\d+)길/g,' $1-gil').replace('길','-gil');
  }
  const stop=(q)=>q[0]+','+q[1];
  const url=(mode,from,a,to,b)=>'https://map.kakao.com/link/by/'+mode+'/'+encodeURIComponent(from)+','+stop(a)+'/'+encodeURIComponent(to)+','+stop(b);
  // Three map apps in one row, the same wherever a way is shown. Kakao takes a web link. Naver opens its app, with its
  // web search behind it. Google draws only public transport in Korea (on 2026-12-18 walking and driving came back
  // "outside the service area"), so for those it gets the place itself instead of an empty route.
  const UA=navigator.userAgent,ANDROID=/Android/i.test(UA),IOS=/iPhone|iPad|iPod/i.test(UA),enc=encodeURIComponent;
  function apps(links,tr){
    if(!links)return '';
    const web=links.naver_web||'',naver=ANDROID&&links.naver?links.naver.replace(/^nmap:\/\//,'intent://')+
      '#Intent;scheme=nmap;package=com.nhn.android.nmap;S.browser_fallback_url='+enc(web)+';end':IOS&&links.naver?links.naver:web;
    const row=[['kakao',links.kakaomap,'openKakao'],['naver',naver,'openNaver'],['google',links.google,'openGoogle']].filter(v=>v[1]);
    return `<div class="handoff">${row.map(([app,href,label])=>`<a class="handoff-btn ${app}" href="${esc(href)}"${/^https:/.test(href)?' target="_blank" rel="noopener noreferrer"':''} data-external="map"${app==='naver'?` data-web="${esc(web)}"`:''}>${tr(label)}<i aria-hidden="true">↗</i></a>`).join('')}</div>`;
  }
  function ways(mode,from,a,to,b,name=to,search=to){
    return {kakaomap:url(mode,from,a,to,b),
      naver:`nmap://route/${{walk:'walk',car:'car'}[mode]||'public'}?slat=${a[0]}&slng=${a[1]}&sname=${enc(from)}&dlat=${b[0]}&dlng=${b[1]}&dname=${enc(name)}&appname=kr.nightrelay.web`,
      naver_web:'https://map.naver.com/p/search/'+enc(search),
      google:mode==='traffic'?`https://www.google.com/maps/dir/?api=1&origin=${stop(a)}&destination=${stop(b)}&travelmode=transit`:
        'https://www.google.com/maps/search/?api=1&query='+stop(b)};
  }
  // Underground routes connect actual station coordinates in timetable order.
  // For a car or bus the two pins are context only; no fabricated road or service line.
  const phoneMap=()=>navigator.userAgentData?.mobile===true||navigator.maxTouchPoints>0||
    /Android|iPhone|iPad|iPod/.test(navigator.userAgent);
  function stops(g,lang,tr,station,day,zoom){
    const ids=g.routes[station],values=g.clock?.[day]?.[station];
    if(!values||values.length!==ids.length)return '';
    const langIndex={ko:1,en:2,ja:3,zh:4}[lang]||1;
    const rows=ids.map((id,i)=>{
      const row=g.labels[id],code=row[0],ko=row[1],line7=code[0]==='7',change=i>0&&line7&&g.labels[ids[i-1]][0][0]!=='7';
      const exit=i===ids.length-1||(!line7&&g.labels[ids[i+1]][0][0]==='7');
      const label=row[langIndex]||row[2]||ko,loc=values[i],hour=Number(loc.slice(0,2));
      const time=String(hour%24).padStart(2,'0')+loc.slice(2);
      const step=i===0?'boarding':change?'connectLine':exit?'leaving':'';
      return `<li class="${line7?'seven':''}"><span class="rail-code">${esc(code)}</span>
        <span class="stop-label"><b>${esc(label)}</b>${lang!=='ko'?' <small lang="ko">'+esc(ko)+'</small>':''}${step?' <em>'+tr(step)+'</em>':''}</span>
        <span class="stop-clock">${hour>=24?'<small>'+tr('nextDay')+'</small>':''}${time}</span></li>`
    });
    return `<details class="itinerary" ${zoom?'open':''}><summary>${tr('itinerary')}</summary><ol>${rows.join('')}</ol></details>`
  }
  function departure(data,sid,lang,tr){
    const row=data.dest[sid],shop=window.Words.shops[sid?.slice(-2)]?.[0];
    if(!row||!data.returns?.[sid]||!shop)return {label:tr('startPoint'),pt:data.origin,xy:[0,0],name:'연무장길'};
    return {label:esc(shop.split('|')[['ko','en','ja','zh'].indexOf(lang)]),pt:row.pt,xy:row.line.at(-1),
            name:row.cross.slice(0,2).join(' × ')||shop.split('|')[0]};
  }
  function overview(data,key,lang,tr,station,zoom,day,from){
    const g=data.city, target=data.stations[station], isTrain=key==='subway';
    const ids=g.routes[station], transfer=ids.indexOf(47);
    const route=isTrain?ids.map(n=>g.p[n]):[from.xy,g.p[ids.at(-1)]];
    const x=route.map(p=>p[0]),y=route.map(p=>p[1]), cx=(Math.max(...x)+Math.min(...x))/2,cy=(Math.max(...y)+Math.min(...y))/2;
    const h=zoom?308:210, w=360;
    const mag=Math.min(264/Math.max(1200,Math.max(...x)-Math.min(...x)),(h-95)/Math.max(870,Math.max(...y)-Math.min(...y)));
    const project=p=>[Math.round(w/2+(p[0]-cx)*mag),Math.round(h/2+(p[1]-cy)*mag)];
    const chain=(pts,stroke,size,attr='')=>`<polyline points="${pts.map(project).join(' ')}" stroke="${stroke}" stroke-width="${size}" ${attr}/>`;
    const rail=(pts,c)=>chain(pts,'#fffef9',9)+chain(pts,c,3.8,'opacity=".58"')+chain(pts,c,5.6,'pathLength="100" class="trail"');
    const dot=(p,n)=>{
      const [px,py]=project(p),change=n===transfer;
      return `<circle cx="${px}" cy="${py}" r="${change?5.1:3.05}" stroke="${change?'#16263e':n>transfer&&transfer>=0?'#62691c':'#136950'}" stroke-width="${change?2.5:1.5}" fill="#fffdf3"/>`
    };
    const marker=(p,text,fill)=>{
      const [a,b]=project(p);return `<g transform="translate(${a} ${b})"><circle r="12" fill="${fill}" stroke="white" stroke-width="2.3"/>
      <text text-anchor="middle" dy=".35em" fill="white" font-size="13" font-weight="900">${text}</text></g>`
    };
    const q=route.at(-1),start=route[0],label=esc(window.Words.stations[station].split('|')[['ko','en','ja','zh'].indexOf(lang)]);
    const aName=isTrain?tr('start'):from.label;
    const metro=isTrain?(transfer<0?rail(route,'#00785a'):rail(route.slice(0,transfer),'#00785a')+
      chain(route.slice(transfer-1,transfer+1),'#263549',3,'stroke-dasharray="2 4"')+rail(route.slice(transfer),'#737919')):'';
    const hint=isTrain?tr('diagram'):tr('points');
    const svg=`<svg xmlns="http://www.w3.org/2000/svg" class="streetmap city-plan" viewBox="0 0 360 ${h}" role="img" aria-label="A ${aName}, B ${label} · ${hint}">
      <rect width="360" height="${h}" fill="#edebdf"/>
      <g fill="none" stroke-linejoin="round" stroke-linecap="round">
      ${Array.from({length:15},(_,i)=>`<path d="M${i*28} 0v${h}M0 ${i*28}H360" stroke="#dcdbd2" stroke-width=".6"/>`).join('')}
      ${g.rr.map(([k,pts])=>chain(pts,'#a3cce6',k===1?Math.max(14,Math.min(61,701*mag)):Math.max(2,Math.min(9,80*mag)))).join('')}
      ${[g.p.slice(0,43).concat([g.p[0]]),[g.p[10],...g.p.slice(43,47)],g.p.slice(47)].map(pts=>chain(pts,'#fffef7',4.8)+chain(pts,'#a4a99e',1.8)).join('')}
      ${metro}</g>
      ${isTrain?route.map(dot).join(''):''}
      ${marker(start,'A','#17203d')+marker(q,'B','#c2401e')}
    </svg>`;
    // The app-free touch version of the subway-only link can land at the home map.
    // Keep both coordinates in the transit link. The local station list always works offline.
    const desktopTrain=isTrain&&!phoneMap();
    const open=ways(key==='taxi'?'car':'traffic',from.name,from.pt,target[0]+'역',target.slice(1));
    if(desktopTrain)open.kakaomap='https://map.kakao.com/link/by/subway/seoul/'+enc('성수역')+'/'+enc(target[0]+'역');
    const more=isTrain?`<div class="route-extra"><span class="line-id">2</span>${transfer>0?'<span class="line-id seven">7</span>':''}<b>${route.length-(transfer>0?2:1)} ${tr('stationsCount')}</b>
        <button type="button" data-act="access" class="access">${tr('walkStation')} ↗</button></div>`:'';
    return `<section class="map-wrap"><div class="map-tile">${svg}<div class="north">↑ N</div>
     <span class="map-meta">© OpenStreetMap · ODbL</span>${zoom?'':`<button type="button" class="expand-map" data-act="enlarge" aria-label="${tr('zoom')}">⤢</button>`}</div>
     <div class="route-note"><div class="ends"><span>A &nbsp; ${aName}</span><span>B &nbsp; ${label}</span></div>
      ${more}<p class="fine">${hint}</p>
      ${isTrain?stops(g,lang,tr,station,day,zoom):''}
      ${apps(open,tr)}
      <small>${tr('connect')}${phoneMap()?'<br>'+tr('webOption'):''}</small>
      ${zoom?credit:''}</div></section>`
  }
  const credit='<a class="credits" href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors · BBBike · ODbL 1.0 ↗</a>';
  function paint(data,key,lang,tr,station,zoom=false,day='DAY',sid=null){
    const from=departure(data,sid,lang,tr);
    const walk=sid&&key==='subway'&&data.returns?.[sid];
    const d=walk?{...data.dest.subway,...walk,metres:data.dest[sid].back}:data.dest[key];
    if(!d)return '';
    if(station&&data.stations[station]&&data.city?.routes?.[station])return overview(data,key,lang,tr,station,zoom,day,from);
    const {w,h,x,y}=view(d,zoom);
    const last=d.line.at(-1);
    const shopName=window.Words.shops[key?.slice(-2)]?.[0]||'';
    const cross=d.cross.map(v=>street(v,lang)).slice(0,2).join(' × ')||shopName.split('|')[['ko','en','ja','zh'].indexOf(lang)]||shopName.split('|')[0];
    const nearStation=key==='subway';
    const open=ways('walk',from.name,from.pt,nearStation?'성수역 인근':d.cross[0]?d.cross[0]+' 교차로':shopName.split('|')[0],d.pt,
      nearStation?'성수역 인근':shopName.split('|')[['ko','en','ja','zh'].indexOf(lang)]||cross,
      nearStation?'성수역':d.cross.slice(0,2).join(' ')||'성수동');
    const r=w/32;
    const nearPath=(a,b)=>d.line.some(p=>Math.hypot(a-p[0],b-p[1])<r*3);
    const labels=data.labels.filter(([a,b])=>!nearPath(a,b)&&a>x+28&&a<x+w-28&&b>y+15&&b<y+h-14);
    const blocks=data.city?.blocks||'';
    const svg=`<svg class="streetmap" viewBox="${x} ${y} ${w} ${h}" role="img" aria-label="${tr('from')} A, ${esc(cross)} B, ${d.metres} m" xmlns="http://www.w3.org/2000/svg">
      <rect x="${x}" y="${y}" width="${w}" height="${h}" fill="#e6e5db"/>
      <path fill="#ccccbe" transform="translate(1 2.4)" d="${blocks}"/><path fill="#f4f2e8" stroke-width=".75" stroke="#d0d0c4" d="${blocks}"/>
      <g fill="none" stroke-linejoin="round" stroke-linecap="round">
       ${[0,1,2].map(i=>`<path stroke="#c6c5b9" stroke-width="${[3.6,9,14][i]}" d="${data.roads[i]}"/>`).join('')}
       ${[0,1,2].map(i=>`<path stroke="#fffdf8" stroke-width="${[2.5,7.8,12][i]}" d="${data.roads[i]}"/>`).join('')}
      </g>
      <g fill="#66665d" font-weight="700" font-size="${w/35}" text-anchor="middle">${labels.map(([a,b,n,degrees])=>`<text transform="translate(${a} ${b}) rotate(${degrees})">${esc(street(n,lang))}</text>`).join('')}</g>
      <g fill="none" stroke-linecap="round" stroke-linejoin="round">
        <polyline points="${d.line.join(' ')}" stroke="#fff" stroke-width="${w/36}"/>
        <polyline points="${d.line.join(' ')}" stroke="#7195dc" stroke-width="${w/69}"/>
        <polyline class="trail" pathLength="100" points="${d.line.join(' ')}" stroke="#193bd1" stroke-width="${w/55}"/>
      </g>
      ${[d.line[0],last].map(([a,b],i)=>`<g transform="translate(${a} ${b})"><circle r="${r*1.22}" fill="${i?'#d6401a':'#14161e'}" stroke="#fffdf3" stroke-width="${r*.2}"/><text fill="#fff" font-size="${r*1.35}" font-weight="900" text-anchor="middle" dy=".35em">${i?'B':'A'}</text></g>`).join('')}
    </svg>`;
    const steps=d.via.map(([n,length])=>`<li><b>${esc(street(n,lang))||tr('walk')}</b> <span>${length} m</span></li>`).join('');
    return `<section class="map-wrap"><div class="map-tile">${svg}<div class="north">↑ N</div>
    <span class="map-meta">© OpenStreetMap · ODbL</span>
    ${zoom?'':`<button class="expand-map" data-act="enlarge" aria-label="${tr('zoom')}">⤢</button>`}</div>
    <div class="route-note"><div class="map-copy"><b>${tr('walk')} · ${d.metres} m</b>
     <p>A &nbsp; ${from.label}</p><p>B &nbsp; ${esc(cross)}</p></div>
     ${apps(open,tr)}
     <small>${tr(nearStation?'stationHint':'mapHint')}${zoom&&phoneMap()?'<br>'+tr('webOption'):''}</small>${zoom?`<ol class="map-steps">${steps}</ol>${credit}`:''}</div></section>`;
  }
  // The pass is drawn only when asked. The route, sign names, lettering and skyline
  // all come from this page, including when the connection has already dropped.
  async function ticket(d,svg,visit,lang,party){
    const words=window.Words,ko=lang==='ko',i=['ko','en','ja','zh'].indexOf(lang);
    const name=words.shops[visit.sid.slice(-2)][0].split('|');
    const copy=k=>words[k].split('|')[i];
    const paper='#faf6ec',ink='#151c2a',blue='#1939c7';
    const c=document.createElement('canvas');c.width=1080;c.height=1800;
    const p=c.getContext('2d');
    function label(s,x,y,size,max=976,color=ink,weight=800){
      p.font=weight+' '+size+'px "Ink", system-ui, sans-serif';
      // Scale about the anchor. WebKit may drop a time entirely when fillText's maxWidth is exceeded.
      p.save();p.translate(x,y);p.scale(Math.min(1,max/Math.max(1,p.measureText(s).width)),1);
      p.fillStyle=color;p.fillText(s,0,0);p.restore();
    }
    function box(x,y,w,h,color){p.fillStyle=color;p.fillRect(x,y,w,h)}
    function dot(n,y,fill){
      p.fillStyle=fill;p.beginPath();p.arc(80,y,27,0,Math.PI*2);p.fill();
      p.textAlign='center';label(n,80,y+12,34,44,'#fff',900);p.textAlign='left';
    }
    async function image(source){
      const im=new Image();
      im.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(source);
      await im.decode();return im;
    }
    svg.setAttribute('width','984');svg.setAttribute('height','652');
    const style=getComputedStyle(document.body);
    const hero=window.Art.icon('hero').replace('<svg ','<svg width="1080" height="545" ')
      .replace(/var\((--[a-z]+)\)/g,(_,k)=>style.getPropertyValue(k).trim());
    const [route,city]=await Promise.all([
      image(new XMLSerializer().serializeToString(svg)),image(hero).catch(()=>null)
    ]);
    box(0,0,1080,1800,paper);
    box(0,0,1080,449,blue);
    if(city){
      p.save();p.beginPath();p.rect(0,0,1080,449);p.clip();
      p.drawImage(city,0,-38,1080,545);p.restore();
    }
    p.beginPath();p.moveTo(0,450);
    for(let x=0;x<1080;x+=40){p.lineTo(x+20,433);p.lineTo(x+40,450)}
    p.fillStyle=paper;p.fill();
    label('NIGHT RELAY',52,78,44,307,paper,900);
    box(380,47,3,33,'#f7cd65');
    label(copy('demo'),404,76,33,260,'#ffe29a');
    label(name[i],49,187,88,629,paper,900);
    label((ko?'성수':name[0])+'   /   '+copy('person'+party)+'   /   '+copy('walk')+' '+visit.walk+copy('min'),54,253,37,630,paper);
    const date=new Date(visit.deadline*1000+32400000).toISOString().slice(5,10).replace('-','.');
    label(copy('enter'),54,515,36,530);
    label(visit.code,45,646,141,551,blue,900);
    box(628,483,2,166,'#a9a99c');
    label(copy('validUntil'),673,515,36,224);
    label(date,924,515,32,105,'#555c66');
    label(NR.hm(visit.deadline),669,636,94,253,ink,900);
    label('KST',937,635,37,90);
    box(48,692,984,652,'#e6e3da');p.drawImage(route,48,692,984,652);
    const named=window.Words.shops[visit.sid?.slice(-2)]?.[0]?.split('|')||[];
    const roads=d.cross.slice(0,2),local=roads.join(' × ')||named[0]||'',roman=roads.map(n=>street(n,'en')).join(' × ')||named[1]||local;
    dot('A',1412,ink);
    label(copy('startPoint')+(ko?'':'   /   연무장길'),131,1425,38,688);
    p.textAlign='right';label(d.metres+' m',1028,1428,46,181,blue,900);p.textAlign='left';
    dot('B',1493,'#cf3a1d');
    label(ko?local:roman,131,1506,39,900);
    label(ko?roman:local,131,1555,35,900,'#424d60',700);
    box(52,1590,976,2,'#9f9f95');
    label(copy('mapHint'),52,1646,34);
    label(copy('saveHint'),52,1703,34,976,'#a32e16');
    label('© OpenStreetMap contributors   ·   ODbL 1.0   /   openstreetmap.org/copyright',52,1761,24,976,ink,700);
    return c;
  }
  return {paint,ticket,departure,apps};
})();
