# rust-exception: existing 본선 FastAPI 앱의 공개 입구를 같은 시험 환경에서 확인한다.
"""The public URL: private rooms, the whole relay without any login, and nothing else exposed."""
import asyncio
import re

import httpx
import pytest

from app.engine import receipt
from app.lounge import IDLE, LIFE, REUSE, SEATED, UNUSED, Lounge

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
    token = re.search(r'data-token="([A-Za-z0-9_-]{22})"', page.text)[1]
    assert f'src="/s/{token}?stage=true"' in page.text            # the guest frame starts with the page itself
    return {"token": token, "link": f"/j/{c.cookies['nr_room'].split('.')[0]}/s/{token}"}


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


def test_a_quick_guest_finds_shops_before_the_shop_screen_has_opened(tmp_path, clock):
    """On a slow phone the shop frame opens last. The first tap must not meet an empty list."""
    async def story(lounge, visitor):
        c = visitor()
        token = (await enter(c))["token"]
        page = await good(c.get(f"/s/{token}?stage=true"))
        assert page.text.count('"chain"') >= 3                      # the first paint already knows its shops
        clock.advance(12)
        row = await ask(c, token)                                  # nothing under /counter has been requested yet
        assert len(row["chain"]) == 2
        desk = (await good(c.get("/api/counter/state"))).json()
        assert [v["status"] for v in desk["current"]] == ["REQUESTED"]
        await decide(c, "yes")
        assert (await good(c.get("/api/slip/" + token))).json()["status"] == "HELD"
    play(story, tmp_path, clock)


def test_shops_go_quiet_when_the_shop_screen_never_opens(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        token = (await enter(c))["token"]
        clock.advance(15)
        items = (await good(c.get("/api/slip/" + token))).json()["items"]
        assert not items
        await good(c.get("/api/counter/state"))
        assert any(i["chain"] for i in (await good(c.get("/api/slip/" + token))).json()["items"])
    play(story, tmp_path, clock)


def test_the_page_being_left_cannot_switch_off_the_new_shops(tmp_path, clock):
    """Its shop frame signs off after the new room's cookie has arrived, so the sign-off reaches the new room."""
    async def story(lounge, visitor):
        c = visitor()
        await enter(c)
        await good(c.get("/api/counter/state"))
        for again in ("/?new=1", "/?new=1&scene=late", "/"):
            page = await good(c.get(again, follow_redirects=True))
            token = re.search(r'data-token="([A-Za-z0-9_-]{22})"', page.text)[1]
            room = lounge.rooms[c.cookies["nr_room"].split(".")[0]]
            await good(c.post("/api/counter/away"))
            assert room.played == (again == "/")                        # closing a page is not using the demo
            assert (await ask(c, token))["chain"]
            assert room.played
            await good(c.post(f"/api/slip/{token}/cancel", json={}))
        token = (await enter(c, "late"))["token"]
        await good(c.post("/api/counter/away"))
        assert (await good(c.get("/api/slip/" + token))).json()["items"]
        clock.advance(15)                                              # no shop screen came: quiet after one heartbeat
        assert not (await good(c.get("/api/slip/" + token))).json()["items"]
    play(story, tmp_path, clock)


def test_one_identity_for_every_frame_and_one_receipt_per_reload(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        token = (await enter(c))["token"]
        who = c.cookies["nr_ticket"]
        frames = await asyncio.gather(c.get(f"/s/{token}?stage=true"), c.get("/counter"), c.get("/api/pos/health"))
        assert all(f.status_code == 200 and "nr_ticket" not in f.headers.get("set-cookie", "") for f in frames)
        assert (await enter(c))["token"] == token
        await ask(c, token)
        assert (await enter(c))["token"] == token and c.cookies["nr_ticket"] == who    # a reload keeps the live visit
        await decide(c, "yes")
        assert (await good(c.get("/api/slip/" + token))).json()["code"]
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
        second = set(lounge.rooms) - first
        assert len(second) == 1
        old = {"cookie": "nr_room=" + c.cookies["nr_room"]}
        await good(c.get("/?new=1&scene=late"), 303)
        # The page being left still gets answers, so it cannot pull the visitor back to the weekday demo.
        await good(visitor().get("/api/pos/health", headers=old))
        await lounge.sweep()
        assert len(lounge.rooms) == 1 and not set(lounge.rooms) & (first | second)
        assert 'data-scene="late"' in (await good(c.get("/"))).text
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


def test_the_stock_waits_while_visitors_arrive(tmp_path, clock, monkeypatch):
    monkeypatch.setattr("app.lounge.SPARE", 6)
    monkeypatch.setattr("app.lounge.LOW", 2)

    async def story(lounge, visitor):
        filling = asyncio.create_task(lounge._stock())

        async def until(count):
            async with asyncio.timeout(30):
                while len(lounge.spare) != count:
                    await asyncio.sleep(.05)
        lounge._arrival = -100.0                                  # nobody came lately
        await until(6)
        for _ in range(5):
            await good(visitor().get("/"))
        await until(2)                                            # only the low mark during a rush
        await asyncio.sleep(1.5)
        assert len(lounge.spare) == 2
        lounge._arrival = -100.0
        await until(6)
        filling.cancel()
        await asyncio.gather(filling, return_exceptions=True)
        for room in lounge.spare:
            await room.close()
    play(story, tmp_path, clock)


def test_a_damaged_room_is_replaced_for_its_visitor(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        await enter(c, "late")
        broken = next(iter(lounge.rooms.values()))
        with broken.app.state.database.transaction() as db:
            db.execute("DROP TABLE desk_presence")
        page = await good(c.get("/"))
        assert 'data-scene="late"' in page.text and not c.cookies["nr_room"].startswith(broken.id)
        await whole_round(c, (await enter(c, "late"))["token"])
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
        sale = {"event_id": "tour-0003", "party": 2, "scenario": "normal"}
        issued = (await good(desk.post("/api/pos/round", json=sale))).json()      # the printed QR carries the room
        assert issued["link"] == BASE + ticket["link"].replace(ticket["token"], issued["token"])
        ticket = {"token": issued["token"], "link": issued["link"].removeprefix(BASE)}
        await good(stranger.get("/s/" + ticket["token"]), 303)    # the bare receipt address leads to the entrance
        page = await good(phone.get(ticket["link"], follow_redirects=True))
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
        await good(desk.get(ticket["link"]), 303)                      # scanning on the same computer keeps its rights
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


def test_a_started_demo_outlives_pages_nobody_used(tmp_path, clock):
    """Crawlers and link previews open rooms too. They must not push out a juror whose phone went to sleep."""
    async def story(lounge, visitor):
        judge, reader = visitor(), visitor()
        token = (await enter(judge))["token"]
        mine = next(iter(lounge.rooms))
        await ask(judge, token)
        clock.advance(5)
        await enter(reader)
        await good(reader.get("/counter"))
        theirs = next(r for r in lounge.rooms if r != mine)
        for _ in range(8):
            clock.advance(2)
            await good(visitor().get("/"))
        assert len(lounge.rooms) == 4 and {mine, theirs} <= set(lounge.rooms)
        assert (await good(judge.get("/api/slip/" + token))).json()["status"] != "READY"
        await good(judge.get("/?new=1"), 303)                     # a demo its visitor has left goes before all others
        clock.advance(1)
        await good(visitor().get("/"))
        assert mine not in lounge.rooms and theirs in lounge.rooms
    play(story, tmp_path, clock, limit=4)


def test_pages_nobody_used_leave_early(tmp_path, clock):
    async def story(lounge, visitor):
        judge, reader = visitor(), visitor()
        await ask(judge, (await enter(judge))["token"])
        await enter(reader)
        await good(reader.get("/counter"))
        used = set(lounge.rooms)
        for _ in range(5):
            await good(visitor().get("/"))
        clock.advance(UNUSED + 1)
        await lounge.sweep()
        assert set(lounge.rooms) == used
    play(story, tmp_path, clock)


def test_a_started_demo_outlives_screens_that_were_only_opened(tmp_path, clock):
    async def story(lounge, visitor):
        judge = visitor()
        token = (await enter(judge))["token"]
        mine = next(iter(lounge.rooms))
        await ask(judge, token)
        for _ in range(6):
            clock.advance(2)
            other = visitor()
            opened = (await enter(other))["token"]
            for page in (f"/s/{opened}?stage=true", "/counter", "/api/pos/health"):
                await good(other.get(page))
            await good(other.post("/api/counter/away"))              # the tab was closed again
        assert len(lounge.rooms) == 3 and mine in lounge.rooms
        assert (await good(judge.get("/api/slip/" + token))).json()["status"] == "REQUESTED"
    play(story, tmp_path, clock, limit=3)


@pytest.mark.parametrize("shop_first", [False, True])
@pytest.mark.parametrize("away, guest, desk", [(10, "REQUESTED", ["REQUESTED"]), (22, "EXHAUSTED", []), (60, "EXHAUSTED", []),
                                               (IDLE - 60, "EXHAUSTED", [])])
def test_a_returning_visitor_finds_every_deadline_settled(tmp_path, clock, away, guest, desk, shop_first):
    """Both screens were dark, so the room slept. The very first answer must be up to date, whichever screen asks.

    A dark shop screen is skipped by rule, so after the 20 seconds the round is over and the guest gets a next step.
    """
    async def story(lounge, visitor):
        c = visitor()
        token = (await enter(c))["token"]
        await ask(c, token)
        await good(c.get("/api/counter/state"))
        clock.advance(away)
        await lounge.sweep()
        for look in ("shop", "guest") if shop_first else ("guest", "shop"):
            if look == "guest":
                assert (await good(c.get("/api/slip/" + token))).json()["status"] == guest
            else:
                assert [v["status"] for v in (await good(c.get("/api/counter/state"))).json()["current"]] == desk
        if guest == "EXHAUSTED":
            await good(c.get("/?new=1"), 303)
            await whole_round(c, (await enter(c))["token"])
    play(story, tmp_path, clock)


def test_scanning_another_demo_keeps_both(tmp_path, clock):
    """One phone: its own demo is open, then it scans the receipt on the presenter's screen."""
    async def story(lounge, visitor):
        stage, phone = visitor(), visitor()
        shown, own = await enter(stage), await enter(phone)
        page = await good(phone.get(shown["link"], follow_redirects=True))
        assert page.url.path == "/s/" + shown["token"]
        await good(phone.get("/api/pos/health"))                       # its own shop still answers
        await good(stage.get("/api/counter/state"))
        await ask(phone, shown["token"])
        await decide(stage, "yes")
        assert (await good(phone.get("/api/slip/" + shown["token"]))).json()["code"]
        await whole_round(phone, own["token"])
        assert (await good(phone.get("/api/slip/" + shown["token"]))).json()["status"] == "HELD"
        await good(phone.get("/api/pos/print/" + shown["token"]), 404)   # still no presenter rights over there
        scanned = phone.cookies["nr_guest"]
        for key in ("", ".wrong"):                                     # a guest pass never becomes a presenter key
            thief = {"cookie": f"nr_room={scanned.split('.')[0]}{key}; nr_guest={scanned}"}
            assert (await visitor().get("/api/pos/health", headers=thief)).status_code in (403, 409)
            assert (await visitor().get("/api/counter/state", headers=thief)).status_code in (403, 409)
    play(story, tmp_path, clock)


async def scan(c, seat):
    page = await good(c.get("/stage/" + seat, follow_redirects=True))
    return page.url.path.rpartition("/")[2] if seat == "guest" else page.url.path


@pytest.mark.parametrize("order", [("shop", "guest"), ("guest", "shop")])
def test_two_phones_share_the_stage(tmp_path, clock, order):
    async def story(lounge, visitor):
        phones, token = {"guest": visitor(), "shop": visitor()}, ""
        for seat in order:
            found = await scan(phones[seat], seat)
            if seat == "guest":
                token = found
            else:
                assert found == "/counter"
        guest, shop = phones["guest"], phones["shop"]
        await good(guest.get("/api/counter/state"), 403)               # the guest phone never becomes a shop
        await good(shop.get("/api/counter/state"))                      # the shop screen is on
        first = await ask(guest, token)
        await decide(shop, "no")
        second = await settle_switch(guest, token)
        assert second["status"] == "REQUESTED" and second["leg"] == 2
        await decide(shop, "yes")
        held = (await good(guest.get("/api/slip/" + token))).json()
        assert held["status"] == "HELD" and held["code"] and first["sid"]
        await decide(shop, "check", code=held["code"])
        assert (await good(guest.get("/api/slip/" + token))).json()["status"] == "CHECKED_IN"
        assert len(lounge.rooms) == 1
    play(story, tmp_path, clock)


@pytest.mark.parametrize("left", ["READY", "REQUESTED", "SWITCHING", "HELD", "CHECKED_IN"])
def test_scanning_the_guest_code_again_starts_over(tmp_path, clock, left):
    async def story(lounge, visitor):
        shop, guest = visitor(), visitor()
        await scan(shop, "shop")
        old = await scan(guest, "guest")
        await good(shop.get("/api/counter/state"))
        if left != "READY":
            await ask(guest, old)
        if left == "SWITCHING":
            await decide(shop, "no")
        if left in ("HELD", "CHECKED_IN"):
            await decide(shop, "yes")
        if left == "CHECKED_IN":
            code = (await good(guest.get("/api/slip/" + old))).json()["code"]
            await decide(shop, "check", code=code)
        new = await scan(guest, "guest")
        assert new != old and len(lounge.rooms) == 1
        await good(shop.get("/api/counter/state"))                      # still connected, nothing to scan again
        await ask(guest, new)
        await decide(shop, "yes")
        assert (await good(guest.get("/api/slip/" + new))).json()["status"] == "HELD"
    play(story, tmp_path, clock)


def test_the_audience_gets_its_own_demo_while_the_stage_is_on(tmp_path, clock):
    async def story(lounge, visitor):
        shop, guest, stranger, spare = (visitor() for _ in range(4))
        await good(spare.head("/stage/guest"))                          # a link preview takes no seat
        await scan(shop, "shop")
        token = await scan(guest, "guest")
        await good(shop.get("/api/counter/state"))
        await ask(guest, token)
        for seat in ("guest", "shop"):
            page = await good(stranger.get("/stage/" + seat, follow_redirects=True))
            assert page.url.path == "/" and "nr_stage" not in stranger.cookies
        await decide(shop, "yes")
        assert (await good(guest.get("/api/slip/" + token))).json()["status"] == "HELD"
        # the two phones may change sides without waiting
        assert await scan(guest, "shop") == "/counter"
        token = await scan(shop, "guest")
        await good(guest.get("/api/counter/state"))
        await ask(shop, token)
        await decide(guest, "yes")
        assert (await good(shop.get("/api/slip/" + token))).json()["status"] == "HELD"
        clock.advance(SEATED)                                            # both screens went dark: another phone may step in
        assert await scan(spare, "shop") == "/counter"
        await good(spare.get("/api/counter/state"))
    play(story, tmp_path, clock)


def test_the_presenter_takes_the_stage_back(tmp_path, clock):
    """The guest phone slept, somebody in the audience scanned first and is already pressing buttons."""
    async def story(lounge, visitor):
        shop, guest, stranger = visitor(), visitor(), visitor()
        await scan(shop, "shop")
        await good(guest.get("/api/slip/" + await scan(guest, "guest")))
        clock.advance(SEATED)
        await good(shop.get("/api/counter/state"))
        taken = await scan(stranger, "guest")
        await ask(stranger, taken)
        token = await scan(guest, "guest")                               # no waiting, whoever sits there now
        await good(guest.get("/api/slip/" + token))
        page = await good(stranger.get("/api/slip/" + taken))
        assert page.json()["status"] not in ("REQUESTED", "HELD")
        await ask(guest, token)
        await decide(shop, "yes")
        assert (await good(guest.get("/api/slip/" + token))).json()["status"] == "HELD"
        page = await good(visitor().get("/stage/guest", follow_redirects=True))
        assert page.url.path == "/"
    play(story, tmp_path, clock)


def test_the_stage_survives_a_long_wait_and_a_lost_room(tmp_path, clock):
    async def story(lounge, visitor):
        shop, guest = visitor(), visitor()
        await scan(shop, "shop")
        await scan(guest, "guest")
        clock.advance(LIFE - 60)
        await scan(guest, "guest")                                       # rehearsed long ago, scanned again before the talk
        clock.advance(120)
        await lounge.sweep()
        assert lounge.stage in lounge.rooms
        await lounge.drop(lounge.rooms[lounge.stage])                    # the server lost it
        await scan(shop, "shop")
        token = await scan(guest, "guest")
        await good(shop.get("/api/counter/state"))
        await ask(guest, token)
        await decide(shop, "yes")
        assert (await good(guest.get("/api/slip/" + token))).json()["status"] == "HELD"
    play(story, tmp_path, clock)


def test_the_change_signal_follows_the_scanned_receipt(tmp_path, clock):
    """One browser shares one event stream between its tabs, so the page names the receipt it shows."""
    async def story(lounge, visitor):
        stage, phone = visitor(), visitor()
        shown, own = await enter(stage), await enter(phone)
        await good(phone.get(shown["link"]), 303)
        cookies = "; ".join(f"{k}={v}" for k, v in phone.cookies.items()).encode()
        for token, home in ((shown["token"], stage), (own["token"], phone), ("", phone)):
            room = lounge.rooms[home.cookies["nr_room"].split(".")[0]]
            query = b"slip=" + token.encode() if token else b""
            scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "https",
                     "path": "/api/events/stream", "raw_path": b"/api/events/stream", "query_string": query, "root_path": "",
                     "headers": [(b"host", b"night.example"), (b"cookie", cookies)],
                     "client": ("198.51.100.7", 1), "server": ("night.example", 443)}

            async def send(message):
                pass
            listening = asyncio.create_task(lounge(scope, asyncio.Event().wait, send))
            await asyncio.sleep(.3)
            assert [r for r in lounge.rooms.values() if r.streams] == [room]
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
    play(story, tmp_path, clock)


def test_a_guest_phone_may_open_the_entrance_too(tmp_path, clock):
    async def story(lounge, visitor):
        stage, phone = visitor(), visitor()
        shown = await enter(stage)
        await good(phone.get(shown["link"], follow_redirects=True))
        await good(phone.get("/api/pos/health"), 403)
        own = await enter(phone)
        assert own["token"] != shown["token"] and len(lounge.rooms) == 2
        await good(stage.get("/api/counter/state"))
        await ask(phone, shown["token"])
        await decide(stage, "yes")
        assert (await good(phone.get("/api/slip/" + shown["token"]))).json()["code"]
    play(story, tmp_path, clock)


def test_an_embedded_entrance_offers_a_new_window_and_opens_no_room(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        page = await good(c.get("/", headers={"sec-fetch-dest": "iframe", "sec-fetch-site": "cross-site"}))
        assert not lounge.rooms and "data-token" not in page.text and "<iframe" not in page.text
        assert f'href="{BASE}/"' in page.text and 'target="_blank"' in page.text
        assert "https://*.aifactory.space" in page.headers["content-security-policy"] and not c.cookies
        await enter(c)
        assert len(lounge.rooms) == 1
    play(story, tmp_path, clock)


@pytest.mark.parametrize("bad", ["", "night.example", "https://night.example/path", "ftp://night.example"])
def test_the_public_address_must_be_an_origin(tmp_path, bad):
    with pytest.raises(ValueError):
        Lounge(bad, tmp_path)


def test_rooms_sleep_until_someone_watches(tmp_path, clock):
    """Left rooms must cost nothing, and a watched one must still relay by itself when a shop stays silent."""
    async def story(lounge, visitor):
        c = visitor()
        token = (await enter(c))["token"]
        row = await ask(c, token)
        database, reads = next(iter(lounge.rooms.values())).app.state.database, []
        inner = database.transaction
        database.transaction = lambda *a: reads.append(1) or inner(*a)
        clock.advance(21)
        await asyncio.sleep(2.3)
        assert not reads                                          # nobody is watching
        with inner() as db:                                       # the shop screen is on, only silent
            receipt.pulse(db, clock(), "pc/shop", receipt.ALL)
        cookies = "; ".join(f"{k}={v}" for k, v in c.cookies.items()).encode()
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "https",
                 "path": "/api/events/stream", "raw_path": b"/api/events/stream", "query_string": b"", "root_path": "",
                 "headers": [(b"host", b"night.example"), (b"cookie", cookies)],
                 "client": ("198.51.100.7", 1), "server": ("night.example", 443)}
        sent, closed = [], asyncio.Event()

        async def send(message):
            sent.append(message)
        watching = asyncio.create_task(lounge(scope, closed.wait, send))
        await asyncio.sleep(3.5)
        with inner(False) as db:
            last = db.execute("SELECT dest,status FROM visits ORDER BY rowid DESC LIMIT 1").fetchone()
        assert tuple(last) == (row["chain"][0]["sid"], "REQUESTED")   # moved on without a single request
        assert sum(b"refresh" in m.get("body", b"") for m in sent) >= 2
        reads.clear()
        await asyncio.sleep(3.2)
        assert len(reads) <= 1                                    # watched, but nothing is due
        watching.cancel()
        await asyncio.gather(watching, return_exceptions=True)
    play(story, tmp_path, clock)


def test_page_files_are_compressed_and_bounded(tmp_path, clock):
    async def story(lounge, visitor):
        c = visitor()
        script = await good(c.get("/static/tour.js", headers={"accept-encoding": "gzip"}))
        assert script.headers["content-encoding"] == "gzip" and "max-age" in script.headers["cache-control"]
        assert "content-encoding" not in (await good(c.get("/static/night.woff2"))).headers
        await good(c.get("/static/nothing.js"), 404)
    play(story, tmp_path, clock)
