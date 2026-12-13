# R375 6ca33c6e8659c0e2 · 재연결동기화_독립개발E2E — 로컬 fixture E2E 증거 (2026-12-13)

판정: **PARTIAL** — 시험 5건 중 4건 통과 · 1건 실패 (결함 재현 · xfail 아님 · 소스 미수정)

## 대상·격리

- 시험: `.claude/scripts/tests/test_r375_6ca3_offline_redelivery_20261213.py` (신규 · 5건)
- 대상 코드: `.claude/scripts/ai-collab-report.py` (poll·queue·ack·wait·pending·review-approvals·review-item-reopen) · `.claude/scripts/request-ledger.py` `independent_next`
- 격리 [확인]: 두 스크립트 모두 `ROOT = CLAUDE_PROJECT_DIR` (ai-collab-report.py:28 · request-ledger.py:43). 시험은 pytest 임시 폴더에
  bare 원격(`git init --bare`) + 작업 clone + 검토자 clone 을 만들고 `CLAUDE_PROJECT_DIR` = 임시 작업 clone 으로 실행
  (기존 fixture `test_r325_ai_collab._repo/_origin/_push_file/_merge_origin` 재사용). 원격 = 로컬 경로뿐 · `ORCH_CI_LOOKUP=0` (GitHub API 조회 차단).
- 운영 파일 미접촉 [확인]: 실행 전후 `sha1sum .ai-collab/state.json .claude/state/request-ledger.json` 동일 (`HASH_SAME`) ·
  실제 `origin/main` 추적 ref 전후 동일 `8bafe8eb` (fetch·push 없음).

## 실행

```text
python -X utf8 -m pytest -q -p no:cacheprovider .claude/scripts/tests/test_r375_6ca3_offline_redelivery_20261213.py -rA
```

| 회차 | rc | 결과 | 소요 |
|---|---|---|---|
| 1 | 1 | 4 passed · 1 failed | 34.62초 (pytest 표시) |
| 2 | 1 | 4 passed · 1 failed (같은 시험) | 36.65초 (pytest 표시) · 벽시계 37.3초 |

환경: Windows · Python 3.11.9 · pytest 9.0.3 · git 2.53.0.windows.1

## 결과 (시험별)

| # | 시험 | 결과 | 증명한 것 |
|---|---|---|---|
| ① | `test_no_external_review_ever_local_ledger_keeps_independent_work` | PASS | 원격에 `.ai-collab` 커밋 0 (외부 검토 한 번도 없음) 상태에서 poll 2회 = rc 3 «새 요청·검토 없음» (실패 2·BLOCKED 4 아님) · inflight/seen 기록 0 · queue 가 로컬 원장만으로 «다음 실행 후보 R2#1 (자체 판단 · 외부 독립 승인 아님)» · state `next_candidate`·`runnable` = R2#1 · 반복 queue 도 같은 후보(고착) · 임시 폴더 next-actions.md 기록 · `independent_next` 가 같은 세션에 «[병렬 진행] … R2#1» 안내 · 무관 세션엔 "" |
| ② | `test_same_review_blob_redelivered_is_delivered_and_acked_once` | PASS | 같은 경로·같은 blob 리뷰: 첫 poll 1회 전달(redelivery false) → 병합 → 두 번째 poll rc 3 «처리 중 1건»(재전달 횟수 n=0 유지) → ack 1회 성공 · 두 번째 ack rc 2 거부 · 무관 원격 커밋 재푸시 뒤 poll rc 3 · 원격에서 삭제 후 **같은 내용 재추가(같은 blob 재푸시 · blob 동일 확인)** 뒤 poll 3회 모두 rc 3 · 최종 `seen` = {경로: blob} 1건 · 타임라인 `delivered` 1건 · 경로 ack 재시도 거부 |
| ② | `test_same_approval_block_is_applied_once_and_never_replayed` | PASS | 검토자 clone 이 올린 구조화 승인 블록: 기본(신뢰 꺼짐)은 판정만 · `AI_COLLAB_TRUST_REMOTE_APPROVAL=1 --apply` 1회 적용(`review_approvals` 1건) · 같은 블록 재판정 2회 rc 3 거부 · 무관 커밋 뒤 queue 재실행에도 1건 · **review-item-reopen 뒤 같은 블록 재적용 = «이미 사용된 승인 블록» 거부** · 완료로 되돌아가지 않음 · ident 동일 |
| ③ | `test_remote_absent_poll_survives_local_work_continues_then_receives_once` | PASS | 원격 URL 을 존재하지 않는 로컬 경로로 바꿈(네트워크 아님) → 부재 중 리뷰가 원격에 도착 · poll 2회 rc 2 «fetch 실패» · Traceback 없음 · state.json 바이트 동일(실패 = 기록 X) · queue rc 0 (R2#1 계속) · pending «원격 확인 실패» 표시 · wait(3초 상한) rc 3 «연속 실패 … 끝내지 않음» · 부재 중 시작한 wait 가 2.5초 뒤 원격 복귀 후 rc 0 으로 그 리뷰 1건 수신(redelivery false) · 이후 poll 2회 rc 3 · ack 뒤 poll rc 3 · `delivered` 1건 |
| ④ | `test_ack_before_merge_does_not_cause_redelivery_of_same_blob` | **FAIL** | 결함 재현 (아래) |

## 결함 (④ · 소스 미수정)

**병합 전에 ack 한 리뷰가 다음 poll 에서 같은 blob 그대로 «새 전달» 로 다시 나온다.**

- 재현: poll(R8 전달) → 병합하지 않고 `ack R8` → rc 0 · `seen = {R8.md: blob}` → 다음 `poll` rc 0, 같은 blob, `"redelivery": false` (실패 출력 원문: `"path": ".ai-collab/reviews/R8.md" … "redelivery": false`)
- 원인 [확인 — 코드 읽음]:
  - `.claude/scripts/ai-collab-report.py:1316` — `_classify` 가 로컬 HEAD 수신 여부(`_received`)를 **seen 비교(1318) 보다 먼저** 보고, 미수신이면 seen=blob 이어도 `pending`
  - `.claude/scripts/ai-collab-report.py:3560`~`3569` — `cmd_ack` 는 «전달받은 판 = 원격 지금 판»(3560)·판정만 보고 `_received` 를 확인하지 않은 채 `_ack`(3569) 로 확정 → `_ack`(1157) 가 inflight 를 지움
  - 결과: 확정(seen)과 판정(_classify)의 수신 기준이 어긋나 inflight 없는 pending → 임대·재전달 표시 없이 새 전달
- 영향 [추정]: 병합 전 ack 할 때마다 같은 판이 다시 깨움(대기 루프 종료) · ack 를 다시 하면 같은 순환. 정상 흐름(병합 뒤 ack · ② 시험)에서는 재현되지 않음.
- 고칠 방향 (제안만): ack 에서 `_received(p, cur["blob"])` 를 확인해 미수신이면 거부(«먼저 병합») 하거나, 두 기준 중 하나로 통일.

## 증명한 것 / 못 한 것

증명 [확인 · 로컬 fixture]:
- 외부 검토 부재 상태에서 poll 이 오류·BLOCKED 없이 «없음» 을 내고, 다음 후보 선택·runnable·independent_next 가 로컬 원장만으로 독립 작업을 계속 제시
- 같은 ID·같은 SHA(blob) 재전달(poll 반복 · 무관 재푸시 · 삭제 후 같은 blob 재추가)에서 전달 1회·ack 1회 · 두 번째 ack 거부
- 같은 승인 블록 재생 거부 (반복 판정·재개 뒤 포함)
- 원격 일시 부재에서 poll·wait 가 죽지 않고 로컬 작업을 막지 않으며, 복귀 뒤 부재 중 리뷰를 1회만 수신

못 한 것 [미확인]:
- 실제 GitHub 원격·실제 네트워크 단절(DNS·TLS·시간 초과) — 로컬 경로 부재로만 대체 (요청 범위: 네트워크 변경 금지)
- 실제 ChatGPT 가 쓴 리뷰 형식·다른 PC 동시 세션 경합 — 이번 시험 범위 밖
- ④ 결함 미수정 (지시: 소스 수정 금지)
