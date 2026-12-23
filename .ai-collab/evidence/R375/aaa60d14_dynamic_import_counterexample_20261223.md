# R375 aaa60d14 잔여 «동적 import·정상 반환 오선택·삭제/이동·shadow 동등성» 반례 실측 (2026-12-23 · 코드 변경 없음)

판정 원문 (9f12eb40): «동적 import·정상 반환 오선택·삭제/이동 반례 및 shadow 동등성 잔여; 새 전체 게이트 불필요.»

## 반례 실측 [확인] — 임시 저장소 · 커밋 분리(동반 수정 규칙 영향 제거) · `lib/core_util.py` 변경
| 시험 본문 | 색인(ORCH_IMPACT_INDEX=1) | 기존 판정(=0) |
|---|---|---|
| `from lib import core_util` | 선택 | 선택 |
| `spec_from_file_location("m", "lib/core_util.py")` | 선택 | 선택 |
| `import_module("core_" + "util")` | **빠짐** | **빠짐** |
| `import_module("core_%s" % "util")` | **빠짐** | **빠짐** |
| `(lib).glob("*.py")` 로 폴더 통째 | **빠짐** | **빠짐** |
| 무관 | 빠짐 | 빠짐 |
- full 사유 없음 (다른 시험이 이름으로 참조하므로 «참조 없는 변경 → 전체» 규칙도 안 걸림) = **정상 반환 오선택 반례 재현**.
- shadow 동등성: 두 경로 결과 동일 (둘 다 같은 것을 놓침 · 색인 고유 결함 아님).
- 첫 측정은 모든 파일을 한 커밋에 넣어 «과거 같은 파일과 함께 수정됨» 으로 전부 선택됨 → 측정 조건 오류였고 커밋 분리 뒤 위 결과.

## 왜 코드를 바꾸지 않았나 [확인]
- 저장소 차원 기존 계약 `test_aaa60d14_dynamic_import_literal_20261219.py::test_repo_has_no_opaque_dynamic_import` 가 «이름 리터럴 없는 import_module/__import__/spec_from_file_location» 을 추적 파일 전체에서 금지 (예외는 `_ALLOW` 사유 필수) — 위 이어붙이기·서식 반례는 저장소에 들어오는 순간 이 시험이 실패한다 (gate123 이 실제로 `test_review1052` 를 잡음 → 사유 추가).
- kit 시험 392개 AST 전수: 비상수 `import_module` 0 · 비상수 `__import__` 0 · `glob("*.py")` 2 (`test_963c66a1_ini_markers_20261220.py`·`test_impact_reverse_index_20261217.py` — 둘 다 파일을 읽기만 하고 import 안 함).
- 남은 빈틈 [추정]: `glob` 으로 모은 파일을 import 하는 새 시험은 현 검출기가 못 잡음 (지금 0건) — 생기면 검출기에 `glob`+`spec_from_file_location` 조합을 추가 (지금은 근거 없는 확장 X).

## 삭제/이동
- 기존 `test_impact_reverse_index_20261217.py::test_added_deleted_renamed_files_match_legacy` 가 추가·삭제(unstaged)·이름 변경(staged)에서 두 경로 동일 + 해당 시험 선택을 고정 [확인 · 수정 없음].
