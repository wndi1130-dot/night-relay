# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
import json
import socket
import threading
import time
import asyncio
from contextlib import contextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn

from app.catalog import VENUES
from app.main import create_app,ticket_base
from app.services import seoul_api, experiment
from app.engine.common import RuleError
from app.db import config
from app.services.seoul_api import parse_public,snapshot,at_kst

ASK={"dest_store_id":"DEST_03","origin_store_id":"ORIG_01","transit_dest":"JAMSIL",
     "party_size":2,"request_id":"guest001"}


@pytest.fixture
def service(tmp_path,clock,request):
    server_app=create_app(tmp_path/"시험 자료"/"api.db",clock,base="http://192.168.42.30:8000",
                          legacy_guest=getattr(request,"param",False))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1",0))
        cfg=uvicorn.Config(server_app,host="127.0.0.1",port=0,proxy_headers=False,ws="none",
                           log_level="error",access_log=False,timeout_graceful_shutdown=2)
        server=uvicorn.Server(cfg)
        thread=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True)
        thread.start()
        try:
            until=time.monotonic()+8
            while not server.started and thread.is_alive() and time.monotonic()<until:
                time.sleep(.01)
            assert server.started
            url=f"http://127.0.0.1:{sock.getsockname()[1]}"
            with httpx.Client(base_url=url,timeout=15,trust_env=False) as client:
                yield client,server_app,clock
        finally:
            server.should_exit=True
            thread.join(timeout=6)
            assert not thread.is_alive()


def good(response,code=200):
    assert response.status_code==code,response.text[:400]
    return response.json()


def accept(c):
    r=good(c.post("/api/relay/hold",json=ASK),201)
    assert r["status"]=="REQUESTED" and not r["checkin_code"] and r["remaining_sec"]==30
    res=r["res_id"]
    decision={"res_id":res,"store_id":"DEST_03","accept":True}
    answer=good(c.post("/api/merchant/decision",json=decision))
    assert answer["status"]=="HELD" and not answer["checkin_code"]
    r=good(c.get("/api/relay/status/"+res))
    assert r["remaining_sec"]==900
    return r


def test_four_pages_200_and_offline_css(service):
    c,_,_=service
    for path in ["/r/ORIG_01","/merchant/DEST_03","/ops","/ops/ledger","/ops/cards","/ops/pilot"]:
        r=c.get(path)
        assert r.status_code==200
        assert '<script src="https://' not in r.text and 'href="https://cdn' not in r.text
        assert '/static/style.css' in r.text and "no-store" in r.headers["cache-control"]
    assert c.get("/api/ops/qr/ORIG_01").content.startswith(b"\x89PNG")
    assert good(c.get("/api/ops/state"))["base_url"]=="http://192.168.42.30:8000"
    locales=[good(c.get("/static/"+l+".json")) for l in ["ko","en","ja","zh"]]
    for loc in locales:
        assert set(loc)==set(locales[0])
        assert len(loc["shops"])==10 and len(loc["stations"])==8


def test_end_to_end_demo_flow_and_auto_fallback(service):
    c,_,clock=service
    good(c.post("/api/ops/demo/reset-contention",json={}))
    data=good(c.post("/api/ops/demo/run-contention",json={}))
    assert {v["status"] for v in data["results"]}=={"HELD","HELD_FALLBACK"}
    assert {v["dest"] for v in data["results"]}=={"DEST_03","DEST_04"}
    r=next(r for r in data["results"] if r["dest"]=="DEST_03")
    assert r["remaining_sec"]==10
    body={"store_id":r["dest"],"checkin_code":r["checkin_code"]}
    assert good(c.post("/api/merchant/checkin",json=body))["status"]=="CHECKED_IN"
    assert c.post("/api/merchant/checkin",json=body).status_code==409
    pay={"res_id":r["res_id"],"store_id":r["dest"],"amount_krw":18000,"idempotency_key":"p","order_id":"o"}
    assert good(c.post("/api/merchant/settle",json=pay))["total_6"]==1080
    assert good(c.post("/api/ops/ledger/test-duplicate",json={}))["status"]=="DUPLICATE_IGNORED"
    assert good(c.post("/api/ops/ledger/test-collusion",json={}))["status"]=="HELD_RECIPROCAL_LOOP_24H"
    for k,amt,code in [("r1",1000,200),("r2",17500,409),("r3",17000,200)]:
        good(c.post("/api/ops/ledger/refund",json={"order_id":"o","amount_krw":amt,"idempotency_key":k}),code)
    t=good(c.get("/api/ops/ledger"))
    assert t["balanced"] and t["payment_net"]==t["fees"]==0 and t["held_count"]==1
    assert all(v["balance"]==0 for v in t["accounts"])
    assert len(t["lines"])==9
    clock.advance(11)
    state=good(c.get("/api/ops/state"))
    assert state["stats"]["no_shows"]==1
    assert state["stats"]["paid"]==0
    assert good(c.post("/api/merchant/release",json={"store_id":"DEST_03","res_id":r["res_id"]}))["status"]=="TABLE_CLEARED"


def test_request_accept_guest_isolation_and_idempotence(service):
    c,app,clock=service
    r=accept(c)
    other=httpx.Client(base_url=c.base_url,trust_env=False)
    with other:
        assert other.get("/api/relay/status/"+r["res_id"]).status_code==404
        assert other.post("/api/relay/cancel/"+r["res_id"],json={}).status_code==404
        blocked=good(other.post("/api/relay/hold",json=ASK),409)
        assert blocked["status"]=="SOLD_OUT" and blocked["alternatives"]
    assert good(c.post("/api/relay/hold",json=ASK),201)["replay"] is True
    assert c.post("/api/relay/hold",json=dict(ASK,party_size=1)).status_code==409
    assert c.post("/api/merchant/checkin",json={"store_id":"DEST_04","checkin_code":r["checkin_code"]}).status_code==409
    assert c.post("/api/merchant/seats",json={"store_id":"DEST_03","set_seats":2}).status_code==409
    assert good(c.post("/api/relay/cancel/"+r["res_id"],json={}))["status"]=="CANCELLED"
    assert good(c.post("/api/relay/cancel/"+r["res_id"],json={}))["status"]=="CANCELLED"
    s=good(c.get("/api/ops/state"))["stores"][3]
    assert s["mode"]=="ASK" and s["physical"]==VENUES["DEST_03"].table   # 12-16: the cancelled table takes inquiries again
    assert good(c.post("/api/merchant/seats",json={"store_id":"DEST_03","mode":"ASK","version":s["version"]}))["mode"]=="ASK"
    assert c.post("/api/merchant/seats",json={"store_id":"DEST_03","mode":"CLOSED","version":s["version"]}).status_code==409
    clock.advance(3600)
    assert good(c.get("/api/ops/state"))["stores"][3]["mode"]=="CLOSED"


def test_timeout_and_late_accept_cannot_revive_request(service):
    c,_,clock=service
    r=good(c.post("/api/relay/hold",json=ASK),201)
    clock.advance(30)
    decision={"store_id":"DEST_03","res_id":r["res_id"],"accept":True}
    assert c.post("/api/merchant/decision",json=decision).status_code==409
    assert good(c.get("/api/relay/status/"+r["res_id"]))["status"]=="TIMED_OUT"
    assert good(c.get("/api/ops/state"))["stats"]["timeouts"]==1


def test_owner_acceptance_rechecks_clock_and_quiet_stop(service):
    c,_,clock=service
    good(c.post("/api/ops/faults",json={"day":"SAT","sim_clock_hhmm":"22:21"}))
    r=good(c.post("/api/relay/hold",json=ASK),201)
    good(c.post("/api/ops/faults",json={"sim_clock_hhmm":"22:22"}))
    decision={"store_id":"DEST_03","res_id":r["res_id"],"accept":True}
    assert good(c.post("/api/merchant/decision",json=decision))["status"]=="STOPPED"
    good(c.post("/api/ops/demo/reset-all",json={}))
    v=accept(c)
    good(c.post("/api/ops/faults",json={"quiet_stop":True}))
    assert good(c.get("/api/relay/status/"+v["res_id"]))["status"]=="STOPPED"
    assert c.post("/api/merchant/checkin",json={"store_id":"DEST_03","checkin_code":v["checkin_code"]}).status_code==409


def test_confirmation_rechecks_tighter_quiet_deadline(service):
    c,_,_=service
    r=good(c.post("/api/relay/hold",json=ASK),201)
    good(c.post("/api/ops/faults",json={"quiet_deadline":"22:00"}))
    assert good(c.post("/api/merchant/decision",json={"store_id":"DEST_03","res_id":r["res_id"],"accept":True}))["status"]=="STOPPED"


def test_no_instant_offer_when_leaving_race(service):
    c,_,clock=service
    for change in ({"source":"OBSERVED"},{"source":"ARCHIVE"},{"hold_ttl_sec":900}):
        good(c.post("/api/ops/demo/reset-contention",json={}))
        good(c.post("/api/ops/faults",json=change))
        assert all(s["mode"]!="OPEN" for s in good(c.get("/api/ops/state"))["stores"])
        good(c.post("/api/ops/faults",json={"source":"DEMO"}))
        assert c.post("/api/relay/hold",json=ASK).status_code==409


def test_new_service_day_cannot_inherit_pending_offer(service):
    c,_,clock=service
    r=good(c.post("/api/relay/hold",json=ASK),201)
    good(c.post("/api/ops/faults",json={"day":"SAT","sim_clock_hhmm":"22:25"}))
    assert good(c.get("/api/relay/status/"+r["res_id"]))["status"]=="STOPPED"
    change={"store_id":"DEST_03","res_id":r["res_id"],"accept":True}
    assert c.post("/api/merchant/decision",json=change).status_code==409
    assert not good(c.get("/api/ops/state"))["reservations"]


@pytest.mark.parametrize("service",[True],indirect=True,ids=["legacy-guest-lab"])
def test_remote_visitor_can_only_use_guest_flow(service):
    c,webapp,clock=service
    async def visitor():
        link=httpx.ASGITransport(app=webapp,client=("192.168.42.31",48100))
        async with httpx.AsyncClient(transport=link,base_url="http://192.168.42.30:8000") as guest:
            assert (await guest.get("/r/ORIG_01")).status_code==200
            for url in ("/ops","/ops/cards","/merchant/DEST_03","/api/ops/state","/api/ops/events.csv"):
                assert (await guest.get(url,headers={"host":"127.0.0.1:8000"})).status_code==403
            r=good(await guest.post("/api/relay/hold",json=ASK),201)
            payload={"res_id":r["res_id"],"store_id":"DEST_03","accept":True}
            assert (await guest.post("/api/merchant/decision",json=payload)).status_code==403
            good(c.post("/api/merchant/decision",json=payload))
            now=good(await guest.get("/api/relay/status/"+r["res_id"]))
            assert now["status"]=="HELD" and now["checkin_code"].startswith("NR")
            assert c.get("/api/relay/status/"+r["res_id"]).status_code==404
    asyncio.run(visitor())


def test_input_rejections_and_staff_boundary(service):
    c,app,_=service
    for n in (0,-1,True,5,1.2,"2"):   # 12-16: three or four people are a valid party
        assert good(c.post("/api/relay/recommend",json={"party_size":n}),400)["status"]=="REJECTED_INVALID_SEATS"
    for v in ("25:00","17:00","23:99","16:xx"):
        assert c.post("/api/ops/faults",json={"sim_clock_hhmm":v}).status_code==400
    assert c.post("/api/ops/faults",json={"public_gate_enabled":False}).status_code==400
    assert c.post("/api/merchant/seats",json={"store_id":"DEST_03","mode":"OPEN"}).status_code==409
    assert c.post("/api/merchant/seats",json={"store_id":"DEST_03","delta":-1,"set_seats":2}).status_code==400
    assert c.post("/api/ops/demo/reset-all",json={},headers={"origin":"https://example.com"}).status_code==403
    assert c.get("/api/ops/state",headers={"host":"192.168.1.45:8000"}).status_code==403
    stale_link=c.get("/r/ORIG_01",headers={"host":"192.168.1.45:8000"})
    assert stale_link.status_code==410 and "새 영수증" in stale_link.text
    assert c.get("/merchant/DEST_01",headers={"host":"external.domain"}).status_code==403
    assert c.post("/api/relay/hold",json={**ASK,"slot_id":"SLOT_DEST_04"}).status_code==400
    assert c.post("/api/relay/hold",json={**ASK,"origin_store_id":"unknown"}).status_code==400
    assert c.get("/api/ops/qr/invalid").status_code==404
    assert not good(c.get("/api/ops/state"))["reservations"]
    for v in ["http://0.0.0.0","http://user:pass@192.168.3.12","https://foo.example.org","http://8.8.8.8"]:
        with pytest.raises(ValueError):
            ticket_base(v)


def test_no_automatic_claims_or_charge_and_pilot_survives_reset(service):
    c,app,_=service
    pilot=good(c.get("/api/ops/pilot"))
    assert pilot["filled"]==0 and pilot["mean_difference"] is None and pilot["p_two_sided"] is None
    for i in range(1,15):
        pair=[v for v in pilot["rows"] if v["pair"]==i]
        assert {r["arm"] for r in pair}=={"QR","VOICE"}
    v={k:0 for k in experiment.FIELDS}
    assert c.post("/api/ops/pilot",json={"night":pilot["rows"][0]["night"],"values":dict(v,arrivals=2)}).status_code==400
    for row in pilot["rows"]:
        value=9200000 if row["arm"]=="QR" else 10000000
        data=good(c.post("/api/ops/pilot",json={"night":row["night"],"values":dict(v,total_sales=value)}))
    assert data["pairs"]==14 and data["mean_difference"]==-800000
    assert data["p_two_sided"]==2/(2**14) and data["can_charge"] is False
    assert data["incremental_share"] is None
    good(c.post("/api/ops/demo/reset-all",json={}))
    assert good(c.get("/api/ops/pilot"))["filled"]==28
    lines=c.get("/api/ops/pilot.csv").content.decode("utf-8-sig").splitlines()
    assert len(lines)==29 and lines[0].startswith("계획일")
    assert good(c.get("/api/ops/ablation"))["modes"][3]["total_requests"]==3000


def test_import_missing_masked_and_wrong_poi(database,clock):
    record={"AREA_NM":"성수카페거리","AREA_CD":"POI068","AREA_CONGEST_LVL":"보통",
            "REPLACE_YN":"N","PPLTN_TIME":at_kst(clock()).strftime("%Y-%m-%d %H:%M"),
            "AREA_PPLTN_MIN":"35000","AREA_PPLTN_MAX":"37000"}
    def as_pop(**changed):
        return {"RESULT":{"RESULT.CODE":"INFO-000"},"SeoulRtd.citydata_ppltn":[dict(record,**changed)]}
    for fields in ({"AREA_CD":"POI009"},{"AREA_NM":"광화문·덕수궁"},{"REPLACE_YN":"Y"},
                   {"AREA_CONGEST_LVL":"모름"},{"AREA_PPLTN_MIN":"38000"},{"PPLTN_TIME":None}):
        with pytest.raises(RuleError):
            parse_public(as_pop(**fields),{},clock())
    item=parse_public(as_pop(),{"RESULT":{"resultCode":"INFO-000"},"AREA_CD":"POI009"},clock())
    assert item["commercial"] is None
    with database.transaction() as db:
        assert not snapshot(db,dict(config(db),source="OBSERVED"),clock())["usable"]
        db.execute("INSERT INTO captures(at,sample) VALUES(?,?)",(clock(),json.dumps(item)))
        for diff,usable in ((-1,False),(0,True),(900,True),(901,False)):
            sample=snapshot(db,dict(config(db),source="OBSERVED"),clock()+diff)
            assert sample["usable"]==usable
        assert not snapshot(db,dict(config(db),source="ARCHIVE"),clock())["usable"]
    assert seoul_api.cultural_events({"culturalEventInfo":{"RESULT":{"CODE":"INFO-000"},"row":[
            {"GUNAME":"성동구","TITLE":"테스트","END_DATE":"2026-12-19"}]}})[0]["text_time"]==""


def test_mock_capture_fails_closed_and_cache_is_stamped(service,monkeypatch):
    c,app,clock=service
    async def good_observation():
        return {"area_nm":"성수카페거리","area_cd":"POI068","source":"PUBLIC_WEB",
                "congest_lvl":"보통","pop_min":25000,"pop_max":27000,
                "ppltn_time":at_kst(clock()).strftime("%Y-%m-%d %H:%M")}
    monkeypatch.setattr(seoul_api,"from_web",good_observation)
    assert good(c.post("/api/ops/observe",json={}))["status"]=="CAPTURED"
    assert good(c.post("/api/ops/observe",json={}))["status"]=="CACHED"
    good(c.post("/api/ops/faults",json={"source":"OBSERVED"}))
    assert good(c.get("/api/ops/state"))["gate_snapshot"]["source_mode"]=="LIVE_WEB"
    clock.advance(901)
    assert good(c.post("/api/relay/recommend",json={}))["status"]=="HELD_BY_STALENESS"
    async def unavailable():
        raise OSError()
    monkeypatch.setattr(seoul_api,"from_web",unavailable)
    assert c.post("/api/ops/observe",json={}).status_code==503
    assert good(c.get("/api/ops/state"))["gate_snapshot"]["source_mode"]=="SNAPSHOT"
