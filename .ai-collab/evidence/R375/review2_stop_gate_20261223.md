# review2 — Stop 게이트 판정 독립 결함 검토 (30회 중 2회차 · 2026-12-23)

범위: `.claude/scripts/request-ledger.py` `independent_next` · `cmd_hold_next`(기아 상한·차단 상한·유효 범주) · `dispatch-start/beat/end` · `closure-submitted`/`review_wait_keys`/`_closure_state_lines`/`dev_residual` · `gate`(`_cmd_gate_core`·`main`) + `.claude/hooks/tool-dispatch.py` stop 경로 · `stop-request-ledger-gate.sh`.
방법: 모든 재현은 임시 ROOT(`CLAUDE_PROJECT_DIR`=scratchpad 아래 임시 폴더 · `ORCH_TEST_MODE=1`)에서 실제 실행. 운영 원장·dispatch-log·.ai-collab 은 읽기만 (운영 blame 캐시 쓰기는 monkeypatch 로 막음). 소스 수정 0.
재현 스크립트 폴더: `C:\Users\ja205\AppData\Local\Temp\claude\s\572871044149\scratchpad\review2\` (공용 하네스 `h.py`).
제외(오늘 이미 고친 것): `_CLOSE_REQ_RX` «인정해 주세요» · `_MUTATING` 추가 · 인자 strip · fatal rc 3.

## 확정 결함 (심각도 순)

| # | 파일:줄 | 결함 | 재현 명령 | 실제 출력 | 심각도 | 고칠 방향 |
|---|---|---|---|---|---|---|
| G1 | `request-ledger.py:2840-2850` `_dispatch_append` (+ 잠금 없는 호출부 `:2768`·`:2825` hold-next · `:3732`·`:3742` independent_next · `:1883`·`:1890` `_note_dev_pause`) | dispatch-log 쓰기의 일부만 `_DispatchLock` 안. 잠금 없는 쓰기(open "a")가 잠금 쓰기와 겹치면 Windows 에서 줄이 **덮여 사라지고 깨진 줄이 생김** → ① rc 0 으로 끝난 `dispatch-end done` 줄이 사라져 그 배정이 90분 동안 «실행 중»(그 뒤 재배정 = 중복 개발) ② 깨진 줄 1개가 생기면 `dispatch-start` 가 **영구 rc 4** (자동 복구 경로 없음) | `t5b_mixed.py` (잠금 start/end 400쌍 1프로세스 + 잠금 없는 hold_invalid 4000줄 2프로세스) · 단순판 `t5_append.py` | 단순판: `lines 8872 expected 12000 bad 0` (26% 유실) · 혼합판: `L 성공 보고 12` · `events {'start': 12, 'end': 11, 'hold_invalid': 7232} bad 1` · `end 없는 start ['R9@0000000000000008']`(end 는 rc 0 보고) · 이후 `dispatch-start` → `[UNKNOWN] dispatch-log 손상 1줄 — 신규 배정 거부` `rc=4` | 높음 | 모든 `_dispatch_append` 를 `_DispatchLock` 안에서 (재진입 허용 깊이 카운터) · 깨진 줄은 위치·개수만 보고하고 그 줄 cid 범위만 UNKNOWN 처리(전체 영구 거부 X) |
| G2 | `request-ledger.py:4519-4529` `main` (gate 는 예외 시 0) + `tool-dispatch.py:925-935` | Stop 게이트 판정 중 예외(`independent_next`·`_candidate_open` 등 내부 try 밖)가 나면 `fatal` 한 줄 뒤 **rc 0 = Stop 허용** — 이 세션의 미완료 요청이 있어도. tool-dispatch 의 «필수 Stop 검사 판정 없음 = 1회 차단» 안전장치는 rc≠0·2 일 때만이라 발동 안 함. 원장 읽기 실패는 fail-closed(`:4148-4156`)인데 판정 예외는 fail-open — 같은 종류 불일치 | `t3_failopen.sh` (같은 원장: 세션 S3 pending R1 · state.json `review_items_seen` 한 값만 문자열) | 대조(정상 state.json) `rc=2` · 값 하나 손상 `rc=0` + `[request-ledger] fatal: AttributeError: 'str' object has no attribute 'get'` | 높음 | gate 는 예외 시 0 이 아닌 rc 1(또는 3) → tool-dispatch 가 1회 차단·stop_hook_active 재실패 시 통과 (무한 차단 방지 기존 장치 재사용) · 또는 `_cmd_gate_core` 의 `_nxt` 호출을 try 로 감싸 실패 = 안내 없음으로 보고 아래 blocking 판정은 계속 |
| G3 | `request-ledger.py:3714-3719`·`:3724-3734`·`:3735-3746` `independent_next` | 세션 상태 파일(auto-continue)을 **잠금·병합 없이 `f.write_text(json.dumps(seen))` 로 직접 덮음** (12-22 R999 가 `_auto_write` 만 병합으로 고침 · 이 3곳은 남음). Stop 판정이 seen 을 읽은 뒤 다른 프로세스(같은 세션 하위 에이전트·다른 창)가 한 hold-next 보류와 `hold_count` 가 사라짐 → 보류한 후보를 Stop 이 다시 배정(중복 개발) + 기아 상한 우회 | `t2_race.py` (`_reeligible_holds` 호출 시점에 hold-next 2건을 끼워 넣어 경합 재현 → reeligible 직접 쓰기 경로) | `동시 hold-next 직후 … held [A, B, C] hold_count {B: 2, C: 1}` → `Stop 판정 뒤 held [B] hold_count {B: 1}` · 안내 `다음 작업 R9@cccccccc00000000`(방금 보류한 C) · `B 3회째 보류 rc 0 (상한 2 이면 3 이어야 함)` | 중 | 3곳 모두 `_DispatchLock` 안에서 현재 파일을 다시 읽어 «이번에 바꾼 키만» 반영 (`_auto_write` 에 삭제·표시 연산 추가) |
| G4 | `request-ledger.py:2023` 과 `:2397` (`_OTHER_CONSTRAINT_RX` 이중 정의) · 소비자 `:2004`(`_held_now`)·`:2774-2775`(`cmd_hold_next`) | 같은 이름을 두 번 정의해 뒤 정의(선행·의존·파일 충돌·실측·측정·유휴·단독 없음)가 이김 → «판정 대기 · 선행 의존: R354@… 결과 필요» 처럼 **실제 의존이 함께 적힌 사유를 판정 대기만으로 봄**: `--blocked` 거부(rc 4) · 일반 보류도 Claude 잔여가 있으면 거부 · 저장된 같은 보류도 `_held_now` 가 빼서 다시 배정. 사유 감사(`_hold_reason_audit`)는 같은 사유를 `valid ['파일 충돌·선행 의존']` · `judge_only False` 로 판정 — 안내(«판정 대기는 BLOCKED 아님»)와 감사 결과 불일치 | `t1_shadow.py` · `t1b_held.py` | `정의 줄: [2023, 2397]` · `audit: {'valid': ['파일 충돌·선행 의존'], … 'judge_only': False}` · `blocked rc 4 | … 판정 대기는 종결 대기일 뿐 지금 불가(BLOCKED)가 아님` · 앞 정의로 바꾸면 `blocked rc 0` · `보류 유지? False` (판정 대기 글자 없으면 `True`) | 중 | 2397행 이름을 `_GATE_OTHER_CONSTRAINT_RX` 로 분리 (`_gate_file_conflict_only` 전용) · judge-only 판정은 `audit["judge_only"]` 하나로 통일 |
| G5 | `request-ledger.py:2568` `_CL_DEP_HOLDER_RX` · `:2575` `_CL_ETC_EVID_RX` · `:2388` | 보류 사유의 «유효 범주» 근거가 글자 모양뿐: 아무 `R\d+`(자기 요청 번호 포함)·8자 16진 단어가 있으면 «선행 의존»/«기타» 로 인정 → 12-15 P0 «자의적 보류 거부» 우회. 후보당 기아 상한(보류 2 · 차단 4)까지 각 90분 숨김 가능 | `t4_weak_reason.py` | `R375@1111… «일단 나중에 할게요 R375» rc=0 audit=['기타']` · `R375@3333… --blocked «선행 의존: R375 나중에» rc=0 audit=['파일 충돌·선행 의존']` · `«귀찮아서 보류 deadbeef» rc=0` · 대조 `«일단 나중에 할게요 정말로» rc=4` | 중 | 의존 대상 R번호는 후보 자신의 요청 번호와 다를 것 + 그 요청이 원장/state 에 열린 상태인지 대조 · 8자 16진은 존재하는 커밋·key 인지 확인 (`_commit_evidence` 재사용) |
| G6 | `request-ledger.py:2254-2265` `_closure_state_lines` | 상태 판정이 **줄 단위**: 한 줄에 key 가 여럿이거나 같은 줄 다른 구절에 «진행 중» 이 있으면 종결 요청 key 도 부정으로 봄 (부정이 줄 전체를 이김) → closure-submitted 미기록 · review_wait_keys 에서 빠져 재배정 가능 | 합성: `_closure_state_lines(["## 2026-12-23 11:00","- 1234abcd 종결해 주세요 · 9876fedc 는 진행 중"])` · 실보고 읽기 전용 대조(`.ai-collab/reports/R375.md`) | 합성 `{'9876fedc': (2, False), '1234abcd': (2, False)}` · 실보고 8314행 `R375@9243a099…` 줄: POS `종결해 주세요` · NEG `진행 중` («1c068c37 잔여로 진행 중» 구절) → 부정 · 마지막 상태 줄에 종결 요청 글자가 있는데 부정 판정된 key 22건 | 중 (9243a099 는 현재 리뷰 잔여 owner=claude 라 다른 경로로도 후보 — 이번 판정 변화 영향 [미확인]) | 줄을 key 기준 구절(« · »·표 칸)로 나눠 key 가 속한 구절의 상태 표현만 적용 |
| G7 | `request-ledger.py:653-686` `cmd_add_batch` | `cmd_add`(R578 교정: 세션 id 를 `CLAUDE_CODE_SESSION_ID` 로 채움)와 달리 session_id 를 안 남김 → 세션 id 없는 항목은 `:4205` 규칙으로 **모든 세션의 Stop 을 막음** (같은 결함 종류의 미전파) | `CLAUDE_CODE_SESSION_ID=SA … add-batch '["A 세션 일"]'` → 세션 SB payload 로 `gate` | `[request-ledger] 0/1 완료 · 미완료 1건: ☐ R1: A 세션 일` `rc=2` (SB 가 SA 의 일로 막힘) | 낮음 (호출부 = 시험뿐 · grep 5파일) | `cmd_add` 와 같은 세션 채우기 + idempotency 적용 |

## 재현 못 한 후보

| 후보 | 근거·한계 |
|---|---|
| hold-next 끼리 동시 실행 시 기아 상한 초과 | 12-23 `_MUTATING` 추가로 CLI hold-next 는 원장 `_Lock` 으로 직렬 → 경합 없음 [확인 · 코드 `:4414-4416`]. 남는 경합은 Stop 판정 쪽(G3) |
| `_DispatchLock` 30초 대기 초과 → gate LedgerError → rc 0 | Stop 훅 상한 25초(`tool-dispatch.py:166`)가 먼저 와 «판정 없음 = 1회 차단» 경로를 탐 [추정 · 실행 안 함] |
| 실보고 «부분 종결해 주세요 · 나머지 미착수» 25줄 | `미착수` 가 부정으로 잡혀 판정 대기 아님 → 남은 몫이 Claude 미착수라 후보 유지가 맞을 수 있음 (판정 정책 문제 · 결함 확정 못 함) |

## 결함 아님으로 확인한 것

| 항목 | 확인 |
|---|---|
| dispatch token·generation·stale | `t7_dispatch.py`: `dup start 3` · `beat no token 2` · `beat bad token 3` · `beat waiting 0 True` · 다른 세션 token 위임 end `0` · 늦은 end `3` · `valid done 1` · 91분 뒤 running 아님 · `start --result` 거부 `2` |
| 운영 dispatch-log 손상 | 읽기 전용 대조: 8496줄 · 깨진 줄 0 (G1 은 아직 운영에서 발생 안 함 · 유실은 흔적이 남지 않아 [미측정]) |
| 운영 원장 세션 없는 열린 항목 | 119건 세션 없음 · Stop 을 막는 것(`is_blocking`) 0건 |
| 같은 미완료 반복 해제 뒤 다음 턴 통과(`_gate_loop_exceeded` released) | R371 설계대로 (집합이 바뀌면 다시 막음) |
| tool-dispatch `_runnable_left` 의 review_wait_keys 예외 = 후보 제외 vs independent_next 예외 = 후보 유지 | 정책 차이(과잉 차단 방지 vs 숨김 방지) · 결과는 «개발 없는 종료 차단» 만 약해짐 (결함 판정 보류) |

## 한계
- G1 은 Windows CRT 의 append(끝으로 이동 후 쓰기, 원자적 아님) 동작에 기대며 스트레스(프로세스 3개·수천 줄)로 재현 — 실운영 빈도는 [미측정].
- G2 의 예외 유발은 state.json 값 하나 손상으로 만들었다 — 실운영에서 같은 예외가 난 기록은 찾지 않음 ([미확인]). 구조(어떤 예외든 rc 0)는 코드·실행으로 확정.
- G3 은 `_reeligible_holds` 에 경합을 끼워 넣은 결정적 재현 — 실제 두 프로세스 동시성은 R999 실기록(같은 종류)으로만 뒷받침.
- 무거운 전체 시험 묶음 실행 안 함. 소스 수정 0.
