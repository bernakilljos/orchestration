# R375 · cfe06603 부모 강제 종료·취소 경로 실제 회수 실측 (2026-12-14 · 331d576a 판정 10 보완)

방법 (`cfe06603_parent_kill_cancel_measure.py` · 원본 `cfe06603_parent_kill_cancel_20261214.json`):
`capture-browser-errors.py` 를 새 프로세스 그룹·창 없이 실행 → 0.2초마다 그 트리의 (PID, 생성 시각) 기록 → headless 브라우저가 뜬 뒤
① 부모 python 만 TerminateProcess(psutil.kill) ② CTRL_BREAK_EVENT(취소) → 2초·10초 뒤 기록된 자손이 같은 (PID, 생성 시각)으로 살아 있는지.
관찰·종료 대상 = 이 실측이 띄운 트리만 (사용자 Chrome 은 트리 밖 · 종료 안 함). 남은 자손이 있으면 실측이 정리하도록 했으나 정리 0.

| 경로 | 부모 rc | 관찰 자손 | 종류 | 2초 뒤 생존 | 10초 뒤 생존 |
|---|---|---|---|---|---|
| 부모 강제 종료 | 15 | 6 | node.exe · chrome-headless-shell.exe · conhost.exe | **0** [확인] | **0** [확인] |
| 취소 CTRL_BREAK | 1 | 6 | 같음 | **0** [확인] | **0** [확인] |

- 앞선 정상·timeout 실측(cfe06603_reap_measure)과 합쳐 4 경로(정상·timeout·취소·부모 강제 종료) 실제 회수 0 잔존.
- [추정] 부모 강제 종료에도 회수되는 까닭 = Playwright 드라이버(node)가 부모 파이프 끊김을 감지해 브라우저를 닫음 — 메커니즘 자체는 미계측.
- 이 PC 1회 실측 · 타 PC·콘솔 없는 부모 경로 [미확인].

## 65deb937-10 보완 (측정 코드 · 재실측 안 함 — «기존 실측 반복 금지»)
- 관측 중 자손 정보를 못 읽은 경우(AccessDenied 등)는 `observation_missed` 로 세고, 종료 확인은 NoSuchProcess 만 인정 · 그 밖의 조회 실패는 `unknown` → 판정 UNKNOWN.
- 정리(kill) 직전 PID 생성 시각을 다시 대조 · 다르면(PID 재사용 = 남의 프로세스) 건드리지 않음.
- 위 12-14 실측 수치(관측 6 · 2/10초 잔존 0)는 이전 코드 결과 그대로이며, 그 실행에서 관측 누락·AccessDenied 여부는 기록되지 않았음 = [미확인].
