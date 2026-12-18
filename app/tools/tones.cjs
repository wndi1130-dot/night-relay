'use strict';
// Chrome color pairs for on-screen text. A solid CSS ancestor is a separate estimate.
// Photos, SVG labels, clipped text and screen reader speech require manual checks.
const clients=new WeakMap();
const flatten=c=>{if(!c||!/^rgba?\(/.test(c))return null;const [r,g,b,a=1]=c.match(/[\d.]+/g).map(Number);return [r,g,b,a]};
const intensity=q=>{const v=q.slice(0,3).map(x=>x/255).map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4);return .2126*v[0]+.7152*v[1]+.0722*v[2]};
const toneReport=async(p,name)=>{
 if(!clients.has(p))clients.set(p,await p.context().newCDPSession(p));
 const cdp=clients.get(p);
 const z=await cdp.send('DOMSnapshot.captureSnapshot',{computedStyles:['color','font-size','font-weight','visibility','opacity','background-color','background-image'],includeBlendedBackgroundColors:true,includeTextColorOpacities:true});
 let observed=0,skipped=0,offenders=[],limits=[],unknown=0,estimated=0;
 const d=z.documents[0],l=d.layout,ns=d.nodes;
 const dict=new Map(l.nodeIndex.map((v,i)=>[v,i]));
 const hier=(n)=>{
   const arr=[];for(let i=0;i<5&&n>0;i++){
    const attr=ns.attributes[n].map(j=>z.strings[j]);
    const k=attr.findIndex((x,i)=>i%2===0&&x==='class'),j=attr.findIndex((x,i)=>i%2===0&&x==='id');
    let s=z.strings[ns.nodeName[n]];
    if(j>=0)s+='#'+attr[j+1];
    if(k>=0&&attr[k+1])s+='.'+String(attr[k+1]).split(/\s+/g).join('.');
    arr.push(s);n=ns.parentIndex[n];
   }return arr.join(' ')
 };
 const occluded=(node)=>{
   let child=node;
   for(let i=ns.parentIndex[node];i>0;child=i,i=ns.parentIndex[i]){
     const keys=ns.attributes[i].filter((_,k)=>k%2===0).map(j=>z.strings[j]);
     if(keys.includes('inert')||keys.includes('hidden'))return true;
     if(z.strings[ns.nodeName[i]]==='DETAILS'&&!keys.includes('open')&&z.strings[ns.nodeName[child]]!=='SUMMARY')return true;
   }
   return false
 };
 const nearestSolid=(node)=>{
    for(let i=node;i>0;i=ns.parentIndex[i]){
      const style=l.styles[dict.get(i)];if(!style)continue;
      const color=flatten(z.strings[style[5]]);
      if(z.strings[style[6]]!=='none'||!color||Number(z.strings[style[4]])<1)return null;
      if(color[3]===1)return color;
      if(color[3]>0)return null;
    }
    return null
 };
 for(let r=0;r<l.nodeIndex.length;r++){
  let n=l.nodeIndex[r];if(ns.nodeType[n]!==3||!z.strings[l.text[r]]?.trim())continue;
  const parent=ns.parentIndex[n],j=dict.get(parent);
  if(j===undefined)continue;
  const who=hier(parent),[x,y,w,h]=l.bounds[r],par=l.styles[j].map(t=>z.strings[t]);
  const ty=y-(d.scrollOffsetY||0),view=p.viewportSize();if(occluded(n)||ty<0||ty+h>view.height||x<0||x+w>view.width){skipped++;continue}
  if(/skip-to|\.sr-only|\.sr\b|^(TSPAN|TEXT|STYLE|SCRIPT|OPTION)\b/i.test(who)||h<=2||w<=1||par[3]!=='visible'||Number(par[4])===0){skipped++;continue}
  const [color,size,weight]=l.styles[r].map(t=>z.strings[t]);
  const fg=flatten(color),opacity=l.textColorOpacities[j]??1;let bg=flatten(z.strings[l.blendedBackgroundColors[j]]);let guess=false;
  if(!bg){bg=nearestSolid(parent);guess=!!bg}
  if(!fg||!bg||bg[3]<.9999||opacity<.001){unknown++;continue}
  const alpha=opacity*fg[3];
  const a=intensity(fg.map((k,i)=>k*alpha+bg[i]*(1-alpha))),b=intensity(bg);
  const ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
  const pts=parseFloat(size)*.75;
  const min=(pts>=18||(+weight>=700&&pts>=14))?3:4.5;
  if(guess)estimated++;else observed++;
  if(ratio<min)offenders.push({who,guess,color,size,weight,opacity,bg:bg.slice(0,3).join(),ratio:+ratio.toFixed(4),min,box:[x,y,w,h].map(v=>Math.round(v))});
  else limits.push(ratio/min)
 }
 return {name,observed,unknown,estimated,skipped,offenders,closest:limits.length?+Math.min(...limits).toFixed(5):null}
};

module.exports=toneReport;
