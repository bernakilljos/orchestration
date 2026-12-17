# trace.py reconstruct — 격리 시험·실제 저장소 PoC (2026-12-17)

> 설계: `.ai-collab/design/self-reconstruction-20261217.md` A안 §3.1~3.5 (§3.5-2 «기존 판정기 수정» 은 범위에서 제외 · 구현 안 함).
> 이 문서의 수치는 `trace.py reconstruct` 를 이 저장소 작업본에서 읽기 전용으로 돌린 결과다. 재구성 출력은 «증거 아님» 이며, 이 문서도 판정이 아니라 측정 기록이다.
> 표기: [확인] 직접 실행·대조한 것 · [추정] 가정 포함 · [미확인] 확인하지 못한 것.

## 1. 바뀐 것

| 파일 | 내용 |
|---|---|
| `.claude/scripts/lib/trace.py` | 함수 3개 추가 — `reconstruct(ref)` (본체) · `_rc_git(args)` (git 읽기 명령 `rev-parse`·`cat-file`·`log` 만 허용) · `_rc_mem_hold()` (기존 RAM 표가 신규 0 구간이면 무거운 읽기 보류) · CLI 하위 명령 `reconstruct <R번호\|event_id\|커밋 SHA\|검토 key>` · 사용법 문구 1줄. 기존 함수(`emit`·`events`·`chains`·`_resolve`·`_mask`·`show` 등)는 고치지 않음 |
| `.claude/scripts/tests/test_trace_reconstruct_20261217.py` | 새 시험 19개 (임시 폴더 격리) |

재사용: `_resolve`(R 번호 → event_id) · `events`(추적번호의 이벤트) · `chains`(같은 단계 실패 뒤 기록) · `_mask`(비밀 가림) · `repair_sandbox.agent_counts_by_memory`(RAM 표 — 새 임계 숫자 없음).

읽는 곳(쓰기 없음): `.claude/state/request-ledger.json` · `.ai-collab/state.json` · `.ai-collab/reviews/*.md` · `.claude/logs/trace-events.jsonl` · `.claude/state/sessions.db`(`mode=ro`) · `.claude/state/regression-gate.*.json` · git 읽기 명령.

## 2. 출력 규칙 (구현된 것)

- 첫 줄은 «재구성 결과 · 증거 아님» 으로 시작. 모든 줄에 `[관측]`·`[유도]`·`[추정-글자]`·`[추정-시간]`·`[UNKNOWN]` 중 하나와 `(출처: …)`.
- 기록에 적힌 상태값은 줄 끝 «기록값:» 뒤에만 옮긴다. 자기 문장에는 판정 낱말을 쓰지 않는다 (시험으로 고정).
- 추정 연결의 후보가 2개 이상이면 하나를 고르지 않고 전부 «모호(후보 n개)».
- 시간 추정의 구간 = «요청 시작 ~ 같은 세션의 다음 요청 시작» (원장에서 얻음) · 게이트 거부 표시의 구간 = «부모 커밋 시각 ~ 이 커밋 시각» (git 에서 얻음). 고정 분·초 창, 점수 없음.
- 글자로 뽑은 16진 토큰은 `git cat-file --batch-check` 로 커밋 실재를 확인한 것만 커밋으로 잇는다. 앞자리는 같으나 값이 갈라지는 토큰은 «다른 SHA» 로 거부.
- 게이트 기록은 게이트 tree = 커밋 tree 일 때만 잇는다. `isolated.head` 만 같은 기록, 같은 시간대의 다른 tree 기록은 이유와 함께 거부.
- 요약 줄: 이은 연결 수 · 끊긴 연결(UNKNOWN) 수 · 거부 수 · 모호 수 · 이은 연결 중 가장 약한 등급.

## 3. 격리 시험 [확인]

명령: `python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_trace_events.py .claude/scripts/tests/test_trace_reconstruct_20261217.py`
결과: **60 passed** (기존 `test_trace_events.py` 41 + 새 시험 19) · 97.7초 (다른 회귀 게이트가 도는 중에 측정).

| 반례 | 시험 | 기대 동작 |
|---|---|---|
| 다른 tree 의 게이트 (head 만 같음 / 같은 시간대) | `test_commit_gate_same_tree_linked_other_tree_rejected` · `test_commit_without_gate_is_unknown_not_borrowed` | 같은 tree 만 `[유도]` 로 잇고 나머지는 거부 + 이유 · 게이트 없는 커밋은 UNKNOWN |
| 세션 혼합 | `test_session_mix_time_candidates_are_all_ambiguous` · `test_request_links_trace_session_tool_and_marks_gaps` | 두 세션 구간에 걸친 커밋 = 모호(후보 2개) · 구간 밖 이벤트 수 표시 |
| 같은 앞자리·다른 SHA | `test_same_prefix_other_sha_is_rejected_not_linked` | 요청·세션으로 잇지 않고 거부 줄 |
| 날짜를 SHA 로 오인 | `test_date_is_not_taken_as_sha` | `20261214` 는 커밋으로 잇지 않음 (입력·근거 글자 모두) |
| 시간 역전 | `test_time_inversion_blocks_time_estimates` | 역전 수 표시 · 시간 추정 연결 0 · UNKNOWN(시각 불신) |
| 중복 · 손상 줄 | `test_request_links_trace_session_tool_and_marks_gaps` · `test_corrupt_ledger_state_trace_db_are_read_failures` | 중복 접음 수 · 손상 줄 수 표시 · 손상 원장/DB = 읽기 실패 UNKNOWN |
| 충돌 (기준 이름 · 손상 판정 블록) | `test_review_key_conflict_blocks_and_unconsumed` | 양쪽 값을 모두 내고 고르지 않음 · 처리 기록 없음은 UNKNOWN |
| R 번호 재사용 · event_id 없음 · 없는 식별자 | `test_missing_ids_and_reused_r_number` · `test_event_id_input_resolves_same_as_r_number` | 모호(후보 2개) · UNKNOWN |
| 홈 경로 · 비밀 | `test_home_path_and_secret_are_masked` | 출력에 홈 경로·토큰 0건 |
| 폴더·원장·git 없음 | `test_empty_folder_no_git_no_ledger_is_unknown_without_exception` | 예외 없이 UNKNOWN · 폴더에 아무것도 만들지 않음 |
| 자원 보류 | `test_resource_hold_skips_heavy_reads_as_unknown` | 게이트·세션 DB 읽기 생략 = UNKNOWN(자원 보류) |
| 쓰기 없음 | `test_read_only_file_hashes_unchanged_and_cli` · `test_source_has_no_write_calls` | 실행 전후 원장·state·trace·DB·게이트·`.git` 파일 해시 동일 · 소스에 쓰기 호출·git 쓰기 명령 0 |
| 등급·출처·판정 낱말 | `test_every_line_has_grade_and_source_and_header` · `test_no_own_verdict_words_outside_recorded_values` | 등급 없는 줄 0 · 자기 문장에 판정 낱말 0 |
| 기존 조회 불변 | `test_existing_read_functions_unchanged` + 기존 `test_trace_events.py` 41개 | `_resolve`·`events`·`chains` 결과 그대로 |

역검증 [확인]: `trace.py` 사본(저장소 밖 임시 폴더)에 위반을 하나씩 넣고 해당 시험을 돌림 → 넣은 7종 모두 시험 실패로 잡힘
(게이트 tree 검사 제거 · 다른 SHA 허용 · 홈 경로 가림 제거 · 세션 없는 구간도 후보 · 역전 무시 · git 실재 확인 생략 · 쓰기 추가).
판정 낱말·등급 없는 줄 2종은 주입 스크립트의 치환 대상 문자열이 2곳과 일치해 실행하지 못함 → [미확인].

## 4. 실제 저장소 PoC [확인]

조건: 작업본 HEAD `1ba5f31a` 시점 · 같은 프로세스에서 사례별 3회 실행 · 다른 회귀 게이트가 도는 중 (조용한 상태의 시간은 미측정).
입력 규모: 원장 요청 629 · 게이트 파일 196 · trace 약 24.5MB · `sessions.db` 약 96MB.

| 사례 | 입력 | 소요(3회 중앙값) | 줄 수 | 이은 연결 | 끊긴 연결(UNKNOWN) | 거부 | 모호 | 가장 약한 등급 |
|---|---|---|---|---|---|---|---|---|
| 1 인수 묶음 커밋 | `d823bf34` | 5.95초 (5.89~6.14) | 16 | 5 | 2 | 0 | 7 | 추정-시간 |
| 2 검토 key | `476974b7b11dbac7` | 6.98초 (5.34~8.22) | 55 | 7 | 3 | 3 | 39 | 추정-글자 |
| 3 요청 | `R824` | 4.05초 (3.99~5.06) | 42 | 18 | 0 | 1 | 18 | 추정-시간 |

### 사례 1 — 커밋 d823bf34

- `[유도]` 커밋 → tree `8c033781f691` · 부모 1개.
- `[관측]` 협업 state `requests.R375.head_commit`·`range_tip` 이 이 커밋과 일치 (기록값 status=PARTIAL).
- `[UNKNOWN]` 이 커밋 tree 와 같은 tree 의 게이트 기록 없음 (196개 확인) → 어느 실행에서 시험됐는지 기록으로 잇지 못함.
- `[UNKNOWN]` 커밋을 만든 세션·추적번호 — 커밋 기록에 그 필드가 없음. 다른 작업본의 기록은 채우지 않음.
- `[추정-글자]` 원장 근거에 SHA 를 적은 요청 2건(R910 · R916 — R916 은 요청 시작이 커밋 뒤라 «사후 언급» 으로 표시) → 모호(후보 2개) · SHA 를 적은 trace 5개 → 모호(후보 5개) · 세션 DB 도구 호출 2건(세션 1개).
- `[추정-시간]` 커밋 시각이 들어가는 «세션이 기록된 닫힌 요청 구간» 은 R913 하나.
- 설계 §4 사례 1 과 대조: tree·게이트 없음·작성 주체 UNKNOWN·R910 글자 일치·세션 1개가 같다. 설계 때보다 후보가 늘어난 것(R916 · trace 5개)은 그 뒤에 이 SHA 를 적은 요청이 더 생겼기 때문 [추정].

### 사례 2 — 검토 key 476974b7b11dbac7

- `[관측]` 접수 기록(rid=R375 · prio=P0) · 요구 기준 3개 · 기준별 기록 6개 · 기준 변경 이력 2건.
- `[관측]` 요구 기준 이름과 기록된 기준 이름이 갈라짐 → 충돌로 표시하고 고르지 않음 (기록에만 3개).
- `[관측]` 검토 원문 `R375.md` 에 key 가 같은 판정 블록 1개 · 기준 6개 (기록값은 «기록값:» 뒤에 그대로 옮김).
- `[UNKNOWN]` 그 판정 블록을 처리한 기록 없음 (`review_approvals` 0건 · `review_items_done` 없음). 재구성은 이 사실만 보여 주고 처리하지 않는다.
- `[유도]` evidence_sha `9c4f8b4776ab` 는 git 에 커밋으로 실재 · tree `aed0fa525368`.
- **거부**: 게이트 `regression-gate.1e80bcdf029b.json` 은 `isolated.head` 가 이 커밋이지만 게이트 tree(`1e80bcdf029b`) ≠ 커밋 tree → 이 커밋의 근거로 잇지 않음. 이어서 `[UNKNOWN]` 같은 tree 의 게이트 기록 없음.
- **거부**: 기준 근거 글자의 16진 토큰 4개(`20261214`·`20261216` 등)는 커밋으로 실재하지 않아 잇지 않음.
- `[추정-글자]` 근거에 이름이 적힌 시험 파일 2개 존재 · 근거에 SHA 가 적힌 커밋 8개 → 모호(후보 8개) · key 를 적은 trace 31개 → 모호(후보 31개).
- `[UNKNOWN]` 기준 ↔ 그 기준을 실제로 돌린 시험 실행(nodeid): 근거가 자유 문장이라 잇는 필드가 없음.
- 설계 §4 사례 2 와 대조: 판정 블록 1·기준 6·요구 3/기록 6·evidence_sha 실재·그 tree 의 게이트 없음·처리 기록 없음·날짜 오인식 차단이 같다. 차이: 설계는 시험 파일 3/3 이라 적었는데 이번 정규식(`test_*.py`)으로는 2개만 뽑힘 → 나머지 1개의 표기 형태는 [미확인].

### 사례 3 — 요청 R824

- `[관측]` 원장 요청(event_id `fcd6e7ca9697b785` · 기록값 status=verified · verification=PARTIAL) · 하위 항목 15개(state=open 15) · trace 이벤트 268건(hook 23 · request 5 · tool 240) · 세션 DB 에 같은 session_id · tool_use_id 1/1 일치.
- `[관측]` 이벤트 4건의 시각이 요청 구간 밖 → 같은 추적번호에 다른 요청·세션의 작업이 섞였을 수 있음(세션 혼합)으로 표시.
- `[추정-글자]` trace·원장 글자에 적힌 커밋 14개(모호) · 게이트 파일 tree 앞자리 4개(모호).
- **거부**: 글자 토큰 22개는 커밋으로 실재하지 않아 잇지 않음.
- `[추정-시간]` 요청 구간(같은 세션의 다음 요청 시작까지) 안의 커밋 14개 — 그 시각대에 다른 세션의 닫힌 구간이 겹치지 않아 각각 후보 1개.
- 끊긴 연결 0 으로 나온 이유: 이 요청의 trace 에는 `kind=test` 이벤트가 없어 «게이트 실행 ↔ trace» UNKNOWN 줄이 생기지 않았다. 설계 §4 사례 3 은 게이트 tree(`b14d866f6b4b`)에서 출발한 조사였고, 이번 입력은 요청 번호라 범위가 다르다. 게이트 tree 를 입력으로 받는 조회는 구현하지 않았다(§6).

### 오연결 확인 [확인]

- `[관측]`·`[유도]` 줄 가운데 다음을 원본과 직접 대조했고 어긋난 것은 없었다: d823bf34 의 tree(`git log -1 --format=%T`) · R824 의 event_id·session_id(원장 원문) · 476974b7 판정 블록의 evidence_sha(검토 원문) · 게이트 1e80bcdf 의 tree·`isolated.head`(게이트 JSON).
- 3사례의 `[관측]`·`[유도]` 줄 전부를 사람이 정답표로 대조한 것은 아니다 → 전수 대조는 [미확인].
- 추정 연결은 전부 «추정» 등급이고 후보가 여럿인 것은 모두 «모호» 로 나왔다 (하나로 좁힌 추정 0건 — 사례 1 의 시간 후보 1개, 사례 3 의 시간 후보 각 1개는 후보가 실제로 1개였던 경우).
- 다른 tree 의 게이트를 커밋의 근거로 이은 줄 0건 (사례 2 에서 1건 거부).

### 쓰기 없음 [확인 · 한계 있음]

- PoC 전후 `request-ledger.json`·`.ai-collab/state.json`·`current-trace.json` 의 SHA-256 동일 · 게이트 파일 수 동일(196).
- `trace-events.jsonl`·`orca.db` 크기와 `git status` 는 PoC 도중 바뀌었다. 같은 시간에 다른 세션과 훅이 이 파일들에 기록하고 있었기 때문이며 [추정], 운영 파일만으로는 «재구성이 쓰지 않았다» 를 분리해 증명할 수 없다.
- 그래서 쓰기 없음의 증명은 격리 시험이 맡는다: 임시 폴더에서 재구성 17회 + CLI 4회 실행 전후 모든 파일(`.git` 포함) 해시 동일, 빈 폴더에서 실행 뒤 폴더가 그대로 비어 있음.

### 가림 [확인]

PoC 출력 3개에서 사용자 이름·홈 경로·토큰 패턴 검색 0건. 출력은 원장 본문·검토 본문·도구 입력 원문을 옮기지 않는다(식별자·개수·기록값만).

## 5. 설계 측정 기준 대비

| 지표 (설계 §4) | 결과 |
|---|---|
| 오연결 (반례가 관측/유도로 이어진 수 0) | 격리 시험에서 0 [확인] |
| 누락 (기록 없는 연결은 UNKNOWN + 이유) | 격리 시험에서 충족 [확인] · 실제 3사례의 정답표 전수 대조는 [미확인] |
| 쓰기 없음 | 격리 시험에서 차이 0 [확인] |
| wall time (기준선 3.1초보다 길지 않음) | **못 맞춤** — 4.05~6.98초. 프로파일: git 읽기 명령 3~5회가 회당 0.4~0.5초, 나머지는 trace 24MB 2회 읽기·게이트 196개 전체 해석·세션 DB `LIKE`. 다른 게이트가 도는 중이라 조용한 상태 값은 [미확인] |
| token / cache · 재조사 횟수 · CPU/RAM peak | 미측정 |
| 가림 | 0건 [확인] |

기준 하나(wall time)를 못 맞췄고 세 항목이 미측정이므로 PoC 결과는 **부분**이다. 운영 연결(훅·게이트·판정기에서 호출)은 하지 않았다.

## 6. 한계

1. 기록이 없는 연결은 잇지 못한다 — 다른 작업본·다른 PC 의 세션·trace·게이트, 커밋을 만든 세션, 기준↔시험 실행(nodeid)은 그대로 UNKNOWN 이다.
2. 입력은 R 번호·event_id·커밋 SHA·검토 key 4종이다. 게이트 tree, 세션 id, 파일 경로에서 출발하는 조회는 없다.
3. 검토 원문은 이 작업본의 파일을 읽는다 (원격 `origin/main` 판과 다르면 그 차이는 보이지 않는다).
4. 글자 일치는 «적혀 있다» 까지만 뜻한다. 사후 언급도 후보로 나오므로 후보 수가 시간이 지날수록 늘어난다 (사례 1).
5. 세션 혼합은 «요청 구간 밖 이벤트 수» 로만 드러난다. 구간 안에서 다른 세션이 같은 추적번호에 쓴 이벤트는 구분하지 못한다 (이벤트에 세션 필드가 없음).
6. 시간 역전은 trace 파일 순서와 원장 순서 기준으로만 본다. 시계 자체가 틀린 경우는 알 수 없다.
7. `orca.db` 의 `trace_events` 표가 있는 환경에서는 `events()` 가 표도 읽지만, 글자 검색·역전 검사는 jsonl 만 본다.
8. §3.5-2 (기존 판정기가 재구성 출력을 근거로 받지 않게 하는 검사)는 지시에 따라 구현하지 않았다. 현재 막는 장치는 출력 머리글·등급·«기록값:» 규칙뿐이다.
9. 줄 수 상한이 없다. 후보가 많은 식별자는 출력이 길어진다 (사례 2: 55줄).
