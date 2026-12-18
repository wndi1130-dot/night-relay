# rust-exception: existing Python 공개자료 집계 도구와 같은 경로, osmium wheel로 PBF만 읽는다.
"""Read the Seoul extract offline. Only public road lines, transit stops and subway stations leave the parser."""
import hashlib
import json
from pathlib import Path
import sys
import osmium

dataset = Path(sys.argv[1])
if hashlib.sha256(dataset.read_bytes()).hexdigest() != "21a7e527aeca7ceccc4f5da287d2cb5393255d9784e7b63cf41604415ecf2604":
    raise ValueError("Use the 2026-12-12 Seoul extract or recheck the data and record a new digest.")
links, places = [], []
known={"성수","강남","잠실","홍대입구","을지로입구","왕십리","신설동","건대입구","신도림","강남구청","서울숲","뚝섬"}
def inside(lat,lon):
    return 37.5385 <= lat <= 37.5475 and 127.0495 <= lon <= 127.0625
def pt(loc):
    return [round(loc.lat,6),round(loc.lon,6)]
class Street(osmium.SimpleHandler):
    def node(self,n):
        t=n.tags
        name=t.get("name:ko",t.get("name","")).split("(")[0].removesuffix("역").strip()
        rail=t.get("railway","")
        if (rail in ("station","halt","stop") and name in known) or (
            (rail=="subway_entrance" or t.get("highway")=="bus_stop") and inside(n.location.lat,n.location.lon)):
            places.append([rail or "bus",name,t.get("ref",""),*pt(n.location)])
    def way(self,w):
        t=w.tags
        kind=t.get("highway")
        if kind not in {"primary","secondary","tertiary","unclassified","footway","pedestrian","residential",
                         "living_street","service","path","steps","primary_link","secondary_link"}:
            return
        if t.get("access","") in ("private","no") or t.get("foot","") in ("private","no"):
            return
        points=[]
        for n in w.nodes:
            if n.location.valid() and inside(n.lat,n.lon):
                points.append(pt(n.location))
            elif points:
                if len(points)>1:
                    links.append([kind,t.get("name",""),points])
                points=[]
        if len(points)>1:
            links.append([kind,t.get("name",""),points])

Street().apply_buffer(dataset.read_bytes(),"pbf",locations=True,idx="flex_mem")
out={"attribution":"© OpenStreetMap contributors, ODbL 1.0 · BBBike Seoul 2026-12-12",
     "links":links,"places":places}
Path(sys.argv[2]).write_text(json.dumps(out,ensure_ascii=False,separators=(",",":")),encoding="utf-8")
print(len(links),"ways",len(places),"public transport nodes")
