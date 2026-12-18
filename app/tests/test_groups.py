# rust-exception: existing pytest suite for the FastAPI·SQLite server.
"""12-16 groups of three or four: one table per venue now has a size, a party fits only a table that seats it,
and a database made before the change is widened in place without losing a row."""
import sqlite3

import pytest

from app import db as dbmod
from app.catalog import MAX_PARTY, MAX_TABLE, VENUES
from app.db import Database
from app.engine.receipt import CATEGORIES
from app.tests.test_api_e2e import service, good

# The schema exactly as shipped before 12-16 (printed_party first: "party BETWEEN" is a substring of it).
OLD = (dbmod.SCHEMA.replace("printed_party BETWEEN 1 AND 4", "printed_party IN (1,2)")
       .replace("seats_available BETWEEN 0 AND 6", "seats_available BETWEEN 0 AND 2")
       .replace("party BETWEEN 1 AND 4", "party BETWEEN 1 AND 2").replace("reserved BETWEEN 1 AND 6", "reserved BETWEEN 1 AND 2"))
assert OLD.count("IN (1,2)") == 1 and "BETWEEN 1 AND 4" not in OLD


def test_every_kind_keeps_three_tables_for_four_and_styles_are_known():
    assert MAX_PARTY == 4 and all(2 <= v.table <= MAX_TABLE for v in VENUES.values())
    for kind, sids in CATEGORIES.items():
        assert sum(VENUES[s].table >= 4 for s in sids) >= 3, kind      # a relay of three for a group of four
    styles = {VENUES[s].style for s in sum(CATEGORIES.values(), ())}
    assert styles == {"dessert", "coffee", "pork", "beef", "chicken", "cocktail", "pub", "club", "zero"}
    assert all(VENUES[s].style == "zero" for s in CATEGORIES["zero"])  # non-alcohol stays its own kind


def test_old_database_is_widened_in_place(tmp_path, clock):
    path = tmp_path / "옛 영수증.db"
    raw = sqlite3.connect(path, isolation_level=None)
    raw.executescript(OLD)
    raw.execute("INSERT INTO settings VALUES(1,?)", ('{"revision": 1}',))
    for sid in VENUES:
        raw.execute("INSERT INTO slots VALUES(?,?,?,?,?,?,?)", (sid, "ASK", 2, None, 1290, 1380, 1))
    raw.execute("INSERT INTO receipts(id,sale,origin,issued,until,printed_party) VALUES('r1','s1','ORIG_01',1,2,2)")
    raw.execute("""INSERT INTO visits(res_id,owner,ref,origin,dest,route,day,party,reserved,status,created,source_mode,detail)
                   VALUES('v1','o','x','ORIG_01','DEST_03','NONE','DAY',2,2,'CANCELLED',1,'DEMO','{}')""")
    raw.execute("INSERT INTO receipt_steps VALUES('r1',1,'v1')")
    raw.close()

    database = Database(path)
    database.initialize(clock())
    with database.transaction() as db:
        assert db.execute("SELECT printed_party FROM receipts WHERE id='r1'").fetchone()[0] == 2
        assert db.execute("SELECT party,status FROM visits WHERE res_id='v1'").fetchone()[:] == (2, "CANCELLED")
        assert db.execute("SELECT res_id FROM receipt_steps WHERE receipt='r1'").fetchone()[0] == "v1"
        assert db.execute("SELECT seats_available FROM slots WHERE store_id='DEST_16'").fetchone()[0] == VENUES["DEST_16"].table
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
        assert {"one_at_table", "one_per_guest"} <= names                  # indexes rebuilt
        db.execute("UPDATE receipts SET printed_party=4 WHERE id='r1'")     # the new bound holds
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE receipts SET printed_party=5 WHERE id='r1'")
    assert dbmod.widen(sqlite3.connect(path, isolation_level=None)) == []   # second start: nothing to do


def test_a_group_of_four_is_offered_only_tables_that_seat_four(service):
    c, _, _ = service
    token = good(c.post("/api/pos/issue", json={"event_id": "group4", "party": 4}))["token"]
    menu = good(c.get(f"/api/slip/{token}", params={"party": 4}))
    for item in menu.get("items", []):
        assert VENUES[item["sid"]].table >= 4 and item["table"] >= 4 and item["style"]
    small = [s for s in sum(CATEGORIES.values(), ()) if VENUES[s].table < 4]
    for sid in small:
        assert sid not in {i["sid"] for i in menu.get("items", [])}
        assert "NO_SEATS" in menu["blocked"].get(sid, ["NO_SEATS"])
    assert c.post("/api/pos/issue", json={"event_id": "group5", "party": 5}).status_code == 400
    assert c.get(f"/api/slip/{token}", params={"party": 5}).status_code == 400


def test_a_cancelled_table_comes_back_first_for_the_next_receipt_and_the_owner_still_decides(database, clock):
    from app.engine import receipt, relay
    from app.tests.test_receipts import open_counter, order, active
    with database.transaction() as db:
        open_counter(db, clock, tuple(VENUES))
        token, data = order(db, clock, alias="first", sid="DEST_16", auto=False)
        receipt.ask(db, clock(), token, "a", data)
        visit = active(db, token)
        relay.decide(db, clock(), "DEST_16", visit["res_id"], True)
        clock.advance(30)
        receipt.stop(db, clock(), token, "a")                        # the group changed its mind: Daiso instead
        assert db.execute("SELECT mode FROM slots WHERE store_id='DEST_16'").fetchone()[0] == "ASK"
        open_counter(db, clock, tuple(VENUES))                       # the owner screen is still on
        other = receipt.issue(db, clock(), "second", "ORIG_01", 2)
        menu = receipt.state(db, clock(), other["token"], "b")
        cafes = [i for i in menu["items"] if i["kind"] == "cafe"]
        assert cafes[0]["sid"] == "DEST_16" and cafes[0]["freed"] is not None
        assert all(i["freed"] is None for i in menu["items"] if i["sid"] != "DEST_16")
        clock.advance(relay.VACANCY_SEC + 1)
        open_counter(db, clock, tuple(VENUES))
        later = receipt.state(db, clock(), other["token"], "b")
        assert all(i["freed"] is None for i in later["items"])       # the lead lasts ten minutes


def _held(db, clock, sid, alias):
    from app.engine import receipt, relay
    from app.tests.test_receipts import order, active
    token, data = order(db, clock, alias=alias, sid=sid, auto=False)
    receipt.ask(db, clock(), token, "g-" + alias, data)
    visit = active(db, token)
    relay.decide(db, clock(), sid, visit["res_id"], True)
    return token, visit


def test_a_re_offer_keeps_the_first_desk_hour_and_a_withdrawal_is_never_re_offered(database, clock):
    from app.engine import receipt, relay
    from app.tests.test_receipts import open_counter
    with database.transaction() as db:
        open_counter(db, clock, tuple(VENUES))                       # the first desk starts every table's hour
        hour_end = db.execute("SELECT valid_to FROM slots WHERE store_id='DEST_16'").fetchone()[0]
        clock.advance(50 * 60)
        open_counter(db, clock, tuple(VENUES))
        token, _ = _held(db, clock, "DEST_16", "m50")
        clock.advance(5 * 60)
        receipt.stop(db, clock(), token, "g-m50")                    # cancelled at minute 55
        mode, until = db.execute("SELECT mode,valid_to FROM slots WHERE store_id='DEST_16'").fetchone()
        assert mode == "ASK" and until == hour_end                   # back for the five minutes left, not a new hour
        clock.advance(4 * 60 + 30)
        open_counter(db, clock, tuple(VENUES))
        token, _ = _held(db, clock, "DEST_16", "m59")
        receipt.stop(db, clock(), token, "g-m59")                    # under a minute left: stays closed
        assert db.execute("SELECT mode FROM slots WHERE store_id='DEST_16'").fetchone()[0] == "CLOSED"
        open_counter(db, clock, tuple(VENUES))
        _, visit = _held(db, clock, "DEST_10", "shop")
        receipt.withdraw(db, clock(), relay.row_for(db, visit["res_id"]))
        assert db.execute("SELECT mode FROM slots WHERE store_id='DEST_10'").fetchone()[0] == "CLOSED"
        assert "DEST_10" not in relay.freed(db, clock())


@pytest.mark.parametrize("party", [1, 2, 3, 4])
def test_every_sub_type_keeps_a_relay_of_three_for_every_party(database, clock, party):
    # The user's rule (same kind, price never rises, at most three more minutes on foot) must leave two backups
    # whichever sub-type a guest prefers; a preferred sub-type only changes who is asked first.
    from app.engine import receipt
    styles = {"cafe": ["any", "dessert", "coffee"], "grill": ["any", "pork", "beef", "chicken"],
              "bar": ["any", "pub", "cocktail", "club"], "zero": ["any"]}
    with database.transaction() as db:
        receipt.pulse(db, clock(), "tablet", tuple(VENUES))
        r = receipt.issue(db, clock(), "chain%d" % party, "ORIG_01", party)
        items = receipt.state(db, clock(), r["token"], "u", party)["items"]
        for kind, picks in styles.items():
            same = [i for i in items if i["kind"] == kind]
            for st in picks:
                first = next((i for i in same if st == "any" or i["style"] == st), same[0])
                backups = [h for h in first["chain"] if any(i["sid"] == h["sid"] for i in same)]
                assert len(backups) >= 2, (party, kind, st, first["sid"])
