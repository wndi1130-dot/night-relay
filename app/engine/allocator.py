# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""The same conditions apply at display, request and merchant acceptance."""
from ..catalog import VENUES, LEGACY_IDS, SALES, clock_min, hhmm, trip, walk_minutes
from . import policy
from ..services.seoul_api import snapshot, at_kst
from ..db import config


def gate_context(db, now, day=None):
    cfg = config(db)
    obs = snapshot(db, cfg, now)
    moment = clock_min(cfg["sim_clock_hhmm"])
    selected_day = day or cfg["day"]
    if cfg["source"] != "DEMO":
        if obs["source_mode"]=="REPLAY":
            from datetime import datetime
            dt=datetime.strptime(obs["evaluation_time"],"%Y-%m-%d %H:%M:%S")
        else:
            dt=at_kst(now)
        moment = dt.hour*60 + dt.minute + int(bool(dt.second))
        selected_day = ("DAY","DAY","DAY","DAY","DAY","SAT","END")[dt.weekday()]
    stop = None
    if cfg["quiet_stop"]:
        stop = "QUIET_STOP"
    elif not obs["usable"]:
        stop = "HELD_BY_STALENESS"
    elif obs["congest_lvl"] == "붐빔":
        stop = "CONGESTED_ZONE"
    elif moment < 18*60 or moment >= 24*60:
        stop = "OUTSIDE_HOURS"
    return cfg, obs, moment, selected_day, stop


def assess(db, now, origin, party, route, day=None, own_request=None, *, receipt=False):
    cfg, obs, start, day, stop = gate_context(db, now, day)
    transit = trip(day, route)
    district = SALES["areas"]["3110131"]["categories"]
    all_rows = []
    for slot in db.execute("""SELECT s.*,
       (SELECT res_id FROM visits v WHERE v.dest=s.store_id AND status='REQUESTED') pending
       FROM slots s ORDER BY store_id"""):
        sid = slot["store_id"]
        if not receipt and sid not in LEGACY_IDS:
            continue
        v = VENUES[sid]
        mode = slot["mode"]
        walk = walk_minutes(origin, sid)
        arrive = start + 15
        finish = arrive + v.stay
        latest = min(slot["close_min"], clock_min(cfg["quiet_deadline"]))
        need = finish + v.back + 10
        margin = policy.margin(start,v.stay,v.back,transit["cutoff_min"])
        reasons = []
        if stop:
            reasons.append(stop)
        if v.category == "주점" and not (receipt and sid in ("DEST_12","DEST_13","DEST_20","DEST_21")):
            reasons.append("ALCOHOL")
        if cfg["killswitch_enabled"] and v.lcb*v.margin <= 600:
            reasons.append("KILLSWITCH_PAUSED")
        if walk > 15:
            reasons.append("WALK_TOO_LONG")
        if arrive > slot["last_order"]:
            reasons.append("LAST_ORDER")
        if finish > latest:
            reasons.append("CLOSE_RISK")
        if margin is None and not (receipt and route=="NONE"):
            reasons.append("NO_STOP_TIME")
        elif margin is not None and margin < 0:
            reasons.append("LAST_TRANSIT_RISK")
        if slot["pending"] and slot["pending"] != own_request:
            reasons.append("ALREADY_ASKED")
        if mode in ("HELD","OCCUPIED") or slot["seats_available"] < party:
            reasons.append("NO_SEATS")
        if mode == "CLOSED" or (slot["valid_to"] is not None and slot["valid_to"] <= now):
            reasons.append("NOT_OPEN")
        ref = district.get(v.reference_category, {})
        all_rows.append(dict(store_id=sid, slot_id="SLOT_"+sid, name=v.name, offer=v.offer,
            category=v.category, zone=v.zone, inquiry=mode=="ASK", mode=mode, version=slot["version"],
            shop_index=int(sid[-2:]), seats_available=slot["seats_available"] if mode=="OPEN" else 0,
            walk_min=walk, stay_min=v.stay, station_walk_min=v.back, transit_margin_min=margin,
            last_order_hhmm=hhmm(slot["last_order"]), close_time_hhmm=hhmm(latest),
            est_ticket_krw=v.price, latest_arrival=hhmm(arrive), leave_by=hhmm(finish),
            board_ready=hhmm(need), q_star_pct=round(600/v.margin,2),
            est_q_lcb95_pct=v.lcb, category_index=ref.get("hourly_index"),
            passed=not reasons, block_reasons=reasons))
    ranked = sorted((r for r in all_rows if r["passed"]), key=lambda r: (r["walk_min"],r["est_ticket_krw"],r["store_id"]))
    for rank, row in enumerate(ranked, 1):
        row["rank"] = rank
    return dict(status=stop or ("OK" if ranked else "NO_MATCH"), gate_snapshot=obs,
                sim_clock_hhmm=hhmm(start), day=day, transit_cutoff=transit,
                recommendations=ranked[:3], candidates=all_rows, eligible_count=len(ranked),
                hold_ttl_sec=cfg["hold_ttl_sec"], revision=cfg["revision"])
