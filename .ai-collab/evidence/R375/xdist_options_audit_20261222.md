# pytest-xdist 사용 감사 — 회귀 게이트 (2026-12-22)

- 대상: `C:\pjt\orchestration_v1` 회귀 게이트 (`.claude/scripts/lib/independent_verifier.py`) · `.claude/scripts/tests/conftest.py` · `pytest.ini` 2개
- 환경 [확인]: pytest 9.1.1 · pytest-xdist 3.8.0 · execnet 2.1.2 · Python 3.14.2 · Windows 11 · 물리 12코어 / 논리 16
- 방식: 공식 문서 + 설치된 xdist 소스(읽기만) + 임시 복사본 소규모 재현 (scratchpad · 저장소 코드 수정 0 · git 조작 0 · 전체 회귀 미실행)
- 주의: 측정하는 동안 다른 게이트가 돌고 있었다 (CPU 55~98%). 시간 수치는 잡음이 크며, 방향 판단에만 쓴다.

## 1. 공식 근거 (확인일 2026-12-22 · WebFetch 본문 확인)

| 출처 | 인용 / 요지 |
|---|---|
| https://pytest-xdist.readthedocs.io/en/stable/crash.html | "If a test crashes a worker, pytest-xdist will automatically restart that worker and report the test's failure." · `--max-worker-restart` 로 재시작 수 상한, 0 = 재시작 끔 |
| https://pytest-xdist.readthedocs.io/en/stable/how-it-works.html | 일꾼마다 전체 수집을 따로 하고, 컨트롤러는 직접 수집하지 않는다. 모든 일꾼의 수집 결과가 같은지 확인하고, 다르면 실행을 멈춘다 |
| https://pytest-xdist.readthedocs.io/en/stable/known-limitations.html | "It is not possible to have tests that differ in order or their amount across workers." · `-s` 는 xdist 에서 동작하지 않음 · `--pdb` 비활성 |
| https://pytest-xdist.readthedocs.io/en/stable/distribution.html | loadfile "Tests are grouped by their containing file." · `--maxprocesses` "cap the worker count selected by -n" · `PYTEST_XDIST_AUTO_NUM_WORKERS` |
| https://pytest-xdist.readthedocs.io/en/stable/how-to.html | `worker_id`·`PYTEST_XDIST_WORKER`·`PYTEST_XDIST_TESTRUNUID` · 세션 fixture 를 한 번만 돌리려면 FileLock 필요 (일꾼마다 따로 돈다) |
| https://pytest-xdist.readthedocs.io/en/stable/changelog.html | 3.8.0 (2025-06-30) #1083 "Add --no-loadscope-reorder and --loadscope-reorder option" · 3.0.2 #813 "Cancel shutdown when a crashed worker is restarted." · #825/#826 rsync·looponfail deprecated |
| https://docs.pytest.org/en/stable/how-to/plugins.html | "--disable-plugin-autoload or PYTEST_DISABLE_PLUGIN_AUTOLOAD" (8.4+) · 예시 `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 pytest -p xdist` · `-p no:<name>` 이후 그 플러그인 활성화 불가 |
| https://docs.pytest.org/en/stable/how-to/usage.html | `--durations`·`--durations-min` · `@file` 인자 파일 |
| 웹 검색 (loadfile 충돌 재배정 반복) | 같은 현상을 보고한 이슈는 찾지 못함 [미확인]. 아래 3-A 는 설치된 소스와 재현으로만 입증했다 |

국내외 블로그·발표 자료는 이번에 본문을 읽지 않았다 → 근거로 쓰지 않음 [미확인].

## 2. 설치 소스 확인 (site-packages/xdist · 읽기만)

| 동작 | 소스 | 결론 |
|---|---|---|
| `--max-worker-restart` 기본값 | dsession.py:555-567 `get_default_max_worker_restart` → `numprocesses * 4` | [확인] 일꾼 4개면 충돌이 16번 넘게 나야 멈춤 |
| 충돌 처리 | dsession.py:238-266 `worker_errordown` → `handle_crashitem` (when="???" 인 실패 보고) → 대체 일꾼 `_clone_node` | [확인] |
| loadfile 충돌 재배정 | scheduler/loadfile.py:10 `LoadFileScheduling(LoadScopeScheduling)` · loadscope.py:181-205 `remove_node` 가 충돌한 시험이 든 작업 단위 전체를 `workqueue.update(workload)` 로 큐에 다시 넣음 (충돌 시험도 미완료 상태로 남음) | [확인] 충돌 시험을 대체 일꾼이 또 실행 → 같은 충돌 반복. 비교: load.py:226-236 은 `pending.pop(0)` 로 충돌 시험을 빼고 나머지만 다시 배정 |
| `--no-loadscope-reorder` 가 loadfile 에 적용되나 | loadscope.py:374-381 `if self.config.option.loadscopereorder:` · loadfile 은 상속 | [확인] 적용됨 (우리 사용 방식이 맞다) |
| 처음 배정 단위 | loadscope.py "Ensure nodes start with at least two work units" · `_reschedule` 는 대기 중인 시험이 2개 이하일 때만 추가 배정 | [확인] 일꾼마다 처음에 파일 2개씩 받는다 |
| 컨트롤러 수집 | dsession.py:103-105 `pytest_collection` → `return True` (컨트롤러는 수집하지 않음) | [확인] 컨트롤러에서는 `pytest_collection_finish` 가 불리지 않는다 |
| 일꾼 식별 | remote.py:416-424 환경 변수 `PYTEST_XDIST_WORKER` 설정 → `_prepareconfig` → `config.workerinput` → `pytest_cmdline_main` | [확인] workerinput 이 configure 전에 붙으므로 `hasattr(config,"workerinput")` 로 일꾼을 판별할 수 있다 |
| `-n auto` 해석 시점 | plugin.py:310-324 xdist `pytest_cmdline_main(tryfirst)` 가 configure 전에 numprocesses 를 정수로 바꿈. `--maxprocesses` 는 `tx` 목록만 줄이고 `numprocesses` 는 그대로 둠 | [확인] |
| collect-only | plugin.py:268-270 `--collect-only` 이면 xdist 꺼짐 | [확인] `-n N --collect-only` 로는 일꾼 수집 비용을 잴 수 없다 |
| 일꾼 실행 방식 | workermanage.py:59·104 `execmodel=main_thread_only` · popen | [확인] |

## 3. 문제 증명

### 3-A. 일꾼 충돌 시 loadfile 이 같은 시험을 반복 실행 (재시작 상한 기본 n×4) — 문제 [확인]
- 우리 현재: independent_verifier.py:4194 `-n N --dist loadfile` · `--max-worker-restart` 를 주지 않음 → 기본값 N×4
- 재현 (scratchpad `xd/crash` · 파일 3개 · test_a2 가 `os._exit(3)` · 우리 `_BATCH_PLUGIN` 원문 사용 · `-n 2`):

| 설정 | 결과 | 시간 | test_a3_after (충돌 뒤 같은 파일) |
|---|---|---|---|
| loadfile 기본 (상한 8) | node down 9회 · `9 failed, 4 passed` · 같은 시험 FAILED 9줄 | 93.76s | 실행 안 됨 · 보고에도 없음 |
| loadfile `--max-worker-restart=1` | node down 2회 · `2 failed, 4 passed` | 20.81s | 실행 안 됨 |
| load | node down 1회 · `1 failed, 5 passed` | 17.16s | 실행됨 |

- 우리 규모 추정 [추정]: 일꾼 4개 → 충돌 17회까지 반복. 한 번 다시 띄울 때마다 일꾼이 전체 수집을 다시 한다 (게이트 기록상 시작부터 수집 완료까지 10~19초) → 결정적 충돌 하나로 약 3~6분 이상 낭비되고, 마지막에는 `maximum crashed workers reached` 로 남은 시험 없이 끝난다.
- 기록 공백 [확인]: `_BATCH_PLUGIN.pytest_runtest_logreport` (independent_verifier.py:1527-1528) 는 when ∈ {call, setup, teardown} 만 기록한다. 충돌 보고는 when="???" 라 outcomes.jsonl 에 없다 (재현 out1.jsonl 에 test_a2 없음). 게이트가 FAILED 줄 정규식(:2403)과 P−E 누락 검사로 FAIL 쪽 판정은 하지만, «일꾼 충돌» 이라는 원인 이름은 남지 않는다.

### 3-B. xdist 실행에서 collection_sec 가 늘 null — 미측정 [확인]
- 근거: dsession.py:103 컨트롤러는 수집하지 않음 → `_BATCH_PLUGIN.pytest_collection_finish` (:1510-1515) 가 컨트롤러에서 불리지 않음. 일꾼은 `_W["worker"]` 라 기록하지 않음.
- 실측 (최근 게이트 5건 `.claude/state/regression-gate.*.json` run_events): xdist 실행은 전부 `collection_sec null`, 직렬 실행은 1.0~2.5s. 시작부터 계획 기록까지(started_at→planned_at)는 xdist 10.1~19.3s, 직렬 2.1~4.8s.
- 영향: xdist 시작 비용(일꾼 기동 + 일꾼마다 전체 수집)이 기록에 없다 (미측정 ≠ 0).

### 3-C. conftest `_direct_admission` 이 실제 일꾼 수보다 많이 예약 — 문제 [확인]
- 우리 현재: conftest.py:153-156 `numprocesses` 로 일꾼 수를 셈. auto·logical 분기는 실행될 일이 없는 코드다 (configure 시점에는 이미 정수 · plugin.py:310).
- 재현 (`xd/envleak` · `-n auto --maxprocesses 2`): 컨트롤러 configure 에서 `numprocesses=12` · `tx=2` (실제 일꾼 2) → 12개로 예약 판정 → 필요 없는 «보류» 대기(최대 1800초)가 생길 수 있음.
- 일꾼 건너뛰기 (`hasattr(config,"workerinput")`) 는 맞다 [확인]: 재현에서 일꾼 2개 모두 worker=true, 컨트롤러만 false.

### 3-D. 컨트롤러 configure 에서 바꾼 환경 변수가 일꾼으로 넘어감 — 의도대로라 문제 아님 [확인]
- 재현: 컨트롤러 pytest_configure 에서 `os.environ["ORCH_X"]` 설정 → 일꾼 configure 와 시험 안에서 모두 그 값이 보임 (일꾼은 sessionstart 때 생성되므로 configure 보다 늦다).
- 우리 코드: conftest.py:208-209 (세션 id 가 있는 직접 실행) `ORCH_BATCH_OUTCOMES`·`ORCH_BATCH_PLANNED` 설정 → 일꾼 conftest 는 :187 에서 바로 돌아가고, 시험 안 중첩 pytest 는 예약을 건너뜀 (docstring 의도와 같음). 다만 시험 안 자식 프로세스 환경에도 이 값이 들어간다. 이를 검사하는 시험은 직접 지움 (test_direct_admission_wired_20261222.py:29·73) [확인].

### 3-E. 자동 로딩 플러그인 — 작은 비용 [확인·잡음 큼]
- pytest11 진입점: pytest_cov · anyio · langsmith · platformdirs · pytest_mock · xdist · xdist.looponfail. langsmith 는 이미 `.claude/scripts/pytest.ini` 에서 `-p no:langsmith_plugin` 으로 막혀 있다.
- import 시간 (`-X importtime` 2회): langsmith 5.1~6.1s(차단됨) · anyio 0.8~1.3s · pytest_mock 0.4~0.56s · xdist.looponfail 0.15~0.27s · pytest_cov 0.01~0.02s.
- tests 안에서 anyio·mocker 사용 0건 (grep). CI 는 `--cov` 를 쓴다 (test-matrix.yml:61) → pytest_cov 는 남겨야 함.
- A/B (langsmith 차단한 ini · 시험 3건 · 3회): 직렬 4.4/7.4/5.2s ↔ 자동 로딩 끔 2.5/3.9/5.0s · `-n 4` 10.0/15.0/15.1s ↔ 9.1/10.9/10.5s. 프로세스당 약 1~4초 절감 [추정] (CPU 85~98% 상황).
- 게이트 1회(600~1400s) 기준 효과는 1% 미만. 시험 안에서 pytest 를 여러 번 띄우는 짧은 실행에 더 효과가 있다.

### 3-F. 문제 아님으로 판정
| 항목 | 판정 |
|---|---|
| `-v` (addopts) + `-q` (게이트) | [확인] 둘 다 dest=verbose (_pytest/terminal.py:142-185) → 합쳐서 0 · 출력 폭증 없음 |
| `--durations=15 --durations-min=1.0` | [추정] 이미 모인 보고를 정렬하기만 함 · 비용 무시 가능 |
| `--no-loadscope-reorder` + 자체 순서 플러그인 | [확인] loadfile 에 적용됨 · 모든 일꾼이 같은 순서 파일을 읽어 수집이 같음 (게이트 5건 `collection_mismatch false`) |
| 분배 효율 | [확인] 실행 합계/(일꾼×세션): w4 98.3%·97.8%·97.7% · w3 98.5% · w6 71.3% → 일꾼 3~4개는 균형이 좋음. w6 1건만 꼬리가 길었다 (원인 [미확인]) |
| 세션 fixture 가 일꾼마다 중복 실행 | [확인] tests 에 scope="session" fixture 0건 → 해당 없음 |
| rsync·looponfail (deprecated) | [확인] 사용 안 함 |
| 루트 pytest.ini `timeout = 300` | [확인] pytest-timeout 미설치(find_spec None) → 효과 없는 설정 · `--disable-warnings` 가 «Unknown config option» 경고를 가림. 게이트는 `.claude/scripts` 기준(nodeid `tests/…`)이라 `.claude/scripts/pytest.ini` 를 쓴다 → 게이트에는 원래 시험별 시간 제한이 없음 (프로세스 전체 timeout 만 있음) |
| 일꾼마다 전체 수집 | [확인] xdist 설계 (how-it-works). 게이트 기록 10~19s · 전체 4867건 직렬 수집 17~22s(부하 상태). 옵션으로는 못 없앰 → 시험 모듈 import 비용을 줄이는 쪽만 가능 |

## 4. 표 — 항목 · 공식 근거 · 우리 현재 · 문제 여부 · 보완안 · 예상 효과 · 위험

| 항목 | 공식 근거 | 우리 현재 | 문제 여부 (증명) | 보완안 (최소 변경) | 예상 효과 (우리 숫자) | 위험 |
|---|---|---|---|---|---|---|
| 충돌 재시작 상한 | crash.html · dsession.py:555 (기본 n×4) | 지정 안 함 (iv.py:4194) | 문제 [확인] 3-A 재현 93.8s→20.8s | `--max-worker-restart=1` 을 게이트 xdist 인자에 추가 | 결정적 충돌 때 약 3~6분 → 20~40초 [추정] · 충돌 없으면 변화 0 | 일시적 충돌(메모리) 2번이면 즉시 중단 → 어차피 FAIL·재실행 판정 |
| 충돌 보고 기록 | dsession.py:432 when="???" | 플러그인이 when 3종만 기록 (iv.py:1527) | 문제 [확인] outcomes 에 충돌 시험 없음 | when="???" 도 `outcome:"crashed"` 로 기록 · 출력의 `node down`/`maximum crashed workers reached` 를 사유로 남김 | 원인이 «누락» 대신 «일꾼 충돌» 로 바로 보임 | 소비자(node_sets_summary)가 새 outcome 값을 failed 로 세는지 확인 필요 |
| xdist 수집 시간 | how-it-works · dsession.py:103 | collection_sec null (게이트 5/5) | 미측정 [확인] | 컨트롤러 `pytest_xdist_node_collection_finished` 에서 마지막 일꾼 시각으로 collection_finished 기록 | 10~19s 시작 비용이 기록에 남음 | 없음 (기록만 추가) |
| 직접 실행 예약 일꾼 수 | plugin.py:322 (`--maxprocesses` 는 tx 만 줄임) | `numprocesses` 사용 (conftest.py:153) | 문제 [확인] 12 예약 ↔ 실제 2 | `len(config.option.tx)` 사용 (없으면 numprocesses) · 실행 안 되는 auto 분기 삭제 | 불필요한 보류 대기(최대 1800s) 방지 | 낮음 |
| 일꾼 판별 | remote.py:424 | `hasattr(config,"workerinput")` | 문제 아님 [확인] | 유지 | — | — |
| 자동 로딩 플러그인 | plugins.html | langsmith 만 차단 | 작은 비용 [확인] | `.claude/scripts/pytest.ini` addopts 에 `-p no:anyio -p no:xdist.looponfail` (pytest_mock 은 CI 의존 확인 뒤) | 프로세스당 약 1~4s [추정] · 게이트 1회 1% 미만 | 나중에 anyio 시험을 추가하면 «fixture 없음» 오류. PYTEST_DISABLE_PLUGIN_AUTOLOAD 는 중첩 pytest 까지 전파되고 게이트 지문 입력(gate_env_inputs)이라 쓰지 않는 쪽 권장 |
| reorder 옵션 | changelog 3.8.0 #1083 · loadscope.py:374 | `--no-loadscope-reorder` + 이력 순서 | 문제 아님 [확인] | 유지 | — | — |
| 분배 모드 | distribution.html | loadfile | 문제 아님 (효율 97~98%) | 유지. worksteal 은 파일 안 순서·상태 공유 가정을 깸 → 권장 안 함 | — | — |
| -v/-q · durations | terminal.py | -v addopts + -q | 문제 아님 [확인] | 유지 | — | — |
| 루트 ini timeout | (pytest-timeout 미설치) | `timeout = 300` | 효과 없는 설정 [확인] (게이트와 무관) | 줄 삭제 또는 pytest-timeout 설치 결정 (범위 밖 · 제안만) | 오해 제거 | 없음 |

## 5. 우선 보완 3건과 A/B 측정 계획 (같은 트리 · 각 3회 이상)

1. **충돌 대응**: `--max-worker-restart=1` + `_BATCH_PLUGIN` 이 when="???" 를 `crashed` 로 기록 + 게이트가 `maximum crashed workers reached`·`node down` 줄을 사유로 저장
   - A/B: 고정 복사본에 `os._exit` 시험 1개를 넣은 파일 하나 + 실제 tests 일부(예: 파일 30개). `ORCH_GATE_WORKERS=4` 로 기존/수정 각 3회 → 측정값: 실행 시간, node down 횟수, outcomes 의 crashed 행, P−E 누락 수. 충돌 없는 같은 묶음도 각 3회 → 시간 차이가 ±잡음 안이면 회귀 없음.
2. **xdist 수집 시간 기록**: 컨트롤러 `pytest_xdist_node_collection_finished` 에서 시각 갱신
   - A/B: 같은 묶음 `-n 4` 3회 → collection_sec 가 null 이 아니고, started_at→planned_at (현재 10~19s) 과 ±1s 안에서 맞는지 확인. 직렬 3회는 기존 값과 같아야 함.
3. **직접 실행 예약 일꾼 수 = 실제 일꾼 수**: conftest `_direct_admission` 에서 `len(config.option.tx)`
   - A/B: `pytest -n auto --maxprocesses 2 tests/<작은 파일>` 3회 · `-n 3` 3회 · `-n 0` 3회 → 예약 기록의 일꾼 수 2/3/1 확인 (현재 12/3/1). 기존 시험 `test_direct_admission_wired_20261222.py` 를 먼저 돌리고 수정 뒤 다시 돌림 (기존 계약 우선).

(선택 4) 자동 로딩 차단 `-p no:anyio -p no:xdist.looponfail`: 같은 작은 묶음을 직렬·`-n 4` 로 각 5회 돌려 중앙값 비교. 부하가 없는 시간에 재야 의미가 있다.

## 6. 재현 파일 (scratchpad · 저장소 밖)
- `C:\Users\ja205\AppData\Local\Temp\claude\s\572871044149\scratchpad\xd\crash\` (o1.txt · r_loadfilemaxworkerrestart1.txt · r_load.txt · out1.jsonl · sess1.json)
- `...\scratchpad\xd\crash2\` (자동 로딩 A/B) · `...\scratchpad\xd\envleak\` (환경 변수 상속·numprocesses) · `...\scratchpad\xd\repo\` (수집 시간용 복사본 · 4867건 수집 · 복사본에서 수집 오류 2건 = 일부 경로를 복사하지 않아서 [추정])
