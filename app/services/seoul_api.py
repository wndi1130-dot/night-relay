# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Explicit source selection. A cached observation never becomes a fresh measurement."""
import asyncio
from functools import lru_cache
from datetime import datetime, timedelta, timezone
import json
import os
import re
import shutil

import httpx

from ..catalog import APP, read_data
from ..engine.common import RuleError, require

KST = timezone(timedelta(hours=9))
LEVELS = ("여유", "보통", "약간 붐빔", "붐빔")
PLACE = "성수카페거리"
POI = "POI068"
REPLAYS = {"REPLAY_CITY":"city","REPLAY_PAST":"past"}
WEB = "https://data.seoul.go.kr/SeoulRtd/map?hotspotNm=성수카페거리"


def at_kst(now):
    return datetime.fromtimestamp(now, KST)


def valid(item):
    require(isinstance(item, dict), "INVALID_OBSERVATION", 422)
    require(item.get("area_nm") == PLACE and item.get("area_cd") == POI, "WRONG_AREA", 422)
    require(item.get("congest_lvl") in LEVELS, "UNRECOGNIZED_LEVEL", 422)
    require(item.get("source") in ("SEOUL_OPEN_API", "PUBLIC_WEB"), "INVALID_OBSERVATION", 422)
    try:
        datetime.strptime(item["ppltn_time"], "%Y-%m-%d %H:%M")
        lower, upper = int(item["pop_min"]), int(item["pop_max"])
        if lower < 0 or upper < lower or upper == 0:
            raise ValueError()
    except (KeyError, TypeError, ValueError, OverflowError):
        raise RuleError("INVALID_OBSERVATION", 422) from None
    return {**item, "pop_min": lower, "pop_max": upper}


def success(payload):
    res = payload.get("RESULT") or {}
    return (res.get("RESULT.CODE") or res.get("resultCode") or res.get("CODE")) == "INFO-000"


def parse_public(population, commercial, now):
    require(isinstance(population, dict) and success(population), "INVALID_OBSERVATION", 422)
    rows = population.get("SeoulRtd.citydata_ppltn") or []
    require(len(rows) == 1 and isinstance(rows[0], dict), "INVALID_OBSERVATION", 422)
    row = rows[0]
    require(row.get("REPLACE_YN") == "N", "REPLACED_DATA", 422)
    item = valid(dict(source="SEOUL_OPEN_API", area_nm=row.get("AREA_NM"), area_cd=row.get("AREA_CD"),
        congest_lvl=row.get("AREA_CONGEST_LVL"), ppltn_time=row.get("PPLTN_TIME"),
        retrieved_at=at_kst(now).strftime("%Y-%m-%d %H:%M:%S"), pop_min=row.get("AREA_PPLTN_MIN"),
        pop_max=row.get("AREA_PPLTN_MAX"), commercial=None, commercial_time=None))
    if isinstance(commercial, dict) and success(commercial) and (
        commercial.get("AREA_CD"), commercial.get("AREA_NM")) == (POI, PLACE):
        record = commercial.get("LIVE_CMRCL_STTS") or {}
        # Missing categories and stale observations remain unknown, never zero.
        if isinstance(record, dict) and record.get("AREA_CMRCL_LVL") in ("한산한","한가한","보통","바쁜","분주한"):
            try:
                ts = datetime.strptime(record["CMRCL_TIME"], "%Y%m%d %H%M").replace(tzinfo=KST)
                if 0 <= now - ts.timestamp() <= 1800:
                    item.update(commercial=record["AREA_CMRCL_LVL"], commercial_time=ts.strftime("%Y-%m-%d %H:%M"))
            except (KeyError, TypeError, ValueError):
                pass
    return item


def cultural_events(payload):
    data = payload.get("culturalEventInfo") or {}
    if data.get("RESULT", {}).get("CODE") != "INFO-000":
        return []
    return [{"title": r.get("TITLE","")[:90], "place": r.get("PLACE","")[:80],
             "period": r.get("DATE","")[:48], "text_time": r.get("PRO_TIME","")[:100]}
            for r in data.get("row", []) if r.get("GUNAME") == "성동구"][:6]


async def from_api(key, now):
    # Seoul's official Open API uses HTTP. Only an explicit local opt-in enables that channel.
    require(os.getenv("SEOUL_API_HTTP_OK") == "1" and key != "sample"
            and re.fullmatch("[A-Za-z0-9]{8,80}", key), "API_OPT_IN_REQUIRED", 422)
    async with httpx.AsyncClient(timeout=3.0, follow_redirects=False, trust_env=False) as client:
        async def read(endpoint):
            try:
                response = await client.get(f"http://openapi.seoul.go.kr:8088/{key}/json/{endpoint}")
                if response.status_code == 200 and len(response.content) < 2_000_000:
                    return response.json()
            except (httpx.HTTPError, ValueError, OSError):
                pass
            return {}
        pop, cmr, culture = await asyncio.gather(read("citydata_ppltn/1/5/성수카페거리"),
                                               read("citydata_cmrcl/1/5/성수카페거리"),
                                               read("culturalEventInfo/1/100/"))
    return dict(parse_public(pop, cmr, now), events=cultural_events(culture))


async def from_web():
    if os.name=="nt" and isinstance(asyncio.get_running_loop(),asyncio.SelectorEventLoop):
        # Windows subprocess pipes need an overlapped event loop, independent of LAN sockets.
        return await asyncio.to_thread(lambda: asyncio.run(_web_child(),loop_factory=asyncio.ProactorEventLoop))
    return await _web_child()


async def _web_child():
    node = shutil.which("node")
    require(node, "PUBLIC_MAP_UNAVAILABLE", 503)
    env = {k: v for k,v in os.environ.items() if k.upper() in {
        "SYSTEMROOT","USERPROFILE","HOMEDRIVE","HOMEPATH","TEMP","TMP","LOCALAPPDATA",
        "APPDATA","PATH","PROGRAMFILES","WINDIR","LANG","PLAYWRIGHT_BROWSERS_PATH"}}
    proc = await asyncio.create_subprocess_exec(node, str(APP / "tools" / "observe.cjs"),
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, cwd=APP, env=env,
        creationflags=0x08000000 if os.name == "nt" else 0)
    try:
        raw, _ = await asyncio.wait_for(proc.communicate(), 36)
        require(proc.returncode == 0 and len(raw) < 12000, "PUBLIC_MAP_UNAVAILABLE", 503)
        return valid(json.loads(raw))
    finally:
        if proc.returncode is None:
            proc.kill()
            await asyncio.wait_for(proc.wait(), 4)


def last_sample(db):
    record = db.execute("SELECT sample FROM captures ORDER BY id DESC LIMIT 1").fetchone()
    if record:
        return valid(json.loads(record[0]))
    try:
        return valid(read_data("seongsu_snapshot.json"))
    except (RuleError, ValueError, OSError):
        return None


@lru_cache(maxsize=2)
def historical(source):
    """Frozen public-data checks, separate from captures, real deadlines and service time."""
    try:
        data=read_data("receipt_replay.json")
        sample=valid(data["observation"])
        check=data["checks"][REPLAYS[source]]
        reference=at_kst(check["timestamp"])
        observed=datetime.strptime(sample["ppltn_time"],"%Y-%m-%d %H:%M").replace(tzinfo=KST)
        fetched=datetime.strptime(sample["retrieved_at"],"%Y-%m-%d %H:%M:%S").replace(tzinfo=KST)
        age=(reference-observed).total_seconds()
        require(data["schema"]==1 and sample["source"]=="PUBLIC_WEB" and observed<=fetched<=reference
                and check["display"]==reference.strftime("%Y-%m-%d %H:%M:%S")
                and check["booking_clock"]==(reference+timedelta(seconds=59)).strftime("%H:%M")
                and (age<=900)==(source=="REPLAY_CITY"),"INVALID_REPLAY",422)
        # The diagnostic read and the receipt request have independent timestamps.
        # Only the latter is replayed. Do not copy the age of an earlier read.
        return dict(sample,source_mode="REPLAY",evaluation_time=check["display"],
                    age_sec=int(age),staleness_min=round(age/60,2),usable=0<=age<=900)
    except (OSError,ValueError,TypeError,KeyError,OverflowError):
        raise RuleError("INVALID_REPLAY",422) from None


def snapshot(db, cfg, now):
    if cfg["source"] in REPLAYS:
        return dict(historical(cfg["source"]))
    fault = cfg["force_congested"] or cfg["force_stale_16m"]
    if cfg["source"] == "DEMO":
        return dict(source_mode="FAULT_INJECTION" if fault else "SIMULATION",
                    source="SYNTHETIC", area_nm=PLACE, area_cd=POI,
                    ppltn_time=None, staleness_min=16 if cfg["force_stale_16m"] else 0,
                    congest_lvl="붐빔" if cfg["force_congested"] else "보통",
                    commercial=None, usable=not cfg["force_stale_16m"])
    sample = last_sample(db)
    if not sample:
        return dict(source_mode="UNAVAILABLE", source="NONE", staleness_min=None, usable=False,
                    congest_lvl=None, commercial=None, area_nm=PLACE, area_cd=POI, ppltn_time=None)
    obs = datetime.strptime(sample["ppltn_time"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
    age_s = now - int(obs.timestamp())
    has_capture = bool(db.execute("SELECT 1 FROM captures LIMIT 1").fetchone())
    live = cfg["source"] == "OBSERVED" and has_capture and 0 <= age_s <= 900
    return dict(sample, source_mode=("LIVE" if sample["source"] == "SEOUL_OPEN_API" else "LIVE_WEB")
                if live else "SNAPSHOT", staleness_min=round(age_s/60, 2),
                usable=0 <= age_s <= 900 and cfg["source"] != "ARCHIVE" and has_capture)
