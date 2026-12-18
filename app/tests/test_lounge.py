# rust-exception: existing 본선 FastAPI 앱의 공개 입구를 같은 시험 환경에서 확인한다.
"""The public URL: private rooms, the whole relay without any login, and nothing else exposed."""
import asyncio
from urllib.parse import urlsplit

import httpx
import pytest

from app.lounge import IDLE, LIFE, REUSE, Lounge

BASE = "https://night.example"


def play(story, tmp_path, clock, **options):
    async def run():
        lounge = Lounge(BASE, tmp_path, clock, **options)
        clients = []

        def visitor():
            clients.append(httpx.AsyncClient(transport=httpx.ASGITransport(lounge), base_url=BASE))
            return clients[-1]
        try:
            await story(lounge, visitor)
        finally:
            for c in clients:
                await c.aclose()
            for room in list(lounge.rooms.values()):
                await lounge.drop(room)
        assert not any(tmp_path.iterdir())           # no demo data stays behind
    return asyncio.run(run())


async def good(awaitable, code=200):
    answer = await awaitable
    assert answer.status_code == code, (answer.status_code, answer.text[:300])
    return answer


async def enter(c, scene="normal"):
    page = await good(c.get("/" if scene == "normal" else "/?new=1&scene=" + scene, follow_redirects=True))
    assert 'data-scene="%s"' % scene in page.text
    await good(c.get("/api/counter/state"))
    r = await good(c.post("/api/pos/round", json={"event_id": "tour-0001", "party": 2, "scenario": scene}))
    return r.json()


async def ask(c, token):
    quote = (await good(c.get("/api/slip/" + token))).json()
    row = next(i for i in quote["items"] if i["kind"] == "cafe" and i["chain"])
    body = dict(sid=row["sid"], party=2, version=row["version"], revision=quote["revision"], route="NONE",
                adult=False, pace="fast", chain=row["chain"])
    await good(c.post(f"/api/slip/{token}/ask", json=body))
    return row


async def decide(c, action, **more):
    desk = (await good(c.get("/api/counter/state"))).json()
    visit = desk["current"][0]
    return await good(c.post("/api/counter/act", json=dict(sid=visit["sid"], res=visit["res"], action=action, **more)))


async def settle_switch(c, token):
    for _ in range(40):
        now = (await good(c.get("/api/slip/" + token))).json()
        if now["status"] != "SWITCHING":
            return now
        await asyncio.sleep(.1)
    raise AssertionError("the relay never reached the next shop")


async def whole_round(c, token):
    first = await ask(c, token)
    await decide(c, "no")
    second = await settle_switch(c, token)
    assert second["status"] == "REQUESTED" and second["leg"] == 2 and second["sid"] == first["chain"][0]["sid"]
    await decide(c, "yes")
    held = (await good(c.get("/api/slip/" + token))).json()
    assert held["status"] == "HELD" and len(held["code"]) == 6
    await decide(c, "check", code=held["code"])
    await decide(c, "pay", amount=18000)
    assert (await good(c.get("/api/slip/" + token))).json()["status"] == "SETTLED"


def test_two_visitors_finish_the_relay_side_by_side(tmp_path, clock):
    async def story(lounge, visitor):
        a, b = visitor(), visitor()
        one, two = await asyncio.gather(enter(a), enter(b))
        assert one["token"] != two["token"] and len(lounge.rooms) == 2
        await asyncio.gather(whole_round(a, one["token"]), whole_round(b, two["token"]))
        await good(a.get("/api/slip/" + two["token"]), 404)      # another visitor's receipt does not exist here
    play(story, tmp_path, clock)


def test_the_demo_still_works_hours_after_the_freeze(tmp_path, clock):
    async def story(lounge, visitor):
        early = visitor()
        await enter(early)
        clock.advance(3 * 3600)
        await lounge.sweep()
        assert not lounge.rooms
        assert (await good(early.get("/api/pos/health"), 409)).json()["status"] == "ROOM_GONE"
        for c in (early, visitor()):                              # the same browser again, and a new one
            await whole_round(c, (await enter(c))["token"])
    play(story, tmp_path, clock)


def test_reload_keeps_the_room_until_it_is_old(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        await enter(c)
        first = set(lounge.rooms)
        await good(c.get("/"))
        assert set(lounge.rooms) == first
        clock.advance(REUSE + 1)
        await good(c.get("/"))
        assert len(lounge.rooms) == 1 and set(lounge.rooms) != first
        await good(c.get("/?new=1"), 303)
        assert len(lounge.rooms) == 1
    play(story, tmp_path, clock)


def test_a_room_prepared_hours_earlier_is_as_good_as_new(tmp_path, clock):
    async def story(lounge, visitor):
        lounge.spare.append(await lounge._build())
        ready = lounge.spare[0].id
        clock.advance(9 * 3600)
        c = visitor()
        ticket = await enter(c)
        assert list(lounge.rooms) == [ready] and not lounge.spare
        await whole_round(c, ticket["token"])
        await lounge.sweep()
        assert list(lounge.rooms) == [ready]                      # its age counts from the visitor, not the stock
    play(story, tmp_path, clock)


def test_last_train_scene_opens_on_saturday(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        await enter(c, "late")
        health = (await good(c.get("/api/pos/health"))).json()
        assert (health["clock"], health["day"]) == ("22:25", "SAT")
    play(story, tmp_path, clock)


@pytest.mark.parametrize("path", ["/ops", "/show", "/merchant/DEST_03", "/r/ORIG_01", "/api/ops/state",
                                  "/api/ops/evidence", "/api/relay/self", "/docs", "/openapi.json", "/static/../main.py"])
def test_other_pages_are_not_served(tmp_path, clock, path):
    async def story(lounge, visitor):
        c = visitor()
        await good(c.get("/"))
        await good(c.get(path), 404)
    play(story, tmp_path, clock)


def test_a_phone_joins_as_a_guest_only(tmp_path, clock):
    async def story(lounge, visitor):
        desk, phone, stranger = visitor(), visitor(), visitor()
        ticket = await enter(desk)
        link = urlsplit(ticket["link"])
        assert f"{link.scheme}://{link.netloc}" == BASE and link.path.startswith("/j/")
        await good(stranger.get("/s/" + ticket["token"]), 303)    # the bare receipt address leads to the entrance
        page = await good(phone.get(link.path, follow_redirects=True))
        assert page.url.path == "/s/" + ticket["token"]
        for path in ("/api/pos/health", "/api/pos/report", "/api/pos/print/" + ticket["token"]):
            await good(phone.get(path), 403)
        await good(phone.get("/api/counter/state"), 403)
        await ask(phone, ticket["token"])
        await decide(desk, "yes")
        seen = (await good(phone.get("/api/slip/" + ticket["token"]))).json()
        assert seen["status"] == "HELD" and seen["code"]
        watching = (await good(desk.get(f"/api/slip/{ticket['token']}?stage=true"))).json()
        assert watching["mirror"] and "code" not in watching
        await good(desk.get(link.path), 303)                      # scanning on the same computer keeps its rights
        await good(desk.get("/api/pos/health"))
    play(story, tmp_path, clock)


def test_forged_rooms_hosts_and_origins_are_refused(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        await enter(c)
        sale = {"event_id": "tour-0002", "party": 2, "scenario": "normal"}
        bad = await c.post("/api/pos/round", json=sale, headers={"origin": "https://evil.example"})
        assert bad.status_code == 403
        await good(c.post("/api/pos/round", json=sale, headers={"origin": BASE}))
        await good(c.get("/api/pos/health", headers={"host": "127.0.0.1"}), 307)
        assert (await c.post("/api/pos/round", json=sale, headers={"host": "localhost"})).status_code == 421
        room = next(iter(lounge.rooms))
        thief = visitor()
        for value in (room + ".wrong", room + ".한글", "nothing.else", ""):
            headers = {"cookie": b"nr_room=" + value.encode()}
            assert (await thief.get("/api/pos/health", headers=headers)).status_code == 409
        guest = await thief.get("/api/pos/health", headers={"cookie": "nr_room=" + room,
                                                            "x-forwarded-for": "127.0.0.1"})
        assert guest.status_code == 403
    play(story, tmp_path, clock)


def test_rooms_stay_bounded_and_open_screens_survive(tmp_path, clock):
    async def story(lounge, visitor):
        watching = visitor()
        await enter(watching)
        kept = next(iter(lounge.rooms.values()))
        kept.streams = 1
        for _ in range(6):
            clock.advance(1)
            await good(visitor().get("/"))
        assert len(lounge.rooms) == 3 and kept.id in lounge.rooms
        clock.advance(IDLE + 1)
        await lounge.sweep()
        assert list(lounge.rooms) == [kept.id]
        clock.advance(LIFE)
        await lounge.sweep()
        assert not lounge.rooms
    play(story, tmp_path, clock, limit=3)


@pytest.mark.parametrize("bad", ["", "night.example", "https://night.example/path", "ftp://night.example"])
def test_the_public_address_must_be_an_origin(tmp_path, bad):
    with pytest.raises(ValueError):
        Lounge(bad, tmp_path)


def test_page_files_are_compressed_and_bounded(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        script = await good(c.get("/static/tour.js", headers={"accept-encoding": "gzip"}))
        assert script.headers["content-encoding"] == "gzip" and "max-age" in script.headers["cache-control"]
        assert "content-encoding" not in (await good(c.get("/static/night.woff2"))).headers
        await good(c.get("/static/nothing.js"), 404)
    play(story, tmp_path, clock)
