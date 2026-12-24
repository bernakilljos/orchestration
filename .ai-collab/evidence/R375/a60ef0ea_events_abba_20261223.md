# R375 a60ef0ea20090044 — trace.events() 스트리밍 판 동일 조건 비교 (12-23)

리뷰 63d48c02 잔여: «M03_06 동일조건비교·CPU/RSS/토큰/완료율·streaming 실제 변경과 대조 · gate120 실행 중 결과 승인 금지».

- 비교 대상: HEAD 판 `lib/trace.py` (`read_text` 전체 → splitlines → 줄마다 json) 대 코드 커밋 `{CODE_SHA}` 판 (4MB 덩어리 · 추적번호 바이트가 든 줄만 json · `_lines_containing`·`_scan`).
- 방법 `a60ef0ea_events_abba_20261223.py`: 두 판을 `git show HEAD:` / `git show :` 로 꺼내 새 프로세스에서 각각 import → 같은 실제 파일 `logs/trace-events.jsonl` (36,089,054 바이트) · 같은 표본 trace_id 10개(4000줄마다 1개) · 순서 ABBA ×3 = 각 6회 · 프로세스별 wall·CPU(user+sys)·peak working set (psutil). 원시값 `a60ef0ea_events_abba_20261223.json`.
- 조건: 두 판 모두 gate120(직렬) 진행 중 같은 시간대 번갈아 실행 — 부하 동일 · 유휴 조건 아님.

| 판 | 반환 이벤트 합 (10 id) | wall/id p50 | CPU/id p50 | peak RSS p50 | wall 6회 |
|---|---|---|---|---|---|
| HEAD (전체 읽기) | 11,170 | 441.8ms | 421.9ms | 337.6MB | 473.7·400.5·499.7·452.3·348.8·431.4 |
| 스트리밍 | 11,170 (같음) | 70.2ms | 68.8ms | 39.5MB | 59.2·91.2·66.5·73.9·64.1·106.4 |

- 결과 동일성: 반환 이벤트 수 같음 · 12-23 앞선 30개 표본 비교 0 불일치(`a60ef0ea_ledger_write_stages_20261223.md`) · 경계 시험 `test_trace_events_stream_20261223.py` (덩어리 1·7·16·64B·4MB · CRLF · 마지막 줄 줄바꿈 없음 · 한 줄 두 번) · 기존 trace 계약 169 passed 전후 동일.
- 감소: wall −84% · CPU −84% · peak RSS −88%.
- 범위 한계: 이것은 `trace.events()` 단독 비용 — ledger_write 전체·질문 p95·토큰·완료율 개선은 이 표로 주장하지 않음 · 커밋 뒤 자연 실로그(ledger-auto-register after_save) 재집계는 다음 보고 [미측정].
