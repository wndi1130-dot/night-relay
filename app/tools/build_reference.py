# rust-exception: existing 예선의 Python 데이터 파이프라인과 FastAPI가 함께 쓰는 공개 자료 생성기.
"""Build a small, reproducible Seoul data pack without network access."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
from xml.etree import ElementTree
from collections import defaultdict
from pathlib import Path
from zipfile import ZipFile

APP = Path(__file__).resolve().parents[1]
ROOT = APP.parent
SRC = ROOT / ".spearhead" / "nr-261215" / "sources"
LEGACY = ROOT / "02_데이터_및_검증코드"
OUT = APP / "data"
FILES = {
    "bus-files/OA-1095.xlsx": "f69a815276cc8208138f53e28f5a6b6a1de86d7cf3c604eec8bdcb2478d4c039",
    "bus-files/OA-15066.xlsx": "6e995f2ff2e58642971be655d948476fcc678db27db6b356cd38198dec0f16ab",
    "original/OA-21778.xlsx": "60aedf332efef1535623e22c14af2acd6b3ccfa35e60423fbbea8cc8188f1ff7",
    "original/OA-22385.xlsx": "1277f79a2adfb5ae85a43395e5463157c3a3d95782ab710581d1a82e34a89e70",
    "original/OA-15572.zip": "c907f3d386d62b89f45781e6e6172328ee91b1b8dd2c621e4171e437bee1c6b2",
    "original/OA-22175.zip": "caf8596c91ea8865bbb1fbcf940997550452e2b4de9cff8649f663972a90b279",
    "train/metro.csv": "fd7e7b6edc18a5ac4f40f53b594d460d5cbd96d90919aaeb54b957890080d606",
}
AREAS = {"3110131", "3120052", "3110134", "3110137", "3130071"}
TARGETS = [
    ("GANGNAM", "강남", "OUT"), ("JAMSIL", "잠실", "OUT"),
    ("HONGDAE", "홍대입구", "IN"), ("EULJIRO", "을지로입구", "IN"),
    ("WANGSIMNI", "왕십리", "IN"), ("SINSEOL", "신설동", "DOWN"),
    ("KONKUK", "건대입구", "OUT"), ("SINDORIM", "신도림", "OUT"),
]


def dump(name, data):
    OUT.mkdir(exist_ok=True)
    path = OUT / name
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def rows(archive):
    with ZipFile(SRC / "original" / f"OA-{archive}.zip") as z:
        if len(z.infolist()) != 1 or z.infolist()[0].file_size > 256_000_000:
            raise ValueError("Unexpected Seoul archive")
        with z.open(z.infolist()[0]) as raw:
            yield from csv.DictReader(io.TextIOWrapper(raw, encoding="cp949", newline=""))


def sales():
    total = defaultdict(lambda: [0, 0, 0, 0])
    names = {}
    counts = {}
    for archive in (15572, 22175):
        count = 0
        for r in rows(archive):
            if r["기준_년분기_코드"] not in {"20251", "20252", "20253", "20254"}:
                raise ValueError("Wrong year")
            count += 1
            area = "SEOUL" if archive == 22175 else r["상권_코드"]
            if area not in AREAS and area != "SEOUL":
                continue
            names[area] = r.get("상권_코드_명", "서울 전체")
            for key in ("전체", r["서비스_업종_코드_명"]):
                vals = total[area, key]
                vals[0] += int(r["시간대_17~21_매출_금액"])
                vals[1] += int(r["시간대_21~24_매출_금액"])
                # The 2025 extracts name the final transaction-count band "건수~24".
                vals[2] += int(r["시간대_건수~24_매출_건수"])
                vals[3] += 1
        counts[f"OA-{archive}"] = count
    data = {}
    for (code, category), (early, late, txns, n) in sorted(total.items()):
        area = data.setdefault(code, {"label": names[code], "categories": {}})
        area["categories"][category] = {
            "won_17_21": early, "won_21_24": late, "txns_21_24": txns, "rows": n,
            "hourly_index": round(400 * late / (3 * early), 2) if early else None,
            "avg_ticket": round(late / txns) if txns else None,
        }
    if counts != {"OA-15572": 85732, "OA-22175": 67113} or len(data) != 6:
        raise ValueError(f"Coverage changed: {counts}")
    if total["3110131", "전체"][:2] != [63591421615, 6211303458]:
        raise ValueError("Sales do not match the submitted aggregate")
    if total["SEOUL", "전체"][:3] != [27094921830333, 7698672715765, 277345279]:
        raise ValueError("City benchmark drift")
    print("sales", counts, {k: v["hourly_index"] for k, v in data["3110131"]["categories"].items()
                            if k in ("전체", "커피-음료", "호프-간이주점")})
    dump("sales.json", {"period": "2025-01-01 ~ 2025-12-31", "collected": "2026-12-15",
                         "rows": counts, "areas": data})


def seconds(value):
    h, m, s = map(int, value.split(":"))
    return h * 3600 + m * 60 + s


def trips():
    by_train = defaultdict(list)
    count = 0
    with (SRC / "train" / "metro.csv").open(encoding="cp949", newline="") as f:
        for r in csv.DictReader(f):
            count += 1
            if r["호선"] not in {"2", "7"}:
                continue
            arr, dep = r["열차도착시간"], r["열차출발시간"]
            if not (arr or dep) or seconds(dep or arr) < 20 * 3600:
                continue
            key = tuple(r[k] for k in ("주중주말", "호선", "방향", "열차코드", "출발역", "도착역"))
            by_train[key].append((r["역사명"], arr, dep, int(r["고유번호"])))
    journeys = defaultdict(list)
    for (day, line, direction, train, _origin, terminal), stops in by_train.items():
        start = "성수" if line == "2" else "건대입구"
        for station, _, dep, seq in stops:
            if station != start or not dep:
                continue
            for dest, arr, _, last in stops:
                if not arr or seconds(arr) <= seconds(dep) or seconds(arr) - seconds(dep) > 3600:
                    continue
                journeys[day, line, direction, dest].append({
                    "from": station, "to": dest, "train": train, "terminal": terminal,
                    "depart": dep, "arrive": arr, "row_ids": [seq, last],
                })
    result = {}
    for day in ("DAY", "SAT", "END"):
        routes = {}
        for name, dest, direction in TARGETS:
            all_options = sorted(journeys[day, "2", direction, dest], key=lambda row: row["depart"])
            if not all_options:
                raise ValueError(f"No trip to {dest}/{day}")
            routes[name] = {"to": dest, "rail": "2", "legs": [all_options[-1]],
                            "previous": all_options[-2]["depart"]}
        inbound = journeys[day, "2", "OUT", "건대입구"]
        onward = journeys[day, "7", "DOWN", "강남구청"]
        # The 10-minute interchange is an explicit design allowance, not a measured walking time.
        compatible = [(a, b) for a in inbound for b in onward
                      if seconds(b["depart"]) >= seconds(a["arrive"]) + 600]
        first, second = max(compatible, key=lambda legs: (legs[0]["depart"], -seconds(legs[1]["depart"])))
        routes["KONKUK_L7"] = {"to": "강남구청", "rail": "2 → 7",
                               "legs": [first, second], "transfer_allowance_min": 10}
        result[day] = routes
    if count != 423107 or result["DAY"]["GANGNAM"]["legs"][0]["row_ids"] != [102339, 117764]:
        raise ValueError(f"Schedule drift: {count} rows")
    for day, rr in result.items():
        print(day, [(k, v["legs"][0]["depart"], v["legs"][0]["train"]) for k, v in rr.items()])
    dump("trains.json", {"as_of": "2026-09-01", "collected": "2026-12-15", "rows": count,
                         "origin": "성수", "days": result})


def xlsx_rows(file, sheet=1):
    ns = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with ZipFile(SRC / file) as z:
        strings = ["".join(node.itertext()) for node in ElementTree.fromstring(z.read("xl/sharedStrings.xml"))]
        with z.open(f"xl/worksheets/sheet{sheet}.xml") as doc:
            for _, row in ElementTree.iterparse(doc, events=("end",)):
                if row.tag != ns + "row":
                    continue
                fields = {}
                for cell in row.findall(ns + "c"):
                    v = cell.findtext(ns + "v", "")
                    fields[cell.get("r").rstrip("0123456789")] = strings[int(v)] if cell.get("t") == "s" else v
                yield fields
                row.clear()


def bus_and_places():
    stops = [row for row in xlsx_rows("bus-files/OA-1095.xlsx") if row.get("B") == "N62"]
    service = [row for row in xlsx_rows("bus-files/OA-15066.xlsx") if row.get("B") == "N62"]
    pairs = {row["E"]: row for row in stops if row.get("F", "").startswith("성수역")}
    if set(pairs) != {"04253", "04240"} or not service:
        raise ValueError("Bus stop IDs or service changed")
    for src in (21778, 22385):
        places = [r for r in xlsx_rows(f"original/OA-{src}.xlsx") if r.get("D") == "성수카페거리"]
        if len(places) != 1 or places[0]["C"] != "POI068":
            raise ValueError("Ambiguous POI")
    bus = {"line": "N62", "route_id": stops[0]["A"], "as_of": "2026-11-02",
           "collected": "2026-12-15", "stop_count": len(stops),
           "depot_first": service[0]["L"], "depot_last": service[0]["M"],
           "stops": [{"ars": key, "name": row["F"], "stop_seq": int(row["C"]),
                      "towards": "면목동" if key == "04253" else "양천",
                      "station_last": None} for key, row in pairs.items()]}
    dump("bus.json", bus)
    print("bus", bus)


def population():
    with (LEGACY / "06_district_25gu_pop_vs_spend_mismatch.csv").open(encoding="utf-8-sig",newline="") as f:
        district = list(csv.DictReader(f))
    outside = sum(float(r["forn_22_avg"]) for r in district if r["is_core3"] == "False")
    overall = sum(float(r["forn_22_avg"]) for r in district)
    if len(district) != 25:
        raise ValueError("Districts omitted")
    dump("population.json", {"source": "OA-23018", "period": "2026-11", "outside_core_avg": round(outside),
                              "total_avg": round(overall), "share_pct": round(100 * outside / overall, 2),
                              "districts": {r["gu_nm"]: round(float(r["forn_22_avg"])) for r in district}})
    forecast = json.loads((SRC / "observed" / "friday.json").read_text(encoding="utf-8"))
    if (forecast["place"], forecast["date"], forecast["weather"], len(forecast["levels"])) != (
            "성수카페거리", "20261218", "맑음", 6):
        raise ValueError("Forecast metadata changed")
    forecast["hours"] = [8, 11, 14, 17, 20, 23]
    dump("forecast.json", forecast)


if __name__ == "__main__":
    for name, wanted in FILES.items():
        with (SRC / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != wanted:
                raise ValueError(f"Unexpected data version: {name}")
    sales()
    trips()
    bus_and_places()
    population()
    dump("checksums.json", FILES)
