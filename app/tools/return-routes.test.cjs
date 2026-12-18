'use strict';
// node --test app/tools/return-routes.test.cjs
// Optionally set NR_PUBLIC_STREETS to the cached output of build_streets.py.
const test=require('node:test'), assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const data=JSON.parse(fs.readFileSync(process.env.NR_TEST_ATLAS||path.join(__dirname,'../static/atlas.json'),'utf8'));
const keys=Object.keys(data.dest).filter(s=>s.startsWith('DEST_'));
test('a directed, independently measured path from every venue to the station approach',()=>{
  assert.equal(keys.length,8);
  assert.deepEqual(Object.keys(data.returns||{}).sort(),[...keys].sort());
  const station=data.dest.subway.line.at(-1);
  for(const sid of keys){
    const original=data.dest[sid], {line,via}=data.returns[sid];
    assert.deepEqual(line[0],original.line.at(-1),sid);
    assert.deepEqual(line.at(-1),station,sid);
    assert.notDeepEqual(line[0],[0,0],sid);
    assert.ok(via.length&&line.length>1);
    let length=0;
    for(let i=1;i<line.length;i++)length+=Math.hypot(line[i][0]-line[i-1][0],line[i][1]-line[i-1][1]);
    assert.ok(Math.abs(original.back-length)<4,sid+' metres');
    assert.ok(Math.abs(via.reduce((s,[name,m])=>s+m,0)-original.back)<=Math.ceil(via.length/2));
  }
  assert.equal(data.dest.DEST_03.back,357);assert.equal(data.dest.DEST_07.back,228);
});
if(process.env.NR_PUBLIC_STREETS)test('every return segment exists in the archived Seongsu street graph',()=>{
  const graph=JSON.parse(fs.readFileSync(process.env.NR_PUBLIC_STREETS,'utf8'));
  const seen=new Set(),xy=([lat,lon])=>[Math.round((lon-data.origin[1])*88300),Math.round((data.origin[0]-lat)*111000)];
  for(const [, ,points] of graph.links)for(let i=1;i<points.length;i++){
    const a=xy(points[i-1]),b=xy(points[i]);seen.add(a+'|'+b);seen.add(b+'|'+a);
  }
  for(const sid of keys){
    const points=data.returns[sid].line;
    for(let i=1;i<points.length;i++)assert.ok(seen.has(points[i-1]+'|'+points[i]),sid+' step '+i);
  }
});
