# rust-exception: existing FastAPI·SQLite 앱에서 동일 트랜잭션과 테스트 환경을 유지한다.
"""2026-12-16 relay rule: one tap, up to three shops, refusals and silences both move on."""
import pytest

from app.engine import receipt, relay
from app.engine.common import RuleError

R = receipt.PACE["fast"]


def desks(db, c):
    receipt.pulse(db, c(), "tablet", receipt.ALL)


def start(db, c, pace="fast", sid="DEST_03", user="g", alias="relay-1"):
    desks(db, c)
    r = receipt.issue(db, c(), alias, "ORIG_01", 2)
    quote = receipt.state(db, c(), r["token"], user, None, "NONE", pace)
    row = next(a for a in quote["items"] if a["sid"] == sid)
    spec = dict(sid=sid, party=2, version=row["version"], revision=quote["revision"], route="NONE",
                adult=False, pace=pace, chain=row["chain"])
    return r["token"], spec, row


def sweep(db, c):
    desks(db, c)
    relay.expire(db, c())
    receipt.after_expiration(db, c())


def active(db, token):
    return receipt.last_visit(db, receipt.record(db, token))


def open_requests(db):
    return db.execute("SELECT COUNT(*) FROM visits WHERE status='REQUESTED'").fetchone()[0]


def refuse(db, c, token):
    v = active(db, token)
    relay.decide(db, c(), v["dest"], v["res_id"], False)


def test_refusal_moves_on_at_once(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        assert len(row["chain"]) == 2
        receipt.ask(db, clock(), token, "g", spec)
        refuse(db, clock, token)
        assert receipt.state(db, clock(), token, "g")["status"] == "SWITCHING"
        sweep(db, clock)
        v = active(db, token)
        assert v["leg"] == 2 and v["dest"] == row["chain"][0]["sid"] and v["expires"] - clock() == R
        assert db.execute("SELECT note FROM events WHERE kind='RELAY_SENT'").fetchone()[0].startswith("거절 뒤")


def test_silence_moves_on_after_the_reply_window(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        clock.advance(R - 1)
        sweep(db, clock)
        assert active(db, token)["leg"] == 1
        clock.advance(2)
        sweep(db, clock)
        assert active(db, token)["leg"] == 2


def test_three_failures_end_the_round_with_a_fresh_menu(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        refuse(db, clock, token)
        sweep(db, clock)
        clock.advance(R + 1)
        sweep(db, clock)
        assert active(db, token)["leg"] == 3
        refuse(db, clock, token)
        sweep(db, clock)
        s = receipt.state(db, clock(), token, "g")
        assert s["status"] == "EXHAUSTED" and s["again"]
        assert [t["status"] for t in s["tried"]] == ["DECLINED", "TIMED_OUT", "DECLINED"]
        asked = {spec["sid"], *(h["sid"] for h in row["chain"])}
        menu = {i["sid"] for i in s["menu"]["items"]}
        assert menu and not (menu & asked)
        assert db.execute("SELECT COUNT(*) FROM visits").fetchone()[0] == 3


def test_a_new_round_skips_shops_already_asked(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        for _ in range(3):
            refuse(db, clock, token)
            sweep(db, clock)
        s = receipt.state(db, clock(), token, "g")
        assert s["status"] == "EXHAUSTED"
        with pytest.raises(RuleError, match="NOT_AVAILABLE"):
            receipt.ask(db, clock(), token, "g", dict(spec, chain=[]))
        grill = next(i for i in s["menu"]["items"] if i["kind"] == "grill")
        again = dict(spec, sid=grill["sid"], version=grill["version"], revision=s["menu"]["revision"],
                     chain=grill["chain"])
        reply = receipt.ask(db, clock(), token, "g", again)
        assert reply["status"] == "REQUESTED" and reply["round"] == 2 and reply["leg"] == 4
        with pytest.raises(RuleError, match="CLAIMED"):
            receipt.ask(db, clock(), token, "intruder", again)


def test_slow_pace_waits_a_full_minute(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock, pace="slow")
        s = receipt.ask(db, clock(), token, "g", spec)
        assert s["reply"] == 60 and s["pace"] == "slow" and s["deadline"] - clock() == 60
        clock.advance(59)
        sweep(db, clock)
        assert active(db, token)["leg"] == 1
        clock.advance(2)
        sweep(db, clock)
        assert active(db, token)["leg"] == 2 and active(db, token)["expires"] - clock() == 60


def test_stopping_between_shops_sends_nothing_more(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        refuse(db, clock, token)
        assert receipt.stop(db, clock(), token, "g")["status"] == "CANCELLED"
        clock.advance(1)
        sweep(db, clock)
        assert active(db, token)["leg"] == 1
        s = receipt.state(db, clock(), token, "g")
        assert s["status"] == "CANCELLED" and s["again"] and s["menu"]["items"]


def test_backups_are_never_dearer_or_more_than_three_minutes_further(database, clock):
    with database.transaction() as db:
        desks(db, clock)
        t = receipt.issue(db, clock(), "check-chain", "ORIG_01", 2)["token"]
        items = {i["sid"]: i for i in receipt.state(db, clock(), t, "g")["items"]}
        assert len(items) == len(receipt.ALL)  # bars list too; the adult flag is checked at ask time
        for row in items.values():
            for hop in row["chain"]:
                other = items[hop["sid"]]
                assert other["kind"] == row["kind"] and other["price"] <= row["price"]
                assert other["walk"] <= row["walk"] + 3 and other["sid"] != row["sid"]
        assert "DEST_23" not in [h["sid"] for h in items["DEST_14"]["chain"]]  # 8 min vs 4 min


def test_only_one_shop_is_asked_at_any_moment(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        seen = []
        for step in range(6):
            seen.append(open_requests(db))
            if step % 2 and active(db, token)["status"] == "REQUESTED":
                refuse(db, clock, token)
            else:
                clock.advance(R + 1)
            sweep(db, clock)
        assert max(seen) == 1


def test_third_shop_accepts_and_the_report_counts_one_team(database, clock):
    from app.engine import ledger
    from app.services import receipt_report
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        refuse(db, clock, token)
        sweep(db, clock)
        refuse(db, clock, token)
        sweep(db, clock)
        third = active(db, token)
        assert third["leg"] == 3
        relay.decide(db, clock(), third["dest"], third["res_id"], True)
        s = receipt.state(db, clock(), token, "g")
        relay.check_in(db, clock(), s["sid"], s["code"])
        ledger.settle(db, clock(), third["res_id"], "p3", "o3", 15000, s["sid"])
        totals = receipt_report.summary(db)
        assert totals["teams"] == 1 and totals["attempts"] == 3 and totals["relayed"] == 1
        assert totals["declined"] == 2 and totals["paid"] == 1 and totals["net_krw"] == 15000
        rows = [receipt_report.export_row(v, n) for n, v in enumerate(receipt_report.rows(db), 1)]
        assert len(rows) == 1 and rows[0]["attempts"] == 3 and " → " in rows[0]["second"]


def test_three_quick_rounds_are_not_blocked_by_the_tap_guard(database, clock):
    with database.transaction() as db:
        token, spec, row = start(db, clock)
        receipt.ask(db, clock(), token, "g", spec)
        for rnd in (1, 2, 3):
            while active(db, token)["status"] == "REQUESTED":
                refuse(db, clock, token)
                sweep(db, clock)
            s = receipt.state(db, clock(), token, "g")
            assert s["status"] == "EXHAUSTED"
            if rnd == 3:
                assert not s["again"]
                break
            nxt = s["menu"]["items"][0]
            receipt.ask(db, clock(), token, "g", dict(spec, sid=nxt["sid"], version=nxt["version"],
                        revision=s["menu"]["revision"], chain=nxt["chain"], adult=nxt["kind"] == "bar"))
        assert db.execute("SELECT COUNT(*) FROM visits").fetchone()[0] <= receipt.MAX_LEGS
