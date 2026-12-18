# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""Business boundaries with independent guest and operator identities and actual HTTP transport."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import httpx
import pytest

from app.engine import receipt, policy, relay, ledger
from app.engine.common import RuleError
from app.tests.test_api_e2e import service, good


# The relay demo added eight tables. These boundary tests keep the original eight so that each
# keeps checking its single backup; the relay tests below use every table.
LEGACY=("DEST_03","DEST_07","DEST_10","DEST_11","DEST_12","DEST_13","DEST_14","DEST_15")
R=receipt.PACE["fast"]


def open_counter(db,c,ids=LEGACY):
    receipt.pulse(db,c(),"tablet",ids)


def order(db,c,alias="one",user="guest",auto=True,sid="DEST_03",route="NONE",adult=False):
    r=receipt.issue(db,c(),alias,"ORIG_01",2)
    quote=receipt.state(db,c(),r["token"],user,None,route)
    row=next(a for a in quote["items"] if a["sid"]==sid)
    data=dict(sid=sid,party=2,version=row["version"],revision=quote["revision"],route=route,
              consent=auto,alt=row["alt"] if auto else None,
              alt_version=row["alt_version"] if auto else None,adult=adult)
    return r["token"],data


def sweep(db,c):
    relay.expire(db,c())
    receipt.after_expiration(db,c())


def active(db,token):
    return receipt.last_visit(db,receipt.record(db,token))


def test_browse_counts_receipts_not_previews_or_devices(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,spec=order(db,clock)
        def counts():
            return tuple(db.execute("SELECT (SELECT COUNT(*) FROM impressions),"
                         "(SELECT COUNT(*) FROM events WHERE kind='SLIP_BROWSED')").fetchone())
        assert counts()==(0,0)
        receipt.browse(db,clock(),token)
        receipt.browse(db,clock(),token)
        assert counts()==(1,1)
        assert not receipt.record(db,token)["owner"]
        receipt.ask(db,clock(),token,"one",spec)
        assert counts()==(1,1)


def test_rehearsal_reset_breaks_same_second_qr_replay(database,clock):
    with database.transaction() as db:
        old=receipt.issue(db,clock(),"repeat-id","ORIG_01",2)["token"]
        relay.reset(db,clock())
        new=receipt.issue(db,clock(),"repeat-id","ORIG_01",2)["token"]
        assert old!=new and receipt.issue(db,clock(),"repeat-id","ORIG_01",2)["token"]==new
        with pytest.raises(RuleError,match="UNKNOWN_RECEIPT"):
            receipt.record(db,old)


def test_presentation_does_not_disclose_private_code_or_return_station(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,req=order(db,clock,route="JAMSIL")
        receipt.ask(db,clock(),token,"guest",req)
        visit=active(db,token)
        relay.decide(db,clock(),"DEST_03",visit["res_id"],True)
        me=receipt.state(db,clock(),token,"guest")
        another=receipt.state(db,clock(),token,"another")
        desk=receipt.state(db,clock(),token,"presenter",screen=True)
        assert me["route"]=="JAMSIL" and len(me["code"])==6
        assert another=={"status":"CLAIMED","now":clock()}
        assert desk["mirror"] and desk["sid"]=="DEST_03" and "code" not in desk
        assert desk["route"]=="NONE" and desk["rail"] is None and desk["margin"] is None
        with pytest.raises(RuleError):
            receipt.stop(db,clock(),token,"presenter")


def test_sale_previews_membership_and_expiry(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,spec=order(db,clock)
        replay=receipt.issue(db,clock(),"one","ORIG_01",2)
        assert replay["replay"] and replay["token"]==token
        with pytest.raises(RuleError,match="IDEMPOTENCY_CONFLICT"):
            receipt.issue(db,clock(),"one","ORIG_01",1)
        assert len(token)==22
        for person in ("preview","scanner","guest"):
            assert receipt.state(db,clock(),token,person)["status"]=="READY"
        assert not receipt.record(db,token)["owner"]
        clock.advance(900)
        assert receipt.state(db,clock(),token,"guest")["status"]=="LAPSED"
        with pytest.raises(RuleError,match="LAPSED"):
            receipt.ask(db,clock(),token,"guest",spec)


def test_idempotence_and_claim_on_post(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock)
        assert receipt.ask(db,clock(),token,"a",data)["status"]=="REQUESTED"
        assert receipt.ask(db,clock(),token,"a",data)["replay"]
        assert receipt.state(db,clock(),token,"b")=={"status":"CLAIMED","now":clock()}
        for owner,code in (("b","CLAIMED"),("a","IDEMPOTENCY_CONFLICT")):
            with pytest.raises(RuleError,match=code):
                receipt.ask(db,clock(),token,owner,dict(data,party=1))
        assert db.execute("SELECT count(*) FROM receipt_steps").fetchone()[0]==1


def test_eight_phones_one_qr(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock)
    barrier=Barrier(8,timeout=5)
    def race(i):
        barrier.wait()
        try:
            with database.transaction() as db:
                return receipt.ask(db,clock(),token,str(i),data)["status"]
        except RuleError as err:
            return err.status
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=list(pool.map(race,range(8)))
    assert sorted(results)==["CLAIMED"]*7+["REQUESTED"]


def test_timeout_routes_once_only_and_rechecks_after_restart(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock)
        assert data["alt"]=="DEST_07"
        receipt.ask(db,clock(),token,"g",data)
        first=active(db,token)
        clock.advance(R)
        sweep(db,clock)
        with pytest.raises(RuleError,match="REQUEST_OVER"):
            relay.decide(db,clock(),"DEST_03",first["res_id"],True)
        assert receipt.state(db,clock(),token,"g")["status"]=="SWITCHING"
    clock.advance(1)
    database.initialize(clock())
    with database.transaction() as db:
        open_counter(db,clock)
        sweep(db,clock)
        next_=active(db,token)
        assert next_["leg"]==2 and next_["dest"]==data["alt"]
        for n in (0,0,R,1,80):
            clock.advance(n)
            sweep(db,clock)
        assert db.execute("SELECT count(*) FROM visits").fetchone()[0]==2
        assert db.execute("SELECT count(*) FROM visits WHERE released IS NULL").fetchone()[0]==0
        assert receipt.state(db,clock(),token,"g")["status"]=="EXHAUSTED"


@pytest.mark.parametrize("reason",["cancel","at30","asleep","changed","busy","late","quiet",
                                     "optout","void","crowded","commanded","archived"])
def test_no_unwanted_retry(database,clock,reason):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock,auto=reason!="optout")
        if reason=="optout":
            with pytest.raises(RuleError,match="NO_CONSENT"):
                receipt.ask(db,clock(),token,"a",dict(data,alt="DEST_07",alt_version=1))
        receipt.ask(db,clock(),token,"a",data)
        if reason=="cancel": receipt.stop(db,clock(),token,"a")
        if reason=="denied": relay.decide(db,clock(),"DEST_03",active(db,token)["res_id"],False)
        if reason=="changed": relay.edit_slot(db,clock(),"DEST_07",mode="ASK")
        if reason=="void": receipt.stop(db,clock(),token,void=True)
        if reason=="quiet": relay.faults(db,clock(),{"quiet_stop":True})
        if reason=="crowded": relay.faults(db,clock(),{"force_congested":True})
        if reason=="busy":
            t,b=order(db,clock,"another","b",False,"DEST_07")
            receipt.ask(db,clock(),t,"b",b)
        clock.advance(R)
        sweep(db,clock)
        if reason=="at30": receipt.stop(db,clock(),token,"a")
        if reason=="commanded": relay.faults(db,clock(),{"sim_clock_hhmm":"22:10"})
        if reason=="archived": relay.faults(db,clock(),{"source":"ARCHIVE"})
        clock.advance(20 if reason=="late" else 1)
        if reason!="asleep": open_counter(db,clock)
        sweep(db,clock)
        assert active(db,token)["leg"]==1
        assert not db.execute("SELECT 1 FROM events WHERE kind='RELAY_SENT'").fetchone()


def test_bar_scope_price_limit_and_rail_opt_in(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock,sid="DEST_12")
        assert data["alt"]=="DEST_13"
        with pytest.raises(RuleError,match="ADULT_REQUIRED"):
            receipt.ask(db,clock(),token,"a",data)
        with pytest.raises(RuleError,match="ALTERNATIVE_CHANGED"):
            receipt.ask(db,clock(),token,"a",dict(data,alt="DEST_14",adult=True))
        for args,expected in [((1,19000,5,1,19000,8),True),((1,19000,5,1,19001,6),False),
             ((1,19000,5,1,1,9),False),((3,19000,5,4,10000,6),False)]:
            assert policy.compatible(*args)==expected
        reply=receipt.ask(db,clock(),token,"a",dict(data,adult=True))
        assert reply["margin"] is None and reply["route"]=="NONE"
        receipt.stop(db,clock(),token,"a")
        relay.faults(db,clock(),{"day":"SAT","sim_clock_hhmm":"22:25"})
        t=receipt.issue(db,clock(),"other","ORIG_01",2)["token"]
        a=receipt.state(db,clock(),t,"a")
        assert any(x["sid"]=="DEST_03" and x["margin"] is None for x in a["items"])
        b=receipt.state(db,clock(),t,"a",2,"JAMSIL")
        assert b["rail"]=="23:42" and "LAST_TRANSIT_RISK" in b["blocked"]["DEST_03"]
        assert any(x["sid"]=="DEST_07" and x["margin"]==8 for x in b["items"])


def test_absent_counter_and_one_merchant_grant(database,clock):
    with database.transaction() as db:
        t=receipt.issue(db,clock(),"sale","ORIG_01",2)["token"]
        assert not receipt.state(db,clock(),t,"a")["items"]
        key=receipt.pair_key(db,clock(),"DEST_03")["key"]
        sec=receipt.join(db,clock(),key)
        with pytest.raises(RuleError,match="INVALID_PAIR"): receipt.join(db,clock(),key)
        scope=receipt.session_scope(db,clock(),sec)
        assert scope==("DEST_03",)
        open_counter(db,clock,scope)
        choices=receipt.state(db,clock(),t,"a")["items"]
        assert len(choices)==1 and not choices[0]["alt"]
        clock.advance(14)
        assert not receipt.state(db,clock(),t,"a")["items"]
        clock.advance(14400)
        with pytest.raises(RuleError,match="PAIR_FIRST"): receipt.session_scope(db,clock(),sec)


def test_automatic_alternate_accepted_and_refunded(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock)
        receipt.ask(db,clock(),token,"a",data)
        clock.advance(R+1)
        open_counter(db,clock)
        sweep(db,clock)
        second=active(db,token)
        staff=relay.decide(db,clock(),second["dest"],second["res_id"],True)
        assert not staff["checkin_code"]
        ticket=receipt.state(db,clock(),token,"a")
        assert ticket["leg"]==2 and len(ticket["code"])==6 and ticket["deadline"]-clock()==900
        assert "code" not in receipt.state(db,clock(),token,"b")
        relay.check_in(db,clock(),ticket["sid"],ticket["code"])
        ledger.settle(db,clock(),second["res_id"],"pay1","ord1",32000,ticket["sid"])
        with pytest.raises(RuleError,match="VISIT_FINAL"): receipt.stop(db,clock(),token,void=True)
        ledger.refund(db,clock(),"ref1","ord1",32000)
        assert receipt.state(db,clock(),token,"a")["status"]=="REFUNDED"
        assert ledger.trial(db)["payment_net"]==0 and ledger.trial(db)["balanced"]


def test_remote_http_pairing_is_scoped(service):
    c,webapp,clock=service
    header={"host":"192.168.42.30:8000"}
    assert c.post("/api/pos/issue",headers=header,json={"event_id":"sale1"}).status_code==403
    assert c.get("/api/counter/state",headers=header).status_code==403
    r=good(c.post("/api/pos/issue",json={"event_id":"sale1","party":2}))
    k=good(c.post("/api/pos/pair",json={"scope":"DEST_03"}))
    assert c.get("/api/pos/print/"+r["token"]).content.startswith(b"\x89PNG")
    with httpx.Client(base_url=c.base_url,headers=header,trust_env=False) as counter:
        assert good(counter.post("/api/counter/join",json={"key":k["key"]}))["status"]=="PAIRED"
        assert counter.post("/api/counter/join",json={"key":k["key"]}).status_code==403
        assert len(good(counter.get("/api/counter/state"))["stores"])==1
        assert counter.post("/api/counter/duty",json={"sid":"DEST_07","mode":"CLOSED","version":1}).status_code==403
        good(c.post("/api/pos/unpair",json={}))
        assert counter.get("/api/counter/state").status_code==403


@pytest.mark.parametrize("refund,expected",[
    (None,"LEFT"),(0,"SETTLED"),(2000,"SETTLED"),(18000,"REFUNDED")
])
def test_checkout_preserves_payment_state_without_repeating_financial_events(database,clock,refund,expected):
    with database.transaction() as db:
        open_counter(db,clock)
        token,data=order(db,clock,auto=False)
        receipt.ask(db,clock(),token,"guest",data)
        visit=active(db,token)
        key,sid=visit["res_id"],visit["dest"]
        relay.decide(db,clock(),sid,key,True)
        code=receipt.state(db,clock(),token,"guest")["code"]
        relay.check_in(db,clock(),sid,code)
        if refund is not None:
            ledger.settle(db,clock(),key,"pos","bill",18000,sid)
            if refund:
                ledger.refund(db,clock(),"return","bill",refund)
        relay.release(db,clock(),sid,key)
        with pytest.raises(RuleError):
            relay.release(db,clock(),sid,key)
        state=receipt.state(db,clock(),token,"guest")
        assert state["status"]==expected and "code" not in state
        assert active(db,token)["released"]==clock()
        assert not receipt.counter_state(db,clock(),(sid,))["current"]
        seq=[row[0] for row in db.execute("SELECT kind FROM events WHERE res_id=? ORDER BY seq",(key,))]
        assert seq.count("TABLE_CLEARED")==1 and seq[-1]=="TABLE_CLEARED"
        assert seq.count("SETTLED")==int(refund is not None)
        assert seq.count("REFUNDED")==int(bool(refund))
        assert seq.count("LEFT")==int(refund is None)
        assert ledger.trial(db)["payment_net"]==(0 if refund is None else 18000-refund)
        assert ledger.trial(db)["balanced"]


def test_first_desk_starts_only_its_own_hour_and_pulses_cannot_renew(database,clock):
    def slot(db,sid):
        return db.execute("SELECT mode,valid_to FROM slots WHERE store_id=?",(sid,)).fetchone()
    first,next_shop="DEST_03","DEST_07"
    clock.advance(4700)  # opening the laptop alone must not consume a merchant's first hour
    seen=clock()
    with database.transaction() as db:
        open_counter(db,clock,(first,))
        assert tuple(slot(db,first))==("ASK",seen+3600)
        assert slot(db,next_shop)["valid_to"] is None
        clock.advance(65)
        receipt.pulse(db,clock(),"second",(first,next_shop))
        assert slot(db,first)["valid_to"]==seen+3600
        assert slot(db,next_shop)["valid_to"]==seen+3665
        clock.advance(3535)
        sweep(db,clock)
        receipt.pulse(db,clock(),"reconnect",(first,next_shop))
        assert tuple(slot(db,first))==("CLOSED",None)
        assert tuple(slot(db,next_shop))==("ASK",seen+3665)
        assert relay.edit_slot(db,clock(),first,"ASK")["valid_to"]==clock()+3600


def test_first_window_needs_a_full_thirty_seconds_for_an_inquiry(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        clock.advance(3600-R)
        open_counter(db,clock)
        token,_=order(db,clock,auto=False)
        state=receipt.state(db,clock(),token,"guest")
        assert len(state["items"])==len(LEGACY)
        clock.advance(1)
        open_counter(db,clock)
        state=receipt.state(db,clock(),token,"guest")
        assert state["items"]==[]
        assert all(a["mode"]=="ASK" for a in receipt.counter_state(db,clock(),LEGACY)["stores"])
        clock.advance(R-1)
        sweep(db,clock)
        open_counter(db,clock)
        assert all(a["mode"]=="CLOSED" for a in receipt.counter_state(db,clock(),LEGACY)["stores"])


def test_automatic_table_timer_does_not_shorten_a_confirmed_visit(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        clock.advance(3560)
        open_counter(db,clock)
        token,spec=order(db,clock,auto=False)
        receipt.ask(db,clock(),token,"guest",spec)
        visit=active(db,token)
        clock.advance(10)
        relay.decide(db,clock(),visit["dest"],visit["res_id"],True)
        expiry=clock()+900
        clock.advance(40)
        sweep(db,clock)
        open_counter(db,clock)
        state=receipt.state(db,clock(),token,"guest")
        assert state["status"]=="HELD" and state["deadline"]==expiry and len(state["code"])==6


def test_offer_withdraws_alternate_when_receipt_expires_before_second_request(database,clock):
    with database.transaction() as db:
        open_counter(db,clock)
        token,spec=order(db,clock)
        until=receipt.record(db,token)["until"]
        clock.advance(until-clock()-(R+2))
        open_counter(db,clock)
        def primary():
            return next(r for r in receipt.state(db,clock(),token,"guest")["items"] if r["sid"]=="DEST_03")
        assert primary()["alt"]=="DEST_07"
        clock.advance(1)
        assert primary()["alt"] is None and primary()["alt_version"] is None
        with pytest.raises(RuleError,match="ALTERNATIVE_CHANGED"):
            receipt.ask(db,clock(),token,"guest",spec)
        assert not receipt.record(db,token)["owner"]
        direct=dict(spec,consent=False,alt=None,alt_version=None)
        assert receipt.ask(db,clock(),token,"guest",direct)["status"]=="REQUESTED"


def test_alternate_table_needs_a_full_reply_window_at_the_planned_handoff(database,clock):
    with database.transaction() as db:
        open_counter(db,clock,("DEST_07",))
        clock.advance(3600-2*R-1)
        open_counter(db,clock)
        token,spec=order(db,clock)
        assert spec["alt"]=="DEST_07"
        clock.advance(1)
        choices={x["sid"]:x for x in receipt.state(db,clock(),token,"guest")["items"]}
        assert choices["DEST_03"]["alt"] is None
        assert "DEST_07" in choices
        with pytest.raises(RuleError,match="ALTERNATIVE_CHANGED"):
            receipt.ask(db,clock(),token,"guest",spec)
        assert not active(db,token)
        direct=dict(spec,sid="DEST_07",version=choices["DEST_07"]["version"],
                    consent=False,alt=None,alt_version=None)
        assert receipt.ask(db,clock(),token,"guest",direct)["status"]=="REQUESTED"


def test_alternate_at_exact_boundary_can_still_receive_thirty_seconds(database,clock):
    with database.transaction() as db:
        open_counter(db,clock,("DEST_07",))
        clock.advance(3600-2*R-1)
        open_counter(db,clock)
        token,spec=order(db,clock)
        receipt.ask(db,clock(),token,"guest",spec)
        clock.advance(R+1)
        open_counter(db,clock)
        sweep(db,clock)
        state=receipt.state(db,clock(),token,"guest")
        assert state["status"]=="REQUESTED" and state["leg"]==2 and state["sid"]=="DEST_07"
        assert state["deadline"]-state["now"]==R


def test_counter_distinguishes_last_seconds_from_receiving_new_requests(database,clock):
    with database.transaction() as db:
        open_counter(db,clock,("DEST_07",))
        clock.advance(3600-R)
        open_counter(db,clock)
        def stores():
            return {r["sid"]:r for r in receipt.counter_state(db,clock(),LEGACY)["stores"]}
        assert stores()["DEST_07"]["inquiry_window"]
        clock.advance(1)
        assert not stores()["DEST_07"]["inquiry_window"]
        assert stores()["DEST_03"]["inquiry_window"]
        relay.edit_slot(db,clock(),"DEST_07","ASK")
        assert stores()["DEST_07"]["inquiry_window"]
        relay.edit_slot(db,clock(),"DEST_07","CLOSED")
        assert not stores()["DEST_07"]["inquiry_window"]


def paired_phone(db,c,scope="floor"):
    key=receipt.pair_key(db,c(),scope)["key"]
    session=receipt.join(db,c(),key)
    def online():
        receipt.pulse(db,c(),"staff/"+receipt.digest(session),receipt.session_scope(db,c(),session))
    return online


def test_expiry_ends_phone_presence_immediately_even_after_a_recent_heartbeat(database,clock):
    with database.transaction() as db:
        phone=paired_phone(db,clock,"DEST_03")
        clock.advance(14399)
        phone()
        assert receipt.available(db,clock())=={"DEST_03"}
        clock.advance(1)
        assert not receipt.available(db,clock())
        with pytest.raises(RuleError,match="PAIR_FIRST"):
            phone()
        receipt.pair_key(db,clock(),"floor")
        assert not receipt.available(db,clock())


def test_new_request_requires_a_desk_authorized_for_the_entire_reply(database,clock):
    with database.transaction() as db:
        phone=paired_phone(db,clock,"DEST_03")
        clock.advance(14400-R)
        phone()
        token,spec=order(db,clock,auto=False)
        clock.advance(1)
        phone()
        assert not receipt.state(db,clock(),token,"guest")["items"]
        store=receipt.counter_state(db,clock(),("DEST_03",))["stores"][0]
        assert store["renew_pair"] and not store["inquiry_window"]
        with pytest.raises(RuleError,match="NOT_AVAILABLE"):
            receipt.ask(db,clock(),token,"guest",spec)
        assert not receipt.record(db,token)["owner"]
        open_counter(db,clock,("DEST_03",))
        assert receipt.ask(db,clock(),token,"guest",spec)["status"]=="REQUESTED"


def test_backup_requires_a_desk_that_could_finish_the_second_inquiry(database,clock):
    with database.transaction() as db:
        phone=paired_phone(db,clock,"DEST_07")
        clock.advance(14400-2*R-1)
        phone()
        open_counter(db,clock,("DEST_03",))
        token,spec=order(db,clock)
        assert spec["alt"]=="DEST_07"
        clock.advance(1)
        choices={x["sid"]:x for x in receipt.state(db,clock(),token,"guest")["items"]}
        assert set(choices)=={"DEST_03","DEST_07"} and not choices["DEST_03"]["alt"]
        with pytest.raises(RuleError,match="ALTERNATIVE_CHANGED"):
            receipt.ask(db,clock(),token,"guest",spec)
        replacement=paired_phone(db,clock,"DEST_07")
        replacement()
        assert receipt.ask(db,clock(),token,"guest",spec)["status"]=="REQUESTED"


def test_fresh_scoped_phone_covers_only_its_own_store_at_floor_expiry(database,clock):
    with database.transaction() as db:
        all_shops=paired_phone(db,clock)
        clock.advance(14399)
        all_shops()
        replacement=paired_phone(db,clock,"DEST_07")
        replacement()
        token=receipt.issue(db,clock(),"mixed-shift","ORIG_01",2)["token"]
        assert [x["sid"] for x in receipt.state(db,clock(),token,"a")["items"]]==["DEST_07"]
        clock.advance(1)
        assert receipt.available(db,clock())=={"DEST_07"}
        assert [x["sid"] for x in receipt.state(db,clock(),token,"a")["items"]]==["DEST_07"]
        clock.advance(13)
        assert not receipt.available(db,clock())
