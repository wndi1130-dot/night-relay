'use strict';
// Public display labels only. No browser, network, credential or live service required.
const test=require('node:test'),assert=require('node:assert/strict');
const {publicTimes}=require('./observe.cjs');
const day='2026-12-16 00:03:35 기준';
test('midnight on the public map has one or two hour digits',()=>{
  for(const label of ['*0:00 기준','*00:00 기준','  0:00 기준 ']){
    assert.deepEqual(publicTimes(day,label),{ppltn_time:'2026-12-16 00:00',retrieved_at:'2026-12-16 00:03:35'});
  }
});
test('24 hours keep minutes and retain the source hour, including early morning',()=>{
  for(let i=0;i<24;i++)for(const j of ['00','01','31','59']){
    const h=String(i).padStart(2,'0');
    for(const hour of [h,String(i)])assert.equal(publicTimes('2026-12-16 '+h+':59:48 기준','*'+hour+':'+j+' 기준').ppltn_time,'2026-12-16 '+h+':'+j);
  }
});
test('do not turn an 11:00 label into 23:00 or reset the source clock on refresh',()=>{
  assert.equal(publicTimes('2026-12-15 23:03:16 기준','*11:00 기준').ppltn_time,'2026-12-15 11:00');
  assert.equal(publicTimes('2026-12-15 21:20:23 기준','*21:00 기준').ppltn_time,'2026-12-15 21:00');
});
test('a 23-hour reading seen just after midnight is from the prior day',()=>{
  assert.equal(publicTimes(day,'*23:59 기준').ppltn_time,'2026-12-15 23:59');
  assert.equal(publicTimes('2027-01-01 00:01:00 기준','23:54 기준').ppltn_time,'2026-12-31 23:54');
  assert.equal(publicTimes('2024-03-01 00:04:10 기준','23:49 기준').ppltn_time,'2024-02-29 23:49');
});
test('reject malformed, ambiguous and out-of-range labels',()=>{
  for(const field of ['0:00','*24:00 기준','*13:66 기준','*000:00 기준','*0:0 기준','*23:5 기준','*오후 11:00 기준','11:00 12:00 기준','*25:05 기준','*100:00 기준','-1:00 기준','*12:00 기준 예상','']){
    assert.throws(()=>publicTimes(day,field),/UNCONFIRMED/);
  }
  for(const s of ['2026-02-29 00:10:00 기준','2026-12-16 24:01:23 기준','2026-02-02 24:01:23 기준','2026-12-15 12:04:60 기준','오전 04:51:42 기준','']){
    assert.throws(()=>publicTimes(s,'*0:00 기준'),/UNCONFIRMED/);
  }
});
