# R375@f6b683ab 2단계(정적) — 하한 파일 독립성 1차 검사 (2026-12-24 22:05)

읽기 전용 · 시험 실행 0 (게이트 6차 실행 중이라 pytest 금지) · 생성기 `f6b683ab_floor_independence_20261224.py` · 원자료 같은 이름 `.json`

## 대상

| 파일 | 줄 | 하한 지배 횟수(1단계) |
|---|---|---|
| test_phase20_v10_safety.py | 2691 | 29 |
| test_r325_ai_collab.py | 2116 | 10 |
| test_gate_r375_b2.py | 541 | 8 |
| test_52603ca4_* (3개) | 95·378·51 | 4 |

## 판정 기준 (AST)

쓰기 대상의 맨 앞 이름이 **모듈 수준 상수**(ROOT·SCRIPTS 등 실제 저장소 경로)일 때만 «실제 저장소 쓰기» 로 센다.
1차 기준(호출 글자에 tmp 가 없으면 적중)은 지역 변수 `r`·`root`·`p` 가 모두 tmp_path 에서 온 것을 못 가려 109건 오탐 → 폐기.

## 결과

| 꼴 | 건수 | 판정 |
|---|---|---|
| 실제 저장소 경로 쓰기 (write_text·open w/a·shutil 대상) | 0 | [확인] |
| `.claude/state` 문자열 | 13 (phase20) | 전부 `tmp_path / ".claude/state"` 아래 [확인 · 622·1202·1270·1293줄 본문] |
| `global` | 1 (phase20:1451 `_DISPATCH_STATE`) | 프로세스마다 mkdtemp 1개 — 파일 간 공유 없음 [확인] |
| 환경 변수 직접 수정 | 1 (b2:115 `os.environ.pop`) | 자식 저장소 시험용 변수 정리 — 부작용 없음 [확인] |
| sys.path 변경 | 18 | 넣는 폴더 5종(scripts/lib · scripts · hooks/prompt · hooks/tool · tests) 사이 같은 이름 모듈 = `post_write_pycheck`·`block_dangerous_bash`·`log_bash_command`·`markdown_formatter` 4개(.claude/hooks ↔ hooks/tool) · 대상 6파일은 .claude/hooks 를 넣지 않고 이 4개를 import 하지 않음 → import 캐시 충돌 없음 [확인 22:30 grep] |
| 실제 kit 을 CLAUDE_PROJECT_DIR 로 쓰는 호출 | 3 (phase20:1417 상태줄 · 1468·1482 `_dispatch`) | 아래 결함 |

## 결함 1건 (실측)

`test_phase20_v10_safety.py:1414-1417` 상태줄 시험이 `cwd=ROOT`·`CLAUDE_PROJECT_DIR=ROOT` 로 `statusline_context.py` 를 실행 →
`statusline_context.py:3702-3711` 이 **실제 kit** `.claude/state/band-lines-p20-sl.json` 과 **공유 파일 `band-lines.json`** 을 씀.
- 실측: `band-lines-p20-sl.json` 수정 시각 12-24 21:08 (게이트 6차 실행 중) [확인]
- 영향: 실행 순간 살아 있는 세션의 띠 자료(공유 파일)를 시험 값으로 덮음 → 다음 상태줄 갱신까지 옛 mod 띠가 시험 세션 자료를 그림 · 22:04 현재 공유 파일 sid = 이 세션(복구됨) [확인]
- 같은 종류 찌꺼기: `band-lines-smoke.json`(12-24 13:38) · `band-lines-measure.json`(12-21) · `contract-tests/t.json`(12-21 08:56 · 104KB · `_dispatch` 세션 id `t`) — 생성 주체 확인 필요 [미확인]
- 독립성 관점: 병렬 일꾼 둘이 같은 공유 파일을 os.replace 로 쓰므로 실패는 안 나지만(원자 교체) 파일 간 공유 자원이다.
- 보완안(게이트 뒤 · 역검증): 시험은 상태 폴더만 임시로(ORCHESTRATION_ROOT 같은 기존 격리 변수가 띠 경로에도 먹는지 먼저 확인 — 없으면 시험에서 cwd 를 임시 사본으로) · 옛 판 = 시험 뒤 실제 band-lines-p20-sl.json 수정 시각 바뀜 → 새 판 = 안 바뀜

## 다음 (실행 단계 · 게이트 뒤)

1. 4개 파일을 단독·짝·전체 순서로 돌려 결과 동일한지 (`-p no:randomly` 와 역순)
2. 하한 파일 분할 후보: phase20 2691줄 = 하한 29회 · 독립이면 파일 분할로 하한 축소
