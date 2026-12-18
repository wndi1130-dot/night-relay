# rust-exception: existing pytest suite for the FastAPI server.
"""'예약 없이 들르기' and '아무 목적지' endpoints without keys: receipt required, bounded input, offline answers."""
from app.services import trip_plan
from app.tests.test_api_e2e import service, good


def test_places_and_trip_without_keys(service, monkeypatch, tmp_path):
    c, _, _ = service
    monkeypatch.setenv("NIGHT_RELAY_TRANSIT_ENV", str(tmp_path / "missing.env"))
    token = good(c.post("/api/pos/issue", json={"event_id": "trip1", "party": 2}))["token"]
    chip = good(c.post(f"/api/slip/{token}/places", json={"chip": "daiso", "start": "DEST_03"}))
    assert chip["query"] == "다이소" and chip["places"] == [] and chip["source"] == "ESTIMATE"
    assert chip["links"]["kakaomap"].startswith("https://map.kakao.com/link/search/")
    assert chip["links"]["google"].startswith("https://www.google.com/maps/search/?api=1&query=%EB%8B%A4")
    typed = good(c.post(f"/api/slip/{token}/places", json={"q": "종로 고시원"}))
    assert typed["query"] == "종로 고시원" and typed["places"] == []
    assert c.post(f"/api/slip/{token}/places", json={"chip": "casino"}).status_code == 400
    assert c.post(f"/api/slip/{token}/places", json={"q": "가" * 41}).status_code == 400
    assert c.post("/api/slip/not-a-receipt/places", json={"chip": "daiso"}).status_code == 404
    home = good(c.post(f"/api/slip/{token}/trip", json={"lat": 37.5704, "lon": 126.9918, "name": "종로고시원"}))
    assert home["source"] == "ESTIMATE" and home["taxi"]["fare"] > 4800 and home["transit"] == []
    assert home["links"]["car"]["naver"].startswith("nmap://route/car?")
    assert c.post(f"/api/slip/{token}/trip", json={"lat": 35.1, "lon": 129.0}).status_code == 400   # Busan
    assert c.post("/api/slip/not-a-receipt/trip", json={"lat": 37.57, "lon": 126.99}).status_code == 404
    station = good(c.post(f"/api/slip/{token}/trip", json={"station": "GANGNAM", "start": "DEST_03"}))
    assert station["to"]["name"] == "강남" and station["taxi"]["fare"] > 4800
    assert c.post(f"/api/slip/{token}/trip", json={"station": "NOWHERE"}).status_code == 404
    assert c.post(f"/api/slip/{token}/trip", json={"name": "좌표 없음"}).status_code == 400


def test_chip_words_stay_on_the_server():
    assert all(word and len(word) <= 10 for word, _ in trip_plan.CHIPS.values())
    assert "food" in trip_plan.CHIPS and "olive" in trip_plan.CHIPS
