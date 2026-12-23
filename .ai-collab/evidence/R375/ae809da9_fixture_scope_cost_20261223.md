# ae809da97d237c7b 잔여 — session/autouse 고정구 비용 · 중첩 실행 · scope 확대 오염·경합 (2026-12-23 실측)

검토 잔여 원문(R375.md 5445행): «session/autouse 비용 및 중첩 실행, scope 확대 오염·경합만 동일부하 실측.»

- 재현 스크립트: `ae809da9_fixture_scope_cost_20261223.py` (모드 static·cost·nested·widen·widenfile·collect)
- 원시 결과: `ae809da9_fixture_scope_cost_20261223.json` (13개 실행 묶음 · 경로는 파일 이름만)
- 환경 [확인]: Python 3.14.2 · pytest 9.1.1 · pytest-xdist 3.8.0 · execnet 2.1.2 · Windows 11 · 물리 RAM 15.7GB
- kit 소스는 측정을 위해 고치지 않았다 — 관측은 `PYTEST_PLUGINS` 플러그인(공식 훅 `pytest_fixture_setup` 감싸기), 확대 실험은 임시 폴더의 변형본만 사용.

## 0. 이미 인정된 것 / 이번에 채운 것

| 구분 | 내용 |
|---|---|
| 이미 인정(재시험 안 함) | 수집 캐시·임시 모듈 분리(72084e61 · gate19) · 순서 비교 |
| 종전 제출(인정 보류) | 12-20 autouse 0.218ms(게이트 부하 중 · 일꾼 수 비교 없음) · 중첩 고정비 1.656초·호출 49회(곱셈 추정) · 12-22 40파일 setup 1.2%(일꾼 0 만 · RSS 없음) |
| 이번 실측 | 같은 파일 묶음을 일꾼 0 / 일꾼 2 로 번갈아 반복 · 고정구별 시간·횟수·RSS · 중첩 프로세스별 재적재 · scope 확대 변형본 결과 비교 |

## 1. 고정구 목록 [확인 · AST 전수 · `static`]

| 종류 | 개수 | 비고 |
|---|---|---|
| session 범위 | 0 | conftest·시험 파일 전체 |
| 전역 autouse(function) | 1 | `conftest.py::_fixed_commit_memory` (monkeypatch) |
| 파일 단위 autouse(function) | 33 | 31개 파일 · 대부분 monkeypatch/tmp_path 의존 |
| module 범위 | 16 | 13개 파일 · 대부분 모듈·자료 적재 · 임시 폴더를 쓰는 것 3(`world`·`installed`·`sb`) |
| 일반 function 고정구 | 142 | 참고 |

전체 50개 목록(파일·이름·인자·함수 전용 의존)은 json `static.fixtures`.

## 2. 비용 — 같은 8파일 144건 · 일꾼 0 ↔ 일꾼 2 번갈아 3회 [확인 · `cost_time`]

측정 중 다른 세션의 pytest 가 1~3개 돌고 있었다(실행마다 RAM 72~79% · CPU 47~88% 기록) → 번갈아 실행으로 양쪽에 같은 부하가 걸리게 했다. 절댓값은 이 부하 포함.

| 항목 | 일꾼 0 (중앙값) | 일꾼 2 (중앙값) |
|---|---|---|
| 벽시계(3회) | 110.2 / 100.6 / 101.5초 | 52.6 / 55.3 / 63.2초 |
| 시험 본문 합(call) | 94.1초 | 88.1초 |
| 고정구 setup 단계 합(setup phase) | 1.49초 | 1.44초 |
| 고정구 setup 합(모든 고정구) | 1.35초 = 본문 대비 1.4% | 1.30초 = 1.5% |
| teardown 단계 합 | 0.06초 | 0.06초 |
| 직접 실행 자원 판정(conftest `_direct_admission` · 프로세스당 1회) | 0.24~0.31초 | 0.21~0.46초 |
| 프로세스 최대 RSS | 103MB (1개) | 주 56MB + 일꾼 100MB × 2 |

고정구별(일꾼 0 → 일꾼 2 · 횟수 / 합계 / 1회 중앙값):

| 고정구 | 범위 | 횟수 | 합계(초) | 1회(ms) | RSS 증가 합 |
|---|---|---|---|---|---|
| `_fixed_commit_memory` (전역 autouse) | function | 144 → 144 | 0.155 → 0.136 | 1.07 → 0.95 (첫 1회 최대 46ms = 모듈 첫 적재) | 0~4KB |
| `_isolated_state` (a9a4cd89) | function | 13 → 13 | 0.606 → 0.723 | 46.6 → 55.6 (DB 스키마 생성) | 0.8~1.4MB |
| `tmp_path` (pytest 내장) | function | 90 → 90 | 0.477 → 0.349 | 5.3 → 3.9 | 40~200KB |
| `env` (51067034) | function | 40 → 40 | 0.011 → 0.009 | 0.27 → 0.23 | 0~4KB |
| `_clean_env`·`_reg`·`_clean`·`_isolated_project` | function | 35·19·12·4 | 각 ≤0.004 | 0.07~1.0 | 0 |
| `rl`·`qb` (ef8dbc6f) | module | 1 → 1 (RSS 회차 1→1) | 0.026·0.003 | 26·3 | 0.2~0.9MB |
| `sb` (ce4fcf09) | module | 1 → 1 (RSS 회차 1 → **2**) | 0.012 | 9~12 | 0.4 → 1.0MB |

RSS 열은 별도 1회(`cost_rss` · psutil 호출이 시간에 섞이지 않게 분리) 값.

module 범위 6파일 168건(`cost_module` · 2회씩) [확인]: `world` 1.00→1.10초(임시 git 저장소) · `loaded` 0.23→0.29초 · `_ledger` 0.027초 · 나머지 2~7ms. 일꾼 0 벽시계 19.2/24.2초 · 일꾼 2 18.8/24.5초.

- [확인] session/autouse 고정구 비용은 일꾼 수와 무관하게 본문 시간의 1.4~1.5%. 전역 autouse 는 144회 합 0.14~0.16초.
- [확인] module 범위 고정구는 xdist 기본 분배에서 한 모듈의 시험이 두 일꾼에 나뉘면 일꾼마다 다시 선다(`sb` 2회 · `env`·`_isolated_project`·`_no_real_usage` 변형본 2회). 나뉘지 않은 회차는 1회.
- [미측정] `installed`(test_install_continuity_e2e · 설치 하위 프로세스) 는 무거워 이번 묶음에서 제외 — 두 일꾼에 나뉘면 설치가 2번 도는지는 미측정.
- [미측정] 회귀 게이트 전체(약 4천 건)에서의 합계 — 전체 회귀 금지 조건이라 표본 3묶음(144·168·235건)만.

## 3. 중첩 실행 — 하위 pytest 가 고정구를 다시 세우는가 [확인 · `nested_a/b/c` · 일꾼 0]

하위 프로세스에도 같은 관측 플러그인이 올라가 프로세스마다 기록을 남긴다 (12파일 · 3묶음).

| 묶음 | 바깥 시험 | 하위 pytest(주 프로세스) | 그중 kit conftest 적재 | 하위의 xdist 일꾼 | 하위에서 `_fixed_commit_memory` setup |
|---|---|---|---|---|---|
| a (plugin_autoload·ba92800a·contract_nodeid·shared_admission) | 41건 | 9 | 9 | 2 | 24회 0.140초 |
| b (r314·r350·R824_nodeid·r824_timing) | 106건 | 30 | 1 | 14 | 1회 0.016초 |
| c (direct_admission_wired·batch_plugin_env_leak·xdist_gate_hardening·argfile) | 23건 | 8 | 3 | 7 | 3회 0.034초 |
| 합 | 170건 | 47 | 13 | 23 | 28회 0.190초 |

- [확인] 하위 pytest 가 **kit 시험 폴더 안의 파일을 대상으로 돌 때만**(47개 중 13개) kit conftest 를 다시 적재하고 전역 autouse 를 다시 세운다. 임시 프로젝트를 대상으로 도는 34개는 conftest·고정구 재설정이 없다.
- [확인] 다시 적재하는 하위 1개당 비용: conftest 설정(configure) 중앙값 0.12초(비적재 0.04초) · 자원 판정 0.016~0.023초(1건 0.157초) · 전역 autouse 첫 setup 3~17ms · 수집 0.2~0.7초 · 최대 RSS 50~53MB.
- [확인] 13개 합: configure 1.48초 + 수집 5.91초 + 전역 autouse 0.19초. 하위 47개의 전체 수명 합은 145.5초(대부분 하위 시험 본문·기동).
- [확인] 중첩 깊이는 최대 2(바깥 → 하위 → 하위의 xdist 일꾼). 하위가 다시 하위 pytest 를 띄운 경우는 관측되지 않음.
- 측정 부작용 [확인]: 묶음 a 는 관측 플러그인이 하위 pytest 에도 올라가 4건이 실패했다(플러그인 목록·순서를 검사하는 시험). 플러그인 없이 같은 파일을 돌리면 전부 통과(아래 5절 계약 시험 65건에 포함) → 결함 아님 · 횟수 집계에는 영향 없음, 묶음 a 의 시간 값은 참고.
- [미측정] 환경을 비우고 하위를 띄우는 시험은 플러그인이 같이 빠져 관측되지 않는다(12-20 PID 집계 8파일 49회와 이번 같은 8파일 39개+일꾼의 차이가 여기서 나는지는 미확인).

## 4. scope 확대 — 오염·경합

### 4-1. 전역 autouse 를 function → module / session (7파일 235건 · conftest 변형본 · `widen_n0`·`widen_n2`) [확인]

| 변형 | 일꾼 0 결과 | 일꾼 2 결과 | setup 횟수(일꾼 0 / 2) | setup 합(초) | 본문 직전 고정 풀림 | 고정구 전 남은 보호 환경 변수 |
|---|---|---|---|---|---|---|
| function(대조 · 원문 그대로) | 235 통과 | 235 통과 | 235 / 235 | 0.277 / 0.224 | kit 시험 0건 | 0건 |
| module | 235 통과 | 235 통과 | 7 / 8 | 0.008 / 0.060 | kit 시험 0건 | 0건 |
| session | 235 통과 | 235 통과 | 1 / 2(일꾼당 1) | 0.001 / 0.002 | kit 시험 0건 | 0건 |

- [확인] 이 표본에서는 확대해도 새 실패 0 · 오염 지표 차이 0. 줄어드는 시간은 0.22~0.28초(본문 140~390초 대비 0.1% 안팎).
- 벽시계(311/393/233초 · 227/184/142초)는 변형 간 차이가 고정구 절감(0.3초)보다 수백 배 커서 다른 세션 부하에 의한 것 [추정] — 속도 비교 근거로 쓰지 않는다.
- «고정 풀림» 으로 잡힌 5건은 전부 하위 pytest 의 임시 프로젝트 시험(conftest 없음)이고 세 변형에서 같다.

### 4-2. 경계 — 합성 반례 4건 (`synth_n0`·`synth_n2`) [확인]

앞 시험이 monkeypatch 없이 상태를 바꾸는 두 모양을 임시 시험으로 만들어 같은 변형본에 넣었다.

| 앞 시험이 한 일 | function | module | session |
|---|---|---|---|
| 보호 대상 환경 변수 직접 대입(복원 없음) → 다음 시험에서 없어야 함 | 통과 | **실패** | **실패** |
| `repair_sandbox` 재적재 → 다음 시험에서 commit_memory 고정이어야 함 | 통과 | **실패** | **실패** |

일꾼 0·일꾼 2 모두 같은 결과. function 범위는 매 시험 다시 세워 앞 시험의 흔적을 지우지만, 넓히면 그 보장이 사라진다.
kit 시험 중 `repair_sandbox` 를 재적재하는 것은 0건(grep) · 보호 대상 환경 변수를 직접 대입하는 것도 표본 235건에서 0건 → 지금은 잠재 경계.

### 4-3. 파일 단위 autouse 8개를 function → module (8파일 142건 · 시험 파일 변형본 · `wfile_n0`·`wfile_n2`) [확인]

| 변형 | 일꾼 0 | 일꾼 2 |
|---|---|---|
| function(대조 · 같은 변형 방식) | 142 통과 | 142 통과 |
| module | **30 실패** / 112 통과 | **30 실패** / 112 통과 |

실패 30건 = test_51067034_resv_fairness 28 · test_resv_prune_dead_rows 1 · test_r338_background_wait 1 — 세 파일 모두 고정구가 `tmp_path` 를 상태 폴더로 쓴다. module 로 넓히면 시험들이 예약표·사용량 파일을 한 폴더에서 공유해 앞 시험이 남긴 행이 뒤 시험 판정을 바꾼다(상태 오염).
환경 변수 삭제·모듈 속성 고정만 하는 5개(`_clean`·`_reg`·`_clean_env`·`_isolated_project`·`_isolated_state`)는 넓혀도 통과했고 절감은 합 0.5초 이하(그중 `_isolated_state` 0.41초).

- 경합 [확인]: 일꾼 2 에서 module 변형 고정구는 일꾼마다 따로 서고(임시 폴더도 일꾼별) 실패 수·목록이 일꾼 0 과 같다 → 프로세스 간 같은 파일을 두고 다투는 경합은 관측되지 않음. 실패 원인은 같은 프로세스 안의 상태 공유.
- 초기 2회 «1 error» 로 끝난 실행이 있었다(8~10초 · 수집 단계) — 같은 명령 재실행 3회는 정상. 원인 [미확인](오류 출력 미보존 → 이후 스크립트가 오류 끝부분을 기록하게 함).

### 4-4. 판단

scope 확대는 채택하지 않는다 — 이득은 표본 기준 0.3~0.5초(본문의 0.1~0.4%)이고, tmp_path 를 쓰는 고정구는 실제로 30건이 깨지며, 전역 autouse 는 지금은 깨지지 않지만 «앞 시험 흔적 제거» 보장을 잃는다. (12-20·12-22 판단과 같은 결론 · 이번에 실행으로 확인)

## 5. 측정 중 찾은 결함 — xdist 일꾼이 UTF-8 모드를 물려받지 않음 (수정함)

- 증상 [확인]: 같은 명령인데 일꾼 0 은 144 통과, `-n 2` 는 3건 실패 — 4회 중 4회 (`cost_time`·`cost_rss` 의 n2 실행). 실패 = test_vcs_size_limits 의 `test_pre_push_hook_blocks_real_push_and_reverse`·`test_installer_preserves_user_hooks_and_passes_stdin`·`test_installer_keeps_user_hook_when_move_fails`.
- 원인 증명 [확인]:
  1. 그 파일만 `-X utf8 -n 2` → 3 실패 · 경고에 `UnicodeDecodeError: 'cp949' codec can't decode` (자식 출력 읽기 스레드)
  2. 일꾼 없이 `-X utf8` 을 빼고 실행 → 같은 3건 실패 (xdist·고정구와 무관)
  3. `PYTHONUTF8=1` 을 주고 `-n 2` → 35 통과
  4. 설치본 소스: execnet 2.1.2 `gateway_io.popen_args` 는 일꾼을 `[python, -u, -c, …]` 로 띄운다(주 프로세스의 `-X` 선택지 미전달) · `spec.python` 이 있으면 그 문자열을 shlex 로 나눠 쓴다 · xdist 3.8.0 `NodeManager.setup_nodes` 가 일꾼을 띄우기 전에 `pytest_xdist_setupnodes(config, specs)` 를 부른다.
  → 고정구 경합이 아니라, 일꾼이 PC 기본 인코딩(cp949)으로 돌아 시험의 `subprocess.run(text=True)` 가 자식의 UTF-8 한글 출력을 못 읽는 것.
- 수정(최소 · 13줄 추가): `.claude/scripts/tests/conftest.py` 에 `pytest_xdist_setupnodes`(optionalhook) — 주 프로세스가 UTF-8 모드일 때만 로컬 일꾼의 python 에 `-X utf8` 을 붙인다. 환경 변수는 넣지 않음(시험이 띄우는 자식의 인코딩은 일꾼 0 실행과 같게) · 사용자가 python 을 지정한 일꾼·원격 일꾼은 그대로 · xdist 가 없거나 `-p no:xdist` 면 무시.
- 고치기 전 판: scratchpad `old_ae80/conftest.py` (git blob b08ba2c7 = HEAD 와 같음).
- 새 시험 `tests/test_ae809da9_xdist_utf8_mode_20261223.py` 5건 (옛 판 경로 = 환경 변수 `AE809_CONFTEST_PATH`):

| 판 | 결과 |
|---|---|
| 옛 conftest | **4 실패** / 1 통과 (통과 1건 = «주 프로세스가 UTF-8 모드가 아니면 그대로» — 옛 판도 원래 그대로라 통과가 맞음) |
| 새 conftest | 5 통과 |

- 재현 시험: `-X utf8 -n 2 tests/test_vcs_size_limits_20261214.py` 옛 3 실패 / 32 통과 → 새 35 통과.
- 기존 계약 시험(conftest 훅·xdist·중첩 pytest 를 쓰는 6파일: ba92800a_file_order · shared_admission · r346_ci_gate · xdist_gate_hardening · direct_admission_wired · batch_plugin_env_leak): 수정 전 65 통과 → 수정 후 65 통과. `-p no:xdist` 실행(plugin_autoload 2건)도 통과(알 수 없는 훅 오류 없음).
- 남은 것 [확인 · 수정 안 함]: `-X utf8` 없이 `python -m pytest` 로 돌리면 같은 3건이 일꾼 수와 무관하게 실패한다(시험 호출부가 인코딩을 지정하지 않음 · guide.txt 11-30 항목과 같은 종류). 게이트는 `PYTHONUTF8=1` 로 돌므로 영향 없음 — 이번 범위(일꾼 수에 따른 결과 차이) 밖이라 기록만.
- 외부 문서 대조는 하지 않았다(네트워크 금지) — 근거는 설치본 소스와 실행 결과뿐.

## 6. 못 한 것 · 한계

- 전체 회귀에서의 합계·게이트 통과 여부: 미측정(전체 회귀 금지 · 게이트 미실행). conftest 수정은 계약 시험 6파일과 재현 시험으로만 확인.
- 부하 통제: 다른 세션의 시험이 계속 돌아 «단독» 조건이 아님 → 번갈아 실행으로 양쪽 조건을 같게 했고 실행별 RAM·CPU·다른 pytest 수를 json `load_before` 에 남김. RAM 은 57~79%(85% 미만).
- `installed`(설치 e2e) module 고정구의 일꾼별 재실행 비용: 미측정.
- 4-3 초기 «1 error» 2회 원인: 미확인.
- commit·push·게이트: 하지 않음(지시).
