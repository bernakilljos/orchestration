# R375 7eeb42a1 잔여 «커밋 시점 자동 연결 · 장기 누락률» 실측 (2026-12-26)

## 측정 대상

- 기록: `.claude/state/decision-commit-link.jsonl` (PostToolUse 훅 `.claude/hooks/tool/decision_commit_link.py` 가 `git commit` 마다 1줄 기록)
- 집계 정의: `decision_commit_link.summary()` (`.claude/hooks/tool/decision_commit_link.py:135-157`) — 누락률 = missed / 전체 줄
- 구간 경계: msys 경로 수정 커밋 6f965231 (12-25 06:41, epoch 1798148463)
- 측정 범위: 첫 줄 epoch 1797659758.79 ~ 마지막 줄 epoch 1798219961.735 · 전체 258줄

## 결과

| 구간 | 줄 수 | linked | already_linked | missed head_fail | missed not_new_commit | 누락률(정의 그대로) |
|---|---|---|---|---|---|---|
| 6f965231 이전 | 246 | 53 | 28 | 160 | 5 | 0.6707 |
| 6f965231 이후 | 12 | 4 | 6 | 0 | 2 | 0.1667 |

- [확인] 이전 구간 누락의 대부분(160/165)은 head_fail 이다. 이 원인은 6f965231 에서 고친 msys 경로 변환 문제이며, 이후 구간에서는 head_fail 이 0건이다.
- [확인] 이후 구간 missed 2건(12-25 07:39 · 12-26 02:05)의 detail 은 «출력에 커밋 SHA 없음 · HEAD 커밋이 오래됨»이다. git log·reflog 대조 결과 12-25 07:39 전후(07:48 커밋 제외)와 12-26 01:55~02:15 사이에 만들어진 커밋이 없다 → 연결할 커밋이 없는 실행이다 (git log --all·git reflog 직접 대조 · 07:39 의 9분 뒤 07:48 f2934209 가 따로 연결됨).
- [확인] 이후 구간 나머지 10줄 = linked 4 + already_linked(other_sha) 6 · head_fail 0. already_linked(other_sha) 는 «같은 세션의 최근 결정이 이미 다른 커밋에 연결돼 있어 이 커밋 SHA 는 연결하지 않음» (summary 정의상 별도 범주 · 결정 1개 = 커밋 1개 · 한 번만 쓰는 계약) 이라 «연결 성공»으로 세지 않는다.
- 판정: 연결 실패 원인이던 head_fail 은 수정 뒤 0건이다. 다만 커밋마다 결정이 1개씩 연결되는 것은 아니다(결정 1개에 여러 커밋이면 첫 커밋만 연결).

## 한계

- 이후 구간 표본은 12줄(약 20시간)이다. 장기 누락률을 판단하기에는 표본이 적다.
- not_new_commit 2건은 git log·reflog 로 «그 시각에 만든 커밋 없음»까지만 확인했다. 해당 명령의 커밋 출력 원문은 기록에 없어 대조하지 못했다 [미확인].
- 외부 부작용·환경 변화 기준은 이 측정의 범위 밖이다.

## 재현

```text
python -X utf8 -c "import json,collections; T=1798148463; rows=[json.loads(l) for l in open('.claude/state/decision-commit-link.jsonl',encoding='utf-8') if l.strip()]; print(collections.Counter((r['at']>=T, r['outcome'], r['reason']) for r in rows))"
```
