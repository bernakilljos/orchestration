# DB 이력·추적·실수 재발 방지 — 조사·실측 (2026-12-17)

> **조사·실측만 · 수정 없음.** 코드·설정·Hook·DB·원장을 바꾸지 않았다. 새 R/key 를 만들지 않았다.
> 지시: `.ai-collab/reviews/R375.md` «USER-URGENT-20261217-DB-TRACE-INTEGRITY» (origin/main 판 원문 전체를 읽음).
> 방법: DB 는 전부 `mode=ro` URI · pytest 미실행 · git 인덱스 변경 없음 · 실측 = `db_trace_integrity_20261217.py` (같은 폴더 · 읽기 전용 · JSON 출력 · 1회차 28초 / 게이트와 겹친 2회차 125초).
> 재사용: 자산 매핑·연결률 일부는 `.ai-collab/design/self-reconstruction-20261217.md` §1·§3.2·부록 수치를 그대로 인용했고 다시 조사하지 않았다 (아래 «설계 §n» 표기).
> 표기: [확인] 이번에 직접 읽거나 센 것 · [추정] 가정 포함 · [미확인] 확인 못 함 · UNKNOWN 기록 자체가 없음. 행 내용은 옮기지 않고 개수·열 이름만 적었다.

## 0. 한 줄 결론

- 지시가 의심한 3가지(file_audit·trace_events·metrics FK)는 **셋 다 «DDL 사실은 맞지만 결함은 아님»** 이다. 필요한 연결은 다른 기록에 있거나, 그 열이 애초에 다른 것을 담는다 (§2).
- 대신 조사 중 **실제 결함 6건**이 나왔다 (§7). 가장 큰 것은 `route.py:255` 가 `metrics` 에 없는 열을 조회해 **모델별 일일 비용 상한 판정이 항상 0원으로 계산**되는 것이다.
- FK 는 선언 4개 · 위반 0건 · 그러나 **kit 어디에서도 `PRAGMA foreign_keys=ON` 을 켜지 않아(0곳 / connect 197곳) 선언은 강제되지 않는다** (§6). 지금 데이터는 켜도 위반이 없다.
- 재발 방지 기록(해결책 결과·오적용·재발 원인)은 **표와 열은 있는데 값이 거의 비어 있다** (적용 결과 0/750 · 재발 원인 0/351 · 실패 지문 기록 파일 없음) — «같은 조건일 때만 경고» 를 할 재료가 아직 쌓이지 않았다 (§4).

---

## 1. SQLite DB 전수 (동적 발견) [확인]

발견 방법: 저장소 전체를 돌며 파일 머리 16바이트 `SQLite format 3\0` 대조 (확장자 무관 · `.git`·`node_modules` 제외). 총 27개 = 운영 4 + 야간 백업 22 + 격리 사본 1.

| DB (상대 경로) | 용도 | 정본 여부 | 표 | journal | user_version | 스키마 버전 기록 | FK 선언 | `foreign_key_check` | 백업 |
|---|---|---|---|---|---|---|---|---|---|
| `.claude/state/orca.db` (29MB) | 워커·작업·승인·지표·대화·해결책·파일 감사·목표·재발 | **정본** | 36 | wal | 0 | `schema_version` 표 (1·2·3) | 4 | 위반 0 | `orca.db.bak.YYYYMMDD` 7개 |
| `.claude/state/sessions.db` (96MB) | 대화 기록(jsonl) 증분 적재 — 세션·턴·도구 호출·Hook | **파생** (원본 = Claude Code jsonl · `ingest_state` 로 재생성 가능) | 7 | delete | 0 | 없음 (열 추가 방식 `session-history-db.py:167`) | 0 | 위반 0 | `sessions.db.bak.*` 7개 |
| `.claude/state/improvement/improvement.db` (2.4MB) | 측정·개선안·검색 기록 | **정본** | 12 (FTS 그림자 5 포함) | wal | 0 | `meta.schema_version` = 6 (`improvement_db.py:155~174` 순차 마이그레이션) | 0 | 위반 0 | `.bak.*` 7개 |
| `.claude/state/chromadb/chroma.sqlite3` (2.3MB) | 규칙·기억 벡터 색인 (외부 라이브러리 스키마) | **파생** (원문에서 재생성 · `nightly-optimize.py:40` 주석) | 21 | delete | 0 | `migrations` 표 18행 (라이브러리 자체) | 6 | 위반 4 (`segments` — 라이브러리 스키마가 없는 표 `collection` 을 가리킴 · 우리 코드 아님) | `.bak.20261210` 1개 (이후 백업 대상에서 제외) |
| `.repair-sandbox/P8-AGENT-REAL-CALL/.claude/state/sessions.db` (15MB) | 격리 실행 증거 사본 | 사본 | 7 | delete | 0 | — | 0 | — | — |

- 백업 주체: `nightly-optimize.py:45 backup_one` — SQLite 온라인 백업 → `quick_check` → 이름 확정 → 보존 기간 지난 것 정리. 대상 = `state/*.db`·`state/*/*.db` (`:42`). 복구 절차 문서·복구 시험은 [미확인].
- `user_version`·`application_id` 는 4개 모두 0 (쓰지 않음). 버전은 표(`schema_version`·`meta`)로 관리.
- 뷰 0 · 트리거 0 (4개 모두).

### 1.1 orca.db 표 (36) — 행 수 · PK · FK · unique · 색인 [확인]

| 표 | 행 | PK | FK 선언 | unique | 색인 | DDL 위치 |
|---|---|---|---|---|---|---|
| tasks | 386 | task_id | — | PK | idx_tasks_approval | `state_db.py:1381` · 승인 열 `migrate-approval-gate.py:52` |
| metrics | 1,112 | id | **없음** | — | recorded·ai·task_id | `state_db.py:1394` |
| workers / quota / budget / session / schema_version | 2 / 6 / 1 / 1 / 3 | 각 PK | — | PK | — | `state_db.py:1370~1447` |
| file_audit | 7,794 | id | — | — | idx_file_audit_ts + **ix_audit_action·ix_audit_ts·ix_audit_path** | `state_db.py:1291` |
| conversations | 17,158 | id | — | — | idx_conv_ts·idx_conv_session + **ix_conv_hash·ix_conv_ts·ix_conv_session** | `state_db.py:1310` · `conversation_logger.py:30` |
| session_summary | 124 | session_id | — | PK | — | `state_db.py:1317` |
| problem_solutions | 168 | id | — | problem_hash(자동) | idx_sol_cat + **ix_sol_reusable·ix_sol_ts·ix_sol_keywords·ix_sol_category** | `state_db.py:1323` |
| goals / goal_tasks / goal_transitions | 162 / 122 / 638 | goal_id / (goal_id,task_id) / id | goal_tasks.goal_id→goals · goal_transitions.goal_id→goals | PK | status·workflow·goal·trans | `supervisor.py:56~93` |
| executions | 274 | exec_id | — | — | task·worker | `runner.py:43` |
| recurrence_rules / _events / _improvements | 12 / 351 / 5 | rule_id / id / improvement_id | recurrence_improvements.rule_id→recurrence_rules | PK | rule_time·rule_cat·imp_rule·imp_status | `recurrence-tracker.py:65~92` |
| tech_domains / _evidence / _gaps / _candidates / _discovery_runs | 20 / 3 / 3 / 3 / 5 | 각 PK | tech_evidence.domain_id→tech_domains | PK | evidence_domain·gaps_project | `tech_discovery.py:80~112·341` |
| self_heal_events | 17 | event_id | — | — | ix_heal_goal | `self_healing.py:531` |
| agent_budget_reservations / agent_dag_runs | 14 / 1 | id / run_id | — | — | — | `state_db.py:1749` · `agent_registry.py:384` |
| hook_spool_applied | 51 | event_id | — | PK | — | `state_db.py:285` (스풀 재생 ACK) |
| ping_pong_tracker / verify_after_edit_patterns | 6,036 / 6,152 | id | — | — | idx_pp_path_hash / 없음 | `anti-ping-pong.py:38` · `verify-after-edit-logger.py:29` |
| activations / decisions / determinism / graph_edges / planner_proposals | 1,868 / 1,665 / 3 / 1,059 / 0 | 각 PK | — | graph_edges PK | 각 2개 | 각 스크립트 |

- **굵은 색인 10개는 운영 DB 에만 있고 kit 소스(`.claude/scripts`·`hooks`·`plugins`·`setup`) 어디에도 이름이 없다** · `git log -S ix_audit_action` 결과 0건 → 누가 만들었는지 UNKNOWN. 새 PC 에서는 생기지 않는다 (같은 열에 `idx_*` 가 따로 있어 기능 영향은 없고 중복 색인이다).
- `trace_events` 표 **없음** · `approval_requests` 표 **없음** (승인은 `tasks.approval_state` 에 저장 · `approval-gate-rules.md` 의 «DB schema (v2)» 는 실제와 다름).

### 1.2 sessions.db · improvement.db [확인]

| 표 | 행 | PK / unique | 색인 |
|---|---|---|---|
| sessions | 926 | session_id | — |
| turns | 93,095 | uuid | (session_id,ts) · ctx_pct |
| tool_calls | 45,769 | id · unique 자동 색인 1 | (session_id,ts) · tool_name |
| prompts | 12,000 | uuid | (session_id,ts) |
| hook_events | 32,758 | id | (session_id,ts) |
| ingest_state | 1,123 | file | — |
| measurements | 6,444 | id · **unique(event_id)** | kind_at · day_seq · group |
| improvements | 4 | id · **unique(source_ref)** | status · remote_seq |
| retrieval_log / meta / received_files | 750 / 3 / 0 | id / k / path | — |

### 1.3 데이터 흐름 (글쓴이 → 저장소 → 읽는 곳) [확인: 파일·줄]

| 기록 | 글쓴이 | 저장소 | 읽는 곳 | 쓰기 방식 |
|---|---|---|---|---|
| 요청 원장 | `request-ledger.py:498 cmd_add`·`:929 cmd_item`·`:1158 cmd_complete` · UserPromptSubmit `prompt/ledger_auto_register.py` | `.claude/state/request-ledger.json` (628건) | Stop 게이트 `:2471 cmd_gate` · 상태줄 · `trace.py:331 _resolve` | 잠금 + 임시 파일 교체 (시험 `test_r303_ledger_safety.py`) |
| 요청 추적 | `trace.py:295 emit` ← `tool-dispatch.py:853` · `prompt/_common.py` · `independent_verifier.py` · `ai-collab-report.py` | `.claude/logs/trace-events.jsonl` (42,149줄 · 표가 없어서 파일로) | `trace.py:345 events`·`:371 chains` · 상태줄 | append · 실패해도 본 작업 계속 |
| 파일 감사 | `audit_file_write.py:44 log_action` ← PostToolUse `tool/enforce_file_naming.py` | `orca.db file_audit` | `save_solution.py:206 _touched_files`·`:66 _blob_matches` · `vcs_capability.py:350·368` · `kit-stats.py:247` | `state_db.bounded_insert` (0.5초 예산 · 초과분 스풀 `hook-db-spool.d` → `hook_spool_applied` ACK) |
| 지표 | `state_db.py:1589 record_metric` ← `record_call.py:114` · `router.py:491` · `real_repair_chain.py:329` · 서브에이전트 Hook | `orca.db metrics` | `ops_metrics.py:41·89·226` · `dashboard.py:76` · `kit-stats.py:118·143·153` · `route.py:255` · `metrics-report.py:90` | `tx()` BEGIN IMMEDIATE |
| 승인 | `approval-gate.py:391 request_approval`·`:515 consume_approval`·`:624 record_result`·`:649 expire_stale`·`:668 withdraw` · 사용자 입력 `prompt/user_approval.py` | `orca.db tasks` (task_file=`<approval-gate>` 260행) + `logs/approval-gate.log` | PreToolUse `tool/approval_gate_detect.py` · `/approvals` | 조건부 UPDATE 1회 (세대 = approved_by+approved_at) |
| 협업 승인·기준 | `ai-collab-report.py:2229 _approval_signals`·`review-approvals --apply` | `.ai-collab/state.json` (`review_approvals` 25 · `review_items_done` 96 · `_criteria` 82) | `_criteria_gate:2186` · 보고 | 파일 교체 |
| 배정(인수인계) | `request-ledger.py:2054 cmd_dispatch` | `.claude/state/dispatch-log.jsonl` (1,401줄) | `independent_next:2318` · `lanes` | append · gen 토큰 |
| 게이트 결과 | `independent_verifier.py:4238 regression_gate` · `gate-isolated.py` | `state/regression-gate.<tree12>.json` (196) · `logs/regression-gate-history.jsonl` (90) | `contract_tests.py:232 _gate_verified` · `truth_violations` · Stop 게이트 | 파일 |
| 세션 이력 | `session-history-db.py:216 ingest_file` (SessionStart·End) | `sessions.db` | `--stats`·`--session`·`resume` | 증분 (`ingest_state.offset`) |
| 해결책·재사용 | `save_solution.py` · `mark-applied.py:54` · `prompt/lookup_history.py` | `orca.db problem_solutions` · `state/experience-outcomes.jsonl` (**파일 없음**) | `prompt/_common.py:655~688` · `improvement_db.py:363` | INSERT/UPDATE |
| 측정·개선 | `improvement_db.py` (ingest·`mark_applied:1221`) | `improvement.db` | `stats:1230` · 검색 | 순차 마이그레이션 + unique(event_id) |
| 재발 | `recurrence-tracker.py:232 record` | `orca.db recurrence_*` | `stats` · 승격 후보 파일 | INSERT |

ERD (선언 FK 는 실선, 값으로만 이어지는 것은 점선 · DB 경계를 넘는 것은 전부 점선):

```text
orca.db
  goals ──< goal_tasks >┄┄ tasks ┄┄< executions (task_id 는 자유 이름표)
    └──< goal_transitions            tasks(approval_state) = 승인 기록
  recurrence_rules ──< recurrence_improvements ;  recurrence_rules ┄┄< recurrence_events
  tech_domains ──< tech_evidence
  metrics.task_id ┄┄ (서브에이전트 이름표 | 세션 UUID)        ← tasks 를 가리키지 않음
  file_audit.session_id ┄┄┐
  conversations / session_summary / problem_solutions .session_id ┄┄┤
sessions.db                                                          │
  sessions ┄┄< turns ┄┄< tool_calls ; sessions ┄┄< prompts / hook_events  ←┘ (값 일치 · 선언 없음)
파일
  request-ledger.json {event_id, session_id} ┄┄ trace-events.jsonl {trace_id} ┄┄ improvement.db measurements.trace_id(전부 비어 있음)
  regression-gate.<tree>.json {tree, isolated.head, node_sets} ┄┄ git 커밋·tree
  .ai-collab/state.json review_approvals {key, evidence_sha, commit, gen}
```

---

## 2. 지시가 의심한 4가지 — 판정 [확인]

| # | 의심 | DDL 사실 | 다른 곳에서 제공하는가 | 운영 DB 실측 | 판정 |
|---|---|---|---|---|---|
| 1a | `file_audit` 에 task_id 없음 | 맞음 (`state_db.py:1291` · 열 = id·ts·session_id·action·path·size·hash·actor·reason) | **제공됨** — 같은 편집이 `tool-dispatch.py:853` 에서 요청 추적번호(trace_id = 원장 event_id)로 `trace` 에 `tool` 이벤트로 남는다 (33,838건 · `detail.input` 에 경로). 요청↔파일은 trace 로, 세션↔파일은 file_audit 으로 읽는다 | session_id 빈 값·`unknown` 0건 · 세션 43종 중 37종이 `sessions.db` 에 있음 (없는 6종 = 326행) | **다른 곳에서 제공** · 단 file_audit 행과 trace 이벤트를 1:1 로 잇는 공통 키(tool_use_id)는 양쪽 모두 없음 → 그 연결은 [추정-시간] |
| 1b | `file_audit` 에 전후 해시 구분 없음 | 맞음 — `hash` 1개 = **쓰기 후** 파일의 sha256 앞 16자리 (`audit_file_write.py:24 _sha16`) | 쓰기 전 값은 ① 같은 경로의 직전 행 `hash` ② git blob 에서 얻는다. 소비처(`save_solution.py:66 _blob_matches`)는 쓰기 후 해시만 쓴다 — 쓰기 전 해시를 필요로 하는 읽는 곳 0 | 7,794행 중 직전 행이 있는 것 3,523 → 그중 전·후 모두 해시가 있는 것 3,517 · 경로 첫 기록이라 «전» 이 없는 것 4,271 · 해시 빈 값 9 · `skip:*` 0 | **의도** (소비처 요구 = 쓰기 후 해시) · 전 해시는 유도 가능 45% — 열 추가는 지금 필요 근거 없음 |
| 2 | `trace_events` 에 span·parent 전용 열 없음 | 맞음 (`trace.py:241`) · 게다가 **운영 DB 에 표 자체가 없다** → 실제 저장은 jsonl | `trace.py:68 Span` 클래스에 `span_id` 는 있으나 메모리 전용이고 **호출부 0곳** (`Tracer(`·`span_start(` 검색 0) · `structured_logger.py` 는 `trace_id` 만 · jsonl `detail` 안에 span/parent/tool_use_id/agent_id 키 0건 | detail 키 상위 = input·hooks_ms·session·tests·path·blob·attempt… (span 계열 0) · 대신 `kind`+`step`+`attempt` 로 «같은 단계의 실패→성공» 을 `chains:371` 이 읽음 | **의도 (평면 이벤트 설계)** — 부모·자식은 어디에도 기록되지 않으므로 «다른 곳에서 제공» 은 아님. 필요성은 설계 §1 #2·§3.6 C안에서 이미 «별도 승인» 으로 분류됨 → 결함 아님 |
| 3 | `metrics.task_id` FK 없음 | 맞음 (`state_db.py:1394`) | 열 이름과 달리 `tasks` 를 가리키지 않는다 — 코드가 서브에이전트 이름표(`subagent-…`)나 에이전트 세션 식별자를 넣는다 (`real_repair_chain.py:331 task_id=session_id` · `state_db.py:1612` 주석 · `ops_metrics.py:82` «task_id = 에이전트 세션») | 1,112행 = `subagent-` 1,083 · 세션 UUID 27 (전부 `sessions.db` 에 있음) · NULL 2 · **`tasks` 에 있는 값 0** | **의도 (다형 식별자)** — FK 를 걸면 기존 1,110행이 전부 위반. FK 적용 불가 · 열 뜻을 주석으로만 알 수 있는 점은 문서 보완 대상 |
| 4 | «다른 저장소·마이그레이션·구조화 로거·JSON detail 에서 이미 제공하는지» | — | 위 열에 답함. 요약: 요청↔파일 = trace `tool` 이벤트 · 세션↔파일 = file_audit · 전 해시 = 직전 행/git · span/parent = **어디에도 없음** · metrics 대상 = 이름표 접두로 구분 | — | — |

---

## 3. 연결률·고아·중복·오귀속 [확인]

| 연결 | 모수 | 이어짐 | 고아·빈 값 | 중복 | 비고 |
|---|---|---|---|---|---|
| 요청 → trace (event_id) | 원장 628 | event_id 있음 491 | 없음 137 | event_id 중복 0 · R 번호 중복 0 | trace 쪽 고아는 설계 §3.2 수치 재사용 (원장에 없는 trace_id 419 · 그중 `collab:` 접두 381 은 설계상 원장과 무관 → 진짜 고아 후보는 38 안팎 [추정: 두 수의 측정 시점이 다름 · collab 접두 381 은 확인]) |
| 요청 → 세션 | 628 | 507 | 없음/`unknown`/`batch` 121 | — | 세션 31종 중 27종이 `sessions.db` 에 있음 |
| 세션 → 턴·도구·프롬프트·Hook (`sessions.db` 내부) | 93,095 / 45,769 / 12,000 / 32,758 | 전부 | **고아 0** (4표 모두) · 도구→턴 고아 0 | tool_use_id 중복 0 | 응답 없는 도구 호출 16 · request_id 빈 턴 18 |
| agent | turns 93,095 | agent_id 있는 턴 7,043 | — | — | 하위 에이전트 196종 (설계 부록) · trace 에는 agent 식별자 0 |
| trace 내부 | 42,149줄 | 파싱 실패 0 | — | 완전 중복 0 (설계 부록) | 파일 순서 시각 역전 12 |
| orca 선언 FK 4개 | goal_tasks 122 · goal_transitions 638 · recurrence_improvements 5 · tech_evidence 3 | 전부 | **고아 0** | — | `foreign_key_check` 위반 0 |
| orca 값 연결 (선언 없음) | 10종 | 9종 고아 0 | **executions.task_id → tasks 고아 158/274** | — | 고아 158 = 검증 실행 이름표(`g…-verify` 144 등) + 빈 값 36 · `runner.run(task_id=…)` 가 자유 이름표를 받는 설계 → [추정] 의도 |
| file_audit → 세션 (DB 경계) | 세션 43종 | 37종 | 6종 · 326행 | 완전 중복 행 24 | `sessions.db` 는 파생이라 적재 안 된 세션이 있을 수 있음 [추정] |
| conversations / session_summary / problem_solutions → 세션 | 60 / 124 / 53종 | 48 / 47 / 44 | 12 / 77 / 9종 | problem_hash 중복 0 | session_summary 는 `sessions.db` 보다 오래된 기간 포함 [추정] |
| commit ↔ tree ↔ 게이트 | 게이트 파일 196 | 파일명 tree = 내용 tree 196/196 · `isolated.head` 있음 189 | 커밋 tree 와 일치 115/196 · `code_tree` 일치 0/196 (설계 §3.2 재사용) | — | 게이트 이력 90줄 중 `reused_from` 값 있는 것 0 |
| test (nodeid) | 게이트 파일 196 | `node_sets` 있음 **5** | pass 133건 중 nodeid 집합 없는 것 130 (기능 도입 전 기록) | 누락 nodeid 가 있는데 pass 인 것 **0** | 최근 기록부터만 «어느 시험이 돌았나» 를 증명 가능 |
| evidence | PASS 350 | 근거 문장 있음 350 (근거 없는 PASS 0) | 근거에 SHA 형태 문자열 있음 254 / 없음 96 | **같은 근거 문장을 여러 요청이 공유: 29묶음 158건** (최대 한 묶음 29건) | 그중 서로 다른 세션에 걸친 묶음 4개 56건 · `[근거 유실]` 표시 11건 · 이전 근거 이력(`evidence_history`) 가진 요청 0 |
| approval (위험 작업 · `tasks`) | 승인 게이트 행 260 | executed 18 · rejected 5 · expired 231 (요청자 철회 152 · 24시간 만료 79) | **approved 인 채 미소비 4건 (170·887·887·887시간 경과)** · consumed 인데 결과 미기록 1건 (724시간) · waiting 1 (2.3시간) | 승인자 없는 승인 0 | §7 결함 4 |
| approval (협업 검토 · `state.json`) | 승인 기록 25 | 25건 모두 key·evidence_sha·commit·gen 있음 · done 에 없는 승인 0 | done 96 중 승인 기록에 key 가 없는 것 71 | key 중복 0 | done 의 다른 종결 경로(승인 불필요 항목 등) 구분은 [미확인] |
| improvement 측정 → trace/커밋/증거 | 6,444 | event_id 6,444 (unique) | **trace_id·version_sha·evidence_sha 전부 비어 있음 (0/6,444)** | (day,day_seq) 중복 0 | 열은 v2 마이그레이션으로 만들었으나 적재 경로(Hook 자원 측정)가 채우지 않음 |
| 배정(인수인계) | start 79 · end 22 | — | 열린 채 남은 cid 6 · start 없는 end 0 | — | 만료된 배정은 «실행 중 아님» 으로 처리 (시험 있음 §5) |

오귀속 실측:
- 다른 SHA 의 PASS 귀속 — 게이트 파일 기준으로는 **누락 nodeid 가 있는 pass 0건 · 이름 tree ≠ 내용 tree 0건**. 근거 문장(자유 글)에서의 오귀속은 기계 대조가 안 된다 (PASS 350 중 96건은 SHA 형태 문자열이 없어 사후 대조 불가) → UNKNOWN.
- 세션 혼합 — trace 추적번호는 `current-trace.json` 한 파일을 여러 세션이 공유한다 (`trace.py:265`). 동시 세션이 남의 추적번호에 쓴 건수는 trace 에 세션 열이 없어(`detail.session` 2,226건만) 셀 수 없다 → UNKNOWN (설계 §5.3-10 과 같음).

---

## 4. 반복 실수 6종 ↔ 기존 장치 [확인: 파일·줄 · 시험은 이름과 본문 일부]

| 실수 | 지금 막는 장치 | 시험 | 실제 발생 기록 수 | 구멍 |
|---|---|---|---|---|
| ① 시험 누락 | `independent_verifier.py:3108 node_sets_summary` (계획 vs 실행 nodeid 집합 · missing/extra) · `:4310 incomplete_staging` (동반 파일 누락 = 미실행) · `contract_tests.py:232 _gate_verified` (집합이 완전하고 누락 0 인 pass 만 인정 `:269`) · `:502 impact_selection` | `test_R824_nodeid_sets_20261217.py` · `test_contract_tests_nodeid_20261216.py` · `test_gate_parallel_r375.py` | 게이트 이력 90줄 중 `incomplete_staging` 7 · `unverified` 2 · 게이트 파일 `incomplete_staging` 16 | nodeid 집합이 있는 게이트 기록은 196개 중 5개 — 그 이전 pass 130건은 «무엇이 돌았나» 증명 불가 (소급 불가 · 결함 아님) |
| ② 다른 SHA 의 PASS 귀속 | `ai-collab-report.py:920 truth_violations` (없는 SHA · 그 tree 의 기록이 regression 인데 pass 주장) · `_gate_verified` (게이트 tree 의 blob = 현재 blob 일 때만) · `save_solution.py:66 _blob_matches` (커밋 내용 = 이 세션이 쓴 해시일 때만 확정) · `gate-isolated.py:125` (코드 지문 일치 시에만 결과 재사용) | `test_r371_truth_gate.py:529 test_r375_12_wrong_sha_and_stale_gate_pass_rejected_unknown_is_not_violation` [본문 확인] · `test_gate_isolated.py:339` · `test_regression_gate_doc_only_stage.py:80` | 게이트 이력 `regression` 7 · `inputs_changed` 3 | **원장 `complete --evidence` 는 자유 글** — 근거 속 SHA 가 지금 HEAD/tree 와 같은지 대조하지 않는다 (PASS 96건은 SHA 자체가 없음). 협업 보고(`truth_violations`)만 대조함 |
| ③ 승인 미소비 | `approval-gate.py:515 consume_approval` (30분 · 내용 변경 · 승인자 검사 → 만료 처리) · `:649 expire_stale` (대기 24시간) · `own-cleanup.py` (자기 요청 철회) · 협업: `review-approvals --apply` | `test_approval_gate_p0.py:759 …concurrent_consume_and_record_are_single_shot` · `:1056 …ttl_boundary` · `:1078 …does_not_touch_refreshed_approval` [3건 본문 확인] · `test_r384_ledger_tidy.py:22` | approved 미소비 4 · consumed 결과 미기록 1 · 철회 152 · 대기 만료 79 | `expire_stale` 는 **waiting 만** 만료시킨다 → 승인됐지만 실행 시도가 없던 행은 `approved` 로 영구 잔류 (소비 시도 때는 거부되므로 실행 위험은 없음 · 목록·집계 오염). 협업 쪽: 승인 블록 도착 ↔ 소비 사이를 감시하는 장치 [미확인] (설계 §4 사례 2 에서 1건 관측) |
| ④ 인수인계 누락 | `request-ledger.py:2054 cmd_dispatch` (start/beat/end · gen 토큰 · 다른 세션 end 거부) · `auto-save-next-actions.py:443` · `independent_verifier.py:4808 judge_handoff` · `resume-last-24h.py` | `test_r375_a79d_dispatch_starvation_20261214.py:53·68·256·270` [270 본문 확인] · `test_next_actions_persistence.py` | start 79 / end 22 · 열린 cid 6 · 원장 `handoff_target` 7 · `session-write-guard-handoff.log` 1줄 | 상대(Codex) 세션 식별자·인수 커밋의 원 작업 식별자 없음 (설계 §4 사례 1 · §5.2) — 이번에 새로 찾은 구멍 없음 |
| ⑤ 동일 실패 재시도 | `lib/failure_circuit.py:142 FailureCircuit` (지문당 제한 재시도·차단) · `self_healing.py:196 failure_policy`·`:211 failure_signature` · `request-ledger.py:1508 _gate_loop_exceeded` (같은 미완료 3회) · `trace.py:371 chains` · `anti-ping-pong.py` | `test_r346_sqlite_faults.py` · `test_phase12_self_heal_ops.py` · [failure_circuit 전용 시험 파일은 열어 보지 않음 — 미확인] | trace 에서 같은 추적번호·같은 단계 **연속 실패 3회 이상 15묶음** · 같은 오류 문장으로 연속 실패 31회 · `failure-circuit.log` 5줄 · `stop-gate-loop.log` 43줄 · `failure-circuit.json` 항목 0 | `failure_circuit` 은 **프로세스 생성 실패**만 본다 (모듈 머리말). 도구 호출·시험의 같은 실패 반복은 `chains` 가 사후에 읽을 뿐 **실행 전에 경고하지 않는다** |
| ⑥ 여러 요청 근거 일괄 덮어쓰기 | 커밋된 판에는 **없음**. 작업본(미커밋) `request-ledger.py:1135 _evidence_used_elsewhere`·`:1147 _keep_evidence` 가 추가돼 있음 (다른 세션 요청과 같은 근거면 거부 · 이전 근거 이력 보존) | 작업본 `test_r335_report_mode.py` (+22줄 · 미커밋 · 실행 안 함) | 같은 근거 공유 29묶음 158건 · 다른 세션에 걸친 것 4묶음 56건 · 같은 초에 완료된 3건 이상 묶음 6 · `[근거 유실]` 11건 · 이력 보존된 요청 0 | 작업본 장치는 **다른 세션** 요청만 막는다 → 같은 세션 안에서 반복문으로 덮는 경우는 통과(이력만 남음). 12-17 사고가 같은 세션 요청이었는지는 [미확인] — 조정 세션이 확인 필요 |

### 4.1 «같은 조건일 때만 경고» 가 되는가

| 저장소 | 조건·버전·재발 열 | 실제 채워진 값 | 판정 |
|---|---|---|---|
| `problem_solutions` | `verified`·`problem_hash`·`hit_count`·`apply_count`·`experience_type` (조건·환경·버전 열 없음) | verified 63/168 · 조회됨(hit) 94 · **적용 기록 1** · experience_type 0/168 | 조회는 글자·키워드 일치 (`prompt/lookup_history.py`) — **조건 일치가 아니다**. 다만 주입만 하고 막지는 않음 |
| `experience-outcomes.jsonl` (해결책 판 지문별 success/fail) | fingerprint·result·session | **파일 없음** (기록 0) | `_common.py:676` 의 «가장 최근 재사용 결과가 fail 이 아닐 때만» 조건은 재료가 없어 항상 통과 |
| `improvement.db improvements` | conditions·env·version_sha·evidence_sha·verified_at·superseded_by | 4건 전부 `proposed` · evidence_sha 0/4 | 열은 지시가 요구한 «지문↔조건↔버전» 형태를 이미 갖췄으나 검증된 행이 없음 |
| `retrieval_log` | returned·avoided·applied·misapplied | 750건 중 applied 기록 0 · misapplied 기록 0 | 적중률·오적용률 **미측정** (0 이 아니라 기록 없음) |
| `recurrence_rules/events` | root_cause·auto_fix_status·improvement_id | 351건 중 root_cause 0 · auto_fix_status 0 · 개선 5건 전부 OBSERVING/미검증 | 규칙 판정은 사용자 프롬프트의 낱말 일치 (`recurrence-tracker.py:232 record` 호출부) — 조건·버전 없음 |

정상 경로 오차단 사례 [확인된 것만]: ① 승인 게이트 요청 260건 중 152건(58%)이 요청자 자동 철회 — 자기 임시 폴더 정리 등 승인이 필요 없던 요청이 대기 행으로 만들어졌다가 지워진 수 (`approval-gate-rules.md` R255·R258·R353 이 같은 종류를 이미 줄여 옴) ② Stop 게이트 같은 미완료 반복 해제 43회 (`stop-gate-loop.log`) ③ 재발 추적·해결책 주입은 경고만 하므로 차단 사례 없음. 그 밖의 오차단 건수는 기록이 없어 UNKNOWN.

---

## 5. 격리 반례 8종 ↔ 기존 시험 [이름 확인 · ★ = 본문까지 확인]

| 반례 | 있는 시험 | 없는 것 |
|---|---|---|
| 동시 쓰기 | ★`test_approval_gate_p0.py::test_r375_50_concurrent_consume_and_record_are_single_shot` (8프로세스 중 1개만 성공) · ★`test_phase17_ops_fixes.py::test_r375_spool_concurrent_consumers_no_duplicate` · `…_81_spool_drain_concurrent_producer_exactly_once` · `test_r303_ledger_safety.py::test_concurrent_cli_and_hook_writes_lose_nothing` · `test_r375_improvement_db.py::test_27_concurrent_writers_unique_contiguous_day_seq` · `test_approval_concurrency_r375.py::test_concurrent_request_registration_is_single_row_without_errors` · `test_phase18_agent_budget_gate.py::test_concurrent_reservations_never_double_book` · `test_r375_a79d…::test_concurrent_start_only_one_wins` | trace jsonl 동시 append · `current-trace.json` 을 두 세션이 번갈아 쓰는 경우 |
| 재시작 | ★`test_r346_sqlite_faults.py::test_killed_mid_transaction_leaves_no_partial_rows` · ★`test_r303_ledger_safety.py::test_killed_writer_mid_save_recovers_fast_without_loss` · ★`test_phase17…::test_r375_spool_crash_after_commit_not_replayed` · `…crash_after_claim_is_replayed` · `…crash_mid_transaction_rolls_back_and_replays` · `test_r375_02e1_fault_fuzz…::test_current_ledger_corrupted_then_restart_recovers` | 승인 `consumed` 직후 종료(결과 미기록 잔류 — 운영에 1건 실재) 의 회수 |
| 중복 | `test_q06_ledger_idempotency_20261214.py` (6건) · `test_phase19…::test_duplicate_request_makes_one_entry_and_one_goal` · `test_phase17…::test_r375_spool_ack_failure_no_duplicate`·`…same_content_separate_files_both_applied` · `test_r375_improvement_db.py::test_27_…idempotent_event_and_replay` · `test_r303…::test_save_refuses_lost_or_duplicate_ids` | file_audit 완전 중복 행(운영 24건) · **같은 근거 문장의 여러 요청 기록** (작업본 시험은 미커밋) |
| 순서 역전 | ★`test_r375_476974b7_spool_deadline…::test_ordered_path_passes_deadline` (순서 의존 흐름) · `test_r375_a79d…::test_735d_2_same_second_order_by_microseconds` · `test_phase17…::test_r375_ping_pong_spool_keeps_event_time_and_schema` | trace 시각 역전(운영 12건) 을 읽는 쪽(`events`·`chains`) 의 처리 · 원장 completed_at < ts |
| 고아 | (파일 계층만) `test_merge_pin_20261130.py::test_corrupt_recovery_log_and_orphan_aside_are_reported` · `test_phase2_e2e.py::test_10_cleanup_orphans` | **DB 참조 고아 시험 0** — FK 선언 4개에 부모 없는 자식을 넣었을 때의 동작 · `PRAGMA foreign_keys`/`foreign_key_check` 를 쓰는 시험 0 (검색 0건) |
| 다른 SHA | ★`test_r371_truth_gate.py::test_r375_12_wrong_sha_and_stale_gate_pass_rejected_unknown_is_not_violation` · `test_gate_isolated.py::test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree` · `test_merge_pin…::test_blob_response_with_wrong_sha_is_rejected` · `test_regression_gate_doc_only_stage.py::test_old_stamp_without_code_tree_is_stale` | 원장 `complete --evidence` 에 다른 SHA 의 통과 문구를 넣는 경우 |
| 오래된 승인 | ★`test_approval_gate_p0.py::test_r73_consume_distinguishes_reasons_and_ttl_boundary` · ★`…test_r73_expire_if_stale_does_not_touch_refreshed_approval` · `test_r384_ledger_tidy.py::test_stale_approval_from_ended_session_deferred_not_completed`·`…ttl_single_source_and_env_override` | 소비 시도 없이 남은 `approved` 행의 주기적 만료 (장치 자체가 없음) · 협업 승인 블록의 세대(`gen`) 가 옛것일 때 [미확인] |
| 마이그레이션 rollback | ★`test_db_migration_r375.py::test_failure_in_the_middle_rolls_back_everything`·★`…test_concurrent_first_open_of_old_db_never_fails` · ★`test_r375_improvement_db.py::test_review_init_concurrent_first_connect_future_schema_and_rollback` (미래 스키마 거부 + 중간 실패 전체 되돌림) · `…test_27_migration_from_v1_keeps_rows` · `test_claude_env_r375.py::test_session_db_upgrade_is_atomic_under_concurrent_first_open` · `test_r375_old_schema_experience_20261213.py::test_old_schema_not_migrated` | `recurrence-tracker.py`·`supervisor.py`·`tech_discovery.py` 의 `ALTER TABLE` 경로 (트랜잭션 밖 개별 실행) · `sessions.db` 열 추가 중간 실패 |

※ pytest 를 돌리지 않았으므로 «통과한다» 가 아니라 «그 반례를 다루는 시험이 있다» 는 뜻이다.

---

## 6. SQLite 외래 키 문서 대조 [확인: WebFetch 로 본문 읽음]

출처 https://www.sqlite.org/foreignkeys.html · 확인일 2026-12-17 · 페이지 바닥 «This page was last updated on 2026-12-05 18:51:51Z» · 기능 도입 3.6.19 · 이 PC 의 Python 내장 SQLite 3.50.4 (`OMIT_FOREIGN_KEY`·`OMIT_TRIGGER` 없음 · `DEFAULT_FOREIGN_KEYS` 지정 없음). OTel 원문은 설계 §2 에서 이미 대조했으므로 다시 읽지 않았다.

| 원문 | 우리 상태 | 적용 판정 |
|---|---|---|
| «Foreign key constraints are disabled by default (for backwards compatibility), so must be enabled separately for each database connection.» | kit 전체 `PRAGMA foreign_keys=ON` **0곳** · `sqlite3.connect(` 197곳 · 공용 연결 `state_db.py:42 get_db` 는 WAL·synchronous·busy_timeout 만 설정 | **선언 4개는 현재 강제되지 않는다** (문서 역할만) |
| «It is not possible to enable or disable foreign key constraints in the middle of a multi-statement transaction … it simply has no effect.» | `tx()` 는 연결 직후 `BEGIN IMMEDIATE` (`state_db.py:58`) | 켠다면 `get_db()` 의 PRAGMA 묶음(47~49줄)에서 BEGIN 전에. `BoundedSession`(`:100`)·각 모듈의 직접 connect 는 따로 |
| 부모 키는 PK 이거나 UNIQUE 여야 한다 | 선언 4개의 부모(goals.goal_id · recurrence_rules.rule_id · tech_domains.domain_id) 전부 PK | 충족 |
| «an index should be created on the child key columns» | goal_tasks(goal_id,sequence) · goal_transitions(goal_id,ts) · recurrence_improvements(rule_id) · tech_evidence(domain_id,saved_at) 색인 있음 | 충족 |
| NULL 인 자식 키는 제약을 만족한다 | metrics.task_id NULL 2 등 | 영향 없음 |
| «It is not possible to use the "ALTER TABLE ... ADD COLUMN" syntax to add a column that includes a REFERENCES clause, unless the default value of the new column is NULL.» | 기존 `ALTER TABLE … ADD COLUMN` 은 REFERENCES 를 쓰지 않음 | 새 FK 열을 넣는다면 기본값 NULL 로만 — 지금 계획 없음 |
| «Foreign keys may not cross schema boundaries.» | 세션 식별자는 `orca.db` ↔ `sessions.db` 경계를 넘음 | cross-DB FK 는 문서상 불가 = 지시의 «강제 금지» 와 일치 · 읽을 때 대조(이 스크립트 방식)가 유일 |
| 즉시/지연 제약 (`DEFERRABLE INITIALLY DEFERRED`) | 선언 4개 모두 기본(즉시) | 부모를 먼저 넣는 현재 순서(`supervisor.py` goal → goal_tasks)면 즉시로 충분 [추정: 삽입 순서 전수는 안 봄] |
| 켤 때 기존 행을 검사하는지 — **페이지에 언급 없음** (`PRAGMA foreign_key_check` 도 이 페이지에 없음) | `foreign_key_check` 실측: orca 0 · sessions 0 · improvement 0 | 기존 데이터 호환은 실측으로 확인됨. 켠 뒤의 삭제·갱신 경로(예: goals 삭제) 영향은 [미확인] |

결론: 지금 FK 를 켜야 할 **실측 근거는 없다** (선언 4개 고아 0 · 값 연결 9종 고아 0). 켜는 것은 연결 설정 변경이라 승인 대상이고, 먼저 «고아 주입 시 거부되는가» 시험이 있어야 한다 (§5 고아 행 — 현재 시험 0).

---

## 7. 결론

### 7.1 실제 결함 (우선순위 순 · 전부 [확인])

| # | 결함 | 근거 | 재현 | 가장 작은 수정 | 영향 파일 | 승인 |
|---|---|---|---|---|---|---|
| 1 | **모델별 일일 비용 상한이 항상 0원으로 계산됨** — `metrics` 에 없는 열 `total_cost_usd`·`ts` 를 조회 → 예외 → `fable_spent = 0.0` (조용한 0 대체 · 헌장 A2) → 상한 모델 차단 조건(`fable_spent >= fable_cap`)이 성립하지 않음 | `route.py:253~260` · `metrics` DDL `state_db.py:1394` (열 = cost_usd·recorded_at) | 스크립트 `column_probes` → `no such column: total_cost_usd` | 열 이름을 `cost_usd`, 시간 조건을 `recorded_at > strftime('%s','now','-24 hours')` 로 · 예외 시 0 대신 «미측정» 표기 | `route.py` + 시험 1건 | 라우팅 판정이 바뀜(상한이 실제로 걸리기 시작) → **운영 동작 변경 판정 필요 (C1)** |
| 2 | 현재 세션 비용 줄이 항상 0 으로 표시됨 — `metrics.session_id` 열 없음 → `_q` 가 예외를 삼켜 빈 결과 | `kit-stats.py:141~146` · `_q:26~33` | `column_probes` → `no such column: session_id` | `WHERE task_id=?` 로 (세션 식별자는 `task_id` 에 들어감 — §2-3) 또는 줄 제거 | `kit-stats.py` | 표시만 — 기존 범위 수정 가능 |
| 3 | 원장 근거 일괄 덮어쓰기를 **커밋된 코드가 막지 않음** + 이전 근거 이력 없음 (공유 29묶음 158건 · `[근거 유실]` 11건 · 이력 보존 0) | `git show HEAD:.claude/scripts/request-ledger.py` 의 `cmd_complete` 에 대조 없음 · 작업본 `:1135~1189` 에 수정 중 | 같은 `--evidence` 로 `complete` 를 여러 R 에 반복 | 작업본 수정 마무리 + **같은 세션 안 반복**도 이력만이 아니라 경고(또는 3건째부터 사유 요구) | `request-ledger.py` · `tests/test_r335_report_mode.py` (둘 다 조정 세션 작업 중 — 이번에 손대지 않음) | 진행 중 작업 — 기존 범위 |
| 4 | 승인됐지만 소비 시도가 없던 행이 `approved` 로 영구 잔류 (4건 · 최장 887시간) · `consumed` 뒤 결과 미기록 1건 (724시간 · status `running`) | `approval-gate.py:649~665 expire_stale` 조건이 `approval_state='waiting'` 뿐 | 스크립트 `approvals.approved_not_consumed_age_hours` | `expire_stale` 에 «approved 이고 approved_at 이 승인 유효시간을 넘긴 행 → expired(ttl_expired)» 조건부 UPDATE 추가 (실행을 허용하지 않는 쪽 변화) · `consumed` 잔류는 보고만 | `approval-gate.py` + 시험 1건 | 승인 게이트는 이번 위임에서 제외된 영역 → **승인 필요** |
| 5 | 문서·주석이 실제 저장소와 다름 — ① `trace.py:233` «정본 = orca.db trace_events» (표 없음 → jsonl) ② `approval-gate-rules.md` «DB schema (v2) approval_requests» (표 없음 → `tasks` 열) ③ `improvement_db.py` 측정의 `trace_id`·`version_sha`·`evidence_sha` 열은 있으나 0/6,444 | §1.1·§3 | 스키마 조회 | 주석·규칙 문서를 실제에 맞춤 (①② 문구 수정) · ③ 은 «미연결» 명시 | `trace.py` 주석 · `.claude/rules/approval-gate-rules.md` | 문서 수정 — 기존 범위 (설계 §5.2 에 ① 이미 보고됨) |
| 6 | 운영 DB 에만 있는 색인 10개 (kit·git 이력에 DDL 없음 · 기존 `idx_*` 와 같은 열 중복) | §1.1 · `git log -S` 0건 | 스크립트 `schemas[…].drift.index_not_in_kit` | 수정 없음 권고 — 기록만 (지우는 것은 운영 DB 변경) | — | 지우려면 **승인 필요** |

결함이 아닌 것으로 확인: file_audit 의 task_id·전후 해시 · trace 의 span/parent 열 · metrics.task_id FK (§2) · executions.task_id 고아 158 [추정: 자유 이름표 설계].

### 7.2 승인이 필요한 것 (이번에 하지 않음)

| 항목 | 이유 |
|---|---|
| `PRAGMA foreign_keys=ON` 을 공용 연결에 넣기 | 연결별 설정 변경 = 모든 쓰기 경로 영향 · 고아 주입 시험이 먼저 · 현재 실측상 필요 근거 없음 |
| `file_audit` 에 trace_id/tool_use_id 열 · `trace` 에 tool_use_id·span/parent · 게이트 기록에 trace_id (설계 §3.6 C안과 같은 묶음) | 스키마·쓰기 경로 변경 · 0.5초 Hook 쓰기 예산 영향 측정 필요 |
| 운영 `orca.db` 에 `trace_events` 표 생성 | 코드에 «별도 승인» 으로 명시 (`trace.py:234`) |
| 결함 1 (라우팅 판정 변화) · 결함 4 (승인 게이트) · 결함 6 (색인 정리) | 위 표 |
| 재발 방지 재료 채우기 — `experience-outcomes.jsonl`·`retrieval_log.applied/misapplied`·`recurrence_events.root_cause` 를 실제로 기록하게 하는 연결 | 새 Hook 연결·판정 흐름 변경 = 신규 범위 |

### 7.3 UNKNOWN

1. `ix_*` 색인 10개를 만든 주체 (kit·git 이력에 없음).
2. 12-17 근거 덮어쓰기 사고가 같은 세션 요청이었는지 다른 세션 요청이었는지 (작업본 장치의 적용 범위와 직결).
3. 원장 PASS 근거 중 다른 SHA 의 통과를 옮겨 적은 건수 — 자유 글이라 기계 대조 불가 (SHA 문자열이 아예 없는 PASS 96건).
4. 동시 세션이 `current-trace.json` 을 통해 남의 추적번호에 쓴 건수 — trace 에 세션 열 없음.
5. 협업 `review_items_done` 96 중 승인 기록 key 가 없는 71건의 종결 경로 구분.
6. `failure_circuit` 전용 시험·`sessions.db` 전용 시험의 본문 · §5 에서 ★ 없는 시험의 본문.
7. FK 를 켰을 때 삭제·갱신 경로(goals 삭제 등)의 동작 · `supervisor`·`recurrence-tracker`·`tech_discovery` 의 삽입 순서 전수.
8. 백업 복구 절차의 문서·시험 유무.
9. `executions.task_id` 가 자유 이름표인 것이 의도인지 (호출부 전수는 읽지 않음).
10. `independent_verifier.py`·`request-ledger.py`·`ai-collab-report.py`·`approval-gate.py` 는 관련 함수와 호출 줄만 읽었다 (전체 본문 아님) — 표의 «장치 있음» 은 그 함수와 시험 이름이 있다는 뜻까지다.

---

## 부록 — 재현

```text
python -X utf8 -B .ai-collab/evidence/R375/db_trace_integrity_20261217.py > <임시 폴더>/out.json
```

- 출력 최상위 키: `databases`(발견 27) · `schemas`(운영 4개의 표·PK·FK·색인·`foreign_key_check`·kit 대비 드리프트) · `sessions_db` · `orca`(의심 열 유무·없는 열 조회 재현·file_audit·metrics 분류·고아·승인·해결책·재발) · `improvement_db` · `ledger` · `trace_jsonl` · `collab` · `elapsed_sec`.
- 쓰기 0: 모든 DB 는 `mode=ro` · 파일은 읽기만 · 결과는 표준 출력.
- 수치는 실행 시점(2026-12-17 13:29~13:45)의 것이며 세션이 도는 동안 file_audit·trace·원장 행 수는 계속 늘어난다.
