# e6c322c8 잔여 «대상 실제 실행·캡처 PC» — 이 PC 실측과 차단 기록 (2026-12-22 23:5x KST)

지시: reviews/R375.md «사용자 직접 지시 — 분류 후 즉시 실행» (89a0f704) — 대상 PC 실측은 접근 가능하면 수행, 불가하면 구체 차단과 재개 조건.

| 항목 | 실측 [확인] |
|---|---|
| 대상 상태줄 등록 | IFRS·ICMAI `settings.json` statusLine = `bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"` · refreshInterval 60 (두 대상 동일) |
| 최근 전파 | `.claude/logs/merge-to-target.log` 마지막 = IFRS ok rc=0 · ICMAI ok rc=0 (19.6초 · 이번 pull 의 post-merge) |
| 이 PC 에서 대상 세션이 상태줄을 실제로 부른 마지막 흔적 | IFRS `.claude/state/last-statusline.txt`·`statusline-stdin.json` = 12-11 09:55 · ICMAI = 11-30 18:18 · 대상 대화 기록 최신 = IFRS 12-09 22:29 |
| 판정 | 12-18 이후 전파판을 **이 PC 의 Claude Code 가 대상 세션에서 실제 로드한 기록 없음** · 12:52 캡처는 다른 PC 렌더(기존 기록) |

## 차단 (구체)
- 실제 «엔진 로드» = 대화형 Claude Code 세션이 대상 폴더에서 열려 statusLine 을 호출해야 생김. `claude -p`(비대화형)는 상태줄을 그리지 않아 대체 불가.
- 대화형 세션을 새로 띄우는 것은 새 창·새 세션(D18·보이는 창 금지) → Claude 가 스스로 만들 수 없음.
- 캡처 PC(12:52)는 이 PC 가 아니고 원격 접근 경로 없음.

## 재개 조건
- 사용자가 IFRS 또는 ICMAI 폴더에서 Claude Code 를 한 번 열면(어느 PC 든) `last-statusline.txt`·`statusline-stdin.json` 이 갱신됨 → 그 파일 시각·내용과 kit 렌더(`e6c322c8_kit_vs_target_statusline_20261222.md` 54렌더)를 대조하는 것으로 잔여 충족 판단.
- 기존 부분 승인 범위(대상 파일·렌더 동일성) 보존 · 이 문서는 새 종결 요청 아님.
