# R375 a4ca50f07cd98f13 잔여 — 실제 운영 호출 경로 인벤토리 + 실기록 명령 자원 도출 실행 (2026-12-23)

## 요구 원문 (state.json review_items_seen)
> 최신 tool-dispatch.py Stop/계약 시험/admission/dispatch/작업 상태/전파 호출부 및 대상 프로젝트 설정·테스트 확인. 작업별 실제 read/write 자원(서버 인스턴스, 포트, DB/schema, 파일/worktree, 환경, 계정, CPU/RAM/I/O)과 선행 조건을 동적으로 도출. 단순 '시험 중' 또는 작업 종류로 전역 대기 금지. 불명확한 충돌은 확인/격리 후 실행.

최신 부분 승인 잔여 (리뷰 4863행): «현재 운영 DAG 호출 경로 부재 … 모든 실제 Stop/dispatch/전파 호출부의 자동 자원 도출 및 CPU/RAM/I/O·서버 실제 인스턴스까지 일반화한 종결은 불가. 해당 연결 범위만 잔여; 동일 구현/시험 재제출 금지.»

## 이번 범위
기존 구현(cc7da758 derive_resources · 94954edb 별칭 시험)은 재제출하지 않는다. 이번에 한 것: (1) 지정 호출부 전부의 실제 연결 여부를 AST 로 실측 (kit + 대상 2곳) (2) 실제 세션 기록 Bash 명령 3,000건에 설치된 `derive_resources/_conflicts` 를 실행 (3) 실기록에 나오는 불명확 자원 모양 반례 실행.

실행: `python -B .ai-collab/evidence/R375/a4ca50f0_callpath_derivation_20261223.py` → 같은 이름 `.json`
- 읽기 전용 (sessions.db 는 `mode=ro` · 소스 AST 파싱) · 모델 호출·DAG 실행 0 · 운영 state 쓰기 0 [확인 · 감사 훅].

## 1. 지정 호출부 연결 실측 [확인]
kit 운영 .py 329개(시험·worktree 제외) AST 호출 목록:
| 함수 | 호출 위치 (agent_registry.py 밖) |
|---|---|
| `run_dag` · `resume_dag` | **없음** (`agent_registry.py:928` resume_dag→run_dag · `:937` CLI `resume` 만) |
| `derive_resources`·`_resource_sets`·`_conflict_free`·`_conflicts` | 없음 (전부 agent_registry.py 안) |
| `import agent_registry` | `agent_sdk.py:23,29` · `platform_api.py:89`(dag_status 조회) · `:122`(dag_review 기록만) · `:143`(agents 목록) — DAG 실행 아님 |
| `.sh/.bat/.ps1/.json/.md`·settings.json 의 `agent_registry` 언급 | 0 |

검토 지정 범주별:
| 범주 | 파일 | agent_registry/자원 도출 사용 |
|---|---|---|
| Stop/도구 디스패처 | `.claude/hooks/tool-dispatch.py` · `stop-request-ledger-gate.sh` | 없음 |
| admission | `lib/repair_sandbox.py` | 문서 문자열 «run_dag» 언급(465행)만 · 호출 없음 · `lib/broker.py` 없음 |
| dispatch | `route.py` · `lib/router.py` (`orca-dispatch.sh` 는 kit 에 없음) | 없음 |
| 작업 상태 | `request-ledger.py` | 없음 (memory_admission 만 1796·1872행) |
| 전파 | `merge-to-target.py` | 없음 (memory_admission 만 1978행) |

대상 IFRS_PJT·ICMAI_PJT: `agent_registry.py` 해시 cac4da8e0371c5aa = kit 작업본과 같음 · `derive_resources` 포함 · 대상 .py 327개 중 run_dag/resume_dag/derive_resources 외부 호출 0 · 설정·스크립트 텍스트 언급 0 [확인].

→ 결론 [확인]: 자원 자동 도출은 `run_dag`(CLI `agent_registry.py resume`) 안에서만 쓰이고, 검토가 지정한 Stop/dispatch/작업 상태/전파 호출부 어디에도 연결돼 있지 않다. 리뷰가 말한 «운영 DAG 호출 경로 부재» 가 현재 판(kit·대상)에서도 그대로다.

## 2. 실기록 명령 3,000건에 도출 실행 [확인]
sessions.db tool_calls 최근 Bash 3,000건:
- 자원이 도출된 명령 252건 (8.4%) · 종류: git:index 쓰기 213 · db 읽기 31 / 쓰기 5 · worktree 쓰기 4 · account 읽기 2. 포트·서버형 DB·서비스·env 는 0 (이 PC 기록에 해당 명령이 거의 없음 — 해당 분기 실기록 검증 불가 [미확인]).
- 서로 다른 세션이 60초 안에 낸 명령 쌍 939개에 `_conflicts` 실행 → 충돌 0 쌍 (현재 규칙 기준). 아래 3번처럼 도출이 놓치는 모양이 있어 «실제 충돌 0» 으로 읽으면 안 된다 [추정].
- git 색인 별칭 실행: `git add` · `git -C . add` · `git -C "<kit 절대>" add` 모두 `git:index@c:/pjt/orchestration_v1/.git` · `-C <IFRS>` 는 다른 정체 [확인] (94954edb 시험과 같은 결과 · 실데이터 cwd 로 재확인).

## 3. 불명확 자원 반례 [확인]
| 실기록 모양 (3,000건 중 수) | 작업 cwd | 도출 결과 | kit `git add` 와 충돌 판정 |
|---|---|---|---|
| `cd <kit> && git add …` (12건) | 대상(IFRS) | `git:index@c:/ifrs_pjt` | **False (놓침)** |
| `K=<kit>; git -C "$K" add …` (1건) | 대상(IFRS) | `git:index@c:/ifrs_pjt/$k` | **False (놓침)** |

요구 «불명확한 충돌은 확인/격리 후 실행» 미충족: 셸 `cd` 와 변수 경로를 모르는 자원으로 표시하지 않고 작업 cwd 기준으로 단정한다.

## 발견 결함
1. 자원 도출 미연결 — `.claude/scripts/lib/agent_registry.py:711` (`_resource_sets` 안 `derive_resources`) 의 소비자는 `:378 _conflict_free`·`:766 wave_states` → `run_dag` 뿐이고 `run_dag` 의 운영 진입은 `:937` CLI 하나. 재현: 위 스크립트 실행 → JSON `checks["운영 코드에서 run_dag/resume_dag 호출부 (agent_registry 밖)"] = []`.
2. `cd`·변수 경로 git 명령의 색인 정체 오판 — `.claude/scripts/lib/agent_registry.py:642-644` (`_GIT_INDEX_W_RX` 는 `-C` 인자만 보고 앞의 `cd` 를 무시) · `:673-702 _git_index_identity` 는 `$K` 를 글자 그대로 경로로 이어 붙임. 재현:
```text
cd C:\pjt\orchestration_v1
python -B -c "import sys; sys.path.insert(0,'.claude/scripts/lib'); import agent_registry as ar; B={'command':'git add y','cwd':r'C:\pjt\orchestration_v1'}; C={'command':'cd C:/pjt/orchestration_v1 && git add z','cwd':r'C:\IFRS_PJT'}; print(ar._resource_sets(C)[1], ar._conflicts(B,C))"
```

출력: `{'git:index@c:/ifrs_pjt'} False`
3. (b522fc18 문서와 공통) `run_dag` 의 `reserve_memory` 가 pytest 밖에서 자기 잠금으로 멈춤 — `repair_sandbox.py:1166`·`:1327`·`:1018` · 재현·출력은 `b522fc18_state_transition_20261223.md` «발견 결함».

## 판정
**부분 (PARTIAL)** — 지정 호출부 전수 연결 여부·실기록 도출 결과는 실행으로 확인 [확인]. 요구의 «Stop/dispatch/전파 호출부에서 작업별 자원 동적 도출» 은 연결 자체가 없어 미충족 · 불명확 자원 처리 결함 2모양 발견 · CPU/RAM/I/O 작업별 도출은 도출 함수에 없음(메모리는 별도 admission) [확인]. 연결·수정은 코드 개발 필요 (이번 범위 밖 · 코드 수정 금지).
