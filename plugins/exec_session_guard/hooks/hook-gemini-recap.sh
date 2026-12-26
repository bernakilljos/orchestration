#!/bin/bash
# hook-gemini-recap.sh — SessionEnd 시 Gemini 에게 요약 위임
#
# 트리거: SessionEnd (async, non-blocking)
# 조건: gemini-a 가용 + 세션 로그 존재
# 결과: .claude/state/recap.jsonl append
#
# 주의: Gemini 워커 없으면 조용히 skip (Claude 대행 금지)

set -uo pipefail

# CLAUDE_PROJECT_DIR 가 정본 — 없을 때 pwd 로 빠지면 cd 한 소스 폴더 안에 .claude/ 가 생긴다(10-26 nextjs/src/app/pet)
REPO_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"
STATE_DIR="$REPO_ROOT/.claude/state"
RECAP="$STATE_DIR/recap.jsonl"
mkdir -p "$STATE_DIR"

# stdin 파싱 (session_id 등)
INPUT=$(cat 2>/dev/null || echo '{}')
session_id=$(echo "$INPUT" | python -c "
import json, sys
try:
  sys.stdout.reconfigure(encoding='utf-8')
  sys.stdin.reconfigure(encoding='utf-8')
except: pass
try:
  d = json.load(sys.stdin)
  print(d.get('session_id', 'unknown'))
except: print('unknown')
" 2>/dev/null || echo "unknown")

# 66차: 강제 종료로 남은 .part 를 지우는 곳이 없었다 (cleanup 은 tasks 폴더 제외) → 60분 지난 것만 정리
# 67차 L3: gemini 없음·quota 조기 종료보다 뒤에 있어 그 경우엔 영영 남았다 → 맨 앞에서 정리
find "$REPO_ROOT/.claude/tasks" -maxdepth 1 -name 'recap-*.md.part' -mmin +60 -exec rm -f {} + 2>/dev/null

# Gemini 가용성 체크
if ! command -v gemini-a >/dev/null 2>&1 && ! command -v gemini-auto >/dev/null 2>&1; then
  # Gemini 없음 -> skip (Claude 대행 금지)
  echo '{"continue": true}'
  exit 0
fi

# Quota 체크
if [ -f "$STATE_DIR/gemini-quota-exceeded" ]; then
  echo '{"continue": true}'
  exit 0
fi

# 비동기 요약 태스크 생성
ts=$(date -u +%Y%m%d-%H%M%S)
# 66차: 같은 초에 두 세션이 끝나면 같은 이름을 써 한쪽이 말없이 빠졌다 → 이름에 프로세스 번호
TASK_FILE="$REPO_ROOT/.claude/tasks/recap-$ts-$$.md"
mkdir -p "$(dirname "$TASK_FILE")"

# 64차 S-1: SessionEnd 10초 한도에 끊기면 반쪽 작업 지시서가 워커가 집는 이름으로 남았다 → .part 로 다 쓴 뒤 이름 바꿈
cat > "$TASK_FILE.part" <<EOF
---
role: gemini
type: recap
session_id: $session_id
format: detailed
output: $RECAP
created: $(date -u +%Y-%m-%dT%H:%M:%SZ)
---

# 세션 요약 요청

**대상**: 세션 $session_id 의 주요 활동-결정-결과
**형식**: 10~15줄 (detailed)
**저장**: \`$RECAP\` 에 JSON Lines 1줄 append:
\`\`\`json
{"ts":"...","session":"$session_id","type":"session_end","summary":"...","key_actions":[...],"commits":[...]}
\`\`\`

**추출 대상**:
- 주요 변경 파일
- 커밋 메시지 (git log)
- 사용자 요구 사항 핵심
- 미해결 사항

Claude 대행 금지. Gemini 가 직접 작성.
EOF
if [ $? -ne 0 ] || ! mv -f "$TASK_FILE.part" "$TASK_FILE" 2>/dev/null; then
  rm -f "$TASK_FILE.part" 2>/dev/null
  echo '{"continue": true}'
  exit 0
fi

# 비동기 실행 (hook timeout 이슈 회피)
if command -v orca-dispatch >/dev/null 2>&1; then
  orca-dispatch "$TASK_FILE" gemini >/dev/null 2>&1 &
fi

echo '{"continue": true, "systemMessage": "[recap] Gemini 요약 태스크 투입됨"}'
