# R354@0e13de6ab64feee0 — 실제 세션 시작(SessionStart) 훅 실행 증거

- 수집 2026-12-18 · Claude Code 가 남긴 대화 기록(jsonl)의 훅 결과 행만 읽음 · 설정·데이터·대상 프로젝트 변경 없음 · 새 세션을 열지 않음
- 출력 본문은 옮기지 않고 «있음/없음»·종료 코드·시간·파일 해시만 기록. 재현: `python R354_0e13de6a_sessionstart_20261218.py` (이 PC 의 기록이 있어야 함)

| 프로젝트 | 기록이 있는 세션 | 훅 결과 행 | 기간(UTC) | 판정 |
|---|---|---|---|---|
| orchestration_v1 | 25 | 1,640 | 11-12 ~ 12-17 15:38 | 관측됨 |
| IFRS | 3 | 38 | 11-18 ~ 12-11 | 관측됨 |
| ICMAI | 0 | 0 | - | **미관측** (이 PC 에 남은 대화 기록 없음 · 설정 파일은 있음 · 실행됐다고도 안 됐다고도 말하지 않음) |

## 실행된 훅 (종료 코드)

| 훅 | orchestration_v1 | IFRS | 지금 파일 해시(앞 12자) · 두 곳 같음 |
|---|---|---|---|
| load-recent-conversations | 169 모두 0 | 3 모두 0 | 33ced1f1f6c4 · 예 |
| session-start-load-snapshot | 169 중 0 = 168 · 127 = 1 | 3 모두 0 | 737b6f7cfa4d · 예 |
| session-start-replay-standing | 169 중 0 = 166 · 시간 초과 2 · 45 = 1 | 3 모두 0 | e6833cbd3c89 · 예 |
| resume-last-24h | 169 중 0 = 163 · 시간 초과 5 · 66 = 1 | 3 모두 0 | bdbd87c0b5a7 · 예 |
| hook-00-init | 168 중 0 = 163 · 시간 초과 5 | 3 중 0 = 2 · 시간 초과 1 | 7f4146be76ad · 예 |
| notify-changelog-new | 134 중 0 = 133 · 45 = 1 | 3 모두 0 | 0b7d2d3d260c · 예 |
| memory_guard | 113 모두 0 (stderr 있음 113) | 2 모두 0 (stderr 있음 2) | 5567d3204f85 · 예 |
| inject-user-style | 39 모두 0 | 3 모두 0 | 12ae883fd546 · 예 |
| cleanup-pollution | 1 (45) | 3 모두 시간 초과 | c63db14dffc8 · 예 |
| deploy-vscode-settings | 4 중 0 = 2 · 시간 초과 2 | 1 (0) | kit 1fd843db09bc · IFRS 446228d87fd7 · **다름** |

- 나머지 훅은 스크립트 출력에 있다. IFRS 기록의 작업 폴더는 모두 그 프로젝트였다.
- 0 이 아닌 종료 코드 16건은 전부 2026-12-15 03:46~03:47(UTC) 한 번에 몰려 있다. 같은 시각 오류 원문에 `Resource temporarily unavailable` 과 `child_copy: cygheap read copy failed … Win32 error 299` 가 있어, bash 가 자식 프로세스를 만들지 못한 일로 보인다 [추정]. 개별 훅의 결함이라는 증거는 없다.

## 한계
- 해시는 **지금 파일**의 값이다. 실행 순간의 해시는 기록에 없다. 표의 훅은 cleanup-pollution(IFRS)을 빼면 마지막 실행 뒤 파일 수정 시각이 바뀌지 않았지만, 그보다 앞선 실행까지 같은 파일이었다는 뜻은 아니다.
- 성공했지만 출력이 없는 훅은 기록에 남지 않는 것으로 보인다. 그래서 기록이 적은 훅을 «실행 안 됨» 으로 세지 않는다.
- IFRS 의 cleanup-pollution 은 관측된 3번 모두 시간 초과다. 정리가 실제로 끝났는지는 모른다. 원인 조사는 하지 않았다.
