# R375 78e49824 — cold cache 동시 렌더 실측 (2026-12-12)

측정 스크립트: `.ai-collab/evidence/R375/78e4_cold_cache_measure.py` (격리 임시 프로젝트 · 실제 `statusline_context._cached_cmd` 를 프로세스 6개가 동시 호출 · 명령 = 실행마다 카운터에 1줄 쓰고 1초 자는 python · mock 아님)
실행: `python -X utf8 .ai-collab/evidence/R375/78e4_cold_cache_measure.py <kit> 6 1.0`

| 시나리오 | 수정 전 (HEAD 0aab45c6 판) 실행 횟수 · 지연 ms(min/p50/max) | 수정 후 실행 횟수 · 지연 ms | 응답 |
|---|---|---|---|
| cold (캐시 없음 · 첫 렌더) | **6** · 1148/1165/1178 | **1** · 1282/1301/1303 | 수정 후 6 호출 모두 새 값 (빈칸 0) |
| stale (기한 지난 값) | 1 · 5/31/1148 | 1 · 4/22/1077 | 1 새 값 · 5 지난 값 |
| fresh (기한 안 값) | 0 · 1/1/1 | 0 · 1/1/1 | 6 지난 값 |

- 허용 범위 (수정 후): 같은 key·argv 에 대해 실행 1회 (잠금 주인) · 나머지는 주인 결과를 캐시에서 받을 때까지 최대 6초(명령 기한 5초 + 1초) 대기 · 주인이 값 없이 끝나면(실패·잠금 해제) 대기자 중 하나가 직접 실행 → 첫 렌더 가용성 유지. 추가 지연 = 대기 폴링 50ms 간격 + 캐시 재읽기 (실측 +~130ms).
- 잠금 = 정본 `lib/proc_lock.try_lock` (커널 잠금 · 주인 사망 시 OS 해제).
- 시험: `test_hook_resource_r375.py::test_78e4_cold_cache_waits_for_owner_then_falls_back` (주인 대기 → 주인 값 수신·실행 0 · 주인 실패 → 직접 실행 1) · 기존 `test_78e4_statusline_cache_single_flight_refresh`·`test_78e4_statusline_cache_keeps_other_session_values` 통과.
- 코드: `statusline_context.py` `_cached_cmd` (지난 값 없음 경로도 잠금 · 대기 후 폴백).
