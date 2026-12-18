# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Each reservation holds the entire table, even if only one guest is coming."""
import json
import secrets
from enum import StrEnum

from ..catalog import VENUES, LEGACY_IDS, ORIGINS, clock_min
from ..db import config, emit, save_config, seed
from .allocator import assess, gate_context
from .common import require, RuleError

ASK_WINDOW_SEC = 60 * 60
# 2026-12-16 방금 난 빈자리: a table whose accepted guest cancelled or never came goes back to inquiries at
# once (the owner had already opened it) and leads its kind for ten minutes. The owner still accepts each guest.
VACANCY_SEC = 10 * 60
REOFFER_MIN_SEC = 60   # a re-offer needs at least a minute of its table window left
REPLY_SEC = 30


class Stage(StrEnum):
    REQUESTED = "REQUESTED"
    HELD = "HELD"
    CHECKED_IN = "CHECKED_IN"
    TIMED_OUT = "TIMED_OUT"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    DECLINED = "DECLINED"
    STOPPED = "STOPPED"
    LEFT = "LEFT"
    SETTLED = "SETTLED"
    REVIEW = "REVIEW"
    REFUNDED = "REFUNDED"


def row_for(db, res, owner=None):
    r = db.execute("SELECT * FROM visits WHERE res_id=?", (res,)).fetchone()
    require(r and (owner is None or owner == r["owner"]), "NO_RESERVATION", 404)
    return r


def expose(r, now, staff=False):
    keys = ["res_id","origin","dest","party","status","created","expires","accepted","checked",
            "paid","amount","released","route","day","source_mode"]
    if not staff and r["status"] == Stage.HELD:
        keys.append("code")
    v = {k:r[k] for k in keys}
    v.update(server_time=now, remaining_sec=max(0,(r["expires"] or now)-now),
             checkin_code=v.pop("code",None), details=json.loads(r["detail"]))
    return v


def end_visit(db, r, status, now, note=""):
    require(r["released"] is None, "ALREADY_ENDED")
    if r["status"] == Stage.REQUESTED:
        if status == Stage.DECLINED:
            # 2026-12-16 relay: a refusal moves the guest on at the next tick, like a silence.
            db.execute("""UPDATE receipts SET due=? WHERE due IS NOT NULL AND id=(
                       SELECT receipt FROM receipt_steps WHERE res_id=?)""",(now,r["res_id"]))
        elif status != Stage.TIMED_OUT:
            finish_handoff(db,r["res_id"])
        # The merchant did not reserve any physical seat yet.
        if status == Stage.CANCELLED:
            db.execute("UPDATE slots SET version=version+1 WHERE store_id=?", (r["dest"],))
        else:
            db.execute("""UPDATE slots SET mode='CLOSED',valid_to=NULL,version=version+1
                       WHERE store_id=?""", (r["dest"],))
    elif reoffer(db, r, status, now):
        db.execute("""UPDATE slots SET mode='ASK',seats_available=?,valid_to=?,version=version+1
                   WHERE store_id=?""", (r["reserved"], json.loads(r["detail"])["window"], r["dest"]))
        emit(db, now, "TABLE_FREED", r["dest"], r["res_id"], "취소·미도착 빈자리 다시 받기")
    else:
        db.execute("""UPDATE slots SET mode='CLOSED',seats_available=?,valid_to=NULL,version=version+1
                   WHERE store_id=?""", (r["reserved"], r["dest"]))
    db.execute("""UPDATE visits SET status=?,expires=NULL,released=? WHERE res_id=?""",
               (status,now,r["res_id"]))
    # A checkout can free the table while preserving an already recorded payment or refund.
    # release() records TABLE_CLEARED separately. Only a status transition needs a new event.
    if status != r["status"]:
        emit(db, now, status, r["dest"], r["res_id"], note)


def reopen_allowed(db):
    cfg = config(db)
    return cfg["hold_ttl_sec"] == 900 and not cfg["quiet_stop"]


def reoffer(db, r, status, now):
    """Only an accepted inquiry table, emptied by the guest (cancel or no-show) before anyone sat down, goes straight
    back to inquiries, with the window it had before the hold: the first desk hour is never renewed. A withdrawal by
    the shop ends as STOPPED and is never re-offered. Visits accepted before 12-16 carry no window and stay closed."""
    if not (r["status"] == Stage.HELD and status in (Stage.CANCELLED, Stage.EXPIRED) and r["code"] is not None
            and reopen_allowed(db)):
        return False
    detail = json.loads(r["detail"])
    if "window" not in detail:
        return False
    return detail["window"] is None or detail["window"] >= now + REOFFER_MIN_SEC


def freed(db, now):
    """Tables freed by a cancellation or a no-show in the last ten minutes, newest first."""
    rows = db.execute("""SELECT store, MAX(at) AS at FROM events WHERE kind='TABLE_FREED' AND at>?
                         GROUP BY store ORDER BY at DESC""", (now - VACANCY_SEC,)).fetchall()
    return {row["store"]: row["at"] for row in rows}


def expire(db, now):
    expired = db.execute("""SELECT * FROM visits WHERE status IN ('REQUESTED','HELD')
                         AND expires<=? AND released IS NULL""", (now,)).fetchall()
    for r in expired:
        end_visit(db, r, Stage.EXPIRED if r["status"]==Stage.HELD else Stage.TIMED_OUT, now)
    for slot in db.execute("""SELECT * FROM slots WHERE mode IN ('OPEN','ASK') AND valid_to<=?""",
                           (now,)).fetchall():
        sid = slot["store_id"]
        pending = db.execute("SELECT * FROM visits WHERE dest=? AND status='REQUESTED'", (sid,)).fetchone()
        if pending:
            end_visit(db, pending, Stage.STOPPED, now, "접수 시간 종료")
        db.execute("UPDATE slots SET mode='CLOSED',version=version+1,valid_to=NULL WHERE store_id=?", (sid,))
        emit(db, now, "CLOSED", sid, note="노출 종료")
    return len(expired)


def stop_pending(db, now, reason, include_held=False):
    for r in db.execute("SELECT * FROM visits WHERE status IN ('REQUESTED','HELD')").fetchall():
        if include_held or r["status"] == Stage.REQUESTED:
            end_visit(db, r, Stage.STOPPED, now, reason)


def recommendations(db, now, owner, args, record=True):
    require(args["origin_store_id"] in ORIGINS, "INVALID_ORIGIN", 404)
    result = assess(db, now, args["origin_store_id"], args["party_size"], args["transit_dest"],
                    args.get("day"), receipt=bool(args.get("_receipt")))
    if record:
        seen = db.execute("INSERT OR IGNORE INTO impressions VALUES(?,?,?,?)",
                          (owner,args["origin_store_id"],now,len(result["recommendations"])))
        if seen.rowcount:
            emit(db, now, "VIEW", args["origin_store_id"], note=result["status"])
            for candidate in result["candidates"]:
                for reason in candidate["block_reasons"]:
                    db.execute("""INSERT INTO guard_counts VALUES(?,1)
                        ON CONFLICT(code) DO UPDATE SET hits=hits+1""", (reason,))
    return result


def fresh_code(db):
    for _ in range(25):
        code = f"NR{secrets.randbelow(1000000):06d}"
        if not db.execute("SELECT 1 FROM visits WHERE code=?", (code,)).fetchone():
            return code
    raise RuleError("CODE_RETRY",503)


def details(result, item, **extra):
    return json.dumps({"item":item, "time":result["sim_clock_hhmm"], "transit":result["transit_cutoff"],
                       "snapshot":result["gate_snapshot"], "ttl_sec":result["hold_ttl_sec"], **extra}, ensure_ascii=False)


def allocate(db, now, owner, args, demo_fallback=False):
    sid, party = args["dest_store_id"], args["party_size"]
    require(sid in (VENUES if args.get("_receipt") else LEGACY_IDS), "INVALID_STORE", 404)
    ref = args.get("request_id") or secrets.token_urlsafe(12)
    old = db.execute("SELECT * FROM visits WHERE owner=? AND ref=?", (owner,ref)).fetchone()
    if old:
        require(old["party"] == party and old["origin"] == args["origin_store_id"] and
                old["dest"] == sid and old["route"] == args["transit_dest"], "IDEMPOTENCY_CONFLICT")
        return dict(expose(old,now), replay=True)
    active = db.execute("""SELECT * FROM visits WHERE owner=? AND released IS NULL
                           AND status IN ('REQUESTED','HELD','CHECKED_IN')""", (owner,)).fetchone()
    require(not active, "ACTIVE_EXISTS", res_id=active["res_id"] if active else None)
    if not args.get("_auto"):
        # Server-side relay hops are not the guest's own taps and must not exhaust this guard.
        attempts = db.execute("SELECT COUNT(*) FROM visits WHERE owner=? AND created>?",(owner, now-60)).fetchone()[0]
        require(attempts < 5, "TOO_MANY_REQUESTS", 429)
    result = recommendations(db,now,owner,args,record=False)
    item = next(c for c in result["candidates"] if c["store_id"]==sid)
    cfg = config(db)
    if args.get("revision") is not None:
        require(args["revision"]==cfg["revision"],"STALE_OFFER")
    original = sid
    if not item["passed"]:
        reasons = item["block_reasons"]
        choices = [r for r in result["recommendations"] if not r["inquiry"] and r["store_id"]!=sid]
        if (demo_fallback and cfg["source"]=="DEMO" and choices and reasons==["NO_SEATS"]):
            item = choices[0]
            sid = item["store_id"]
        else:
            reason = reasons[0]
            raise RuleError("SOLD_OUT" if reason in ("NO_SEATS","ALREADY_ASKED","NOT_OPEN") else reason,
                            reasons=reasons, alternatives=result["recommendations"])
    if args.get("version") is not None and sid==original:
        require(args["version"]==item["version"],"STALE_OFFER")
    if args.get("slot_id"):
        require(args["slot_id"]=="SLOT_"+original,"WRONG_SLOT",400)
    pending = item["inquiry"]
    slot = db.execute("SELECT * FROM slots WHERE store_id=?", (sid,)).fetchone()
    res = "R_"+secrets.token_urlsafe(14)
    deadline = now + ((args.get("_reply_sec") or REPLY_SEC) if pending else cfg["hold_ttl_sec"])
    if pending and slot["valid_to"] is not None:
        deadline = min(deadline,slot["valid_to"])
    code = None if pending else fresh_code(db)
    state = Stage.REQUESTED if pending else Stage.HELD
    db.execute("""INSERT INTO visits(res_id,owner,ref,origin,dest,route,day,party,reserved,status,
                   code,created,expires,accepted,source_mode,detail) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (res,owner,ref,args["origin_store_id"],sid,args["transit_dest"],result["day"],party,
                slot["seats_available"],state,code,now,deadline,None if pending else now,
                result["gate_snapshot"]["source_mode"],details(result,item)))
    if not pending:
        take_table(db,sid,"OPEN",party)
    emit(db,now,state,sid,res,"손님 문의" if pending else "입장 확약")
    out = dict(expose(row_for(db,res),now),ttl_sec=deadline-now,seats_remaining=0,
               fallback_used=original!=sid)
    if original!=sid:
        out.update(status="HELD_FALLBACK", original_dest_store_id=original,fallback_dest_store_id=sid)
    return out


def take_table(db,sid,mode,party):
    changed = db.execute("""UPDATE slots SET mode='HELD',seats_available=0,valid_to=NULL,version=version+1
                          WHERE store_id=? AND mode=? AND seats_available>=?""",(sid,mode,party))
    require(changed.rowcount==1,"SOLD_OUT")


def finish_handoff(db,res):
    # Every counter and the legacy simulator share this terminal step.
    db.execute("""UPDATE receipts SET due=NULL WHERE due IS NOT NULL AND id=(
               SELECT receipt FROM receipt_steps WHERE res_id=?)""",(res,))


def decide(db, now, sid, res, accepted):
    request = row_for(db,res)
    require(request["dest"]==sid,"REJECTED_STORE_MISMATCH")
    require(request["status"]==Stage.REQUESTED,"REQUEST_OVER")
    if not accepted:
        end_visit(db, request, Stage.DECLINED, now)
    else:
        bound = db.execute("SELECT 1 FROM receipt_steps WHERE res_id=?", (res,)).fetchone()
        result = assess(db,now,request["origin"],request["party"],request["route"],request["day"],res,
                        receipt=bool(bound))
        item = next(r for r in result["candidates"] if r["store_id"]==sid)
        if not item["passed"] or item["mode"]!="ASK":
            end_visit(db,request,Stage.STOPPED,now,",".join(item["block_reasons"]))
        else:
            # The table window as it was before the hold: a re-offer after a cancellation gets this, never a new hour.
            window=db.execute("SELECT valid_to FROM slots WHERE store_id=?",(sid,)).fetchone()[0]
            take_table(db,sid,"ASK",request["party"])
            finish_handoff(db,res)
            db.execute("""UPDATE visits SET status='HELD',code=?,accepted=?,expires=?,detail=?,source_mode=?
                       WHERE res_id=?""", (fresh_code(db),now,now+result["hold_ttl_sec"],details(result,item,window=window),
                                            result["gate_snapshot"]["source_mode"],res))
            emit(db,now,"HELD",sid,res,"점주 수락")
    return expose(row_for(db,res), now, True)


def cancel(db,now,owner,res):
    r = row_for(db,res,owner)
    if r["status"]==Stage.CANCELLED:
        return expose(r,now)
    require(r["status"] in (Stage.REQUESTED,Stage.HELD),"CANNOT_CANCEL")
    end_visit(db,r,Stage.CANCELLED,now)
    return expose(row_for(db,res),now)


def edit_slot(db,now,sid,mode=None,delta=None,set_seats=None,last_order=None,close=None,version=None):
    require(sid in VENUES, "INVALID_STORE",404)
    current=db.execute("SELECT * FROM slots WHERE store_id=?",(sid,)).fetchone()
    require(current["mode"] not in ("HELD","OCCUPIED"),"TABLE_COMMITTED")
    if version is not None:
        require(current["version"]==version,"STALE_OFFER")
    require(delta is None or set_seats is None, "INVALID_CAPACITY",400)
    capacity = current["seats_available"]+(delta or 0) if set_seats is None else set_seats
    require(0 <= capacity <= VENUES[sid].table, "REJECTED_INVALID_SEATS",400)
    if not capacity:
        mode="CLOSED"
    if mode is None:
        mode="ASK" if (set_seats is not None or delta is not None) else current["mode"]
    order = clock_min(last_order) if last_order else current["last_order"]
    end = clock_min(close) if close else current["close_min"]
    require(1080<=order<=end<=1620 and order<=1560,"INVALID_HOURS",400)
    request=db.execute("SELECT * FROM visits WHERE dest=? AND status='REQUESTED'",(sid,)).fetchone()
    if request:
        require(mode=="CLOSED","PENDING_DECISION")
        end_visit(db,request,Stage.STOPPED,now,"점주가 접수 종료")
    if mode!="CLOSED":
        cfg=config(db)
        require(not cfg["quiet_stop"], "QUIET_STOP")
        require(mode!="OPEN" or (cfg["source"]=="DEMO" and cfg["hold_ttl_sec"]==10), "RACE_ONLY")
    valid_to={"ASK":now+ASK_WINDOW_SEC,"OPEN":now+600,"CLOSED":None}[mode]
    db.execute("""UPDATE slots SET mode=?,seats_available=?,valid_to=?,last_order=?,close_min=?,
                   version=version+1 WHERE store_id=?""",(mode,capacity,valid_to,order,end,sid))
    emit(db,now,"SEATS_UPDATED",sid,note=mode)
    return dict(db.execute("SELECT * FROM slots WHERE store_id=?",(sid,)).fetchone())


def check_in(db,now,sid,code):
    code = code.strip().upper()
    if code.isdigit():
        code="NR"+code
    r=db.execute("SELECT * FROM visits WHERE code=?",(code,)).fetchone()
    require(r,"INVALID_CODE",404)
    require(r["dest"]==sid,"REJECTED_STORE_MISMATCH")
    require(r["status"]==Stage.HELD and r["expires"]>now,"CODE_NOT_ACTIVE")
    db.execute("UPDATE visits SET status='CHECKED_IN',expires=NULL,checked=? WHERE res_id=?",(now,r["res_id"]))
    db.execute("UPDATE slots SET mode='OCCUPIED',version=version+1 WHERE store_id=?",(sid,))
    emit(db,now,"CHECKED_IN",sid,r["res_id"])
    return expose(row_for(db,r["res_id"]),now,True)


def release(db,now,sid,res):
    r=row_for(db,res)
    require(r["dest"]==sid,"REJECTED_STORE_MISMATCH")
    require(r["status"] in (Stage.CHECKED_IN,Stage.SETTLED,Stage.REFUNDED,Stage.REVIEW),"NOT_OCCUPIED")
    state=Stage.LEFT if r["status"]==Stage.CHECKED_IN else r["status"]
    end_visit(db,r,state,now,"퇴점")
    emit(db,now,"TABLE_CLEARED",sid,res)
    return {"status":"TABLE_CLEARED"}


def faults(db,now,changes):
    cfg=config(db)
    require(all(x in ("force_stale_16m","force_congested","quiet_stop","sim_clock_hhmm",
                      "hold_ttl_sec","day","killswitch_enabled","public_gate_enabled","quiet_deadline","source")
                for x in changes),"UNKNOWN_FIELD",400)
    if changes.get("source") and changes["source"]!=cfg["source"]:
        require(not db.execute("SELECT 1 FROM visits WHERE status IN ('HELD','REQUESTED')").fetchone(),
                "ACTIVE_EXISTS")
        changes.update(force_stale_16m=False,force_congested=False,killswitch_enabled=True,hold_ttl_sec=900)
    # The 10-second race must never leave a self-confirming table in the normal flow.
    if changes.get("hold_ttl_sec",cfg["hold_ttl_sec"])!=10:
        db.execute("""UPDATE slots SET mode='CLOSED',valid_to=NULL,version=version+1
                   WHERE mode='OPEN'""")
    if changes.get("day",cfg["day"])!=cfg["day"]:
        stop_pending(db,now,"SERVICE_DAY_CHANGED")
    cfg.update(changes)
    require(cfg["public_gate_enabled"], "MUST_KEEP_PUBLIC_GATES",400)
    if cfg["source"]!="DEMO":
        require(not cfg["force_stale_16m"] and not cfg["force_congested"] and cfg["killswitch_enabled"]
                and cfg["hold_ttl_sec"]==900,"DEMO_ONLY",400)
    require(1080<=clock_min(cfg["sim_clock_hhmm"])<1440,"INVALID_HOURS",400)
    require(1080<=clock_min(cfg["quiet_deadline"])<=1620,"INVALID_HOURS",400)
    cfg["revision"]+=1
    save_config(db,cfg)
    stop=gate_context(db,now)[-1]
    if stop:
        stop_pending(db,now,stop,include_held=stop=="QUIET_STOP")
    emit(db,now,"FAULTS_CHANGED",note=stop or cfg["source"])
    return cfg


def reset(db,now,scenario="standard"):
    revision=config(db)["revision"]+1
    # Only the replaceable simulation. Confirmed source snapshots and pilot notes survive.
    for table in ("receipt_steps","receipts","postings","actions","collusion_hold_queue","orders","visits","slots","impressions",
                  "guard_counts","events","settings"):
        db.execute("DELETE FROM "+table)
    # A rehearsal may reuse the same POS event ID in the same second as the previous round.
    # After reset, an old printed code must never point to the replacement receipt.
    db.execute("UPDATE station_secret SET value=randomblob(32) WHERE key_id=1")
    seed(db,now,revision,blank=scenario=="empty",ttl=10 if scenario=="race" else 900)
    if scenario=="race":
        db.execute("UPDATE slots SET mode='OPEN' WHERE store_id IN ('DEST_03','DEST_04')")
    if scenario=="late":
        faults(db,now,{"sim_clock_hhmm":"22:25","day":"SAT"})
    return {"status":"READY","scenario":scenario,"revision":config(db)["revision"]}
