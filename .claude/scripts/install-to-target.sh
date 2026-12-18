#!/bin/bash
# install-to-target.sh — 이 킷을 다른 프로젝트에 적용 (구 진입점 · 정본으로 넘김)
#
# 사용법:
#   bash .claude/scripts/install-to-target.sh <TARGET_DIR>            미리보기 (아무것도 안 바꿈)
#   bash .claude/scripts/install-to-target.sh <TARGET_DIR> --apply    적용
#
# 2026-12-18 (R375 7fae0f83 A): 이 스크립트는 직접 복사하지 않고 정본 merge-to-target.py 를 부른다.
#   종전 문제 — plugins/·rules/ 를 지운 뒤 통째 복사(대상 고유 파일 손실) · 복사 실패를 무시하고 «업그레이드 완료» ·
#   고정 훅 2개·고정 확장자만 복사 · statusLine 을 옛 직접 호출(statusline_context.py)로 주입(정본은 statusline-wrapper.sh).
#   정본은 내용 기준 병합(같으면 건너뜀·옛 kit 사본만 교체·대상 수정본 보존)·settings 병합·대상별 잠금·실패 시 되돌림을 한다.
# 종료 코드: merge-to-target.py 의 종료 코드 그대로 · 2 = 사용법/대상 없음/정본·Python 없음

set -uo pipefail

TARGET="${1:-}"
if [ -z "$TARGET" ] || [ ! -d "$TARGET" ]; then
  echo "사용법: $0 <TARGET_DIR> [--apply]"
  echo "오류: '$TARGET' 디렉토리 없음"
  exit 2
fi
shift

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MERGE="$SRC/.claude/scripts/merge-to-target.py"
if [ ! -f "$MERGE" ]; then
  echo "오류: 정본 없음 — $MERGE"
  exit 2
fi
PY=""
for cand in python python3 py; do
  if command -v "$cand" >/dev/null 2>&1; then PY="$cand"; break; fi
done
if [ -z "$PY" ]; then
  echo "오류: Python 없음 — merge-to-target.py 를 실행할 수 없음"
  exit 2
fi

"$PY" -X utf8 "$MERGE" "$TARGET" "$@"
RC=$?
if [ "$RC" -ne 0 ]; then
  echo "=== 적용 실패 (merge-to-target.py rc=$RC) ==="
fi
exit "$RC"
