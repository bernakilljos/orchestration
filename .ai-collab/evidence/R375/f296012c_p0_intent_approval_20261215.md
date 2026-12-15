# f296012c P0 — 자연어·승인 연결 대조 (기준 main 90fc9988 · 읽기 전용 + 기존 수정 재사용)

| 후보 | 파일:행 | 호출자 | 역할 | 분류 | 근거 |
|---|---|---|---|---|---|
| classify-task RULES | `.claude/scripts/classify-task.py:14-84` | `user_prompt_auto_planner.py:169` (load_script) · `auto-dispatch.py:24` | AI 라우팅 안내(codex/gemini 권고) | 정책상 의도적 고정 · 권한 경계 아님 | approval_gate_detect 가 참조하지 않음 (`grep classify approval_gate_detect.py` 0건) · 결과는 additionalContext 주입만 |
| auto_planner TRIGGER_PATTERN | `.claude/hooks/prompt/user_prompt_auto_planner.py:22-24, 162` | UserPromptSubmit 훅 | 5단계 안내 주입 여부 | 정책상 의도적 고정 · 권한 경계 아님 | 미일치여도 작업·실행 차단 없음 (안내만 빠짐) · 승인 판정과 연결 0 |
| approval_gate_detect 대상 범위 | `.claude/hooks/tool/approval_gate_detect.py:1057-1094, 1138-1144` | PreToolUse Bash | push 사용자 의도 신뢰 판정 | 실제 결함 → 수정 완료 | 대상 생략 «push해» = 세션 저장소 (8abf9d1a · 게이트 cb49b78b pass 3001) · 실측: 이후 `git push origin main` 승인 요청 없이 통과 (c021689e·e774af2e·90fc9988) |

## 잔여 차이 (정상/부정 반례)
- 정상: «push해»·«그리고 push해»·«push지금» → 통과 [확인: 원격 게시 3회]
- 부정: 다른 저장소 지목(«INotification 저장소 push 해»)·다른 등록 이름·다른 브랜치·세션 밖 저장소 무명시 → 거부 [확인: test_approval_gate_p0 234 pass]
- 문자열 목록 추가로 해결하지 않음: 대상 생략 시 세션 저장소를 문맥 대상으로 확정하는 구조 변경 (행위어 목록은 기존 `_INTENT_ACT` 그대로)
- 남은 것: 세션 밖 저장소의 대상 생략은 문맥(직전 대화 대상)을 아직 보지 않음 — 보안상 명시 필수 유지 · 독립 판정 요청 대상

P1(모델·분할·예산)·후속(환경·감시)은 주간 95% 제한 해제 뒤 이 순서로.
