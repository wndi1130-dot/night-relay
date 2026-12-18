# rust-exception: existing 본선 FastAPI·SQLite 앱을 고치지 않고 그대로 감싸는 공개 시연 입구.
"""Public demo entrance: one private, short-lived room per visitor.

The booth app (`app.main`) belongs to one presenting computer. On a public URL many people open it at once, so
every visitor gets their own app instance with its own SQLite file. Nobody sees or disturbs another visitor.

- The browser that opened the room is its presenter (cookie `<room>.<key>`): it plays both the guest and the shop.
- A phone that scans the receipt or the shop QR joins that room (cookie `<room>`) with the ordinary phone rights.
- Presenter tools outside the demo (/ops, /merchant, /show, /r) are not served here at all.
- Rooms are simulated shops and simulated payments. They are deleted when idle.
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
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
from .main import create_app, templates

SCENES = ("normal", "late")
TREES = ("/s/", "/api/slip/", "/api/counter/", "/api/pos/")
PAGES = {"/counter", "/resume-visit", "/api/events/stream"}
JOIN = re.compile(r"/j/([A-Za-z0-9_-]{16})(/s/[A-Za-z0-9_-]{22}|/counter)")
COOKIE = "nr_room"
REUSE, IDLE, LIFE = 40 * 60, 25 * 60, 4 * 3600    # seconds: reopen the same room / no requests / hard limit
SPARE = 150                                       # empty rooms kept ready so a crowd does not wait for a database
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; "
       "base-uri 'none'; form-action 'self'; frame-ancestors 'self' https://*.aifactory.space")


class Room:
    def __init__(self, folder, base, clock):
        self.id, self.key = secrets.token_urlsafe(12), secrets.token_urlsafe(18)
        self.scene, self.born, self.seen, self.streams = "normal", clock(), clock(), 0
        self.folder = Path(folder) / self.id
        self.folder.mkdir(parents=True)
        self.app = create_app(self.folder / "room.db", clock, link=f"{base}/j/{self.id}", gate=0)
        self.app.state.database.initialize(int(clock()))      # the slow part; opening repeats it at no cost
        self._life = self.app.router.lifespan_context(self.app)

    async def open(self):
        await self._life.__aenter__()
        return self

    async def close(self):
        with suppress(Exception):
            await self._life.__aexit__(None, None, None)
        for _ in range(20):          # a last expiry check may still hold the file open for a moment
            shutil.rmtree(self.folder, ignore_errors=True)
            if not self.folder.exists():
                break
            await asyncio.sleep(.05)


class Lounge:
    def __init__(self, base, folder=None, clock=time.time, limit=400):
        self.base = base.rstrip("/")
        target = urlsplit(self.base)
        if target.scheme not in ("http", "https") or not target.hostname or target.path or target.query:
            raise ValueError("PUBLIC_URL must be an origin such as https://example.run.app")
        self.host, self.scheme = target.netloc.lower(), target.scheme
        self.folder = folder or tempfile.mkdtemp(prefix="night-relay-")
        self.clock, self.limit, self.rooms = clock, limit, {}
        self.static = StaticFiles(directory=APP / "static")
        self.packed = GZipMiddleware(self.static, minimum_size=720, compresslevel=6)
        self.spare, self._building, self._tasks = [], asyncio.Semaphore(3), []

    # ---- rooms -------------------------------------------------------------------------------------------------
    async def create(self, scene):
        while len(self.rooms) >= self.limit:   # the longest-idle room goes first; open screens go last
            await self.drop(min(self.rooms.values(), key=lambda r: (r.streams > 0, r.seen)))
        room = await (self.spare.pop() if self.spare else await self._build()).open()
        room.scene, room.born, room.seen = scene, self.clock(), self.clock()
        self.rooms[room.id] = room
        return room

    async def _build(self):
        async with self._building:             # off the event loop: visitors already inside keep moving
            return await asyncio.to_thread(Room, self.folder, self.base, self.clock)

    async def _stock(self):
        while True:
            with suppress(Exception):
                while len(self.spare) < SPARE:
                    self.spare.append(await self._build())
                    await asyncio.sleep(.3 if self.rooms else .02)      # visitors come before the stock
            await asyncio.sleep(.5)

    async def drop(self, room):
        self.rooms.pop(room.id, None)
        await room.close()

    async def sweep(self):
        now = self.clock()
        for room in list(self.rooms.values()):
            if now - room.born > LIFE or (not room.streams and now - room.seen > IDLE):
                await self.drop(room)

    async def _sweep_forever(self):
        while True:
            await asyncio.sleep(60)
            with suppress(Exception):
                await self.sweep()

    def find(self, request):
        """(room, presenter?) for this browser. A wrong key is treated as no room, never as a guest."""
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
            return await answer(scope, receive, send)
        await self._enter(request, path, scope, receive, send)

    async def _front(self, request, path):
        """Pages of the entrance itself, or None when the request belongs to a room."""
        if path == "/robots.txt":
            return PlainTextResponse("User-agent: *\nDisallow: /j/\nDisallow: /s/\n", headers=HEADERS)
        if path == "/favicon.ico":
            return RedirectResponse("/static/mark.svg", 308)
        if path == "/":
            return await self._tour(request)
        joined = JOIN.fullmatch(path)
        if joined:
            room, own = self.rooms.get(joined[1]), self.find(request)
            if room is None:
                return RedirectResponse("/", 303, headers=HEADERS)
            answer = RedirectResponse(joined[2], 303, headers=HEADERS)
            if own[0] is not room:                    # the presenter's own browser keeps its rights
                self._remember(answer, room.id)
            return answer
        return None

    async def _tour(self, request):
        if request.method not in ("GET", "HEAD"):
            return JSONResponse({"status": "METHOD"}, 405, headers=HEADERS)
        if request.method == "HEAD":
            return HTMLResponse("", headers=HEADERS)
        scene = request.query_params.get("scene", "normal")
        room, presenter = self.find(request)
        if "new" in request.query_params or not presenter or self.clock() - room.born > REUSE:
            if presenter:
                await self.drop(room)
            room = await self.create(scene if scene in SCENES else "normal")
            if request.query_params:                  # a reload of the clean address keeps the running demo
                answer = RedirectResponse("/", 303, headers=HEADERS)
                self._remember(answer, f"{room.id}.{room.key}")
                return answer
        room.seen = self.clock()
        page = templates.get_template("tour.html").render(scene=room.scene, home=self.base)
        answer = HTMLResponse(page, headers={**HEADERS, "Content-Security-Policy": CSP})
        self._remember(answer, f"{room.id}.{room.key}")
        return answer

    def _remember(self, answer, value):
        answer.set_cookie(COOKIE, value, max_age=LIFE, httponly=True, samesite="lax", secure=self.scheme == "https")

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
        room.seen = self.clock()
        stream = path == "/api/events/stream"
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
