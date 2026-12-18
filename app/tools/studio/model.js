/* NIGHT RELAY — original parametric tabletop ornaments, built for the four menu choices. */
import * as T from 'three';
import {RoundedBoxGeometry} from 'three/addons/geometries/RoundedBoxGeometry.js';
import {RoomEnvironment} from 'three/addons/environments/RoomEnvironment.js';
const render=new T.WebGLRenderer({antialias:true,alpha:true,preserveDrawingBuffer:true});
render.setSize(1120,768,false);render.setClearColor(0,0);render.outputColorSpace=T.SRGBColorSpace;
render.toneMapping=T.NeutralToneMapping;render.toneMappingExposure=1.05;
render.shadowMap.enabled=true;render.shadowMap.type=T.PCFSoftShadowMap;
const pmrem=new T.PMREMGenerator(render), room=new RoomEnvironment();
const environment=pmrem.fromScene(room,.042).texture;room.dispose();
const PI=Math.PI,half=PI/2, tau=PI*2;
const bone=0xfff6d7, white=0xfffcf6, carbon=0x17203a, blue=0x1441dc, ink=0x10162d,steel=0x9ba8bd,night=0x1c3654,orange=0xf24a0e,gold=0xffb207;
const glint=0xcceafe;
const matt=(color,roughness=.56,metalness=.03,o={})=>new T.MeshStandardMaterial({color,roughness,metalness,...o});
const paint=(color,r=.24)=>new T.MeshPhysicalMaterial({color,roughness:r,metalness:.04,clearcoat:.54,clearcoatRoughness:.25});
const matte=col=>matt(col,.75);
const metal=col=>matt(col,.24,.77);
const steelM=metal(0xd3d9e1),metalDeep=metal(0x525b75),tyre=matt(0x181723,.72),windowM=paint(0x203853,.18);
const glow=(c,k=.3)=>matt(c,.31,.08,{emissive:new T.Color(c),emissiveIntensity:k});
let world,obj,ref;
const V=(...v)=>new T.Vector3(...v);
function group(p,x=0,y=0,z=0){const node=new T.Group();p.add(node);node.position.set(x,y,z);return node}
function mesh(p,geo,mat,x=0,y=0,z=0){
  const m=new T.Mesh(geo,mat.isMaterial?mat:matt(mat));p.add(m);m.position.set(x,y,z);
  m.castShadow=m.receiveShadow=true;return m
}
function box(p,x,y,z,w,h,d,r,m){return mesh(p,r?new RoundedBoxGeometry(w,h,d,4,r):new T.BoxGeometry(w,h,d),m,x,y,z)}
function oval(p,x,y,z,w,h,d,m){const a=mesh(p,new T.SphereGeometry(1,48,28),m,x,y,z);a.scale.set(w,h,d);return a}
function cylinder(p,x,y,z,r1,r2,h,m,n=56){return mesh(p,new T.CylinderGeometry(r1,r2,h,n),m,x,y,z)}
function lathe(p,profile,m,x=0,y=0,z=0){return mesh(p,new T.LatheGeometry(profile.map(q=>new T.Vector2(...q)),96),m,x,y,z)}
function torus(p,x,y,z,r,t,m,ax='y'){
  const a=mesh(p,new T.TorusGeometry(r,t,20,96),m,x,y,z);if(ax==='y')a.rotation.x=half;if(ax==='x')a.rotation.y=half;return a
}
function stick(p,a,b,r,m){
 const u=V(...a),v=V(...b);const t=cylinder(p,...v.clone().lerp(u,.5).toArray(),r,r,v.distanceTo(u),m,18);
 t.quaternion.setFromUnitVectors(V(0,1,0),v.sub(u).normalize());return t
}
function thread(p,points,r,m,loop=false){
 const spl=new T.CatmullRomCurve3(points.map(q=>V(...q)),loop,'centripetal');
 return mesh(p,new T.TubeGeometry(spl,64,r,12,loop),m)
}
function decal(p,word,x,y,z,w,h,c,back=null,axis='z'){
 const canvas=document.createElement('canvas');canvas.width=720;canvas.height=256;
 const ctx=canvas.getContext('2d');
 if(back){ctx.fillStyle=back;ctx.fillRect(0,0,720,256)}
 ctx.fillStyle=c;ctx.font=word==='N.'?'bold 275px Arial, sans-serif':'900 247px Arial, sans-serif';ctx.textAlign='center';ctx.textBaseline='middle';ctx.fillText(word,360,147,704);
 const map=new T.CanvasTexture(canvas);map.colorSpace=T.SRGBColorSpace;map.anisotropy=8;
 const m=mesh(p,new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({map,transparent:true,depthWrite:false,toneMapped:false}),x,y,z);
 if(axis==='x')m.rotation.y=half;
 m.castShadow=m.receiveShadow=false;return m
}
function ambient(p,x,z,w,d,opacity,y=.002){
 const canvas=document.createElement('canvas');canvas.width=canvas.height=256;
 const ctx=canvas.getContext('2d'),gradient=ctx.createRadialGradient(128,128,0,128,128,128);
 for(const [t,a] of [[0,1],[.39,.83],[.66,.44],[.84,.12],[1,0]])gradient.addColorStop(t,'rgba(24,19,55,'+a+')');
 ctx.fillStyle=gradient;ctx.fillRect(0,0,256,256);
 const map=new T.CanvasTexture(canvas),m=mesh(p,new T.PlaneGeometry(w,d),new T.MeshBasicMaterial({transparent:true,map,opacity,depthWrite:false}),x,y,z);
 m.rotation.x=-half;m.castShadow=m.receiveShadow=false
}
function body(){
  world=new T.Scene();world.environment=environment;world.environmentIntensity=.59;
  obj=group(world);ref=group(world);
  const key=new T.DirectionalLight(0xffedda,2.3);key.position.set(-3,7,5);key.castShadow=true;
  Object.assign(key.shadow.camera,{near:.3,far:24,left:-4,right:4,top:4,bottom:-4});
  key.shadow.mapSize.set(1536,1536);key.shadow.normalBias=.008;key.shadow.bias=-.00015;
  world.add(key);
  const edge=new T.DirectionalLight(0xb6d7ff,1.75);edge.position.set(2,4,-5);world.add(edge);
  const warm=new T.DirectionalLight(0xfff0e7,.38);warm.position.set(4,1,3);world.add(warm);
  world.add(new T.HemisphereLight(0xf8f5ff,0xe1b18a,.78));
}
function cup(){
 const porcelain=paint(0xff5816),porcelain2=paint(0xdfe7fa),edge=paint(0xfcb47d);
 const base=group(obj);
 cylinder(base,0,.065,0,.97,.93,.087,steelM);
 lathe(base,[[0,.054],[.88,.053],[1.06,.065],[1.26,.11],[1.48,.18],[1.55,.22],[1.57,.258],[1.55,.3],[1.49,.306],[1.35,.275],[1.2,.214],[.99,.167],[.71,.165],[0,.165]],porcelain2);
 torus(base,0,.284,0,1.357,.017,paint(0x193eb3));
 const coff=group(base,-.032,.16,0);
 lathe(coff,[[0,0],[.5,0],[.62,.043],[.7,.14],[.804,.23],[.898,.44],[.969,.77],[.985,1.075],[.99,1.21],[.978,1.257],[.948,1.269],[.922,1.252],[.91,1.23],[.932,1.06],[.85,.43],[0,.14]],porcelain);
 torus(coff,0,1.247,0,.94,.032,paint(bone));
 cylinder(coff,0,1.17,0,.924,.92,.143,porcelain2);
 cylinder(coff,0,1.226,0,.894,.89,.034,matt(0x74311a,.32));torus(coff,0,1.241,0,.827,.041,paint(0xeb9e51));
 oval(coff,0,1.246,0,.798,.02,.80,matt(0xb95b1e,.33));
 const art=group(coff,0,1.266,0);art.rotation.y=.08;
 for(let i=0;i<4;i++){
   for(let side of [-1,1]){
     const drop=oval(art,side*(.184-.017*i),.001+i*.004,-.28+.175*i,.275-i*.033,.012,.15-i*.016,paint(0xffe7b0));drop.rotation.y=side*(-.53+.08*i)
   }
 }
 thread(art,[[.024,.014,-.555],[-.003,.029,-.16],[0,.033,.3],[.14,.027,.585]],.034,bone);
 let handle=group(coff);handle.rotation.y=-.45;
 thread(handle,[[.90,1.023,0],[1.30,1.107,0],[1.474,.93,0],[1.447,.66,0],[1.22,.418,0],[.82,.35,0]],.107,porcelain);
 const badge=group(coff);badge.rotation.y=.30;
 const nd=decal(badge,'N.',0,.778,.989,.864,.482,'#fff6da');nd.rotation.x=.153;
 for(let j of [-1,1]){const shadow=group(coff);shadow.rotation.y=.32+j*.9;}
 ambient(ref,0,.04,3.82,3.76,.27);ambient(ref,0,.11,2.9,2.73,.22);
 return [4.6,5.55,9,.912,0]
}
function grill(){
 const enamel=paint(0x17233e,.27), copper=paint(0xec510d),cherry=paint(0xcd2f17);
 for(const [x,z] of [[-.64,.55],[.69,.54],[0,-.79]]){
   stick(obj,[x*1.21,.059,z*1.21],[x,.61,z],.085,metalDeep);
   oval(obj,x*1.21,.089,z*1.21,.136,.078,.136,tyre)
 }
 lathe(obj,[[0,.16],[.65,.16],[.96,.23],[1.143,.44],[1.25,.825],[1.29,1.155],[1.26,1.17],[1.19,1.15],[.82,.37],[0,.36]],enamel);
 torus(obj,0,.409,0,1.116,.061,copper);
 torus(obj,0,1.142,0,1.306,.078,steelM);
 for(const side of [-1,1]){
  thread(obj,[[side*1.235,.89,-.30],[side*1.56,.941,-.31],[side*1.616,.947,.25],[side*1.246,.89,.3]],.074,enamel)
 }
 for(let i=-2;i<=2;i++){
   const t=i*.267+.37;oval(obj,1.213*Math.sin(t),.669,1.213*Math.cos(t),.11,.108,.11,matte(0x0a101a));
 }
 cylinder(obj,0,1.001,0,1.23,1.2,.08,glow(0xc43a11,.34));
 for(let i=0;i<20;i++){
  let a=i*2.39996,rad=.93*Math.sqrt((i+1)/20);let coal=box(obj,Math.cos(a)*rad,1.049,Math.sin(a)*rad,.382,.168,.361,.056,i%3===0?glow(0xff5910,.45):0x312937);coal.rotation.y=i*.725;
 }
 for(let i=-6;i<=6;i++){
   let x=i*.18,z=Math.sqrt(1.248**2-x*x);stick(obj,[x,1.194,-z],[x,1.194,z],.034,steelM)
 }
 for(let z of [-.7,.7])stick(obj,[-1.024,1.142,z],[1.024,1.142,z],.032,metalDeep);
 const pork=(x,z,ry,s)=>{
   let k=group(obj,x,1.326,z);k.rotation.y=ry;k.scale.set(s,1,s);
   box(k,0,-.013,0,.786,.207,.968,.104,paint(0xb13515));
   box(k,0,.045,0,.799,.12,.954,.059,matt(0xf48b41,.47));
   thread(k,[[-.275,.105,-.401],[-.29,.108,-.12],[-.2,.106,.11],[-.252,.102,.387]],.048,0xffdfa2);
   thread(k,[[.19,.107,-.399],[.242,.105,-.171],[.21,.107,.303]],.021,0xffc389);
   for(let i=0;i<4;i++)stick(k,[-.206,.11,-.322+.181*i],[.331,.11,-.195+.185*i],.024,0x7f2f17);
 };
 pork(-.484,.046,-.24,1.09);pork(.468,.33,.25,.91);
 const green=group(obj,.221,1.32,-.598);green.rotation.y=.468;
 for(let i=0;i<3;i++){
   const t=cylinder(green,i*.309-.225,0,0,.11,.107,.311,i===0?0xb9d444:i===1?0x76a72d:0x2c8d41,16);t.rotation.z=half
 }
 oval(obj,-.59,1.384,-.782,.204,.204,.204,cherry);
 thread(obj,[[-.677,1.55,-.815],[-.56,1.592,-.772],[-.413,1.571,-.83]],.028,0x1a6329);
 for(let i=0;i<2;i++){
  const a=[.656+.063*i,1.503-i*.036,.278+i*.089],b=[1.815+.23*i,2.38-i*.03,-.783+.169*i];
  stick(obj,a,b,.041,paint(0xe69842));
  const part=f=>a.map((v,j)=>v+(b[j]-v)*f);
  stick(obj,part(.77),b,.046,paint(0xc13020));stick(obj,part(.78),part(.819),.047,0xf4dbab)
 }
 ambient(ref,0,.04,3.72,3.41,.37);
 return [3.85,6.93,9,.924,0]
}
function glass(zero){
 const ice=paint(0xe1f5ff),rim=paint(0xa1c3d6),teal=paint(0x477998);
 const main=zero?0x4caf4b:0xff5109, secondary=zero?0xb2d72d:0xffa317;
 const base=group(obj), emerald=paint(main,.19);
 cylinder(base,0,.091,0,.585,.604,.131,rim);torus(base,0,.105,0,.592,.029,ice);
 cylinder(base,0,.148,0,.464,.54,.043,ice);
 cylinder(base,0,.658,0,.085,.089,.97,teal);
 cylinder(base,-.018,.676,.026,.078,.079,.994,ice);
 oval(base,0,1.158,0,.164,.117,.173,rim);
 lathe(base,[[.056,1.115],[.166,1.137],[.367,1.311],[.834,1.908],[1.105,2.234],[1.098,2.303],[1.03,2.267],[.12,1.18]],matt(0xa4cfeb,.165,.03,{transparent:true,opacity:.33,depthWrite:false}));
 lathe(base,[[.126,1.154],[.309,1.301],[.85,1.967],[.971,2.111],[.918,2.126],[.107,1.175]],emerald,0,.042,0);
 lathe(base,[[.135,1.174],[.32,1.329],[.834,1.911],[1.017,2.15],[1.01,2.19],[.106,1.18]],emerald);
 torus(base,0,2.279,0,1.099,.035,ice);
 cylinder(base,0,2.194,0,1.006,1.001,.027,paint(main));
 oval(base,0,2.208,0,.91,.016,.916,paint(secondary));
 const reflect=group(base);reflect.rotation.y=-.38;thread(reflect,[[0,1.411,.409],[0,1.756,.734],[0,2.07,.99]],.029,0xffedc6);
 const lemon=group(base,.722,2.37,-.508);lemon.rotation.y=-.075;lemon.rotation.x=-.17;lemon.rotation.z=-.27;
 const wheel=cylinder(lemon,0,0,0,.534,.534,.136,paint(zero?0x65be21:0xff970b));wheel.rotation.x=half;
 const flesh=cylinder(lemon,0,0,.078,.469,.469,.045,matt(zero?0xb8e861:0xffba2d,.312));flesh.rotation.x=half;
 torus(lemon,0,0,.101,.452,.023,bone,'z');
 for(let j=0;j<8;j++){
    const u=j*PI/4;stick(lemon,[0,0,.102],[Math.sin(u)*.435,Math.cos(u)*.435,.102],.014,bone)
 }
 oval(lemon,0,0,.107,.044,.044,.027,bone);
 stick(base,[-1.165,2.962,.05],[.155,2.084,.139],.026,metalDeep);
 oval(base,-.333,2.37,.153,.244,.241,.248,paint(zero?0x3e8c28:0xca0e26));
 thread(base,[[-.344,2.57,.156],[-.41,2.741,.03],[-.498,2.797,.005]],.022,paint(0x344714));
 ambient(ref,0,.09,2.09,1.74,.34);return [3.2,3.81,8.4,.916,0]
}
function wheel(x,y,z,r){
 const a=group(obj,x,y,z);const sign=Math.sign(z);
 const turn=(h,d,m,dep)=>{let w=cylinder(a,0,0,dep*sign,h,h,d,m);w.rotation.x=half;return w};
 turn(r,.212,tyre,0);turn(r*.683,.035,ink,.107);
 turn(r*.568,.043,steelM,.125);turn(r*.346,.041,metalDeep,.14);turn(r*.177,.06,steelM,.162);
 torus(a,0,0,sign*.071,r*.836,r*.142,tyre,'z');
 for(let i=0;i<6;i++)oval(a,Math.cos(i*PI/3)*r*.438,Math.sin(i*PI/3)*r*.438,sign*.147,.021,.021,.013,ink);
}
function coach(train=false){
 const livery=paint(train?0x03946a:0x165de2),hull=paint(train?0xd1dbe4:0x0b47c5),face=train?0x128e69:0x1442b7;
 const side=group(obj),nose=group(obj,1.967,0,0);
 box(obj,0,.424,0,3.881,.56,1.363,.095,ink);
 box(obj,0,1.25,0,4,1.918,1.531,.189,hull);
 box(obj,-.03,1.477,0,3.992,1.227,1.568,.138,paint(0x111d39));
 box(obj,0,2.126,0,3.954,.278,1.544,.128,paint(train?0xcfd3db:0xfaf9ed));
 box(obj,-.335,2.317,0,1.77,.171,.89,.073,paint(0xdde2e7));
 for(let x of [-.838,.16]){
  cylinder(obj,x,2.405,0,.282,.278,.042,0x7e94a9);
  for(let i=-2;i<=2;i++)stick(obj,[x-.18,2.438,i*.075],[x+.18,2.438,i*.075],.015,0xb9c8d0);
 }
 for(let s of [-1,1]){
   box(obj,-.02,.905,.771*s,3.807,.212,.023,.009,train?livery:bone);
   for(let x of [-1.583,-1.036,-.46,.119,.711,1.396]){
    const d=!train&&x<-.4?.486:train?.47:.504;
    box(side,x,1.517,.786*s,d,.796,.04,.019,windowM);
    box(side,x+.026,1.775,.81*s,d-.12,.036,.019,.008,0x5a7993);
   }
   for(let x of train?[-1.458,1.22]:[-.478,1.339]){
     box(side,x,1.152,.79*s,.544,1.505,.052,.02,train?hull:0x152136);
     for(let u of [-1,1]){
       box(side,x+u*.124,1.431,.824*s,.198,.907,.026,.012,windowM);
       box(side,x+u*.124,.635,.824*s,.195,.362,.021,.008,train?hull:0x244a73);
     }
     box(side,x,1.142,.84*s,.025,1.464,.021,.01,steelM)
   }
   if(!train){
    for(let n=0;n<3;n++)box(obj,-1.71,.42+n*.082,.773*s,.327,.034,.027,.009,ink);
    wheel(-1.192,.326,.728*s,.337);wheel(.832,.326,.727*s,.337)
   }
 }
 if(train){
  box(obj,0,.285,0,3.858,.187,1.466,.057,0x586074);
  for(let s of [-1,1]){
    box(obj,0,.054,s*.577,4.337,.068,.107,.031,steelM);
    for(let x of [-1.3,-.88,.92,1.342])wheel(x,.22,s*.553,.189)
  }
 }
 box(nose,.028,1.496,0,.112,1.113,1.399,.052,paint(ink));
 box(nose,.081,1.326,0,.025,.612,1.269,.011,windowM);
 box(nose,.081,1.837,0,.03,.264,1.004,.013,0x0f1820);
 decal(nose,train?'02':'N62',.102,1.844,.004,train?.471:.618,.252,train?'#50ffe0':'#ffd04a',null,'x');
 if(!train)decal(side,'N62',-1.273,.927,.794,.612,.187,'#13223d');
 else decal(side,'02',-.029,.907,.804,.378,.188,'#ffffff');
 box(nose,.043,.804,0,.057,.15,1.397,.024,train?livery:bone);
 box(nose,.037,.406,0,.048,.15,1.341,.021,carbon);
 box(nose,.08,.443,0,.035,.143,.464,.013,paint(gold));
 for(let z of [-.51,.51]){
   box(nose,.048,.618,z,.057,.159,.254,.017,glow(0xffeca2,.29));
   box(nose,.045,.609,z*1.278,.05,.152,.064,.013,glow(0xef692a,.43));
   if(!train){
    stick(nose,[-.036,1.848,z*1.321],[.195,1.817,z*1.869],.024,tyre);
    box(nose,.211,1.724,z*1.9,.084,.285,.113,.041,carbon)
   }
 }
 const wiper=stick(nose,[.099,1.067,-.477],[.099,1.27,.292],.017,ink);
 ambient(ref,0,.03,5.451,2.394,.38);ambient(ref,0,.092,4.761,2.044,.29);
 return [5.51,4.244,9.3,.922,0]
}
function taxi(){
 const paintY=paint(0xff9f08),day=paint(0xffc118),dark=paint(0x17243c),rubber=matte(0x191c28);
 box(obj,0,.571,0,4,.793,1.706,.25,paintY);
 box(obj,-.192,.883,0,2.465,.274,1.457,.104,dark);
 // Hand-cut front and rear pillars hold the domed roof.
 const s=new T.Shape();s.moveTo(-1.41,.853);s.lineTo(-1.356,1.016);s.quadraticCurveTo(-1.12,1.537,-.802,1.619);
 s.lineTo(.317,1.619);s.quadraticCurveTo(.548,1.616,.699,1.454);s.lineTo(1.248,.895);s.closePath();
 const pane=mesh(obj,new T.ExtrudeGeometry(s,{depth:1.3,bevelSize:.067,bevelThickness:.089,bevelSegments:5,curveSegments:16}),windowM,0,0,-.65);
 box(obj,-.29,1.63,0,1.575,.129,1.367,.061,day);
 box(obj,-.291,1.806,0,.612,.264,.426,.058,paint(bone));
 decal(obj,'TAXI',-.295,1.813,.218,.525,.183,'#10152c');
 for(const side of [-1,1]){
  const f=.749*side;
  stick(obj,[-1.384,.849,f],[-.93,1.628,f],.042,paintY);
  stick(obj,[.503,1.611,f],[1.226,.889,f],.043,paintY);
  stick(obj,[-.227,.886,f],[-.277,1.622,f],.051,paintY);
  box(obj,-.027,.916,f,.018+2.896,.115,.117,.048,day);
  box(obj,.027,.517,.851*side,3.35,.076,.049,.016,day);
  box(obj,.871,1.03,.851*side,.281,.131,.196,.061,paintY);
  for(let x of [-1.236,1.172])wheel(x,.373,.827*side,.382);
  for(let x of [-.803,-.063])box(obj,x,.807,.857*side,.224,.055,.035,.013,ink);
  for(let j=-3;j<=3;j++)for(let k=0;k<2;k++)if((j+k)%2===0)box(obj,.117*j-.05,.555+.105*k,.883*side,.117,.101,.018,.002,ink)
 }
 box(obj,1.488,.907,0,.873,.168,1.48,.079,day);
 box(obj,1.98,.597,0,.067,.335,1.399,.032,rubber);
 for(let z of [-.53,.53]){
   box(obj,2.019,.667,z,.081,.164,.333,.037,glow(0xffefbb));
   box(obj,2.037,.447,z,.058,.054,.191,.022,glow(0xff740c));
 }
 box(obj,2.037,.49,0,.046,.155,.432,.019,bone);
 box(obj,1.98,.347,0,.09,.079,1.372,.037,ink);
 ambient(ref,0,.03,5.464,2.687,.35);ambient(ref,0,.092,4.25,2.04,.29);
 return [5.95,4.193,9.5,.9]
}
function bell(){
 cylinder(obj,0,.112,0,1.52,1.45,.17,paint(0x13302e));
 cylinder(obj,0,.235,0,1.48,1.5,.13,0x244441);
 torus(obj,0,.354,0,1.283,.094,paint(0xffc52c));
 const points=[[0,.3],[1.24,.335]];
 for(let j=0;j<=34;j++)points.push([1.24*Math.cos(j/34*half),.43+Math.sin(j/34*half)*1.24]);
 lathe(obj,points,paint(0xff9d0f,.18));
 cylinder(obj,0,1.736,0,.111,.115,.26,metalDeep);
 cylinder(obj,0,1.941,0,.33,.305,.171,steelM);torus(obj,0,1.945,0,.307,.075,steelM);
 oval(obj,0,2.012,0,.298,.056,.291,paint(0x264032));
 ambient(ref,0,.028,3.95,3.791,.391);
 return [2.0,3.148,9,.889,0]
}
window.buildArt=async name=>{
 body();
 const [x,y,z,fill]=({cafe:cup,grill,bar:()=>glass(false),zero:()=>glass(true),bus:()=>coach(false),subway:()=>coach(true),taxi,bell})[name]();
 const cam=new T.OrthographicCamera(-1,1,1,-1,.1,97);
 cam.position.set(x,y,z);cam.lookAt(0,0,0);cam.updateMatrixWorld(true);world.updateMatrixWorld(true);
 const bounds=new T.Box3().makeEmpty();const t=V(0,0,0);
 obj.traverse(m=>{
    if(!m.isMesh)return;
    const mat=new T.Matrix4().multiplyMatrices(cam.matrixWorldInverse,m.matrixWorld);
    const a=m.geometry.attributes.position;
    for(let i=0;i<a.count;i++)bounds.expandByPoint(t.fromBufferAttribute(a,i).applyMatrix4(mat))
 });
 const c=bounds.getCenter(V(0,0,0)),s=bounds.getSize(V(0,0,0));const rad=Math.max(s.x/(1120/768),s.y)/(fill*2);
 cam.left=c.x-rad*(1120/768);cam.right=c.x+rad*(1120/768);
 cam.top=c.y+rad*.969;cam.bottom=c.y-rad*1.031;cam.updateProjectionMatrix();
 render.render(world,cam);
 const out=(w,h,q)=>{
  const canv=document.createElement('canvas');canv.width=w;canv.height=h;
  const pen=canv.getContext('2d');pen.imageSmoothingQuality='high';pen.drawImage(render.domElement,0,0,w,h);
  const pixels=pen.getImageData(0,0,w,h),bytes=pixels.data;
  for(let i=3;i<bytes.length;i+=4){
    const x=((i-3)/4)%w,y=Math.floor((i-3)/4/w);
    const fall=Math.min(1,Math.max(0,(h-1-y)/(h*.07)),Math.max(0,x/(w*.035)),Math.max(0,(w-1-x)/(w*.035)));
    if(bytes[i]<234)bytes[i]=Math.round(bytes[i]*fall/(w<300?12:3))*(w<300?12:3);
    else if(w<300)bytes[i]=Math.round(bytes[i]/5)*5;
  }pen.putImageData(pixels,0,0);
  return canv.toDataURL('image/webp',q)
 };
 const poster=out(840,576,.967),small=out(210,144,.833);
 const tile=document.createElement('div');tile.innerHTML='<img src="'+poster+'"><b>NR &nbsp; / &nbsp; '+name.toUpperCase()+'</b>';document.body.appendChild(tile);
 obj.traverse(m=>{if(m.isMesh)m.geometry.dispose()});
 return {poster,small}
};
