# R793 Q03 원본/배포 인벤토리 정합 — 같은 배포 이름 원본 사본 불일치 (2026-12-23)

## 실측 [확인 · 실행]
- `sync-plugins.py` 는 `plugins/*/{commands,skills,agents}/*.md` 를 플러그인 순서대로 `.claude/` 에 복사 · 같은 이름은 마지막 사본이 이긴다.
- 원본 전체를 배포 이름으로 묶으면 294그룹 중 **1그룹이 내용 불일치**: `agents/agent-04-architect.md` — exec_orch 판(현행) 과 design_ppt·mcp_data·mcp_dev·review_qa 4사본(옛 판).
- 배포본 `.claude/agents/agent-04-architect.md` 는 exec_orch 판과 같았으나, 플러그인 순서·추가가 바뀌면 옛 판이 덮어쓸 수 있는 상태.

## 보완
- 4사본을 exec_orch 판으로 맞춤 (6개 파일 md5 512fab82 동일 · 배포본 포함).
- 새 시험 `tests/test_r793_plugin_dup_copies_20261223.py`: 같은 배포 이름 원본 사본은 내용이 같아야 한다 (`R793_PLUGINS_ROOT` 로 대상 교체 가능).
- 역검증: HEAD 판 plugins(git archive) 대상 1 fail(`agent-04-architect.md` 2판) → 작업본 1 pass.
- `sync-plugins.py --dry` = copied/changed 0 (배포본 변화 없음).

## 남은 것
- monitor/designer 실제 호출·MCP 권한 확대 = 기존 승인 유지 (이번 범위 밖).
- 46개 목록 미복원 명시·63 후보 중복 제거 = 기존 Q03 증거(`Q03_restore_dedupe_plan_20261214.md`) 참조 · 이번 변경 없음.
- 코드 = gate119 묶음.
