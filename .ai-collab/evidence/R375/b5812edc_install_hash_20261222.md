# R375 b5812edc — 전파 대상 설치 파일 해시 대조 (2026-12-22 · 읽기 전용)

- 도구: `1521b7a7_install_version_check.py` (대상 = `.claude/state/merge-targets.txt` 등록 목록을 동적 발견 · 대상 쓰기 0) · 원자료 `b5812edc_install_hash_20261222.json`.
- kit HEAD 시점: a6bd8c8b 직후 (보고 c66f5322 와 같은 코드).

| 대상 | request-ledger.py | tool-dispatch.py | contract_tests.py | ai-collab-report.py | repair_sandbox.py |
|---|---|---|---|---|---|
| IFRS_PJT | 1커밋 뒤 (3e32198e 판) | HEAD 같음 | HEAD 같음 | HEAD 같음 | HEAD 같음 |
| ICMAI_PJT | 1커밋 뒤 (3e32198e 판) | HEAD 같음 | HEAD 같음 | HEAD 같음 | HEAD 같음 |

- 뒤처진 1건 = 오늘 a6bd8c8b(판정 대기 보류 지문) 미전파 → gate104 통과 뒤 승인된 자동 전파(IFRS·ICMAI · merge-to-target)로 맞추고 재대조 예정.
- 요구 중 [미측정]: 실제 로드된 Hook/Skill/Command/Worker·실행·복구 증거 — 대상 프로젝트의 실제 세션 시작이 필요(대상 실제 파일 시험 쓰기 금지) → 외부 조건.

## 12-22 전파 뒤 재대조

84fceecb 반영 뒤 자동 전파(merge-to-target · IFRS·ICMAI 모두 rc=0 · 16.7초)를 마쳤다. 지난번에 1커밋 뒤처졌던 request-ledger.py 의 sha256 앞 12자는 이제 HEAD·IFRS·ICMAI 모두 b05a28f39655 로 같다 [확인]. 나머지 4파일이 그대로 같은지는 이번에 다시 해시를 대조하지 않았다 [미확인]. 실제 로드·실행·복구는 대상 실세션이 필요해 측정하지 않았다 [미측정].
