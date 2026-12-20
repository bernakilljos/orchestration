# ae809da9 잔여 — session/autouse fixture 비용·범위 (2026-12-20 · 정적 조사 + 미세 측정)

정적 조사 [확인 · grep + conftest.py 본문 Read]:
- `scope="session"` fixture: 0개 (tests 전체) → 일꾼 간 공유 상태·scope 확대 오염 경로 없음
- 모든 시험에 걸리는 autouse: `.claude/scripts/tests/conftest.py:187 _fixed_commit_memory` 1개(함수 범위) — monkeypatch 로 commit_memory 고정 · 환경변수 delenv(시험 끝 자동 복원)
- 파일 단위 autouse: 함수 범위 9개 파일(test_r371_truth_gate 2 · test_gate_parallel_r375 2 · 나머지 1씩) — 그 파일 안에만 적용
- 수집 훅 `pytest_collection_modifyitems`: kit-merge-manifest 없으면(kit 본체) 즉시 반환 · git 확인 subprocess 는 전파 대상에서만 1회

미세 측정 [확인 · 단 gate45 병렬 실행 중이라 절댓값은 부하 포함 상한]:
- 일꾼당 첫 import: repair_sandbox 240ms · orch_names 0ms · independent_verifier 46ms (일꾼 3 = 약 0.9초 총합)
- autouse 본문 1회: 0.218ms (MonkeyPatch 생성·setattr·delenv·undo 2,000회 평균) → 시험 3,744건 합 0.82초
- 비교 기준: gate44 시험 단계 수백 초 → autouse·session 비용은 0.5% 미만 [추정 · 비율은 같은 부하 조건 아님]

판정: 원문의 «session/autouse 비용» 은 병목 아님 · scope 확대(session 승격)는 이득이 0.8초 이하이고 monkeypatch 복원 보장을 잃어 채택 안 함.
남은 것: 중첩 pytest 실행 비용(24c25790 와 공유 · 파일 39개 1,260초) — 별도 단독 측정.
