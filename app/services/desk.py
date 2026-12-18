# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
from ..catalog import VENUES, SALES, POPULATION, BUS, FORECAST, hhmm
from .impact import compare, window
from ..engine.allocator import assess, gate_context
from ..engine.ledger import trial
from ..engine.relay import expose
from .seoul_api import last_sample


def presenter(db,now,base_url,origin="ORIG_01",route="GANGNAM"):
    cfg,sample,start,day,stop=gate_context(db,now)
    check=assess(db,now,origin,2,route)
    rows={r["store_id"]:r for r in check["candidates"]}
    # The research ranking still evaluates its original ten shops. The staff queue
    # also receives receipt-only requests and needs a matching store for each of them.
    original=set(rows)
    for candidate in assess(db,now,origin,2,route,receipt=True)["candidates"]:
        rows.setdefault(candidate["store_id"],candidate)
    slots=[]
    for s in db.execute("SELECT * FROM slots ORDER BY store_id"):
        sid=s["store_id"]
        if sid not in rows:
            continue
        info=VENUES[sid].public()
        slots.append({**info,**dict(s),"last_order":hhmm(s["last_order"]),"close":hhmm(s["close_min"]),
                      "gates":rows[sid],"store_id":sid,"physical":s["seats_available"],
                      "receipt_only":sid not in original})
    active=[expose(r,now,True) for r in db.execute("""SELECT * FROM visits
             WHERE released IS NULL ORDER BY created DESC""")]
    events=[dict(r) for r in db.execute("SELECT * FROM events ORDER BY seq DESC LIMIT 30")]
    stats=dict(db.execute("""SELECT COUNT(*) AS attempts, COUNT(accepted) AS holds,
           COUNT(checked) AS arrivals, COALESCE(SUM(status='SETTLED' AND amount>0),0) AS paid,
           COALESCE(SUM(status='TIMED_OUT'),0) AS timeouts,
           COALESCE(SUM(status='EXPIRED'),0) AS no_shows,
           COALESCE(SUM(status='DECLINED'),0) AS declines,
           COALESCE(SUM(status='CANCELLED'),0) AS cancelled FROM visits""").fetchone())
    # Existing desk includes the legacy local experiment. Count one team for both legs of a receipt.
    extra=db.execute("SELECT COUNT(*) FROM receipt_steps WHERE leg=2").fetchone()[0]
    stats.update(teams=stats["attempts"]-extra,relayed=extra,
                 views=db.execute("SELECT COUNT(*) FROM impressions").fetchone()[0],
                 guards={r["code"]:r["hits"] for r in db.execute("SELECT * FROM guard_counts")})
    focus=next(r for r in slots if r["store_id"]=="DEST_03")
    rule=db.execute("SELECT last_order,close_min FROM slots WHERE store_id='DEST_03'").fetchone()
    from ..catalog import clock_min
    difference=compare(day,start,focus["store_id"],rule["last_order"],rule["close_min"],clock_min(cfg["quiet_deadline"]))
    return dict(settings=cfg,gate_snapshot=sample,latest_observation=last_sample(db),server_time=now,
                comparison=difference,
                stop=stop,clock=hhmm(start),day=day,stores=slots,reservations=active,
                events=events,trial_balance=trial(db),stats=stats,base_url=base_url,
                recommendations=check["recommendations"],transit=check["transit_cutoff"],
                seq=events[0]["seq"] if events else 0)


def evidence():
    areas=SALES["areas"]
    return dict(areas={key:{"name":x["label"],"all":x["categories"]["전체"],
                         "coffee":x["categories"].get("커피-음료"),
                         "pub":x["categories"].get("호프-간이주점")} for key,x in areas.items()},
                sales_rows=SALES["rows"],forecast=FORECAST,population=POPULATION,bus=BUS,
                window=window())
