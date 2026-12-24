# R375@eef8804a22b54591 · b522fc181f818b59 — reserve_memory 자기 잠금 잔여 연결 (2026-12-25 06:2x · 증거 · 코드 변경 없음)

## 원문
- R375.md:5493 eef8804a remaining «실제 장기 자원 압박·다중 PC 및 reserve_memory 자기 잠금 별도. threshold 변경 금지.»
- R375.md:5513 b522fc18 remaining «P0 정상 실행 경로 정지: lock 계층을 명시해 비재진입 호출 구조 또는 검증된 대안 적용, pytest 밖 별도 프로세스 timeout 역검증 …»

## 이미 있는 수정·시험 [확인 · 같은 자료 재제출 아님 · SHA 연결만]
- `lib/repair_sandbox.py:819` `_ADM_THREAD_LOCK = threading.RLock()` (재진입) · `_MemBook.__enter__` 1172 획득 · `reserve_memory` 1310 장부 안에서 `admission_now` 1333 호출.
- 시험 `.claude/scripts/tests/test_reserve_memory_reentrant_20261223.py::test_reserve_memory_does_not_self_deadlock` (22-28줄 · 별도 프로세스 `subprocess.run(..., timeout=40)`) · 커밋 `3ac3e174` (HEAD 에 포함).

## 이번 독립 재현 (pytest 밖 · 별도 프로세스 · 임시 장부 · 06:2x)
- 스크립트 scratchpad `selflock_probe.py <lib> <rlock|lock>` — `lock` 은 그 한 줄만 `threading.Lock()` 으로 바꿔 옛 판을 흉내 냄 · `ORCH_MEM_RESERVATIONS` = 임시 폴더 장부 · 운영 장부 무접촉.

| 판 | 결과 | 종료 코드 | 걸린 시간 |
|---|---|---|---|
| 현재 (RLock) | 반환 max_parallel=1 · book=active · 해제까지 끝 | 0 | 1초 |
| 옛 판 흉내 (Lock) | 출력 없음 · 멈춤 | 124 (timeout 20초) | 20초 |

## 남은 것 (이번에 못 함 · 사유)
- 실제 장기 자원 압박: 몇 시간 단위 실측 필요 · 오늘 08:00 세션 교체 전 불가.
- 다중 PC: 다른 PC 필요 = 사용자 몫.
- threshold 변경 없음 (이번 변경 0).
