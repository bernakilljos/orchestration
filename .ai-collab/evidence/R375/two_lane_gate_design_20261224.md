# 두 차선 회귀 게이트 설계서 (2026-12-24)

- 대상: kit `C:\pjt\orchestration_v1` · 작성: Architect 역할 하위 에이전트 (읽기·측정만 · 코드 변경 0)
- 표기: [확인] = 이번에 직접 읽거나 실행한 결과 · [추정] = 근거 있는 가설 · [미확인] = 확인하지 못함
- 측정 조건 주의 [확인]: 측정하는 동안 다른 세션의 게이트(트리 d90f8f90)가 돌고 있었다 (CPU 73.5% · pytest 프로세스 2개 · RAM 61.8% · 논리 스레드 16). 모든 시간 값은 부하가 있는 상태에서 잰 것이다.

## 0. 요약

| 항목 | 지금 | 설계 후 |
|---|---|---|
| 커밋 조건 | 스테이징 트리의 **전체 회귀 게이트** 기록이 pass/preexisting/skip 이어야 함 (`pre-commit-full-check.sh` §6) [확인] | `wip/*` 브랜치: **영향 시험 기록**(같은 트리) 통과 · `main`: 지금처럼 전체 게이트 |
| 영향 시험 선택 | 파일 이름(stem) 낱말이 본문에 나오는 시험 **파일 전체** (`contract_tests.py:97`) [확인] | ① 커버리지 지도(nodeid → 함수) ② 바뀐 함수 이름 ③ import·경로·호출 형태의 언급 — 이 순서로 고르고 nodeid 단위로 실행 |
| 전체 게이트 횟수 | 하루 13~35회 (`regression-gate.*.json` 기준 · 아래 §1.7) [확인] | 12:00 · 18:00 · 23:00 + 야간 1회 = 최대 4회 |
| main 반영 | 지금 브랜치를 빨리 감기 (`gate-isolated.py --publish`) [확인] | wip 끝의 트리가 통과하면 main 을 그 커밋으로 **빨리 감기만** (병합 커밋 없음) |

새 hook·rule 은 만들지 않는다 (운영 동결 룰). 기존 파일 수정과 기존 CLI 의 하위 명령 추가만 한다.

---

## 1. 현재 구조 조사 (파일:줄)

### 1.1 `.claude/scripts/lib/contract_tests.py` — 계약(영향) 시험 선택
- `:97-110` `contract_tests_for` [확인]: 시험 파일이면 자기 자신. 아니면 `stem`·`-`/`_` 변형을 `(?<![\w-])…(?![\w-])` 정규식으로 찾는다. 이 낱말이 본문 **어디에든**(주석·문자열 포함) 있으면 그 시험 **파일 전체**를 고른다. `len(stem) < 4` 면 추적하지 않는다.
- `:27` `MAX_TESTS_PER_FILE = 60` 은 화면에 보여 줄 목록 길이만 줄인다. 차단 대상은 전부 남는다 [확인].
- `:184-200` `record_edit`: PostToolUse 에서 수정할 때마다 기록한다. Stop 이 `request-ledger.py:4127-4165` `_cmd_gate_core` 에서 `_ct.pending` 으로 «수정 뒤 통과 실행 없음» 을 1회 차단한다 [확인].
- 실측 [확인] (선택 시간 0.02~0.16초 · 직렬 예상 초 = 게이트 e634af36 의 파일별 실측 `file_sec` 합):

| 고친 파일 | 고른 시험 파일 | 직렬 예상 | import·경로·호출 형태만 남기면 |
|---|---|---|---|
| statusline_context.py | 31 | 978초 | 30 |
| lib/independent_verifier.py | 76 | 2,183초 | 72 |
| lib/paths.py | 16 | 749초 | **2** |
| gate-isolated.py | 31 | 753초 | 26 |
| approval-gate.py | 18 | 873초 | — |
| hooks/tool/approval_gate_detect.py | 15 | 108초 | — |
| lib/contract_tests.py | 13 | 125초 | — |

  → 낱말 오선택(paths)은 언급 형태를 좁히면 16 → 2 로 줄어든다. 큰 모듈(statusline·IV)은 형태를 좁혀도 거의 그대로다. 그래서 **함수 단위 선택이 꼭 필요하다** (§2).
- 함수 이름으로 고르면 얼마나 줄어드는지 [확인] (`grep -lw <이름> tests/test_*.py`): `_gate_regress_text` 2 · `cell_width` 1 · `_scan_jsonl` 4 · `_gate_workers` 8 · `_gate_worker_est_gb` 3 · `impact_selection` 15 · `contract_tests_for` 3 · `publish_snapshot` 3 파일.

### 1.2 `lib/independent_verifier.py` — 게이트 본체
- `:6424` `regression_gate` [확인]: 스테이징 트리(`write-tree`)를 기준으로 삼는다. `_CODE_EXT`·`_gate_input` 으로 입력을 고르고, 실패하면 HEAD worktree 기준선과 비교한다. status 는 skip/pass/preexisting/regression/blocked 중 하나다.
- `:1416-1440` `impact_selection` 은 지문 색인(`_RefIndex`)으로 고른다. `:1483-` `_impact_selection` 이 전체 회귀로 바꾸는 조건은 다음과 같다 [확인]: `_FULL_ALWAYS` (`:356` conftest·pytest.ini·tool-dispatch.py·_common.py·settings.json) · `_CONTRACT` · 의존성 선언 · 과거 결함 3건 이상(`_DEFECT_FULL :362`) · 짧은 이름 · 대량 변경 40개 초과(`_BULK_CODE_FILES :387`) · 직접 참조 8개 이상(`_FANOUT_FULL :357`). 호출 관계는 2단계까지 이름으로 따라간다.
- `:4915` `symbol_first_tests`: **바뀐 함수 이름**을 본문에 쓰는 영향 시험을 먼저 돌린다. 고른 수가 영향 시험의 절반 이상이면 쓰지 않는다 [확인]. 함수 단위 선택의 씨앗이 이미 있다는 뜻이다.
- `:4930-` `_targeted_then_full`: ① 바뀐 함수 시험 → ② 영향 시험 → ③ 나머지 전체 순서로 돌린다. 앞 단계에서 실패하면 전체로 가지 않는다 [확인].
  - 최근 게이트 c3e78eea (12-24 03:44~04:28 UTC · 2,662초) [확인]: 바뀐 함수 36 passed 13.06초 · 영향 1,118 passed 175.93초 + 시간 민감 직렬 105.89초 · 나머지 4,732 passed / 5 failed 2,029.94초 + 직렬 95.72초.
- 일꾼 결정 `:4270` `_gate_workers` [확인]
  - 명시 `ORCH_GATE_WORKERS` 의 상한은 `사용 가능 스레드 // 2` 다 (`:4276`).
  - 동적 경로는 `_gate_cpu_budget` (`:3440`)이다. 계산식은 «스레드 × (목표 80% − 현재 부하) / 100» 이고, 정책은 `sandbox-policy.json` `gate_cpu_target_pct 80` · `gate_cpu_samples 3` 이다. 여기서 개발 몫 스레드(`gate_dev_reserve_lanes 1 × threads_per_lane 2`)를 빼고, `gate_worker_threads`(현재 1)로 나눈다.
  - 메모리 상한은 이미 **일꾼당 실측 메모리**로 계산한다: `mem_cap = 여유 ÷ est_gb` (`:4340` 이후). `_gate_worker_est_gb :3645` 는 이력(`state/gate-worker-peak.jsonl`)의 일꾼당 최대 RSS × 1.2 로 구하고, 표본이 부족하면 1GB 를 쓴다.
  - **«스레드 ÷ 4» 고정 상한은 코드에서 찾지 못했다** [확인: `÷ ?4`·`// ?4` grep 결과 게이트 관련 0건]. 사용자 요구 5번이 가리키는 곳이 다른 데(예: 사람이 붙인 `ORCH_GATE_WORKERS`)인지는 [미확인] — 구현 1단계 전에 실제 게이트 로그의 `parallel.why` 로 확인한다.
  - 조각마다 다시 판정하는 기능은 `_gate_rechunk_batches :4696` 에 있다 (`ORCH_GATE_RECHUNK=1` 일 때만 · 기본 꺼짐) [확인].
- 같은 트리 결과 재사용: `gate-isolated.py:141` `reusable` 은 tree·status pass·head·env 가 같으면 재사용한다. 같은 트리가 돌고 있으면 `_wait_and_share :240` 로 결과를 나눠 쓴다 [확인].

### 1.3 `.claude/scripts/gate-isolated.py` — 격리·스냅샷·게시
- `:290` `run`: 트리마다 worktree 를 만들어 `regression-gate` 를 돌린다. 메인 작업 트리 개발은 계속할 수 있다 [확인].
- `:467` `snapshot`: 인덱스 사본으로 `commit-tree` 를 만들어 `refs/orch-gate/<12자>` 에 둔다 (HEAD·인덱스는 그대로). 부모는 `_pending_tip :446`, 즉 «통과한» 스냅샷만 고른다 [확인].
- `:607` `publish_snapshot`: 한 잠금 안에서 ①기록 ②통과 결과 ③브랜치 끝이 조상인지 ④중간 커밋도 전부 자기 통과가 있는지 ⑤원격 추적이 조상인지 ⑥커밋 훅을 확인한다. 그다음 `update-ref <현재 브랜치> <sha> <옛 값>` 으로 **빨리 감기만** 한다. 대상은 **지금 체크아웃한 브랜치뿐**이다 (`symbolic-ref HEAD` · `:632-635`) [확인].
- `:745` `run_bundle`/`bundle_plan`: 완료된 작업 파일을 묶어 게이트 1회로 돌린다. `bundle_suspects :735` 는 실패 시험과 이름이 닿는 작업을 [추정] 후보로 낸다 [확인].
- 기록: `.claude/logs/gate-reuse.log` (run·reuse·share-*·gate-published·publish 이벤트 · JSON 줄) [확인].

### 1.4 `.claude/scripts/verify-change.py`
- 수정 파일 → `contract_tests.contract_tests_for` 로 계약 시험을 고른다. 기준 판 worktree 에서는 새 시험이 실패하고 현재 판에서는 통과해야 하며, 계약 시험 회귀가 0 이어야 한다. JUnit XML 로 시험별 결과를 읽는다 (`:1-20` docstring) [확인]. 개발 차선의 «영향 시험» 실행기로 그대로 쓸 수 있다. 다만 선택기가 `contract_tests_for` 라서 §1.1 의 과다 선택을 그대로 물려받는다.

### 1.5 커밋 훅 — 코드 커밋에 요구하는 것
- `.claude/hooks/pre-commit-full-check.sh` (PreToolUse Bash · `git commit` 감지) [확인]
  - §0 `:79-86` 보고서·state.json 동기화
  - §1 `:89-104` plugins/hooks/scripts/setup 을 바꾸면 **guide.txt 필수** + CLAUDE.md AUTO-STATS
  - §2 marketplace · §3 새 hook 은 settings.json · §4 setup 모듈은 BUILD.md
  - **§6 `:148-182`**: 코드·정책 파일을 스테이징하면 `.claude/state/regression-gate.json` 의 tree(또는 code_tree 지문)가 지금 스테이징과 같아야 하고 status 가 `pass|preexisting|skip` 이어야 한다. **이것이 «커밋마다 전체 게이트» 의 원인이다.** 브랜치는 보지 않는다.
  - §7 상태줄 구조 → `design-gate.py check statusline` · §8 최근 커밋 되돌림 차단
- `.git/hooks/pre-commit` (git 자체 훅): guide.txt · 인코딩 검사 · 파일 크기 한도. `.git/hooks/pre-push`: 원격별 파일 크기 한도 [확인].
- 비밀값: `.claude/hooks/secret-scan.sh:17` 이 `*git*commit*|*git*push*` 에 반응하고, `pre-commit-secrets.sh` 도 있다 [확인]. **push 에도 검사가 돈다.**

### 1.6 push 규칙 (`approval-gate.py` · `hooks/tool/approval_gate_detect.py`)
- `approval-gate.py:170` `_PLAIN_PUSH_RE`: `git push [-q|-u] origin <브랜치>` 형태에서 브랜치 이름에 `/` 를 허용한다. `:214` 이 형태면 위험 아님(None) [확인].
- 실제 실행 결과 [확인] (`approval-gate.py detect`):

| 명령 | 결과 |
|---|---|
| `git push origin wip/2026-12-24` | null (자동 허용) |
| `git push -u origin wip/2026-12-24` | null (자동 허용) |
| `git push origin main` | null (자동 허용) |
| `git push origin HEAD:wip/2026-12-24` | irreversible (승인 필요 · 콜론 refspec) |
| `git push origin +wip/2026-12-24` | irreversible (승인 필요 · 강제) |

- `approval_gate_detect.py:1321-1340` `routine_checks` (`cd <저장소> && git push` 형태) [확인]: 명령에 쓴 브랜치는 **현재 브랜치와 같아야** 한다. 분리 HEAD 는 거부한다. `_push_head :692` 는 해시·`--all`·`--mirror`·`@{` 를 거부한다.
  → **개발 차선은 wip 브랜치를 체크아웃해서 커밋하고 `git push origin wip/<날짜>` 로 단독 push** 해야 승인 없이 지나간다. `HEAD:wip/…` 형태는 쓰지 않는다.
- GitHub Actions [확인]: `security-scan.yml`·`test-matrix.yml` 은 `branches: [main, develop]` 만 대상이다. wip push 는 CI 를 돌리지 않는다. `auto-review.yml` 은 PR 에서만 돈다. → wip push 를 해도 CI 비용은 0 이다.

### 1.7 게이트 횟수·시간 실측 [확인]
- `.claude/state/regression-gate.*.json` 의 `gate_timing` (트리별 파일이라 같은 트리를 다시 돌리면 덮어쓴다 → **하한값**):

| 날짜 | 횟수 | 합계 |
|---|---|---|
| 12-19 | 27 | 739분 |
| 12-20 | 19 | 505분 |
| 12-21 | 35 | 732분 |
| 12-22 | 18 | 930분 |
| 12-23 | 13 | 595분 |
| 12-24 (오전) | 4 | 171분 |

- `gate-reuse.log` 의 `run` 이벤트 (격리 게이트만): 12-19 29 · 12-21 37 · 12-22 22 · 12-23 15. 사용자가 적은 «12-22 29회» 와 세는 기준이 다르다 [추정: 직접 실행한 regression-gate 포함 여부]. 설계에서는 **세는 기준 하나**를 정한다 (§3.6).
- **시험 시간 합이 부하에 따라 3배까지 흔들린다** [확인]: 같은 시험 약 5,950건인데 e634af36 의 `file_sec` 합은 5,575초, c3e78eea 는 16,456초다. 예산 «7,700초» 를 그대로 판정 기준으로 쓰면 부하만 달라져도 통과·실패가 갈린다 → §5.4 에서 측정 조건을 고정한다.
- 시간 상위 15개 파일 (c3e78eea · 합 16,456초 중 **50.8%**) [확인]: test_gate_r375_b2 1,372 · test_r325_ai_collab 1,369 · test_phase20_v10_safety 1,272 · test_r375g_merge_force_backup 608 · test_52603ca4_decision_unit_20261214 587 · test_review_queue_r375 469 · test_r375j_memory_admission 447 · test_r354_collab_queue 381 · test_setup_module_rc_20261218 337 · test_r375_90_web_control_20261214 315 · test_report_index_isolation 284 · test_phase17_ops_fixes 254 · test_broker 228 · test_r375_79_git_autopull 225 · test_r258_own_cleanup 212 (초).

### 1.8 시험 자산 실측 [확인]
- 시험 파일 428개 (`.claude/scripts/tests/test_*.py` · 사용자 수치 340 은 옛 값) · 시험 함수 4,513 · 수집 6,354건 (매개변수 포함)
- `pytest --collect-only` 전체 = **27.7초** (pytest 내부 보고 21.95초) · 파일 1개(test_broker) = 2.4초 (내부 0.44초 · 나머지는 인터프리터 시작과 플러그인 적재)
- `git init`/`"init"` 사용 153곳·69파일 (사용자 수치 154 와 같음) · 중첩 pytest(`-m pytest`·`pytest.main(`) 34파일 · `subprocess.run/Popen/...` 989줄 · `sys.executable` 383줄 · pytester 사용 0
- 리뷰 번호로 이름 붙은 파일(`test_r\d+`·8자리 16진·r375·phase) 217개 · 단언이 없어 보이는 시험 함수 28개 (AST 휴리스틱 · assert·raises·fail 없음 · 사용자 수치 50 과 기준이 다름 [추정])
- 설치 확인: pytest-xdist 3.8.0 · coverage 7.18.0 · pytest-cov 있음 · **mutmut 없음** · pytest-testmon 없음 · pytest-timeout 없음
- `pytest.ini` 의 `--strict-markers` 등록 표식: unit·integration·smoke·slow·hook·mcp. **`nightly` 는 없다** → 쓰려면 등록부터 해야 한다.

### 1.9 마이크로 측정 [확인] (scratchpad 임시 폴더 · 15회 평균)
| 동작 | 시간 |
|---|---|
| `git init -q` + `config` 2회 | 121.5ms |
| 같은 템플릿 저장소 `shutil.copytree` | 16.4ms (`git status` 정상 rc=0) |
| `python -c pass` | 76ms |
| `python -X utf8 -c "import json,re,subprocess,pathlib"` | 182ms |
| 시험 1개짜리 중첩 pytest (하위 프로세스) | 2.75초 |
| 같은 시험 `pytest.main` (같은 프로세스) | 0.733초 |
| test_broker.py 27건 그냥 실행 | 281.1초 |
| test_broker.py 27건 `--cov --cov-context=test` | 217.3초 (부하 변동이 커서 커버리지 비용은 이 값으로 판정 불가 · 문맥 52개·측정 파일 247개 기록) |

- 템플릿 복사의 실제 효과: 사용자 수치(126ms → 0.8ms)와 달리 **이 PC 에서는 121.5 → 16.4ms** 였다 [확인]. 153곳이 각 1회만 부른다고 치면 줄어드는 시간은 약 16초다. 전체(5,575~16,456초)의 0.3% 아래라 **효과는 작다** [추정: 반복문 안에서 부르는 곳이 있으면 더 커짐]. 비용이 작으니 B 단계 첫 작업으로 두되, 기대는 낮게 잡는다.
- 중첩 pytest: 호출 1회당 약 2초씩 준다 [확인: 2.75 → 0.73]. 34파일의 호출 횟수는 [미확인] → B2 단계 전에 `--durations` 로 센다.

---

## 2. 영향 시험 60초 달성안

### 2.1 예산 근거
- 시험 1건 평균은 0.94초(e634 · 5,575초/5,951건) ~ 2.76초(c3e78 · 부하) [확인]. 파일 1개를 띄우는 비용은 2.4초 (수집) [확인].
- 60초 = 수집 약 5초 + 실행 약 55초 → **nodeid 20~50건** 정도 [추정]. 파일 단위로는 불가능하다: test_broker 한 파일이 281초다 [확인].
- 그래서 **선택 단위를 파일에서 nodeid 로 바꾸는 것**이 핵심이다.

### 2.2 선택 순서 (위에서부터 처음 답이 나오는 것)
1. **커버리지 지도** `nodeid → {소스 파일: [함수]}` 에서, 바뀐 함수(diff hunk 가 닿은 `def` 범위)를 실행한 nodeid
2. 지도에 없는 파일·함수 → `symbol_first_tests` 규칙(바뀐 함수 이름을 단어 경계로 쓰는 시험 파일) 안에서, 그 이름을 본문에 쓰는 **시험 함수만** 고른다 (AST 로 함수 본문 검사 → nodeid)
3. 그래도 0건이면 → `contract_tests_for` 에 **언급 형태 제한**을 둔다 (import·`from … import`·`이름.py` 경로·`이름.속성(` 호출). 주석·일반 문장 낱말은 제외한다 (paths 16 → 2 실측)
4. 바뀐 시험 파일 자체 → 그 파일에서 바뀐 시험 함수만 (diff hunk)
5. 전체 회귀 조건(`_FULL_ALWAYS` 등)에 걸리면 → 개발 차선에서도 막지 않는다. 대신 «통합 게이트 필수» 표시만 남긴다 (커밋은 허용 · main 반영은 어차피 전체 게이트).

### 2.3 커버리지 지도 만들기·갱신
- 만드는 곳: **야간 통합 게이트 1회**에만 `--cov=.claude/scripts --cov-context=test` 를 붙인다 (coverage 7.18 · pytest-cov 설치됨 [확인]). 낮 게이트 3회는 지금처럼 돌린다 (부하를 늘리지 않음).
- 저장: `.claude/state/impact-map/<code_tree 지문>.json`. 형식은 `{"tree":…, "built_at":…, "funcs": {"path::qualname": ["nodeid", …]}}`. 원본 `.coverage` 는 버리고 함수 단위로만 남긴다 (줄 번호는 커밋마다 밀리므로 `qualname` 으로).
- 함수 범위: `ast` 로 각 소스의 `def`/`class` 줄 범위를 구한다 → 측정 줄을 함수로 묶는다.
- 낡은 지도: 지도의 지문 ≠ 지금 트리일 때 처리 — 지도 생성 이후 바뀐 파일의 함수는 지도를 믿지 않는다 (2단계 규칙으로 보충). 바뀌지 않은 파일은 지도를 그대로 쓴다.
- **사각지대** [확인 근거 · 대책은 추정]: 시험이 하위 프로세스(989줄·`sys.executable` 383줄)로 실행한 코드는 기본 커버리지에 잡히지 않는다. coverage 7.18 설정에 `patch` 옵션이 있다 [확인: 설치본 `coverage/config.py` 에 `self.patch`]. `patch = subprocess` 로 하위 프로세스까지 잡을 수 있다는 것은 [추정 · 공식 문서 본문 미확인 — 구현 전에 `independent_verifier.py external-evidence coverage <url> 7.18.0 read …` 로 기록]. 하위 프로세스의 실행이 어느 시험 문맥으로 기록되는지는 [미확인]. 그래서 **하위 프로세스를 띄우는 시험은 2·3단계 이름 규칙으로 항상 보충**한다 (지도만 믿지 않음).
- 지도 생성 비용: test_broker 비교로는 판정할 수 없었다 (부하 변동이 더 큼) [확인]. 야간 게이트 1회에서 `gate_timing.duration_sec` 를 전날과 비교해 기록한다.

### 2.4 60초를 넘을 때
- 고른 nodeid 들의 예상 시간(`_file_sec_history` 실측 ÷ 파일 안 시험 수)을 합해 60초를 넘으면 실측이 짧은 것부터 채운다. 남는 nodeid 는 «통합 게이트로 미룸» 목록에 적는다 (커밋 기록에 남김 · 숨기지 않음).
- 2대 일꾼(개발 몫 `gate_dev_reserve_threads_per_lane 2` [확인])으로 `-n 2 --dist load` 를 쓴다. 대상이 20건 미만이면 직렬 (`GATE_PARALLEL_MIN_FILES` 와 같은 취지).

### 2.5 역검증
- 고친 파일 3종(statusline_context·independent_verifier·paths)에 대해 «지금 선택기 vs 새 선택기» 를 같은 diff 로 돌린다. 지난 2주 게이트의 `new_failures` 가운데 새 선택기가 **놓쳤을** nodeid 수를 센다 (놓침 0 이 목표 · 놓친 것은 사례로 기록).

---

## 3. 두 차선 흐름

### 3.1 브랜치
- `wip/<YYYYMMDD>` (예: `wip/20261224` · `_PLAIN_PUSH_RE` 문자 집합 안 [확인]). 하이픈 날짜 `wip/2026-12-24` 도 허용된다 [확인: detect null]. 둘 중 하나로 고정한다 → **`wip/2026-12-24`** (사용자 예시 형태).
- 그날 처음 만들 때의 시작점: «main 끝» 과 «어제 wip 끝» 중 **앞선 쪽**이다. 어제 wip 에 main 으로 못 간 커밋이 남아 있으면 그것을 이어받는다 (버리지 않음 · main 은 항상 wip 의 조상).
- 개발은 wip 브랜치를 체크아웃해서 한다 (`routine_checks` 의 «명령 브랜치 = 현재 브랜치» 조건 [확인]).

### 3.2 개발 차선
1. 수정 → `impact-gate` (§2) 를 돌려 `.claude/state/impact-gate.json` 에 `{tree, code_tree, status, nodeids, sec, deferred}` 를 기록한다.
2. `git commit` → `pre-commit-full-check.sh` §6 이 **현재 브랜치가 `wip/*` 이면** `impact-gate.json` 의 tree/code_tree 와 status 를 본다. `main`(그 밖 브랜치) 이면 지금처럼 `regression-gate.json` 을 본다. 나머지 §0~§5·§7·§8 은 그대로 둔다 (guide.txt·비밀값·되돌림 차단 유지).
3. 커밋 직후 `git push origin wip/<날짜>` 를 단독 명령으로 실행한다. secret-scan(push) 과 pre-push 크기 검사가 그대로 돈다. 첫 push 만 `-u` 를 붙인다.
4. Stop 계약 시험 게이트(`request-ledger._cmd_gate_core`)는 `impact-gate` 실행을 «통과한 실행» 으로 인정해야 한다. 그러려면 `contract_tests._verdict` 가 읽는 pytest 요약 줄을 impact-gate 도 같은 형식으로 출력하면 된다 (새 인정 경로를 만들지 않음).

### 3.3 통합 차선 (예약 실행)
- 시각: 12:00 · 18:00 · 23:00 + 야간 03:00 (야간 = 지도 생성 + nightly 표식 시험 포함 + 일꾼 상한 높임). 시각은 `sandbox-policy.json` `integration_slots` 로 둔다 (하드코딩 X).
- 예약 방식: 이 PC 는 `~/.claude/NO-SCHTASKS` 가 있다 [확인: 파일 존재] → 작업 스케줄러는 쓰지 않는다. 대신 두 겹으로 한다:
  1. **세션 크론** — 세션 시작 첫 동작에서 크론을 다시 등록한다 (기억 `feedback_self_defect_check_10min` 과 같은 방식). 각 시각에 `gate-isolated.py --integrate --slot <HH:MM>` 를 백그라운드로 실행한다.
  2. **늦은 따라잡기** — 기존 UserPromptSubmit/Stop 디스패처 안에서(새 hook 아님) «지난 시각이 지났는데 그 시각 표식이 없으면 1회 시작». 놓친 시각이 여러 개면 **1회로 합친다**.
  - 표식: `.claude/state/integration-slots/<날짜>.json` `{slot: {tree, started, ended, status}}` — 이 표식이 «하루 4회» 의 단일 계수 기준이다.
- 입력: 시각이 됐을 때의 `refs/heads/wip/<날짜>` 끝 커밋 트리. 커밋된 트리라 `snapshot` 은 필요 없다 (`git rev-parse wip^{tree}`).
  - 그 트리 = main 끝 트리이거나 이미 통과한 트리면 시작하지 않는다 (`reusable` 재사용 [확인]).
  - 이미 통합 게이트가 돌고 있으면 새로 시작하지 않는다 (사용자 요구 · 다음 시각에 같이 돌림). 기존 `gate-isolated.lock` 의 BUSY 판정 [확인 :332-348] 을 «기다림» 대신 «건너뜀 + 기록(skip-busy)» 으로 쓴다.
- 통과 시 main 반영 (**빨리 감기만 · 병합 커밋 없음** — 이 규칙은 main 에만 적용 · wip 에는 main 을 합치는 병합 커밋을 허용):
  - (12-24 임시 검토자 ①) 게이트 중 main 에 **문서만** 추가된 경우: main 을 wip 에 병합(rebase·강제 push 금지) → 병합 커밋의 코드 지문이 통과 결과의 `code_tree` 와 같으면 재게이트 없이 main 빨리 감기. 이 병합 커밋은 영향 시험 기록 대신 «코드 지문 동일» 로 통과 인정 (커밋 훅·P3 push 검사와 같은 기준 · 12-24 722fb4d1 실사례: 게이트 트리 b0b14751 ≠ 커밋 트리 6cadf4a5 · 지문 32a528dc 동일)
  - `publish_snapshot` 은 현재 브랜치만 감는다 [확인] → `--target main` 인자를 추가한다. 그 안의 확인 ①~⑥ 은 그대로 둔다. 확인할 것: main 이 wip 끝의 조상인지 · 원격 `origin/main` 이 조상인지 · 커밋 훅(main 기준 = 전체 게이트 기록 일치). 그다음 `update-ref refs/heads/main <wip 끝> <옛 main>` 을 실행한다.
  - 그 뒤 `git push origin main` 단독 실행 [확인: detect null]. 체크아웃은 wip 그대로 둔다. `cd` 없는 단독 push 는 `routine_checks` 의 브랜치 대조를 거치지 않는다고 [추정] — 구현 전에 실제 PreToolUse 경로로 실행해 확인한다. 막히면 «main 을 잠깐 체크아웃 → push → wip 복귀» 로 대신한다 (작업 트리 변경 없음 · 같은 트리).
  - 중간 커밋 검사(`publish_snapshot` ④ «중간 커밋도 자기 통과»)는 wip 의 커밋마다 전체 통과를 요구하게 되어 두 차선과 맞지 않는다 → `--target main` 경로에서는 «끝 트리의 전체 통과 + 각 중간 커밋의 impact-gate 기록» 으로 바꾼다. 이것이 사용자 결정 «main 반영은 게이트 통과 뒤만» 을 지키는 최소 조건이다.
- 실패 시 원인 커밋 좁히기:
  1. 신규 실패 nodeid 목록 F (게이트 `new_failures`) 를 얻는다.
  2. `main..wip` 커밋 목록 C (오래된 → 새 순서). 각 커밋의 impact-gate 기록에서 F 와 겹치는 nodeid 를 고른 커밋을 1차 용의자로 둔다 [추정 수준].
  3. 확인: 임시 worktree 에서 `git bisect run pytest <F>` 를 돌린다 (F 만 · 길이 log2(|C|) 회). 결과 = 처음 실패한 커밋 [확인 수준].
  4. 보고: 그 커밋 SHA·메시지·실패 nodeid·bisect 기록 경로 (`.claude/state/integration-slots/<날짜>.json` 의 `culprit`). main 은 움직이지 않는다.
  5. 고친 커밋이 wip 에 쌓이면 다음 시각에 함께 돈다 (되돌리기·이력 재작성 없음 · 강제 push 없음).
- 하루 횟수·합계 표시:
  - 점검 보고: `gate-isolated.py --day-stats` 가 표식 파일에서 `N회 · 합계 M분 · 목표 4회` 를 낸다.
  - 상태줄: 레이아웃이 동결돼 있으므로 **기존 검증 줄 값 끝에만** ` · 게이트 오늘 N회 M분` 을 붙인다 (`statusline_context.py:3176` `verify_line` · 새 줄·새 라벨 없음). 커밋 훅 §7 `design-gate.py check statusline` 이 구조 변경 여부를 판정한다. 값 추가가 «구조 변경» 으로 잡히면 해제 사유를 기록한다 [미확인: design-gate 가 값 길이를 구조로 보는지].

### 3.4 수동 실행
- «지금 통합해» 지시 → `--integrate --slot manual`. 하루 4회 계수에 포함한다 (넘으면 보고만 하고 실행은 함 · 사용자 지시 우선).

### 3.5 main 코드 반영은 통합 게이트 한 경로만 (12-24 임시 검토자 3번 정정)
- 근거 [확인]: 12-24 16:01 다른 세션이 main 에 코드(67805607 · independent_verifier.py `_RX_FAILED`)를 직접 올려, 게이트 중이던 스냅샷 d6524d1a 가 게시 불가가 됐다 (`--publish` = «main 끝이 스냅샷의 조상이 아님» 거부 · 안전장치 정상 동작).
- 규칙: **A5 이후 main 에 코드를 넣는 길은 통합 게이트 하나뿐이다.** 게이트 수정 같은 긴급 코드도 main 에 직접 올리지 않고 wip 에 커밋한 뒤 `--integrate --slot manual` 로 통합한다. A5 전에는 «게이트 중인 스냅샷이 있으면 다른 세션은 main 에 코드를 직접 올리지 않는다».
- 문서는 게이트 중에도 `doc-publish.py` 로 게시한다 (모아 두지 않음). 게이트 뒤 코드 반영은 `--publish` 가 아니라 코드 지문이 같은 일반 커밋 경로로 한다.
- 통합 게이트 시작 때 `origin/main` SHA 를 기록한다. 게이트 중 main 코드 지문이 바뀌면 끝까지 돌지 않고 **조기 중단 → 새 main 위에서 다시 시작**한다 (문서만 바뀐 경우는 지문이 같으므로 계속).
- 반례 시험 (A5 완료 조건에 추가): 통합 게이트 중 다른 clone 이 main 에 코드 push → ① 옛 결과로 main 이 움직이지 않음 ② 게이트가 조기 중단을 기록 ③ 새 main 기준으로 다시 시작.
- 재시작 뒤 main 이 또 바뀌면 (12-24 임시 검토자 보완): 두 번째 조기 중단에서는 다시 시작하지 않고 **다음 예약 시각으로 미루고 사용자에게 알린다** (무한 재시작 방지 · 같은 시각 재시작은 1회) · 반례 시험: 재시작 직후 main 코드 push 를 한 번 더 주입 → 재시작 0회·미룸 기록·알림 1건.
- 원격 확인 (12-24 임시 검토자 ③): 시작 직전 · 게이트 중 일정 간격(설정값 `integration_fetch_interval_sec` · sandbox-policy.json) · 게시 직전에 fetch. 게이트 중 fetch 실패 = 계속 진행하고 기록 · 게시 직전 fetch 실패 = 게시하지 않고 결과만 보존(다음 시각에 같은 결과로 재시도 · 코드 지문이 같으면 재게이트 없음)
- 추가 반례 시험: ① 게이트 중 문서 push 3회 → 게이트 1회로 main 반영 ② 게시 직전 네트워크 끊김 → main 불변 · 결과 보존 ③ push 거부 → 로컬 main 복구
- 실패 경로 표 (시작 SHA 기록 = 상태를 남기는 변경 · 12-24 설계 검증에서 표 누락 발견 → 추가):

| 시점 | 남는 것 | 다음 실행이 보는 것 | 반례 시험 |
|---|---|---|---|
| 만드는 시점 | 통합 게이트 시작 때 실행 표식(running.json)에 `main_sha`·`code_fp` 를 함께 원자 저장(임시 이름 → os.replace) | — | 표식에 두 값이 없으면 게이트 시작 거부 |
| 정상 종료 | 결과 파일 원자 저장 → 그다음 표식 삭제 (A1 순서 그대로) · 결과에 `main_sha`·`code_fp` 기록 | (12-24 임시 검토자 ② 교체) **지금 origin/main 의 코드 지문 ≠ 시작 때 `code_fp` 이면 게시 거부** · 빨리 감기 직전 «지금 main 이 wip 의 조상» 도 확인 (종전 «시작 main 이 지금 main 의 조상» 은 다른 PC 가 코드를 추가해도 늘 참이라 거부하지 못함 — 재현) | 통과 뒤 다른 PC 가 main 에 코드 push → 지문 불일치로 거부 · 문서만 push → 지문 같아 ① 경로 |
| 예외 | 표식 유지 + `logged` 표시 (A1) · 조기 중단(지문 변경)도 이 경로 = 결과 status `aborted_main_moved` | `aborted_*` 는 통과 근거 아님 · 새 main 으로 1회 재시작 | 지문 변경 주입 → aborted 기록·main 불변 |
| 강제 종료·정전 | 표식만 남음(pid 없음) | `_note_interrupted` 가 «중단됨» 기록 후 새 main 기준으로 시작 (옛 `main_sha` 재사용 안 함) | 표식만 남긴 채 다음 실행 → interrupted 1행·재시작 |
| 반쯤 쓴 결과 | 임시 이름 파일만 남음 (os.replace 전) | 임시 이름은 결과로 읽지 않음 | 임시 파일만 둔 채 게시 → 결과 없음 거부 |
| main 을 옮긴 뒤 push 거부·실패 (12-24 ④) | 로컬 main 만 앞섬 | 로컬 main 을 옛 값으로 되돌림(`update-ref refs/heads/main <옛 main> <새 main>`) · 결과 파일 보존 · 사용자 알림 | push 를 거부시킨 채 게시 → 로컬 main 복구·결과 보존 |
| 재시작 횟수 (12-24 ④) | `integration-slots` 표식에 시각별 재시작 횟수 저장 (원자 저장) | 프로세스가 죽거나 PC 가 꺼져도 같은 시각 재시작 1회 유지 · 두 번째 지문 변경 = 다음 시각 + 알림 | 재시작 1회 뒤 강제 종료 → 다시 켜도 재시작 0회 |

---

## 4. 바꿀 파일·크기·순서 (작게 나눠 하나씩 push)

| 단계 | 파일 | 변경 (추정 줄) | 역검증 |
|---|---|---|---|
| **A1 횟수 계측** | gate-isolated.py (`--day-stats` · 표식 파일 쓰기) | +60 | 임시 저장소에서 게이트 2회 → 표식 2행·합계 일치 / HEAD 판에는 명령이 없어 실패 |
| **A2 영향 시험 실행기** | lib/independent_verifier.py (`impact-gate` 하위 명령 · `_targeted_then_full` 의 1·2단계 재사용 · 60초 예산 · 기록) | +120 | 고친 파일 3종 실측 시간·건수 기록 · 기존 `test_*regression_gate*`·`symbol_first` 계약 시험 전후 실행 |
| **A3 선택 축소** | lib/contract_tests.py (언급 형태 제한 · 함수 단위 nodeid) | ±60 | paths 16→2 재현 · 기존 contract_tests 시험 13파일 전후 · 지난 `new_failures` 놓침 수 |
| **A4 커밋 훅 분기** | hooks/pre-commit-full-check.sh §6 (`wip/*` → impact-gate.json) | +25 | 임시 저장소: wip 에서 impact 기록만 있으면 통과 · main 에서는 같은 기록으로 **차단** (HEAD 판은 wip 도 차단) |
| **A5 통합 실행** | gate-isolated.py (`--integrate --slot` · busy 건너뜀 · `--target main` 빨리 감기 · bisect 좁히기) | +200 | 임시 저장소 4장면: 통과 → main 빨리 감기 / 실패 → main 그대로 + 원인 커밋 일치 / 실행 중 새 커밋 → 새 게이트 0 / 같은 트리 → 재사용 |
| **A6 예약** | sandbox-policy.json (`integration_slots`) · 기존 프롬프트 디스패처의 따라잡기 함수 | +40 | 시계를 주입하는 시험: 놓친 시각 3개 → 1회 시작 |
| **A7 표시** | statusline_context.py `verify_line` 값 | +15 | design-gate check · 동결 11줄 배치 시험 · 값 있음/없음 두 경우 |
| **B1 템플릿 복사** | tests/conftest.py (세션 범위 템플릿 저장소 fixture) + `git init` 153곳 교체 (파일별 커밋) | +30 / 파일당 ±3 | 교체 전후 해당 파일 시간 비교(같은 조건 3회 중앙값) · 시험 결과 동일 |
| **B2 중첩 pytest** | 34파일 → `pytester.runpytest_inprocess` (pytest.ini `-p pytester` 필요 · 프로세스 격리가 목적인 시험은 제외) | 파일당 ±10 | 전후 시간 · 결과 동일 · 제외 목록 사유 |
| **B3 하위 파이썬** | 상위 15개 파일의 `subprocess.run([sys.executable, 스크립트])` → 함수 호출 (프로세스 경계·종료 코드·환경 변수 계약을 보는 시험은 유지) | 파일당 ±20 | 파일 시간 전후 · 커버리지 같음 |
| **B4 일꾼** | sandbox-policy.json 만 (`ORCH_GATE_RECHUNK` 기본 켜기 검토 · 메모리 상한은 이미 실측 기반 [확인]) | ±5 | 게이트 2회 비교 (시간·peak_mb) |
| **C1 nightly** | pytest.ini `markers` 에 nightly 등록 · 낮 게이트는 `-m "not nightly"` · 야간은 전부 | +3 / 표식 대상별 | 낮 게이트 수집 수 감소 = nightly 표식 수 · 야간 수집 = 전체 |
| **C2 통합·정리** | 리뷰 번호 시험 217개 → 기능별 파일 + `parametrize` (기능 1개씩) · 단언 없는 28개 | 묶음별 | 합치기 전후 `coverage json` 의 줄 집합 같음 · mutmut (설치 필요 · requirements 추가 = 의존성 변경 → 전체 게이트) 검출 수 같거나 많음 |

- 순서: A1 → A2 → A3 → A4 → A5 → A6 → A7 → B1 → B2 → B3 → B4 → C1 → C2 (사용자 «착수 순서: 횟수 → 템플릿 → in-process → 하위 파이썬 → 회차 통합» 과 같음).
- **A4 전까지는 커밋마다 전체 게이트가 그대로 필요하다.** A1~A3 은 기존 경로로 커밋하고, A4 커밋부터 두 차선이 켜진다.
- A4·A5 는 `pre-commit-full-check.sh`·gate-isolated.py 를 바꾸므로 `_FULL_ALWAYS` 에 걸리지 않아도 영향이 크다 → 각 커밋마다 전체 게이트 1회로 들여보낸다.
- B1~C2 의 전후 1회 시간 비교 (완료 조건): 같은 조건(§5.4)의 게이트 1회 `gate_timing.duration_sec` 와 `file_sec` 합을 증거 문서에 남긴다.
- 커밋마다 guide.txt 한 줄과 CLAUDE.md AUTO-STATS 를 함께 올린다 (훅 §1 [확인]).
- 변경 예산: NEW 0 (새 hook·rule·파일 없음 · 하위 명령 추가) · CHANGE 는 파일 기준 7개(A 단계) — 세션 상한 5 를 넘는다 → **세션 2개에 나누거나 사용자 승인으로 상한 해제**.

---

## 5. 위험·반례

| # | 반례 | 영향 | 대책 |
|---|---|---|---|
| 1 | **두 세션이 같은 wip 에 동시에 커밋** | 같은 작업 트리면 인덱스 경합 · 다른 작업 트리면 push 거부(원격 앞섬) | 한 저장소 = 한 작업 트리 원칙 그대로 · push 거부 시 `git pull --ff-only` 후 재시도 (rebase·강제 push 없음) · 하위 에이전트 worktree 는 병합 때 메인이 커밋 |
| 2 | **wip 와 main 갈라짐** (main 에 직접 커밋 · 원격 main 이 앞섬) | 빨리 감기 불가 | A5 이후 main 직접 코드 커밋 금지(긴급 수정도 wip → `--slot manual` · §3.5) · A5 전에는 전체 게이트 필수(A4 분기 · main 유지) · `--target main` 이 «main 이 wip 의 조상» 아님을 거부(사유 출력) · 해결은 main 을 wip 에 병합하는 커밋(일반 커밋 · 강제 없음) · **문서만 바뀌었으면 같은 회차에 코드 지문 동일로 반영(§3.3 ①)** · 코드가 바뀐 경우만 → 다음 시각 |
| 3 | **게이트 도중 PC 재부팅·세션 종료** | 표식이 «시작만» 으로 남음 · 잠금 파일 잔존 | 표식 `started` 만 있고 pid 가 없으면 «중단» 으로 기록(성공 아님) · 따라잡기가 다음 기회에 1회 다시 시작 · 잠금은 OS 잠금이라 프로세스와 함께 풀림 [확인: proc_lock 사용] · 남은 `running.json` 14개(전부 pid 없음 [확인])는 정리 대상 |
| 4 | **영향 시험이 놓친 회귀** | wip 에는 깨진 커밋이 들어가고 main 은 통합 게이트가 막음 | main 이 지켜지는 것이 설계 목적 · 놓친 nodeid 를 지도 갱신·선택 규칙 사례로 기록 · 같은 파일 놓침 2회 → 그 파일은 «지도 불신» 으로 이름 규칙 보충 (재발 추적기) |
| 5 | **공개 저장소 비밀값·개인정보** | wip push = 즉시 공개 | secret-scan.sh(commit·push 둘 다 [확인]) · pre-commit-secrets.sh 유지 · wip 분기에서 §0~§8 중 §6 만 바꾸고 나머지는 그대로 · 고객 데이터 경로(`local_data/`) 무시 규칙 그대로 · **push 한 비밀은 되돌릴 수 없음** → push 전 검사 실패 시 push 하지 않음(지금과 같음) |
| 6 | **영향 시험 60초 초과가 일상화** | 개발 차선이 느려짐 | 예산 초과분은 «통합으로 미룸» 기록만 · 커밋은 막지 않음 · 미룬 비율을 상태 보고에 표시 |
| 7 | **시험 시간 합이 부하로 3배 흔들림** (5,575 ↔ 16,456초 [확인]) | 7,700초 예산 판정이 부하에 따라 바뀜 | 예산 판정 = **야간 게이트(다른 게이트 예약 0 · CPU 조용함)** 의 `test_execution_sec` 만 · 낮 게이트 값은 참고 · 순증가 보고 때 측정 조건을 같이 적음 |
| 8 | **커버리지가 하위 프로세스를 못 봄** | 지도로 고르면 하위 프로세스 경로 시험이 빠짐 | §2.3 — 하위 프로세스 시험은 이름 규칙으로 항상 보충 · `patch = subprocess` 는 공식 문서 확인 뒤에만 |
| 9 | **어제 wip 가 실패로 남은 채 날짜가 바뀜** | 오늘 wip 가 main 에서 시작하면 어제 커밋이 고아가 됨 | §3.1 — 시작점 = main·어제 wip 중 앞선 쪽 · 원격에 어제 wip 가 남아 있으니 유실 없음 |
| 10 | **세션 크론이 세션 종료로 사라짐** | 그 시각 게이트 누락 | 따라잡기(프롬프트 디스패처) · 하루 4회 계수는 표식 기준이라 누락이 횟수를 늘리지 않음 |
| 11 | **통합 게이트 중 다른 clone 이 main 에 코드 push** (12-24 실제 발생) | 옛 결과로 게시 시도 · 시간 낭비 | `--publish` 조상 검사가 막음 [확인] · 시작 SHA 기록 + 지문 변경 시 조기 중단·재시작(§3.5) · 반례 시험 |

---

## 6. 대안 비교 (현행 유지 포함)

| 대안 | 장점 | 위험·상충 |
|---|---|---|
| 현행 유지 (커밋마다 전체 게이트) | 모든 커밋이 검증됨 · 코드 변경 0 | 하루 13~35회 · 합계 500~930분 [확인] · 코드가 PC 에 갇힘 |
| A. 두 차선 (이 설계) | 전체 게이트 하루 4회 이하 · 커밋마다 공개 백업 · 기존 스냅샷·재사용·게시 자산 재사용 | wip 에 깨진 커밋이 들어갈 수 있음(main 은 보호) · 원인 커밋 좁히기 비용 |
| B. 스냅샷 묶음만 강화 (`--bundle` 주기 실행 · 브랜치 1개) | 브랜치 추가 없음 | 커밋 전에는 원격 백업이 없음(사용자 요구 «커밋 즉시 push» 불충족) |

선택: A. 사용자 결정이며, 사용자 완료 조건(커밋마다 wip push)은 A 만 충족한다.

## 7. 독립 반증
- 작성자: Architect 하위 에이전트 (이 문서)
- 검토자: [미정 — 작성자와 다른 주체가 A4·A5 구현 diff 를 검토]
- 시도한 반례와 결과:
  - wip push 가 승인 없이 되는가 → `detect` null [확인] · `HEAD:` 형태는 차단 [확인]
  - wip push 가 CI 를 돌리는가 → workflow branches 가 main·develop 만 [확인]
  - 일꾼 «÷4» 가 있는가 → 코드에서 못 찾음 [확인] · 원래 의도 [미확인]
  - 템플릿 복사 효과 → 121.5 → 16.4ms (사용자 수치 0.8ms 와 다름) [확인]
  - `cd` 없는 `git push origin main` 이 wip 체크아웃 상태에서 PreToolUse 를 통과하는가 → [미확인] (detect 는 null · 훅 전체 경로는 실행 안 함)
  - design-gate 가 검증 줄 값 추가를 구조 변경으로 보는가 → [미확인]

## 8. 측정 재현
- 선택 수·예상 시간: scratchpad `sel.py` (contract_tests_for + e634 file_sec) · 상위 15: `fs.py` · 마이크로: `bench.py` · 수집: `python -X utf8 -m pytest .claude/scripts/tests --collect-only -q -p no:cacheprovider`
- 원자료: `.claude/state/regression-gate.c3e78eeaae8e.json` · `regression-gate.e634af365e6c.json` · `.claude/logs/gate-reuse.log`
