# R375 4f65157a 잔여 — 소유자 소멸 복구 시험 원시 결과 · worktree 비용 (2026-12-22)

리뷰 잔여: «owner 사망 실측 대신 잘못된 cwd 사례를 연결한 것은 별개. 기존 owner 복구 시험 원시 결과 및 worktree 비용 연결 필요.»

## 1. 소유자 소멸 복구 — 기존 시험 원시 결과 (재개발 없음)

| 항목 | 값 |
|---|---|
| 시험 | `.claude/scripts/tests/test_gate_isolated.py::test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree` |
| 실행 | 2026-12-22 00:05 · `python -X utf8 -m pytest -q -p no:cacheprovider -rA <위 nodeid>` |
| 원시 출력 | `PASSED .claude\scripts\tests\test_gate_isolated.py::test_r375_inflight_same_tree_share_fail_owner_gone_and_other_tree` · `1 passed in 7.11s` |
| 같은 파일 전체 | 2026-12-21 23:55 `test_gate_isolated.py` 24 passed (test_gate_r375_b2 포함 54 passed · 506초) |
| 검증 경로 | `gate-isolated._wait_and_share` — 주인 잠금(proc_lock 커널 잠금)이 풀렸는데 결과 없음 = `share-owner-gone` → 'rerun' (재실행) |

## 2. 실운영 기록 — 소유자 소멸이 실제로 일어났나

`.claude/logs/gate-reuse.log` 전체 집계 (2026-12-22 00:05):

| event | 횟수 |
|---|---|
| run | 283 |
| gate-published | 70 |
| busy | 1 |
| share-owner-gone · share-timeout · share-fail | **0** |

→ 실운영에서 소유자 소멸 사례는 아직 0회 [확인]. 복구 경로의 실동작 근거는 위 1번 시험(격리 재현)뿐이며, 실운영 발생 실측은 «미측정(사례 없음)» 으로 둔다 (0 = 정상 아님).

## 3. worktree 준비 비용 (격리 게이트 출력 «준비 N초»)

| 구분 | 표본 | 최소 | 중앙값 | 최대 |
|---|---|---|---|---|
| 기존 폴더 재사용 | 42 (`%TEMP%` 게이트 로그) | 0.386초 | 0.694초 | 2.119초 |
| 새로 생성 | 0 (보관 로그에 없음) | — | — | — |

- 게이트 1회 전체(약 40분) 대비 준비 비용은 0.1% 미만 [확인: 최대 2.119초 / 약 2400초].
- 새 폴더 생성 비용은 보관 로그에 표본이 없어 [미확인] — 다음 새 PC·폴더 정리 직후 첫 게이트에서 기록됨(같은 출력 줄).
