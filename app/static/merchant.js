import {$,api,bindLive,watch} from './common.js';
import {act,setQueue,liveClock,listEvents} from './tickets.js';
const store=document.body.dataset.store;
const refresh=bindLive(async()=>{
 const state=await api('/api/ops/state');
 setQueue(state,store);listEvents(state.events.filter(r=>r.store===store));
});
$('store-list').onchange=e=>location.href='/merchant/'+e.target.value;
watch(async(a,r)=>{try{await act(a,r)}finally{await refresh()}});
liveClock();
