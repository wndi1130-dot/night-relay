# rust-exception: existing Python FastAPI service layer; stdlib and httpx only.
"""Trip planning for '집으로 · 아무 목적지' and '예약 없이 들르기' (2026-12-16).

Any address or place name -> TMAP places; then transit itineraries that name every bus, stop and transfer the way
Naver does (walk -> bus -> transfer -> walk), a taxi fare, and a walking line. Callers pass the auth headers; this
module never reads keys. Every network failure falls back to an offline estimate and says ESTIMATE, never raises,
and never returns a raw provider answer.
"""
import asyncio
import json
import math
import urllib.parse
from datetime import datetime, timedelta

import httpx

from .seoul_api import KST

API = "https://apis.openapi.sk.com"
APPNAME = "kr.nightrelay.web"
FAILURES = (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError, json.JSONDecodeError,
            OverflowError)

# Seoul medium taxi (2026): 4,800 won for the first 1.6 km, then 100 won per 131 m.
TAXI_BASE, TAXI_BASE_M, TAXI_STEP, TAXI_STEP_M = 4800, 1600, 100, 131
TAXI_KMH = 24
# The distance part is scaled to stand in for the time fare of city traffic. Calibrated 12-16 against TMAP taxiFare on
# the same 6.3 km trip: 10,200 won at 21:26 and 11,900 won at 22:00 (so TMAP already includes the night surcharge).
TRAFFIC = 1.45
ROAD_FACTOR = 1.3   # straight line -> road distance when no route is available
# TMAP plans 02:00 trips on line 2 as if trains ran. Seoul metro and day buses stop around 01:00 and restart
# about 05:30; night buses (N-numbers) run through. Between these hours a trip that needs them is marked, not hidden.
QUIET_FROM, QUIET_TO = 1, 5


def _f(v):
    """A finite float, else 0.0 (missing, text, 1e400 and NaN all read as 0)."""
    try:
        x = float(v)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return x if math.isfinite(x) else 0.0


def _in_korea(p):
    return 33.0 <= p[0] <= 39.0 and 124.0 <= p[1] <= 132.0


def _point(p):
    p = p or {}
    return {"name": (p.get("name") or "").strip()[:30], "lat": _f(p.get("lat")), "lon": _f(p.get("lon"))}


def metres(a, b):
    """Haversine distance in whole metres between (lat, lon) pairs."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return int(round(2 * 6371000 * math.asin(math.sqrt(h))))


def _minutes(sec):
    return max(1, round((sec or 0) / 60))


def thin(pts, tol_m=6.0, max_points=90):
    """[[lat, lon], ...] -> the same line with points closer than tol_m to it dropped (Douglas-Peucker in metres),
    at most max_points, rounded to 5 decimals (about 1 m). The overview map draws it; nothing else reads it.
    Points outside Korea (a missing coordinate read as 0) are dropped first; distance is to the segment, so a
    stretch that doubles back past its ends is kept."""
    pts = [p for p in pts if _in_korea(p)]
    pts = [p for i, p in enumerate(pts) if not i or p != pts[i - 1]]
    max_points = max(2, int(max_points))
    if len(pts) < 3:
        return [[round(a, 5), round(b, 5)] for a, b in pts]
    kx = 111320 * math.cos(math.radians(pts[0][0]))
    xy = [((b - pts[0][1]) * kx, (a - pts[0][0]) * 110574) for a, b in pts]
    tol_m = tol_m if math.isfinite(tol_m) and tol_m > 0 else 1.0
    while True:
        keep, stack = {0, len(xy) - 1}, [(0, len(xy) - 1)]
        while stack:
            a, b = stack.pop()
            (x1, y1), (x2, y2) = xy[a], xy[b]
            dx, dy = x2 - x1, y2 - y1
            n2 = dx * dx + dy * dy
            best, at = 0.0, -1
            for i in range(a + 1, b):
                x, y = xy[i]
                t = 0.0 if n2 < 1e-12 else max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / n2))
                d = math.hypot(x - x1 - t * dx, y - y1 - t * dy)
                if d > best:
                    best, at = d, i
            if best > tol_m:
                keep.add(at)
                stack += [(a, at), (at, b)]
        if len(keep) <= max_points:
            return [[round(pts[i][0], 5), round(pts[i][1], 5)] for i in sorted(keep)]
        tol_m *= 1.6


def _linestring(text):
    """TMAP 'lon,lat lon,lat' -> [[lat, lon], ...]."""
    out = []
    for pair in (text or "").split():
        lon, _, lat = pair.partition(",")
        if lat:
            out.append([_f(lat), _f(lon)])
    return out


def _leg_path(leg):
    """The drawn line of one transit leg: the ride's own shape, or a walk's steps joined."""
    path = _linestring((leg.get("passShape") or {}).get("linestring"))
    if not path:
        for step in leg.get("steps") or []:
            path += _linestring(step.get("linestring"))
    if not path:
        path = [[_f((leg.get(k) or {}).get("lat")), _f((leg.get(k) or {}).get("lon"))] for k in ("start", "end")]
    return thin(path)


def _line(mode, route):
    """'마을:성동10' -> ('마을', '성동10'); '수도권2호선' -> ('지하철', '2호선')."""
    route = (route or "").strip()
    if mode == "BUS":
        kind, _, name = route.partition(":")
        return (kind, name) if name else ("버스", kind)
    if mode == "SUBWAY":
        return "지하철", route.removeprefix("수도권")
    return mode, route


def asleep(trip, at):
    """True when the trip boards a subway or a day bus in the hours they do not run. Each ride is judged at its own
    boarding time (departure plus the legs before it), so 00:55 + a 10-minute walk to a 01:05 train counts."""
    t = at
    for l in trip["legs"]:
        ride = l["mode"] == "SUBWAY" or (l["mode"] == "BUS" and not l.get("line", "").startswith("N"))
        if ride and QUIET_FROM <= t.hour < QUIET_TO:
            return True
        t += timedelta(minutes=l.get("min") or 0)
    return False


def parse_itineraries(body, limit=3, at=None):
    """Pure: TMAP transit JSON -> up to `limit` itineraries, fastest first. [] when there is no route.
    With `at`, trips that need a train or a day bus in the small hours get asleep=True and sort last."""
    try:
        trips = (((body or {}).get("metaData") or {}).get("plan") or {}).get("itineraries") or []
    except AttributeError:
        return []
    out = []
    for it in trips:
        legs = []
        for leg in it.get("legs") or []:
            mode = leg.get("mode") or "WALK"
            item = {"mode": mode, "min": _minutes(leg.get("sectionTime")), "m": int(leg.get("distance") or 0),
                    "from": _point(leg.get("start")), "to": _point(leg.get("end")), "path": _leg_path(leg)}
            if mode != "WALK":
                kind, name = _line(mode, leg.get("route"))
                stations = ((leg.get("passStopList") or {}).get("stations")) or []
                color = (leg.get("routeColor") or "").strip()
                item.update(kind=kind, line=name[:20], color=("#" + color) if color else "",
                            stops=max(1, len(stations) - 1))
                # other buses that run the same stretch (TMAP 'Lane'), listed beside the line the way Naver does
                lanes = [_line(mode, x.get("route"))[1][:12] for x in leg.get("Lane") or [] if isinstance(x, dict)]
                item["alt"] = [a for a in dict.fromkeys(lanes) if a and a != item["line"]][:3]
            elif not item["m"]:
                item.update(min=0, same=True)   # transfer at the same stop: the screen says so instead of '1분'
            if mode == "WALK":
                item["steps"] = [] if item.get("same") else _walk_steps(leg.get("steps"))
            legs.append(item)
        if not legs:
            continue
        fare = ((it.get("fare") or {}).get("regular") or {}).get("totalFare")
        out.append({"min": _minutes(it.get("totalTime")), "walk": round((it.get("totalWalkTime") or 0) / 60),
                    "transfers": int(it.get("transferCount") or 0), "fare": int(fare or 0), "legs": legs})
    for t in out:
        t["asleep"] = bool(at) and asleep(t, at)
    out.sort(key=lambda t: (t["asleep"], t["min"]))
    return out[:limit]


def parse_taxi(body):
    """Pure: TMAP car route (totalValue 1) -> minutes, km, fare and the road line. None when there is no summary.
    A summary-only answer (totalValue 2) still parses, with an empty line."""
    try:
        feats = body["features"]
        p = feats[0]["properties"]
        line = []
        for f in feats:
            g = f.get("geometry") or {}
            if g.get("type") == "LineString":
                line += [[_f(lat), _f(lon)] for lon, lat in g.get("coordinates") or []]
        return {"min": _minutes(p["totalTime"]), "km": round(p["totalDistance"] / 1000, 1),
                "fare": int(p.get("taxiFare") or 0), "line": thin(line, 8.0, 120), "source": "LIVE"}
    except FAILURES:
        return None


def taxi_estimate(distance_m, at):
    """Offline Seoul medium-taxi fare for a road distance, with the night surcharge for the hour of `at`."""
    distance_m = max(0, int(distance_m))
    steps = -(-max(0, distance_m - TAXI_BASE_M) // TAXI_STEP_M)
    hour = at.hour
    rate = 1.4 if hour >= 23 or hour < 2 else 1.2 if hour == 22 or 2 <= hour < 4 else 1.0
    return {"min": max(1, round(distance_m / 1000 / TAXI_KMH * 60)), "km": round(distance_m / 1000, 1),
            "fare": int(round((TAXI_BASE + TAXI_STEP * steps * TRAFFIC) * rate, -2)), "source": "ESTIMATE"}


def _addr(p):
    road = (p.get("roadName") or "").strip()
    if road:
        no = (p.get("firstBuildNo") or "").strip()
        second = (p.get("secondBuildNo") or "0").strip()
        if no and second not in ("", "0"):
            no += "-" + second
        return " ".join(x for x in (p.get("middleAddrName"), road, no) if x).strip()
    return " ".join(x for x in (p.get("middleAddrName"), p.get("lowerAddrName"), p.get("firstNo")) if x).strip()


def parse_places(body, origin, limit=6, nearest=True):
    """Pure: TMAP POI search -> places nearest first (or in TMAP's own order for a typed search), without car parks
    or repeated names. The entrance point is used when TMAP gives both its coordinates, else the centre point."""
    try:
        pois = body["searchPoiInfo"]["pois"]["poi"]
    except FAILURES:
        return []
    seen, out = set(), []
    for p in pois or []:
        name = (p.get("name") or "").strip()
        if not name or "주차장" in name or name in seen:
            continue
        lat, lon = _f(p.get("frontLat")), _f(p.get("frontLon"))
        if not _in_korea((lat, lon)):
            lat, lon = _f(p.get("noorLat")), _f(p.get("noorLon"))
        if not _in_korea((lat, lon)):
            continue
        seen.add(name)
        out.append({"name": name[:40], "lat": lat, "lon": lon, "addr": _addr(p)[:60],
                    "kind": (p.get("lowerBizName") or p.get("middleBizName") or "").replace("\\/", "/").strip()[:20],
                    "m": metres(origin, (lat, lon))})
    if nearest:
        out.sort(key=lambda x: x["m"])
    return out[:limit]


def _turn(text, code=None):
    """Turn of one walking step: L, R, X (crosswalk) or S, from TMAP's turnType when given, else from its words."""
    if code is not None:
        return "L" if code in (12, 16, 17) else "R" if code in (13, 18, 19) else "X" if 211 <= code <= 217 else "S"
    return "L" if "좌회전" in text else "R" if "우회전" in text else "X" if "횡단보도" in text else "S"


def _walk_steps(steps):
    """TMAP transit walk steps -> [{t, m, turn}]: its own Korean turn lines, steps of 3 m or less dropped, 12 at most."""
    out = []
    for s in steps if isinstance(steps, list) else []:
        if not isinstance(s, dict):
            continue
        t, m = str(s.get("description") or "").strip()[:60], int(_f(s.get("distance")))
        if t and m > 3:
            out.append({"t": t, "m": m, "turn": _turn(t)})
    return out[:12]


def parse_walk(body, max_points=60):
    """Pure: TMAP pedestrian FeatureCollection -> minutes, metres, a thinned [lat, lon] line and the turn lines of
    its guidance points (GP), each with the length of the stretch that follows it."""
    try:
        feats = body["features"]
        head = feats[0]["properties"]
        if int(_f(head.get("totalDistance"))) <= 0:
            return None                      # an answer without a length is no route: the plan guesses instead
        steps = []
        for i, f in enumerate(feats):
            p = f.get("properties") or {}
            if (f.get("geometry") or {}).get("type") != "Point" or p.get("pointType") != "GP":
                continue
            nxt = next(((g.get("properties") or {}) for g in feats[i + 1:]
                        if (g.get("geometry") or {}).get("type") == "LineString"), {})
            t, m = str(p.get("description") or "").strip()[:60], int(_f(nxt.get("distance")))
            if t and m > 3:
                steps.append({"t": t, "m": m, "turn": _turn(t, int(_f(p.get("turnType"))))})
        pts = []
        for f in feats:
            g = f.get("geometry") or {}
            if g.get("type") != "LineString":
                continue
            for lon, lat in g.get("coordinates") or []:
                pt = [round(float(lat), 6), round(float(lon), 6)]
                if not pts or pts[-1] != pt:
                    pts.append(pt)
        if len(pts) > max_points:
            step = (len(pts) - 1) / (max_points - 1)
            pts = [pts[round(i * step)] for i in range(max_points)]
        return {"min": _minutes(head.get("totalTime")), "m": int(head.get("totalDistance") or 0), "line": pts,
                "steps": steps[:40]}   # the whole walk, as Naver lists it (TMAP gives about one line per 100 m)
    except FAILURES:
        return None


def handoff(name, lat, lon, start, mode="transit"):
    """Public links only: Kakao Map and Google Maps web links, the Naver Map app scheme. Kakao T publishes none."""
    q = urllib.parse.quote
    by = {"car": "car", "walk": "walk"}.get(mode, "public")
    naver = ("nmap://route/%s?slat=%s&slng=%s&sname=%s&dlat=%s&dlng=%s&dname=%s&appname=%s"
             % (by, start[0], start[1], q("출발"), lat, lon, q(name), APPNAME))
    # The app scheme does nothing without the Naver app (or on a PC): the page falls back to the web search.
    return {"kakaomap": "https://map.kakao.com/link/to/%s,%s,%s" % (q(name), lat, lon), "naver": naver,
            "naver_web": "https://map.naver.com/p/search/" + q(name),
            # Google draws only public transport in Korea (checked 12-18): a walk or a drive opens the place instead.
            "google": ("https://www.google.com/maps/dir/?api=1&origin=%s,%s&destination=%s,%s&travelmode=transit"
                       % (start[0], start[1], lat, lon) if by == "public" else
                       "https://www.google.com/maps/search/?api=1&query=%s,%s" % (lat, lon))}


async def _get(client, headers, url):
    r = await client.get(url, headers=headers)
    return r.json() if r.status_code == 200 else None


async def _post(client, headers, url, body):
    r = await client.post(url, json=body, headers=headers)
    return r.json() if r.status_code == 200 else None


async def places(client, headers, query, near, limit=6, nearest=True):
    url = ("%s/tmap/pois?version=1&count=12&searchKeyword=%s&centerLon=%s&centerLat=%s&radius=0&searchtypCd=R"
           "&reqCoordType=WGS84GEO&resCoordType=WGS84GEO" % (API, urllib.parse.quote(query), near[1], near[0]))
    body = await _get(client, headers, url)
    return None if body is None else parse_places(body, near, limit, nearest)


async def itinerary(client, headers, start, end, at):
    body = await _post(client, headers, API + "/transit/routes",
                       {"startX": str(start[1]), "startY": str(start[0]), "endX": str(end[1]), "endY": str(end[0]),
                        "count": 3, "lang": 0, "format": "json", "searchDttm": at.strftime("%Y%m%d%H%M")})
    return None if body is None else parse_itineraries(body, at=at)


async def taxi(client, headers, start, end):
    body = await _post(client, headers, API + "/tmap/routes?version=1",
                       {"startX": start[1], "startY": start[0], "endX": end[1], "endY": end[0],
                        "searchOption": "0", "totalValue": 1})
    return None if body is None else parse_taxi(body)


async def walk(client, headers, start, end):
    body = await _post(client, headers, API + "/tmap/routes/pedestrian?version=1",
                       {"startX": start[1], "startY": start[0], "endX": end[1], "endY": end[0],
                        "startName": "A", "endName": "B"})
    return None if body is None else parse_walk(body)


async def _safe(coro):
    try:
        return await coro
    except FAILURES:
        return None
    except asyncio.TimeoutError:
        return None


async def search(query, near, headers=None, limit=6, nearest=False):
    """Places for a typed address or name in TMAP's own order (its best match first), or nearest to `near` when
    asked. [] offline."""
    query = (query or "").strip()[:40]
    if not query or not headers:
        return []
    async with httpx.AsyncClient(timeout=4.0) as client:
        return await _safe(places(client, headers, query, near, limit, nearest)) or []


async def plan(start, end, name, now, headers=None, walk_limit_m=2500, live_walk_m=8000):
    """Transit, taxi and walking for one destination. Never raises; ESTIMATE when any live part is missing."""
    at = now.astimezone(KST) if isinstance(now, datetime) else datetime.fromtimestamp(now, KST)
    straight = metres(start, end)
    out = {"from": {"lat": start[0], "lon": start[1]},
           "to": {"name": (name or "")[:40], "lat": end[0], "lon": end[1]}, "m": straight,
           "transit": [], "taxi": None, "walk": None,
           "links": {"transit": handoff(name, end[0], end[1], start, "transit"),
                     "car": handoff(name, end[0], end[1], start, "car"),
                     "walk": handoff(name, end[0], end[1], start, "walk")},
           "source": "ESTIMATE"}
    if headers:
        async with httpx.AsyncClient(timeout=4.0) as client:
            jobs = [_safe(itinerary(client, headers, start, end, at)), _safe(taxi(client, headers, start, end))]
            if straight <= live_walk_m:   # TMAP walks 7 km in one answer; the offline guess stays short
                jobs.append(_safe(walk(client, headers, start, end)))
            got = await asyncio.gather(*jobs)
        out["transit"] = got[0] or []
        out["taxi"] = got[1]
        out["walk"] = got[2] if len(got) > 2 else None
        if out["transit"] or out["taxi"]:
            out["source"] = "LIVE"
    if not out["taxi"]:
        out["taxi"] = taxi_estimate(straight * ROAD_FACTOR, at)
    elif not out["taxi"]["fare"]:            # TMAP gave the road but no fare: never show 0 won
        out["taxi"].update(fare=taxi_estimate(out["taxi"]["km"] * 1000, at)["fare"], source="ESTIMATE")
    if not out["walk"] and straight <= walk_limit_m:
        road = int(straight * ROAD_FACTOR)
        out["walk"] = {"min": max(1, round(road / 75)), "m": road, "line": [], "source": "ESTIMATE"}
    return out


# '예약 없이 들르기' chips: the server owns the query words, so a chip never sends a guest's text.
# Kinds narrow the TMAP answer (an Olive Young award pop-up is not a shop); when nothing is left the unfiltered
# answer stands. Opening hours are not in the TMAP search answer, so the screen never claims '24시'.
CHIPS = {"olive": ("올리브영", ("드럭스토어", "화장품")), "daiso": ("다이소", ("다이소", "생활용품")),
         "store": ("편의점", ("편의점",)), "pharmacy": ("약국", ("약국",)),
         "bottle": ("와인샵", ("와인", "주류", "보틀")), "dutyfree": ("면세점", ("면세점",)),
         "food": ("음식점", ()),
         # the relay kinds, for when no shop desk can take a request: the same kind of place on the map
         "cafe": ("카페", ("카페", "커피", "디저트")), "grill": ("고깃집", ("고기", "육류", "구이", "갈비")),
         "pub": ("술집", ("술집", "주점", "호프", "바", "포차"))}
TTL = 600
_cache = {}


def search_links(query):
    q = urllib.parse.quote(query)
    return {"kakaomap": "https://map.kakao.com/link/search/" + q,
            "naver": "nmap://search?query=%s&appname=%s" % (q, APPNAME), "naver_web": "https://map.naver.com/p/search/" + q,
            "google": "https://www.google.com/maps/search/?api=1&query=" + q}


def _keep(found, kinds):
    if not kinds:
        return found
    hit = [p for p in found if any(k in p["kind"] or k in p["name"] for k in kinds)]
    return hit or found


async def _cached(key, make, clock, keep=bool):
    """Only answers worth keeping are cached: a timeout or an estimate is asked again next time."""
    hit = _cache.get(key)
    if hit and clock - hit[0] < TTL:
        return hit[1]
    value = await make()
    if keep(value):
        if len(_cache) > 256:
            _cache.clear()
        _cache[key] = (clock, value)
    return value


async def nearby(chip, query, near, headers, clock):
    """One chip or a typed name -> nearest places with links. Offline: no places, search links only."""
    word, kinds = CHIPS.get(chip, ((query or "").strip()[:40], ()))
    if not word:
        return {"query": "", "places": [], "links": {}, "source": "ESTIMATE"}
    found, chipped = [], chip in CHIPS
    if headers:
        key = ("near", word, round(near[0], 3), round(near[1], 3), chipped)
        found = await _cached(key, lambda: search(word, near, headers, 12, nearest=chipped), clock) or []
    # Cached places are shared: each answer gets its own copies, with distance and links from this guest's start.
    found = [dict(p, m=metres(near, (p["lat"], p["lon"]))) for p in _keep(found, kinds)]
    if chipped:
        found.sort(key=lambda p: p["m"])
    found = found[:6]
    for p in found:
        p["links"] = handoff(p["name"], p["lat"], p["lon"], near, "walk" if p["m"] <= 1500 else "transit")
    return {"query": word, "places": found, "links": search_links(word), "source": "LIVE" if found else "ESTIMATE"}


async def trip(start, end, name, now, headers):
    """plan() with a ten-minute cache per rounded pair, so a booth does not spend the daily quota."""
    bucket = int(now // TTL)
    key = ("trip", round(start[0], 4), round(start[1], 4), round(end[0], 4), round(end[1], 4), bucket)
    return await _cached(key, lambda: plan(start, end, name, now, headers), now, lambda v: v and v["source"] == "LIVE")
