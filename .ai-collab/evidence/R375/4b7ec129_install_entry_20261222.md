# 4b7ec129 — 설치 진입점(/install-to · install-to-target.sh) P0·P1 후보 재현과 수정 (2026-12-22)

- 지시 원문: `ai-collab-report.py lookup R375 4b7ec129` 의 «P0 후보(설치 시 원복/오염)» install-to.md(c2171c43) · «P1 후보(진입점 불일치)» install-to-target.sh(1fa430b1)
- 원격 기준 dc667bef 의 두 blob 은 지시와 같음 [확인: `git show dc667bef:<path> | git hash-object --stdin` = c2171c43… · 1fa430b1…]
- 두 파일은 99c67c88(12-19 00:45 · dc667bef 뒤 커밋)에서 이미 정본 merge-to-target.py 위임으로 바뀌었음 [확인: `git merge-base --is-ancestor`]. 현재 판 = install-to.md 4709b85d · install-to-target.sh bf1dafc9
- 실행은 전부 임시 폴더(Temp 아래 scratchpad) 대상. 두 번째 실행부터 HOME·USERPROFILE 도 임시 폴더로 돌림.

## 1. 후보별 재현 (현재 판 · 실제 실행) [확인]

| 후보 (지시) | 현재 판 실행 결과 | 판정 |
|---|---|---|
| install-to.md: kit plugins 통째 복사 | 대상 `plugins/mine.txt` = `target-only` 그대로 | 재현 안 됨 |
| install-to.md: kit `state/`·`context-cache/` 복사 | 대상 `.claude/state/orca.db` = `TARGETDB` · `context-cache/session-snapshot.md` = `TCACHE` 그대로 | 재현 안 됨 |
| install-to.md: settings.json 덮기 | 병합(`settings.hooks +54` · `permissions.allow +39` · `statusLine → kit 포인터`) · 대상 고유 키 보존은 이번에 못 봄 (아래 §4) | 덮기 재현 안 됨 · 고유 키 보존 [미확인] |
| install-to.md: `orca-enabled` 생성 | `ls tA/.claude/orca-enabled` → No such file | 재현 안 됨 |
| install-to.md: 개수(wc -l)로 검증 | 종료 코드 판정 · 가짜 DB 대상에서 `[ERROR] file is not a database` → `=== 설치 실패: init-state-db(rc=1) ===` RC=1 | 재현 안 됨 (실패가 숨겨지지 않음) |
| install-to.md: init·git hook stderr 억제 | init 은 stderr 그대로 출력(위 줄) · git hook 설치는 install-to 에서 빠졌고 대상 settings 의 SessionStart `install-git-hooks.sh` 로 들어감 (`grep -c` = 1 · tB·tC) | 재현 안 됨 |
| install-to-target.sh L89–110 확장자·고정 Hook·`|| true` | 현재 판 44줄 · `cp`·`|| true` 없음 · merge-to-target.py 위임 · `--apply` 실행 RC=0 · 대상 고유 파일 보존 | 재현 안 됨 |
| install-to-target.sh L145–180 statusLine 유지·구형 직접 호출·예외 은폐 | 대상 statusLine = `bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"` (구형 `statusline_context.py` 를 넣어 둔 대상에서도) · 실패 시 `=== 적용 실패 (merge-to-target.py rc=N) ===` + rc 그대로 | 재현 안 됨 |

## 2. 새로 재현된 결함 — /install-to 검증 단계의 거짓 «설치 실패» [확인]

- 명령: install-to.md 실행 스크립트(```bash 블록)를 그대로 뽑아 빈 대상 `tC` 에 실행
- 출력(끝): `orphan: 18` → `=== 설치 실패: sync-check(rc=2) ===` · `RC=1` (merge 적용·init-state-db 는 성공)
- orphan 18 = `.claude/commands/` 10x·artifacts·auth·brief·check-services·compare·critique·devil·example·explainlikeim5·ghost·install-mcp·ooda·pitch·scout·teacher + `skills/skill-example.md` + `agents/agent-example.md` — kit `.claude/orphan-allow.txt`(26줄) 의 18개 이름과 정확히 같음
- 원인: `sync-plugins.py:97` 이 `REPO_ROOT/.claude/orphan-allow.txt` 를 읽는데, 이 파일이 `merge-to-target.TREES`(:50) 밖이라 대상에 가지 않음 (전파 인벤토리 증거 §3 의 마지막 줄과 같은 틈). 즉 99c67c88 이 «개수 세기» 대신 넣은 검증이 올바른 설치에서도 항상 실패.
- 같은 종류(D21): 대상의 `sync-plugins.py` 가 읽는 kit 경로 = `resolve-plugin-order.py`·`plugins/`·`orphan-allow.txt`·`scripts/lib`·`.claude/<sub>` — orphan-allow.txt 만 전파 밖 [확인: `grep 'REPO_ROOT /' sync-plugins.py`]

## 3. 수정 (최소 · 기존 경로 재사용)

- `.claude/scripts/merge-to-target.py` TREES 끝에 `".claude/orphan-allow.txt"` 1줄 (+ 주석 1줄). 단일 파일 TREES 항목은 기존 방식(`walk` :503 R389) 그대로.
- install-to.md·install-to-target.sh 는 바꾸지 않음.

## 4. 역검증·회귀 [확인]

- 새 시험 `.claude/scripts/tests/test_4b7ec129_install_entry_20261222.py` 2건 (TREES 에 허용 목록 포함 · 정본 전파 규칙이 고른 파일만 놓은 임시 대상에서 대상 자신의 `sync-plugins.py --check` 가 `Orphan 없음`·`orphan: 0`)
  - HEAD 판: `2 failed` (`orphan: 18`) → 수정판: `2 passed`
- 실제 /install-to 재실행(새 대상 tD): 수정 전 RC=1 → 수정 후 `orphan: 0` · `=== 설치 완료 (검증 통과) …` · RC=0 · `tD/.claude/orphan-allow.txt` 있음
- 기존 계약 시험(`contract_tests_for(merge-to-target.py)` 32파일 · 내 시험 제외 · `-n 4` · HOME 임시) — 결과는 §6
- 못 본 것: 대상 settings.json 에 고유 키를 미리 넣은 경우의 보존 — 시험 대상 준비 명령이 승인 게이트(보호 설정 파일 덮어쓰기)와 자동 모드에 막혀 실행 안 함 [미확인] (요청 appr-f9bd7d00df13 은 취소 처리). 기존 시험 test_install_continuity_e2e·test_merge_* 가 settings 병합 계약을 다룸.

## 5. 발견 (수정 안 함 · 제안)

1. **시험용 임시 대상도 사용자 홈에 기억 파일을 씀**: 첫 실행(HOME 미변경)에서 merge-to-target 이 `~/.claude/projects/C--Users-…-scratchpad-4b7ec129-tA/memory/{user_style_profile.md, MEMORY.md}` 를 만들었다 [확인: ls]. 등록부(:2821)·로그(`_record_apply` :3527)는 `_is_temp_target` 으로 빼지만 기억 쓰기는 빠지지 않음 → 임시 폴더 시험마다 실제 홈이 쌓임. 지운 것 없음(삭제는 승인 대상) — 그 폴더 1개가 남아 있음.
2. **xdist 에서 test_install_continuity_e2e 10건 오류**: 작업자 폴더명 `popen-gw2` 때문에 기억 경로가 261자 → Windows 260 제한 (`merge-to-target` 가 원인 문구까지 출력). 직렬 실행에서는 통과 — 수정 전·후 같은 10건이라 이번 수정과 무관.
3. kit 자체 `sync-plugins.sh --check` 도 rc=2 — `agent-04-architect.md` 가 4개 plugin 에 내용이 다르게 있어 drift 2 (인벤토리 증거 §5 와 같은 것). 대상에서는 이번 실행 drift 0.

## 6. 기존 계약 시험 전후
