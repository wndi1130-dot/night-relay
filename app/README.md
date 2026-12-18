# 나이트 릴레이 · 성수 영수증 에이전트

식당에서 결제를 마친 손님이 영수증을 찍고 다음 가게에 자리를 문의합니다. 점주가 수락하면 15분 입장 번호와 걷는 길이 열립니다. 앱은 실제 점포, 카드 결제, 택시 배차에 연결되어 있지 않습니다. 시연은 개인 사설망이나, 시연하는 동안만 여는 인터넷 주소로 진행하세요.

## 실행

상위 폴더의 `01_바로실행.cmd`는 노트북 한 대에서, `02_휴대폰연결.cmd`는 같은 사설망에서도 작동합니다. 자동 선택으로 다른 망이 잡히면 `02_휴대폰연결_주소선택.cmd`를 사용합니다. `02_휴대폰연결_인터넷.cmd`는 Tailscale Funnel로 LTE 폰까지 연결하고, 열 수 없으면 사설망 방식으로 바뀝니다. `03_작동확인.cmd`는 별도 임시 DB로 자동 시험만 실행합니다. Windows x64 실행본에는 Python 3.13과 의존 패키지를 포함합니다. Chrome 또는 Edge와 폰의 기본 브라우저로 엽니다. 시연에 웹폰트 CDN·외부 AI·인증키가 필요하지 않습니다.

아래는 프로젝트 최상위 폴더에서 쓰는 PowerShell 명령입니다. 개발본은 app 안에 가상환경이 있고, 포장본은 runtime 안에 실행 환경이 있습니다.

```powershell
$py = if (Test-Path -LiteralPath '.\runtime\python.exe') { '.\runtime\python.exe' } else { '.\app\.venv\Scripts\python.exe' }
& $py -B -X utf8 -m app.launch
```

폰을 연결할 때는 이전 실행 창을 Ctrl+C로 닫고 아래에서 한 가지를 고릅니다. 자동으로 잘못된 가상 어댑터나 유선망을 고른다면 예시 IP를 노트북의 실제 사설 IPv4로 바꿉니다. `--address`는 10/8, 172.16/12, 192.168/16 범위 전용입니다.

```powershell
& $py -B -X utf8 -m app.launch --phone --internet
& $py -B -X utf8 -m app.launch --phone
& $py -B -X utf8 -m app.launch --phone --choose
& $py -B -X utf8 -m app.launch --phone --address 192.168.1.7
```

브라우저가 열리지 않으면 창에 나온 127.0.0.1의 `/show` 주소를 노트북에서 엽니다. 폰에는 노트북의 영수증 QR과 점주 연결 QR을 사용합니다. 손님 첫 문의 기한은 15분, 점주 연결 코드는 3분 일회용입니다. 점주 접속은 4시간입니다. 각 가상의 2인석은 첫 접수대가 연결된 때부터 1시간씩 엽니다. 마지막 30초 미만엔 신규 문의를 받지 않습니다. 빈자리는 직접 다시 열며 재접속으로 타이머를 연장하지 않습니다. 전용 사설망도 암호화·상용 인증을 대신하지 않습니다.

`--internet`은 터널 전용 포트를 127.0.0.1에 따로 엽니다. 앱은 그 포트로 들어온 요청에 손님·점주 화면과 해당 API만 허용합니다. 방문자가 Host 헤더를 127.0.0.1로 바꿔 보내도 발표자 권한을 얻지 못합니다. 실행 창이 닫히거나 강제 종료되면 443 주소도 함께 닫힙니다. 시연이 끝나면 창을 닫으세요.

### 화면과 책임

| 경로·파일 | 용도 |
|---|---|
| `/show` · templates/show.html · static/show.js, show.css | 모의 결제와 일회용 영수증, 진행 건 복구, 점주 연결과 해제, 다음 시연, 관측 자료 재생, 팀별 CSV |
| `/s/{값}` · templates/slip.html · static/slip.js, slip.css, words.js, figures.js | 영수증 손님. 인원 1~2명, 4개 메뉴, 한·영·일·중, 조건부 두 번째 문의, 약도와 번호 저장 |
| `/counter` · templates/counter.html · static/counter.js, counter.css | 접수, 소리, 수락·거절·철회, 입장·결제·퇴점, 최근 12건 환불. 폰에서 맡은 가게만 조회·변경 |
| `receipt_routes.py`, `engine/receipt.py` | 발급 이벤트 재처리, 브라우저 귀속, 점주 권한, 동의한 한 곳으로 무응답 전환 |
| `catalog.py`, `engine/allocator.py`, `engine/relay.py` | 가상 점포, 시간표, 자리 수와 영업·정숙 조건, 입장과 취소 |
| `native/policy.rs`, `engine/policy.py` | 가격·보행·음료와 막차 여유 검사. Windows DLL과 WASM은 한 소스에서 빌드 |
| `db.py`, `main.py`, `engine/ledger.py` | SQLite WAL, 트랜잭션, 변경 신호, 모의 결제·환불과 원장 |
| `static/atlas.js`, `atlas.json`, `city.json`, `times.json` | 성수 교차로와 9개 역의 로컬 안내. 외부 길찾기는 사용자가 직접 엽니다. |
| `/ops`, `/ops/ledger`, `/ops/pilot`, `/ops/cards` | 노트북에서 예선 모형과 원장을 확인합니다. `/ops`와 인쇄 카드에는 아직 문의하지 않은 유효한 본선 영수증만 표시합니다. 폰에서는 예선 `/r/`와 이 도구를 열지 않습니다. |
| `native/submit`, `tests/test_booth_browser.py`, `tests/booth-check.js` | Windows 자료 묶음 생성기와 임시 방문을 이용한 실제 브라우저 시험 |

### 장애 복구와 기록

- **메뉴에 가게가 없을 때**　점주 창이 켜져 있는지, 진행 중인 방문이 남았는지 확인합니다. 손님 취소 또는 점주 퇴점 처리 후 `다음 시연`을 누르면 평일 21시 20분, 접수 재개, 새 영수증 발급을 한 번에 실행합니다. 대체 문의를 보내기 직전 1초에도 진행 중인 팀은 건너뛸 수 없습니다.
- **점주 폰이 바뀌었을 때**　노트북에서 모든 점주 폰을 해제하고 새 QR로 연결합니다. 접수 기기가 여럿이면 그중 하나가 살아 있는 동안 접수가 가능합니다. 약속·입장은 서버 상태로 확인합니다.
- **휴대폰이 접속되지 않을 때**　폰이 다른 통신망에 있으면 `02_휴대폰연결_인터넷.cmd`를 엽니다. 사설망 방식이라면 같은 망에 있는지, 기기 간 접속이 허용된 망인지 확인합니다. 10초를 넘으면 노트북의 두 화면이나 90초 영상을 사용합니다. 공용망에 포트를 열거나 방화벽을 전부 끄지 않습니다.
- **갑자기 꺼졌을 때**　같은 폴더, 같은 실행 파일과 같은 네트워크로 다시 켭니다. 창과 휴대폰에서 기존 방문이 돌아올 때까지 신규 발급이나 중복 입력은 하지 않습니다. 점주 화면에서 입장·결제 단계와 금액을 먼저 확인합니다. 주소가 달라지면 이전 QR로 이어갈 수 없으니 노트북 화면이나 영상으로 전환합니다.
- **재시작**　기본 자료는 `app/data/local/demo.db`에 남습니다. `/ops` 초기화와 경합 재현은 시연 거래·연결을 초기화할 수 있습니다. 별도 보존이 필요하면 종료 후 DB를 보관하거나 시험 도구의 CSV를 먼저 저장하세요. 원장·실증 입력·공개 관측은 목적에 따라 별도 관리합니다.
- **스타일 변경**　기존 CSS·JS 파일을 저장하고 브라우저를 새로고침하세요. 서버가 손님 화면에 넣는 파일의 수정 시각과 크기를 확인합니다. 같게 유지되면 서버를 다시 켜고 Ctrl+Shift+R을 누릅니다. 기본은 파란 포스터입니다. `/show?look=night`와 `/show?look=sun`은 비교용이며 영수증 URL에 `art=ink`를 주면 선화를 볼 수 있습니다.
- **시연 회복**　새로고침한 노트북은 같은 거래를 복원합니다. 진행 중이라면 ‘진행 중인 영수증 다시 열기’를 사용합니다. 방문을 먼저 연 손님도 같은 브라우저에서 진행 건으로 돌아갈 수 있습니다. 다른 손님에게 번호를 옮기지 않습니다. 입장 전 매장이 수락을 철회하면 번호·안내가 닫히고 두 번째 가게로 자동 전송하지 않습니다. 점주는 퇴점 후에도 ‘접수 관리’에서 맡은 가게의 최근 12건을 원 단위로 부분·전액 모의 환불할 수 있습니다.
- **자료 시각**　‘한 사람 시연 순서와 조건 바꾸기’에서 같은 12월 15일 21시 자료를 21시 04분 36초와 21시 20분 08초 시점으로 비교합니다. 저장된 자료의 나이로만 제안을 제한합니다. 서버 시계와 30초·15분 기한은 그대로입니다. 입장 이후에는 방문한 곳에서 성수역 쪽으로 걷는 길과 이동 출발지를 다시 계산합니다.
- **기록 보존**　시연이 끝났으면 노트북의 ‘팀별 시연 기록 저장’으로 CSV를 받습니다. 같은 영수증에서 첫 번째와 대체 문의는 한 줄입니다. 입장 번호와 QR, 손님 쿠키, 귀가역을 내보내지 않습니다.

### 현장에서 묶기

Windows 실행본 최상위의 `04_제출본_만들기.cmd`를 실행하면 임시 DB로 시험한 뒤 `제출준비/준비본_0001`부터 빈 번호를 찾습니다. 기획서 PDF, 한영 자막 2분 MP4, 발표용 PDF·PPTX, 코드와 데이터 ZIP을 따로 두고 다섯 파일을 묶은 ZIP과 해시 확인표도 만듭니다. 기존 준비본을 덮어쓰지 않습니다. 실행 중에는 대상을 수정하지 마세요. 업로드와 발표 파일 변환은 하지 않습니다. 기획서와 발표 자료를 바꾸면 PDF도 같은 이름으로 저장하세요.

기존 화면은 파일 경로를 유지해 수정합니다. 새로 공개할 미술 자료는 `app/static/booth/` 바로 아래에 소문자 확장자 png, webp, svg, jpg, jpeg, avif, woff2, css로 넣습니다. 새 JS는 자동 수집하지 않습니다. 원본 사진의 위치 정보, 사용 허락, 폰트 표기를 확인하세요. 그 밖의 파일은 `app/native/submit/source-files.txt`와 최상위 README 목록을 따릅니다. 로컬 DB, 실행 환경과 점주 연결 기록은 보내지 않습니다. 소스 전용 ZIP은 생성기의 Rust 원본을 포함하고 실행 EXE와 발표 원본은 별도입니다.

시험은 표준 설치 위치의 Chrome을 우선하고 없으면 Edge로 임시 창에서 문의·수락·입장·결제·퇴점·다음 영수증을 확인합니다. 둘 다 없으면 이 브라우저 시험이 건너뛰어집니다. 이 경우 손으로 한 번 끝까지 확인하세요. 자료 생성기의 자체 검사는 Rust 환경에서 `cargo test --locked --manifest-path app/native/submit/Cargo.toml`로 실행합니다.

## 다시 시험하기

```powershell
& $py -B -X utf8 -m pytest app/tests -q -p no:cacheprovider
& $py -B -X utf8 -m app.services.experiment 5
```

두 번째 명령은 예선의 가상 실험 재계산입니다. 실증 매출로 해석하지 않습니다. Rust 수정 시에만 `app/native/build.ps1`을 실행합니다. Rust, Windows 링커와 wasm32-unknown-unknown 도구가 필요합니다. 원본 빌드 결과가 이미 포함되어 있습니다.

브라우저 계측은 Node.js와 Playwright, 설치된 Chrome이 있는 개발 환경에서 별도 시험 서버로만 실행합니다. 아래 명령은 Windows PowerShell 두 창에서 씁니다. 서버용 임시 DB를 새로 만들어 진행 중인 발표 기록과 분리합니다. 신뢰할 수 있는 로컬 시험 환경에서 18743이 비어 있는지 확인합니다. 명령 중간에 실행 화면의 실제 포트가 바뀌면 중단하고 새 시험 포트로 맞춥니다. **계측 스크립트는 연결한 시험 서버의 시연 거래를 초기화합니다.**

```powershell
# 첫 번째 창. 위와 같이 $py를 정합니다.
$env:NIGHT_RELAY_DB = Join-Path $env:TEMP ('nr-qa-' + [Guid]::NewGuid().ToString('N') + '.db')
& $py -B -X utf8 -m app.launch --port 18743 --no-browser
```

```powershell
# 두 번째 창
$env:NR_QA = Join-Path $env:TEMP ('nr-measure-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $env:NR_QA
$env:NR_TEST_ORIGIN = 'http://127.0.0.1:18743'
$env:NR_LAB = 'ephemeral'
$env:NR_RUNS = '25'
& node .\app\tools\motion.cjs
& node .\app\tools\latency.cjs latency
& node .\app\tools\low-band.cjs
& node .\app\tools\field.cjs chromium
& node .\app\tools\tabs.cjs chromium
& node .\app\tools\handset.cjs
& node .\app\tools\saved-map.cjs chromium
& node .\app\tools\window-end.cjs chromium
& node .\app\tools\guest-back.cjs
& node .\app\tools\staff-queue.cjs
& node .\app\tools\stream.cjs
& node .\app\tools\burst.cjs
& node .\app\tools\table-load.cjs
```

`field.cjs`는 자료 유효와 만료, 수락 철회, 입장 후 길찾기, 퇴점 뒤 환불, 재접속과 팀별 저장을 확인합니다. `tabs.cjs`는 탭 10개에서 손님 알림을 공유하고 최초 탭을 닫았을 때 다른 탭이 이어받는지 봅니다. 두 도구는 `webkit`, `firefox` 인자도 받습니다. Web Locks와 BroadcastChannel을 쓸 수 없는 환경에서는 직접 연결이나 주기 조회를 사용합니다.

저장 약도는 `saved-map.cjs`로 검사합니다. 연결을 끊은 상태에서 매장 8곳과 언어 4개로 날짜, 시각, 거리, 도착 길의 두 표기, 경로와 주의 문구를 확인합니다. 테스트용 번호와 임의 시각을 넣으며 저장한 이미지를 서버에 보내지 않습니다. Playwright용 브라우저가 있으면 마지막 인자 `chromium` 대신 `webkit` 또는 `firefox`를 지정해 같은 시험을 합니다. Windows의 WebKit으로 실제 iPhone 결과를 단정할 수 없습니다.

입장 시간이 지날 때의 화면은 `window-end.cjs`로 확인합니다. 끊긴 손님 브라우저의 가상 시간만 902초 진행합니다. 번호와 길 안내, 확대한 약도와 취소 확인을 닫은 뒤 매장에서 이미 입장 처리한 경우와 아직 자리를 잡아 둔 경우를 구분해 복구하는지 봅니다. 실제 서버나 기기의 시계, 다른 손님에게 보이는 기한은 바꾸지 않습니다. `saved-map.cjs`와 같은 세 브라우저를 지원합니다.

위 시험은 같은 임시 DB에서 순서대로 진행합니다. 마지막 `table-load.cjs`는 다른 창이 열려 있지 않고 거래가 남지 않은 상태에서만 시작합니다. 직전 시험의 접속 표시가 남으면 사라질 때까지 최대 16초를 기다립니다. 실시간 연결 40개를 유지하며 가상 점포 8곳에 팀 40개를 나눠 세 차례 문의합니다. 새 문의마다 수락 2회, 입장 후 같은 모의 결제 3회를 보내고 기록이 한 건씩 남는지 대조합니다. 이 단계는 시험 거래를 보존하므로 다시 실행할 때는 새 임시 DB와 빈 측정 폴더를 사용합니다.

`handset.cjs`를 실행하기 전 `$env:NR_CONTRAST='1'`을 설정하면 Chrome에서 판독 가능한 글자의 색상 대비를 추가로 보고합니다. `$env:NR_LOOK`은 `print`, `sun`, `night` 중 하나입니다. 세 경우를 비교하려면 출력 폴더를 나눕니다. 배경색 추정과 판독 불가 항목은 실측과 구분합니다. 별도 열차 검증은 `node .\app\tools\verify-times.cjs C:\data\metro.csv`처럼 서울교통공사 2026년 9월 1일 원본 파일을 지정합니다. `app/data/checksums.json`의 SHA-256이 일치해야 합니다. 공개 원본의 경로는 예시입니다.

공개 지도 시각 변환은 Node.js로 `node --test app/tools/observe-clock.test.cjs`를 실행해 확인합니다. 이 시험은 인터넷을 사용하지 않습니다. 인구 시각의 한 자리·두 자리 시, 새벽에 읽은 전날 23시, 날짜 경계, 잘못된 시각을 검사합니다. 조회 시각을 새 관측 시각으로 간주하지 않습니다. 관측 모드에서는 서울 시각을 분 단위로 올림해 18시부터 자정 전까지 신규 문의를 검사합니다. 부스 기본값은 고정된 모의 영업 조건입니다.

개발 환경에서 새로 설치할 때만 `uv venv --python 3.13 app/.venv`와 `uv pip install --python app/.venv/Scripts/python.exe -r app/requirements.lock`을 사용합니다. 공개 지도 관측 갱신은 별도 Node.js·Playwright·Chromium과 네트워크가 있어야 합니다. 포장본에는 이 도구들과 대용량 원자료, 앱 키를 넣지 않았습니다. 기본 동작은 보존한 공개자료와 모의 조건으로 가능합니다. 원자료 재집계는 `app/tools/build_reference.py`의 경로와 원본 해시를 사용합니다. `build_streets.py`, `build_paths.py`, `build_city.py`는 지도 가공용입니다.

[본선 기술 검증](../06_본선_실전/05_기술과_검증.md)과 [공공데이터·오픈 라이선스·AI 사용 기록](../06_본선_실전/06_데이터와_출처.md)을 함께 참고하세요.
