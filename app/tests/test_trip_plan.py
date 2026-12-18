# rust-exception: existing FastAPI·SQLite 앱의 pytest 묶음을 유지한다.
"""Contract for the 12-16 '집으로 · 아무 목적지' and '예약 없이 들르기' services: pure parsers over real TMAP
responses saved in fixtures/tmap (no key inside), and offline estimates that work with no key at all."""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.services import trip_plan as T

FIX = Path(__file__).parent / "fixtures" / "tmap"
KST = timezone(timedelta(hours=9))


def load(name):
    return json.loads((FIX / (name + ".json")).read_text(encoding="utf-8"))


def test_itinerary_names_every_bus_stop_and_transfer():
    trips = T.parse_itineraries(load("transit-myeonmok-2330"))
    assert 1 <= len(trips) <= 3
    bus = next(t for t in trips if t["legs"][1]["mode"] == "BUS")
    assert bus["transfers"] == 2 and bus["fare"] == 1500 and bus["min"] == 31
    modes = [leg["mode"] for leg in bus["legs"]]
    assert modes == ["WALK", "BUS", "WALK", "BUS", "WALK", "BUS", "WALK"]
    first = bus["legs"][1]
    # a bus leg says which bus, where to get on and off, and how many stops: what Naver shows
    assert first["line"] == "성동10" and first["kind"] == "마을" and first["color"] == "#53B332"
    assert first["from"]["name"] == "성수역4번출구" and first["to"]["name"] == "화양사거리SKV1센터"
    assert first["stops"] >= 1 and first["min"] >= 1
    assert isinstance(first["from"]["lat"], float) and isinstance(first["from"]["lon"], float)
    # walking legs carry minutes and metres; the first starts at the origin
    assert bus["legs"][0]["m"] == 267 and bus["legs"][0]["from"]["name"] == "출발지"


def test_itinerary_subway_line_is_short_and_sorted_fastest_first():
    trips = T.parse_itineraries(load("transit-myeonmok-2330"))
    assert [t["min"] for t in trips] == sorted(t["min"] for t in trips)
    sub = next(t for t in trips if any(l["mode"] == "SUBWAY" for l in t["legs"]))
    line = next(l for l in sub["legs"] if l["mode"] == "SUBWAY")
    assert line["line"] in ("2호선", "7호선") and line["kind"] == "지하철"
    assert line["from"]["name"] == "성수"


def test_no_route_and_broken_body_are_empty_lists():
    assert T.parse_itineraries({"result": {"status": 11, "message": "no route"}}) == []
    assert T.parse_itineraries({}) == []


def test_taxi_from_tmap_and_offline_estimate():
    taxi = T.parse_taxi(load("car-jongno"))
    assert taxi == {"min": 23, "km": 6.3, "fare": 10400, "line": [], "source": "LIVE"}
    # Seoul medium taxi: 4,800 won to 1.6 km, then 100 won per 131 m; night surcharge 20 % (22-23, 02-04) and
    # 40 % (23-02). Rounded to 100 won, labelled as an estimate.
    at = datetime(2026, 12, 18, 23, 30, tzinfo=KST)
    est = T.taxi_estimate(6341, at)
    assert est["source"] == "ESTIMATE" and est["km"] == 6.3
    assert est["fare"] == round((4800 + 100 * -(-(6341 - 1600) // 131) * T.TRAFFIC) * 1.4, -2)
    # calibration: the same trip measured on TMAP at 21:26 (10,200) and 22:00 (11,900), within 5 %
    assert abs(T.taxi_estimate(6341, datetime(2026, 12, 18, 21, 26, tzinfo=KST))["fare"] - 10200) <= 510
    assert abs(T.taxi_estimate(6341, datetime(2026, 12, 18, 22, 0, tzinfo=KST))["fare"] - 11900) <= 595
    assert T.taxi_estimate(1000, datetime(2026, 12, 18, 21, 0, tzinfo=KST))["fare"] == 4800
    assert T.taxi_estimate(1000, datetime(2026, 12, 18, 22, 30, tzinfo=KST))["fare"] == 5800   # 4800 x 1.2, rounded


def test_places_drop_car_parks_and_duplicates_and_keep_coordinates():
    places = T.parse_places(load("poi-daiso"), origin=(37.542749, 127.05424))
    assert places and len(places) <= 6
    assert all("주차장" not in p["name"] for p in places)
    assert len({p["name"] for p in places}) == len(places)
    p = places[0]
    assert set(p) >= {"name", "lat", "lon", "addr", "m"}
    assert isinstance(p["lat"], float) and p["m"] >= 0
    assert [x["m"] for x in places] == sorted(x["m"] for x in places)   # nearest first


def test_walk_route_has_minutes_and_a_short_line():
    walk = T.parse_walk(load("walk-station"))
    assert walk["min"] >= 1 and walk["m"] > 100
    assert 2 <= len(walk["line"]) <= 60 and all(len(pt) == 2 for pt in walk["line"])   # [lat, lon]


def test_handoff_links_use_only_public_formats():
    links = T.handoff(name="종로고시원", lat=37.5704, lon=126.9918, start=(37.542749, 127.05424), mode="transit")
    assert links["kakaomap"].startswith("https://map.kakao.com/link/to/")
    assert links["naver"].startswith("nmap://route/public?") and "appname=" in links["naver"]
    assert "dlat=37.5704" in links["naver"] and "slat=37.542749" in links["naver"]
    assert links["naver_web"].startswith("https://map.naver.com/p/search/")   # no app, or a PC
    car = T.handoff(name="종로고시원", lat=37.5704, lon=126.9918, start=(37.542749, 127.05424), mode="car")
    assert car["naver"].startswith("nmap://route/car?")
    assert links["google"] == ("https://www.google.com/maps/dir/?api=1&origin=37.542749,127.05424"
                               "&destination=37.5704,126.9918&travelmode=transit")
    assert car["google"] == "https://www.google.com/maps/search/?api=1&query=37.5704,126.9918"   # no car routes in Korea
    assert "kakaot" not in json.dumps(links) + json.dumps(car)   # Kakao T publishes no destination link


def test_small_hours_mark_trains_and_day_buses_and_sort_them_last():
    # TMAP answered a 02:00 search with line 2 as if trains ran; the plan must not present that as a way home.
    late = T.parse_itineraries(load("transit-jongno-0200"), at=datetime(2026, 12, 19, 2, 0, tzinfo=KST))
    assert late and all(t["asleep"] for t in late)
    early = T.parse_itineraries(load("transit-jongno-2330"), at=datetime(2026, 12, 18, 23, 30, tzinfo=KST))
    assert not any(t["asleep"] for t in early)
    night_bus = {"legs": [{"mode": "WALK"}, {"mode": "BUS", "line": "N26"}, {"mode": "WALK"}]}
    assert T.asleep(night_bus, datetime(2026, 12, 19, 2, 0, tzinfo=KST)) is False


def test_offline_plan_never_raises_and_says_estimate():
    import asyncio
    at = datetime(2026, 12, 18, 23, 30, tzinfo=KST)
    out = asyncio.run(T.plan((37.542749, 127.05424), (37.5704, 126.9918), "종로고시원", at, headers=None))
    assert out["source"] == "ESTIMATE" and out["transit"] == [] and out["walk"] is None   # 5.6 km: no walking card
    assert out["taxi"]["source"] == "ESTIMATE" and out["taxi"]["fare"] > 4800
    assert set(out["links"]) == {"transit", "car", "walk"}
    near = asyncio.run(T.plan((37.542749, 127.05424), (37.5446, 127.0557), "성수역", at.timestamp()))
    assert near["walk"]["min"] >= 1 and near["walk"]["source"] == "ESTIMATE"
    assert asyncio.run(T.search("다이소", (37.542749, 127.05424), headers=None)) == []


def test_only_live_trips_are_cached(monkeypatch):
    import asyncio
    calls = []

    async def fake(start, end, name, now, headers):
        calls.append(1)
        return {"source": "ESTIMATE" if len(calls) == 1 else "LIVE", "n": len(calls)}

    monkeypatch.setattr(T, "plan", fake)
    T._cache.clear()
    args = ((37.54, 127.05), (37.57, 126.99), "x", 1_800_000_000.0, {"x": "y"})
    assert asyncio.run(T.trip(*args))["source"] == "ESTIMATE"     # a failed call is not kept
    assert asyncio.run(T.trip(*args))["n"] == 2
    assert asyncio.run(T.trip(*args))["n"] == 2                   # the live answer is kept for ten minutes
    T._cache.clear()


def test_every_leg_carries_its_drawn_line_from_end_to_end():
    """The overview map joins legs into one route: walk -> ride -> transfer -> walk, with no gap at a stop."""
    for trip in T.parse_itineraries(load("transit-myeonmok-2330")):
        for leg in trip["legs"]:
            path = leg["path"]
            assert (1 if leg.get("same") else 2) <= len(path) <= 90   # a same-stop transfer is one point
            assert all(37.4 < a < 37.7 and 126.8 < b < 127.2 for a, b in path)
            assert T.metres(path[0], (leg["from"]["lat"], leg["from"]["lon"])) < 120
            assert T.metres(path[-1], (leg["to"]["lat"], leg["to"]["lon"])) < 120
        for a, b in zip(trip["legs"], trip["legs"][1:]):
            assert T.metres(a["path"][-1], b["path"][0]) < 150


def test_ride_shape_is_thinned_not_cut():
    raw = T._linestring(load("transit-jongno-2330")["metaData"]["plan"]["itineraries"][0]["legs"][1]["passShape"]["linestring"])
    out = T.thin(raw)
    assert len(out) < len(raw) and out[0] == [round(raw[0][0], 5), round(raw[0][1], 5)]
    assert out[-1] == [round(raw[-1][0], 5), round(raw[-1][1], 5)]
    # every dropped point stays within a few metres of the drawn line's vertices' neighbourhood
    assert max(min(T.metres(p, q) for q in out) for p in raw) < 1200
    assert len(T.thin(raw, 0.01, 12)) <= 12


def test_taxi_route_line_and_fare_from_one_answer():
    x = T.parse_taxi(load("car-jongno-full"))
    assert x["fare"] == 13100 and x["km"] == 7.9 and x["min"] == 27 and x["source"] == "LIVE"
    assert 10 <= len(x["line"]) <= 120
    assert T.metres(x["line"][0], (37.5446, 127.0557)) < 300 and T.metres(x["line"][-1], (37.5752, 127.0098)) < 300
    assert T.parse_taxi(load("car-jongno"))["line"] == []    # summary-only answer still parses


def test_plan_without_key_names_its_start_for_the_map():
    out = asyncio_run(T.plan((37.5446, 127.0557), (37.5752, 127.0098), "종로", datetime(2026, 12, 16, 22, tzinfo=KST)))
    assert out["from"] == {"lat": 37.5446, "lon": 127.0557} and out["source"] == "ESTIMATE"


def asyncio_run(coro):
    import asyncio
    return asyncio.run(coro)


def test_walk_legs_carry_turn_by_turn_directions():
    """Naver-style walking: each walk leg lists TMAP's own turn lines, tiny steps dropped, a same-stop transfer none."""
    legs = [l for t in T.parse_itineraries(load("transit-jongno-2330")) for l in t["legs"] if l["mode"] == "WALK"]
    steps = [s for l in legs for s in l["steps"]]
    assert any(s["m"] == 229 and s["turn"] == "R" and "우회전" in s["t"] for s in steps)
    assert all(s["m"] > 3 and len(s["t"]) <= 60 and s["turn"] in "LRXS" for s in steps)
    assert all(len(l["steps"]) <= 12 for l in legs)
    assert all(l["steps"] == [] for l in legs if l.get("same"))


def test_walk_route_lists_its_turns():
    w = T.parse_walk(load("walk-station"))
    assert [(s["m"], s["turn"]) for s in w["steps"]][:2] == [(229, "R"), (50, "R")]


def test_bus_leg_names_the_other_buses_on_the_same_stretch():
    legs = [l for t in T.parse_itineraries(load("transit-jongno-2330")) for l in t["legs"] if l["mode"] == "BUS"]
    b2016 = next(l for l in legs if l["line"] == "2016")
    assert b2016["alt"] == ["N62", "N73"]
    assert all("2016" not in l["alt"] or l["line"] != "2016" for l in legs) and all(len(l["alt"]) <= 3 for l in legs)


# ---- 12-16 independent review (Dot trip-review-820cace6e5): one test per confirmed defect
def test_huge_or_odd_numbers_never_raise():
    assert T._f(10 ** 400) == 0.0 and T._f("nan") == 0.0 and T._f(None) == 0.0
    body = {"features": [{"properties": {"totalTime": 10 ** 400, "totalDistance": 10 ** 400}}]}
    assert T.parse_taxi(body) is None or T.parse_taxi(body)["min"] >= 1


def test_a_leg_without_coordinates_draws_nothing_instead_of_a_line_to_0_0():
    assert T._leg_path({"start": {}, "end": {}}) == []
    assert T.thin([[0.0, 0.0], [37.5, 127.0], [37.6, 127.1]]) == [[37.5, 127.0], [37.6, 127.1]]


def test_thin_keeps_a_stretch_that_doubles_back():
    line = [[37.0, 127.0], [37.0, 127.002], [37.0, 127.001]]   # out 178 m, back 89 m on the same line
    assert T.thin(line) == line
    assert len(T.thin(line, 1.0, 1)) == 2 and len(T.thin(line, float("nan"))) == 3


def test_walk_answer_without_a_length_is_no_route():
    assert T.parse_walk({"features": [{"properties": {}}]}) is None


def test_live_taxi_without_a_fare_shows_an_estimate_not_zero(monkeypatch):
    async def no_fare(*a):
        return {"min": 27, "km": 7.9, "fare": 0, "line": [], "source": "LIVE"}

    async def nothing(*a):
        return None

    monkeypatch.setattr(T, "taxi", no_fare)
    monkeypatch.setattr(T, "itinerary", nothing)
    monkeypatch.setattr(T, "walk", nothing)
    at = datetime(2026, 12, 16, 22, 30, tzinfo=KST)
    out = asyncio_run(T.plan((37.5446, 127.0557), (37.5752, 127.0098), "종로", at, {"appKey": "x"}))
    assert out["taxi"]["fare"] == T.taxi_estimate(7900, at)["fare"] > 0 and out["taxi"]["source"] == "ESTIMATE"
    assert out["taxi"]["min"] == 27


def test_place_coordinates_are_taken_as_pairs():
    body = {"searchPoiInfo": {"pois": {"poi": [{"name": "A", "frontLat": "37.5", "frontLon": "", "noorLat": "37.6",
                                                 "noorLon": "127.1"}]}}}
    p = T.parse_places(body, (37.5, 127.0))[0]
    assert (p["lat"], p["lon"]) == (37.6, 127.1)


def test_typed_search_keeps_tmap_order_and_chips_sort_nearest():
    body = {"searchPoiInfo": {"pois": {"poi": [
        {"name": "먼 정답", "frontLat": "37.60", "frontLon": "127.10"},
        {"name": "가까운 식당", "frontLat": "37.545", "frontLon": "127.056"}]}}}
    assert [p["name"] for p in T.parse_places(body, (37.5446, 127.0557), nearest=False)] == ["먼 정답", "가까운 식당"]
    assert [p["name"] for p in T.parse_places(body, (37.5446, 127.0557))] == ["가까운 식당", "먼 정답"]


def test_cached_places_are_not_changed_by_another_guest(monkeypatch):
    shared = [{"name": "다이소 성수", "lat": 37.5450, "lon": 127.0560, "addr": "", "kind": "다이소", "m": 0}]

    async def fake(*a, **k):
        return shared

    monkeypatch.setattr(T, "search", fake)
    T._cache.clear()
    one = asyncio_run(T.nearby("daiso", "", (37.5446, 127.0557), {"appKey": "x"}, 1000.0))
    two = asyncio_run(T.nearby("daiso", "", (37.5449, 127.0561), {"appKey": "x"}, 1001.0))
    assert "links" not in shared[0] and shared[0]["m"] == 0
    assert one["places"][0]["m"] != two["places"][0]["m"]
    T._cache.clear()


def test_last_train_is_judged_at_boarding_time():
    trip = {"legs": [{"mode": "WALK", "min": 10}, {"mode": "SUBWAY", "line": "2호선", "min": 20}]}
    assert T.asleep(trip, datetime(2026, 12, 17, 0, 55, tzinfo=KST)) is True    # boards 01:05
    assert T.asleep(trip, datetime(2026, 12, 17, 0, 40, tzinfo=KST)) is False   # boards 00:50
    night = {"legs": [{"mode": "WALK", "min": 10}, {"mode": "BUS", "line": "N62", "min": 20}]}
    assert T.asleep(night, datetime(2026, 12, 17, 1, 30, tzinfo=KST)) is False
