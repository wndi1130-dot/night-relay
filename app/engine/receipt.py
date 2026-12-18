# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""One sale, one claimant, serial requests only. Every mutation is inside a writer transaction.

2026-12-16 relay rule (user decision): one tap asks the nearest shop and, after a refusal or a silence,
moves on to at most two more shops of the same kind, no dearer and at most three minutes further on
foot. The guest picks the reply window per receipt (fast 20 s, slow 60 s). A failed round can be
followed by a new round before the receipt lapses; shops already asked are left out."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import sqlite3

from ..catalog import MAX_PARTY, ORIGINS, ROUTES, VENUES, hhmm
from ..db import config, emit
from . import policy, relay
from .allocator import assess, gate_context
from ..services.seoul_api import REPLAYS
from .common import RuleError, require

CATEGORIES = {"cafe":("DEST_03","DEST_07","DEST_16","DEST_17"),"grill":("DEST_10","DEST_11","DEST_18","DEST_19"),
              "bar":("DEST_12","DEST_13","DEST_20","DEST_21"),"zero":("DEST_14","DEST_15","DEST_22","DEST_23")}
PACE = {"fast":20,"slow":60}
PARTIES = tuple(range(1, MAX_PARTY + 1))
CHAIN = 2            # backups after the first shop of a round
MAX_ROUNDS = 3
MAX_LEGS = 9         # receipt_steps.leg CHECK
MOVE_ON = ("TIMED_OUT","DECLINED")
ROUND_OVER = ("DECLINED","TIMED_OUT","STOPPED","CANCELLED","EXPIRED")
KINDS = {sid:kind for kind, names in CATEGORIES.items() for sid in names}
CLASS = {name:i+1 for i,name in enumerate(CATEGORIES)}
# One presentation tablet can simulate both destinations, or a pairing can cover a single store.
ALL = tuple(KINDS)
TTL = 15*60
PRESENCE_TTL = 14
HANDOFF_GRACE = 1
MAX_LAG = 6


def sign(db, value):
    key = db.execute("SELECT value FROM station_secret WHERE key_id=1").fetchone()[0]
    digest = hmac.digest(key, value.encode("utf-8"), "sha256")
    return base64.urlsafe_b64encode(digest[:16]).decode("ascii").rstrip("=")


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def record(db, token):
    r = db.execute("SELECT * FROM receipts WHERE id=?", (digest(token),)).fetchone()
    require(r, "UNKNOWN_RECEIPT",404)
    return r


def issue(db,now,sale,origin,party):
    require(origin in ORIGINS and party in PARTIES,"INVALID_INPUT",400)
    old = db.execute("SELECT * FROM receipts WHERE sale=?", (sale,)).fetchone()
    if old:
        require(old["origin"]==origin and old["printed_party"]==party,"IDEMPOTENCY_CONFLICT")
        require(old["phase"]!="VOID", "SALE_VOID")
        issued=old["issued"]
    else:
        issued=now
    token=sign(db, f"receipt/{sale}/{issued}")
    if not old:
        db.execute("INSERT INTO receipts(id,sale,origin,issued,until,printed_party) VALUES(?,?,?,?,?,?)",
                   (digest(token),sale,origin,now,now+TTL,party))
        emit(db,now,"ISSUED",origin,note="모의 결제 · 일회용 영수증")
    return {"token":token,"sale":sale,"origin":origin,"party":party,"issued":issued,
            "until":issued+TTL,"replay":bool(old),"now":now,"printable":not old or printable(old,now)}


def printable(r,now):
    return r["phase"]=="READY" and r["owner"] is None and r["until"]>now


def restored(db,now,r):
    if not r or r["phase"]=="VOID":
        return None
    token=sign(db,f"receipt/{r['sale']}/{r['issued']}")
    require(hmac.compare_digest(digest(token),r["id"]),"UNKNOWN_RECEIPT",404)
    return dict(token=token,sale=r["sale"],origin=r["origin"],party=r["printed_party"],
                issued=r["issued"],until=r["until"],now=now,replay=True,printable=printable(r,now))


def resume(db,now,sale=None,*,active_only=False,owner=None):
    # Only the local presenter can resume a sale. An unknown sale is never created by this read.
    if sale is not None:
        require(not active_only,"INVALID_INPUT",400)
        return restored(db,now,db.execute("SELECT * FROM receipts WHERE sale=?",(sale,)).fetchone())
    r=db.execute("SELECT * FROM receipts ORDER BY rowid DESC LIMIT 1").fetchone()
    if not active_only and r and printable(r,now):
        return restored(db,now,r)
    active=db.execute("""SELECT r.* FROM receipts r JOIN receipt_steps s ON s.receipt=r.id
               JOIN visits v ON s.res_id=v.res_id WHERE v.released IS NULL
               ORDER BY (r.owner=?) DESC,(v.status IN ('REQUESTED','HELD','CHECKED_IN')) DESC,
                        r.rowid DESC LIMIT 1""",(owner,)).fetchone()
    return restored(db,now,active)


def owner_visit(db,owner):
    return db.execute("""SELECT r.* FROM receipts r JOIN receipt_steps s ON r.id=s.receipt
           JOIN visits v ON v.res_id=s.res_id WHERE v.owner=? AND r.owner=?
             AND v.released IS NULL AND v.status IN ('REQUESTED','HELD','CHECKED_IN')
           ORDER BY v.rowid DESC LIMIT 1""",(owner,owner)).fetchone()


def paper(db,now):
    # A consumed or cancelled latest receipt must never reveal an older unused QR on a shared screen.
    r=db.execute("SELECT * FROM receipts ORDER BY rowid DESC LIMIT 1").fetchone()
    return restored(db,now,r) if r and printable(r,now) else None


def require_idle(db):
    require(not db.execute("SELECT 1 FROM visits WHERE released IS NULL").fetchone(),"ACTIVE_EXISTS")
    require(not db.execute("""SELECT 1 FROM receipts WHERE due IS NOT NULL
                              AND phase IN ('ASKED','RELAYED')""").fetchone(), "ACTIVE_EXISTS")


def reopen(db,now):
    require(config(db)["source"] in ("DEMO",*REPLAYS) and config(db)["hold_ttl_sec"]==900,"DEMO_ONLY")
    require_idle(db)
    for sid in ALL:
        v=VENUES[sid]
        relay.edit_slot(db,now,sid,"ASK",set_seats=v.table,last_order=v.last_order,close=v.close)


def booth_round(db,now,sale,party,scenario):
    # One transaction. A replay returns the old receipt without touching clocks, grants,
    # ledger, the newly accepted visits or the configuration of a subsequent round.
    old=db.execute("""SELECT r.*,b.scenario FROM receipts r LEFT JOIN booth_rounds b ON b.receipt=r.id
                      WHERE r.sale=?""",(sale,)).fetchone()
    if old:
        require(old["scenario"]==scenario,"IDEMPOTENCY_CONFLICT")
        return issue(db,now,sale,"ORIG_01",party)
    require_idle(db)
    source=next((k for k,v in REPLAYS.items() if v==scenario),"DEMO")
    hour={"normal":"21:20","late":"22:25","city":"21:05","past":"21:21"}[scenario]
    relay.faults(db,now,dict(source=source,day="SAT" if scenario=="late" else "DAY",
                 sim_clock_hhmm=hour,quiet_stop=False,
                 force_stale_16m=False,force_congested=False,hold_ttl_sec=900,
                 killswitch_enabled=True,quiet_deadline="23:30"))
    reopen(db,now)
    ticket=issue(db,now,sale,"ORIG_01",party)
    db.execute("INSERT INTO booth_rounds(receipt,scenario) VALUES(?,?)",(digest(ticket["token"]),scenario))
    return ticket


def session_scope(db, now, session):
    row = db.execute("SELECT scope FROM device_grants WHERE session=? AND expiry>?",(digest(session),now)).fetchone()
    require(row,"PAIR_FIRST",403)
    return tuple(json.loads(row["scope"]))


def pair_key(db,now,scope):
    require(scope in (*ALL,"floor"),"INVALID_STORE",400)
    db.execute("DELETE FROM device_grants WHERE expiry<=?",(now,))
    secret=secrets.token_urlsafe(18)
    allowed=ALL if scope=="floor" else (scope,)
    db.execute("INSERT INTO device_grants(digest,scope,expiry) VALUES(?,?,?)",
               (digest(secret),json.dumps(allowed),now+180))
    return {"key":secret,"scope":scope,"expires":now+180}


def join(db,now,key,previous=None):
    session=secrets.token_urlsafe(24)
    cur=db.execute("""UPDATE device_grants SET session=?,used=?,expiry=?
                      WHERE digest=? AND used IS NULL AND expiry>?""",
                   (digest(session),now,now+4*3600,digest(key),now))
    require(cur.rowcount==1,"INVALID_PAIR",403)
    # Replace this browser's previous grant only after a new one has been consumed.
    # A failed scan cannot eject a clerk and changing scope cannot leave a phantom desk.
    if previous:
        old=digest(previous)
        db.execute("DELETE FROM desk_presence WHERE owner=?",("staff/"+old,))
        db.execute("DELETE FROM device_grants WHERE session=?",(old,))
    return session


def pair_state(db,now,key,close=False):
    code=digest(key)
    if close:
        db.execute("DELETE FROM device_grants WHERE digest=? AND used IS NULL",(code,))
    r=db.execute("SELECT session FROM device_grants WHERE digest=? AND expiry>?",(code,now)).fetchone()
    if not r:
        return "CLOSED"
    if not r["session"]:
        return "WAITING"
    online=db.execute("SELECT 1 FROM desk_presence WHERE owner=? AND seen>?",
                      ("staff/"+r["session"],now-PRESENCE_TTL)).fetchone()
    return "CONNECTED" if online else "PAIRED"


def pulse(db,now,device,stores,online=True):
    db.execute("DELETE FROM desk_presence WHERE seen<?",(now-60,))
    if online:
        # A newly seeded ASK table has no clock until its first authorized desk connects.
        # Heartbeats, a reconnect or a second clerk cannot extend it or reopen a closed table.
        db.executemany("""UPDATE slots SET valid_to=? WHERE store_id=?
                          AND mode='ASK' AND valid_to IS NULL""",
                       ((now+relay.ASK_WINDOW_SEC,sid) for sid in stores))
        db.execute("""INSERT INTO desk_presence(owner,seen,scope) VALUES(?,?,?)
                      ON CONFLICT(owner) DO UPDATE SET seen=excluded.seen,scope=excluded.scope""",
                   (device,now,json.dumps(stores)))
    else:
        db.execute("DELETE FROM desk_presence WHERE owner=?",(device,))


def active_desks(db,now):
    # A recent heartbeat cannot outlast the actual phone grant. Local desks have no grant deadline.
    rows=db.execute("""SELECT p.scope,g.expiry
          FROM desk_presence p
          LEFT JOIN device_grants g ON p.owner LIKE 'staff/%' AND g.session=substr(p.owner,7)
          WHERE p.seen>? AND (p.owner NOT LIKE 'staff/%' OR g.expiry>?)""",
          (now-PRESENCE_TTL,now))
    return [(json.loads(row["scope"]),row["expiry"]) for row in rows]


def covered(desks,until):
    return {sid for scope,expiry in desks if expiry is None or expiry>=until for sid in scope}


def available(db,now):
    return covered(active_desks(db,now),now)


def last_visit(db,r):
    return db.execute("""SELECT v.*,s.leg FROM receipt_steps s JOIN visits v ON v.res_id=s.res_id
                         WHERE s.receipt=? ORDER BY s.leg DESC LIMIT 1""",(r["id"],)).fetchone()


def match(a,b):
    return (a["sid"]!=b["sid"] and
            policy.compatible(CLASS[a["kind"]],a["price"],a["walk"],CLASS[b["kind"]],b["price"],b["walk"]))


def inquiry_window(slot,at,reply=PACE["fast"]):
    """Does this table allow the entire reply period for an inquiry started at this instant?"""
    return slot["mode"]=="ASK" and (slot["valid_to"] is None or slot["valid_to"]>=at+reply)


def steps(db,r):
    return db.execute("""SELECT s.leg,v.dest,v.status FROM receipt_steps s JOIN visits v ON v.res_id=s.res_id
                         WHERE s.receipt=? ORDER BY s.leg""",(r["id"],)).fetchall()


def options(db,now,r,party,route,pace="fast",exclude=(),room=MAX_LEGS):
    require(route in (*ROUTES,"NONE") and party in PARTIES and pace in PACE,"INVALID_INPUT",400)
    reply=PACE[pace]
    cfg=config(db)
    desks=active_desks(db,now)
    ready=covered(desks,now+reply)
    result=assess(db,now,r["origin"],party,route,receipt=True)
    out=[]
    rejected={}
    slots={}
    fresh=relay.freed(db,now)
    for row in result["candidates"]:
        sid=row["store_id"]
        if sid not in KINDS:
            continue
        if sid in exclude:
            rejected[sid]=["ALREADY_ASKED"]
            continue
        why=list(row["block_reasons"])
        if not row["inquiry"]:
            why.append("NOT_OPEN")
        if sid not in ready:
            why.append("NO_DESK")
        if cfg["hold_ttl_sec"]!=900:
            why.append("RACE_ONLY")
        if why:
            rejected[sid]=list(dict.fromkeys(why))
            continue
        # Even an expiring merchant session must allow the entire decision period.
        slot=db.execute("SELECT mode,valid_to FROM slots WHERE store_id=?",(sid,)).fetchone()
        if not inquiry_window(slot,now,reply):
            rejected[sid]=["NOT_OPEN"]
            continue
        slots[sid]=slot
        out.append({"sid":sid,"kind":KINDS[sid],"genre":VENUES[sid].category,"style":VENUES[sid].style,"table":VENUES[sid].table,"freed":fresh.get(sid),
                    "walk":row["walk_min"],"price":row["est_ticket_krw"],
                    "stay":row["stay_min"],"back":row["station_walk_min"],"margin":row["transit_margin_min"],
                    "order":row["last_order_hhmm"],"version":row["version"],"finish":row["leave_by"]})
    out.sort(key=lambda row:(row["freed"] is None,row["walk"],row["price"],row["sid"]))   # 방금 난 빈자리 first

    def reachable(sid,k):
        # The k-th backup starts no later than k full reply windows from now. Offer it only if a desk
        # and the table's own clock still cover that whole window; the handoff rechecks everything.
        start=now+k*(reply+HANDOFF_GRACE)
        return (start<r["until"] and sid in covered(desks,start+reply)
                and inquiry_window(slots[sid],start,reply))

    depth=max(0,min(CHAIN,room-1))
    for row in out:
        chain=[]
        for other in out:
            if len(chain)>=depth:
                break
            if match(row,other) and reachable(other["sid"],len(chain)+1):
                chain.append({"sid":other["sid"],"version":other["version"]})
        row["chain"]=chain
        row["alt"]=chain[0]["sid"] if chain else None
        row["alt_version"]=chain[0]["version"] if chain else None
    return {"items":out, "blocked":rejected, "reason":result["status"] if result["status"]!="OK" else None,
            "clock":result["sim_clock_hhmm"],"revision":result["revision"],"day":result["day"],
            "rail":result["transit_cutoff"].get("last_departure_hhmm"),
            "source":result["gate_snapshot"]["source_mode"],"route":route,"pace":pace,"reply":reply}


def may_restart(db,now,r,plan,last,legs):
    """A failed or stopped round can be followed by another one from the same browser."""
    return (now<r["until"] and r["due"] is None and last is not None and last["status"] in ROUND_OVER
            and r["phase"] in ("ASKED","RELAYED","SKIPPED","CANCELLED")
            and plan.get("round",1)<MAX_ROUNDS and legs<MAX_LEGS)


def state(db,now,token,owner,party=None,route="NONE",pace="fast",*,screen=False):
    r=record(db,token)
    common=dict(now=now,issued=r["issued"],until=r["until"],origin=r["origin"],party=r["printed_party"])
    if r["phase"]=="VOID":
        return dict(common,status="VOID")
    if not r["owner"]:
        if now >= r["until"]:
            return dict(common,status="LAPSED")
        common["party"]=r["printed_party"] if party is None else party
        return dict(common,status="READY",resume=bool(owner_visit(db,owner)) and not screen,
                    **options(db,now,r,common["party"],route,pace))
    mirror = (r["owner"]!=owner)
    if mirror and not screen:
        return {"status":"CLAIMED","now":now}
    v=last_visit(db,r)
    require(v,"NO_RESERVATION",404)
    common.update(party=v["party"],status=v["status"],leg=v["leg"],sid=v["dest"],
                  departed=v["checked"] is not None and v["released"] is not None,
                  deadline=v["expires"],source=v["source_mode"],route=v["route"],amount=v["amount"])
    detail=json.loads(v["detail"])
    item=detail["item"]
    plan=json.loads(r["consent"])
    common.update(walk=item["walk_min"],kind=KINDS[v["dest"]],margin=item["transit_margin_min"],
                  time=detail["time"],stay=item["stay_min"],price=item["est_ticket_krw"],
                  alt=plan["alt"],primary=plan["sid"],back=item["station_walk_min"],
                  rail=detail["transit"].get("last_departure_hhmm"),day=v["day"])
    if mirror:
        # The presenter may show the simulated destination but never another device’s entry code.
        common.update(mirror=True,route="NONE",rail=None,margin=None,amount=None)
    elif v["status"]=="HELD":
        common["code"]=v["code"][-6:]
    walked=steps(db,r)
    start=plan.get("start",1)
    chain=plan.get("chain") or ([{"sid":plan["alt"]}] if plan.get("alt") else [])
    again=may_restart(db,now,r,plan,v,len(walked))
    common.update(pace=plan.get("pace","fast"),reply=plan.get("reply",relay.REPLY_SEC),
                  round=plan.get("round",1),chain=[c["sid"] for c in chain],cursor=plan.get("cursor",0),
                  tried=[{"sid":s["dest"],"status":s["status"]} for s in walked if s["leg"]>=start],
                  again=again and not mirror)
    if v["status"]=="STOPPED" and was_withdrawn(db,v["res_id"]):
        common["status"]="WITHDRAWN"
    elif v["status"] in MOVE_ON and r["due"] is not None:
        common.update(status="SWITCHING",deadline=r["due"])
    elif r["phase"]=="CANCELLED":
        common["status"]="CANCELLED"
    elif v["status"] in MOVE_ON:
        common["status"]="EXHAUSTED"
    if common["again"] and common["status"] in ("EXHAUSTED","CANCELLED","WITHDRAWN","STOPPED","EXPIRED"):
        # Offer the next round right here: no dead end after refusals, silences or a withdrawal.
        common["menu"]=options(db,now,r,v["party"],v["route"],plan.get("pace","fast"),
                               exclude={s["dest"] for s in walked},room=MAX_LEGS-len(walked))
    return common


def create_leg(db,now,r,owner,plan,target,leg,auto=False):
    require(leg<=MAX_LEGS,"ROUND_LIMIT")
    reply=plan.get("reply",PACE["fast"])
    v=relay.allocate(db,now,owner,dict(origin_store_id=r["origin"],party_size=plan["party"],
        transit_dest=plan["route"],dest_store_id=target["sid"],version=target["version"],
        request_id="slip:"+r["id"]+":"+str(leg),_receipt=True,_reply_sec=reply,_auto=auto))
    require(v["status"]=="REQUESTED" and v["expires"]==now+reply,"NOT_OPEN")
    db.execute("INSERT INTO receipt_steps(receipt,leg,res_id) VALUES(?,?,?)",(r["id"],leg,v["res_id"]))
    return v


def normalized(spec):
    """Accept the relay payload and the earlier one-backup payload; the fingerprint uses this form."""
    chain=[{"sid":c["sid"],"version":int(c["version"])} for c in (spec.get("chain") or [])]
    if not chain and spec.get("consent"):
        require(spec.get("alt") and spec.get("alt_version") is not None,"NO_CONSENT",400)
        chain=[{"sid":spec["alt"],"version":int(spec["alt_version"])}]
    elif not spec.get("consent") and not chain:
        require(spec.get("alt") is None and spec.get("alt_version") is None,"NO_CONSENT",400)
    require(len(chain)<=CHAIN and len({c["sid"] for c in chain})==len(chain),"INVALID_INPUT",400)
    pace=spec.get("pace") or "fast"
    require(pace in PACE,"INVALID_INPUT",400)
    return {k:spec[k] for k in ("sid","route","party","version","revision","adult")} | {"pace":pace,"chain":chain}


def record_browse(db,now,r,total):
    # A QR preview (including the stage iframe) is not a guest action. Only count an
    # explicit category tap once per receipt. Keep neither category nor phone ID here.
    seen=db.execute("INSERT OR IGNORE INTO impressions VALUES(?,?,?,?)",
                    ("slip/"+r["id"],r["origin"],now,total))
    if seen.rowcount:
        emit(db,now,"SLIP_BROWSED",r["origin"],note="영수증 한 장의 첫 매장 탐색")


def browse(db,now,token):
    r=record(db,token)
    if not r["owner"] and r["phase"]!="VOID" and r["until"]>now:
        rows=options(db,now,r,r["printed_party"],"NONE")
        record_browse(db,now,r,len(rows["items"]))
    return {"status":"OK"}


def ask(db,now,token,owner,spec):
    r=record(db,token)
    require(r["phase"]!="VOID","SALE_VOID")
    spec=normalized(spec)
    fingerprint=digest(json.dumps(spec,sort_keys=True,separators=(",",":")))
    walked=[]
    round_no=1
    if r["owner"]:
        require(r["owner"]==owner,"CLAIMED")
        if fingerprint==r["fingerprint"]:
            return dict(state(db,now,token,owner),replay=True)
        # A different request from the same browser is only a new round after the last one failed.
        prior=json.loads(r["consent"])
        walked=steps(db,r)
        require(may_restart(db,now,r,prior,last_visit(db,r),len(walked)),"IDEMPOTENCY_CONFLICT")
        round_no=prior.get("round",1)+1
    else:
        require(r["until"]>now,"LAPSED",410)
    asked=[s["dest"] for s in walked]
    listing=options(db,now,r,spec["party"],spec["route"],spec["pace"],exclude=set(asked),
                    room=MAX_LEGS-len(walked))
    require(listing["revision"]==spec["revision"],"STALE_OFFER")
    primary=next((a for a in listing["items"] if a["sid"]==spec["sid"]),None)
    require(primary and primary["version"]==spec["version"],"NOT_AVAILABLE")
    require(primary["kind"]!="bar" or spec["adult"],"ADULT_REQUIRED",400)
    # The guest may narrow the offered backups (e.g. coffee only), never add or reorder them.
    offered=iter(primary["chain"])
    require(all(hop in offered for hop in spec["chain"]),"ALTERNATIVE_CHANGED")
    alt=spec["chain"][0] if spec["chain"] else None
    saved=dict(spec,primary=primary,day=listing["day"],reply=listing["reply"],round=round_no,cursor=0,
               start=len(walked)+1,asked=[*asked,spec["sid"]],consent=bool(spec["chain"]),
               alt=alt["sid"] if alt else None,alt_version=alt["version"] if alt else None)
    if round_no==1:
        record_browse(db,now,r,len(listing["items"]))
    # Later rounds are already capped per receipt (MAX_ROUNDS, MAX_LEGS); the per-minute tap guard
    # would otherwise count the relay's own hops and leave the guest at a dead end.
    first=create_leg(db,now,r,owner,saved,spec,len(walked)+1,auto=round_no>1)
    # Always keep a due time: the tick then closes the round (or moves on) at the reply deadline.
    due=first["expires"]+HANDOFF_GRACE
    db.execute("""UPDATE receipts SET owner=?,owner_since=COALESCE(owner_since,?),fingerprint=?,consent=?,
                  phase='ASKED',due=?,cancelled=NULL WHERE id=?""",
               (owner,now,fingerprint,json.dumps(saved),due,r["id"]))
    if spec["chain"]:
        emit(db,now,"RELAY_CONSENT",spec["sid"],first["res_id"],
             f"릴레이 동의 · {1+len(spec['chain'])}곳 · {listing['reply']}초씩 · {round_no}회차")
    return state(db,now,token,owner)


def after_expiration(db,now):
    # Never carry an old timed-out request into a fresh service after a restart.
    due=db.execute("SELECT * FROM receipts WHERE due<=? AND phase IN ('ASKED','RELAYED')",(now,)).fetchall()
    for r in due:
        last=last_visit(db,r)
        db.execute("UPDATE receipts SET due=NULL WHERE id=?",(r["id"],))
        if not last or last["status"] not in MOVE_ON:
            continue
        plan=json.loads(r["consent"])
        chain=plan.get("chain") or ([{"sid":plan["alt"],"version":plan["alt_version"]}] if plan.get("alt") else [])
        cursor=plan.get("cursor",0)
        reason=None
        sent=None
        db.execute("SAVEPOINT handoff")
        try:
            require(cursor<len(chain),"ROUND_DONE")
            require(not r["cancelled"],"NO_CONSENT")
            require(now-r["due"]<=MAX_LAG and now<r["until"],"HANDOFF_TOO_LATE")
            asked=plan.get("asked") or [plan["sid"]]
            current=options(db,now,r,plan["party"],plan["route"],plan.get("pace","fast"),exclude=set(asked))
            require(current["day"]==plan["day"],"SERVICE_DAY_CHANGED")
            require(current["revision"]==plan["revision"],"SETTINGS_CHANGED")
            live={i["sid"]:i for i in current["items"]}
            while cursor<len(chain) and not sent:
                # A backup that closed or changed meanwhile is skipped; the next one is still tried.
                hop=chain[cursor]
                item=live.get(hop["sid"])
                cursor+=1
                # Consent covers the table as shown; a table whose conditions changed is not asked.
                if item and item["version"]==hop["version"] and match(plan["primary"],item):
                    db.execute("SAVEPOINT leg")
                    try:
                        sent=(item["sid"],create_leg(db,now,r,r["owner"],plan,item,last["leg"]+1,auto=True))
                    except (RuleError, sqlite3.IntegrityError):
                        db.execute("ROLLBACK TO leg")
                    finally:
                        db.execute("RELEASE leg")
            require(sent,"NO_BACKUP")
        except (RuleError, sqlite3.IntegrityError) as exc:
            db.execute("ROLLBACK TO handoff")
            reason=exc.status if isinstance(exc,RuleError) else "NO_SEATS"
        finally:
            db.execute("RELEASE handoff")
        if sent:
            sid,v=sent
            plan.update(cursor=cursor,asked=[*(plan.get("asked") or [plan["sid"]]),sid])
            db.execute("UPDATE receipts SET phase='RELAYED',consent=?,due=? WHERE id=?",
                       (json.dumps(plan),v["expires"]+HANDOFF_GRACE,r["id"]))
            why="거절 뒤" if last["status"]=="DECLINED" else "무응답 뒤"
            emit(db,now,"RELAY_SENT",sid,v["res_id"],f"{why} · {last['leg']+1}번째 문의")
            continue
        if reason!="ROUND_DONE":
            emit(db,now,"RELAY_SKIPPED",chain[min(cursor,len(chain))-1]["sid"] if chain else None,note=reason)
        db.execute("UPDATE receipts SET phase='SKIPPED' WHERE id=?",(r["id"],))


def stop(db,now,token,owner=None,void=False):
    r=record(db,token)
    if not void:
        require(r["owner"] and owner==r["owner"],"UNKNOWN_RECEIPT",404)
    if r["phase"]=="VOID" or (r["phase"]=="CANCELLED" and not void):
        return {"status":r["phase"]}
    v=last_visit(db,r)
    if v:
        if v["status"] in ("REQUESTED","HELD"):
            relay.cancel(db,now,r["owner"],v["res_id"])
        elif v["status"] in MOVE_ON and r["due"]:
            pass  # between two shops of a relay: stopping cancels the next request
        elif not void or v["status"] in ("CHECKED_IN","SETTLED","REVIEW","REFUNDED","LEFT"):
            raise RuleError("VISIT_FINAL")
    require(void or v,"NO_RESERVATION",404)
    phase="VOID" if void else "CANCELLED"
    db.execute("UPDATE receipts SET phase=?,due=NULL,cancelled=? WHERE id=?",(phase,now,r["id"]))
    emit(db,now,"POS_VOID" if void else "STOPPED_BY_GUEST",r["origin"],note="추가 문의 없음")
    return {"status":phase}


def was_withdrawn(db,res):
    return bool(db.execute("SELECT 1 FROM events WHERE kind='STORE_WITHDRAWN' AND res_id=?",(res,)).fetchone())


def withdraw(db,now,v):
    # An exceptional cancellation is a failure by the receiving shop, never a guest no-show.
    if v["status"]=="STOPPED" and was_withdrawn(db,v["res_id"]):
        return {"status":"WITHDRAWN","replay":True}
    require(v["status"]=="HELD" and v["released"] is None,"NOT_HELD")
    relay.end_visit(db,v,relay.Stage.STOPPED,now,"수락 이후 매장에서 자리 제공 불가")
    relay.finish_handoff(db,v["res_id"])
    emit(db,now,"STORE_WITHDRAWN",v["dest"],v["res_id"],"표지 회수 · 재문의 없음")
    return {"status":"WITHDRAWN","replay":False}


def counter_state(db,now,scope):
    ready=covered(active_desks(db,now),now+PACE["fast"])
    cfg,obs,_,_,stop=gate_context(db,now)
    current=[]
    stores=[]
    for sid in scope:
        v=VENUES[sid]
        slot=db.execute("SELECT * FROM slots WHERE store_id=?",(sid,)).fetchone()
        window=inquiry_window(slot,now)
        stores.append(dict(sid=sid,name=v.name,mode=slot["mode"],version=slot["version"],
                           last=hhmm(slot["last_order"]),close=hhmm(slot["close_min"]),
                           capacity=slot["seats_available"],valid_to=slot["valid_to"],
                           inquiry_window=not stop and window and sid in ready,
                           renew_pair=not stop and window and sid not in ready))
    for r in db.execute("""SELECT v.*,s.leg FROM receipt_steps s JOIN visits v ON v.res_id=s.res_id
          WHERE released IS NULL ORDER BY CASE status WHEN 'REQUESTED' THEN 0 WHEN 'HELD' THEN 1 ELSE 2 END,
          v.created,v.rowid"""):
        if r["dest"] in scope:
            current.append(dict(res=r["res_id"],sid=r["dest"],name=VENUES[r["dest"]].name,leg=r["leg"],
                party=r["party"],status=r["status"],deadline=r["expires"],origin=ORIGINS[r["origin"]],
                amount=r["amount"],suggested=VENUES[r["dest"]].price*r["party"],
                walk=json.loads(r["detail"])["item"]["walk_min"],
                reply=round(r["expires"]-r["created"]) if r["status"]=="REQUESTED" else None))
    recent=[dict(at=e["at"],sid=e["store"],kind=e["kind"]) for e in db.execute(
       """SELECT at,store,kind FROM events WHERE kind IN ('CANCELLED','TIMED_OUT','EXPIRED','STOPPED',
       'RELAY_SENT','RELAY_SKIPPED','TABLE_CLEARED','DECLINED','STORE_WITHDRAWN') ORDER BY seq DESC LIMIT 40""")
       if e["store"] in scope][:4]
    return dict(now=now,stores=stores,current=current,events=recent,source=cfg["source"],
                gate=stop,replay_at=obs.get("evaluation_time"))
