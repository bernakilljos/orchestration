# R375 8c1425cd Batch I/O — 훅 경로 git·파일 호출 실측 (2026-12-22 02:4x · 게이트 없음 · 단독)

| 경로 | 1회 시간 | git 프로세스 | 측정 |
|---|---:|---:|---|
| PreToolUse (`pre-dispatch-guard.py tool-dispatch.py pre`, Bash 입력) | 0.45s | 0 | `GIT_TRACE2_EVENT` start 이벤트 수 |
| PostToolUse (`tool-dispatch.py post`) | 0.39s | 0 | 같음 |
| Stop (`tool-dispatch.py stop`, 시험 세션 id) | — | 5 (rev-parse 2 · diff 2 · ls-files 1) | 같음 |
| `request-ledger.py hold-next` CLI 본체 | 0.144s (import 0.09 · argparse 0.05 · 명령 0.027) | 0 | cProfile |

- 24시간 재집계(4f1cfd1e · 300525e9)의 «원장 p50 3.2s» 는 CLI 본체가 아니라 Bash 1회에 hold-next 를 4건씩 묶어 부른 호출 단위 시간 [확인 · 명령 원문] — 원장 자체 병목 아님.
- 매 도구 호출 경로(Pre/Post)에는 git subprocess 가 0개 → 묶을 대상 없음 [확인]. Stop 의 5개는 서로 다른 명령(rev-parse·diff·ls-files)이라 하나로 묶을 수 없고, 앞서 시도한 «전체 이력 diff 1회 공유» 는 9.5~12s 로 오히려 느려 되돌림(request-ledger `_review_commit_ts` 주석).
- 판단: 지금 실측 범위에서는 Batch I/O 로 줄일 핫스팟 없음 → 코드 변경 안 함(최소 변경). 실제 세션 id 로 Stop 을 돌린 git 호출 수(후보별 `git log -G`)는 원장 상태를 바꿀 수 있어 이번엔 미측정 [미측정].
