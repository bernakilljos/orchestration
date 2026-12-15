# R375 6f0ad2d3 «capability상태_권한분리_구현시험매핑» — 원문 요구 ↔ 구현 ↔ 시험 (2026-12-15)

정본 구현: `.claude/scripts/lib/vcs_capability.py` (359줄 · 소비자 ai-collab-report·independent_verifier·request-ledger·save_solution·session-snapshot-save·sync-plugins) · 시험 `test_r375_88_vcs_capability.py` 재실행: ============================= 21 passed in 23.53s =============================

| 원문 요구 | 구현 근거 [확인: 파일:줄] | 시험 | 판정 |
|---|---|---|---|
| 상태 available/unavailable/unknown 구분 | detect: kind none(확인된 무형상관리)·unknown(권한 거부·경로 없음) 분리 :47~90 · tool_ok=False = 조회 UNKNOWN :13·:74~79 | test_none_and_unknown_are_distinct · test_tool_missing_is_not_none · test_changes_tool_missing_is_unknown_not_empty | 충족 |
| 필요 시 degraded | 시간 초과 = «느림» 3배 재시도 :31~44 · 그러나 degraded 상태값 자체는 없음 (성공/None 둘뿐) | test_slow_tool_is_retried_not_reported_missing | **미충족** — degraded 상태 표기 없음 |
| 근거·범위·관측 시점 포함 | reasons(근거)·roots(범위) 있음 · 관측 시각 필드 없음 | test_none_and_unknown_are_distinct | **부분** — 관측 시점 없음 |
| 설치된 도구 vs 프로젝트 실제 사용 분리 | 표식(.git/.svn = 실제 사용)과 shutil.which·--version(설치·실행) 별도 :63~79 | test_tool_missing_is_not_none | 충족 |
| 로컬 읽기 vs 원격 쓰기 분리 | 모듈은 로컬 읽기 전용(쓰기·네트워크 없음) :14 · 원격 쓰기 가능 여부(push 권한·원격 도달) capability 없음 | (없음) | **미충족** — 원격 쓰기 capability 미표현 |
| 사용 가능 vs 사용자 허용 분리 | 사용자 허용(승인 게이트)은 approval-gate 에 있으나 capability 결과에 «허용» 축 없음 | (없음) | **미충족** |
| 복수 provider 집합 유지 | kind = "git+svn" · roots·tools dict :80~82 | test_both_nested_and_same_depth · test_changes_svn_offline_both_and_kit_copies | 충족 |
| 작업 단위·파일 범위별 선택 | owner(det, file) 가장 가까운 루트 · 같은 깊이 = ambiguous :93~111 | test_both_nested_and_same_depth | 충족 |
| 단일 if git else svn·전역 우선순위 금지 | MARKERS 표 기반 · 전역 우선순위 없음 :27 | test_both_nested_and_same_depth | 충족 |
| 설치 여부만으로 판정 금지 | 표식 + 실행(--version) 둘 다 :74~79 | test_tool_missing_is_not_none | 충족 |
| 프로젝트명/PC명 예외 금지 | 표식 표·PATH 만 :15 · 이름 비교 0 | (grep) | 충족 |
| 오류를 NONE 으로 변환 금지 | 권한 거부 = unknown · 조회 실패 None ≠ 빈 목록 :133·:295 | test_changes_tool_missing_is_unknown_not_empty · test_judge_does_not_verify_when_change_list_unknown | 충족 |
| 사용자 명시 설정 ↔ 실제 capability 대조·불일치 이유 | 사용자 설정 입력 경로 없음 | (없음) | **미충족** |
| 기존 공통 구조 우선·provider 분기 추가 없이 등록 | MARKERS 한 줄 추가 = 새 종류 :27 · 단 wc_identity·changes 는 kind 별 분기 | test_svn_only_identity_and_modified | **부분** |

## 판정 (정직 표기)
- 충족 8 · 부분 2 · 미충족 4 (표 14행) → 이 기준은 매핑만으로 verified 아님 [확인]. (12-15 cbd4e280 지적: 종전 «충족 9» 는 합 15 로 표와 불일치 → 표 기준 8 로 정정)
- 잔여 개발(최소): detect 결과에 state(available·unavailable·unknown·degraded)·observed_at · 원격 쓰기 축(조회만 · 쓰기 시도 X → 미관측 = unknown) · 사용자 허용 축(기존 approval/설정 읽기) · 사용자 설정 불일치 이유.

## 보완 (같은 날 · 커밋 c9f8ce17 · push 됨 · 게이트 25deba33 포함)
- `vcs_capability.detect` 결과에 `observed_at` · 종류별 `caps[kind]` = {state: available·degraded·unavailable, reason, observed_at, local_read, remote_write: {unknown · 미관측 사유}, user_allowed: {allowed·denied · 근거}} · `setting_mismatch` = 사용자 설정 ORCH_VCS_EXPECT(있어야 할 종류)·ORCH_VCS_DENY(거부) 와 실제 불일치 이유 목록.
- degraded = 시간 초과 뒤 재시도 성공(느림 ≠ 없음) · remote_write 는 원격 조회·쓰기를 하지 않으므로 항상 unknown(추측으로 available 표기 X) · 허용 축은 사용 가능 상태와 독립(거부해도 state 는 실제값 유지).
- 시험 `test_r375_88_vcs_capability.py::test_6f0a_capability_state_axes_and_setting_mismatch` — HEAD 코드 FAIL · 수정 후 모듈 22 passed.
- 남는 부분(정직): wc_identity·changes 의 종류별 분기(«provider 분기 추가 없이 등록» 부분 충족) · remote_write 실제 관측(원격 권한 조회)은 범위 밖 = unknown 유지.
