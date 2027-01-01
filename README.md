<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/brand/hero-dark.svg">
  <img src=".github/brand/hero-light.svg" alt="나이트 릴레이. 다음 가게에 빈자리를 묻고, 거절되면 그다음 가게로. 밤 골목에 가게 세 곳이 나란히 있고 문의가 가게에서 가게로 옮겨 감. 앞의 두 가게는 창이 꺼진 채 지나가고 세 번째 가게 창에만 호박색 불이 켜짐." width="100%">
</picture>

# 나이트 릴레이

[![test](https://github.com/wndi1130-dot/night-relay/actions/workflows/test.yml/badge.svg)](https://github.com/wndi1130-dot/night-relay/actions/workflows/test.yml)

밥을 다 먹고 나면 다음 가게에 지금 앉을 자리가 있는지 알기 어려움. 그래서 계산대 영수증의 QR 하나로 가까운 가게에 차례로 자리를 묻게 만들었음. 거절되면 손님이 다시 누르지 않아도 다음 가게로 넘어가고, 수락되면 그 테이블을 15분 동안 잡아 둠.

2026 서울 야간경제 활성화 해커톤(서울특별시·서울경제진흥원)에서 최우수상을 받았음(2026년 12월 19일, 본선 주제 01 골목 연결). 2026년 12월에 혼자 AI 코딩 도구를 써서 만들었음.

가게 16곳과 결제는 전부 가상이고 개인정보는 받지 않음. 실제 점포, 카드 결제, 택시 배차와도 연결돼 있지 않음.

[바로 써 보기](https://night-relay-893737404072.asia-northeast3.run.app) (로그인 없음) · [기획서](06_본선_실전/01_본선_기획서.md) · [구조와 검증 결과](06_본선_실전/05_기술과_검증.md) · [데이터와 출처](06_본선_실전/06_데이터와_출처.md) · [English](README.en.md)

![손님 화면에 약도와 입장 번호가 열리고, 점주 화면이 번호를 기다리는 모습](docs/demo.jpg)

## 1분 따라 하기

1. 손님 화면에서 **카페**를 고르고 ‘릴레이 시작’을 누름. 물어볼 가게 세 곳이 버튼 위에 먼저 뜸.
2. 점주 화면에 문의가 오면 ‘지금은 어려워요’를 누름. 누르지 않고 20초 그냥 둬도 됨.
3. 다음 가게로 새 문의가 알아서 넘어감. 거기서 ‘받을게요’를 누름.
4. 손님 화면에 약도와 여섯 자리 번호가 뜸. 이 번호를 점주 화면에 넣으면 입장과 모의 결제가 기록됨.

막차 편(토요일 22:25)에서 귀가역을 고르면 막차를 놓치게 되는 가게는 목록에서 빠짐. 노트북에 뜬 QR이나 폰의 ‘QR 띄우기’를 다른 폰으로 찍으면 찍은 폰이 손님이 되고, 원래 화면은 점주 화면이 됨.

방문자마다 시연 방이 따로 열리고, 25분 동안 안 쓰면 지워짐.

## 자리를 묻는 규칙

```mermaid
flowchart LR
  Q[영수증 QR] --> S1[가게 1]
  S1 -->|거절·무응답| S2[가게 2]
  S2 -->|거절·무응답| S3[가게 3]
  S1 & S2 & S3 -->|수락| H[테이블 15분 확보와 입장 번호]
```

- 가까운 가게부터 최대 세 곳에 한 곳씩 차례로 물음. 두 곳을 한꺼번에 잡지 않음.
- 거절하면 바로, 답이 없으면 20초나 1분 뒤에 다음 가게로 넘어감.
- 다음 후보는 종류와 음료 조건이 같고, 1인 예상가가 더 오르지 않고, 걷는 시간이 3분 넘게 늘지 않는 가게 중에서 고름.
- 점주가 수락하면 그 테이블 하나를 15분 동안 잡아 둠.
- 배정은 서버에 정해 둔 규칙으로 함. 생성형 AI는 부르지 않음.

## 가져다 쓴 서울 열린데이터

| 자료 | 쓰는 곳 |
|---|---|
| 서울시 상권분석서비스 추정매출 [OA-15572](https://data.seoul.go.kr/dataList/OA-15572/S/1/datasetView.do), [OA-22175](https://data.seoul.go.kr/dataList/OA-22175/S/1/datasetView.do) (2025년 1~4분기) | 성수 시간대별 매출 비교, 시장 규모 |
| 서울 실시간 도시데이터 [OA-21778](https://data.seoul.go.kr/dataList/OA-21778/S/1/datasetView.do) (2026년 12월 15일 관측) | 붐비거나 자료가 오래되면 문의를 멈춤 |
| 서울시 실시간 지하철 도착 정보 | 성수역 다음 열차 |
| 버스 정류소 [OA-1095](https://data.seoul.go.kr/dataList/OA-1095/S/1/datasetView.do), [OA-15066](https://data.seoul.go.kr/dataList/OA-15066/S/1/datasetView.do) (2026년 11월 2일 기준) | 심야버스 N62 정류소 안내 |
| 단기체류 외국인 생활인구 [OA-23018](https://data.seoul.go.kr/dataList/OA-23018/S/1/datasetView.do) (2026년 11월) | 네 언어를 지원하는 이유 |

막차 시각은 서울교통공사 열차 운행 시각표(2026년 9월 1일 기준), 대중교통 경로는 TMAP, 지도는 OpenStreetMap 기여자 자료(ODbL)를 썼음. 언제 모았고 어떻게 가공했고 어디까지 해석하면 되는지는 [데이터와 출처](06_본선_실전/06_데이터와_출처.md)에 적어 두었음.

## 직접 돌리는 법

**공개 시연판과 같은 서버** (리눅스, Docker)

```bash
docker build -t night-relay .
docker run -p 8080:8080 -e PUBLIC_URL=http://localhost:8080 night-relay
```

이미지를 만들 때 `app/tests`의 주요 시험 파일 네 개를 먼저 돌리고, 하나라도 실패하면 이미지가 안 생김. `SEOUL_SUBWAY_KEY`와 `TMAP_APP_KEY`를 환경 변수로 넣으면 실시간 지하철과 길찾기가 켜짐. 키가 없으면 정규 시간표와 지도 앱 연결로 대신함.

**발표용 노트북** (Windows, Python 3.13)

```powershell
py -3.13 -m venv app/.venv
& '.\app\.venv\Scripts\python.exe' -m pip install -r '.\app\requirements.lock'
& '.\01_바로실행.cmd'
```

휴대폰은 `02_휴대폰연결.cmd`(같은 사설망)나 `02_휴대폰연결_인터넷.cmd`(LTE, Tailscale Funnel 필요)로 붙임. 자동 시험은 `03_작동확인.cmd`로 돌림. 연결 옵션과 장애가 났을 때 되살리는 법은 [실행 옵션](app/README.md)에 정리했음.

## 아직 확인하지 않은 것

실제 점포가 얼마나 답해 주는지, POS 연동, 실제 카드 결제는 아직 시험하지 않았음. 성수에서 4주 동안 실증할 때 잴 항목으로 남겨 두었음.

## 더 보기

- [폴더 구조](docs/structure.md): 코드가 어디 있고 각각 무슨 일을 하는지
- [실행 옵션](app/README.md): 휴대폰 연결, 장애 복구, 브라우저 계측
- [기획서](06_본선_실전/01_본선_기획서.md), [구조와 검증 결과](06_본선_실전/05_기술과_검증.md), [데이터와 출처](06_본선_실전/06_데이터와_출처.md)

## 라이선스

코드는 [MIT 라이선스](LICENSE)를 따름. 가져다 쓴 공공데이터와 지도는 각 출처의 조건을 따름. 글꼴 Pretendard는 SIL OFL 1.1을 따름([고지](app/static/Font-License.txt)).

<sub>[귀제비](https://wndi1130-dot.github.io/)가 만들었음</sub>
