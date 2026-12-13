# R375 4b0506f1 — 회귀 중 증거 게시 독립화 (2026-12-14 · Claude 메인)

지시: `.ai-collab/requests/R375.md` «사용자 추가 지시 — 회귀 중 증거 게시 독립화» (4b0506f1).

## 1. 실제 차단 원인 재현 [확인]

| 시도 | 명령 | 결과 | 원인 |
|---|---|---|---|
| A | `git push origin 98f05bbd:refs/heads/main` | 승인 게이트 차단 | `approval_gate_detect` — 커밋 해시로 올릴 대상을 지정하면 승인 범위를 확정할 수 없음 (정상 판정 · 바꾸지 않음) |
| B | (보류) main HEAD 를 증거 커밋으로 이동 후 `git push origin main` | Claude 가 시도하지 않고 게이트 종료까지 대기 | **Claude 의 잘못된 판단** — «HEAD 를 옮기면 실행 중 게이트가 무효» 라고 보고함 |

- [확인] B 의 판단은 틀렸다. 코드 근거:
  - `gate-isolated.py:196~255` — 시험은 별도 worktree 에서 시작 시점 `tree`·`head` 로 고정 (`worktree add --detach <head>` · `read-tree -u --reset <tree>`) · 입력 변경 검사(`independent_verifier` 54차)는 그 worktree 기준.
  - `gate-isolated.py publish()` — 정본 복사 조건 = 메인 인덱스 트리 일치 또는 코드 지문(`code_tree`) 일치 (641ed5fa).
  - `pre-commit-full-check.sh:133~146` — 커밋 허용 조건 = 인덱스 `tree` 또는 `code_tree` 일치 · HEAD 대조 없음.
  - 따라서 메인 인덱스를 건드리지 않는 증거 전용 커밋으로 HEAD 를 옮겨도 시험은 취소·무효화되지 않고, 결과 복사·커밋 허용도 유지된다.
- [확인] 12-14 02:1x 실제 게시: 증거 커밋을 원격 최신(4b0506f1) 위로 재적용 → `update-ref main` → `git push origin main` (일반 형식 · 승인 게이트 통과) → 원격 `4b0506f1..961df603`.

## 2. 코드 변경 여부

- 승인 경로 변경 없음: 해시 지정 push 차단은 «명령 형식만으로 허용 금지» 원칙에 맞음 · 일반 push 경로로 충분 (비밀값 검사·fast-forward 는 기존 경로 그대로).
- 게이트 코드 변경 없음: 기존 격리·지문 구조가 이미 분리를 보장.
- 추가: 시험 `test_gate_isolated.py::test_r375_4b05_evidence_publish_during_gate_keeps_result` — 가짜 게이트 실행 중 메인에서 증거 전용 커밋으로 HEAD 이동 → 종료 0 · 정본 복사 · 결과 `tree`·`isolated.head` = 시험한 것 · 격리 폴더 HEAD 불변 · 반례: 같은 시간 코드 재스테이징 → 종료 4 · 정본 미복사. `test_gate_isolated.py` 15/15 통과.
- [확인] 이 시험은 기존 동작의 특성화 시험 (코드 수정 없음 → 수정 전 실패 대상 아님).

## 3. 운영 절차 (공통 적용)

증거만 바뀐 경우 회귀 종료를 기다리지 않는다:
1. 임시 worktree (`git worktree add --detach <임시> origin/main`) 에서 `.ai-collab/` 만 커밋 (메인 인덱스 미접촉).
2. `git update-ref refs/heads/main <커밋>` (fast-forward 확인 `merge-base --is-ancestor HEAD <커밋>`) → 메인 작업본 `.ai-collab` 파일은 `git checkout HEAD -- <원격에서 바뀐 파일>` 로 동기화 · 인덱스 `.ai-collab` 은 `git reset -- .ai-collab`.
3. 단독 `git push origin main`.

## 4. 측정 [확인]·[미확인]

- 이번 회차: 증거 커밋 생성(02:10 · 98f05bbd) → 원격 게시(02:1x · 961df603) — 대기 원인은 게이트가 아니라 잘못된 판단이었음.
- [미확인] 게시 대기 p50/p95 전후 비교: 이전 회차들의 «증거 생성→게시» 시각이 한 곳에 기록돼 있지 않아 같은 정의로 비교 불가 — 이번 절차부터 커밋 시각·push 시각 차로 측정.
