# rust-exception: existing FastAPI/httpx server; this module only adds outbound reads whose keys stay on the server.
"""Live transit for the guest's "home by train" card (2026-12-16).

- Seoul real-time subway arrivals at Seongsu (swopenapi realtimeStationArrival): the next two trains in the
  direction of the guest's station, with the last-train flag the API carries.
- SK open API TMAP transit route from the departure point to that station, departure time = now (searchDttm).
- Seoul bus arrivals are wired for later: the data.go.kr key is still "not registered" (401) on 2026-12-16.

Keys live only in app/data/local/transit.env (excluded from every package). Without a key, without the network,
or with an answer that does not parse, the card keeps the built-in timetable and says "timetable".
Answers are cached so a busy booth does not spend the daily quota: arrivals 20 s, routes 10 min per bucket.
"""
from datetime import datetime
import json
import os
import time
import urllib.parse

import httpx

from ..catalog import APP
from .seoul_api import KST

ENV = APP / "data" / "local" / "transit.env"
# Line 2 platform at Seongsu: the next station names the direction (trainLineNm "잠실행 - 건대입구방면").
TOWARD = {"JAMSIL": "건대입구", "GANGNAM": "건대입구", "KONKUK": "건대입구", "KONKUK_L7": "건대입구",
          "WANGSIMNI": "뚝섬", "EULJIRO": "뚝섬", "SINDORIM": "뚝섬", "HONGDAE": "뚝섬", "SINSEOL": "용답"}
ARRIVAL_TTL, ROUTE_TTL = 20, 600
_cache = {}


def keys():
    path = os.getenv("NIGHT_RELAY_TRANSIT_ENV") or ENV
    try:
        lines = open(path, encoding="utf-8").read().splitlines()
    except OSError:
        return {}
    pairs = (line.split("=", 1) for line in lines if "=" in line and not line.lstrip().startswith("#"))
    return {k.strip(): v.strip() for k, v in pairs if v.strip()}


async def _remember(key, ttl, make):
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = await make()
    if value is not None:
        _cache[key] = (time.monotonic(), value)
    return value


def parse_arrivals(body, toward):
    """Pure: the swopenapi JSON -> up to two trains toward `toward`, soonest first. None when the API says no."""
    if (body.get("errorMessage") or {}).get("code") != "INFO-000":
        return None
    out = []
    for row in body.get("realtimeArrivalList") or []:
        line = row.get("trainLineNm") or ""
        if toward + "방면" not in line:
            continue
        sec = int(row.get("barvlDt") or 0)
        out.append({"to": line.split(" - ")[0].removesuffix("행").strip(), "sec": sec,
                    "msg": (row.get("arvlMsg2") or "").strip()[:24], "last": str(row.get("lstcarAt")) == "1"})
    out.sort(key=lambda x: (x["sec"] <= 0, x["sec"]))
    return out[:2]


def parse_route(body):
    """Pure: the TMAP transit JSON -> minutes, transfers, walking minutes, legs. {"none": True} when no route."""
    plan = (body.get("metaData") or {}).get("plan") or {}
    trips = plan.get("itineraries") or []
    if not trips:
        return {"none": True}
    it = trips[0]
    legs = [{"mode": leg.get("mode"), "route": (leg.get("route") or "")[:24], "min": round((leg.get("sectionTime") or 0) / 60)}
            for leg in it.get("legs") or []]
    return {"min": round((it.get("totalTime") or 0) / 60), "transfers": int(it.get("transferCount") or 0),
            "walk": round((it.get("totalWalkTime") or 0) / 60), "legs": legs[:6]}


async def arrivals(client, key, toward):
    url = ("http://swopenapi.seoul.go.kr/api/subway/%s/json/realtimeStationArrival/0/16/%s"
           % (urllib.parse.quote(key), urllib.parse.quote("성수")))
    r = await client.get(url)
    return parse_arrivals(r.json(), toward) if r.status_code == 200 else None


async def route(client, key, start, end, at):
    body = {"startX": str(start[1]), "startY": str(start[0]), "endX": str(end[1]), "endY": str(end[0]),
            "count": 1, "lang": 0, "format": "json", "searchDttm": at.strftime("%Y%m%d%H%M")}
    r = await client.post("https://apis.openapi.sk.com/transit/routes", json=body,
                          headers={"appKey": key, "Accept": "application/json"})
    return parse_route(r.json()) if r.status_code == 200 else None


async def live(atlas, station, origin_sid, now):
    """The card for one station. Never raises: every failure becomes source TIMETABLE."""
    target = atlas["stations"].get(station)
    out = {"to": station, "toward": TOWARD.get(station), "source": "TIMETABLE", "subway": None, "trip": None, "bus": None,
           "checked": round(now)}
    if not target:
        return out
    k = keys()
    start = (atlas["dest"].get(origin_sid) or {}).get("pt") or atlas["origin"]
    at = datetime.fromtimestamp(now, KST)
    failures = (httpx.HTTPError, ValueError, KeyError, TypeError, json.JSONDecodeError)
    async with httpx.AsyncClient(timeout=4.0) as client:
        if k.get("SEOUL_SUBWAY_KEY") and station in TOWARD:   # each source fails on its own
            try:
                out["subway"] = await _remember(("arr", TOWARD[station]), ARRIVAL_TTL,
                                                lambda: arrivals(client, k["SEOUL_SUBWAY_KEY"], TOWARD[station]))
            except failures:
                pass
        if k.get("TMAP_APP_KEY"):
            bucket = at.strftime("%H") + str(at.minute // 10)
            try:
                out["trip"] = await _remember(("trip", origin_sid or "ORIGIN", station, bucket), ROUTE_TTL,
                                              lambda: route(client, k["TMAP_APP_KEY"], start, target[1:], at))
            except failures:
                pass
    if out["subway"] is not None or (out["trip"] and not out["trip"].get("none")):
        out["source"] = "LIVE"
    return out
