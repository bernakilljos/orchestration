# R375#6 Linux 참고 pytest 단계 숨은 실패 분류 (2026-12-25 13:2x · 작업본 · B7 묶음)

[확인] 공개 GitHub Actions API(인증 없음 · 읽기 전용) · 최신 Test Matrix 실행(6f965231 · 2026-12-24T21:41Z) · Linux 작업 4개(3.11~3.14)의 check-run annotations 중 `FAILED` 줄.
- 참고 단계(`Run pytest (참고 · ubuntu · 단일 실행 + coverage)`)는 결론 success 로 표시되지만 annotations 에 실패가 남는다 = «숨은 실패».
- 12-18 당시 20건 → 현재 **2건** (4개 버전 공통).

| 시험 | 분류 | 원인 | 조치 |
|---|---|---|---|
| test_q05_memory_pause_flap_20261224.py::test_stop_memory_state_reverse_head_flaps | 실제 결함(시험) | 역검증이 «보완 전 판» 을 `HEAD:` 에서 읽어 3ac3e174 이후 영구 실패 (Windows 필수 단계에서도 실패 · R375_4 문서) | 보완 커밋 부모 `3ac3e174^` 로 고정 · 얕은 복제면 skip |
| test_51067034_resv_fairness_20261220.py::test_dead_lock_waiter_proceeds_after_other_reservation_holder_dies (assert None == 0) | **실제 결함(생산 코드 · Linux 전용)** | 예약 생존 판정이 pid + 생성 시각만 봄 → 죽었지만 거둬지지 않은 프로세스(좀비)는 생성 시각 조회가 그대로 돼 «살아 있는 예약» 으로 남음 → 대기자가 상한까지 기다린 뒤 None. Windows 는 좀비가 없어 통과 · 다른 게이트가 강제 종료돼 부모가 거두기 전이면 운영에서도 생김 | `independent_verifier._resv_same_live`(생성 시각 일치 + 좀비 아님)로 판정 3곳(_gate_other_reserved·_live_reservations·_resv_prune_dead) 통일 |

- Windows 전용 표시·wcwidth 의존성 범주: 현재 0건 (12-18 분류 대상은 그 사이 정리됨).
- 시험: 새 `test_resv_zombie_is_dead_20261225.py`(psutil 상태 주입 · Windows 에서도 실행 · POSIX 실제 좀비 1건은 Linux 전용) 고치기 전 2 failed → 후 3 passed 1 skipped · 기존 51067034 43 passed (역검증 대상 문구만 새 공용 함수로 갱신 · 의미 계약 그대로) · 예약 판정 사용 계약 5파일 실행 중 · 나머지 4파일은 B7 게이트.

## 참고 단계 필수화 판단
- 숨은 실패 2건 모두 원인을 고쳤으므로 B7 push 뒤 Linux 참고 단계 annotations 의 `FAILED` 0 을 2회 연속 확인하면 필수화(continue-on-error 제거) 조건 충족.
- 필수화 자체는 CI 설정 변경(워크플로) — 0 확인 뒤 별도 단위로 제안 (이번 묶음 범위 밖).
