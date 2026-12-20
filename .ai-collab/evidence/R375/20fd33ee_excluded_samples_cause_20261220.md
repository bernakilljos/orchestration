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

## b50763c0 후속 (12-20 16:15)
- 공식 대조: https://learn.microsoft.com/en-us/windows-server/administration/windows-commands/typeperf — `-qx [object]` = 인스턴스 포함 카운터 목록 · 출력 CSV 첫 줄 = 카운터 경로 머리줄 [확인: 이 PC `typeperf -qx Processor` 가 `\Processor(0)\% Processor Time` 형식 반환]
- 원인 후보 [추정]: 종전 요청이 `\Processor(*)\...` 와일드카드라 표본마다 펼쳐진 인스턴스 집합이 달라질 수 있었음 · PDH 최초 실패 원인 = [미확인] 유지
- 수집기 수정(`20fd33ee_gate_resource_trace_20261220.py.txt`): ① 시작 때 `-qx` 로 인스턴스를 한 번 펼쳐 명시 경로 23개로 요청 ② `parse_sample` — 요청 이름 집합 ↔ 반환 머리줄을 **이름**으로 대조(순서 무관) · 누락 = 값 None + `problems.missing`(UNKNOWN · 0 으로 채우지 않음) · 중복·요청 외 이름·열 수 불일치 = 행 전체 invalid · stderr 보존
- 반례 자가 시험(`--selftest`) 6경우 통과 [확인]: 정상 · 순서 변경(값 이름대로 배정) · 머리줄 누락+값 그대로(=13표본 형태 → invalid · 종전 zip 은 값이 밀림) · 누락(값도 빠짐 → 해당 카운터만 None) · 중복 → invalid · 요청 외 이름 → invalid
- 실제 실행 2표본 [확인]: 23개 카운터 전부 이름 일치·None 0·problems 없음
- 용어 정정: `Memory\Pages Input/sec` = hard fault 해소를 위해 디스크에서 읽은 **페이지 수**/초 (한 번의 읽기가 여러 페이지 · 사건 수 아님) → 앞 보고의 «hard fault 28.6» 표현은 «페이지 읽기 28.6 페이지/초» 로 정정 · 사건 수는 `Memory\Page Reads/sec` 가 가까움 (다음 계측에 추가 후보)
