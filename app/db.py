# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""One writer per transition, with no network operation inside a transaction."""
from contextlib import contextmanager, nullcontext
import json
import re
import sqlite3
import threading
from pathlib import Path

from .catalog import VENUES, clock_min

DEFAULTS = {
    "sim_clock_hhmm": "21:20", "day": "DAY", "source": "DEMO",
    "force_congested": False, "force_stale_16m": False, "quiet_stop": False,
    "hold_ttl_sec": 900, "public_gate_enabled": True, "killswitch_enabled": True,
    "quiet_deadline": "23:30", "revision": 1,
}
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS slots(
 store_id TEXT PRIMARY KEY, mode TEXT NOT NULL CHECK(mode IN ('CLOSED','OPEN','ASK','HELD','OCCUPIED')),
 seats_available INTEGER NOT NULL CHECK(seats_available BETWEEN 0 AND 6),
 valid_to INTEGER, last_order INTEGER NOT NULL, close_min INTEGER NOT NULL,
 version INTEGER NOT NULL DEFAULT 0,
 CHECK(last_order BETWEEN 1080 AND 1560 AND close_min BETWEEN last_order AND 1620),
 CHECK(mode NOT IN ('HELD','OCCUPIED') OR seats_available=0),
 CHECK(mode NOT IN ('OPEN','ASK') OR seats_available>0)
);
CREATE TABLE IF NOT EXISTS visits(
 res_id TEXT PRIMARY KEY, owner TEXT NOT NULL, ref TEXT NOT NULL,
 origin TEXT NOT NULL, dest TEXT NOT NULL REFERENCES slots(store_id), route TEXT NOT NULL, day TEXT NOT NULL,
 party INTEGER NOT NULL CHECK(party BETWEEN 1 AND 4), reserved INTEGER NOT NULL CHECK(reserved BETWEEN 1 AND 6),
 status TEXT NOT NULL CHECK(status IN ('REQUESTED','DECLINED','TIMED_OUT','HELD','CANCELLED','EXPIRED',
 'CHECKED_IN','SETTLED','STOPPED','REFUNDED','REVIEW','LEFT')),
 code TEXT UNIQUE, created INTEGER NOT NULL, expires INTEGER, accepted INTEGER, checked INTEGER,
 paid INTEGER, amount INTEGER CHECK(amount>=0), released INTEGER,
 source_mode TEXT NOT NULL, detail TEXT NOT NULL, UNIQUE(owner,ref)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_at_table ON visits(dest)
 WHERE status IN ('REQUESTED','HELD','CHECKED_IN','SETTLED','REVIEW','REFUNDED') AND released IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS one_per_guest ON visits(owner)
 WHERE status IN ('REQUESTED','HELD','CHECKED_IN') AND released IS NULL;
CREATE TABLE IF NOT EXISTS orders(
 oid TEXT PRIMARY KEY, res_id TEXT UNIQUE REFERENCES visits(res_id), sender TEXT NOT NULL, dest TEXT NOT NULL,
 amount INTEGER NOT NULL CHECK(amount>0), refunded INTEGER NOT NULL DEFAULT 0 CHECK(refunded BETWEEN 0 AND amount),
 at INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('POSTED','REVIEW'))
);
CREATE INDEX IF NOT EXISTS reciprocal ON orders(sender,dest,at);
CREATE TABLE IF NOT EXISTS actions(
 idem TEXT PRIMARY KEY, oid TEXT NOT NULL REFERENCES orders(oid), kind TEXT NOT NULL,
 amount INTEGER NOT NULL CHECK(amount>0), signature TEXT NOT NULL, at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS postings(
 row_id INTEGER PRIMARY KEY, idem TEXT NOT NULL REFERENCES actions(idem),
 oid TEXT NOT NULL REFERENCES orders(oid), account TEXT NOT NULL,
 debit INTEGER NOT NULL CHECK(debit>=0), credit INTEGER NOT NULL CHECK(credit>=0),
 CHECK(debit=0 OR credit=0), UNIQUE(idem,account)
);
CREATE TABLE IF NOT EXISTS collusion_hold_queue(
 oid TEXT PRIMARY KEY REFERENCES orders(oid), at INTEGER NOT NULL, reason TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events(
 seq INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, kind TEXT NOT NULL,
 store TEXT, res_id TEXT, note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS withdrawal_by_visit ON events(res_id) WHERE kind='STORE_WITHDRAWN';
CREATE TABLE IF NOT EXISTS impressions(
 owner TEXT NOT NULL, origin TEXT NOT NULL, at INTEGER NOT NULL, choice_count INTEGER NOT NULL,
 PRIMARY KEY(owner,origin)
);
CREATE TABLE IF NOT EXISTS guard_counts(
 code TEXT PRIMARY KEY, hits INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS captures(
 id INTEGER PRIMARY KEY AUTOINCREMENT, at INTEGER NOT NULL, sample TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pilot(
 night TEXT PRIMARY KEY, arm TEXT NOT NULL CHECK(arm IN ('QR','VOICE')),
 totals TEXT NOT NULL, at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts(
 id TEXT PRIMARY KEY, sale TEXT UNIQUE NOT NULL, origin TEXT NOT NULL,
 issued INTEGER NOT NULL, until INTEGER NOT NULL, printed_party INTEGER NOT NULL CHECK(printed_party BETWEEN 1 AND 4),
 owner TEXT, fingerprint TEXT, consent TEXT, phase TEXT NOT NULL DEFAULT 'READY',
 due INTEGER, owner_since INTEGER, cancelled INTEGER,
 CHECK(phase IN ('READY','ASKED','RELAYED','SKIPPED','CANCELLED','VOID','DONE')),
 CHECK(owner IS NULL OR (fingerprint IS NOT NULL AND owner_since IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS receipt_steps(
 receipt TEXT NOT NULL REFERENCES receipts(id), leg INTEGER NOT NULL CHECK(leg BETWEEN 1 AND 9),
 res_id TEXT UNIQUE NOT NULL REFERENCES visits(res_id), PRIMARY KEY(receipt,leg)
);
CREATE INDEX IF NOT EXISTS wait_fallback ON receipts(due) WHERE due IS NOT NULL;
CREATE TABLE IF NOT EXISTS booth_rounds(
 receipt TEXT PRIMARY KEY REFERENCES receipts(id) ON DELETE CASCADE, scenario TEXT NOT NULL
 CHECK(scenario IN ('normal','late','city','past'))
);
CREATE TABLE IF NOT EXISTS device_grants(
 digest TEXT PRIMARY KEY, scope TEXT NOT NULL, expiry INTEGER NOT NULL, used INTEGER,
 session TEXT UNIQUE, last_seen INTEGER, online INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS desk_presence(
 owner TEXT PRIMARY KEY, seen INTEGER NOT NULL, scope TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS station_secret(
 key_id INTEGER PRIMARY KEY CHECK(key_id=1), value BLOB NOT NULL
);
"""


def config(db):
    return json.loads(db.execute("SELECT value FROM settings WHERE id=1").fetchone()[0])


def save_config(db, cfg):
    db.execute("INSERT OR REPLACE INTO settings VALUES(1,?)", (json.dumps(cfg),))


def emit(db, at, kind, store=None, visit=None, note=""):
    db.execute("INSERT INTO events(at,kind,store,res_id,note) VALUES(?,?,?,?,?)",
               (at,kind,store,visit,note))


def seed(db, now, revision=1, ttl=900, blank=False):
    save_config(db, dict(DEFAULTS, revision=revision, hold_ttl_sec=ttl))
    for sid, v in VENUES.items():
        mode = "CLOSED" if blank else v.initial
        db.execute("INSERT INTO slots VALUES(?,?,?,?,?,?,?)",
                   (sid,mode,v.table,None,clock_min(v.last_order),clock_min(v.close),1))
    emit(db, now, "READY", note="빈 가게로 시작" if blank else "가상 점포 예시 · 실제 예약 없음")


# 2026-12-16 groups of 3-4: SQLite cannot alter a CHECK, so a table still bounded to two people is rebuilt
# with the SQLite twelve-step procedure (new table, copy, drop, rename, foreign_key_check). Rows are kept.
WIDENED = (("slots", "seats_available BETWEEN 0 AND 2"), ("visits", "party BETWEEN 1 AND 2"),
           ("receipts", "printed_party IN (1,2)"))


def widen(db):
    def sql(name):
        row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()
        return row[0] if row else ""
    stale = [name for name, mark in WIDENED if mark in sql(name)]
    if not stale:
        return []
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("BEGIN IMMEDIATE")
    try:
        for name in stale:
            body = re.search(r"CREATE TABLE IF NOT EXISTS %s\((.*?)\n\);" % name, SCHEMA, re.S).group(1)
            cols = ",".join(r[1] for r in db.execute("PRAGMA table_info(%s)" % name))
            db.execute("CREATE TABLE %s_wide(%s\n)" % (name, body))
            db.execute("INSERT INTO %s_wide(%s) SELECT %s FROM %s" % (name, cols, cols, name))
            db.execute("DROP TABLE %s" % name)
            db.execute("ALTER TABLE %s_wide RENAME TO %s" % (name, name))
        if "slots" in stale:   # an open table now offers its full size
            for sid, v in VENUES.items():
                db.execute("UPDATE slots SET seats_available=? WHERE store_id=? AND mode IN ('OPEN','ASK')",
                           (v.table, sid))
        broken = db.execute("PRAGMA foreign_key_check").fetchall()
        if broken:
            raise sqlite3.IntegrityError("foreign keys broken after widening: %d" % len(broken))
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    finally:
        db.execute("PRAGMA foreign_keys=ON")
    db.executescript(SCHEMA)   # indexes left with the old tables
    return stale


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.on_event = None
        self.writer = threading.Lock()

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def initialize(self, now, ttl=900):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = self.connect()
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            # 2026-12-16 relay: one receipt may now hold up to nine serial legs.
            old = db.execute("SELECT sql FROM sqlite_master WHERE name='receipt_steps'").fetchone()
            if old and "leg IN (1,2)" in old[0]:
                db.executescript("""PRAGMA foreign_keys=OFF; BEGIN;
ALTER TABLE receipt_steps RENAME TO receipt_steps_v1;
CREATE TABLE receipt_steps(
 receipt TEXT NOT NULL REFERENCES receipts(id), leg INTEGER NOT NULL CHECK(leg BETWEEN 1 AND 9),
 res_id TEXT UNIQUE NOT NULL REFERENCES visits(res_id), PRIMARY KEY(receipt,leg));
INSERT INTO receipt_steps SELECT receipt,leg,res_id FROM receipt_steps_v1;
DROP TABLE receipt_steps_v1; COMMIT; PRAGMA foreign_keys=ON;""")
            widen(db)
            db.execute("INSERT OR IGNORE INTO station_secret VALUES(1,randomblob(32))")
            # Newly installed demo locations can be added without clearing any original receipt.
            if db.execute("SELECT 1 FROM settings").fetchone():
                for sid, v in VENUES.items():
                    db.execute("INSERT OR IGNORE INTO slots VALUES(?,?,?,?,?,?,?)",
                               (sid,v.initial,v.table,None,clock_min(v.last_order),clock_min(v.close),1))
        finally:
            db.close()
        with self.transaction() as db:
            if not db.execute("SELECT 1 FROM settings").fetchone():
                seed(db, now, ttl=ttl)

    @contextmanager
    def transaction(self, write=True):
        # SQLite admits one writer. Queue local writers here rather than delivering a
        # burst of busy retries to OneDrive-backed SQLite. Cross-process guards remain.
        with self.writer if write else nullcontext():
            with self._session(write) as db:
                yield db

    @contextmanager
    def _session(self, write):
        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield conn
            seq = None
            if write and self.on_event and conn.total_changes:
                seq=conn.execute("SELECT COALESCE(MAX(seq),0) FROM events").fetchone()[0]
            conn.commit()
            if seq is not None and self.on_event:
                self.on_event(seq)
        except BaseException:
            conn.rollback()
            raise
        finally:
            conn.close()
