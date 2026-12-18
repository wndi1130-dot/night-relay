# rust-exception: existing Python GIS data preparation (build_paths.py) family; offline, stdlib only.
"""Add the 2026-12-16 relay venues to static/atlas.json without the original PBF.

The road layer already stored in atlas.json (projected metres, origin at 0,0) is turned back into a
graph. Each new fictional venue is snapped to its nearest road vertex. Street names are not stored in
that layer, so `via` and `cross` stay empty for these venues; the UI shows distance only.
"""
from collections import defaultdict
from heapq import heappush, heappop
from math import hypot
from pathlib import Path
import json
import re
import sys

ORIGIN = (37.542749, 127.05424)
NEW = {  # fictional venues for the relay demo, placed on side streets around 연무장길
    "DEST_16": (37.5438, 127.0560), "DEST_17": (37.5400, 127.0548),
    "DEST_18": (37.5462, 127.0540), "DEST_19": (37.5458, 127.0567),
    "DEST_20": (37.5415, 127.0518), "DEST_21": (37.5450, 127.0522),
    "DEST_22": (37.5434, 127.0573), "DEST_23": (37.5405, 127.0560),
}


def xy(p):
    return (round((p[1] - ORIGIN[1]) * 88300), round((ORIGIN[0] - p[0]) * 111000))


def graph(roads):
    edges = defaultdict(list)
    for group in roads.values():
        for chunk in group.split("M"):
            pts = [tuple(map(int, t.split(","))) for t in re.findall(r"-?\d+,-?\d+", chunk)]
            for a, b in zip(pts, pts[1:]):
                d = hypot(a[0] - b[0], a[1] - b[1])
                edges[a].append((d, b))
                edges[b].append((d, a))
    return edges


def dijkstra(edges, start):
    dist, prev, q = {start: 0.0}, {}, [(0.0, start)]
    while q:
        d, u = heappop(q)
        if d > dist[u]:
            continue
        for w, v in edges[u]:
            if d + w < dist.get(v, 1e18):
                dist[v], prev[v] = d + w, u
                heappush(q, (d + w, v))
    return dist, prev


def trail(prev, start, end):
    line = [end]
    while line[-1] != start:
        line.append(prev[line[-1]])
    return [list(p) for p in reversed(line)]


def main(path):
    atlas = json.loads(path.read_text(encoding="utf-8"))
    edges = graph(atlas["roads"])
    nodes = list(edges)
    station = tuple(atlas["returns"]["DEST_10"]["line"][-1])
    start = min(nodes, key=lambda n: hypot(*n))
    station = min(nodes, key=lambda n: hypot(n[0] - station[0], n[1] - station[1]))
    out_d, out_p = dijkstra(edges, start)
    back_d, back_p = dijkstra(edges, station)
    for sid, ll in NEW.items():
        target = xy(ll)
        snap = min((n for n in nodes if n in out_d and n in back_d),
                   key=lambda n: hypot(n[0] - target[0], n[1] - target[1]))
        go = trail(out_p, start, snap)
        home = list(reversed(trail(back_p, station, snap)))
        atlas["dest"][sid] = dict(pt=list(ll), metres=round(out_d[snap]), line=go,
                                  back=round(back_d[snap]), via=[], cross=[])
        atlas["returns"][sid] = dict(line=home, via=[])
        print(sid, "snap", snap, "metres", round(out_d[snap]), "back", round(back_d[snap]))
    path.write_text(json.dumps(atlas, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "static" / "atlas.json")
