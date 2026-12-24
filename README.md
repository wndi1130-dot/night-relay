# 나이트 릴레이

> **In English.** After dinner in Seoul, you scan the code on your receipt and ask the next bar or café for a free table. If the answer is no, the request moves on to the next place by itself. If it is yes, the table is held for 15 minutes and you get a number and a walking map.
>
> **Try it:** https://night-relay-893737404072.asia-northeast3.run.app (no login). The start page is in Korean. Scan its QR code with a phone: the phone becomes the guest and follows its own language (English, Korean, Japanese or Chinese), and the page you came from becomes the owner's screen.
>
> - All shops and payments are invented. No personal data is asked for.
> - Tables are assigned by fixed rules on the server. The app does not call a generative AI model.
> - Built by one person in December 2026 with AI coding tools, for the 2026 Seoul night economy hackathon.
> - The tests are in `app/tests`. The public version is only built if the core tests pass.

식사를 마친 일행이 계산대 영수증의 QR로 다음 가게의 지금 앉을 자리를 묻는 서비스입니다. 거절되면 손님이 다시 누르지 않아도 다음 가게로 넘어갑니다.

**바로 써 보기: https://night-relay-893737404072.asia-northeast3.run.app** (로그인 없음)

2026 서울 야간경제 활성화 해커톤 본선 · 주제 01 골목 연결 · 귀제비

![손님 화면에 약도와 입장 번호가 열리고, 점주 화면이 번호를 기다리는 모습](docs/demo.jpg)

## 1분 따라 하기

1. 손님 화면에서 **카페**를 누르고 **릴레이 시작**을 누릅니다. 물어볼 가게 세 곳이 버튼 위에 먼저 보입니다.
2. 점주 화면에 문의가 오면 **지금은 어려워요**를 누릅니다. 20초 동안 답하지 않아도 됩니다.
3. 다음 가게에 새 문의가 저절로 도착합니다. **받을게요**를 누릅니다.
4. 손님 화면에 약도와 여섯 자리 번호가 열립니다. 그 번호를 점주 화면에 넣어 입장과 모의 결제를 기록합니다.

**막차 편**(토요일 22:25)에서는 귀가역을 고르면 막차를 놓칠 가게가 목록에서 빠집니다. 노트북에 보이는 QR이나 폰의 **QR 띄우기**를 다른 폰으로 찍으면, 찍은 폰이 손님이 되고 원래 화면이 점주가 됩니다.

방문자마다 시연 방이 따로 열립니다. 방은 25분 동안 쓰지 않으면 지워집니다. 가게 16곳과 결제는 모두 가상이며 개인정보를 받지 않습니다.

## 동작 규칙

- 가까운 순서로 최대 세 곳에 한 번에 한 곳씩 묻습니다. 두 곳을 동시에 잡지 않습니다.
- 거절은 즉시, 무응답은 20초 또는 1분 뒤에 다음 가게로 넘어갑니다.
- 다음 후보는 종류와 음료 조건이 같고, 1인 예상가가 오르지 않고, 도보가 3분 넘게 늘지 않는 가게입니다.
- 점주가 수락한 한 테이블을 15분 동안 잡아 둡니다.
- 배정은 서버 규칙으로 처리합니다. 생성형 AI를 호출하지 않습니다.

## 서울 열린데이터 활용

| 자료 | 쓰는 곳 |
|---|---|
| 서울시 상권분석서비스 추정매출 [OA-15572](https://data.seoul.go.kr/dataList/OA-15572/S/1/datasetView.do), [OA-22175](https://data.seoul.go.kr/dataList/OA-22175/S/1/datasetView.do) (2025년 1~4분기) | 성수의 시간대별 매출 비교와 시장 규모 |
| 서울 실시간 도시데이터 [OA-21778](https://data.seoul.go.kr/dataList/OA-21778/S/1/datasetView.do) (2026년 12월 15일 관측) | 혼잡과 자료 시각에 따른 문의 중지 |
| 서울시 실시간 지하철 도착 정보 | 성수역 다음 열차 |
| 버스 정류소 [OA-1095](https://data.seoul.go.kr/dataList/OA-1095/S/1/datasetView.do), [OA-15066](https://data.seoul.go.kr/dataList/OA-15066/S/1/datasetView.do) (2026년 11월 2일 기준) | 심야버스 N62 정류소 안내 |
| 단기체류 외국인 생활인구 [OA-23018](https://data.seoul.go.kr/dataList/OA-23018/S/1/datasetView.do) (2026년 11월) | 네 언어 지원의 배경 |

막차는 서울교통공사 열차 운행 시각표(2026년 9월 1일 기준), 대중교통 경로는 TMAP, 지도는 OpenStreetMap 기여자의 자료(ODbL)입니다. 수집 기간, 가공 방식과 해석 범위는 [데이터와 출처](06_본선_실전/06_데이터와_출처.md)에 적었습니다.

## 실행

**공개 시연판과 같은 서버** (리눅스, Docker)

```bash
docker build -t night-relay .
docker run -p 8080:8080 -e PUBLIC_URL=http://localhost:8080 night-relay
```

이미지를 만드는 동안 자동 시험을 먼저 돌립니다. 시험이 실패하면 이미지가 생기지 않습니다. `SEOUL_SUBWAY_KEY`와 `TMAP_APP_KEY`를 환경 변수로 넣으면 실시간 지하철과 길찾기가 켜집니다. 키가 없으면 정규 시간표와 지도 앱 연결로 대신합니다.

**발표용 노트북** (Windows, Python 3.13)

```powershell
py -3.13 -m venv app/.venv
& '.\app\.venv\Scripts\python.exe' -m pip install -r '.\app\requirements.lock'
& '.\01_바로실행.cmd'
```

휴대폰은 `02_휴대폰연결.cmd`(같은 사설망) 또는 `02_휴대폰연결_인터넷.cmd`(LTE, Tailscale Funnel 필요)로 연결합니다. 자동 시험은 `03_작동확인.cmd`입니다.

## 구조

| 위치 | 맡은 일 |
|---|---|
| `app/engine` | 릴레이, 영수증, 결제 장부 규칙 (SQLite 한 트랜잭션) |
| `app/native/policy.rs` | 막차 여유와 대체 조건 계산 (Rust, Windows용. 리눅스는 같은 계산의 Python) |
| `app/services` | 실시간 교통, 길찾기, 서울 도시데이터 |
| `app/static`, `app/templates` | 손님·점주·발표 화면 |
| `app/lounge.py`, `app/static/tour.*` | 공개 시연판의 방문자별 방과 안내 |
| `app/tests` | 자동 시험 |

자세한 내용은 [기획서](06_본선_실전/01_본선_기획서.md), [구조와 검증 결과](06_본선_실전/05_기술과_검증.md), [실행 옵션](app/README.md)에 있습니다.

## 아직 확인하지 않은 것

실제 점포의 응답률, POS 연동, 실제 카드 결제는 시험하지 않았습니다. 성수 4주 실증에서 잴 항목으로 남겼습니다.

글꼴 Pretendard는 SIL OFL 1.1을 따릅니다([고지](app/static/Font-License.txt)).
