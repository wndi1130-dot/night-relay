import {$,paperReader} from './common.js';
const image=$('code-img'),print=$('print'),read=paperReader(image,$('printed-address'),print);
print.onclick=async()=>{
  const before=image.getAttribute('src');
  if(await read()&&!print.disabled&&before===image.getAttribute('src'))window.print();
};
document.addEventListener('visibilitychange',()=>{if(!document.hidden)read()});
addEventListener('pageshow',read);
setInterval(()=>{if(!document.hidden)read()},2800);
read();
