# rust-exception: existing Python GIS data preparation (build_paths.py / add_relay_venues.py family); stdlib only.
"""Give the 2026-12-16 relay venues (DEST_16..23) their street names, which add_relay_venues.py could not.

Input is the named street layer that build_streets.py reads out of the 2026-12-12 Seoul extract. Each segment of a
venue's stored walking line is matched to the OSM way it came from, so the line itself never changes.
`via` lists the legs the way build_paths.py does (an unnamed alley is an empty name, repeated names merged), for the
outbound walk and for the walk back to the station. `cross` holds only the named streets that meet at the venue's own
point: two for a corner, one for a venue along a street, none for an unnamed alley (the screens then show the shop's
name, as add_relay_venues.py intended). A corner the walk passed earlier would point at the wrong place.

python name_relay_venues.py <streets.json from build_streets.py> [atlas.json]
"""
from math import hypot
from pathlib import Path
import json
import sys

ORIGIN = (37.542749, 127.05424)
streets = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(__file__).resolve().parent.parent / "static" / "atlas.json"
atlas = json.loads(target.read_text(encoding="utf-8"))


def xy(p):
    return (round((p[1] - ORIGIN[1]) * 88300), round((ORIGIN[0] - p[0]) * 111000))


segment, names_at = {}, {}
for _kind, name, raw in streets["links"]:
    pts = [xy(p) for p in raw]
    for a, b in zip(pts, pts[1:]):
        segment[(a, b)] = segment[(b, a)] = name
    for p in pts:
        names_at.setdefault(p, set())
        if name:
            names_at[p].add(name)

def legs_of(sid, line):
    legs = []
    for a, b in zip(line, line[1:]):
        name = segment.get((a, b))
        if name is None:
            raise ValueError("%s: segment %s-%s is not in the street layer" % (sid, a, b))
        length = hypot(b[0] - a[0], b[1] - a[1])
        if legs and legs[-1][0] == name:
            legs[-1][1] += length
        else:
            legs.append([name, length])
    return [[n, round(m)] for n, m in legs]


for sid in ["DEST_%d" % n for n in range(16, 24)]:
    d = atlas["dest"][sid]
    line = [tuple(p) for p in d["line"]]
    d["via"] = legs_of(sid, line)
    d["cross"] = sorted(names_at.get(line[-1], ()))
    back = atlas["returns"][sid]
    back["via"] = legs_of(sid, [tuple(p) for p in back["line"]])
    print(sid, d["via"], d["cross"], "back", back["via"])
target.write_text(json.dumps(atlas, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(target.stat().st_size)
