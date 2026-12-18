# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Keep simulation, linked orders and the field pilot in three separate datasets."""
import csv
import hashlib
import importlib.util
import io
import json
import math
import os
import subprocess
import sys
from datetime import date, timedelta
from itertools import product
from statistics import mean, stdev

from ..catalog import APP, DATA, VENUES
from ..engine.common import require

SIM = DATA / "sim"
TEST_START = date(2027, 4, 5)
FIELDS = ("total_teams","issued_teams","arrivals","valid_payments","total_sales","refunds","extra_cost",
          "open_minutes","walkins_lost","incidents")
# One order permutation for each matched weekday pair. Publish before a pilot begins.
def design():
    rows=[]
    for i in range(28):
        pair=i//14*7+i%7
        flip=hashlib.sha256(f"nr-seongsu-v2-{pair}".encode()).digest()[0] % 2
        arm = "QR" if (i//7)%2==flip else "VOICE"
        rows.append({"night":(TEST_START+timedelta(days=i)).isoformat(),"pair":pair+1,"arm":arm})
    return rows


def write_day(db,now,night,values):
    item=next((x for x in design() if x["night"]==night),None)
    require(item,"UNKNOWN_PILOT_NIGHT",400)
    require(set(values)==set(FIELDS) and all(type(v) is int and 0<=v<=10**10 for v in values.values()),
            "INVALID_PILOT_ROW",400)
    require(values["total_teams"]>=values["issued_teams"]>=values["arrivals"]>=values["valid_payments"]
            and values["refunds"]<=values["total_sales"] and values["open_minutes"]<=14400,
            "INCONSISTENT_PILOT_ROW",400)
    db.execute("""INSERT INTO pilot VALUES(?,?,?,?) ON CONFLICT(night) DO UPDATE SET
                 totals=excluded.totals,at=excluded.at""",(night,item["arm"],json.dumps(values),now))


def pilot_report(db):
    rows=design()
    saved={r["night"]:json.loads(r["totals"]) for r in db.execute("SELECT * FROM pilot")}
    paired={}
    for row in rows:
        item=saved.get(row["night"])
        if item is None:
            continue
        row.update(item)
        row["net"]=item["total_sales"]-item["refunds"]
        paired.setdefault(row["pair"],{})[row["arm"]]=row
    differences=[v["QR"]["net"]-v["VOICE"]["net"] for v in paired.values() if len(v)==2]
    n=len(differences)
    prob=None
    if n==14:
        # Exact two-sided randomization test for the sharp null. No carryover correction.
        observed=abs(sum(differences))
        prob=sum(abs(sum(s*x for s,x in zip(signs,differences)))>=observed
                 for signs in product((-1,1),repeat=n))/(2**n)
    return {"rows":rows,"filled":len(saved),"pairs":n,
            "mean_difference":round(mean(differences)) if n else None,
            "sd_difference":round(stdev(differences)) if n>1 else None,"p_two_sided":prob,
            "can_charge":False,"incremental_share":None}


def as_csv(labels, rows):
    stream=io.StringIO(newline="")
    writer=csv.writer(stream)
    writer.writerow(labels.values())
    for row in rows:
        writer.writerow([row.get(k) for k in labels])
    return "\ufeff"+stream.getvalue()


def pilot_csv(db):
    labels={"night":"계획일(예시)","pair":"짝","arm":"조건","total_teams":"계산팀",
            "issued_teams":"안내팀","arrivals":"도착팀","valid_payments":"유효결제팀",
            "total_sales":"참여점총매출원","refunds":"환불원","net":"마감순매출원",
            "extra_cost":"추가비용원","open_minutes":"영업분합","walkins_lost":"현장거절팀","incidents":"중단건"}
    return as_csv(labels,pilot_report(db)["rows"])


def extension(sid,parties):
    require(sid in VENUES,"INVALID_STORE",404)
    v=VENUES[sid]
    expected=round(parties*v.price*(v.lcb*v.margin/10000-.06))
    return {"scenario":"SIMULATION","store_id":sid,"expected_parties":parties,
            "assumed_one_ticket_per_party":True,"hour_extra_cost":25000,"net_before_cost":expected,
            "net_after_cost":expected-25000,"break_even_orders":math.ceil(25000/(expected/parties))
            if expected>0 else None,"profitable":expected>25000,"automatic_extension":False}


def baseline():
    with (SIM/"09_night_relay_3mode_sim.csv").open(encoding="utf-8-sig") as f:
        rows=[{k:(v if k=="mode" else float(v) if "." in v else int(v)) for k,v in row.items()}
              for row in csv.DictReader(f)]
    return {"modes":rows,"nights":30,"seed":20261207,"source":"SIMULATION","recomputed":False}


def run_model(nights):
    require(nights in {5,30},"INVALID_NIGHTS",400)
    env={k:v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","USERPROFILE","LOCALAPPDATA","PATH","TEMP","TMP","WINDIR","PROGRAMFILES"}}
    env.update(OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1",PYTHONUTF8="1")
    try:
        result=subprocess.run([sys.executable,"-B","-X","utf8","-m","app.services.experiment",str(nights)],
                              cwd=APP.parent,timeout=90,capture_output=True,encoding="utf-8",env=env,
                              creationflags=0x08000000 if os.name=="nt" else 0)
        require(result.returncode==0,"SIMULATION_FAILED",503)
        return json.loads(result.stdout)
    except (subprocess.TimeoutExpired,OSError,ValueError):
        fail="SIMULATION_UNAVAILABLE"
        require(False,fail,503)


def calculate(nights):
    src=SIM/"simulate_night_relay_3mode.py"
    if hashlib.sha256(src.read_bytes()).hexdigest()!="3cf2914a18031735da6fdf26008ddcd9f0004312033936a510b17198260621bf":
        raise ValueError("Simulation version changed")
    spec=importlib.util.spec_from_file_location("relay_model",src)
    module=importlib.util.module_from_spec(spec)
    sys.modules[spec.name]=module
    spec.loader.exec_module(module)
    module.OUT_SIM_CSV=io.StringIO()
    table,lifts=module.run_4mode_ablation(module.load_seoul_anchors(),n_nights=nights)
    records=table.to_dict("records")
    return {"modes":records,"lifts":lifts,"nights":nights,"seed":20261207,
            "source":"SIMULATION","recomputed":True}


if __name__=="__main__":
    n=int(sys.argv[1])
    if n not in (5,30):
        raise SystemExit(2)
    print(json.dumps(calculate(n), ensure_ascii=False))
