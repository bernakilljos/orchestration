# R375 e6c322c8 잔여 — statusline 실제 cwd·wrapper·interpreter 격리 렌더 (2026-12-21)

리뷰 e0902ade «statusline 격리 렌더만 잔여» 응답. 재현: `python -X utf8 .ai-collab/evidence/R375/e6c322c8_statusline_isolated_render.py` · 원자료 `e6c322c8_statusline_isolated_render_20261221.json`.

| 항목 | 실측 |
|---|---|
| 유효 statusLine 범위 | project (local·project·user 순으로 정의된 가장 높은 범위 · code.claude.com/docs/en/settings 우선순위) |
| 명령 원문 | `bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"` (설정 그대로 bash -c 실행) |
| 격리 대상 | `git archive HEAD .claude .ai-collab` → 임시 폴더 · CLAUDE_PROJECT_DIR = 사본 |
| cwd | 사본 `.claude/scripts` (프로젝트 루트와 다름) · stdin workspace.project_dir = 사본 |
| A: python-path.txt 없음 | wrapper → find-python.sh → Python 3.14.2 · rc 0 · 11줄 · `[FIX] kit` 대체 출력 아님 · 1140ms |
| B: python-path.txt 있음 | 고정 인터프리터 → 같은 Python · rc 0 · 11줄 · 352ms |
| 출력 동일성 | A·B stdout sha 0b8efe0e48f1 동일 |
| 백그라운드 갱신 쓰기 위치 | 렌더가 띄운 분리 자식(health·mcp·test-cache·band 등)은 격리 사본 state 에만 기록 (23개 파일) |
| 실제 저장소 state 변경 | 렌더 동안 2개 — `band-alive-<현재 세션 id>.json`·`external-watchdog.log` = 이 세션 자체·감시기 기록 (격리 세션 id `isolated-e6c322c8` 아님) |

한계: 분리 자식이 렌더 뒤에도 수십 초 쓰기를 이어가 임시 폴더 즉시 정리가 실패한 적 있음(첫 실행 · 이후 60초 안정 관찰 후 정리로 보완). 관리 정책으로 statusLine 이 덮인 PC·미접속 PC 는 unknown 유지.
