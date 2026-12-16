# R824 T8 · 3단계 측정 (재사용은 계속 OFF)

기준 시각: 2026-12-17 KST. 읽기 전용 입력은 `.claude/state/regression-gate.*.json`이며, 원장·요청·운영 DB를 읽거나 변경하지 않았다.
압축된 planned/executed nodeid 원문은 base64+zlib로 풀고, 집합·중복·결과 수를 직접 재계산했다. JSON 속성은 Python의 정확한 대소문자 구분 파서로 읽었다.

## 게이트별 증거

| 게이트 파일 | 상태 | symbol-first (초) | 실제 symbol 단계 실패 | P/E 집합 | P/E/결과 요약 | reuse-shadow | 실제 재사용 |
|---|---|---:|---|---|---|---|---:|
| `regression-gate.6e4695aa0a1a.json` | regression | UNKNOWN | UNKNOWN: symbol_first 미기록 | INCOMPLETE/UNKNOWN, P=272/272, E=272/272, 누락=0, 추가=0, 중복=0 | failed 2, passed 256, skipped 14 | off/UNKNOWN | 0 |
| `regression-gate.54a99a2de01c.json` | regression | UNKNOWN | UNKNOWN: symbol_first 미기록 | INCOMPLETE/UNKNOWN, P=272/272, E=272/272, 누락=0, 추가=0, 중복=0 | failed 2, passed 256, skipped 14 | off/UNKNOWN | 0 |
| `regression-gate.3816621c6918.json` | preexisting | UNKNOWN | UNKNOWN: symbol_first 미기록 | INCOMPLETE/UNKNOWN, P=3062/3062, E=3062/3062, 누락=0, 추가=0, 중복=0 | failed 4, passed 2897, skipped 161 | off/UNKNOWN | 0 |
| `regression-gate.88e50d4d1c62.json` | preexisting | 144.2 | 미발생: symbol_first 통과 | INCOMPLETE/UNKNOWN, P=3063/3063, E=3063/3063, 누락=0, 추가=0, 중복=0 | failed 4, passed 2898, skipped 161 | off/UNKNOWN | 0 |
| `regression-gate.b7b579167730.json` | skip | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.3131fae62d83.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.ed85555a052e.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.95f91b9fbd00.json` | preexisting | UNKNOWN | UNKNOWN: symbol_first 미기록 | COMPLETE, P=3066/3066, E=3066/3066, 누락=0, 추가=0, 중복=0 | failed 4, passed 2901, skipped 161 | off/UNKNOWN | 0 |
| `regression-gate.33f1ef217075.json` | preexisting | 46.4 | 미발생: symbol_first 통과 | INCOMPLETE/UNKNOWN, P=3067/3067, E=3067/3067, 누락=0, 추가=0, 중복=0 | failed 4, passed 2902, skipped 161 | off/UNKNOWN | 0 |
| `regression-gate.dd50b864f482.json` | preexisting | UNKNOWN | UNKNOWN: symbol_first 미기록 | COMPLETE, P=3070/3070, E=3070/3070, 누락=0, 추가=0, 중복=0 | failed 4, passed 2904, skipped 162 | off/UNKNOWN | 0 |
| `regression-gate.da56bf06c7ec.json` | blocked | 89.8 | 발견 | COMPLETE, P=141/141, E=141/141, 누락=0, 추가=0, 중복=0 | failed 2, passed 138, skipped 1 | off/UNKNOWN | 0 |
| `regression-gate.10a4ed5f6aa8.json` | preexisting | 140.5 | 미발생: symbol_first 통과 | COMPLETE, P=3071/3071, E=3071/3071, 누락=0, 추가=0, 중복=0 | failed 7, passed 3048, skipped 16 | off/UNKNOWN | 0 |
| `regression-gate.51b60967d6ab.json` | syntax_error | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.c7ce0c1c198e.json` | preexisting | UNKNOWN | UNKNOWN: symbol_first 미기록 | COMPLETE, P=3072/3072, E=3072/3072, 누락=0, 추가=0, 중복=0 | failed 7, passed 3049, skipped 16 | off/UNKNOWN | 0 |
| `regression-gate.23a777b1e146.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | COMPLETE, P=3072/3072, E=3072/3072, 누락=0, 추가=0, 중복=0 | passed 3056, skipped 16 | off/UNKNOWN | 0 |
| `regression-gate.b94800859e7e.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.03cdd9479763.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |
| `regression-gate.5376b4db021d.json` | pass | UNKNOWN | UNKNOWN: symbol_first 미기록 | UNKNOWN | P 미측정(영향+나머지 두 단계 계획 수가 모두 있어야 함) · R=∅ (재사용 OFF) · 미완료 실행은 E 미측정 | off/UNKNOWN | 0 |

## 판정

- 전수 입력 18개 중 JSON 파싱 성공 18개; 완전한 P/E nodeid 집합으로 자체 재검증된 게이트 6개.
- 세 개의 계측 필드가 모두 채워진 최근 소규모 게이트는 없다. 해당 게이트는 `symbol_first`와 압축 `node_sets`가 없어 UNKNOWN이다.
- 재사용 설정은 모든 기록에서 OFF 또는 미기록이다. 관측된 실제 재사용 node 수는 0이며, shadow의 재사용 가능 수/반례 수는 대부분 기록이 없어 UNKNOWN이다.
- symbol-first가 변경 함수 시험 실패를 실제로 먼저 잡은 기록은 1건이다 (`regression-gate.da56bf06c7ec.json`, 89.8초). 이 실행은 전체/영향 단계를 생략했다. 실패 조기 발견 시각은 게이트 시작부터 기록된 단계 시간이며, 비교군이 없어 절감 시간은 UNKNOWN이다.
- symbol-first는 통과했지만 뒤 단계에서 실패한 이력은 3건이다 (`regression-gate.88e50d4d1c62.json` 144.2초; `regression-gate.33f1ef217075.json` 46.4초; `regression-gate.10a4ed5f6aa8.json` 140.5초). 이 경우 조기 실패 발견은 없었고, symbol-first의 시간을 실패 탐지 시간으로 읽지 않았다.
- reuse mode를 켜지 않았다. incomplete staging, skip-only 및 planned/executed 불일치 레코드는 완전한 증거로 승격하지 않았다.

상세 수치는 같은 경로의 `R824_three_stage_measure_20261217.json`에 있다.
