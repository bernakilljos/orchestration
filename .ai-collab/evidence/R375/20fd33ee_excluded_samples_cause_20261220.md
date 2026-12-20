# 20fd33ee 제외 13표본 원인 (375ef37f 잔여 «13 제외 표본 원인 및 카운터 의미»)

원자료: `20fd33ee_gate47_resource_trace_20261220.jsonl` (120행) · 수집 스크립트 `20fd33ee_gate_resource_trace_20261220.py.txt` 22~29행

## 사실 [확인]
- 카운터 키 수 분포: 23개 107행 · 22개 8행 · 20개 2행 · 19개 3행 (합 120)
- 빠진 키는 전부 `Processor(N)\% Processor Time` 또는 `Processor(_Total)` (예: 14:52:31 → Processor(5)·(7)·(_Total) · 14:59:15 → (3)·(5)·(7)·(_Total))
- 13행에서 디스크 값이 불가능한 값: `Avg. Disk sec/Transfer` p95 82.1·최대 100(초) · `Current Disk Queue Length` 최대 100 — 107행에서는 각각 최대 0.003초·2
- 파싱은 `zip(header[1:], values[1:])` (스크립트 25행) → 머리줄에서 열이 빠지면 그 뒤 값이 한 칸씩 앞 이름에 붙음 = 디스크 키에 CPU % 값(0~100)이 들어감

## 판단
- 처음 보고의 «코어 인스턴스 수 변동» 추정은 근거 없음 → 정정: **typeperf 머리줄에서 일부 Processor 카운터가 빠졌고, 값 줄과 개수가 어긋나 뒤쪽 열이 밀림** [확인: 값 이상치로 관측] · 왜 그 표본에서 카운터가 빠졌는지(PDH 수집 실패 종류)는 [미확인] — stderr 를 기록하지 않았음
- 제외는 타당 (밀린 행의 Processor·Disk 값은 의미 없음)
- Memory 카운터 3개(Pages Input/sec·Page Faults/sec·Committed Bytes)는 CSV 열 순서상 Processor 앞 → 밀림 없음 → 120행 전부 사용 가능

## Memory 카운터 120행 재집계 [확인]
| 지표 | 120행 중앙 | p95 | 최대 | (107행 중앙) |
|---|---|---|---|---|
| Pages Input/sec (hard fault 페이지 읽기) | 26.4 | 550.5 | 2,701.7 | 28.6 |
| Page Faults/sec (soft+hard) | 127,723 | 264,629 | 332,108 | 128,934 |
| Committed Bytes | 19.91 GB | 21.41 GB | 21.88 GB | 19.94 GB |

결론 변화 없음 (hard fault 최대 14:50:16 · 메모리 압박 구간 = 14:50 전후·15:15~15:16 commit 79% 근처).

## 수집 보완 (다음 계측)
- 머리줄과 값 줄 열 수가 다르면 행 전체를 `invalid` 로 기록하고 stderr 원문 보존 (zip 대신 길이 대조) — 다음 단독 실측 때 적용
