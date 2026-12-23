# Q05 ④ Adaptive concurrency — 실기록 재현 (2026-12-24 06:52 · R795 · 문서만)

요구: 재분류표 `Q01_Q13_reclass_20261223.md:33` «④ lib/repair_sandbox.agent_counts_by_memory 실측 대기·지연 기반 히스테리시스 — 먼저 실기록 재현 문서» · 새 엔진 금지(148979f9·ac9d67bc 와 겹침).

## 1. 실기록 집계 (같은 명령 출력)

| 기록 | 내용 | 수치 |
|---|---|---|
| `.claude/state/dispatch-log.jsonl` 8705행 | 메모리 개발 중지 pause→resume 쌍 (같은 세션) | 847쌍 · **60초 안 재개 809 (95.5%)** · 간격 중앙 0.019초 · 최대 3421초 · 1시간 안 pause 최대 216회 · 기간 12-15~12-23 |
| 같은 809쌍의 pause 시점 상세 | commit % / 물리 % | commit 중앙 25.0% (최대 87.7 · 90 초과 0) · 물리 중앙 78.2% → 막은 원인 = commit 이 아니라 물리 RAM 표 |
| `.claude/logs/regression-gate-history.jsonl` 228행 중 메모리 대기 기록 181 | 대기 300초(GATE_MEM_WAIT_SEC 기한) 꽉 채운 게이트 | 35건 · 35/35 시작 시 commit ≥80% · 시작 중앙 84.5% · 최고 중앙 91.0% · 최고 ≥95% 5/32 |
| 같은 181 중 대기 <290초 | | 146건 · 시작 중앙 65.5% · 최고 중앙 81.7% · 최고 ≥95% 7/146 |

## 2. 원인 (코드 · 재현)

1. 물리 RAM 표 판정(`lib/repair_sandbox.py` memory_admission 의 `ram["max"] <= 0 → blocked`)에 히스테리시스가 없다. 직전 단계(prior) 붙잡기는 commit % 만 본다(같은 함수 `prior == "blocked" … pct > block_pct - gap` · pct = commit).
2. Stop 게이트의 판정 `request-ledger.py` `_memory_state` 는 `memory_admission()` 을 prior 없이 부른다 (admission_now 의 상태 파일 경로를 안 탐).
3. [정정 · 자기 결함 점검] 처음 판은 «한 Stop 에서 independent_next 가 두 번 불린다(4151·4178)» 라 적었으나 틀림 — 4151 은 계약 차단 경로에서 부른 뒤 곧바로 return 2 (같은 Stop 에서 4178 로 가지 않음). 같은 세션에서 수 ms 사이 두 판정이 나온 출처는 [미확인] · 후보 = 다른 훅 경로의 independent_next 호출(`.claude/hooks/tool/wait_with_work.py:23`). 출처와 무관하게 직전 단계 없는 판정 두 번이 경계 양쪽에 걸리면 pause→resume 이 생긴다는 4행 재현은 그대로 유효.
4. 재현 (순수 함수 · commit 25% · 물리 여유 3.3GB 고정 · 물리 % 만 바꿈):

```text
prior= None    80.1%→blocked | 79.9%→normal | 80.2%→blocked | 79.8%→normal
prior= blocked 80.1%→blocked | 79.9%→normal | 80.2%→blocked | 79.8%→normal
```

5. 게이트 메모리 대기(`lib/independent_verifier.py` `_wait_memory_for_heavy`)는 기한 300초 동안 재개선(75%) 아래로 내려간 적이 35건 중 0건 → 대기 = 지연만 늘고 압력은 그대로 (R339 주석의 11-20 실측과 같은 결론). 기한 뒤 그대로 시작 → 최고 ≥95% 비율 15.6% (대기 없던 게이트 4.8%).

## 3. 보완 설계 (기존 정본 안 · 새 엔진 X)

| # | 할 일 | 위치 | 검증 |
|---|---|---|---|
| A | RAM 표 구간에도 prior 히스테리시스: 직전 blocked 이고 물리 % 가 [0,0] 구간 하한 − gap 이상이면 blocked 유지 (gap = 정책 기존 값 재사용) | memory_admission (RAM 표 분기) | 위 재현 4행 → prior=blocked 에서 79.9·79.8 도 blocked · prior=None 은 지금 그대로(기존 계약) · 역검증 HEAD 판 fail |
| B | Stop 판정이 prior 를 쓰게: `_memory_state` → admission_now(상태 파일 · TTL) 경유 | request-ledger.py `_memory_state` | 기존 계약 시험(test_r375_stop_reentry_20261215 등) 전후 · 같은 Stop 두 호출이 같은 판정 |
| C | 게이트 메모리 대기: 대기해도 안 내려가는 기록이 있으면 기한을 다 쓰지 않고 «대기 무효» 로 기록 (진행 여부 정책 STD-MEMORY-001 은 그대로 · 바꾸는 판정은 사용자 결정) | `_wait_memory_for_heavy` | 기록만 추가 · 판정 변경 없음 |

B 부작용 (설계 검증 보완 · 커밋 903b9df0 시각 12-24 07:16): ① Stop 판정이 기존 admission_now 호출부 5곳(코드 grep 6 − 정의 1)과 같은 상태 파일 memory-admission.json 을 읽고 씀 = 설계상 «프로세스 간 히스테리시스» 공유 그대로(Stop 의 blocked 가 다른 호출부의 완화도 최소 유지 시간만큼 늦춤) ② 판정마다 OS 잠금 최대 0.5초 대기(못 잡으면 기록 없이 판정) · ③ pytest 중엔 상태 파일 없음 → 실제 모듈을 쓰는 시험 판정은 불변 (기준선 603 · 수정 후 묶음2 661 passed) · 단 정정(설계 검증 · 묶음1 결과 3 failed 604 passed): test_r375_a79d test_4de3_2_memory_tri_state 는 가짜 repair_sandbox(memory_admission 만)를 넣는 기존 계약 → admission_now 없음 → unknown 으로 깨짐 = «판정 불변» 은 틀렸음 · 보완: admission_now 가 없는 모듈이면 memory_admission 사용(기존 계약 유지 · 시험 기대값 불변) · 묶음3 끝난 뒤 수정·재실행.

C 의 «기한 단축·바로 진행» 은 STD-MEMORY-001(사용자 확정 «80%부터 무거운 작업 대기») 을 바꾸므로 제안만. A·B 는 코드 → 역검증·기존 계약 시험 뒤 게이트 대기(미커밋).

## 4. 미확인

- 04:54 게이트 강제 종료(bcmp59pg1)는 이력 행이 없음(끝까지 못 가 기록 전 종료) → 위 집계에 없음 [미측정].
- pause 상세 물리 % 는 blocked 판정과 다른 측정(같은 함수 안 재측정)이라 판정 순간 값이 아님 [추정: 경계 양쪽 측정].

## 4. 보완 A·B 구현 (12-24 07:34 · 미커밋 · 게이트 대기)

- B 보완: `request-ledger.py _memory_state` = `getattr(_sb, "admission_now", None) or _sb.memory_admission` → 가짜 모듈 계약(test_r375_a79d test_4de3_2) 유지 · a79d + q05 = 45 passed.
- A: `lib/repair_sandbox.py` 에 `ram_zero_edge(kind, pol)` (정책 RAM 표에서 0 구간 시작 % · 코드에 숫자 없음) + `memory_admission` RAM 분기에서 prior=blocked 이고 물리 % ≥ 경계 − gap 이면 blocked 유지 (사유 «RAM 표 회복 대기»).
- 역검증 (시험 도우미 `_cm` · 경계 80.0 · gap 5.0 · 물리 77.5): HEAD 판 prior=blocked → normal · 수정 판 prior=blocked → blocked · 수정 판 prior 없음 → normal (종전 그대로) · 수정 판 74.5 prior=blocked → normal (영구 차단 아님).
- 새 시험 기대값 1건 조정: `test_stop_memory_state_releases_after_hold` 의 해제 값 79.9 → «경계 − gap − 0.5» (A 가 79.9 를 차단 유지하는 것이 의도 · 79.9 는 유지 시간 지나도 blocked 인지 추가 확인) — 새 시험끼리의 기대값 정렬이며 기존 계약 시험 기대값은 바꾸지 않음.
- 회귀: 두 파일을 쓰는 기존 시험 124파일 병렬(-n 3) 실행 중 — 결과는 다음 갱신에 기입.

## 5. 보완 A 되돌림 (12-24 08:20 · 회귀 결과)

- 121파일 회귀(스크립트형 3개 제외): 3 failed · 2638 passed — 실패 3 = `test_eef8804a_mem_713_80_replay_20261219.py::test_recovery_from_physical_block_follows_ram_table_not_commit_hysteresis` · `test_eef8804a_memory_boundary_20261220.py` 2건 [확인].
- 원인 증명: 같은 두 파일을 보완 A 판 = 3 failed 15 passed · HEAD 판 = 18 passed [확인]. 기존 계약 :47-48 이 «물리 표로 막힌 뒤 79.9% → blocked 아님(회복 경로가 두 축을 섞지 않음)» 을 명시 → 보완 A(경계 − gap 까지 유지)는 같은 경우를 정반대로 판정 = 추가 분기로 공존 불가.
- 처리: 기존 계약 우선(execution-contract «기존 계약 덮어쓰기 금지») → `ram_zero_edge`·RAM 0 구간 prior 유지 분기 제거 · 새 시험의 A 기대(79.9 → blocked) 를 기존 계약대로(유지 시간 지나면 79.9 → normal) 되돌리고 A 전용 시험 1개 삭제.
- 남은 보완 = B(Stop 판정 `admission_now` 경유 · 최소 유지 시간 60초) — 기존 계약 + Q05 시험 62 passed [확인] · 역검증(HEAD request-ledger = 80.1→79.9 바로 normal) 유지.
- 3절 «A·B 로 깜빡임 해소» 중 A 몫은 철회. 깜빡임은 B 의 최소 유지 시간으로만 줄어든다 [추정 · 실기록 재측정 전].

