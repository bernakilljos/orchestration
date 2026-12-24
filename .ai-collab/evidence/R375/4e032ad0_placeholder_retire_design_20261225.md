# R375@4e032ad0 빈 자리표시 훅 잔존 — 원인 확인·수정 설계 (2026-12-25)

## 원인 [확인: 코드]
- `merge-to-target.py` `_retire` (649~672줄) 는 hook 의 `command` 에서 스크립트 파일명(`*.sh|*.py`) 또는 확장자 없는 표식의 **부분 문자열**로만 제거 대상을 고른다.
- 대상에 남은 4개는 `command == "true"` + `_disabled_command` 에 원래 스크립트가 적힌 자리표시 (IFRS·ICMAI 동일 · 12-23 [확인]).
- `retired-hooks.json` 에 이 4개 spec 없음 → «대체로 제거 0». 표식 "true" 를 넣으면 부분 문자열 대조라 `… || true` 정상 훅까지 지움 (반례).

## 착수 전 5줄
1. 완료 조건: 목록에 적은 자리표시 4개(SessionStart install-sec-tools.sh · PostToolUse post-edit-test-gen.sh·post-sec-doc.sh·post-test-sec-scan.sh)만 전파 때 제거 · 재병합 무변경 · 기존 merge 계약 8파일 전후 동일.
2. 실패 경로: 정상(목록 일치 제거) / 예외(retired-hooks.json 파싱 실패 → 기존대로 {} · 제거 0) / 강제 종료(설정 쓰기는 기존 merge-to-target 의 임시 파일·복구 계획 그대로 · 이번 변경은 메모리 안 dict 계산만) / 반쯤 쓴 결과(해당 없음 · 새 상태 파일 없음) / 동시 실행(기존 잠금 그대로).
3. 반례 시험: `test_merge_retire_disabled_placeholder_20261225.py` — `|| true` 정상 훅 보존 · 목록 밖 자리표시 보존 · `_disabled_command` 없는 `true` 보존 · 재병합 제거 0 · 실제 json 에 4개 등록.
4. 영향받는 곳: 다음 전파(IFRS·ICMAI 등) 때 settings.json 4줄 제거 · `retired-hooks.json` 은 HEAD 스냅샷에서 읽으므로 커밋 뒤부터 효과 · 다른 PC 동일(저장소 파일).
5. 이번에 안 하는 것: 실제 전파 실행 · `_retire` 의 기존 부분 문자열 대조 수정(별건 후보로 기록만).
