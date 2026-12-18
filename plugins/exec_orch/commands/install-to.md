---
description: "다른 프로젝트에 orchestration_v1 install — /install-to C:\\pjt\\target"
allowed-tools: Bash(cp:*), Bash(mkdir:*), Bash(python:*), Bash(bash:*), Read, Write, Glob, Grep
---

# /install-to — 다른 프로젝트에 orchestration_v1 설치

## 사용법
```text
/install-to <target_path>
```

예시:
```text
/install-to C:\pjt\calc
/install-to C:\lottoclaude
/install-to /home/user/myproject
```

## 동작 (2026-12-18 · 정본 = `.claude/scripts/merge-to-target.py`)
1. `<target_path>` 존재 확인 (없으면 생성)
2. 미리보기: `merge-to-target.py <target>` — 추가·교체·보존 판정을 먼저 본다
3. 적용: `merge-to-target.py <target> --apply` — kit 인프라(plugins·rules·hooks·scripts·commands·skills·agents·config)를 **병합**
   - 같은 내용 = 건너뜀 · 옛 kit 사본 = 교체(백업) · 대상에서 고친 파일 = 보존
   - `settings.json` 은 덮지 않고 병합 (hook 합집합 · 없는 키만 추가 · statusLine 은 정본 wrapper 로)
4. `.env.example → .env` (없을 때만)
5. `init-state-db.py` 실행 — 종료 코드가 0 이 아니면 **실패로 보고** (stderr 숨기지 않음)
6. 검증: 각 단계 종료 코드 + 대상에서 `sync-plugins.sh --check` (개수 세기로 판정하지 않는다)

## 규칙
- **대상 고유 자산을 kit 것으로 덮지 않는다**: `.claude/state/`(DB·큐·원장) · `.claude/context-cache/` · `settings.json` · `CLAUDE.md`(대상에서 고친 경우) · `.env`
  - 종전 스크립트는 kit 의 `state/`·`context-cache/` 를 통째 복사하고 `settings.json` 을 덮었다 → 대상 DB·세션 기록·권한 설정이 kit 것으로 바뀜
- **워커 자동 시작 플래그(`orca-enabled`)를 만들지 않는다** — 새 설치 기본은 꺼짐 (12-11 결정 · 필요하면 `/orcauto-start`)
- 실패를 숨기지 않는다: `2>/dev/null` 로 오류를 버리지 않고, 한 단계라도 0 이 아니면 «설치 실패(단계·코드)» 로 보고
- 하드코딩 경로 금지 (동적 검색) · Windows + Linux/Mac 둘 다 동작
- 백업은 `merge-to-target.py` 가 교체되는 파일만 `<target>/.claude/backups/kit-merge-<ts>/` 에 남긴다

## 실행 스크립트 (Claude가 직접 실행)
```bash
set -u
TARGET="$1"
SOURCE="$(pwd)"  # orchestration_v1
FAIL=""
step() { local name="$1"; shift; "$@"; local rc=$?; [ "$rc" -eq 0 ] || FAIL="$FAIL $name(rc=$rc)"; return $rc; }

mkdir -p "$TARGET" || { echo "설치 실패: 대상 폴더를 만들 수 없음 — $TARGET"; exit 2; }

# 1) 미리보기 → 2) 적용 (병합 · 대상 고유 파일 보존)
step preview python -X utf8 "$SOURCE/.claude/scripts/merge-to-target.py" "$TARGET" \
  && step apply python -X utf8 "$SOURCE/.claude/scripts/merge-to-target.py" "$TARGET" --apply

# 3) .env (없을 때만)
if [ ! -f "$TARGET/.env" ] && [ -f "$SOURCE/.env.example" ]; then step env cp "$SOURCE/.env.example" "$TARGET/.env"; fi

# 4) 대상 DB 초기화 (대상 자신의 DB · kit DB 복사 아님) — 적용이 성공했을 때만
if [ -z "$FAIL" ]; then
  ( cd "$TARGET" && python -X utf8 .claude/scripts/init-state-db.py ); rc=$?
  [ "$rc" -eq 0 ] || FAIL="$FAIL init-state-db(rc=$rc)"
fi

# 5) 검증 (종료 코드 기준)
if [ -z "$FAIL" ]; then
  ( cd "$TARGET" && bash .claude/scripts/sync-plugins.sh --check ); rc=$?
  [ "$rc" -eq 0 ] || FAIL="$FAIL sync-check(rc=$rc)"
fi

if [ -n "$FAIL" ]; then echo "=== 설치 실패:$FAIL ==="; exit 1; fi
echo "=== 설치 완료 (검증 통과) — 워커 자동 시작은 꺼짐 · 필요하면 /orcauto-start ==="
```
