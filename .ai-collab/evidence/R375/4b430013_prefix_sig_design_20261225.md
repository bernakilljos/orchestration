# R375@4b430013e64b1ccb · d9a7f80d990029cc 공동 잔여 — 대상 정정과 남은 것 (2026-12-25 06:1x)

## 원문 (R375.md)
- 4587: «앞 4KB 동일한 중간 수정 후 append 또는 truncate/regrow는 여전히 이전 offset을 신뢰할 수 있는 코드 경로. writer append-only 계약 또는 해당 반례와 안전 재구축 증거 필요.»
- 5369 remaining: «전체 재파싱/증분 경계, 수정·truncate·rename 및 실제 성능 차이 기존 키로 검증.»

## 대상 정정 [확인]
- 06:1x 초안은 `lib/improvement_db.ingest_hook_resource`(앞 4KB 지문 · `improvement_db.py:485-488,528`)를 대상으로 잡았으나 **틀림** — 4b430013·d9a7f80d 기존 시험 `test_4b430013_incremental_read_20261220.py` 머리말(1-7줄)의 대상은 `statusline_context._scan_jsonl`·`_tail_n_lines`·`ai-collab-report._read_timeline`.
- `_scan_jsonl` 은 12-20 에 이미 보완: 이미 읽은 범위의 앞·1/4·1/2·3/4·끝 창 5곳 지문(`statusline_context.py:1269,1290-1293`) + 주기적 전체 재구축 — 창 밖 중간 수정은 «주기 안 알려진 한계 · 주기 뒤 재구축» 으로 시험 고정(`::test_scan_mid_edit_outside_windows_is_known_limit_within_period`, `::..._rebuilt_after_period`) · 같은 크기 교체·rename 뒤 더 큰 새 파일·truncate 뒤 재성장·캐시 손상 = 종전 xfail → 통과(241-297줄).
- 남은 것 = «실제 성능 차이» 측정 (아래).

## 실제 성능 차이 (06:1x 실측 · 게이트 실행 중 CPU 80%대 부하 아래 · 합성 파일 · 운영 캐시 격리)
- 스크립트: scratchpad `scan_perf_4b43.py` (각 크기 5회 중앙값 · 빈 캐시 처음부터 vs 100줄 덧붙인 뒤 증분 · 매 회 증분 결과 = 빈 캐시 처음부터 결과 대조)

| 파일 | 줄 | 처음부터 | 증분(100줄) | 배율 | 증분 = 처음부터 결과 |
|---|---|---|---|---|---|
| 1MB | 1,245 | 53.8ms | 7.0ms | 8배 | True (5/5) |
| 10MB | 12,453 | 390.5ms | 12.5ms | 31배 | True (5/5) |
| 50MB | 62,266 | 1,950.1ms | 45.2ms | 43배 | True (5/5) |

- 해석: 증분 비용은 창 5곳 지문 읽기(각 ≤4KB) + 새 줄만이라 파일 크기에 거의 비례하지 않음 · 처음부터는 크기에 선형 · 결과 동등성 15/15.
- 한계: 부하 아래 측정(절대값은 부풀려졌을 수 있음 · 배율은 같은 조건) · 합성 줄(실기록 줄 모양과 다름) · 주기적 전체 재구축 비용(=처음부터 칸)이 주기마다 1회 듦.

## 별도 후보 (같은 꼴 · 이번 범위 밖 · 고치지 않음)
- `lib/improvement_db.ingest_hook_resource`: 앞 4KB 지문만 → 4KB 뒤 중간 수정·잘림 후 재성장 시 옛 offset 신뢰. 쓰는 곳은 `tool-dispatch.py:304-306` append + 5MB 회전뿐(중간 수정 경로 없음 [확인 · grep]) · event_id 멱등. 파일 ≤5MB · 1.7MB 전체 sha256 17.7ms → 고치면 «이미 읽은 [0,off) 전체 지문» 이 싸고 확실.
- `session-history-db.py:217-231 ingest_file`: 크기·mtime 만 · 지문 없음 (같은 크기 이상 교체 시 옛 offset).
