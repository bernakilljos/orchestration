# R375 8c1425cd — Batch I/O: 학습 목록 git 호출 묶음 (2026-12-23 · 코드는 다음 게이트)

요구 (R375_107key 114행 · R824_49e857ea §2 #6): `independent_verifier._test_node_same_since` 가 시험마다 rev-list+show 2회 subprocess — 묶음 처리 · 실패 단위·결과 보존.

## 변경 (`.claude/scripts/lib/independent_verifier.py` · 작업본)
- `_file_commits(cwd, rel, cache)`: 파일마다 `git log --format="%H %ct" -- rel` 1회 → «마지막 커밋 시각»(첫 줄)과 «근거 시각 이전 판»(시각 ≤ int(at) 인 첫 줄) 을 함께 얻음
- `_git_blobs(cwd, specs)`: 옛 판 본문을 `git cat-file --batch` 1회로 (종전 시험마다 `git show`)
- `timing_sensitive_tests`: 위 캐시를 같은 호출 안에서 공유 · `_test_file_changed_since`·`_test_node_same_since` 는 선택 인자만 추가 (기존 호출·monkeypatch 그대로)
- **경로 여러 개를 한 `git log` 에 묶지 않음** [확인]: 이 저장소 병합 커밋 123개 (`git rev-list --merges --count HEAD`) — 다중 경로는 이력 단순화가 달라질 수 있어 결과 동일성을 깨뜨림

## 결과 [확인]
| 항목 | 수정 전 | 수정 후 |
|---|---|---|
| 실제 저장소 학습 7개(파일 6) git 프로세스 | 15 (log 7·rev-list 4·show 4) | 7 (log 6·cat-file 1) |
| 같은 계산 5회 교차 시간 중앙 (부하 중 · 게이트 실행 중) | 5.25초 | 3.38초 |
| 결과 동일성 (옛 판 vs 새 판 · 실제 시험 파일 40 × 시각 6 · 판정 702건) | — | 불일치 0 |
| 옛 판 고르기 (`rev-list -1 --before` vs 새 계산 · 120건) | — | 불일치 0 |
| 한 파일 시험 3개 (새 시험) | 9회 | 2회 |

- 역검증: `IV_SRC=<수정 전 판> pytest test_8c1425cd_timing_git_batch_20261223.py` → 2 failed (git 9회 · _git_blobs 없음) · 수정 판 3 passed
- 기존 계약 (수정 전·후 같은 3파일): 54 passed 1 skipped → 54 passed 1 skipped
- 미검증: 전체 회귀 게이트 (다음 묶음) · 시간 값은 부하 중 표본 (기준선 아님)
