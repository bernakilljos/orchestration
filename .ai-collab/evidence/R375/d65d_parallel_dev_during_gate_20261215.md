# d65df684 (검토 N3) 실측 — 회귀 게이트(A) 격리 실행 중 독립 작업(B) 실제 소스 변경·표적 시험 (2026-12-15)

판정: **PARTIAL** — A 진행 중 B 착수·완료·비오염 은 [확인] · «A 실패 시 B 독립 진행·A 의존 C 차단» 은 이번 실측에 없음 (단위 시험 test_r375_parallel_snapshot_gates 로만 · 실운영 실측 아님)

| 항목 | 값 | 근거 |
|---|---|---|
| A = 격리 게이트 시작 | 2026-12-15 13:01:45 (started 1797307305) · 트리 25deba33 · HEAD 1a473e93 · pid 25260 | `.claude/state/gate-isolated.running.json` [확인] |
| B 착수 (설정 2파일 수정) | 13:02:41 | `.claude/settings.json`·`setup/templates/settings.template.json` mtime [확인] |
| B 코드 수정 | 13:03:56 | `.claude/scripts/merge-to-target.py` mtime [확인] |
| B 표적 시험 작성·통과 | 13:04:17 작성 · 3 passed 0.92s | `tests/test_r375_sessionstart_compact_matcher_20261215.py` [확인] |
| B 기존 시험 | 45 passed 37.2s (test_r354 등록·test_r259·test_merge_keep_target_timeout) | [확인] |
| B 문서 | 13:05:01 guide.txt | [확인] |
| A 비오염 | B 수정 뒤 `git write-tree` = 25deba33 (스테이징 불변) · A 는 고정 복사본 폴더(orch-gate-*)에서 실행 · B 파일은 미스테이징 | [확인] |
| A 결과 | pass — 2915 passed · 15 skipped · 직렬 7 · 새 실패 0 (24분 48초 + 직렬 3분 18초) · B 변경과 무관하게 25deba33 그대로 커밋 814b19a4 | `regression-gate.25deba3350f3.json` [확인] |

B 내용: SessionStart 훅을 시작 방식(matcher)으로 분리 — compact 때 bash 27 → 7 (공식 https://code.claude.com/docs/en/hooks matcher startup·resume·clear·compact·fork · 2026-12-15 확인 · 본문 인용 «compact | Auto or manual compaction»).

교훈 (직전 게이트 blocked 원인): 같은 시간에 B 쪽 **무거운 시험 묶음**(훅 시험 2묶음, 332건+208건)을 겹쳐 돌리자 CPU 90%↑ 표본 184/335 · 하위 프로세스 시간 민감 시험 12건이 전체 실행에서만 실패 → 게이트 blocked. 표적 시험만 돌린 이번 회차와 대조됨 (실행 계약 «무거운 시험 묶음은 함께 돌리지 말고 표적 시험만» 실측 근거).
