# 자가 재구성(흩어진 기록 다시 잇기) — 조사·설계 (2026-12-17)

> **조사·설계만 · 구현 없음.** 이 문서는 코드·설정·Hook·DB·원장을 하나도 바꾸지 않았다. 새 R/key 를 만들지 않았다.
> 지시: `.ai-collab/reviews/R375.md` «USER-URGENT-20261217-SELF-RECONSTRUCTION» (기준 HEAD 2dd40038). 5개 항목 전부에 답한다.
> 방법: 저장소 파일을 직접 열어 읽음 · DB 는 `mode=ro` 로만 · pytest 미실행 · git 인덱스 변경 없음 · 실측 스크립트는 저장소 밖 임시 폴더에서 1회 실행(3.1초)하고 저장소에 남기지 않음.
> 표기: [확인] 이번에 직접 읽거나 센 것 · [추정] 가정 포함 · [미확인] 열어 보지 않았거나 확인 못 함 · UNKNOWN 기록 자체가 없음.

## 0. 한 줄 결론

- 재구성에 필요한 **기록은 이미 거의 다 있다.** 없는 것은 «기록끼리 잇는 공통 조회» 와 «몇 개의 연결 식별자» 다.
- 새 엔진·DB·Hook·상주 프로세스 없이, `lib/trace.py` 의 읽기 전용 조회(`events`·`chains`·`show`) 옆에 **필요할 때만 도는 읽기 전용 `reconstruct` 조회 1개**를 얹는 것이 최소 설계다.
- 실측에서 연결이 끊기는 곳은 3군데다: ① Codex 쪽 작업(다른 작업본)의 세션·trace 가 이 저장소에 없음 ② 게이트 기록과 커밋을 잇는 tree 일치가 196건 중 115건뿐이고 `code_tree` 는 0건 ③ 원장 추적번호(event_id)와 trace 가 서로 한쪽만 있는 경우가 많음(원장에 없는 trace_id 419개 · trace 0건인 event_id 138개).

---

## 1. 기존 자산 매핑 (지시 1번)

판정: **구현** = 코드·호출부·시험이 다 있음 · **부분** = 기록은 남지만 잇는 조회가 없거나 범위가 좁음 · **미구현** = 없음.
줄 번호는 2026-12-17 작업본 기준 [확인]. 「이름이 달라도 같은 기능이면 재사용」 열에 재사용 대상을 적었다.

| # | 기능 | 판정 | 구현 위치 (파일:줄 · 함수) | 실제 호출부 (Hook 등록·CLI) | 시험 | 재구성에 재사용할 것 |
|---|---|---|---|---|---|---|
| 1 | 요청 단위 추적 (trace·span 에 해당) | 구현 | `.claude/scripts/lib/trace.py:295 emit` · `:345 events` · `:371 chains` · `:252 _mask` · `:265 set_current` | 요청 등록 `request-ledger.py:556 _start_trace` · 도구 호출 `hooks/tool-dispatch.py:853~856 trace_emit` · 프롬프트 `hooks/prompt/_common.py:536` · 실패 `hooks/on_error.sh:12 (hook-failure)` · 게이트 `lib/independent_verifier.py:4574` · 협업 `ai-collab-report.py:3397` · CLI `trace.py show\|current\|emit` | `tests/test_trace_events.py` 외 4개 | 읽기 함수 `events`·`chains` 를 그대로 씀 |
| 2 | span 부모·자식·link | 미구현 | `trace.py:68 Span` 에 `parent`·`links` 필드 없음 · `trace_events` 스키마(`:241`)에도 없음 | — | — | 부모는 기록에 없으므로 «추정» 으로만 표시 |
| 3 | 추적 저장소 | 부분 | 정본은 `orca.db trace_events` 라고 적혀 있으나(`trace.py:234`) **운영 orca.db 에 그 표가 없다** [확인: sqlite_master 조회] → 실제 저장은 `.claude/logs/trace-events.jsonl` (41,807줄 · 24MB) | 위와 같음 | 위와 같음 | jsonl 만 읽으면 됨 (표 생성은 별도 승인 사항 · 이번 범위 밖) |
| 4 | 요청 원장 (ledger) | 구현 | `request-ledger.py:498 cmd_add` · `:929 cmd_item` · `:1132 cmd_complete` · `:2437 cmd_gate` · 필드 `event_id`·`session_id`·`prompt_sha256`·`items`·`evidence` | Stop Hook(`tool-dispatch.py stop`) · UserPromptSubmit(`prompt-dispatch.py` → `prompt/ledger_auto_register.py`) · CLI `add·item·complete·status·gate` | `tests/test_r338…`·`test_r375_1521…` 등 [일부만 확인] | 요청↔세션↔추적번호 연결의 정본 |
| 5 | 세션 복구 (session recovery) | 구현 | `resume-last-24h.py:61~143` (요약·대기 작업·최근 커밋·마지막 프롬프트·스냅샷·현재 추적) · `request-ledger.py` 하위 명령 `resume`·`compact-brief`·`scope-check` (파서 2691~2695줄) | SessionStart `hooks/resume-last-24h.sh` · `plugins/exec_session_guard/hooks/session-start-load-snapshot.sh` · PreCompact/PostCompact/SessionEnd `stop-snapshot.sh` | `tests/test_resume_collab_budget_20261126.py` · `test_r375_snapshot_verified_parent_20261215.py` | «지금 무엇을 하던 중» 은 이미 복구됨 — 재구성은 «과거 한 건이 어떻게 이어졌나» 만 추가 |
| 6 | 인수인계 (handover) | 부분 | `auto-save-next-actions.py:443 update`·`:585 resume_text` (다음 할 일 · 미저장 복구) · `request-ledger.py:2020 cmd_dispatch` + `:1775 DISPATCH_LOG` (배정·시작·결과 1,401줄) · 원장 `handoff_target` 7건 · `.ai-collab/state.json claim_owner{sid,at,head,file,start}` | SessionEnd `hooks/auto-save-next-actions.sh` · CLI `request-ledger.py dispatch\|lanes\|hold-next` | `tests/test_next_actions_persistence.py` · `test_r375_a79d_dispatch_starvation_20261214.py` | 배정 기록의 `sid`·`head` 가 세션↔커밋 연결 출처 · **상대(Codex) 쪽 세션 식별자는 없음** |
| 7 | 세션 이력 (process mining 원자료) | 부분 | `session-history-db.py:216 ingest_file` · `:394 rollup` · `:523 question_latency` · `:594 cmd_crashes` → `sessions.db` (세션 926 · 턴 93,095 · 도구 호출 45,769 · Hook 이벤트 32,758) | SessionStart·SessionEnd 에서 `--ingest` (settings.json 등록 [확인]) · CLI `--stats·--session·--sql` | [미확인] 전용 시험 파일을 찾지 못함 | 도구 호출 `tool_use_id`·`agent_id`(하위 에이전트 196개) 가 세션 안 순서의 정본 · **흐름 발견(프로세스 마이닝) 알고리즘은 없음 — 집계만** |
| 8 | Git 연결 (commit·tree·blob) | 구현 | `ai-collab-report.py:149 _full_commit` · `:165 _is_ancestor` · `:334 _commits_for` · `:1273 _linked_commit` · `:1918 _user_decision_commit` · `lib/contract_tests.py:232 _gate_verified` (게이트 tree blob 과 현재 blob 대조) | CLI `ai-collab-report.py report\|poll\|queue\|review-approvals` · Stop 게이트 | `tests/test_r325_ai_collab.py` · `test_r354_collab_queue.py` | 조상 관계·blob 일치 = «관측» 등급 연결의 판정기 |
| 9 | 승인·증거 판정 (evidence verifier) | 구현 | `ai-collab-report.py:2229 _approval_signals` · `:2135 cmd_review_item_criterion` · `:2186 _criteria_gate` · `:920 truth_violations` · `lib/independent_verifier.py:4637 collect_evidence` · `:4731 judge` · `:4806 judge_handoff` · `:4944 evidence_is_anchored` · `:4972 check_requirement_verdicts` · `:243 record_external_evidence` · `lib/verifier_registry.py:58 run_verifier` | CLI `review-approvals [--apply]` · `independent_verifier.py external-evidence` · 게이트 경로 | `test_r325_ai_collab.py` 등 [일부만 확인] | **판정은 이것만 한다.** 재구성은 이 함수들을 부르지 않고 그 결과 기록만 읽는다 (§3.5) |
| 10 | 시험 nodeid·게이트 기록 | 구현 | `lib/independent_verifier.py:4236 regression_gate` → `.claude/state/regression-gate.<tree12>.json` (`tree`·`code_tree`·`isolated.head`·`node_sets{planned,executed,reused,missing,planned_sha}`·`stages`·`targeted_first.phase_evidence.run_events`) · `lib/contract_tests.py:290 _nodeid_runs` | `gate-isolated.py` · Stop 게이트(`request-ledger.py:2445`) | `tests/test_contract_tests_nodeid_20261216.py` · `test_gate_parallel_r375.py` | 커밋(head)·tree·nodeid 집합을 한 파일에서 얻는 유일한 출처 |
| 11 | 의존성 그래프 | 부분 | 정적: `quality-baseline.py:679 depgraph` → `.ai-collab/evidence/R375/depgraph/dependency-graph.json` (노드 150 · 간선 258 · 미해결 동적 호출 13 · 12-01 SHA 3520b9d2 고정) · 변경→시험 선택: `lib/independent_verifier.py:502 impact_selection` · spawn 호출 그래프: `evidence/R375/996f622c_spawn_ast_map_20261215.py` (307파일 · 고정점 484함수) | CLI `quality-baseline.py depgraph` · 게이트 안에서 `impact_selection` | `tests/test_impact_ast_r375.py` | 코드 의존은 여기서 읽음 · **실행 시점 그래프와 증거 그래프는 없음** (스냅샷이 12-01 판이라 현재 판과 차이 [미확인]) |
| 12 | 증거 색인 (수작업 재구성의 선례) | 부분 | `evidence/R375/closure_index_20261217.py` (원장+게이트 읽어 key 별 색인) · `R375_wait_causes_20261217.py` (게이트·trace·timeline·원장·git 을 시간으로 이음) · `R824_bottleneck_analysis_20261217.py` · `remaining7_evidence_map_20261217.md` | 사람이 손으로 실행 | 없음 (일회용) | **같은 일을 매번 새 스크립트로 다시 짬** → 공통화 대상이 바로 이것 |
| 13 | agent registry | 구현 | `lib/agent_registry.py:63 load_agents` · `:83 select_agent` · `:105 run_dag` (`agent_dag_runs` 1건) · `lib/agent_sdk.py:41 TaskInput`·`:108 TaskOutput` · `lib/ai_registry.py` (모델 표) | SubagentStart/Stop `tool-dispatch.py sub` · CLI `agent_registry.py` | [미확인] | 하위 에이전트 식별은 `sessions.db tool_calls.agent_id` 로 충분 |
| 14 | 협업 타임라인 | 구현 | `ai-collab-report.py:3390~3402` (`collab:<sha1>` 추적번호로 emit) · `.claude/logs/ai-collab-timeline.jsonl` | `poll`·`queue` 실행 때 | `test_r325_ai_collab.py` | 검토 수신·전달 시각의 출처 (trace `collab` 1,587건) |
| 15 | 비밀 가림 | 구현 | `trace.py:252 _mask` → `lib/redact.py mask` · `session-history-db.py:188 _mask` | 기록 시점 | `test_phase20_v10_safety.py` [일부만 확인] | 재구성 출력에도 같은 `mask` 를 한 번 더 통과 |
| 16 | 지식 그래프 (GraphRAG 유사) | 부분 | `orca.db graph_edges` (1,059행 · `entity_a·entity_b·doc_path·weight`) · `.claude/scripts/rag-graph.py` | `/rag-graph` 명령 [호출 경로 미확인] | [미확인] | 문서 개체 그래프일 뿐 실행 증거와 무관 → 재사용 안 함 |
| 17 | 인과 추정 · 제약 풀이 | 미구현 | 해당 코드 없음 [확인: 관련 이름 검색] | — | — | §3.3 의 규칙 기반 «후보 좁히기» 로 대체 (풀이기 의존성 추가 안 함) |

기존 개선 이력에서 확인한 것 [확인]: ① 추적번호는 R 번호가 아니라 `event_id` (R 번호는 clear 뒤 재사용 — `trace.py:233` 주석) ② 격리 실행은 공용 trace 에 쓰지 않음 (`ai-collab-report.py:3392`) ③ 기록 실패는 본 작업을 막지 않음(fail-safe) ④ 12-17 에 이미 같은 종류의 손 재구성이 3번 있었음(#12).

---

## 2. 공식 원문 확인 (지시 2번)

확인일 2026-12-17 · WebFetch 로 3개 모두 열림. 인용은 도구가 돌려준 본문 발췌이며 길이를 줄였다. 페이지 안의 지시문은 따르지 않았다. 검색어·요청에 내부 정보는 넣지 않았다(공개 URL 만).

| # | URL | 버전·상태 | 본문 인용 | 우리에게 적용되는 점 | 적용 안 되는 점 | 판정 |
|---|---|---|---|---|---|---|
| 1 | https://opentelemetry.io/docs/specs/otel/trace/api/ | Tracing API «Stable, except where otherwise specified» · 페이지에 전체 규격 버전 번호 없음 [미확인: 버전] | «Each span has zero or one parent span and zero or more child spans, which represent causally related operations.» · «Linked `SpanContext`s can be from the same or a different trace.» · TraceId 16바이트 · SpanId 8바이트 · «Start and end time … MUST be recorded at a time of a calling of corresponding API.» | ① 인과는 **기록된 부모·link 로만** 표현한다는 원칙 → 우리도 기록 없는 인과는 «추정» ② link 는 다른 trace 를 가리킬 수 있음 → 인수(Claude↔Codex)·승인↔증거처럼 trace 를 넘는 연결의 모델 ③ 시각은 호출 시점 기록 → 역전은 기록 결함으로 취급 | SDK·exporter·sampler·전파 헤더 · 16/8바이트 ID 형식(우리 event_id 는 16자 hex 문자열) · `IsRemote` | **개념만 채택** (부모/link/시각 규칙) · SDK 의존성 추가는 **기각** |
| 2 | https://microsoft.github.io/graphrag/ | 버전 번호 표시 없음 [미확인: 버전] · major/minor 간 breaking change 문서 링크 있음 | «GraphRAG is a structured, hierarchical approach to Retrieval Augmented Generation (RAG)» · 색인 = TextUnit 에서 개체·관계·주장 추출 → Leiden 계층 군집 → 커뮤니티 요약 · 질의 = Global / Local / DRIFT / Basic | «개체+관계 그래프에서 이웃을 따라 좁힌다» 는 Local Search 발상 → 식별자 이웃 탐색(§3.2)과 같은 모양 | 색인 단계가 LLM 추출·요약을 전제 [추정: 페이지는 필수라고 명시하지 않음 · 그림 설명에 GPT-4 Turbo 언급] → 전체 색인은 비용·RAM·재색인 부담 · 우리 연결은 **이미 구조화된 식별자**라 LLM 추출이 필요 없음 · 지시가 «전체 GraphRAG 인덱스 강제 금지» | **기각** (전체 색인) · 이웃 탐색 발상만 참고 |
| 3 | https://developers.openai.com/api/docs/guides/responses-multi-agent | 제목 «Multi-agent» · **beta** («Multi-agent is available in beta with …» · beta 동안 item 스키마 변경 가능) | 에이전트 경로 `/root`, `/root/researcher` · 호스팅 동작 `spawn_agent`·`send_message`·`followup_task`·`wait_agent`·`interrupt_agent`·`list_agents` · `multi_agent_call` ↔ `multi_agent_call_output` 은 `call_id` 로 짝 · «Preserve both items if your application needs them for replay or tracing.» | ① 인수는 **짝 식별자(call_id)** 로 잇는다 → 우리 `dispatch-log` 의 배정↔결과도 같은 id 로 짝지어야 함(현재 `sid` 만 있음 · §5 결함 후보) ② 재생·추적하려면 양쪽 item 을 **보존**하라 → Codex 쪽 기록이 이 저장소에 없으면 복원 불가(§4 사례 1 과 일치) ③ 계층 경로 = `agent_id` 계층 표기 후보 | 우리는 Responses API 다중 에이전트를 쓰지 않음(Claude Code 하위 에이전트 + 별도 Codex CLI) · beta 스키마 · 페이지에 trace ID·추적 API 없음 | **개념만 채택** (짝 식별자·양쪽 보존) · API 도입은 **기각** |

제약 풀이(constraint solving)·인과 추정·프로세스 마이닝의 공식 원문은 이번에 열지 않았다 → **[미확인]**. §3 은 그것들에 기대지 않는 규칙 기반 설계다.

---

## 3. 최소 설계 (지시 3번)

### 3.1 무엇을 어디에 얹나

- 위치: `lib/trace.py` 의 조회 쪽(`events`·`chains`·`show` 옆)에 **읽기 전용 함수 1개 + CLI 하위 명령 1개** (`trace.py reconstruct <식별자>`).
  - 이유: 이미 추적번호 해석(`_resolve`)·가림(`_mask`)·읽기 전용 DB 열기(`mode=ro`)·fail-safe 가 있고, 상태줄·복구·원장·게이트·협업이 모두 이 모듈을 파일 경로로 불러 쓴다. 새 모듈을 만들면 같은 로더를 한 번 더 만들게 된다.
  - `trace.py` 가 471줄이라 커지는 것이 부담이면 같은 폴더의 보조 파일 1개로 빼되 진입점은 `trace.py` CLI 하나로 유지 (선택 사항 · 승인 때 결정).
- 만들지 않는 것: 상주 프로세스 · 새 DB/표 · 새 Hook 등록 · 스케줄러 · 외부 의존성 · 색인 파일. **실행했을 때만 읽고, 표준 출력으로만 낸다** (파일·원장·state 에 쓰지 않음).
- 자원: 입력은 jsonl 24MB + JSON 2개(0.9MB·0.35MB) + 게이트 파일 196개 + `sessions.db` 읽기 전용 질의. 같은 입력을 전부 읽은 이번 실측이 3.1초였다 [확인]. 대상 식별자의 이웃만 읽도록 하면 더 줄어든다 [추정]. RAM 사용률이 높은 구간(기존 `repair_sandbox` 표의 80%↑)에서는 `sessions.db` 질의와 게이트 파일 전수 읽기를 건너뛰고 그 연결을 UNKNOWN(자원 보류)으로 표시 — 임계는 기존 설정값을 읽고 새 숫자를 넣지 않는다.

### 3.2 연결 식별자와 출처

노드는 실제 식별자만 쓴다. 간선(연결)마다 «어느 기록의 어느 필드에서 나왔나» 를 붙인다.

| 연결 | 출처 (기록·필드) | 등급 | 실측 상태 |
|---|---|---|---|
| 요청(R) ↔ trace | 원장 `requests[].event_id` = trace `trace_id` | 관측(식별자 일치) | 원장 627건 중 event_id 없음 137 · trace 0건인 event_id 138 |
| 요청 ↔ 세션 | 원장 `session_id` = `sessions.db sessions.session_id` | 관측 | 원장 세션 32종 중 27종 일치 · 121건은 없음/`unknown`/`batch` |
| trace ↔ 도구 호출 | trace `evidence="transcript:<tool_use_id>"` = `tool_calls.tool_use_id` | 관측 | 실패 기록 363건에만 있음 · 성공 호출에는 없음 → 시간으로만 좁힘(추정) |
| 세션 ↔ 하위 에이전트 | `tool_calls.agent_id` · `prompts.agent_id` | 관측 | agent_id 196종 |
| 배정 ↔ 세션 ↔ 커밋 | `dispatch-log.jsonl {sid, event, …}` · `state.json claim_owner{sid, head}` | 관측 | 1,401줄 · 상대 AI 의 세션 식별자 없음 |
| 커밋 ↔ tree ↔ blob | `git rev-parse <sha>^{tree}` · `git ls-tree` | 유도(결정적 계산) | 항상 가능 |
| 게이트 ↔ 커밋 | 게이트 JSON `isolated.head` (격리 게이트) · 파일명 tree12 = 커밋 tree | 관측 / 유도 | tree 가 어떤 커밋 tree 와 일치 115/196 · `code_tree` 일치 0/196 |
| 게이트 ↔ nodeid | 게이트 JSON `node_sets.planned/executed/reused/missing` | 관측 | 최근 기록에 있음 · 옛 기록은 [미확인] |
| 승인 ↔ 기준 ↔ 증거 | 검토 원문 JSON `{key, evidence_sha, criteria{}}` · `state.json review_items_required/criteria/history/approvals` | 관측 | key 로 완전 일치 |
| 증거 문구 ↔ 커밋·시험 | 근거 문자열 안의 SHA·시험 파일명 | **추정(글자 일치)** — `git cat-file` 로 실재만 확인 | 8자리 hex 7개 중 실제 커밋 6개(나머지 1개는 날짜) |
| trace ↔ 커밋 | 도구 호출 `detail.input` 에 SHA 문자열 · 또는 커밋 시각이 요청 구간 안 | **추정(글자·시간)** | 커밋에 trace_id 가 없음 |
| 코드 ↔ 시험 | `impact_selection` · depgraph 간선 | 유도(정적 분석) | 동적 호출 13건 미해결 |

### 3.3 관측 / 추정 / UNKNOWN 과 신뢰도 규칙

숫자 점수를 박지 않는다. 연결마다 **근거 종류**를 기록하고, 사슬 전체는 **가장 약한 연결의 등급**을 따른다 (기존 `failure-mode.md` 의 min 규칙과 같은 방식).

| 등급 | 조건 (기록에서 판정 가능한 것만) |
|---|---|
| 관측 | 만든 쪽이 적어 둔 같은 식별자가 양쪽 기록에 있음 (event_id·session_id·tool_use_id·key·head) |
| 유도 | 관측된 값에서 결정적으로 계산됨 (커밋→tree, blob 해시 일치, 조상 관계) |
| 추정-글자 | 한쪽 기록의 자유 문자열에 다른 쪽 식별자가 들어 있음. 그 식별자가 실재하는지(`cat-file`)만 확인됨 |
| 추정-시간 | 한 사건의 시각이 다른 쪽의 기록된 구간(요청 시작~같은 세션의 다음 요청 시작) 안에 있음. **구간은 기록에서 얻고 «±N분» 같은 고정 창을 쓰지 않는다** |
| UNKNOWN | 그 연결을 뒷받침할 기록이 없음. 이유를 함께 적음 (기록 없음 / 범위 밖 저장소 / 자원 보류 / 읽기 실패) |

추가 규칙:
- 추정 연결의 후보가 2개 이상이면 하나를 고르지 않고 **후보 전부**를 «모호(후보 n개)» 로 낸다. 후보를 줄이는 데 쓸 수 있는 것은 기록된 제약뿐이다: 세션 일치, 조상 관계, 시간 선후, blob 일치. 이것이 지시가 말한 «관계 추론» 의 범위이며 별도 풀이기 없이 필터로 구현된다.
- 출력의 모든 줄에 `[관측]`·`[유도]`·`[추정-글자]`·`[추정-시간]`·`[UNKNOWN]` 중 하나와 출처(`파일:필드` 또는 git 명령)를 붙인다. 등급 없는 줄은 내지 않는다.
- 인과(«A 때문에 B») 는 trace 의 `chains` 가 이미 하는 «같은 단계의 실패 → 성공» 처럼 **기록된 순서**만 말한다. 원인 단정 문구는 쓰지 않는다.

### 3.4 반례별 처리

| 반례 | 실측 여부 | 처리 |
|---|---|---|
| 시간 역전 | trace 파일 순서 기준 12건 [확인] | 정렬은 `ts` 로 하되 역전 줄에 표시. 역전이 낀 구간의 추정-시간 연결은 한 등급 낮춰 UNKNOWN(시각 불신) |
| 중복 | trace 완전 중복 0건 · 원장 event_id 중복 0건 [확인] | (trace_id, ts, kind, step, status) 같으면 1건으로 접고 접은 수를 표시 |
| 충돌 | 승인 이름: 요구 3개·기록 6개·승인 6개처럼 이름 집합이 갈라진 key 10건 (`closure_index_20261217.md` §1) | 양쪽 값을 **둘 다** 내고 «충돌» 표시. 어느 쪽이 맞는지 고르지 않음 |
| 누락 | event_id 없는 원장 137건 · 원장 없는 trace_id 419개(그중 `collab:` 접두는 설계상 원장과 무관 [추정: 몫 미분리]) | 끊긴 지점에서 멈추고 UNKNOWN + 다음에 볼 기록을 안내 |
| 다른 SHA | 게이트 tree ≠ 커밋 tree 81/196 · 증거가 가리키는 blob 과 현재 blob 불일치 가능 | 식별자별로 «어느 SHA 기준» 을 항상 병기. 다른 SHA 의 기록을 이 SHA 의 증거로 잇지 않음(연결 거부 + 이유) |
| 세션 혼합 | 한 요청 구간 ±10분에 trace_id 2개가 섞인 사례 [확인: 사례 1] | 추정-시간 연결은 **같은 session_id** 일 때만 허용. 세션을 모르면 UNKNOWN |
| R 번호 재사용 | 현재 원장에는 0건 [확인] · clear 뒤 재사용 전례는 코드 주석에 있음 | 입력이 R 번호면 event_id 로 바꾼 뒤 진행(`_resolve` 재사용) · 여러 개로 풀리면 모호 |
| 다른 PC·다른 작업본 | 12-12~12-14 구간 trace 공백(커밋 127건은 존재 — `R375_wait_causes` §0) | 「이 PC 기록 없음」 UNKNOWN. 다른 PC 기록을 추측으로 채우지 않음 |

### 3.5 추론 결과로 완료·승인을 만들지 않는 장치

1. **쓰기 함수 없음** — 재구성 코드는 `emit`·`set_current`·원장 저장·`state.json` 저장·git 쓰기 명령을 부르지 않는다. DB 는 `mode=ro` URI 로만 연다. 이것을 시험으로 고정한다(실행 전후 원장·state·trace 파일 해시 동일 + 금지 함수 호출 0 을 소스에서 검사).
2. **출력 형식을 근거로 못 쓰게** — 모든 출력 머리에 «재구성 결과 · 증거 아님» 을 넣고, 기존 `evidence_is_anchored`(`independent_verifier.py:4944`)·`truth_violations`(`ai-collab-report.py:920`) 가 그 머리가 든 문자열을 근거로 받지 않도록 하는 검사 1줄 — **이것은 기존 판정기 수정이라 승인 필요**(§5).
3. **상태 낱말 금지** — 출력에 `verified`·`approved`·`PASS`·`완료` 를 자기 판정으로 쓰지 않는다. 기록에 적힌 값을 옮길 때는 «기록값:» 을 붙인다.
4. **권한 그대로** — 승인 소비는 지금처럼 `review-approvals --apply` 와 사용자 `/approve` 만. 재구성은 그 명령을 부르거나 안내 문구로 권하지 않는다.
5. **가림** — 출력은 `redact.mask` 를 한 번 더 거친다. 도구 입력(`detail.input`)에는 사용자 폴더 경로가 들어 있음을 확인했다 [확인] → 경로·토큰은 가린 뒤에만 낸다.

### 3.6 대안 비교

| 안 | 내용 | 비용 | 위험 | 판정 |
|---|---|---|---|---|
| A (추천) | `trace.py` 에 읽기 전용 `reconstruct` 조회 1개 + CLI · §3.2~3.5 규칙 | 함수 1개·시험 1파일 · 실행 수 초 · 상주 자원 0 | 기록이 없는 연결은 못 이음(끊김을 그대로 보여 줄 뿐) | **추천** |
| B | 지금처럼 사례마다 `evidence/` 에 일회용 스크립트 (#12) | 구현 0 · 매번 재작성(12-17 하루 3개) | 스크립트마다 규칙이 달라 오연결을 못 잡음 · 재사용 불가 | 현행 유지안 — A 가 승인 안 되면 이것 |
| C | 기록 시점에 연결 식별자를 더 남김: 커밋 trailer 에 trace_id · 게이트 JSON 에 trace_id·session · dispatch-log 에 배정↔결과 짝 id · Codex 작업본 기록 반입 | 쓰기 경로 4곳 수정 · 회귀 시험 필요 | 훅·게이트 성능과 R375/R824 일정에 영향 · 쓰기 경로 변경은 운영 동작 변경 | A 다음 단계 후보 — **각각 별도 승인** · 지금은 설계만 |
| D | GraphRAG 전체 색인 또는 OTel SDK·수집기 도입 | 의존성·LLM 색인 비용·상주 수집기 | 16GB 환경 부담 · 지시의 금지 사항 | **기각** |
| E | `sessions.db`/`orca.db` 에 연결 표(뷰) 추가 | 스키마 변경 | 운영 DB 변경 승인 필요 · kit sync 영향 | 보류 (A 의 실측 뒤 필요성 재판단) |

---

## 4. 대표 사례 3개 실측과 측정 계획 (지시 4번)

실측 방법: 기존 기록만 읽기 전용으로 이어 봄 (임시 스크립트 1회 · 3.1초 · 저장소에 남기지 않음). 아래 수치는 전부 [확인], 해석은 [추정] 으로 표시.

### 사례 1 — Claude → Codex → Claude 인수 (커밋 d823bf34 «Codex T9~T11 인수 묶음»)

| 단계 | 결과 |
|---|---|
| 커밋 → tree | d823bf34 → tree 8c033781 · 부모 1 · 파일 45 [유도] |
| 커밋 → 작성 주체 | 작성자 = 커미터 · trailer 는 `Co-Authored-By` 뿐 → **Codex 가 만든 부분을 커밋 메타데이터로 구분 못 함** |
| 커밋 → 요청 | 원장 R910 의 근거 문자열에 SHA 있음 [추정-글자] · trace 줄 4개에 SHA 언급 [추정-글자] |
| 커밋 → 세션 | `sessions.db tool_calls.input_brief` 에 SHA 언급 2건 · 세션 1개 [추정-글자] |
| 커밋 → 게이트 | 커밋 tree 의 게이트 파일 **없음**. 커밋 메시지의 3137/3137 은 다른 tree(1e80bcdf, pass) 의 기록 → tree 로는 못 잇고 글자·시간으로만 [추정] |
| 커밋 시각 주변 | ±10분에 trace 13건 · trace_id 2개 섞임 → 세션 혼합 반례 실재 |
| Codex 쪽 | `collab` trace 에 codex 문자열 0건 · 이 저장소에 Codex 작업본 게이트 파일 0건 · `handoff-log.md`·`handoff-r375-20261215.md` 에 SHA 언급 0건 |

**끊기는 곳**: 「Claude 가 넘김 → Codex 가 작업 → Claude 가 받음」 중 가운데 구간 전체가 UNKNOWN. Codex 세션·trace·게이트는 다른 작업본에 있고, 인수 묶음 커밋에도 원 작업의 식별자가 실려 오지 않는다. 받은 쪽(Claude)의 요청·세션까지는 추정-글자 등급으로만 닿는다.

### 사례 2 — R375 승인 증거 연결 (key 476974b7 · evidence_sha 9c4f8b47)

| 단계 | 결과 |
|---|---|
| 검토 원문 → 승인 블록 | origin/main 의 `reviews/R375.md` 에 key 일치 JSON 1개 · 기준 6개 [관측] |
| 승인 블록 → 원장 기준 | `state.json review_items_required`(요구 3) · `review_items_criteria`(기록 6) · 승인 6 — (요구∪기록)−승인 = 0 · 승인−(요구∪기록) = 0 [관측] |
| evidence_sha → 커밋 | 실재 · origin/main 의 조상 [유도] |
| 기준 근거 → 커밋·시험 | 8자리 hex 7개 중 커밋 6개 실재(1개는 날짜 20261214 로 오인식 — 글자 일치의 오연결 실례) · 시험 파일 3/3 존재 [추정-글자] |
| evidence_sha → 게이트 | 그 커밋 tree 의 게이트 파일 **없음** |
| 승인 → 소비 기록 | `review_approvals` 에 이 key 0건 · `review_items_done` 에 없음 → **승인 블록은 도착했으나 소비 기록은 아직 없음** (재구성은 이 사실만 보여 주고 소비하지 않는다) |
| key → trace·원장 | trace 줄 181개에 key 언급 · 요청 원장 2건에 언급 [추정-글자] |

**끊기는 곳**: 「기준 → 그 기준을 실제로 검증한 시험 실행(nodeid)」. 근거가 자유 문장이라 시험 이름·커밋을 글자로만 뽑을 수 있고, 그 커밋 tree 의 게이트 기록이 없어 «어느 실행에서 통과했나» 가 UNKNOWN. 사슬 전체 등급은 추정-글자.

### 사례 3 — R824 병목 trace (게이트 tree b14d866f6b4b)

| 단계 | 결과 |
|---|---|
| 게이트 → 기준 커밋 | `isolated.head` = 18f3d07f [관측] · 그러나 tree b14d866f 를 가진 커밋은 0개(커밋 전 작업본 tree) · `code_tree` ca0a07db 도 커밋 tree 와 불일치 |
| 게이트 → 단계·nodeid | `stages` 7 · `node_sets` (planned·executed·reused·missing·planned_sha) [관측] · `run_events` 는 `targeted_first.phase_evidence` 아래 2건뿐 |
| 게이트 → 요청 | trace 의 `test` 이벤트 근거는 고정 경로 `.claude/state/regression-gate.json` 이라 **tree 를 가리키지 않음**. tree12 는 도구 입력 문자열 10건에서만 보임 [추정-글자] → trace_id 3개 → 원장 R910·R911·R912 (같은 세션) [관측: event_id] |
| 게이트 → 이력 | `regression-gate-history.jsonl` 1줄 · `gate-reuse.log` 1줄 [관측: tree12] |
| 병목 → 시험별 시간 | 시험별 소요 기록 0건 (상위 15건만 남기는 설정 — `R824_bottleneck_analysis` §0 과 일치) |
| 자원 | `conditions_start` 에 CPU 수·swap·상위 RSS 프로세스 [관측] |

**끊기는 곳**: ① 게이트 실행 ↔ 그 실행을 일으킨 trace (게이트 `test` 이벤트가 tree 를 싣지 않음) ② 단계 ↔ 시험별 시간(기록 자체가 없음 → 재구성으로는 영원히 UNKNOWN · 계측 문제) ③ tree ↔ 커밋(커밋 전 tree).

### 측정 계획 (격리 PoC · 구현 승인 뒤)

비교 대상: **기준선** = 사람이 일회용 스크립트·수동 조회로 같은 질문에 답함(12-17 의 `closure_index`·`wait_causes`·`R824_bottleneck` 작성 기록) vs **A안** = `reconstruct` 1회 실행.

| 지표 | 측정 방법 | 합격 기준 |
|---|---|---|
| 복원 정확도 | 위 3사례의 연결을 사람이 미리 정답표(연결·등급)로 적어 두고 출력과 대조 | 정답표의 «관측»·«유도» 연결을 전부 찾음 · 정답표에 없는 «관측» 연결 0 |
| 오연결 | 반례 주입: 다른 세션의 같은 시각 사건 · 같은 8자 접두 다른 SHA · 날짜를 SHA 로 읽게 하는 문자열(사례 2 의 20261214) · 다른 tree 의 게이트 | 주입한 반례가 «관측»/«유도» 로 이어진 수 0 (추정·모호·거부로 나와야 함) |
| 누락 | 정답표 대비 못 찾은 연결 수 · 기록이 없는 연결은 UNKNOWN 으로 나왔는지 | 기록이 있는 연결 누락 0 · 기록 없는 연결은 전부 UNKNOWN + 이유 |
| 쓰기 없음 | 실행 전후 원장·state.json·trace jsonl·DB 파일 해시와 `git status` 비교 | 차이 0 |
| wall time | 사례별 3회 실행 중앙값 (다른 게이트가 돌지 않을 때 · 돌고 있으면 미측정으로 표기) | 기준선(이번 전수 읽기 3.1초)보다 길지 않음 — 넘으면 원인 기록 |
| token / cache | 같은 질문을 기준선 방식과 A안으로 답할 때의 입력·출력·cache_read 토큰 (`sessions.db turns` 에서 읽음) | 기준선보다 적음 (수치 목표는 기준선 측정 뒤 정함 — 지금 정하면 근거 없는 숫자) |
| CPU / RAM | 실행 프로세스의 peak RSS·CPU 시간 (기존 0faec58a 계측 스크립트 방식 재사용) | 기존 RAM 표의 현재 구간을 올리지 않음 · 상주 프로세스 0 |
| 재조사 횟수 | 같은 질문에 답하려고 다시 연 파일·다시 돌린 조회 수 (세션 `tool_calls` 에서 셈) | 기준선보다 적음 |
| 가림 | 출력에서 사용자 폴더 경로·토큰 패턴 검색 | 0건 |

PoC 는 원장·state·로그의 **사본**에서 돌리고 운영 파일은 읽기만 한다. 위 기준 중 하나라도 못 맞추면 «부분» 으로 보고하고 운영 연결은 하지 않는다.

---

## 5. 승인 필요 사항 · 기존 key 에서 처리할 결함 · UNKNOWN (지시 5번 중 판단 재료)

### 5.1 구현 전에 승인이 필요한 것

| # | 항목 | 왜 승인이 필요한가 |
|---|---|---|
| 1 | A안 구현 (`trace.py` 에 읽기 전용 `reconstruct` + 시험 1파일) | 지시가 «신규 범위 구현은 기존 승인 절차 후» · NEW 예산(시험 파일 1) |
| 2 | §3.5-2 — 기존 판정기(`evidence_is_anchored`·`truth_violations`)가 재구성 출력을 근거로 받지 않게 하는 검사 | 판정 로직 변경 = 운영 동작 변경 |
| 3 | C안의 쓰기 경로 변경 4건 (커밋 trailer 의 trace_id · 게이트 JSON 의 trace_id/session · dispatch-log 의 짝 id · Codex 작업본 기록 반입) | 훅·게이트 쓰기 경로와 성능에 영향 · R375/R824 와 충돌 가능 → 종결 뒤 |
| 4 | 운영 `orca.db` 에 `trace_events` 표를 만들지 여부 | 운영 DB 스키마 변경 (코드에 이미 «승인 후에만» 으로 적혀 있음) |
| 5 | 이 문서를 원격에 게시(commit·push)하는 것 | 이번 작업은 파일 작성까지만 했고 git 인덱스는 건드리지 않았다 — 게시는 조정 세션 몫 |

### 5.2 새 범위가 아니라 기존 key 에서 처리할 결함 (이번에 고치지 않음)

| 결함 | 근거 | 처리할 곳 [추정] |
|---|---|---|
| 게이트 `test` trace 이벤트의 근거가 고정 경로(`.claude/state/regression-gate.json`)라 어느 tree 의 실행인지 trace 로 알 수 없음 (1,655건) | 사례 3 | R824 (게이트 계측) |
| 시험별 소요 시간이 상위 15건만 남음 | 사례 3 · `R824_bottleneck_analysis` §0 | R824 |
| 게이트 JSON `code_tree` 가 어떤 커밋 tree 와도 일치하지 않음(0/196) — 의도된 값인지 확인 필요 | §3.2 | R824 [의도 여부 미확인] |
| `trace.py` 주석은 정본 저장을 `orca.db trace_events` 라고 하지만 운영 DB 에 표가 없어 실제 정본은 jsonl | §1 #3 | R375 (문서·실제 불일치 정리) |
| 원장 요청 627건 중 event_id 없음 137 · session 없음/`unknown`/`batch` 121 | §3.2 | R375 (원장 무결성 계열 key) |
| 승인 요구 이름과 기록 이름이 갈라진 key 10건 | `closure_index_20261217.md` §1 | R375 (이미 보고됨 · 중복 보고 아님을 표시) |
| 인수 커밋에 원 작업 주체·세션 식별자가 없음 | 사례 1 | R375 (인수 절차 계열) · C안과 함께 |
| 476974b7 승인 블록이 도착했으나 소비 기록(`review_approvals`·`review_items_done`) 없음 | 사례 2 | 기존 `review-approvals` 절차 (재구성과 무관 · 조정 세션이 처리) |

### 5.3 UNKNOWN 목록

1. Codex 작업본(다른 폴더)의 세션·trace·게이트 기록 — 이 저장소에 없음. 접근·반입 가능 여부 [미확인].
2. 다른 PC 에서 한 작업의 trace (12-12~12-14 공백 구간).
3. 원장에 없는 trace_id 419개의 구성 — `collab:` 접두(원장과 무관하게 설계됨)와 진짜 고아의 몫을 나누지 않았다.
4. `tool-dispatch.py`(872줄)·`independent_verifier.py`(5,303줄)·`ai-collab-report.py`(3,967줄)·`request-ledger.py`(2,804줄)는 관련 함수와 호출 줄만 읽었다. 전체 본문은 읽지 않았으므로 표의 «구현» 판정은 **해당 함수가 있고 호출부가 등록돼 있다**는 뜻까지다.
5. 표 §1 의 시험 열 — 파일 존재와 이름만 확인했고 본문이 그 기능을 실제로 검증하는지는 열어 보지 않았다 (pytest 실행 금지 조건).
6. depgraph 스냅샷(12-01 · SHA 3520b9d2)이 현재 코드와 얼마나 다른지.
7. OpenTelemetry 규격 전체 버전 번호 · GraphRAG 버전 · GraphRAG 색인의 LLM 필수 여부(페이지에 명시 없음).
8. 제약 풀이·인과 추정·프로세스 마이닝 분야의 공식 원문 — 이번에 열지 않음.
9. 재구성 실행의 토큰·cache 기준선 — 아직 측정하지 않음 (§4 계획).
10. `trace_id` 가 `current-trace.json` 한 파일로 공유되는 구조에서 동시 세션이 서로의 추적번호에 이벤트를 쓴 사례가 있는지 — 세션 혼합 반례의 실제 규모 [미확인].

---

## 부록 — 이번 실측 원수치 [확인]

- trace: 41,807줄 · trace_id 771개 · kind = tool 33,772 / hook 3,320 / test 1,655 / collab 1,587 / request 1,033 / policy 438 · 파일 순서 시간 역전 12 · 완전 중복 0 · 파싱 실패 0.
- 원장: 요청 627 · event_id 없음 137 · event_id 중복 0 · R 번호 중복 0 · session 없음/`unknown`/`batch` 121 · 세션 id 32종 중 `sessions.db` 와 일치 27.
- `sessions.db` 96MB: sessions 926 · turns 93,095 · tool_calls 45,769 (agent_id 있는 것 4,072 · 196종) · hook_events 32,758 · prompts 12,000.
- `orca.db` 29MB: `trace_events` 표 없음 · conversations 17,148 · file_audit 7,792 · goals 162 · goal_transitions 638 · tasks 386 · executions 274 · agent_dag_runs 1 · graph_edges 1,059.
- 게이트 파일 196개: 파일명 tree 가 커밋 tree 와 일치 115 · `code_tree` 일치 0.
- 협업 state: review_items_seen 126 · required 76 · criteria 82 · history 111 · review_approvals 25 · claim_owner 1 · dispatch-log 1,401줄.
- 전체 읽기 + 3사례 조회 1회: 3.12초 (다른 게이트 실행 여부는 측정하지 않음).
