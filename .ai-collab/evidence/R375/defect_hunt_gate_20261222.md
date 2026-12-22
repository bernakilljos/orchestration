# 결함 찾기 — 영역 3 (회귀 게이트·시험 기반·전파/설치·상태줄·관제) · 2026-12-22

- 대상: `C:\pjt\orchestration_v1` (kit) · 기준 HEAD `afd6633e` + 작업본 · 조사 시각 16:40~17:10 (gate112 실행 중 — 무거운 시험 안 돌림)
- 역할: 찾기만 (생산 코드 수정·git add/commit 없음 · 운영 상태 쓰기 없음). 재현은 임시 폴더(`%TEMP%\hunt-*`)와 읽기 전용 조회로만.
- 표기: [확인] = 이번에 직접 실행·조회한 것 · [추정] = 근거 있는 가설 · [미재현] = 코드 근거만
- 재현 스크립트(임시 · 저장소 밖): `C:\Users\ja205\AppData\Local\Temp\claude\s\572871044149\scratchpad\r1.py` · `r2.py` · `neg.bat` · `scan_bat.py`
- 읽은 범위: `gate-isolated.py` 전체(958줄) · `conftest.py` 전체(458줄) · `pre-commit-full-check.sh` 40~223줄 · `install.sh` 대부분 ·
  `independent_verifier.py` 중 regression_gate·perf_gate·지문·예약·직접 시험 판정(약 1,400줄) · `statusline_context.py`·`web-control.py`·`merge-to-target.py`·`contract_tests.py` 는 표적 구간만 (전수 Read 아님 — 아래 «못 본 곳» 참조)

## 1. 결함 표 (확정 15건 + 후보 4건)

| # | 심각도 | 파일:줄 | 증상 | 재현·증거 (부록 번호) | 같은 종류 위치 | 고치는 방향 | 역검증 시험 아이디어 |
|---|---|---|---|---|---|---|---|
| 1 | 높음 | `lib/independent_verifier.py:5180` · `hooks/pre-commit-full-check.sh:71,145` | 한글 등 비ASCII 이름 코드 파일만 스테이징하면 게이트가 `skip`(시험·문법 검사 0), 커밋 훅도 게이트를 요구하지 않음. git 이 이름을 `"\355\225…py"` 로 따옴표·8진수로 내보내 확장자 판정이 실패 | [확인] A-1: `status=skip · changed_code=[]` · 훅 정규식 일치 False · 같은 내용을 ASCII 이름으로 바꾸면 게이트 요구됨 | quotepath 없이 경로 목록을 읽는 곳: iv `114·123·243·265·873·1365·3735·4100·5249·6142` · `gate-isolated.py:715~717` · `contract_tests.py:124` · `merge-to-target.py:488·2443` · 훅 `122` | 경로 목록은 전부 `-c core.quotepath=off` (또는 `-z`) 한 함수로 통일 (이미 `code_fingerprint`·`gate_split` 은 그렇게 함) | 임시 저장소에 `한글모듈.py` 스테이징 → 게이트가 skip 이 아니어야 하고 훅 6번이 게이트를 요구해야 함 (HEAD 판 fail) |
| 2 | 높음 | `lib/independent_verifier.py:4698~4720` (4701 «기준선 갱신») | 성능 검사가 상한(900ms)을 2.7배 넘겨도 «같은 시점 HEAD 보다 느리지 않음» 으로 통과시키고, 그 부하 값(2413.8ms)을 기준선 표본에 넣음. 부하 중 통과가 4번 쌓이면 중앙값 기준선이 부하 값이 되어 실제 느려짐을 못 잡음 | [확인] A-2: gate111 로그 `ms 2413.8 · budget 900 · head_ms 4686 · verdict pass` · 격리 사본 `perf-baseline.json` 표본 끝 `715.3, 2413.8` / `398.9` | 같은 함수의 두 항목 모두 (상태줄 1회 · 도구 호출 직전 검사) | HEAD 비교로 통과한 측정은 기준선 표본에 넣지 않음(판정만 통과) · HEAD 값이 상한의 일정 배수를 넘으면 «부하 중 — 미측정» 으로 분리 | 가짜 항목으로 변경·HEAD 둘 다 느리게 측정 → 통과 뒤 `perf-baseline.json` 표본이 그대로여야 함 |
| 3 | 높음 | `gate-isolated.py:141~149` (248·276·544 같은 조건) · `lib/independent_verifier.py:1105` → `5214~5219`·`5471~5481` | (b) 통과 결과가 HEAD 에 묶여 있어, 게이트 중 문서만 별도 인덱스로 게시해 HEAD 가 움직이면 ① 격리 게이트 재사용·공유가 거짓 ② 일반 게이트는 `env_fp` 에 HEAD 가 들어 있어 통과 결과가 `inputs_changed` 로 버려짐. 코드 지문은 그대로인데 50분 회귀를 다시 돌려야 함 | [확인] A-3: 문서 커밋 전 `reusable True` → 후 `False` · `코드 지문 동일 True` · `_gate_env_fp 동일 False` | `_wait_and_share`(248) · `_passing_result`(544) · `publish_snapshot` 의 조상 검사(641) | HEAD 대신 «HEAD 의 게이트 입력 지문»(= `_gate_input` 파일만의 트리 지문)을 묶음 — 문서만 바뀐 HEAD 이동은 같은 기준선으로 취급. `_publish_locked` 가 이미 쓰는 code_tree 비교와 같은 기준 | 임시 저장소: 통과 결과 기록 → 문서만 커밋 → reusable 이 True, 코드 커밋이면 False |
| 4 | 중 | `lib/independent_verifier.py:5249` | 미스테이징 목록 조회가 실패(None)하면 «수정 없음» 으로 읽어, 스테이징 뒤 고친 파일이 있어도 그대로 시험 진행(시험 대상 ≠ 커밋 내용). 12-21 에 5180 줄은 고쳤는데 같은 함수 69줄 아래는 그대로. `.split()` 이라 공백 든 이름도 못 맞춤 | [확인] A-4: 정상 = `blocked: 스테이징 안 된 수정…kmod.py` · 조회 실패 주입 = 그 차단이 사라짐 · 공백 이름 `{'mod.py','my'}` | `(… or "").split()`·`or ""` 로 실패를 빈 목록으로 읽는 곳: iv `114·123·265·3735·6142` · `gate-isolated.py:715~717`(묶음 계획이 «변경 없음» 이 됨) | 조회 실패는 None 그대로 올려 `blocked`(5183 과 같은 처리) · 목록은 `splitlines()` | `_run_git_in` 이 그 인자에만 None 을 돌려주게 바꿔 `blocked` 사유가 «목록 조회 실패» 인지 확인 |
| 5 | 높음 | `.claude/scripts/claude-auto.bat:184,199` · `codex-auto.bat:283` · `codex-auto-global.bat:221,234` · `gemini-auto.bat:282,309,323` · `gemini-auto-global.bat:167` | (e) 워커 bat 의 필수 검증이 `if errorlevel 1` 형이라 음수 종료 코드(프로세스 충돌 0xC0000005 등)를 통과로 봄 → 검증 스크립트가 죽으면 `VERIFY_PASS=true`·작업 done 처리. 오늘 고친 40곳은 setup 쪽이고 워커 쪽 18곳은 그대로 | [확인] A-5: `neg.bat` — `errorlevel-1 form: treated as SUCCESS rc=-1073741819` / 고친 형은 FAIL 감지 · `scan_bat.py`: 전체 120곳 중 실행 프로그램 바로 뒤 18곳 | setup·install.bat 잔여 75곳은 앞줄이 `where`·`findstr`·`copy`·`pushd`(0/1 만)라 영향 없음 [확인]. 단 `start "" wscript …` 뒤 판정(`05-services.bat:50,60` · `install.bat:345,350,379,385`)은 «띄움 = 기동 성공» 이라 서비스가 바로 죽어도 Started | 오늘 setup 에 쓴 `if not "!errorlevel!"=="0"` 형으로 통일 · wscript 기동은 잠시 뒤 프로세스·heartbeat 로 확인 | `test_setup_negative_rc_20261222.py` 의 대상 목록에 `.claude/scripts/*.bat` 추가 (HEAD 판 fail) |
| 6 | 중 | `statusline_context.py:3112~3118` | (f) 검증 줄 «test N통과 M실패» 가 요약 문장의 **첫** `N passed`·`M failed` 만 읽음. 영향 시험 먼저 + 나머지 전체 + 시간 민감 2회로 나뉜 요약에서 2323통과 1실패로 표시 — 실제 합 4903통과 4실패. 시각도 게이트 **시작** 시각(`at`)이고, 기록이 지금 인덱스와 다른 트리 것인지 표시 없음 | [확인] A-6: 상태줄 실제 출력 `test 2323통과 1실패(12/22 14:46 기록)` · 같은 요약 전체 합 `4903 통과 · 4 실패` · 기록 트리 `1733feef` ≠ 지금 인덱스 `8109cd0f` · 게이트 종료는 16:14 | 요약 문장을 다시 파싱하는 다른 소비자 (web-control `snapshot`, ai-collab 보고) [미확인] | 문장 파싱 대신 결과 파일의 구조 값(실패 목록 수·단계별 run_events) 사용 · 시각은 `gate_timing.finished_at` · 트리가 다르면 «이전 트리 기록» 표시 (값만 바꿈 — 줄 모양은 동결 유지) | 다단계 요약 가짜 결과 파일 → 표시 실패 수 = `failures` 길이 |
| 7 | 중 | `web-control.py:919~925` · `860~862` · `open_control` 955~958 | 관제 서버 재사용 판정이 `/health` 응답뿐이라 코드가 바뀌어도 옛 프로세스를 계속 씀. 오늘 겹침 수정(16:16 저장)이 실행 중 서버에는 적용 안 됨. `/health` 가 `last_hit` 도 갱신해 유휴 종료까지 늦춤 | [확인] A-7: 서버 pid 27924 가동 14,672초(≈12:46 시작) · 파일 수정 16:16:56 → 지금 서버는 수정 전 코드 | `status-push.ps1`·`remote-agent.ps1`(가동 9.7일) · `external-watchdog.py` 도 코드 교체 감지 없음 [추정 · 미확인] | `/health` 에 스크립트 내용 해시·시작 시각을 넣고 다르면 새로 띄움 · `/health` 는 `last_hit` 를 갱신하지 않음 | 가짜 health 가 다른 해시를 돌려주면 `open_control` 이 `_spawn_server` 를 부르는지 |
| 8 | 중 | `web-control.py:818~830` (작업본 수정분) · 화면 `tick` 774·806 | (a) 수정분 잔여 ① `STATE_REUSE_SEC=1.0` 고정인데 계산이 부하 중 3~14초 → 탭이 열려 있는 한 서버가 쉬지 않고 계산(부하 중 부하 추가) ② `fetch` 에 시간 제한이 없어 응답이 안 오면 `busy` 가 안 풀려 갱신이 멈추고 «응답 없음» 도 안 뜸 | [미재현] 코드 근거 (①은 주석의 «snapshot 3~14초» + 3초 주기에서 산술로 도출) | 주기 폴링 전수: `setInterval` 은 kit 전체에서 web-control 1곳뿐 [확인 · grep] · 상태줄 백그라운드 계산(`impact-deps-running` 120초 잠금)은 계산 상한 60초라 겹치지 않음 [확인 · 2265~2320] | 재사용 시간 = max(1초, 직전 계산 시간) · fetch 는 `AbortController` 로 주기보다 긴 상한 | snapshot 을 5초 걸리게 바꾸고 10초 동안 요청 → 계산 횟수 ≤ 2 |
| 9 | 중 | `gate-isolated.py:361~378` | (d) 기본 격리 사본을 재사용하면서 추적 안 되는 상태를 안 치움 → 12-06~12-19 의 시험 잔여(`orca.db`·`auto-continue-s338-*.json`·`dispatch-log-…-guard.jsonl`·`request-ledger.prev.json` 등 60개)가 다음 게이트 시험의 입력이 됨. 지우는 것은 지난 결과 파일 1개(376)뿐 | [확인] A-8: `%TEMP%\orch-gate-635bb3afba\.claude\state` 60개 · 날짜 12-06~12-19 · 무시 파일 62개 | 스냅샷 게이트는 끝나면 폴더를 지워서 해당 없음(424) — 기본 게이트만 | 시작 전에 사본의 `.claude/state`·`logs`·`tmp` 를 비움 (결과·성능 기준선은 메인 state 로 옮겨 보관) 또는 `git clean -fdx` 범위 지정 | 사본 state 에 표식 파일을 두고 게이트 준비 뒤 없어졌는지 |
| 10 | 중 | `tests/test_r303_ledger_safety.py:63` · `test_r275_measurements.py:193~197` · `test_r303…:66~73,305~308` · `test_phase19…:433~` · `test_phase20…:2134,2291` | (d) 운영 상태 유무로 결과가 갈림 ① `skipif(_root_in_temp())` = 격리 게이트에서 영구 건너뜀 ② 실원장 없으면 건너뜀 — 격리 사본엔 원장이 없어 상태줄 기준 대조 시험이 게이트에서 항상 건너뜀 ③ «운영 파일 sha 전후 같음» 검사는 사본에선 파일이 없어 `"-" == "-"` 로 공허 통과, 메인에서 직접 돌리면 살아 있는 세션이 원장을 쓰는 순간 거짓 실패 | [확인] A-8: 사본에 `request-ledger.json`·`merge-targets.txt`·`next-actions.md`·`ledger-raw.jsonl` 없음 · gate111 요약 `9 skipped` | 운영 state·logs 를 상위 폴더 기준으로 가리키는 시험 파일 105개 [확인 · grep 개수] — 그중 실제 읽기·건너뜀 조건인 것 전수 분류는 못 함 | 건너뜀 조건을 «해당 없음» 과 «못 돌림» 으로 구분해 게이트 결과에 건너뛴 시험 이름·사유를 남김 · 공허 통과는 파일이 없으면 명시 skip | 게이트 결과에 `skipped_ids` 가 있고 허용 목록 밖이면 차단 |
| 11 | 중 | `lib/independent_verifier.py:5415~5424` · 시간 민감 격리 3713~3725 | (d) 부하 의존 시험 4건이 «기준선에서도 실패» 로 `preexisting`(커밋 허용). 직렬 격리 단계의 «격리 유효성 no» 인데도 그대로 판정 → 이 4개 시험이 지키는 기능(브라우저 기동·outbox 일괄 이동·성능 게이트 HEAD 비교)은 부하 중 회귀를 못 잡음 | [확인] A-2: gate111 `status preexisting` · `baseline_failures` 4건 · `시간 민감 직렬 격리: 3 failed … 격리 유효성 no` | gate110 의 `test_r338_background_wait`(운영 `next-actions.md` 읽음 · 오늘 이미 다룸) | 격리 유효성 no 인 실행의 시간 민감 실패는 preexisting 이 아니라 «미측정 — 부하 내려간 뒤 그 시험만 재시도» | 격리 유효성 no + 양쪽 실패 가짜 결과 → 상태가 preexisting 이 아님 |
| 12 | 중 | `pytest.ini:21` (`timeout = 300`) | 설정만 있고 동작 안 함 — `pytest-timeout` 미설치라 pytest 가 «모르는 설정» 으로 무시. `--disable-warnings` 라 경고도 안 보임 → 멈춘 시험 1개가 게이트 전체 제한(7200초)까지 감 | [확인] A-9: `find_spec('pytest_timeout') False` · 임시 폴더 pytest `PytestConfigWarning: Unknown config option: timeout` | `.claude/scripts/pytest.ini` 는 timeout 줄 없음 (두 ini 의 testpaths·addopts 도 서로 다름) | 의존성에 pytest-timeout 추가(설치 모듈 포함) 또는 줄 삭제 후 게이트 쪽 시험별 상한으로 대체 | `--strict-config` 로 수집만 돌려 오류 0 |
| 13 | 중 | `lib/independent_verifier.py:2823~2829` · `tests/conftest.py:151,163` | (c) 직접 시작한 pytest 의 자원 판정이 «실행한 사본의 ROOT» 예약 표를 봄 → 서브에이전트 worktree(`.claude/worktrees/agent-*` 4개 · `C:\pjt\orch-codex-r375`)에서 돌린 무거운 시험은 메인의 게이트 예약을 못 보고 예약 없이 병행 | [확인] A-10: 메인 = `…\orchestration_v1\.claude\state\gate-reservations.json` · worktree = `…\worktrees\agent-ad50…\.claude\state\gate-reservations.json` | 일꾼 peak 이력·`_file_sec_history`(3039)도 같은 폴더 기준 | 예약 표 위치를 git 공통 폴더(`git rev-parse --git-common-dir`) 기준 한 곳으로 | worktree 사본에서 `_gate_resv_file()` 이 메인과 같은 경로 |
| 14 | 낮 | `gate-isolated.py:320,418` · `lib/independent_verifier.py:3040` | 트리별 결과 파일이 정리 없이 쌓임 — 309개 · 114MB. 직접 시험 판정·파일 순서 계산이 매번 309개를 stat·정렬 | [확인] 파일 개수 조회 = 309 · 용량 조회 = 114M | `gate-snapshots/`·`gate-bundle.*.json`·`gate-reuse.log` | 최근 N개(예: 50)와 게시 안 된 스냅샷 것만 남김 (cleanup-pollution 에 등록) | 60개 만든 뒤 게이트 1회 → 상한 이하 |
| 15 | 낮 | `lib/independent_verifier.py:5519~5520` | 추적 기록 상태 표에 `perf_regression`·`perf_unmeasured`·`inputs_changed`·`incomplete_staging` 이 없어 `unknown` 으로 기록 → 상태줄·통계에서 실패·차단이 «알 수 없음» 으로 셈 | [미재현] 코드 근거 (표 8개 키 대 상태 12종) | 커밋 훅 case 문(163~168)은 4종을 `*` 로 처리 — 사유 문구가 «게이트 다시 실행» 뿐 | 상태 → 추적 값 표를 정본 1곳에 두고 훅·추적이 같이 씀 | 각 상태로 emit 된 값이 unknown 이 아님 |

### 후보 (미재현 · 코드 근거만)

| # | 심각도 | 파일:줄 | 내용 | 확인 방법 |
|---|---|---|---|---|
| C1 | 낮~중 | `lib/independent_verifier.py:4570~4585` | 일반(비격리) 게이트의 HEAD 비교 성능 측정이 실제 작업 파일(상태줄·`tool-dispatch.py` 등 훅이 실행 중인 파일)을 잠시 HEAD 내용으로 바꿈(원자 교체 아님). 측정 중 훅이 옛 판·반쪽 파일을 실행하거나, 도중에 죽으면 다음 게이트 때까지 HEAD 내용으로 남음. 격리 게이트는 사본이라 해당 없음 | 임시 저장소에서 측정 명령이 파일 내용을 기록하게 해 교체 구간 확인 |
| C2 | 낮 | `install.sh:113,165` | `command -v python` 만 확인 — `python3` 만 있는 Linux·Mac 에서 전역 설정을 건너뛰고 «python 없음» 으로 표시 (이 PC 는 Windows 라 못 돌림) | python 없는 컨테이너에서 실행 |
| C3 | 낮 | `tests/conftest.py:263~268` | 작업본이 새로 쓰는 일꾼 충돌 행(`when "???"`·`crashed`)을 계약 실행 기록이 읽지 않아 충돌 시험이 `incomplete` 로 남음 (실패로 안 셈) | 충돌 행을 넣은 outcomes 로 sessionfinish 호출 |
| C4 | 낮 | `.claude/scripts/orca-10min-loop.py` (자체 잠금 없음) · `19-orca-10min-loop.bat:55` | 10분 주기 작업의 겹침 방지를 작업 스케줄러 기본값에만 의존 — 수동 실행·다른 경로 기동과 겹칠 수 있음 | 두 번 동시에 실행해 기록 확인 |

## 2. 작업본에서 이미 고친 것 (`git diff HEAD` · 이번 표에서 제외하거나 잔여만 기재)

- `web-control.py`: 화면 `busy` 가드 + 서버 계산 합치기 — 잔여는 #7(실행 중 서버 미적용)·#8
- `independent_verifier.py`: xdist 재시작 상한 1 · 수집 시각 기록 · 충돌 행 기록 · 불변식 시험 먼저 — 잔여는 #13·C3
- `setup/modules/*.bat`·`install.bat` 40곳 음수 종료 코드 — 잔여는 #5 (워커 bat 18곳)
- `conftest.py`: 직접 pytest 일꾼 수 = tx 길이 — 잔여는 #13

## 3. 못 본 곳 (미측정 — 정상으로 세지 않음)

- `merge-to-target.py`(3,830줄): 종료 코드 처리 14곳과 `status --porcelain` 2곳만 봄. 나머지 본문 미독.
- `contract_tests.py`(807줄): 124줄 경로 목록 조회만 봄.
- `statusline_context.py`(3,829줄): 검증 줄·백그라운드 계산·명령 캐시만. 다른 9개 줄은 정본 대조 못 함.
- `install.bat`·`setup/modules` 는 종료 코드 판정 줄과 그 앞줄만.
- 운영 상태를 가리키는 시험 105개 파일의 전수 분류 (#10 은 5개 파일만 본문 확인).

## 부록 — 재현 출력 원문

**A-1** (`python -X utf8 r1.py`)
```text
[1] git diff --cached --name-only → '"\\355\\225\\234\\352\\270\\200\\353\\252\\250\\353\\223\\210.py"\n'
[2] regression_gate → {"status": "skip", "reason": null, "changed_code": [], "changed_inputs": [], "tests": []}
[3] code_fingerprint(quotepath=off) 비어있지 않음: True
[4] 커밋 훅 6번 확장자 정규식 일치(게이트 요구): False
[5] 대조(ASCII 이름) → 'kmod.py\n' {"status": "blocked", "reason": "전체 회귀가 필요하지만 실행할 시험 폴더를 찾지 못함 (pytest.ini testpaths 확인)", "changed_code": ["kmod.py"]}
[6] 훅 정규식(ASCII): True
[7] unstaged set = {'mod.py', 'my'} → 'my mod.py' in set: False
```
kit 저장소 `core.quotepath` 설정 = 없음(기본 on). kit 에는 지금 비ASCII 이름 코드 파일이 0개라 kit 자체는 영향 없음 — 전파 대상(IFRS·ICMAI 등)에서 발생.

**A-2** (`%TEMP%\gate111.log` · `%TEMP%\orch-gate-635bb3afba\.claude\state\perf-baseline.json`)
```text
"status": "preexisting" … "summary": "[영향 시험 먼저] 2323 passed, 9 skipped in 1552.72s · 시간 민감 직렬 격리: 27 passed … 격리 유효성 no · [나머지 전체] 1 failed, 2541 passed, 9 skipped in 1572.49s · 시간 민감 직렬 격리: 3 failed, 12 passed … 격리 유효성 no"
"baseline_failures": [test_aa60968e…::test_real_installed_chromium_passes_check_and_headless_launch, test_quality_self_check.py::test_process_outbox_moves_many_files_in_one_batch, test_r255_gate_hardening.py::test_perf_gate_budget_over_also_compares_head, test_r255_gate_hardening.py::test_r356_perf_gate_compares_head_under_same_conditions]
"상태줄 1회": ms 2413.8 · baseline_ms 324.2 · budget_ms 900 · head_ms 4686.0 · "상한 900ms 초과지만 같은 시점 HEAD 4686.0ms 대비 회귀 아님 (기준선 갱신)" · verdict pass
perf-baseline.json  "상태줄 1회" samples [259.8, 293.3, 324.2, 385.6, 314.3, 715.3, 2413.8]
                    "도구 호출 직전 검사" samples [135.1, 159.6, 137.4, 149.5, 142.3, 174.7, 398.9]
```

**A-3 · A-4 · A-6 · A-10** (`python -X utf8 r2.py`)
```text
== R2 (b) 문서만 게시해 HEAD 가 움직이면 통과 결과가 무효 ==
  게시 전 reusable: True
  HEAD 1e9b5c77 → f0907771 · 코드 지문 동일: True
  게시 후 gate-isolated.reusable(같은 통과 결과): False / 트리도 그대로일 때: False
  _gate_env_fp 동일(일반 게이트 재사용·inputs_changed 판정 입력): False
== R3 (e 같은 종류) 미스테이징 목록 조회 실패 = '수정 없음' ==
  정상: blocked | 스테이징 안 된 수정이 남은 코드 파일 — 시험 대상과 커밋 내용이 다름: kmod.py
  조회 실패 주입: blocked | 전체 회귀가 필요하지만 실행할 시험 폴더를 찾지 못함 (pytest.ini testpaths 확인)
== R4 (f) 상태줄 검증 줄: 여러 단계 요약에서 첫 숫자만 ==
  상태줄 식: 2323통과 1실패
  요약 전체 합: 4903 통과 · 4 실패
== R5 (c/d) 예약 표 위치 = 실행한 사본의 ROOT ==
   orchestration_v1 → C:\pjt\orchestration_v1\.claude\state\gate-reservations.json
   agent-ad50da4c6410b67d0 → C:\pjt\orchestration_v1\.claude\worktrees\agent-ad50da4c6410b67d0\.claude\state\gate-reservations.json
```
R3 풀이: 임시 저장소엔 시험 폴더가 없어 둘 다 blocked 이지만 사유가 다름 — 조회 실패 쪽은 «스테이징 안 된 수정» 차단이 사라지고 다음 분기로 넘어감 (시험 폴더가 있는 실제 저장소면 그대로 시험 실행).
상태줄 실제 출력(16:52): `검증 │ test 2323통과 1실패(12/22 14:46 기록) · 회귀 신규실패 0` · 정본 `regression-gate.json` tree `1733feef` · 지금 인덱스 `8109cd0f`.

**A-5** (`cmd.exe /c neg.bat` · `python scan_bat.py -v`)
```text
[A] errorlevel-1 form: treated as SUCCESS rc=-1073741819
[B] not-equal-0 form: FAIL detected rc=-1073741819
전체 errorlevel 1 판정 120 · 실행 프로그램 바로 뒤 18
    4 codex-auto-global.bat · 4 gemini-auto.bat · 3 codex-auto.bat · 3 gemini-auto-global.bat · 2 claude-auto.bat · 1 external-watchdog-unregister.bat · 1 haiku-auto.bat
claude-auto.bat:199: 앞줄= bash "%PROJECT_ROOT%\.claude\hooks\post-impl-verify.sh" 2>&1      (if errorlevel 1 set "VERIFY_PASS=false")
gemini-auto.bat:323: 앞줄= python …\independent_verifier.py review-verdict …                   (if not errorlevel 1 → VERIFY_OK=true)
codex-auto-global.bat:234: 앞줄= bash "%TASK_PROJECT_ROOT%\.claude\hooks\post-impl-verify.sh"  (if errorlevel 1 → task NOT marked done)
```
18곳 중 heartbeat 조회용 powershell 7곳(126·147·153·97·113·159·125줄)은 판정 대상이 검증이 아니라 영향이 작음 — 검증·CLI 확인 뒤 9곳이 실제 위험.

**A-7** (프로세스 목록 16:50 · 파일 시각)
```text
27924  age 14672s  python.exe -X utf8 C:\pjt\orchestration_v1\.claude\scripts\web-control.py serve --request R1000
web-control.py  수정 시각 2026-12-22 16:16:56
```

**A-8** (격리 사본 조회)
```text
%TEMP%\orch-gate-635bb3afba\.claude\state : 60개 (README.md 12-06 · slack-outbox 12-06 · tool-dispatch-env.json 12-10 · auto-continue-s338-25ca1c885c.json 12-18 · request-ledger.prev.json 12-18 · dispatch-log-6874944c-guard.jsonl 12-18 · orca.db …)
없음 state/request-ledger.json · 있음 state/orca.db · 없음 state/merge-targets.txt · 없음 state/next-actions.md · 없음 logs/ledger-raw.jsonl · 없음 state/kit-merge-manifest.json
git status --ignored (사본): 무시 파일 62 · 추가 14 · 수정 33
```

**A-9**
```text
pytest_timeout False · xdist True · psutil True
PytestConfigWarning: Unknown config option: timeout      (임시 폴더 · pytest.ini 에 timeout = 300 만 둔 경우)
```

## 조사 중 본 범위 밖 사항 (기록만)

- 사전 차단 훅이 «읽기만 하는 awk·sed 명령에 `install.bat` 이름이 들어 있다» 는 이유로 실행으로 판정해 2번 막음 (창 예방·권한 상승 사유). 영역 3 밖이라 원인 조사 안 함.
- 저장소 안에 남은 worktree 9개 (`.claude/worktrees/agent-*` 4 · `.repair-sandbox/*` 5) + 다른 세션 임시 폴더의 worktree 1개.
