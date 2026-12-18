# rust-exception: existing 본선 FastAPI·SQLite 앱을 고치지 않고 그대로 감싸는 공개 시연 입구.
"""Public demo entrance: one private, short-lived room per visitor.

The booth app (`app.main`) belongs to one presenting computer. On a public URL many people open it at once, so
every visitor gets their own app instance with its own SQLite file. Nobody sees or disturbs another visitor.

- The browser that opened the room is its presenter (cookie `<room>.<key>`): it plays both the guest and the shop.
- A phone that scans the receipt or the shop QR joins that room (cookie `<room>`) with the ordinary phone rights.
  The receipt itself is remembered apart (`<room>.<receipt>`), so a phone keeps a demo of its own next to it.
- The two QR codes on the presenter's slide (/stage/guest, /stage/shop) open one shared room: one phone is the
  guest, the other the shop. While those phones are on, anybody else who scans them gets an ordinary demo.
- Presenter tools outside the demo (/ops, /merchant, /show, /r) are not served here at all.
- Rooms are simulated shops and simulated payments. They are deleted when idle.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
import hashlib
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile
import time
from urllib.parse import urlsplit

from starlette.datastructures import MutableHeaders
from starlette.middleware.gzip import GZipMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from starlette.staticfiles import StaticFiles

from .catalog import APP
from .engine import receipt, relay
from .main import create_app, templates

SCENES = ("normal", "late")
TREES = ("/s/", "/api/slip/", "/api/counter/", "/api/pos/")
AWAY = "/api/counter/away"                        # sent by a closing page, not by a finger
PAGES = {"/counter", "/resume-visit", "/api/events/stream"}
JOIN = re.compile(r"/j/([A-Za-z0-9_-]{16})(/s/[A-Za-z0-9_-]{22}|/counter)")
RECEIPT = re.compile(r"/(?:s|api/slip)/([A-Za-z0-9_-]{22})(?:/|$)")
FEED = "/api/events/stream"
COOKIE, GUEST, TICKET = "nr_room", "nr_guest", "nr_ticket"
TICKET_FORM = re.compile(r"[A-Za-z0-9_-]{32}")     # the booth app's own anonymous guest cookie
REUSE, IDLE, LIFE = 40 * 60, 25 * 60, 4 * 3600    # seconds: reopen the same room / no requests / hard limit
UNUSED = 3 * 60                                   # a page that never loaded its screens: crawlers, link previews
STAGE, SEATED = "nr_stage", 20                    # cookie of the two phones on stage / seconds a silent one keeps its seat
SPARE, LOW = 150, 25                              # empty rooms kept ready so a crowd does not wait for a database
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'self' https://*.aifactory.space")


class Room:
    def __init__(self, folder, base, clock):
        self.id, self.key = secrets.token_urlsafe(12), secrets.token_urlsafe(18)
        self.scene, self.born, self.seen, self.streams = "normal", clock(), clock(), 0
        self.entered = self.played = False        # its screens were loaded / somebody pressed something
        self.folder = Path(folder) / self.id
        self.folder.mkdir(parents=True)
        self.app = create_app(self.folder / "room.db", clock, link=f"{base}/j/{self.id}", gate=0)
        self.app.state.database.initialize(int(clock()))      # the slow part; opening repeats it at no cost
        self._life = self.app.router.lifespan_context(self.app)

    async def open(self):
        await self._life.__aenter__()
        return self

    def worth(self):
        """What goes last when the house is full: left rooms first, then unused ones, then sleeping screens."""
        return self.born >= 0, self.streams > 0, self.played, self.entered, self.seen

    async def close(self):
        with suppress(Exception):
            await self._life.__aexit__(None, None, None)
        for _ in range(20):          # a last expiry check may still hold the file open for a moment
            shutil.rmtree(self.folder, ignore_errors=True)
            if not self.folder.exists():
                break
            await asyncio.sleep(.05)


class Lounge:
    def __init__(self, base, folder=None, clock=time.time, limit=800):
        self.base = base.rstrip("/")
        target = urlsplit(self.base)
        if target.scheme not in ("http", "https") or not target.hostname or target.path or target.query:
            raise ValueError("PUBLIC_URL must be an origin such as https://example.run.app")
        self.host, self.scheme = target.netloc.lower(), target.scheme
        self.folder = folder or tempfile.mkdtemp(prefix="night-relay-")
        self.clock, self.limit, self.rooms = clock, limit, {}
        self.static = StaticFiles(directory=APP / "static")
        self.packed = GZipMiddleware(self.static, minimum_size=720, compresslevel=6)
        self.spare, self._building, self._tasks, self._arrival = [], asyncio.Semaphore(3), [], 0.0
        self.stage, self.seats, self._staging = "", {"guest": ("", 0.0), "shop": ("", 0.0)}, asyncio.Lock()
        self.crew = []                                # phones that have been on stage: they may always come back

    # ---- rooms -------------------------------------------------------------------------------------------------
    async def create(self, scene):
        while len(self.rooms) >= self.limit:
            await self.drop(min(self.rooms.values(), key=Room.worth))
        self._arrival = time.monotonic()
        room = await (self.spare.pop() if self.spare else await self._build()).open()
        room.scene, room.born, room.seen = scene, self.clock(), self.clock()
        self.rooms[room.id] = room
        return room

    async def _build(self):
        async with self._building:             # off the event loop: visitors already inside keep moving
            return await asyncio.to_thread(Room, self.folder, self.base, self.clock)

    async def _stock(self):
        while True:
            # Building a room takes as much work as a whole visit. Refill in quiet moments, unless the shelf is low.
            quiet = time.monotonic() - self._arrival > 15
            if len(self.spare) < (SPARE if quiet else LOW):
                with suppress(Exception):
                    self.spare.append(await self._build())
                await asyncio.sleep(.1 if self.rooms else .01)
            else:
                await asyncio.sleep(1)

    async def drop(self, room):
        self.rooms.pop(room.id, None)
        await room.close()

    async def sweep(self):
        now = self.clock()
        for room in list(self.rooms.values()):
            if now - room.born > LIFE or (not room.streams and now - room.seen > (IDLE if room.entered else UNUSED)):
                await self.drop(room)

    async def _sweep_forever(self):
        while True:
            await asyncio.sleep(60)
            with suppress(Exception):
                await self.sweep()

    def find(self, request):
        """(room, presenter?) for this browser. A wrong key is treated as no room, never as a guest.

        A scanned receipt leads to its own room with guest rights, whatever else this browser has open.
        """
        path = request.url.path
        named = RECEIPT.match(path)
        token = named[1] if named else request.query_params.get("slip") if path == FEED else None
        place, _, scanned = request.cookies.get(GUEST, "").partition(".")
        if token and token == scanned and place in self.rooms:
            return self.rooms[place], False
        name, _, key = request.cookies.get(COOKIE, "").partition(".")
        room = self.rooms.get(name)
        if room is None or (key and not secrets.compare_digest(key.encode(), room.key.encode())):
            return None, False
        return room, bool(key)

    # ---- requests ----------------------------------------------------------------------------------------------
    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self._lifespan(receive, send)
        if scope["type"] != "http":
            return None
        request, path = Request(scope, receive), scope["path"]
        if path == "/health":
            return await JSONResponse({"service": "night-relay", "ready": True}, headers=HEADERS)(scope, receive, send)
        if request.headers.get("host", "").lower() != self.host:
            safe = scope["method"] in ("GET", "HEAD")
            answer = RedirectResponse(self.base + "/", 307) if safe else JSONResponse({"status": "WRONG_HOST"}, 421)
            return await answer(scope, receive, send)
        if path.startswith("/static/"):
            return await self._static(scope, receive, send)
        answer = await self._front(request, path)
        if answer is not None:
            return await GZipMiddleware(answer, minimum_size=720)(scope, receive, send)
        await self._enter(request, path, scope, receive, send)

    async def _front(self, request, path):
        """Pages of the entrance itself, or None when the request belongs to a room."""
        if path == "/robots.txt":
            return PlainTextResponse("User-agent: *\nDisallow: /j/\nDisallow: /s/\nDisallow: /stage/\n", headers=HEADERS)
        if path == "/favicon.ico":
            return RedirectResponse("/static/mark.svg", 308)
        if path == "/":
            if request.headers.get("sec-fetch-dest") in ("iframe", "frame", "embed", "object"):
                # Another site's frame gets no cookies, so the demo cannot run there and must not use up rooms.
                page = templates.get_template("framed.html").render(home=self.base)
                return HTMLResponse(page, headers={**HEADERS, "Content-Security-Policy": CSP})
            return await self._tour(request)
        if path in ("/stage/guest", "/stage/shop"):
            return await self._stage(request, path[7:])
        joined = JOIN.fullmatch(path)
        if joined:
            room, (own, presenter) = self.rooms.get(joined[1]), self.find(request)
            if room is None:
                return RedirectResponse("/", 303, headers=HEADERS)
            answer = RedirectResponse(joined[2], 303, headers=HEADERS)
            if presenter and own is room:             # scanned on the presenting computer itself
                return answer
            guest = joined[2].startswith("/s/")
            if guest:
                self._remember(answer, f"{room.id}.{joined[2][3:]}", GUEST)
            if not (guest and presenter):             # a demo of its own stays open beside the scanned receipt
                self._remember(answer, room.id)
            return answer
        return None

    async def _stage(self, request, seat):
        """One phone is the guest, another the shop, in the same room. Scanning the guest QR starts a new receipt."""
        if request.method != "GET":
            return HTMLResponse("", 200 if request.method == "HEAD" else 405, headers=HEADERS)
        device = request.cookies.get(STAGE, "")
        holder, seen = self.seats[seat]
        if holder and self.clock() - seen < SEATED and device not in self.crew:
            return RedirectResponse("/", 303, headers=HEADERS)          # the audience never lands on the stage
        if not TICKET_FORM.fullmatch(device):
            device = secrets.token_urlsafe(24)
        async with self._staging:
            room = self.rooms.get(self.stage) or await self._set_stage()
            token = ""
            if seat == "guest":
                try:
                    token = await asyncio.to_thread(self._next_receipt, room)
                except Exception:                     # a damaged room must not stop the presentation
                    room.born = -LIFE
                    room = await self._set_stage()
                    token = await asyncio.to_thread(self._next_receipt, room)
            room.born = room.seen = self.clock()      # the hard limit counts from the latest scan
            for name, (owner, _) in self.seats.items():
                if owner == device:                   # this phone changed sides
                    self.seats[name] = ("", 0.0)
            self.crew = [device, *(name for name in self.crew if name != device)][:200]
            self.seats[seat] = (device, 0.0)          # held once its screen asks for something, not by a link preview
        answer = RedirectResponse("/s/" + token if token else "/counter", 303, headers=HEADERS)
        self._remember(answer, device, STAGE, 43200)
        if token:
            self._remember(answer, f"{room.id}.{token}", GUEST)
            if not self.find(request)[1]:             # its own demo, or the shop side it had, stays open
                self._remember(answer, room.id)
        else:
            self._remember(answer, f"{room.id}.{room.key}")
        return answer

    async def _set_stage(self):
        room = await self.create("normal")
        self.stage = room.id
        return room

    def _next_receipt(self, room):
        """End whatever the last run left open, then hand out a fresh receipt. The shop phone stays connected."""
        with room.app.state.database.transaction() as db:
            now = int(self.clock())
            relay.expire(db, now)
            receipt.after_expiration(db, now)
            relay.stop_pending(db, now, "새 영수증", include_held=True)
            for visit in db.execute("SELECT * FROM visits WHERE released IS NULL").fetchall():
                relay.release(db, now, visit["dest"], visit["res_id"])
            db.execute("UPDATE receipts SET due=NULL WHERE due IS NOT NULL")
            return receipt.booth_round(db, now, "stage-" + secrets.token_hex(12), 2, "normal")["token"]

    async def _tour(self, request):
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"status": "METHOD"}, 405, headers=HEADERS)
        if request.method == "HEAD":
            return HTMLResponse("", headers=HEADERS)
        scene = request.query_params.get("scene", "normal")
        room, presenter = self.find(request)
        if "new" in request.query_params or not presenter or self.clock() - room.born > REUSE:
            if presenter:
                room.born = -LIFE                     # swept within a minute: the page being left may still ask
            room = await self.create(scene if scene in SCENES else "normal")
            if request.query_params:                  # a reload of the clean address keeps the running demo
                answer = RedirectResponse("/", 303, headers=HEADERS)
                self._remember(answer, f"{room.id}.{room.key}")
                return answer
        room.seen = self.clock()
        # The guest frame, the shop frame and this page start together. Give them one identity before any of them asks,
        # or each first answer would hand out its own cookie and the last one would win.
        ticket = request.cookies.get(TICKET, "")
        known = bool(TICKET_FORM.fullmatch(ticket))
        ticket = ticket if known else secrets.token_urlsafe(24)
        owner = hashlib.sha256(ticket.encode("ascii")).hexdigest()
        try:
            slip = await asyncio.to_thread(self._prepare, room, owner)
        except Exception:                             # a damaged room must not lock its visitor out
            room.born = -LIFE
            room = await self.create(room.scene)
            slip = await asyncio.to_thread(self._prepare, room, owner)
        page = templates.get_template("tour.html").render(scene=room.scene, home=self.base, slip=slip)
        answer = HTMLResponse(page, headers={**HEADERS, "Content-Security-Policy": CSP})
        self._remember(answer, f"{room.id}.{room.key}")
        if not known:
            self._remember(answer, ticket, TICKET, 43200)
        return answer

    def _prepare(self, room, owner):
        """The receipt this visitor sees first, so the guest screen needs no extra round trips.

        The shop frame of the same page may open a moment later on a phone. Its desk counts as present from now on
        for one heartbeat period; if the frame never comes, the shops go quiet exactly as they do at the booth.
        It has a name of its own: the page being left signs off its shop frame late, with the new room's cookie.
        """
        with room.app.state.database.transaction() as db:
            now = int(self.clock())
            relay.expire(db, now)
            receipt.after_expiration(db, now)
            receipt.pulse(db, now, "tour/" + owner, receipt.ALL)
            return (receipt.resume(db, now, owner=owner)
                    or receipt.booth_round(db, now, "tour-" + secrets.token_hex(12), 2, room.scene))

    def _remember(self, answer, value, name=COOKIE, age=LIFE):
        answer.set_cookie(name, value, max_age=age, httponly=True, samesite="lax", secure=self.scheme == "https")

    async def _static(self, scope, receive, send):
        async def respond(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"], headers["X-Content-Type-Options"] = "public, max-age=300", "nosniff"
            await send(message)
        inner = dict(scope, path=scope["path"][len("/static"):], root_path="")
        try:
            text = scope["path"].endswith((".js", ".css", ".svg", ".json"))
            await (self.packed if text else self.static)(inner, receive, respond)
        except Exception as exc:                       # StaticFiles raises HTTPException when nothing matches
            code = getattr(exc, "status_code", 500)
            await JSONResponse({"status": "NOT_FOUND"}, code, headers=HEADERS)(scope, receive, send)

    async def _enter(self, request, path, scope, receive, send):
        if path not in PAGES and not path.startswith(TREES):
            return await JSONResponse({"status": "NOT_FOUND"}, 404, headers=HEADERS)(scope, receive, send)
        room, presenter = self.find(request)
        if room is None:
            answer = (JSONResponse({"status": "ROOM_GONE"}, 409, headers=HEADERS) if path.startswith("/api/")
                      else RedirectResponse("/", 303, headers=HEADERS))
            return await answer(scope, receive, send)
        origin = request.headers.get("origin")
        if scope["method"] not in ("GET", "HEAD") and origin and origin.rstrip("/").lower() != self.base.lower():
            return await JSONResponse({"status": "INVALID_ORIGIN"}, 403, headers=HEADERS)(scope, receive, send)
        # The booth app decides presenter rights from the connection: it must be this computer on both ends.
        drop = {b"origin", b"host"} if presenter else set()
        headers = [(k, v) for k, v in scope["headers"] if k not in drop and not k.startswith(b"x-forwarded")]
        if presenter:
            headers.append((b"host", b"127.0.0.1"))
        inner = dict(scope, scheme=self.scheme, headers=headers, client=("127.0.0.1" if presenter else "phone", 0))
        inner.pop("state", None)
        room.seen, room.entered = self.clock(), True
        if room.id == self.stage:
            seat = "guest" if RECEIPT.match(path) or request.query_params.get("slip") else "shop"
            holder = self.seats[seat][0]
            if holder and holder == request.cookies.get(STAGE):
                self.seats[seat] = (holder, room.seen)
        room.played |= scope["method"] == "POST" and path != AWAY
        stream = path == FEED
        room.streams += stream
        try:
            await room.app(inner, receive, send)
        finally:
            room.streams -= stream
            room.seen = self.clock()

    async def _lifespan(self, receive, send):
        await receive()
        self._tasks = [asyncio.create_task(self._sweep_forever()), asyncio.create_task(self._stock())]
        await send({"type": "lifespan.startup.complete"})
        await receive()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        for room in [*self.rooms.values(), *self.spare]:
            await self.drop(room)
        shutil.rmtree(self.folder, ignore_errors=True)
        await send({"type": "lifespan.shutdown.complete"})


def build():
    """uvicorn --factory app.lounge:build. Live transit keys come from the host settings and never reach a page."""
    keys = [f"{name}={os.environ[name]}" for name in ("SEOUL_SUBWAY_KEY", "TMAP_APP_KEY") if os.environ.get(name)]
    if keys:
        handle, path = tempfile.mkstemp(prefix="transit-")      # readable by this process only
        with os.fdopen(handle, "w", encoding="utf-8") as out:
            out.write("\n".join(keys))
        os.environ["NIGHT_RELAY_TRANSIT_ENV"] = path
    return Lounge(os.environ["PUBLIC_URL"])
