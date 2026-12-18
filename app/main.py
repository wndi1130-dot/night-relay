# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""FastAPI assembly. Staff actions are restricted to the presenting computer."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, contextmanager, suppress
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import ipaddress
import json
import os
import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader, select_autoescape
import qrcode
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import GZipMiddleware
from starlette.datastructures import MutableHeaders

from .catalog import APP, ORIGINS, VENUES, ROUTES, ALIASES, desk_id
from . import contracts as forms
from .db import Database, config, emit
from .engine import relay, ledger, receipt
from . import receipt_routes
from .engine.common import RuleError, require
from .services import experiment, seoul_api, desk

load_dotenv(APP / ".env", override=False)
templates = Environment(loader=FileSystemLoader(APP/"templates"),autoescape=select_autoescape())
LOCAL = {"localhost","127.0.0.1","::1","testclient"}
GUEST = "/r/ORIG_01"
# What a phone needs. Every other path stays closed to the internet listener, including new ones.
GATE_PAGES = {"/","/counter","/resume-visit","/health","/api/events/stream"}
GATE_TREES = ("/s/","/static/","/api/slip/","/api/counter/")


def local(request):
    return request.client is not None and request.client.host in LOCAL and request.url.hostname in LOCAL


def ticket_base(value,gate=0):
    if not value:
        return "http://127.0.0.1:8000"
    target=urlsplit(value)
    if target.scheme not in ("http","https") or target.username or target.password or target.query or target.fragment or target.path not in ("","/"):
        raise ValueError("Invalid PUBLIC_BASE_URL")
    if gate:
        if target.scheme!="https" or target.port is not None or not (target.hostname or "").endswith(".ts.net"):
            raise ValueError("The internet listener needs its own tunnel address")
        return value.rstrip("/")
    if target.hostname not in LOCAL:
        try:
            ip=ipaddress.ip_address(target.hostname or "")
        except ValueError:
            raise ValueError("Use a private LAN address") from None
        if not ip.is_private or ip.is_multicast or ip.is_unspecified:
            raise ValueError("Use a private LAN address")
    return value.rstrip("/")


class RequestBoundaries:
    """Attach policy headers directly to the ASGI response, including a long-lived event stream."""
    def __init__(self, app):
        self.app=app

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        gate,host=scope["app"].state.gate
        if gate and (scope.get("server") or ("",0))[1]==gate:
            # The tunnel connects from 127.0.0.1 and forwards a Host header chosen by the visitor.
            # Only the listening port tells it apart from the presenting computer.
            scope=dict(scope,scheme="https",client=("internet",0))
            if Request(scope).headers.get("host","").lower()!=host:
                return await JSONResponse({"status":"WRONG_HOST"},421)(scope,receive,send)
            if scope["path"] not in GATE_PAGES and not scope["path"].startswith(GATE_TREES):
                return await JSONResponse({"status":"PRESENTER_ONLY"},403)(scope,receive,send)
        request=Request(scope,receive=receive)
        path=request.url.path
        if path.startswith(("/merchant","/ops","/api/merchant","/api/ops")) and not local(request):
            return await JSONResponse({"status":"PRESENTER_ONLY"},403)(scope,receive,send)
        if path.startswith("/api/relay/") and not local(request) and not request.app.state.legacy_guest:
            return await JSONResponse({"status":"RECEIPT_REQUIRED"},403)(scope,receive,send)
        if request.method=="POST":
            origin=request.headers.get("origin")
            if origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
                return await JSONResponse({"status":"INVALID_ORIGIN"},403)(scope,receive,send)
            if request.headers.get("sec-fetch-site")=="cross-site":
                return await JSONResponse({"status":"INVALID_ORIGIN"},403)(scope,receive,send)
            length=request.headers.get("content-length","0")
            if not length.isdecimal() or len(length)>7 or int(length)>32000:
                return await JSONResponse({"status":"BODY_LIMIT"},413)(scope,receive,send)
            if length!="0" and request.headers.get("content-type","").split(";")[0]!="application/json":
                return await JSONResponse({"status":"JSON_REQUIRED"},415)(scope,receive,send)
        cookie=request.cookies.get("nr_ticket","")
        fresh=not (len(cookie)==32 and cookie.isascii() and cookie.replace("_","").replace("-","").isalnum())
        if fresh:
            cookie=secrets.token_urlsafe(24)
        request.state.owner=hashlib.sha256(cookie.encode("ascii")).hexdigest()
        if path.startswith("/s/"):
            request.state.page_nonce=secrets.token_urlsafe(18)

        async def respond(message):
            if message["type"]=="http.response.start":
                headers=MutableHeaders(scope=message)
                if fresh and not path.startswith("/static/"):
                    temporary=Response()
                    # A guest returning through a map or the camera must keep the same owner
                    # on a top-level GET. Cross-site mutations remain blocked above.
                    temporary.set_cookie("nr_ticket",cookie,httponly=True,samesite="lax",
                                         secure=request.url.scheme=="https",max_age=43200)
                    headers.append("set-cookie",temporary.headers["set-cookie"])
                headers["Cache-Control"]="public, no-cache" if path.startswith("/static/") else "no-store"
                if path.startswith(("/s/","/counter","/show","/api/slip","/api/pos","/api/counter")):
                    headers["X-Robots-Tag"]="noindex, nofollow, noarchive"
                headers["Referrer-Policy"]="no-referrer"
                headers["X-Content-Type-Options"]="nosniff"
                headers["Content-Security-Policy"]=("default-src 'self'; img-src 'self' data:; "
                    "style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'; form-action 'self'")
                if path.startswith("/s/"):
                    headers["Content-Security-Policy"]+=f"; script-src 'self' 'nonce-{request.state.page_nonce}' 'wasm-unsafe-eval'"
            await send(message)
        await self.app(scope,receive,respond)


def create_app(db_path=None, clock=time.time, base=None, *, legacy_guest=False, gate=None, link=None):
    database=Database(db_path or os.getenv("NIGHT_RELAY_DB") or APP/"data"/"local"/"demo.db")
    instance=desk_id(database.path)
    gate=int(os.getenv("NIGHT_RELAY_GATE") or 0) if gate is None else gate
    # `link` comes only from app.lounge, which has already checked the public origin and adds the room to it.
    public_url=link or ticket_base(base or os.getenv("PUBLIC_BASE_URL"),gate)
    default_ttl=10 if os.getenv("DEFAULT_HOLD_TTL_SEC")=="10" else 900
    capture_lock=asyncio.Lock()
    batch_lock=asyncio.Lock()
    demo_lock=threading.Lock()
    current=lambda: int(clock())
    # One workstation process. Tell open screens that the DB changed only after commit.
    # No receipt IDs, personal data, store identifiers or PINs go through this channel.
    signals=set()
    latest=0

    def notify(seq):
        nonlocal latest
        if seq<=latest:
            return
        latest=seq
        for signal in tuple(signals):
            signal.set()

    def end_streams():
        app.state.closing=True
        for signal in tuple(signals):
            signal.set()

    @contextmanager
    def tx():
        # A rejected action must not roll back already due expirations.
        problem=None
        with database.transaction() as db:
            at=current()
            relay.expire(db,at)
            receipt.after_expiration(db,at)
            db.execute("SAVEPOINT perform_action")
            try:
                yield db,at
            except RuleError as exc:
                db.execute("ROLLBACK TO perform_action")
                problem=exc
            finally:
                db.execute("RELEASE perform_action")
        if problem is not None:
            raise problem

    def cleanup_due():
        with database.transaction(False) as db:
            due=db.execute("""SELECT MIN(at) FROM (SELECT MIN(valid_to) AS at FROM slots
                         UNION ALL SELECT MIN(expires) FROM visits UNION ALL SELECT MIN(due) FROM receipts)""").fetchone()[0]
        if due is not None and due<=current():
            with database.transaction() as db:
                instant=current()
                relay.expire(db,instant)
                receipt.after_expiration(db,instant)
        return due

    @asynccontextmanager
    async def lifespan(_app):
        database.initialize(current(),default_ttl)
        app.state.closing=False
        owner_loop=asyncio.get_running_loop()
        def committed(seq):
            if seq>latest and not owner_loop.is_closed():
                with suppress(RuntimeError):
                    owner_loop.call_soon_threadsafe(notify,seq)
        database.on_event=committed
        cleanup_due()
        notify(sequence())
        async def timer():
            seen,due,again=-1,None,0
            while True:
                await asyncio.sleep(1)
                # Hundreds of public rooms share one host. A room nobody watches sleeps: the next request settles its
                # deadlines first. A watched room reads the database after a change, at a deadline, or every 10 s.
                if link and (not signals or (seen==latest and current()<min(again,due or again))):
                    continue
                seen,again=latest,current()+10
                try:
                    due=await run_in_threadpool(cleanup_due)
                except sqlite3.OperationalError:
                    # Every state-changing request independently checks expiry under a write lock.
                    await asyncio.sleep(1)
        task=asyncio.create_task(timer())
        try:
            yield
        finally:
            database.on_event=None
            end_streams()
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app=FastAPI(title="Night Relay",lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
    app.state.database=database
    # Old phone experiments use an explicit test-only factory argument. The desk never enables it.
    app.state.legacy_guest=legacy_guest
    app.state.gate=(gate,urlsplit(public_url).hostname)
    app.state.end_streams=end_streams
    app.add_middleware(GZipMiddleware, minimum_size=720, compresslevel=5)
    app.mount("/static",StaticFiles(directory=APP/"static"),name="static")

    app.add_middleware(RequestBoundaries)

    @app.exception_handler(RuleError)
    async def business_error(request,exc):
        if request.url.path.startswith("/s/") and exc.status=="UNKNOWN_RECEIPT":
            return rescan(request,404)
        return JSONResponse({"status":exc.status,**exc.info},exc.http)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request,exc):
        fields=[str(part) for e in exc.errors() for part in e["loc"] if part!="body"]
        code="REJECTED_INVALID_SEATS" if any(k in fields for k in ("party_size","delta","set_seats")) else "INVALID_INPUT"
        return JSONResponse({"status":code},400)

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_error(request,exc):
        return JSONResponse({"status":"DB_UNAVAILABLE"},503)

    @app.get("/")
    def home(request:Request):
        if local(request):
            return RedirectResponse("/show",303)
        return RedirectResponse(GUEST,303) if legacy_guest else rescan(request)

    @app.get("/s/")
    def missing_link(request:Request):
        return rescan(request,404)

    @app.get("/health")
    def health(request:Request):
        with database.transaction(False) as db:
            db.execute("SELECT 1 FROM settings").fetchone()
        status={"service":"night-relay","version":2,"ready":True}
        # A second launch may reuse only the same listener and QR address.
        if local(request):
            status["desk_base"]=public_url
            status["desk_id"]=instance
        return status

    def render(page,**kwargs):
        return HTMLResponse(templates.get_template(page+".html").render(page=page,**kwargs))

    def rescan(request,status=200):
        language=request.query_params.get("lang","").lower()
        if language not in ("ko","en","ja","zh"):
            language=request.headers.get("accept-language","ko")[:2].lower()
        if language not in ("ko","en","ja","zh"):
            language="en"
        response=render("rescan",language=language,missing=status!=200)
        response.status_code=status
        return response

    receipt_routes.install(app,tx,render,local,public_url,database)

    @app.get("/r/{origin_id}")
    def customer(origin_id:str,request:Request):
        if not (local(request) or legacy_guest):
            return rescan(request,410)
        require(origin_id in ORIGINS, "INVALID_ORIGIN",404)
        return render("guest",origin=origin_id,local=local(request))

    @app.get("/merchant/{store_id}")
    def merchant(store_id:str):
        require(store_id in VENUES,"INVALID_STORE",404)
        return render("merchant",store=store_id,venues=VENUES)

    @app.get("/ops")
    def ops():
        return render("ops",origins=ORIGINS,venues=VENUES)

    @app.get("/ops/ledger")
    def ledger_screen():
        return render("ledger",venues=VENUES)

    @app.get("/ops/pilot")
    def pilot_screen():
        return render("pilot")

    @app.get("/ops/cards")
    def cards():
        return render("cards",base_url=public_url,origins=ORIGINS)

    @app.get("/api/relay/self")
    def mine(request:Request):
        with tx() as (db,now):
            r=db.execute("""SELECT * FROM visits WHERE owner=? AND released IS NULL
                             ORDER BY created DESC,rowid DESC LIMIT 1""",(request.state.owner,)).fetchone()
            return {"visit":relay.expose(r,now) if r else None, "now":now}

    @app.post("/api/relay/recommend")
    def recommend(request:Request,body:forms.Search):
        with tx() as (db,now):
            return relay.recommendations(db,now,request.state.owner,body.model_dump())

    @app.post("/api/relay/hold",status_code=201)
    def hold(request:Request,body:forms.Hold):
        with tx() as (db,now):
            return relay.allocate(db,now,request.state.owner,body.model_dump(),
                                  demo_fallback=body.auto_fallback and local(request))

    @app.get("/api/relay/status/{res_id}")
    def reservation(request:Request,res_id:str):
        with tx() as (db,now):
            return relay.expose(relay.row_for(db,res_id,request.state.owner),now)

    @app.post("/api/relay/cancel/{res_id}")
    def cancel(request:Request,res_id:str):
        with tx() as (db,now):
            return relay.cancel(db,now,request.state.owner,res_id)

    @app.post("/api/merchant/seats")
    def seats(body:forms.Capacity):
        with tx() as (db,now):
            args=body.model_dump(exclude_none=True)
            sid=args.pop("store_id")
            require(set(args)-{"version"},"INVALID_CAPACITY",400)
            return relay.edit_slot(db, now, sid, **args)

    @app.post("/api/merchant/decision")
    def decision(body:forms.Decision):
        with tx() as (db,now):
            return relay.decide(db,now,body.store_id,body.res_id,body.accept)

    @app.post("/api/merchant/checkin")
    def checkin(body:forms.Door):
        with tx() as (db,now):
            return relay.check_in(db,now,body.store_id,body.checkin_code)

    @app.post("/api/merchant/settle")
    def payment(body:forms.Settlement):
        with tx() as (db,now):
            return ledger.settle(db,now,body.res_id,body.idempotency_key,body.order_id,body.amount_krw,body.store_id)

    @app.post("/api/merchant/release")
    def exit_table(body:forms.StoreVisit):
        with tx() as (db,now):
            return relay.release(db,now,body.store_id,body.res_id)

    @app.get("/api/ops/state")
    def state(origin:str="ORIG_01",route:str="JAMSIL"):
        require(origin in ORIGINS and route in (*ROUTES,*ALIASES,"NBUS_N62"),"INVALID_QUERY",400)
        with tx() as (db,now):
            return desk.presenter(db,now,public_url,origin,route)

    @app.get("/api/ops/evidence")
    def sources():
        return desk.evidence()

    @app.get("/api/ops/ledger")
    def account():
        with database.transaction(False) as db:
            return ledger.ledger_view(db)

    @app.post("/api/ops/faults")
    def set_faults(body:forms.Settings):
        with tx() as (db,now):
            return relay.faults(db,now,body.model_dump(exclude_none=True))

    @app.post("/api/ops/demo/reset-all")
    def reset_all(body:forms.Reset|None=None):
        with tx() as (db,now):
            return relay.reset(db,now,body.scenario if body else "standard")

    @app.post("/api/ops/demo/reset-contention")
    def race_start():
        with tx() as (db,now):
            return relay.reset(db,now,"race")

    @app.post("/api/ops/demo/run-contention")
    def race():
        require(demo_lock.acquire(blocking=False),"RACE_BUSY")
        try:
            with tx() as (db,now):
                cfg=config(db)
                require(cfg["source"]=="DEMO","DEMO_ONLY")
                count=db.execute("SELECT COUNT(*) FROM visits WHERE released IS NULL").fetchone()[0]
                require(not count,"ACTIVE_EXISTS")
                slot=db.execute("SELECT * FROM slots WHERE store_id='DEST_03'").fetchone()
                require(slot["mode"]=="OPEN" and slot["seats_available"]==VENUES["DEST_03"].table and cfg["hold_ttl_sec"]==10,
                        "PREPARE_RACE")
            barrier=threading.Barrier(2,timeout=5)
            def contender(i):
                args={"dest_store_id":"DEST_03","party_size":2,"origin_store_id":"ORIG_01",
                      "transit_dest":"GANGNAM","request_id":secrets.token_hex(8),"revision":cfg["revision"]}
                barrier.wait()
                with tx() as (db,now):
                    return relay.allocate(db,now,"race"+str(i)+secrets.token_hex(8),args,True)
            with ThreadPoolExecutor(max_workers=2) as pool:
                replies=list(pool.map(contender,[1,2],timeout=15))
            return {"status":"COMPLETE","results":replies}
        finally:
            demo_lock.release()

    @app.post("/api/ops/ledger/refund")
    def refund(body:forms.Refund):
        with tx() as (db,now):
            return ledger.refund(db,now,body.idempotency_key,body.order_id,body.amount_krw,
                                 body.sender_store,body.dest_store)

    @app.post("/api/ops/ledger/test-duplicate")
    def dupe():
        with tx() as (db,now):
            item=ledger.last_order(db)
            return ledger.settle(db,now,item["res_id"],item["idem"],item["oid"],item["amount"])

    @app.post("/api/ops/ledger/test-collusion")
    def reverse():
        with tx() as (db,now):
            r=ledger.last_order(db)
            require(now-r["at"]<=86400,"WINDOW_EXPIRED")
            return ledger.accrue(db,now,"reverse:"+r["oid"],"loop:"+r["oid"],r["amount"],r["dest"],r["sender"])

    @app.get("/api/ops/extension-check")
    def projection(store_id:str="DEST_03",expected_parties:int=6):
        require(0<expected_parties<=100,"INVALID_PARTIES",400)
        return experiment.extension(store_id,expected_parties)

    @app.get("/api/ops/ablation")
    def ablation():
        return experiment.baseline()

    @app.post("/api/ops/ablation/run")
    async def simulate(body:forms.Batch|None=None):
        require(not batch_lock.locked(),"BATCH_BUSY")
        async with batch_lock:
            return await run_in_threadpool(experiment.run_model,body.nights if body else 5)

    @app.get("/api/ops/qr/{origin_id}")
    def qr(origin_id:str):
        require(origin_id in ORIGINS,"INVALID_ORIGIN",404)
        bitmap=qrcode.make(public_url+"/r/"+origin_id,box_size=9,border=4)
        stream=io.BytesIO()
        bitmap.save(stream,format="PNG")
        return Response(stream.getvalue(),media_type="image/png")

    @app.get("/api/ops/pilot")
    def pilot():
        with database.transaction(False) as db:
            return experiment.pilot_report(db)

    @app.post("/api/ops/pilot")
    def record_pilot(body:forms.Pilot):
        with tx() as (db,now):
            experiment.write_day(db,now,body.night,body.values)
            return experiment.pilot_report(db)

    @app.get("/api/ops/pilot.csv")
    def export_pilot():
        with database.transaction(False) as db:
            return Response(experiment.pilot_csv(db),media_type="text/csv",
                            headers={"Content-Disposition":'attachment; filename="night-relay-pilot.csv"'})

    @app.get("/api/ops/events.csv")
    def export_demo():
        with database.transaction(False) as db:
            rows=[{"demo":"DEMO","time":seoul_api.at_kst(r["at"]).isoformat(),**dict(r)}
                  for r in db.execute("SELECT seq,at,kind,store,note FROM events ORDER BY seq")]
        text=experiment.as_csv({"demo":"시연 전용","time":"기록시각","kind":"이벤트","store":"가상점포","note":"사유"},rows)
        return Response(text,media_type="text/csv",headers={"Content-Disposition":'attachment; filename="demo-events.csv"'})

    @app.post("/api/ops/observe")
    async def observe(body:forms.Capture|None=None):
        require(not capture_lock.locked(),"CAPTURE_BUSY")
        async with capture_lock:
            with database.transaction(False) as db:
                latest=db.execute("SELECT at,sample FROM captures ORDER BY id DESC LIMIT 1").fetchone()
                if latest and 0 <= current()-latest["at"]<60:
                    return {"status":"CACHED","observation":json.loads(latest["sample"])}
            try:
                if body and body.channel=="api":
                    sample=await seoul_api.from_api(os.getenv("SEOUL_OPEN_API_KEY",""),current())
                else:
                    sample=await seoul_api.from_web()
            except RuleError:
                raise
            except (ValueError,TypeError,KeyError,OSError,TimeoutError,AttributeError):
                raise RuleError("CAPTURE_FAILED",503) from None
            with tx() as (db,now):
                db.execute("INSERT INTO captures(at,sample) VALUES(?,?)",(now,json.dumps(sample,ensure_ascii=False)))
                emit(db,now,"OBSERVED",note=sample["ppltn_time"]+" · "+sample["congest_lvl"])
                return {"status":"CAPTURED","observation":sample}

    def sequence():
        with database.transaction(False) as db:
            return db.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]

    @app.get("/api/events/stream")
    async def events():
        async def ticks():
            pulse=asyncio.Event()
            signals.add(pulse)
            last=-1
            try:
                while not app.state.closing:
                    pulse.clear()
                    if last!=latest:
                        last=latest
                        yield f"id: {last}\nevent: refresh\ndata: {last}\n\n"
                    if app.state.closing:
                        return
                    try:
                        await asyncio.wait_for(pulse.wait(),timeout=12)
                    except TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                signals.discard(pulse)
        return StreamingResponse(ticks(),media_type="text/event-stream",headers={"X-Accel-Buffering":"no"})

    return app


app=create_app()
