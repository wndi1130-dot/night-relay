# rust-exception: existing Python GIS data preparation, offline counterpart to build_streets.py
"""Compile the small Seongsu street layer and a public demonstration intersection per fictional venue."""
from collections import defaultdict
from heapq import heappush,heappop
from pathlib import Path
from math import hypot
import json
import sys

s=json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
origin=(37.542749,127.05424)
station=(37.544391,127.056481)
points={
    "DEST_03":(37.541963,127.05691),"DEST_07":(37.545119,127.054066),
    "DEST_10":(37.544793,127.053166),"DEST_11":(37.545717,127.054328),
    "DEST_12":(37.542162,127.056249),"DEST_13":(37.545333,127.053419),
    "DEST_14":(37.541601,127.055336),"DEST_15":(37.542714,127.057214),
    "subway":station,"bus":(37.544782,127.055179),"taxi":(37.544263,127.054936)
}
def xy(a):
    return [round((a[1]-origin[1])*88300),round((origin[0]-a[0])*111000)]

edges=defaultdict(list)
roads=defaultdict(str)
for cls,name,raw in s["links"]:
    ps=list(map(tuple,raw))
    for a,b in zip(ps,ps[1:]):
        dist=hypot((a[0]-b[0])*111000,(a[1]-b[1])*88300)
        edges[a].append((dist,b,name))
        edges[b].append((dist,a,name))
    if not any(-345<=xy(p)[0]<=495 and -485<=xy(p)[1]<=392 for p in ps):
        continue
    group=2 if cls in {"primary","secondary","tertiary"} else 0 if not name else 1
    roads[group]+="M"+" ".join("%d,%d"%tuple(xy(a)) for a in ps)
def search(start):
    dist={start:0}
    prev={}
    q=[(0,start)]
    while q:
        d,u=heappop(q)
        if d>dist[u]:
            continue
        for length,v,name in edges[u]:
            if d+length<dist.get(v,1e10):
                dist[v]=d+length
                prev[v]=(u,name,length)
                heappush(q,(d+length,v))
    return dist,prev
to,prev=search(origin)
back,toward_station=search(station)
def return_walk(start):
    # Keep the same projected road layer as the outbound map. The directions, however,
    # start at the accepted shop, not at the original restaurant or the phone's GPS.
    line=[xy(start)]
    position=start
    legs=[]
    while position!=station:
        position,name,length=toward_station[position]
        line.append(xy(position))
        if legs and legs[-1][0]==name:
            legs[-1][1]+=length
        else:
            legs.append([name,length])
    return dict(line=line,via=[[n,round(d)] for n,d in legs])
def directions(dest):
    u=dest
    legs=[]
    line=[xy(u)]
    while u!=origin:
        u,name,length=prev[u]
        line.append(xy(u))
        if legs and legs[-1][0]==name:
            legs[-1][1]+=length
        else:
            legs.append([name,length])
    trail=list(reversed(line))
    assert trail[0]==[0,0] and trail[-1]==xy(dest)
    roads=sorted({name for _,_,name in edges[dest] if name})
    return dict(pt=dest,metres=round(to[dest]),line=trail,back=round(back[dest]),
                via=[[name,round(d)] for name,d in reversed(legs)],cross=roads)

refs={"222":"GANGNAM","216":"JAMSIL","239":"HONGDAE","202":"EULJIRO","208":"WANGSIMNI",
      "211-4":"SINSEOL","212":"KONKUK","234":"SINDORIM","730":"KONKUK_L7"}
endpoints={refs[num]:[name,lat,lon] for typ,name,num,lat,lon in s["places"] if typ=="station" and num in refs}
assert set(endpoints)==set(refs.values())
out=dict(credit=s["attribution"],origin=origin,roads=dict(roads),dest={k:directions(p) for k,p in points.items()},
         stations=endpoints,labels=[[116,14,"연무장길",20],[42,-129,"연무장7길",69],
            [136,-207,"아차산로",20],[222,-36,"성수이로",72],[-98,-112,"성수일로6길",20],
            [-62,-203,"연무장5길",55],[272,62,"연무장11길",76]])
out["returns"]={k:return_walk(v) for k,v in points.items() if k.startswith("DEST_")}
dest=Path(sys.argv[2]) if len(sys.argv)>2 else Path(__file__).resolve().parent.parent/"static"/"atlas.json"
dest.write_text(json.dumps(out,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
for k,d in out["dest"].items():
    print(k,d["metres"],d["back"],d["via"])
print(dest.stat().st_size)
