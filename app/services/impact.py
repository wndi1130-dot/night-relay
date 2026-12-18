# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Reproducible counterfactuals for the desk, kept separate from observed visits."""
from ..catalog import ROUTES, VENUES, TRAINS, clock_min, hhmm, trip


def compare(day, start, sid="DEST_03", last_order=None, close=None, quiet=None):
    v=VENUES[sid]
    order=last_order if last_order is not None else clock_min(v.last_order)
    stop=min(close if close is not None else clock_min(v.close),quiet if quiet is not None else 1410)
    result=[]
    for key in ROUTES:
        run=trip(day,key)
        minute=run["cutoff_min"]-15-v.stay-v.back-10
        latest=min(order-15,stop-15-v.stay,minute)
        result.append({"route":key,"station":run["to"],"last":run["last_departure_hhmm"],
                       "train":run["legs"][0]["train"],"wait_margin":minute-start,
                       "latest_start":hhmm(latest),"allowed":latest>=start})
    return {"checks":result,"minutes_needed":15+v.stay+v.back+10,"ready":hhmm(start+15+v.stay+v.back+10),
            "last_order":hhmm(order),"close":hhmm(stop),"start":hhmm(start),"day":day,
            "transit_blocked":sum(row["wait_margin"]<0 for row in result),
            "stay":v.stay,"station_walk":v.back,"order_ok":start+15<=order,"finish_ok":start+15+v.stay<=stop}


def window():
    totals={}
    for day in TRAINS["days"]:
        examples=[compare(day,i) for i in range(1230,1351,5)]
        totals[day]={"combinations":len(ROUTES)*len(examples),
                     "transit_blocked":sum(e["transit_blocked"] for e in examples),
                     "any_blocked":sum(not r["allowed"] for e in examples for r in e["checks"])}
    return totals
