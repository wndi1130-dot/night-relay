# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_HALF_EVEN
import random
import threading

import pytest

from app.catalog import trip,VENUES
from app.db import config,Database
from app.engine import relay,ledger
from app.engine.allocator import assess
from app.engine.common import RuleError
from app.services.impact import compare,window

DEFAULT = {"dest_store_id":"DEST_03","party_size":2,"origin_store_id":"ORIG_01","transit_dest":"JAMSIL"}


def test_wal_mode_enabled(database):
    with database.transaction(False) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0]=="wal"
        assert db.execute("PRAGMA busy_timeout").fetchone()[0]==5000
        assert db.execute("PRAGMA foreign_keys").fetchone()[0]==1


@pytest.mark.parametrize("scenario,expected",[("race","HELD"),("standard","REQUESTED")])
def test_parallel_barrier_contention(database,clock,scenario,expected):
    with database.transaction() as db:
        relay.reset(db,clock(),scenario)
    go=threading.Barrier(8,timeout=6)
    def take(i):
        go.wait()
        try:
            with database.transaction() as db:
                return relay.allocate(db,clock(),str(i),DEFAULT)["status"]
        except RuleError as e:
            return e.status
    with ThreadPoolExecutor(max_workers=8) as pool:
        answer=list(pool.map(take,range(8),timeout=14))
    assert answer.count(expected)==1
    assert answer.count("SOLD_OUT")==7
    with database.transaction() as db:
        row=db.execute("SELECT mode,seats_available FROM slots WHERE store_id='DEST_03'").fetchone()
        assert tuple(row)==(("HELD",0) if expected=="HELD" else ("ASK",VENUES["DEST_03"].table))


@pytest.mark.parametrize("n",[-1,0,7])   # 12-16: one table seats up to six, a party is up to four
def test_negative_and_zero_seats_rejected(database,clock,n):
    with database.transaction() as db:
        if n!=0:
            with pytest.raises(sqlite3.IntegrityError):
                db.execute("UPDATE slots SET seats_available=? WHERE store_id='DEST_03'",(n,))
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("""INSERT INTO visits(res_id,owner,ref,origin,dest,route,day,party,reserved,status,created,source_mode,detail)
               VALUES('x','a','r','ORIG_01','DEST_03','JAMSIL','DAY',?,2,'HELD',1,'DEMO','{}')""",(n,))
        assert db.execute("SELECT COUNT(*) FROM visits").fetchone()[0]==0


def test_hold_expiry_returns_seats_once(database,clock):
    with database.transaction() as db:
        r=relay.allocate(db,clock(),"g",dict(DEFAULT,party_size=1))
        ok=relay.decide(db,clock(),"DEST_03",r["res_id"],True)
        assert ok["status"]=="HELD"
        assert db.execute("SELECT seats_available FROM slots WHERE store_id='DEST_03'").fetchone()[0]==0
        clock.advance(899)
        assert relay.expire(db,clock())==0
    reopened=Database(database.path)
    with reopened.transaction() as db:
        clock.advance(1)
        assert relay.expire(db,clock())==1
        assert relay.expire(db,clock())==0
        assert tuple(db.execute("SELECT mode,seats_available FROM slots WHERE store_id='DEST_03'").fetchone())==("ASK",VENUES["DEST_03"].table)
        assert relay.row_for(db,r["res_id"])["status"]=="EXPIRED"
        # 12-16: a no-show table goes back to inquiries once and leads for ten minutes, then stops leading
        assert list(relay.freed(db,clock()))==["DEST_03"]
        assert db.execute("SELECT COUNT(*) FROM events WHERE kind='TABLE_FREED'").fetchone()[0]==1
        assert relay.freed(db,clock()+relay.VACANCY_SEC)=={}


def test_fee_split_zero_rounding_drift():
    for n in range(0,100001):
        total,pay,retained=ledger.split_fees_exact_krw(n)
        assert pay+retained==total
        assert total==int((n*Decimal("0.06")).quantize(Decimal(1),rounding=ROUND_HALF_EVEN))
        assert pay==int((n*Decimal("0.04")).quantize(Decimal(1),rounding=ROUND_HALF_EVEN))
        assert retained>=0


def test_double_entry_trial_balance(database,clock):
    rng=random.Random(420051)
    with database.transaction() as db:
        for case in range(120):
            amount=rng.randint(1,200000)
            oid=f"order-{case}"
            ledger.accrue(db,clock(),oid,oid,amount,"a","b")
            left,seq=amount,0
            while left:
                cut=rng.randint(1,left)
                ledger.refund(db,clock(),f"{oid}-r{seq}",oid,cut)
                left-=cut
                seq+=1
                expected=ledger.split_fees_exact_krw(left)
                balances=dict(db.execute("SELECT account,sum(debit-credit) FROM postings WHERE oid=? GROUP BY account",(oid,)))
                assert (balances["RECEIVABLE"],-balances["PAYABLE"],-balances["REVENUE:PLATFORM"])==expected
            assert set(balances.values())=={0}
        assert ledger.trial(db)["balanced"]


def test_idempotency_duplicate_webhook_ignored(database,clock):
    with database.transaction() as db:
        args=(db,clock(),"key","order",18000,"O","D")
        assert ledger.accrue(*args)["status"]=="POSTED"
        assert ledger.accrue(*args)["status"]=="DUPLICATE_IGNORED"
        with pytest.raises(RuleError,match="IDEMPOTENCY_CONFLICT"):
            ledger.accrue(db,clock(),"key","order",15000,"O","D")
        assert db.execute("SELECT COUNT(*) FROM postings").fetchone()[0]==3


def test_partial_and_full_refund_zeros_order(database,clock):
    with database.transaction() as db:
        r=ledger.accrue(db,clock(),"p","ord",18000,"A","B")
        assert (r["total_6"],r["sender_4"],r["platform_2"])==(1080,720,360)
        first=ledger.refund(db,clock(),"r1","ord",1000)
        assert first["fees"]=={"total_6":-60,"sender_4":-40,"platform_2":-20}
        assert ledger.refund(db,clock(),"r1","ord",1000)["status"]=="DUPLICATE_IGNORED"
        with pytest.raises(RuleError, match="REJECTED_OVER_REFUND"):
            ledger.refund(db,clock(),"r2","ord",17500)
        last=ledger.refund(db,clock(),"r3","ord",17000)
        assert last["remaining_krw"]==0
        assert all(x["balance"]==0 for x in ledger.trial(db)["accounts"])


def test_orphan_and_store_mismatch_refund_rejected(database,clock):
    with database.transaction() as db:
        with pytest.raises(RuleError,match="REJECTED_NO_ACCRUE"):
            ledger.refund(db,clock(),"key","missing",9)
        ledger.accrue(db,clock(),"a","o",90,"A","B")
        with pytest.raises(RuleError,match="REJECTED_STORE_MISMATCH"):
            ledger.refund(db,clock(),"return","o",90,"A","C")


@pytest.mark.parametrize("elapsed,expected",[(3600,"HELD_RECIPROCAL_LOOP_24H"),(86400,"HELD_RECIPROCAL_LOOP_24H"),(86401,"POSTED")])
def test_collusion_24h_sliding_window(database,clock,elapsed,expected):
    with database.transaction() as db:
        ledger.accrue(db,clock(),"a","o1",18000,"A","B")
        clock.advance(elapsed)
        r=ledger.accrue(db,clock(),"b","o2",18000,"B","A")
        assert r["status"]==expected
        assert db.execute("SELECT COUNT(*) FROM postings").fetchone()[0]==(6 if expected=="POSTED" else 3)
        assert ledger.trial(db)["held_count"]==int(expected!="POSTED")


def test_gate_staleness_fail_safe(database,clock):
    with database.transaction() as db:
        r=relay.allocate(db,clock(),"p",DEFAULT)
        relay.faults(db,clock(),{"force_stale_16m":True})
        list_=assess(db,clock(),"ORIG_01",2,"JAMSIL")
        assert list_["status"]=="HELD_BY_STALENESS" and not list_["recommendations"]
        assert relay.row_for(db,r["res_id"])["status"]=="STOPPED"


def test_gate_last_transit_and_congestion(database,clock):
    with database.transaction() as db:
        relay.faults(db,clock(),{"sim_clock_hhmm":"22:45","day":"SAT"})
        candidates=assess(db,clock(),"ORIG_01",2,"JAMSIL")["candidates"]
        for i in (8,9):
            assert "LAST_TRANSIT_RISK" in candidates[i]["block_reasons"]
        relay.faults(db,clock(),{"force_congested":True})
        assert all("CONGESTED_ZONE" in c["block_reasons"] for c in assess(db,clock(),"ORIG_01",2,"JAMSIL")["candidates"])


def test_lcb95_killswitch_blocks_borderline(database,clock):
    with database.transaction() as db:
        candidates=assess(db,clock(),"ORIG_01",2,"GANGNAM")["candidates"]
        assert VENUES["DEST_02"].q==14
        for i in [1,2]:
            assert "KILLSWITCH_PAUSED" in candidates[i]["block_reasons"]
        assert all("ALCOHOL" in r["block_reasons"] for r in candidates if r["category"]=="주점")


def test_last_order_different_from_business_end(database,clock):
    with database.transaction() as db:
        item=assess(db,clock(),"ORIG_01",2,"JAMSIL")["candidates"][0]
        assert "LAST_ORDER" in item["block_reasons"]
        assert item["last_order_hhmm"]=="21:30" and item["close_time_hhmm"]=="22:00"


def test_directed_trips_and_limits():
    for day in ("DAY","SAT","END"):
        for station in ("GANGNAM","JAMSIL","HONGDAE","EULJIRO","WANGSIMNI","SINSEOL","KONKUK","SINDORIM","KONKUK_L7"):
            rail=trip(day,station)
            assert rail["legs"][0]["from"]=="성수"
            assert rail["legs"][-1]["to"]==rail["to"]
            assert rail["cutoff_min"]>23*60
    assert trip("DAY","GANGNAM")["legs"][0]["row_ids"]==[102339,117764]
    assert trip("DAY","JAMSIL")["legs"][0]["terminal"]=="삼성"
    assert trip("END","NBUS_N62")["cutoff_min"] is None
    assert trip("DAY","KONKUK_L7")["legs"][1]["train"]=="7419"
    assert window()["SAT"]=={"combinations":225,"transit_blocked":33,"any_blocked":34}
    assert window()["DAY"]["transit_blocked"]==0


def test_boundary_inside_pilot_window(database,clock):
    with database.transaction() as db:
        for at,margin in [("22:21",0),("22:22",-1),("22:25",-4)]:
            relay.faults(db,clock(),{"sim_clock_hhmm":at,"day":"SAT"})
            r=assess(db,clock(),"ORIG_01",2,"JAMSIL")["candidates"][3]
            assert r["transit_margin_min"]==margin and r["passed"]==(margin>=0)
            assert compare("SAT",22*60+int(at[-2:]))["checks"][1]["wait_margin"]==margin


def test_rollback_unchecked_transaction(database,clock):
    with pytest.raises(RuntimeError):
        with database.transaction() as db:
            ledger.accrue(db,clock(),"1","1",9000,"A","B")
            raise RuntimeError("simulated process failure")
    with database.transaction(False) as db:
        assert db.execute("SELECT COUNT(*) FROM postings").fetchone()[0]==0
        assert config(db)["day"]=="DAY"
