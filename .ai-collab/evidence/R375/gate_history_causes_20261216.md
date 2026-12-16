# 회귀 게이트 이력 전수 분석 — 멈춤·실패 원인과 보완 (2026-12-16)

사용자: «앞으로 게이트가 멈추거나 실패하지 않게 모든 이력을 확인해서 개선하고 증명해서 처리».
대상: `.claude/state/regression-gate.*.json` 191건 (2026-12-04 21:26 ~ 12-16 09:45) [확인].

## 1. 분류
| 상태·원인 | 건수 | 판단 |
|---|---|---|
| pass | 130 | — |
| incomplete_staging (guide.txt·CLAUDE.md AUTO-STATS·setup/BUILD.md 동반 누락) | 16 | 시험 전 몇 초 만에 거부 · 재실행 비용 → 게이트 시작 전 사전 점검(Codex T2) |
| regression (실제 회귀) | 16 | 정상 판정 · 다만 영향 단계 끝(약 18분)에야 드러남 → «바뀐 함수 시험 먼저» 단계 추가 |
| blocked · 전체 실행에서만 실패·표적 재시험 통과 | 17 | 최대 정체 원인 · 학습(직렬 격리)은 한 번 막아야 생김 · 창 30회차 만료 뒤 재발 확인 |
| blocked · 시간 초과 2400s | 3 | 12-15 7200s 상향 뒤 0건 |
| unverified (.bat·.vbs 문법 검사기 없음) | 5 | 남음 (검사기 후보 조사 = 후속) |
| syntax_error · preexisting · skip | 4 | 정상 판정 |

## 2. 오늘 회차 원인 [확인]
| 게이트 | 결과 | 원인 | 조치 |
|---|---|---|---|
| ea003032 (09:45) | regression 1 | `_gate_env_fp(cwd, run_only=)` 호출 추가 → 1인자 lambda 로 교체하던 기존 시험 test_54 파손 · 계약 시험 57파일은 이 수정 **전** 판에서 실행 · Stop 경고를 «게이트가 대신» 으로 넘김 | `_gate_run_fp` 분리(기존 시그니처 유지) |
| 36b451a4 (10:10) | regression 2 | ① `request-ledger._usage_state` 가 새 `stop_reached` 를 부름 → 그 함수 없는 시험 대역에서 unknown ② watchdog 래퍼 이름 `_child_flags` + `int()` 감싸기 → 창 플래그 검사기 «출처 불명» | ① 함수 있으면 사용·없으면 종전 기준 분기 ② 정본 이름 `_child_creationflags` · 반환값 그대로 |
| 공통 | — | 게이트 전 고친 소스 전체의 계약 시험을 돌리지 않음 | 게이트 전 계약 시험 합집합 실행을 순서로 고정 (이번 묶음부터) |

## 3. 재발 시험 (학습 만료 뒤 다시 차단) [확인]
- r354 `test_fault_github_unreachable_then_recover_exactly_once` 12-11 → 12-15 15:27 · review_queue `test_8b0c_…` 12-11 → 12-15 14:31 · r325 `test_poll_redelivers_after_interrupted_processing` 12-11 → 12-15 14:31 · render_motion 2건 12-14 → 12-15.
- 시뮬레이션: 학습 창을 «시험을 실제로 돌린 회차만»(요약에 `N passed|failed`) 세면 render_motion 2건은 학습 유지 · 나머지 3건은 창 밖 → 시험 자체 격리 수정 필요 (Codex T1).

## 4. 보완 증명
- «바뀐 함수 시험 먼저» (`independent_verifier.changed_symbols`·`symbol_first_tests`·`_targeted_then_full` 앞 단계): 실제 스테이징 → 바뀐 이름 20개 · 영향 시험 57 중 14파일 먼저 · 오늘 실패한 test_gate_r375_b2 포함 [확인] · 시험 3건 수정 전 3 실패 → 후 3 통과.
- 남은 것: 순서·부하 의존 시험 근본 수정 · 동반 파일 사전 점검 · .bat/.vbs 검사기 — Codex 작업서 `.claude/tasks/codex-r375-3day-20261216.md` T1·T2.
