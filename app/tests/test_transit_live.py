# rust-exception: existing pytest suite for the FastAPI server.
"""Live transit card: pure parsers, and the endpoint falling back to the timetable without keys. No network."""
from app.services import transit_live
from app.tests.test_api_e2e import service, good


ARRIVALS = {"errorMessage": {"code": "INFO-000"}, "realtimeArrivalList": [
    {"trainLineNm": "성수행 - 뚝섬방면", "barvlDt": "120", "arvlMsg2": "2분 후", "lstcarAt": "0"},
    {"trainLineNm": "잠실행 - 건대입구방면", "barvlDt": "300", "arvlMsg2": "5분 후", "lstcarAt": "1"},
    {"trainLineNm": "성수행 - 건대입구방면", "barvlDt": "0", "arvlMsg2": "전역 출발", "lstcarAt": "0"},
    {"trainLineNm": "삼성행 - 건대입구방면", "barvlDt": "90", "arvlMsg2": "1분 30초 후", "lstcarAt": "0"},
]}


def test_arrivals_keep_direction_soonest_first_and_last_train_flag():
    trains = transit_live.parse_arrivals(ARRIVALS, "건대입구")
    assert [t["to"] for t in trains] == ["삼성", "잠실"]          # unknown time (0 s) sorts last and is cut
    assert [t["sec"] for t in trains] == [90, 300]
    assert trains[1]["last"] is True and trains[0]["last"] is False
    assert transit_live.parse_arrivals(ARRIVALS, "뚝섬")[0]["to"] == "성수"


def test_arrivals_refusal_is_not_an_empty_live_answer():
    assert transit_live.parse_arrivals({"errorMessage": {"code": "INFO-200"}}, "건대입구") is None


def test_route_summary_and_no_route():
    body = {"metaData": {"plan": {"itineraries": [{"totalTime": 831, "transferCount": 0, "totalWalkTime": 420,
            "legs": [{"mode": "WALK", "sectionTime": 300}, {"mode": "SUBWAY", "route": "수도권2호선", "sectionTime": 411}]}]}}}
    trip = transit_live.parse_route(body)
    assert trip["min"] == 14 and trip["transfers"] == 0 and trip["walk"] == 7
    assert trip["legs"][1] == {"mode": "SUBWAY", "route": "수도권2호선", "min": 7}
    assert transit_live.parse_route({"result": {"status": 11}}) == {"none": True}


def test_endpoint_without_keys_says_timetable_and_needs_a_receipt(service, monkeypatch, tmp_path):
    c, _, _ = service
    monkeypatch.setenv("NIGHT_RELAY_TRANSIT_ENV", str(tmp_path / "missing.env"))
    token = good(c.post("/api/pos/issue", json={"event_id": "transit1", "party": 2}))["token"]
    card = good(c.get(f"/api/slip/{token}/transit", params={"to": "JAMSIL", "start": "DEST_03"}))
    assert card["source"] == "TIMETABLE" and card["subway"] is None and card["trip"] is None and card["to"] == "JAMSIL"
    assert c.get("/api/slip/not-a-receipt/transit", params={"to": "JAMSIL"}).status_code == 404
    unknown = good(c.get(f"/api/slip/{token}/transit", params={"to": "NOWHERE"}))
    assert unknown["source"] == "TIMETABLE"
