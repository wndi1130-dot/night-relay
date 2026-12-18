# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""Local POS events, isolated counter pairing and anonymous receipt web routes."""
import hashlib
import base64
import io
import json
import re
from functools import lru_cache
from pathlib import Path

import qrcode
from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from pydantic import Field
from typing import Literal

from . import contracts as forms
from .catalog import APP, LEGACY_IDS, MAX_PARTY, VENUES
from .db import config,emit
from .engine import relay,ledger,receipt
from .engine.common import require
from .services import receipt_report, transit_live, trip_plan


class Issue(forms.Contract):
    event_id: forms.Id
    origin: Literal["ORIG_01"]="ORIG_01"
    party:int=Field(default=2,ge=1,le=MAX_PARTY)


class BoothRound(forms.Contract):
    event_id: forms.Id
    party:int=Field(ge=1,le=MAX_PARTY)
    scenario: Literal["normal","late","city","past"]


class Places(forms.Contract):
    chip: Literal["",*trip_plan.CHIPS]=""
    q: str=Field(default="",max_length=40)
    start: forms.Id="ORIGIN"


class Trip(forms.Contract):
    lat: float|None=Field(default=None,ge=37.2,le=37.9)
    lon: float|None=Field(default=None,ge=126.6,le=127.4)
    station: forms.Id|None=None     # one of the nine timetable stations: no map download needed
    name: str=Field(default="",max_length=40)
    start: forms.Id="ORIGIN"


def tmap_headers():
    key=transit_live.keys().get("TMAP_APP_KEY")
    return {"appKey":key,"Accept":"application/json"} if key else None


class Resume(forms.Contract):
    event_id: forms.Id|None=None
    active: bool=False


class CounterRefund(forms.Contract):
    sid: forms.Id
    res: forms.Id
    expected: forms.Money
    amount: forms.Money


class Pair(forms.Contract):
    scope: forms.Id


class Key(forms.Contract):
    key: forms.Id


class Hop(forms.Contract):
    sid: forms.Id
    version:int=Field(ge=0)


class Ask(forms.Contract):
    sid: forms.Id
    route: forms.Id="NONE"
    party:int=Field(ge=1,le=MAX_PARTY)
    version:int=Field(ge=0)
    revision:int=Field(ge=0)
    consent:bool=False
    alt:forms.Id|None=None
    alt_version:int|None=Field(default=None,ge=0)
    adult:bool=False
    pace:Literal["fast","slow"]="fast"
    chain:list[Hop]=Field(default_factory=list,max_length=2)


class Duty(forms.Contract):
    sid: forms.Id
    version: int=Field(ge=0)
    mode: Literal["ASK","CLOSED"]
    last: forms.Clock|None=None
    close: forms.Clock|None=None


class Decide(forms.Contract):
    sid: forms.Id
    res: forms.Id
    action: Literal["yes","no","check","pay","leave","withdraw"]
    code: str|None=Field(default=None,pattern=r"^[0-9]{6}$")
    amount: forms.Money|None=None


def bitmap(url):
    bitmap=qrcode.make(url,error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=10,border=4)
    file=io.BytesIO()
    bitmap.save(file,format="PNG")
    return Response(file.getvalue(),media_type="image/png")


SCRIPTS=("kit.js","figures.js","words.js","slip.js")
ASSETS=(*SCRIPTS,"atlas.json","city.json","times.json","route.wasm","slip.css","atlas.js")


def bundle():
    """A refresh sees design edits without clearing a live receipt or restarting the server."""
    root=APP/"static"
    versions=tuple((s.st_mtime_ns,s.st_size) for s in ((root/name).stat() for name in ASSETS))
    return read_bundle(root,versions)


@lru_cache(maxsize=1)
def read_bundle(root,versions):
    atlas=json.loads((root/"atlas.json").read_text(encoding="utf-8"))
    atlas["city"]=json.loads((root/"city.json").read_text(encoding="utf-8"))
    shared=dict(times=json.loads((root/"times.json").read_text(encoding="utf-8")),
                wasm=base64.b64encode((root/"route.wasm").read_bytes()).decode("ascii"))
    code="\n".join((root/name).read_text(encoding="utf-8") for name in SCRIPTS)
    return shared,code,(root/"slip.css").read_text(encoding="utf-8"),atlas,(root/"atlas.js").read_text(encoding="utf-8")


def install(app,tx,render,local,public_url,dbase):
    def who(req):
        sid=req.cookies.get("nr_counter","")
        return ("pc/"+req.state.owner) if local(req) else "staff/"+receipt.digest(sid)

    def scope(req,db,now):
        return receipt.ALL if local(req) else receipt.session_scope(db,now,req.cookies.get("nr_counter",""))

    @app.get("/show")
    def display(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        return render("show",url=public_url,local_mode=public_url.startswith(("http://127.","http://localhost")),
                      internet=public_url.startswith("https://"),
                      stores={k:VENUES[k].name for k in receipt.ALL})

    @app.get("/counter")
    def counter(req:Request):
        return render("counter",pc=local(req))

    @app.get("/resume-visit")
    def own_receipt(req:Request):
        with tx() as (db,now):
            r=receipt.restored(db,now,receipt.owner_visit(db,req.state.owner))
            require(r,"NO_RESERVATION",404)
            return RedirectResponse("/s/"+r["token"],303)

    @app.get("/s/{token}")
    def guest(token:str,req:Request,stage:bool=False):
        require(re.fullmatch("[a-zA-Z0-9_-]{22}",token),"UNKNOWN_RECEIPT",404)
        with tx() as (db,now):
            stage=stage and local(req)
            initial=receipt.state(db,now,token,req.state.owner,screen=stage)
        # Inline the UI and offline map. The four sculptures preload independently so that a
        # slow thumbnail never blocks a request and subsequent scans can reuse the artwork.
        # These are trusted application files only. No receipt content enters the executable script.
        base,code,decor,district,paint=bundle()
        boot_assets=dict(base,stage=stage)
        if req.headers.get("save-data","").lower()!="on" and req.query_params.get("art")!="ink":
            boot_assets["art"]={}
            if req.query_params.get("art")=="inline":
                root=APP/"static"
                boot_assets["art"]={name:base64.b64encode((root/"art"/f"{name}.webp").read_bytes()).decode("ascii")
                                    for name in ("cafe","grill","bar","bus")}
        return render("slip",slip=token,initial=initial,bundle=code,decor=decor,
                      pack=boot_assets,nonce=req.state.page_nonce,district=district,paint=paint)

    @app.post("/api/pos/issue")
    def issue(req:Request,b:Issue):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            data=receipt.issue(db,now,b.event_id,b.origin,b.party)
            return dict(data,link=public_url+"/s/"+data["token"])

    @app.post("/api/pos/resume")
    def resume(req:Request,b:Resume):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            return {"receipt":receipt.resume(db,now,b.event_id,active_only=b.active,owner=req.state.owner)}

    @app.post("/api/pos/round")
    def prepare(req:Request,b:BoothRound):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            data=receipt.booth_round(db,now,b.event_id,b.party,b.scenario)
            return dict(data,link=public_url+"/s/"+data["token"])

    @app.get("/api/pos/paper")
    def paper(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            r=receipt.paper(db,now)
            return {"token":r["token"] if r else None,"until":r["until"] if r else None,
                    "party":r["party"] if r else None,
                    "local":public_url.startswith(("http://127.","http://localhost"))}

    @app.get("/api/pos/report")
    def report(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            return receipt_report.summary(db)

    @app.get("/api/pos/teams.csv")
    def teams_csv(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            data=receipt_report.export_csv(db)
        return Response(data,media_type="text/csv",
                        headers={"Content-Disposition":'attachment; filename="night-relay-teams.csv"'})

    @app.get("/api/pos/print/{token}")
    def slip_bitmap(token:str,req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            require(receipt.printable(receipt.record(db,token),now),"NOT_PRINTABLE")
        return bitmap(public_url+"/s/"+token)

    @app.post("/api/pos/void/{token}")
    def pos_void(token:str,req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            return receipt.stop(db,now,token,void=True)

    @app.post("/api/pos/pair")
    def new_pair(req:Request,b:Pair):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            data=receipt.pair_key(db,now,b.scope)
            return dict(data,link=public_url+"/counter#"+data["key"])

    @app.get("/api/pos/pair/{key}")
    def pair_bitmap(key:str,req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            require(db.execute("SELECT 1 FROM device_grants WHERE digest=? AND expiry>? AND used IS NULL",
                                (receipt.digest(key),now)).fetchone(),"INVALID_PAIR",404)
        return bitmap(public_url+"/counter#"+key)

    @app.post("/api/pos/unpair")
    def unpair(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            db.execute("DELETE FROM device_grants")
            db.execute("DELETE FROM desk_presence WHERE owner LIKE 'staff/%'")
            emit(db,now,"PAIR_CLEARED")
            return {"status":"CLEARED"}

    @app.post("/api/pos/pair-state")
    def invitation(req:Request,b:Key):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            return {"status":receipt.pair_state(db,now,b.key)}

    @app.post("/api/pos/pair-close")
    def close_invitation(req:Request,b:Key):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            return {"status":receipt.pair_state(db,now,b.key,close=True)}

    @app.get("/api/pos/health")
    def pos_health(req:Request):
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            cfg=config(db)
            current=db.execute("""SELECT COUNT(*) FROM receipt_steps s JOIN visits v ON v.res_id=s.res_id
                                  WHERE v.released IS NULL""").fetchone()[0]
            desks=receipt.active_desks(db,now)
            available=sorted(receipt.covered(desks,now))
            paired=sum(expiry is not None for _,expiry in desks)
            return dict(active=current,online=available,paired=paired,now=now,source=cfg["source"],
                        clock=cfg["sim_clock_hhmm"],day=cfg["day"],quiet=cfg["quiet_stop"],
                        stale=cfg["force_stale_16m"],crowded=cfg["force_congested"],
                        native=bool(receipt.policy.CORE))

    @app.post("/api/pos/reopen")
    def reopen(req:Request):
        """Reopen unoccupied demo fixtures; never cancel a live visit or erase payment history."""
        require(local(req),"PRESENTER_ONLY",403)
        with tx() as (db,now):
            receipt.reopen(db,now)
            return {"status":"READY"}

    @app.post("/api/counter/join")
    def join(req:Request,b:Key,res:Response):
        with tx() as (db,now):
            session=receipt.join(db,now,b.key,req.cookies.get("nr_counter"))
            res.set_cookie("nr_counter",session,max_age=4*3600,httponly=True,samesite="strict",
                           secure=req.url.scheme=="https",path="/api/counter")
            return {"status":"PAIRED"}

    @app.get("/api/counter/state")
    def desk(req:Request):
        with tx() as (db,now):
            stores=scope(req,db,now)
            receipt.pulse(db,now,who(req),stores)
            return receipt.counter_state(db,now,stores)

    @app.post("/api/counter/away")
    def hide(req:Request):
        with tx() as (db,now):
            receipt.pulse(db,now,who(req),scope(req,db,now),False)
            return {"status":"PAUSED"}

    @app.post("/api/counter/duty")
    def duty(req:Request,b:Duty):
        with tx() as (db,now):
            require(b.sid in scope(req,db,now),"WRONG_COUNTER",403)
            return relay.edit_slot(db,now,b.sid,mode=b.mode,version=b.version,set_seats=VENUES[b.sid].table,
                                   last_order=b.last,close=b.close)

    @app.post("/api/counter/act")
    def act(req:Request,b:Decide):
        with tx() as (db,now):
            require(b.sid in scope(req,db,now),"WRONG_COUNTER",403)
            require(db.execute("SELECT 1 FROM receipt_steps WHERE res_id=?",(b.res,)).fetchone(),
                    "NO_RESERVATION",404)
            r=relay.row_for(db,b.res)
            require(r["dest"]==b.sid,"WRONG_COUNTER",403)
            if b.action=="withdraw":
                return receipt.withdraw(db,now,r)
            if b.action in ("yes","no"):
                value=relay.decide(db,now,b.sid,b.res,b.action=="yes")
                return {"status":value["status"]}
            if b.action=="check":
                require(b.code and r["code"]=="NR"+b.code,"INVALID_CODE",409)
                return {"status":relay.check_in(db,now,b.sid,b.code)["status"]}
            if b.action=="pay":
                require(b.amount,"INVALID_AMOUNT",400)
                return ledger.settle(db,now,b.res,"paid_"+b.res,"order_"+b.res,b.amount,b.sid)
            return relay.release(db,now,b.sid,b.res)

    @app.get("/api/counter/payments")
    def payments(req:Request):
        with tx() as (db,now):
            items=ledger.counter_payments(db,scope(req,db,now))
            return {"items":[dict(v,name=VENUES[v["sid"]].name) for v in items]}

    @app.post("/api/counter/refund")
    def correct(req:Request,b:CounterRefund):
        with tx() as (db,now):
            require(b.sid in scope(req,db,now),"WRONG_COUNTER",403)
            return ledger.counter_refund(db,now,b.res,b.sid,b.expected,b.amount)

    @app.get("/api/slip/{token}")
    def slip(token:str,req:Request,party:int|None=None,route:str="NONE",pace:str="fast",stage:bool=False):
        with tx() as (db,now):
            return receipt.state(db,now,token,req.state.owner,party,route,pace,screen=stage and local(req))

    @app.get("/api/slip/{token}/transit")
    async def transit(token:str,to:str,start:str="ORIGIN"):
        # Only a real receipt may spend the transit quota; the answer carries no personal data.
        with tx() as (db,now):
            receipt.record(db,token)
        atlas=bundle()[3]
        return await transit_live.live(atlas,to,start if start in atlas["dest"] else None,now)

    # Any place or address (12-16). POST keeps a typed address out of URLs and history; nothing is stored.
    @app.post("/api/slip/{token}/places")
    async def places(token:str,b:Places):
        with tx() as (db,now):
            receipt.record(db,token)
        atlas=bundle()[3]
        near=tuple((atlas["dest"].get(b.start) or {}).get("pt") or atlas["origin"])
        return await trip_plan.nearby(b.chip,b.q,near,tmap_headers(),now)

    @app.post("/api/slip/{token}/trip")
    async def trip(token:str,b:Trip):
        with tx() as (db,now):
            receipt.record(db,token)
        atlas=bundle()[3]
        start=tuple((atlas["dest"].get(b.start) or {}).get("pt") or atlas["origin"])
        if b.station:
            found=atlas["stations"].get(b.station)
            require(found,"UNKNOWN_STATION",404)
            end,name=(found[1],found[2]),b.name or found[0]
        else:
            require(b.lat is not None and b.lon is not None,"INVALID_INPUT",400)
            end,name=(b.lat,b.lon),b.name
        return await trip_plan.trip(start,end,name,now,tmap_headers())

    @app.post("/api/slip/{token}/browse")
    def browse(token:str):
        with tx() as (db,now):
            return receipt.browse(db,now,token)

    @app.post("/api/slip/{token}/ask")
    def ask(token:str,req:Request,b:Ask):
        with tx() as (db,now):
            return receipt.ask(db,now,token,req.state.owner,b.model_dump())

    @app.post("/api/slip/{token}/cancel")
    def cancel(token:str,req:Request):
        with tx() as (db,now):
            return receipt.stop(db,now,token,req.state.owner)
