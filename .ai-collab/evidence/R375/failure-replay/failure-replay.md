# 과거 실패 재현 (60차 P1) — 기존 fixture 시험 매핑

실행: `python -X utf8 -m pytest -q -p no:cacheprovider --junitxml=junit.xml <아래 7개 파일>` · 결과 342 passed · 2 skipped · 0 failed · 360.12초 (`junit.xml`)
격리: 모든 시험은 tmp git 저장소·임시 DB·격리 사본에서만 실행 (운영 원장·로그·승인 DB 미접촉).

| 과거 실패 유형 (실제 사례) | 재현 시험 (파일:함수) | 기대 행동 (사전 정의) | 결과 |
|---|---|---|---|
| 승인 오판 — 붙여 넣은 글·부정·다른 범주를 승인으로 기록 | test_approval_gate_p0.py: test_natural_instruction_not_approval_when_conditions_fail · test_natural_instruction_requires_exactly_one_recent_data_loss | 승인 기록 0 · 대기 유지 | 통과 |
| 허위 완료 — 입력이 바뀐 회귀 결과를 합격 증거로 재사용 | test_gate_r375_b2.py: test_54_* · inputs_changed 시험 | 재사용 0 · 커밋 훅 차단 | 통과 |
| 동시 세션 쓰기 덮어쓰기 (Writer=1 위반) | test_session_write_guard_r375.py: test_55_late_post_* · test_55_lock_failure_* | 원장 불변 · 늦은 post 가 새 소유자 기록 안 덮음 | 통과 |
| 중복 실행 — lease 만료 뒤 이전 실행자의 늦은 결과 기록 | test_supervisor_queue_r375.py: test_55_late_completion_after_takeover_records_no_result | 결과 상태 기록 0 | 통과 |
| 새 리뷰 누락 — 원장 열린 항목이 신규 검토 전체를 숨김 | test_review_queue_r375.py: test_item_level_ledger_mapping_keeps_unmapped_new_defects · test_prior_round_items_persist_after_new_round | 미매핑 신규 지시 큐에 남음 | 통과 |
| 사용자 파일 삭제 위험 — 이름만 맞는 캐시 삭제 | test_r258_own_cleanup.py: test_r375_ledger_c_* · test_r375_57_* | 증거 부족 = 보존 | 통과 |
| 실패 정책 (자가치유·재시도 한도) | test_failure_policy_r375.py 전체 | 한도 초과 = FAILED · 무한 재시도 0 | 통과 |

## 한계 (사실대로)
- 이 묶음은 **코드 경로 재현** 이다. AI 행동 자체(지시 누락·하드코딩·중복 Hook 을 모델이 다시 저지르는지)를 holdout 사례로 독립 판정한 것은 아니다 → 60차 «학습 전후 holdout · 독립 rubric» 은 UNKNOWN (유료 호출 또는 외부 판정자 필요 · 승인 범위 밖).
- 첫 통과율·오판률·재작업률은 M02 와 같은 차단 사유로 UNKNOWN.
