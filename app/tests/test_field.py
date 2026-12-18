# rust-exception: existing FastAPI pytest fixture drives real HTTP and isolated SQLite.
"""A rehearsal must survive reload, reassignment, exceptions and departure."""
import csv
import io
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest

from app.engine import receipt
from app.tests.test_api_e2e import good, service

PHONE={"host":"192.168.42.30:8000"}


def issue(c, name="field-sale-001", party=2):
    return good(c.post("/api/pos/issue",json={"event_id":name,"party":party}))


def ask(c, token, *, auto=False, route="NONE", sid="DEST_03"):
    good(c.get("/api/counter/state"))
    url="/api/slip/"+token
    offer=good(c.get(url,params={"route":route}))
    item=next(r for r in offer["items"] if r["sid"]==sid)
    req=dict(sid=sid,party=offer["party"],version=item["version"],revision=offer["revision"],route=route,
             consent=auto,alt=item["alt"] if auto else None,alt_version=item["alt_version"] if auto else None)
    first=good(c.post(url+"/ask",json=req))
    assert first["status"]=="REQUESTED"
    assert good(c.post(url+"/ask",json=req))["replay"]
    return url


R=receipt.PACE["fast"]


def current(c):
    return good(c.get("/api/counter/state"))["current"][0]


def action(c, v, op, expected=200, **fields):
    return good(c.post("/api/counter/act",json={"sid":v["sid"],"res":v["res"],"action":op,**fields}),expected)


@contextmanager
def scoped(c, sid):
    pairing=good(c.post("/api/pos/pair",json={"scope":sid}))
    with httpx.Client(base_url=c.base_url,headers=PHONE,trust_env=False) as client:
        good(client.post("/api/counter/join",json={"key":pairing["key"]}))
        yield client


def seat(c):
    url=ask(c,issue(c)["token"],route="JAMSIL")
    v=current(c)
    assert action(c,v,"yes")["status"]=="HELD"
    return url,v,good(c.get(url))["code"]


def settle(c):
    url,v,code=seat(c)
    assert action(c,v,"check",code=code)["status"]=="CHECKED_IN"
    assert action(c,v,"pay",amount=18000)["status"]=="POSTED"
    return url,v


def test_resume_is_read_only_and_never_prints_a_claimed_receipt(service):
    c,_,clock=service
    assert good(c.post("/api/pos/resume",json={}))["receipt"] is None
    a=issue(c,party=1)
    assert good(c.get("/api/pos/paper"))["token"]==a["token"]
    url=ask(c,a["token"])
    v=current(c)
    action(c,v,"yes")
    pin=good(c.get(url))["code"]
    b=issue(c,"field-sale-002")
    assert good(c.get("/api/pos/paper"))["token"]==b["token"]
    for _ in range(3):
        copy=good(c.post("/api/pos/resume",json={"event_id":a["sale"]}))["receipt"]
        assert copy["token"]==a["token"] and copy["party"]==1 and not copy["printable"]
        assert copy["until"]==a["until"] and "code" not in copy
        assert good(c.get(url))["code"]==pin
    assert c.get("/api/pos/print/"+a["token"]).status_code==409
    assert good(c.get("/api/slip/"+b["token"]))["resume"] is True
    assert c.get("/resume-visit").headers["location"]=="/s/"+a["token"]
    with httpx.Client(base_url=c.base_url,trust_env=False) as stranger:
        assert stranger.get("/resume-visit").status_code==404
        assert not good(stranger.get("/api/slip/"+b["token"])).get("resume")
    assert good(c.post("/api/pos/resume",json={"event_id":"not-issued"}))["receipt"] is None
    events=good(c.get("/api/ops/state"))["events"]
    assert sum(e["kind"]=="ISSUED" for e in events)==2
    assert good(c.post(url+"/cancel",json={}))["status"]=="CANCELLED"
    assert c.get("/resume-visit").status_code==404
    clock.advance(900)
    assert good(c.get("/api/pos/paper"))["token"] is None
    assert c.get("/api/pos/print/"+b["token"]).status_code==409
    assert good(c.post("/api/pos/resume",json={"event_id":b["sale"]}))["receipt"]["printable"] is False


def test_void_and_reset_do_not_restore_an_old_sale(service):
    c,_,_=service
    a=issue(c)
    good(c.post("/api/pos/void/"+a["token"]))
    assert good(c.get("/api/pos/paper"))["token"] is None
    assert c.get("/api/pos/print/"+a["token"]).status_code==409
    assert good(c.post("/api/pos/resume",json={"event_id":a["sale"]}))["receipt"] is None
    good(c.post("/api/ops/demo/reset-all",json={}))
    assert good(c.post("/api/pos/resume",json={"event_id":a["sale"]}))["receipt"] is None
    assert c.get("/api/pos/print/"+a["token"]).status_code==404


def test_pair_status_matches_one_invitation_and_cancel_cannot_unpair_used_phone(service):
    c,_,clock=service
    def invite():
        return good(c.post("/api/pos/pair",json={"scope":"floor"}))["key"]
    def state(k):
        return good(c.post("/api/pos/pair-state",json={"key":k}))["status"]
    def close(k):
        return good(c.post("/api/pos/pair-close",json={"key":k}))["status"]
    a,b,cancelled,expired=[invite() for _ in range(4)]
    assert state(a)==state(b)=="WAITING"
    assert close(cancelled)=="CLOSED" and state(cancelled)=="CLOSED"
    with httpx.Client(base_url=c.base_url,headers=PHONE,trust_env=False) as phone:
        assert phone.post("/api/counter/join",json={"key":cancelled}).status_code==403
        good(phone.post("/api/counter/join",json={"key":a}))
        assert state(a)=="PAIRED" and state(b)=="WAITING"
        good(phone.get("/api/counter/state"))
        assert state(a)=="CONNECTED" and close(a)=="CONNECTED"
        assert len(good(phone.get("/api/counter/state"))["stores"])==len(receipt.ALL)
        clock.advance(180)
        assert state(expired)=="CLOSED" and state(a)=="PAIRED"
        good(c.post("/api/pos/unpair",json={}))
        assert state(a)=="CLOSED" and phone.get("/api/counter/state").status_code==403


@pytest.mark.parametrize("endpoint,method",[
    ("resume","post"),("paper","get"),("teams.csv","get"),("report","get"),
    ("pair-state","post"),("pair-close","post")])
def test_presenter_routes_private(service,endpoint,method):
    c,_,_=service
    url="/api/pos/"+endpoint
    res=c.get(url,headers=PHONE) if method=="get" else c.post(url,headers=PHONE,json={} if endpoint=="resume" else {"key":"not-an-invitation"})
    assert res.status_code==403


def test_shop_withdrawal_is_not_a_no_show_and_does_not_auto_relay(service):
    c,_,clock=service
    url=ask(c,issue(c)["token"],auto=True)
    v=current(c)
    assert action(c,v,"withdraw",409)["status"]=="NOT_HELD"
    action(c,v,"yes")
    code=good(c.get(url))["code"]
    with scoped(c,"DEST_07") as wrong:
        assert action(wrong,v,"withdraw",403)["status"]=="WRONG_COUNTER"
    with scoped(c,"DEST_03") as shop:
        assert action(shop,v,"withdraw")["status"]=="WITHDRAWN"
        assert action(shop,v,"withdraw")["status"]=="WITHDRAWN"
    clock.advance(45)
    ended=good(c.get(url))
    assert ended["status"]=="WITHDRAWN" and "code" not in ended
    assert action(c,v,"check",409,code=code)["status"]=="CODE_NOT_ACTIVE"
    assert not good(c.get("/api/counter/state"))["current"]
    assert not good(c.get("/api/pos/health"))["active"]
    report=good(c.get("/api/pos/report"))
    assert report["teams"]==report["attempts"]==report["withdrawn"]==1
    assert not report["no_shows"] and not report["paid"] and not report["relayed"]
    assert sum(r["kind"]=="STORE_WITHDRAWN" for r in good(c.get("/api/ops/state"))["events"])==1


def test_one_receipt_two_stores_one_team_one_payment(service):
    c,_,clock=service
    sale=issue(c)
    good(c.post("/api/slip/"+sale["token"]+"/browse",json={}))
    clock.advance(3)
    url=ask(c,sale["token"],auto=True,route="JAMSIL")
    backup=good(c.get(url))["chain"][0]
    clock.advance(R)
    good(c.get("/api/counter/state"))
    clock.advance(1)
    v=current(c)
    assert v["sid"]==backup
    clock.advance(5)
    action(c,v,"yes")
    pin=good(c.get(url))["code"]
    clock.advance(76)
    action(c,v,"check",code=pin)
    assert action(c,v,"withdraw",409)["status"]=="NOT_HELD"
    action(c,v,"pay",amount=18000)
    action(c,v,"leave")
    assert good(c.get(url))["departed"] is True
    report=good(c.get("/api/pos/report"))
    assert report["teams"]==report["arrivals"]==report["paid"]==report["relayed"]==1
    assert report["attempts"]==2 and report["first_accepted"]==0 and report["timeouts"]==1
    assert report["net_krw"]==18000 and report["accepted"]==1
    dashboard=good(c.get("/api/ops/state"))["stats"]
    assert dashboard["teams"]==1 and dashboard["attempts"]==2
    export=c.get("/api/pos/teams.csv")
    assert export.status_code==200 and export.content.startswith(b"\xef\xbb\xbf")
    plain=export.content.decode("utf-8-sig")
    rows=list(csv.DictReader(io.StringIO(plain)))
    assert len(rows)==1
    assert rows[0]["문의 횟수"]=="2" and rows[0]["수락까지 초"]==str(R+1+5)
    assert rows[0]["수락 후 입장까지 초"]=="76" and rows[0]["결제 순액(원)"]=="18000"
    assert rows[0]["첫 응답"]=="무응답" and rows[0]["탐색 후 문의까지 초"]=="3"
    for secret in (sale["sale"],sale["token"],v["res"],"JAMSIL","잠실","NR"+pin):
        assert secret not in plain and secret not in str(report)


def test_counter_refunds_are_scoped_replayable_and_allow_post_exit_correction(service):
    c,_,_=service
    url,v=settle(c)
    payload={"sid":v["sid"],"res":v["res"],"expected":18000,"amount":2000}
    path="/api/counter/refund"
    with scoped(c,"DEST_07") as wrong:
        assert wrong.post(path,json=payload).status_code==403
        assert not good(wrong.get("/api/counter/payments"))["items"]
    with scoped(c,"DEST_03") as shop:
        assert good(shop.get("/api/counter/payments"))["items"][0]["remaining"]==18000
        assert good(shop.post(path,json=payload))["remaining_krw"]==16000
        assert good(shop.post(path,json=payload))["status"]=="DUPLICATE_IGNORED"
        assert shop.post(path,json={**payload,"amount":3000}).status_code==409
        assert good(c.get(url))["amount"]==16000
        action(c,v,"leave")
        assert shop.post(path,json={**payload,"expected":16000,"amount":16001}).status_code==409
        assert good(shop.post(path,json={**payload,"expected":16000,"amount":16000}))["remaining_krw"]==0
        assert good(c.get(url))["status"]=="REFUNDED"
        assert not good(shop.get("/api/counter/payments"))["items"][0]["remaining"]
    stats=good(c.get("/api/pos/report"))
    assert stats["refund_krw"]==18000 and stats["net_krw"]==stats["paid"]==0
    totals=good(c.get("/api/ops/ledger"))
    assert totals["balanced"] and totals["fees"]==0 and len(totals["lines"])==9


def test_two_clerks_cannot_refund_the_same_balance_twice(service):
    c,_,_=service
    _,v=settle(c)
    gate=Barrier(2)
    def correct(amount):
        with httpx.Client(base_url=c.base_url,trust_env=False) as clerk:
            gate.wait(timeout=3)
            return clerk.post("/api/counter/refund",json={"sid":v["sid"],"res":v["res"],"expected":18000,"amount":amount}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(correct,[1500,4500]))==[200,409]
    ledger=good(c.get("/api/ops/ledger"))
    assert ledger["balanced"] and ledger["payment_net"] in (16500,13500) and len(ledger["lines"])==6


def test_prepare_is_atomic_and_replay_never_overwrites_live_service(service):
    c,_,clock=service
    url,v,code=seat(c)
    body={"event_id":"round-sat-01","party":1,"scenario":"late"}
    path="/api/pos/round"
    assert c.post(path,json=body,headers=PHONE).status_code==403
    assert good(c.post(path,json=body),409)["status"]=="ACTIVE_EXISTS"
    assert good(c.get("/api/pos/health"))["day"]=="DAY"
    assert good(c.get(url))["code"]==code
    action(c,v,"check",code=code)
    action(c,v,"pay",amount=18000)
    action(c,v,"leave")
    fresh=good(c.post(path,json=body))
    t=fresh["token"]
    assert good(c.get("/api/pos/health"))["clock"]=="22:25"
    assert good(c.get("/api/slip/"+t))["party"]==1
    current_url=ask(c,t,sid="DEST_07")
    before=good(c.get(current_url))
    clock.advance(2)
    replay=good(c.post(path,json=body))
    assert replay["token"]==t and replay["replay"] and not replay["printable"]
    assert good(c.get(current_url))["deadline"]==before["deadline"]
    assert c.post(path,json={**body,"scenario":"normal"}).status_code==409
    assert good(c.get("/api/ops/ledger"))["payment_net"]==18000


def test_prepare_refuses_the_one_second_handoff_gap(service):
    c,_,clock=service
    url=ask(c,issue(c)["token"],auto=True)
    clock.advance(R)
    good(c.get("/api/counter/state"))
    assert good(c.get(url))["status"]=="SWITCHING"
    body={"event_id":"round-new-gap","party":2,"scenario":"normal"}
    assert good(c.post("/api/pos/round",json=body),409)["status"]=="ACTIVE_EXISTS"
    clock.advance(1)
    assert good(c.get(url))["leg"]==2


def test_historical_rehearsal_freezes_only_the_public_clock_and_never_makes_a_live_capture(service):
    c,web,clock=service
    def prepare(scenario):
        result=good(c.post("/api/pos/round",json={"scenario":scenario,"party":2,"event_id":"round-"+scenario}))
        return result["token"]
    def ops():
        return good(c.get("/api/ops/state"))
    before=ops()["latest_observation"]
    good(c.get("/api/counter/state"))
    t=prepare("city")
    s=ops()
    sample=s["gate_snapshot"]
    assert sample["source_mode"]=="REPLAY" and sample["usable"] and sample["age_sec"]==276
    assert sample["ppltn_time"]=="2026-12-15 21:00" and sample["evaluation_time"]=="2026-12-15 21:04:36"
    assert (sample["pop_min"],sample["pop_max"])==(22000,24000)
    assert s["clock"]=="21:05" and s["day"]=="DAY"
    url=ask(c,t)
    assert good(c.get(url))["source"]=="REPLAY"
    v=current(c)
    assert action(c,v,"yes")["status"]=="HELD"
    clock.advance(899)
    assert good(c.get(url))["status"]=="HELD"
    clock.advance(1)
    assert good(c.get(url))["status"]=="EXPIRED"
    assert ops()["gate_snapshot"]["staleness_min"]==4.6
    good(c.get("/api/counter/state"))
    t=prepare("past")
    denied=good(c.get("/api/slip/"+t))
    assert denied["reason"]=="HELD_BY_STALENESS" and not denied["items"] and denied["source"]=="REPLAY"
    assert denied["clock"]=="21:21"
    assert good(c.get("/api/counter/state"))["gate"]=="HELD_BY_STALENESS"
    s=ops()
    assert s["gate_snapshot"]["age_sec"]==1208 and not s["gate_snapshot"]["usable"]
    assert s["gate_snapshot"]["evaluation_time"]=="2026-12-15 21:20:08"
    assert not good(c.get("/api/pos/health"))["active"]
    assert good(c.get("/api/slip/"+prepare("normal")))["source"]=="SIMULATION"
    assert ops()["latest_observation"]==before
    with web.state.database.transaction(False) as db:
        assert not db.execute("SELECT 1 FROM captures").fetchone()
    assert c.post("/api/ops/faults",json={"source":"REPLAY_CITY"}).status_code==400
    good(c.post("/api/ops/demo/reset-all",json={}))
    assert not good(c.get("/api/pos/report"))["teams"]
    good(c.post("/api/ops/faults",json={"source":"OBSERVED"}))
    assert not ops()["gate_snapshot"]["usable"]


def test_research_queue_covers_all_receipt_stores_without_changing_original_suggestions(service):
    c,_,_=service
    before=good(c.get("/api/ops/state"))
    stores={s["store_id"] for s in before["stores"]}
    assert {"DEST_03","DEST_07","DEST_10","DEST_11","DEST_12","DEST_13","DEST_14","DEST_15"}<=stores
    assert {a["store_id"] for a in before["recommendations"]}<=set("DEST_%02d"%i for i in range(10))
    url=ask(c,issue(c)["token"],auto=True,sid="DEST_10")
    v=current(c)
    assert v["name"]=="연탄마루"
    visit={"res_id":v["res"],"store_id":v["sid"]}
    assert good(c.post("/api/merchant/decision",json={**visit,"accept":True}))["status"]=="HELD"
    code=good(c.get(url))["code"]
    good(c.post("/api/merchant/checkin",json={"store_id":v["sid"],"checkin_code":code}))
    good(c.post("/api/merchant/release",json=visit))
    assert c.post("/api/pos/round",json={"event_id":"following","party":2,"scenario":"normal"}).status_code==200
    assert good(c.get(url))["status"]=="LEFT"


def test_closing_a_shop_mid_inquiry_does_not_leave_a_pending_handoff(service):
    c,_,clock=service
    url=ask(c,issue(c)["token"],auto=True)
    state=good(c.get("/api/counter/state"))
    target=next(x for x in state["stores"] if x["sid"]=="DEST_03")
    good(c.post("/api/counter/duty",json={"sid":target["sid"],"mode":"CLOSED","version":target["version"]}))
    assert good(c.get(url))["status"]=="STOPPED"
    assert c.post("/api/pos/reopen",json={}).status_code==200
    clock.advance(32)
    assert not good(c.get("/api/counter/state"))["current"]
    assert good(c.get("/api/pos/report"))["relayed"]==0


def test_switching_the_same_phone_retires_the_old_grant_immediately(service):
    c,_,_=service
    with scoped(c,"floor") as phone:
        assert len(good(phone.get("/api/counter/state"))["stores"])==len(receipt.ALL)
        original=phone.cookies.get("nr_counter")
        new=good(c.post("/api/pos/pair",json={"scope":"DEST_07"}))
        assert phone.post("/api/counter/join",json={"key":"invalid"}).status_code==403
        assert len(good(phone.get("/api/counter/state"))["stores"])==len(receipt.ALL)
        good(phone.post("/api/counter/join",json={"key":new["key"]}))
        assert [v["sid"] for v in good(phone.get("/api/counter/state"))["stores"]]==["DEST_07"]
        health=good(c.get("/api/pos/health"))
        assert health["online"]==["DEST_07"] and health["paired"]==1
        assert c.get("/api/counter/state",headers={**PHONE,"cookie":"nr_counter="+original}).status_code==403


def test_presenter_can_find_the_current_team_after_showing_a_new_paper(service):
    c,_,_=service
    assert good(c.post("/api/pos/resume",json={"active":True}))["receipt"] is None
    url,v,pin=seat(c)
    newer=issue(c,"field-new2")
    last=good(c.post("/api/pos/resume",json={}))["receipt"]
    assert last["token"]==newer["token"] and last["printable"]
    current=good(c.post("/api/pos/resume",json={"active":True}))["receipt"]
    assert current["token"]==url.split("/")[-1] and not current["printable"] and "code" not in current
    assert good(c.get(url))["code"]==pin
    good(c.post(url+"/cancel",json={}))
    assert good(c.post("/api/pos/resume",json={"active":True}))["receipt"] is None
