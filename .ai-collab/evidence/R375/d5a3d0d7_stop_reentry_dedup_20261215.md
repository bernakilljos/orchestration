# d5a3d0d7 — Stop 재진입 시험 중복 제거 독립 검증 증거 (읽기 전용)

대상: `.claude/scripts/tests/test_r375_stop_reentry_20261215.py` · 전 = f296012c 판 · 후 = blob 468b9a622c0ba189d50ac23fb5c399c9d9279b9a (8abf9d1a)

| 검사 | 결과 |
|---|---|
| 줄 수 | 전 488 → 후 331 (157줄 삭제) [확인] |
| 삭제 블록 본문 | 전 판 170–326행 == 327–483행 (decorator·parametrize·fixture·상수·assertion 포함 문자 단위 일치) [확인] |
| 나머지 동일성 | 후 판 == 전 판에서 327–483행만 뺀 것 (그 밖 변경 0) [확인] |
| collect nodeid 집합 | 전 34 · 후 34 · `diff` 차이 0 (파라미터 id 포함 `<Function …>` 전체 정렬 대조) [확인] |
| 실행 | 전 판 34 passed · 후 판 34 passed (같은 저장소·같은 conftest) [확인] |
| 전체 회귀 | 게이트 cb49b78b pass 3001 (regression-gate.cb49b78bf792.json) [확인] |

설명: Python 은 같은 이름의 함수가 다시 정의되면 앞 정의를 덮어쓴다(모듈 이름공간 재바인딩) → 중복 13쌍은 원래부터 수집 1회 · 삭제가 시험 범위를 줄이지 않음.
설치 버전: Python 3.14.2 · pytest (게이트 환경 동일). 결론: 차이 없음 → 기존 유효 시험 증거로 독립 종결 요청.
