'use strict';
/* Small, self-contained vector sculptures. No canvas buffer, model viewer, texture download or timer. */
window.Art=(()=>{
  const repeat=(n,fn)=>Array.from({length:n},(_,i)=>fn(i)).join('');
  const path=(d,f,more='')=>`<path d="${d}" fill="${f}" ${more}/>`;
  const oval=(x,y,a,b,f,more='')=>`<ellipse cx="${x}" cy="${y}" rx="${a}" ry="${b}" fill="${f}" ${more}/>`;
  const line=(d,c,w=1)=>path(d,'none',`stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"`);
  const grad=(id,stops,x='1',y='0')=>`<linearGradient id="${id}" x1="0" y1="0" x2="${x}" y2="${y}">${stops.map((c,n)=>`<stop offset="${n/(stops.length-1)}" stop-color="${c}"/>`).join('')}</linearGradient>`;
  const shadow=oval(69,82,49,7,'#202442','opacity=".12"');
  const deep='#19263b',cream='#fff5d8',red='#fa6034';
  let tag=0;
  const wheel=(x,y)=>`<g transform="translate(${x} ${y}) skewY(9)">${oval(1,0,8,10,'#090f1e')+oval(-2,0,7,10,'#29354b')+oval(-2,0,4,6,'#a6b5be')+oval(-3,0,2,3,'#243347')}</g>`;
  function bus(train=false){
    const shell=train?'#15a380':'#2769ca',dark=train?'#047458':'#154197';
    return shadow+`<g class="drives">${path('M8 22L41 11 129 24 131 68 102 84 8 67Z',deep)}
    ${wheel(27,65)}${wheel(83,75)}
    ${path('M6 20Q6 17 12 16L37 9Q43 8 47 9L124 21Q131 22 131 27L101 38Z','#edece0')}
    ${path('M6 21Q6 17 12 18L96 31Q103 32 103 38L103 79L92 77Q89 65 80 65Q73 65 72 74L36 68Q34 58 26 57Q18 56 17 65L6 63Z',shell)}
    ${path('M102 36L131 25 131 70Q130 74 103 81Z',dark)}
    ${path('M7 24L101 38V63L7 47Z',deep)}
    ${repeat(6,i=>path(`M${10+i*15} ${26+2.3*i}l12 1.9v18l-12-2Z`,i%3===2?'#5e8daa':'#36607e'))}
    ${path('M11 27L34 30 24 48 10 46Z M57 34L79 37 66 55 46 52Z','#fff','opacity=".16"')}
    ${path('M7 49L101 65V70L7 54Z',cream)}
    ${path('M43 30L59 33V71L43 68Z','#152236')+line('M51 32V69','#98b2b4',1)}
    ${path('M47 13L65 10 94 15 78 20 47 16Z','#91a4b4')+path('M47 13L62 9 94 14 78 18Z','#fbf8ea')}
    ${path('M103 36L131 26V60L103 71Z','#122538')+path('M105 43L129 34 129 56 105 65Z','#325476')}
    ${path('M124 36L129 34V47L115 61 105 65V59Z','#fff','opacity=".18"')}
    ${path('M104 72L110 70V74L104 76ZM125 64L130 62V66L125 68Z','#fee18e')}
    ${line('M105 79L129 70',cream,1.8)}
    ${line('M90 49L95 50M91 53L96 54M10 60L14 60',cream,1.5)}
    <text x="106" y="43" font-size="7" font-family="monospace" font-weight="bold" fill="#ffe689" transform="rotate(-18 106 43)">${train?'02':'N62'}</text>
    ${train?path('M9 50L101 65V71L8 56Z','#f4f3e5')+path('M10 61L100 76V81L10 66Z',deep)+line('M5 69L106 86 136 74','#48526a',2):''}</g>`;
  }
  function car(){
    return shadow+`<g class="drives">
     ${path('M9 44L36 35 49 20 82 20 98 31 128 43 134 53 131 68 96 83 11 69Z','#fa7c17')}
     ${path('M10 45L32 34 68 37 94 48 124 41 132 47 98 61Z','#ffcb42')}
     ${path('M24 38L45 22 75 25 94 49 65 46Z',deep)+path('M81 25L95 31 111 41 95 48Z','#3b586e')}
     ${line('M49 25L52 43M71 26L73 45','#ffd35e',2)}
     ${path('M44 21L67 15 91 18 79 25Z','#ffcf64')+path('M59 18L62 10H78L81 19Z',cream)}
     <text x="63" y="16" font-size="5.4" font-weight="bold" fill="#1b2334">TAXI</text>
     ${path('M95 61L134 48V58L96 72Z','#152535')+line('M100 64L106 62M126 55L131 53',cream,3)}
     ${line('M96 76L130 64','#d45417',2)}${line('M9 53L88 67','#ffeeb7',3)}
     ${wheel(27,67)}${wheel(76,76)}
     ${line('M45 55L51 56M64 58L68 59','#20273e',2)}</g>`;
  }
  function coffee(id){
    const cup='url(#'+id+'a)',saucer='url(#'+id+'b)';
    return `<defs>${grad(id+'a',['#ffb368','#fa672a','#f14519','#bd341d','#f97938'])}
    ${grad(id+'b',['#82889f','#fcfbec','#c2cfde','#eef4ee'])}</defs>
    ${shadow}${oval(69,71,54,20,'#8791ad')}${oval(69,68,55,20,saucer)}
    ${oval(69,67,46,15,'#e9edf0')}${oval(69,68,35,12,'#b0bace')}
    ${line('M95 35C134 15 127 65 95 56','#bd341d',9)}
    ${line('M96 32C132 15 125 61 95 55','#fb7633',6)}
    ${path('M32 29L36 49Q37 74 67 74Q96 73 100 48L103 29Z',cup)}
    ${oval(67.5,29,35.5,14,'#ff9a4a')+oval(67.5,28,34,13,cream)+oval(67.5,29,31.5,11,'#d89162')+oval(67.5,30.2,30.1,9.6,'#5c2c20')}
    ${oval(66,30,21,7,'#c7783b')}
    ${path('M83 28C77 37 54 39 53 31C52 26 62 25 68 29C63 24 77 21 83 28Z','#fff1ca')}
    ${line('M55 32Q67 28 76 33M60 31Q68 28 67 25','#bd7745',1.4)}
    ${path('M38 41L44 43Q45 61 52 65Q40 62 38 41Z','#ffbc86','opacity=".72"')}
    ${line('M62 70Q76 73 87 66','#bb3118',1.4)}
    <g transform="translate(67 55) rotate(10)" fill="${cream}"><path d="M-9 6V-7H-6L0 2V-7H3V6H0L-6-2V6Z"/><circle cx="7" cy="4" r="2"/></g>
    <g class="steam">${line('M69 19Q62 14 68 9T67 1M78 18Q73 14 77 10','#8c91ab',1.8)}</g>`;
  }
  function grill(id){
    return `<defs>${grad(id,['#222a3e','#536480','#15192d','#41485b'])}</defs>
    ${shadow+path('M22 40H116L105 75Q69 95 33 75Z','url(#'+id+')')}
    ${oval(69,39,52,23,'#293346')+oval(69,36,52,23,'#a7b5b9')+oval(69,36,48,20,'#212737')}
    ${line('M36 65Q69 81 101 65','#fa7840',4)}
    ${repeat(9,i=>{let x=29+i*10,k=18*Math.sqrt(1-((x-69)/47)**2);return line(`M${x-3} ${36-k}l6 ${2*k}`,'#7a8499',2)})}
    <g transform="rotate(-9 65 34)">${path('M30 33L55 20 69 26 65 42 38 46Z','#ad3e22')+path('M30 29L55 17 69 23 65 38 38 42Z','#f78043')+path('M33 31L49 35 66 28 65 32 48 38 34 35Z','#ffe1aa')}
    ${repeat(4,i=>line(`M${37+i*6} ${27-i*2}l6 4`,'#7a3624',1.6))}</g>
    ${path('M67 36L93 28 109 35 96 48 75 46Z','#a13620')+path('M67 32L93 24 109 31 96 44 75 42Z','#ff9961')}
    ${repeat(4,i=>line(`M${77+i*6} ${33-i}l5 5`,'#ae4429',2))}
    ${path('M74 21Q63 13 80 12L90 14Q86 20 74 21Z','#4ca359')}
    ${line('M100 33L132 6M97 30L125 2','#9b5a1b',3)+line('M98 34L131 5M95 31L124 2','#f4b864',1.2)}
    ${repeat(5,i=>oval(49+i*10,72+Math.abs(2-Math.abs(i-2))*1.5,2,2,'#161c2e'))}`;
  }
  function glass(id,zero=false){
    return `<defs>${grad(id,zero?['#f8dd63','#fff3a7','#8fb139','#458748']:['#e73322','#ff9743','#ffc444','#dc4517'])}</defs>
    ${oval(73,85,34,6,'#1f3650','opacity=".13"')}
    ${oval(68,82,23,7,'#93b2c5')+oval(68,80,23,6,'#ddebf1')+oval(68,80,14,4,'#adc6d6')}
    ${line('M68 79V49','#456483',6)+line('M69 79V49','#edf7f5',3)}
    ${path('M33 21L61 57Q68 64 75 57L103 21Z','#a8c3cc')}
    ${path('M39 26L63 54Q68 60 74 53L97 26Z','url(#'+id+')')}
    ${oval(68,21,35,11,'#8fb1c8')+oval(68,20,34,10,cream)+oval(68,22,31,8,zero?'#b6c354':'#ff8038')}
    ${line('M44 31L62 53M97 28L83 45','#fffcea',2)}
    <g transform="rotate(35 97 18)">${oval(97,18,15,16,zero?'#4b9636':'#f89d0e')+oval(96,18,13,14,'#fff0ac')+oval(96,18,11,12,zero?'#cbdf73':'#ffb535')+repeat(4,i=>line('M96 6V30','#fff9cf',1.5).replace('stroke-linecap',`transform="rotate(${i*45} 96 18)" stroke-linecap`))}</g>
    ${line('M45 5L72 30',deep,1.3)+oval(62,23,7,6,zero?'#47a76b':'#a51a2c')+oval(61,20,3,1.5,'#fff4c8')}`;
  }
  function poster(id){
    const sky=`<defs>${grad(id,['#ffbc55','#ff7847','#fa4d42'],'0','1')}
    <pattern id="dots${id}" width="3" height="3" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r=".5" fill="#111646" opacity=".22"/></pattern></defs>`;
    const city=[23,16,27,19,35,14,25,42,34,18,27,25,17,28,36,21,29,40,30,17,24,21,31,43,24,33,18,29,31,34,25,37,22,27,39,25];
    return `<svg class="seoul" viewBox="0 0 420 212" aria-hidden="true" xmlns="http://www.w3.org/2000/svg">${sky}
       <g class="sun">${oval(338,98,61,61,'url(#'+id+')')+oval(338,98,61,61,'url(#dots'+id+')')}</g>
       ${path('M0 165Q55 138 102 157Q160 122 203 142C247 149 262 112 304 119Q339 89 377 128L420 108V217H0Z','var(--hill)')}
       <g fill="var(--tower)" transform="translate(330,25) rotate(-1)">
       <path d="M-2 47H2L5 100H-5ZM-8 34H8L7 44H-7ZM-10 32H10V35H-10ZM-5 27H5L7 32H-7ZM-1 0H1L2 27H-2ZM-2 13H2V15H-2Z"/>
       ${line('M-7 39H7M-5 46H5M0 98V48','var(--glow)',1.3)}
       <circle cx="0" cy="0" r="1.6" fill="#ffb446"/></g>
       ${repeat(city.length,i=>{let x=i*12,h=city[i],y=180-h;return `<g fill="var(--skyline)"><rect x="${x}" y="${y}" width="${8+i%6}" height="${h}"/>
       ${i%3===1?`<path d="M${x+2} ${y}v-4h5v4Z"/>`:''}
       ${i%2?line(`M${x+3} ${y+4}h2m1 5h2m-5 4h2`,'var(--glow)',1.2):''}</g>`})}
       ${path('M0 175H420V218H0Z','var(--river)')}
       ${repeat(12,i=>line(`M${(i*79)%420} ${178+i*2.65}h${24+i%3*21}`,'var(--hint)',1.5))}
       <g class="bridge" transform="translate(-20 155) rotate(2)">${path('M0 0H466V7H0Z','var(--skyline)')+line('M0 0H467','var(--glow)',1.7)}
       ${repeat(6,i=>line(`M${i*85} 7q42 66 85 0M${i*85+42} 7v33M${i*85+18} 7v20M${i*85+67} 7v20`,'var(--skyline)',2.6))}</g>
       <g transform="translate(241 134) rotate(2)"><g class="night-train">${repeat(4,i=>`<g transform="translate(${-i*52} 0)"><path d="M0 14V6Q1 2 6 2H45Q51 3 51 11V14Z" fill="${cream}"/><path d="M0 13H51V15H0Z" fill="#fa5d2f"/>
       ${repeat(6,j=>`<rect x="${2+j*8}" y="5" width="6" height="5" rx="1" fill="#233967"/>`)}<path d="M13 2V0H36V2" fill="#c7d6db"/></g>`)}</g></g>
       ${line('M373 17h7m-3.5-3.5v7M278 53h4m-2-2v4M396 100h6m-3-3v6','var(--glow)',1.3)}
      </svg>`;
  }
  function icon(k,art,shop){
    const id='object'+(++tag);
    if(k==='hero')return poster(id);
    const body=({cafe:()=>coffee(id),grill:()=>grill(id),bar:()=>glass(id),zero:()=>glass(id,true),
      bus:()=>bus(false),taxi:car,subway:()=>bus(true),move:()=>bus(false)})[k];
    if(!body)return '';
    if(art){
      const dishes={DEST_03:'parfait',DEST_07:'gelato',DEST_11:'hearth',DEST_12:'highball',DEST_13:'stein',DEST_15:'pastry'};
      const key=dishes[shop]||(k==='move'?'bus':k==='bar'?'stein':k);   // the drinks tile uses the clay stein: same 3D family as cup and grill
      const src=art[key]?'data:image/webp;base64,'+art[key]:'/static/art/'+key+'.webp';
      const movement=['bus','subway','taxi'].includes(key)?'drives':'still';
      return `<img class="sculpture ${movement} object-${k}" width="210" height="144" src="${src}" alt="" aria-hidden="true" draggable="false" data-fallback="${k}">`;
    }
    return `<svg xmlns="http://www.w3.org/2000/svg" class="object-${k}" viewBox="0 0 140 96" aria-hidden="true">${body()}</svg>`;
  }
  return {icon};
})();
