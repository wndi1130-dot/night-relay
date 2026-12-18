# rust-exception: existing Python osmium PBF and Metro timetable preparation for the offline site.
"""Project the nine static destinations, nearby city blocks, and the Han River into two offline diagrams."""
from pathlib import Path
from math import hypot
import csv
import hashlib
import json
import sys

import osmium

pbf=Path(sys.argv[1])
metro=Path(sys.argv[2])
out=Path(sys.argv[3])
if hashlib.sha256(pbf.read_bytes()).hexdigest()!="21a7e527aeca7ceccc4f5da287d2cb5393255d9784e7b63cf41604415ecf2604":
    raise ValueError("Use the recorded BBBike Seoul extract")
if hashlib.sha256(metro.read_bytes()).hexdigest()!="fd7e7b6edc18a5ac4f40f53b594d460d5cbd96d90919aaeb54b957890080d606":
    raise ValueError("Use the recorded September Seoul Metro timetable")
root=Path(__file__).resolve().parents[1]
refs={}
rivers=[]
houses=[]
def xy(lat,lon):
    return [round((lon-127.05424)*88300),round((37.542749-lat)*111000)]
def simplify(points,tol):
    if len(points)<3:
        return points
    x0,y0=points[0]
    x1,y1=points[-1]
    dx=x1-x0
    dy=y1-y0
    d2=max(1,dx*dx+dy*dy)
    largest=-1
    pivot=1
    for i,(x,y) in enumerate(points[1:-1],start=1):
        t=min(1,max(0,((x-x0)*dx+(y-y0)*dy)/d2))
        err=hypot(x-x0-t*dx,y-y0-t*dy)
        if err>largest:
            pivot=i
            largest=err
    if largest<tol:
        return [points[0],points[-1]]
    return simplify(points[:pivot+1],tol)[:-1]+simplify(points[pivot:],tol)
class Seoul(osmium.SimpleHandler):
    def node(self,n):
        if n.tags.get("railway","")!="station":
            return
        code=n.tags.get("ref","")
        if code[:1] in ("2","7") or n.tags.get("name")=="성수":
            refs[code]=[n.tags.get("name:ko",n.tags.get("name","")),xy(n.location.lat,n.location.lon),
                        n.tags.get("name:en",""),n.tags.get("name:ja",""),n.tags.get("name:zh","")]
    def way(self,w):
        t=w.tags
        if t.get("waterway")=="river" and t.get("name:ko",t.get("name")) in ("한강","중랑천","청계천"):
            pts=[xy(n.lat,n.lon) for n in w.nodes if n.location.valid() and 37.44<n.lat<37.62 and 126.81<n.lon<127.19]
            if len(pts)>1:
                rivers.append([t.get("name:ko",t.get("name")),simplify(pts,65)])
        if t.get("building") and len(w.nodes)>3:
            first=w.nodes[0]
            if not first.location.valid() or not 37.5375<first.lat<37.548 or not 127.049<first.lon<127.062:
                return
            pts=[xy(n.lat,n.lon) for n in w.nodes if n.location.valid()]
            if len(pts)<4 or pts[0]!=pts[-1]:
                return
            pts=simplify(pts,1.8)[:-1]
            if len(pts)<3:
                return
            area=round(abs(sum(a[0]*b[1]-a[1]*b[0] for a,b in zip(pts,pts[1:]+pts[:1]))/2))
            if area>=115:
                houses.append([area,pts])
Seoul().apply_buffer(pbf.read_bytes(),"pbf",locations=True,idx="flex_mem")
cache=json.loads((root/"data"/"trains.json").read_text(encoding="utf-8"))
selected={}
for day,groups in cache["days"].items():
    for key,r in groups.items():
        for i,e in enumerate(r["legs"]):
            k=(day,"2" if i==0 else "7",e["train"])
            selected.setdefault(k,[]).append((key,e["depart"],e["arrive"],i))
outlines={}
with metro.open(encoding="cp949",newline="") as f:
    for r in csv.DictReader(f):
        key=(r["주중주말"],r["호선"],r["열차코드"])
        at=r["열차도착시간"] or r["열차출발시간"]
        if not at or key not in selected:
            continue
        for trip,s,e,i in selected[key]:
            if s<=(r["열차출발시간"] or at) and at<=e:
                # The first row of each leg needs the departure, subsequent rows show arrivals.
                dep=r["열차출발시간"]
                shown=dep if dep==s else at
                outlines.setdefault(key[0]+"/"+trip,[]).append([i,at,r["역사명"],shown[:5]])
compiled={k:[a[2] for a in sorted(v)] for k,v in outlines.items()}
outfile={"stations":refs,"river":rivers,"buildings":houses,"trips":compiled}
out.write_text(json.dumps(outfile,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
print("stations",len(refs),"river sections",len(rivers),"buildings",len(houses),"timetable journeys",len(outlines))
# The same stop sequence must be present on all three sampled day types.
daysets={day:{k.split("/")[1]:v for k,v in compiled.items() if k.startswith(day+"/")} for day in ("DAY","SAT","END")}
if not daysets["DAY"]==daysets["SAT"]==daysets["END"] or len(daysets["SAT"])!=9:
    raise ValueError("Stop sequences changed. Preserve day-dependent paths before publishing.")
safe_refs={ref.split(";")[0].split("/")[0].split(",")[0]:entry for ref,entry in refs.items()}
order=[str(k) for k in range(201,244)]+["211-1","211-2","211-3","211-4","727","728","729","730"]
codes={safe_refs[k][0]:k for k in order if k!="727"}
trips={}
for key,stops in daysets["DAY"].items():
    seq=[codes[name] for name in stops]
    if key=="KONKUK_L7":
        if seq[1:3]!=["212","212"]:
            raise ValueError("Recheck interchange")
        seq[2]="727"
    if seq[0]!="211":
        raise ValueError("Recheck departure")
    trips[key]=[order.index(k) for k in seq]
# Keep only the public station labels and times along these nine trips. The handset
# can show the exact station order without a map application, GPS or a second API call.
labels={i:[order[i],safe_refs[order[i]][0],*safe_refs[order[i]][2:]] for i in sorted({j for v in trips.values() for j in v})}
run_times={}
for day,plans in cache["days"].items():
    run_times[day]={}
    for trip,plan in plans.items():
        itinerary=[]
        for i,leg in enumerate(plan["legs"]):
            rows=[r for r in sorted(outlines[day+"/"+trip]) if r[0]==i]
            if (len(rows)<2 or rows[0][3]!=leg["depart"][:5] or rows[-1][3]!=leg["arrive"][:5]
                    or rows[0][2]!=leg["from"] or rows[-1][2]!=leg["to"]):
                raise ValueError(f"Timetable endpoints changed for {day}/{trip}/{i}")
            itinerary.extend(row[3] for row in rows)
        if len(itinerary)!=len(trips[trip]) or sorted(itinerary)!=itinerary:
            raise ValueError(f"Station timing mismatch for {day}/{trip}")
        run_times[day][trip]=itinerary
# Small buildings are omitted for clarity on a phone.
blocks=[]
for area,coords in houses:
    x,y=coords[0]
    if area>=360 and -348<=x<=486 and -492<=y<=339:
        blocks.append("M"+" ".join(f"{a},{b}" for a,b in coords)+"Z")
small={"p":[safe_refs[k][1] for k in order],"rr":[[{"한강":1,"중랑천":2,"청계천":3}[n],points] for n,points in rivers],
       "routes":trips,"blocks":"".join(blocks),"labels":labels,"clock":run_times}
output=root/"static"/"city.json"
output.write_text(json.dumps(small,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
print("offline",len(blocks),"buildings",len(order),"stations",len(trips),"trip patterns",output.stat().st_size,"bytes")
