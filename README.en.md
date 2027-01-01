<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/brand/hero-dark.svg">
  <img src=".github/brand/hero-light.svg" alt="Night Relay (나이트 릴레이). Ask the next place for a free table, and if it says no, move on to the one after. Three shops stand side by side on a night street and a request passes from shop to shop. The first two windows stay dark and only the third one lights up amber." width="100%">
</picture>

# Night Relay

[![test](https://github.com/wndi1130-dot/night-relay/actions/workflows/test.yml/badge.svg)](https://github.com/wndi1130-dot/night-relay/actions/workflows/test.yml)

After dinner it's hard to tell whether the next bar or café has a table free right now. I built Night Relay so the QR code on your receipt asks nearby places for you, one at a time. If a place says no, the request moves on by itself and the guest doesn't have to tap again. If a place says yes, it holds the table for 15 minutes and you get a number and a walking map.

It won First Prize (최우수상) at the 2026 Seoul Night Economy Hackathon (서울 야간경제 활성화 해커톤), hosted by the Seoul Metropolitan Government and the Seoul Business Agency (서울경제진흥원), on 19 December 2026, in final-round track 01, connecting alleys (골목 연결). I built it alone in December 2026 with AI coding tools.

All 16 shops and every payment are made up, and the app doesn't ask for personal data. It isn't connected to real shops, card payments or taxi dispatch.

[Try it](https://night-relay-893737404072.asia-northeast3.run.app) (no login) · [Plan](06_본선_실전/01_본선_기획서.md) · [Design and test results](06_본선_실전/05_기술과_검증.md) · [Data and sources](06_본선_실전/06_데이터와_출처.md) · [한국어](README.md)

The linked documents are in Korean.

![The guest screen shows a walking map and an entry number while the owner screen waits for that number](docs/demo.jpg)

## Try it in a minute

The demo's start page is in Korean. Scan its QR code with a phone and the phone becomes the guest, following its own language (English, Korean, Japanese or Chinese). The page you came from turns into the owner's screen.

1. On the guest screen, pick **카페** (café) and tap ‘릴레이 시작’ (start relay). The three places it will ask show up above the button first.
2. When a request reaches the owner screen, tap ‘지금은 어려워요’ (not right now). Leaving it unanswered for 20 seconds works too.
3. A new request arrives at the next place on its own. Tap ‘받을게요’ (I'll take it).
4. The guest screen opens a walking map and a six-digit number. Type that number into the owner screen to record entry and a mock payment.

In the last-train scenario (막차 편, Saturday 22:25), pick the station you're going home to and any place that would make you miss the last train drops off the list. You can also scan the QR on the laptop, or the one a phone shows under ‘QR 띄우기’ (show QR), with another phone. The phone that scanned becomes the guest and the original screen becomes the owner.

Every visitor gets a separate demo room. A room is deleted after 25 minutes without use.

## How it asks for a table

```mermaid
flowchart LR
  Q[Receipt QR] --> S1[Place 1]
  S1 -->|no / no answer| S2[Place 2]
  S2 -->|no / no answer| S3[Place 3]
  S1 & S2 & S3 -->|yes| H[Table held 15 min, entry number]
```

- It asks up to three places, nearest first, one at a time. It never holds two tables at once.
- A refusal moves on right away. No answer moves on after 20 seconds or 1 minute.
- The next candidate must be the same kind of place with the same drink options, must not cost more per person, and must not add more than 3 minutes of walking.
- When an owner says yes, that one table is held for 15 minutes.
- Fixed rules on the server pick the places. The app doesn't call a generative AI model.

## Seoul open data I used

| Data | What it's for |
|---|---|
| Seoul commercial district analysis, estimated sales [OA-15572](https://data.seoul.go.kr/dataList/OA-15572/S/1/datasetView.do), [OA-22175](https://data.seoul.go.kr/dataList/OA-22175/S/1/datasetView.do) (Q1–Q4 2025) | Comparing Seongsu sales by time of day, and market size |
| Seoul real-time city data [OA-21778](https://data.seoul.go.kr/dataList/OA-21778/S/1/datasetView.do) (observed 15 December 2026) | Pausing requests when it's crowded or the data is stale |
| Seoul real-time subway arrivals | Next train at Seongsu Station |
| Bus stops [OA-1095](https://data.seoul.go.kr/dataList/OA-1095/S/1/datasetView.do), [OA-15066](https://data.seoul.go.kr/dataList/OA-15066/S/1/datasetView.do) (as of 2 November 2026) | Stops for the N62 night bus |
| Short-stay foreign visitor population [OA-23018](https://data.seoul.go.kr/dataList/OA-23018/S/1/datasetView.do) (November 2026) | Why the guest screen speaks four languages |

Last-train times come from the Seoul Metro timetable (as of 1 September 2026), transit routes from TMAP, and maps from OpenStreetMap contributors (ODbL). When the data was collected, how it was processed and how far you can read into it are written up in [Data and sources](06_본선_실전/06_데이터와_출처.md).

## Running it yourself

**Same server as the public demo** (Linux, Docker)

```bash
docker build -t night-relay .
docker run -p 8080:8080 -e PUBLIC_URL=http://localhost:8080 night-relay
```

Building the image first runs four of the main test files in `app/tests`, and if any of them fails, no image is made. Set `SEOUL_SUBWAY_KEY` and `TMAP_APP_KEY` as environment variables to turn on live subway arrivals and route search. Without them it falls back to the regular timetable and a link to a map app.

**Presentation laptop** (Windows, Python 3.13)

```powershell
py -3.13 -m venv app/.venv
& '.\app\.venv\Scripts\python.exe' -m pip install -r '.\app\requirements.lock'
& '.\01_바로실행.cmd'
```

Connect phones with `02_휴대폰연결.cmd` (same private network) or `02_휴대폰연결_인터넷.cmd` (LTE, needs Tailscale Funnel). `03_작동확인.cmd` runs the automated tests. Connection options and how to recover when something breaks are in [Run options](app/README.md).

## What I haven't tested yet

I haven't tested how often real shops answer, POS integration or real card payments. Those are left to measure in a four-week pilot in Seongsu.

## More

- [Folder layout](docs/structure.md): where the code lives and what each part does
- [Run options](app/README.md): connecting phones, recovering from failures, browser measurements
- [Plan](06_본선_실전/01_본선_기획서.md), [Design and test results](06_본선_실전/05_기술과_검증.md), [Data and sources](06_본선_실전/06_데이터와_출처.md)

## License

The code is under the [MIT License](LICENSE). The public data and maps keep their sources' terms. The Pretendard font is under SIL OFL 1.1 ([notice](app/static/Font-License.txt)).

<sub>Made by [Gwijebi](https://wndi1130-dot.github.io/).</sub>
