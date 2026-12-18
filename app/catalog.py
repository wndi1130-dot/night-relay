# rust-exception: existing 예선 FastAPI·SQLite·SciPy 설계와 현장 Python 환경을 유지한다.
"""Offline reference data and explicitly hypothetical, single-table offers."""
import hashlib
import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

APP = Path(__file__).resolve().parent
DATA = APP / "data"


def desk_id(database=None):
    """Match a local process to this install and database, without transmitting their paths."""
    db_path=database or os.getenv("NIGHT_RELAY_DB") or DATA/"local"/"demo.db"
    identity="\0".join(os.path.normcase(os.fspath(Path(p).resolve())) for p in (APP,db_path))
    return hashlib.sha256(("night-relay-desk-3\0"+identity).encode("utf-8")).hexdigest()[:32]


def read_data(name):
    return json.loads((DATA / name).read_text(encoding="utf-8-sig"))


SALES = read_data("sales.json")
POPULATION = read_data("population.json")
TRAINS = read_data("trains.json")
BUS = read_data("bus.json")
FORECAST = read_data("forecast.json")
ROUTES = tuple(TRAINS["days"]["DAY"])
ALIASES = {"SEONGSU_L2_INNER": "GANGNAM", "SEONGSU_L2_OUTER": "HONGDAE"}
ORIGINS = {f"ORIG_{i:02}": name for i, name in enumerate([
    "연무장 식당", "화덕피자집", "서울숲 꼬치구이", "팝업 전시관", "골목 소극장",
    "숯불구이집", "아차산로 파스타", "쇼룸", "뚝섬 국밥집", "골목 다이닝",
], start=1)}


def clock_min(value: str) -> int:
    h, m = map(int, value.split(":")[:2])
    return h * 60 + m


def hhmm(mins: int) -> str:
    h, m = divmod(mins, 60)
    return f"{h % 24:02d}:{m:02d}"


@dataclass(frozen=True)
class Venue:
    name: str
    offer: str
    category: str
    walk: int
    stay: int
    back: int
    price: int
    margin: int
    q: int
    lcb: int
    last_order: str
    close: str
    zone: str
    initial: str
    reference_category: str | None = None
    table: int = 2          # people the one table seats (12-16: groups of 3-4)
    style: str = ""         # sub-type a guest may prefer; ranks the relay, never filters it

    def public(self):
        return dict(asdict(self), q_star_pct=round(600/self.margin, 2),
                    is_nonalcohol=self.category != "주점")


# One table per venue. Stays and economics follow the earlier simulation, not operating businesses.
VENUES = {f"DEST_{i:02}": v for i, v in enumerate([
    Venue("달빛 로스터리", "시그니처 라떼와 휘낭시에", "커피", 3, 50, 7, 18000, 45, 36, 31, "21:30", "22:00", "core", "ASK", "커피-음료"),
    Venue("골목 펍", "주점 · 추천 제외", "주점", 2, 65, 8, 28000, 42, 10, 6, "23:30", "24:30", "core", "ASK", "호프-간이주점"),
    Venue("모퉁이 카페", "커피와 크루아상", "커피", 3, 45, 5, 18000, 45, 14, 9, "22:30", "23:00", "alley", "ASK", "커피-음료"),
    Venue("저녁정원", "밤 파르페와 허브티", "디저트", 4, 50, 6, 22000, 48, 50, 42, "22:45", "23:30", "alley", "ASK", "커피-음료"),
    Venue("한밤책방", "밤 독서와 블렌딩 티", "서점", 5, 55, 5, 20000, 45, 58, 49, "22:35", "23:30", "alley", "ASK"),
    Venue("한 땀 공방", "카드지갑 각인 체험", "체험", 7, 60, 6, 32000, 52, 60, 51, "22:10", "23:30", "alley", "ASK"),
    Venue("소리방", "논알코올 칵테일과 LP 감상", "음악", 8, 55, 7, 24000, 48, 48, 40, "22:50", "24:00", "alley", "CLOSED"),
    Venue("여름 한 컵", "말차와 수제 젤라토", "디저트", 6, 40, 4, 16000, 50, 51, 43, "22:45", "23:30", "alley", "ASK", "커피-음료"),
    Venue("온기제과", "갓 구운 소금빵과 우유", "베이커리", 10, 50, 15, 19000, 46, 54, 45, "22:50", "23:50", "fringe", "ASK", "제과점"),
    Venue("잔향 공방", "나만의 향수 만들기", "체험", 11, 65, 16, 30000, 50, 57, 48, "22:35", "24:00", "fringe", "CLOSED"),
])}


# Added for the receipt path only. The earlier 10-store experiment and reference tables stay fixed.
LEGACY_IDS = tuple(VENUES)
VENUES.update({
    "DEST_10": Venue("연탄마루", "숯불 목살 한 상", "구이", 5, 55, 6, 24000, 43, 46, 39, "22:35", "23:30", "alley", "ASK"),
    "DEST_11": Venue("골목화로", "한우 소금구이와 된장밥", "구이", 7, 50, 7, 20000, 43, 46, 39, "22:40", "23:30", "alley", "ASK"),
    "DEST_12": Venue("초승", "시그니처 칵테일과 작은 안주", "주점", 4, 45, 5, 19000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
    "DEST_13": Venue("나루", "제철 안주와 생맥주", "주점", 6, 45, 5, 17000, 45, 47, 38, "22:40", "23:30", "alley", "ASK"),
    "DEST_14": Venue("물결", "배와 생강 무알코올 칵테일", "무알코올", 4, 45, 5, 16000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
    "DEST_15": Venue("온음", "매실 소다와 밤 타르트", "무알코올", 6, 40, 5, 14000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
    # 2026-12-16 relay demo: two more fictional tables per kind so one tap can try up to three places.
    "DEST_16": Venue("새벽 로스터", "핸드드립과 휘낭시에", "커피", 5, 45, 2, 18000, 45, 46, 38, "22:45", "23:30", "alley", "ASK"),
    "DEST_17": Venue("달무리", "흑임자 라떼와 쿠키", "디저트", 5, 40, 8, 15000, 45, 46, 38, "22:50", "23:40", "alley", "ASK"),
    "DEST_18": Venue("불씨식당", "돼지갈비와 볶음밥", "구이", 8, 55, 6, 22000, 43, 46, 39, "22:40", "23:30", "alley", "ASK"),
    "DEST_19": Venue("숯향", "숯불 닭갈비와 물냉면", "구이", 8, 50, 7, 19000, 43, 46, 39, "22:40", "23:30", "alley", "ASK"),
    "DEST_20": Venue("등불", "하이볼과 닭꼬치", "주점", 6, 45, 12, 18000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
    "DEST_21": Venue("울림", "DJ 라운지와 하이볼", "주점", 7, 45, 7, 16000, 45, 47, 38, "22:40", "23:30", "alley", "ASK"),
    "DEST_22": Venue("새봄", "유자 스파클링과 마들렌", "무알코올", 7, 40, 3, 15000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
    "DEST_23": Venue("고요", "보리 무알코올 칵테일과 약과", "무알코올", 8, 40, 9, 13000, 45, 47, 38, "22:45", "23:30", "alley", "ASK"),
})
# 2026-12-16: every kind keeps three tables for four people, so a group of 3-4 still gets a relay of three.
# Sub-types follow the menu line (목살 pork, 한우 beef, 닭갈비 chicken; 칵테일 bar, 주점 pub, DJ 라운지 club).
TABLES = {"DEST_03": 4, "DEST_07": 2, "DEST_16": 6, "DEST_17": 4, "DEST_10": 6, "DEST_11": 4, "DEST_18": 4, "DEST_19": 2,
          "DEST_12": 2, "DEST_13": 6, "DEST_20": 4, "DEST_21": 4, "DEST_14": 4, "DEST_15": 4, "DEST_22": 4, "DEST_23": 6}
STYLES = {"DEST_03": "dessert", "DEST_07": "dessert", "DEST_16": "coffee", "DEST_17": "coffee",
          "DEST_10": "pork", "DEST_11": "beef", "DEST_18": "pork", "DEST_19": "chicken",
          "DEST_12": "cocktail", "DEST_13": "pub", "DEST_20": "pub", "DEST_21": "club",
          "DEST_14": "zero", "DEST_15": "zero", "DEST_22": "zero", "DEST_23": "zero"}
# One price per kind for the sixteen relay tables, so the rule "the price per person never rises" still leaves two
# backups whichever sub-type is picked (12-16: the cheapest sub-type used to get none).
KIND_PRICE = {"cafe": 18000, "grill": 22000, "bar": 18000, "zero": 15000}
KIND_OF = {sid: kind for kind, sids in (("cafe", ("DEST_03", "DEST_07", "DEST_16", "DEST_17")),
           ("grill", ("DEST_10", "DEST_11", "DEST_18", "DEST_19")), ("bar", ("DEST_12", "DEST_13", "DEST_20", "DEST_21")),
           ("zero", ("DEST_14", "DEST_15", "DEST_22", "DEST_23"))) for sid in sids}
VENUES = {sid: replace(v, table=TABLES.get(sid, 2), style=STYLES.get(sid, ""),
                       price=KIND_PRICE[KIND_OF[sid]] if sid in KIND_OF else v.price) for sid, v in VENUES.items()}
MAX_PARTY = 4
MAX_TABLE = 6


def trip(day, route):
    route = ALIASES.get(route, route)
    if route == "NONE":
        return {"route_id":"NONE", "to":None, "legs":[], "cutoff_min":None,
                "last_departure_hhmm":None, "unchecked":True}
    if route == "NBUS_N62":
        return {"route_id": route, "to": "N62", "rail": "버스", "legs": [],
                "stops": BUS["stops"], "last_departure_hhmm": None, "cutoff_min": None}
    item = TRAINS["days"][day][route]
    departure = clock_min(item["legs"][0]["depart"])
    return dict(item, route_id=route, cutoff_min=departure, last_departure_hhmm=hhmm(departure),
                next_day=departure >= 1440)


def walk_minutes(origin, dest):
    return VENUES[dest].walk + (int(origin[-2:]) - 1) % 4
