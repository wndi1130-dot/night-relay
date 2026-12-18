'use strict';
// Compare the bundled service-day timetable and station labels with the archived public Metro CSV.
// Does not contact an external service and does not need an API key.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto'),assert=require('node:assert/strict');
const base=path.resolve(__dirname,'..'),doc=file=>JSON.parse(fs.readFileSync(path.join(base,file),'utf8'));
const trains=doc('data/trains.json'),city=doc('static/city.json'),mobile=doc('static/times.json');
const csv=process.argv[2]||path.resolve(base,'../.spearhead/nr-261215/sources/train/metro.csv');
const buf=fs.readFileSync(csv);
assert.equal(crypto.createHash('sha256').update(buf).digest('hex'),doc('data/checksums.json')['train/metro.csv']);
const data=new TextDecoder('euc-kr').decode(buf).trimEnd().split(/\r?\n/);
const fields=s=>s.split(/,(?=(?:[^"]*"[^"]*")*[^"]*$)/).map(v=>v.replace(/^"|"$/g,'').replaceAll('""','"'));
const header=fields(data.shift());
assert.equal(header[3],'역사명');assert.equal(header[7],'열차코드');assert.equal(data.length,trains.rows);
const index=new Map(),byId=new Map();
for(const row of data){
 const v=fields(row);
 if(v[1]!=='2'&&v[1]!=='7')continue;
 assert.equal(v.length,12);
 const k=[v[4],v[1],v[7],v[5],v[10],v[11]].join('|');
 if(!index.has(k))index.set(k,[]);
 index.get(k).push(v);byId.set(Number(v[0]),k)
}
const proof={asOf:trains.as_of,rows:data.length,checked:[],legs:0,displayedStops:0,transfer:0,afterMidnight:0};
for(const [day,plans] of Object.entries(trains.days)){
 for(const [destination,timetable] of Object.entries(plans)){
   const names=[],moments=[];
   for(const [i,leg] of timetable.legs.entries()){
     proof.legs++;
     const [a,b]=leg.row_ids;
     assert.equal(byId.get(a),byId.get(b));let group=index.get(byId.get(a));
     group=group.slice().sort((r,s)=>((r[8]||r[9])<(s[8]||s[9])?-1:1));
     const from=group.findIndex(r=>+r[0]===a),to=group.findIndex(r=>+r[0]===b);
     assert.ok(from>=0&&to>from);assert.equal(group[from][4],day);
     assert.equal(group[from][3],leg.from);assert.equal(group[to][3],leg.to);
     assert.equal(group[from][9],leg.depart);assert.equal(group[to][8],leg.arrive);
     assert.deepEqual(mobile[day][destination][i],[leg.train,leg.depart.slice(0,5),leg.arrive.slice(0,5)]);
     for(let j=from;j<=to;j++){
       names.push(group[j][3]);moments.push((j===from?group[j][9]:group[j][8]||group[j][9]).slice(0,5));
     }
   }
   const ids=city.routes[destination],labels=ids.map(i=>city.labels[i][1]);
   assert.deepEqual(labels,names);assert.deepEqual(moments,city.clock[day][destination]);
   assert.equal(names[0],'성수');assert.equal(names.at(-1),timetable.to);
   assert.ok(ids.every(i=>city.labels[i][2]&&city.labels[i][0]));
   if(timetable.legs.length>1)proof.transfer++;proof.displayedStops+=names.length;
   if(moments.some(v=>+v.slice(0,2)>23))proof.afterMidnight++;
   proof.checked.push({day,to:timetable.to,depart:moments[0],arrive:moments.at(-1),rows:names.length});
 }
}
assert.equal(proof.checked.length,27);assert.equal(proof.transfer,3);assert.ok(proof.afterMidnight);
if(process.env.NR_QA)fs.writeFileSync(path.join(process.env.NR_QA,'station-check.json'),JSON.stringify(proof,null,2));
console.log(JSON.stringify({...proof,checked:proof.checked.length}));
