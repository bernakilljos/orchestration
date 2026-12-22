#!/bin/bash
# hook-worker-failure.sh — 워커 실패 시 자동으로 exec_learning JSON에 패턴 기록
#
# 트리거: PostToolUseFailure (Bash), SessionEnd
# 입력: stdin JSON (tool_name, tool_input, tool_response)
# 출력: {"continue": true} + .claude/learning/failure-patterns.json 업데이트

set -euo pipefail

# Windows Store python.exe 스텁 회피
SCRIPT_DIR="$(cd "$(dirname "$0")/../../.." && pwd)"
source "$SCRIPT_DIR/.claude/hooks/find-python.sh" 2>/dev/null || PYTHON=""

# CLAUDE_PROJECT_DIR 가 정본 — 없을 때 pwd 로 빠지면 cd 한 소스 폴더 안에 .claude/ 가 생긴다(10-26 nextjs/src/app/pet)
REPO_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"
LEARNING_DIR="$REPO_ROOT/.claude/learning"
PATTERNS_FILE="$LEARNING_DIR/failure-patterns.json"

mkdir -p "$LEARNING_DIR"

# 입력 파싱
INPUT=$(cat)

# 워커 실패 인지 여부 판단: Bash 도구이고 명령이 codex-auto/gemini-auto/claude-auto 포함
cmd=$(echo "$INPUT" | python -X utf8 -c "
import json, sys
try:
    data = json.load(sys.stdin)
    cmd = data.get('tool_input', {}).get('command', '')
    print(cmd)
except Exception:
    pass
" 2>/dev/null || true)

is_worker=false
for keyword in "codex-auto" "gemini-auto" "claude-auto" "orca-dispatch"; do
  if echo "$cmd" | grep -q "$keyword"; then
    is_worker=true
    break
  fi
done

if [ "$is_worker" != "true" ]; then
  # 워커 관련 아님 — 통과
  echo '{"continue": true}'
  exit 0
fi

# 실패 정보 추출
fail_data=$(echo "$INPUT" | python -X utf8 -c "
import json, sys, datetime
try:
    data = json.load(sys.stdin)
    cmd = data.get('tool_input', {}).get('command', '')[:500]
    # 공식 PostToolUseFailure 입력 = 최상위 error·tool_use_id·is_interrupt (code.claude.com/docs/en/hooks#posttoolusefailure-input · 12-22 확인)
    #   종전엔 tool_response.stderr/exit_code 만 읽어 실제 실패가 exit_code 0·빈 stderr 로 기록됨 (R375 FAILURE-LEARNING 재현)
    #   옛 형태(tool_response) 는 호환으로 계속 읽음 · 종료 코드를 못 찾으면 None (0 = 성공으로 오기록 X)
    import re as _re
    resp = data.get('tool_response') if isinstance(data.get('tool_response'), dict) else {}
    err = data.get('error')
    err = err if isinstance(err, str) else ''
    stderr = (err or str(resp.get('stderr') or ''))[:1000]
    exit_code = resp.get('exit_code') if isinstance(resp.get('exit_code'), int) else None
    m = _re.match(r'\s*Exit code (-?\d+)', err)
    if m:
        exit_code = int(m.group(1))

    entry = {
        'ts': datetime.datetime.utcnow().isoformat() + 'Z',
        'command': cmd,
        'exit_code': exit_code,
        'stderr_snippet': stderr,
        'session': data.get('session_id', 'unknown'),
        'tool_use_id': data.get('tool_use_id') or '',
        'is_interrupt': bool(data.get('is_interrupt')),
    }
    print(json.dumps(entry, ensure_ascii=False))
except Exception as e:
    pass
" 2>/dev/null || echo "")

if [ -z "$fail_data" ]; then
  echo '{"continue": true}'
  exit 0
fi

# failure-patterns.json 에 append (JSON lines 형식 추가로 유지)
saved=0
{
  if [ ! -f "$PATTERNS_FILE" ]; then
    echo '{"failures": []}' > "$PATTERNS_FILE"
  fi

  ${PYTHON:-python} -X utf8 - "$PATTERNS_FILE" "$fail_data" <<'PYEOF'
import json, sys
path = sys.argv[1]
entry = json.loads(sys.argv[2])
try:
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
except Exception:
    data = {"failures": []}
if "failures" not in data:
    data["failures"] = []
data["failures"].append(entry)
# 최근 100개만 유지
data["failures"] = data["failures"][-100:]
with open(path, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
PYEOF
} 2>/dev/null && saved=1 || true

# 12-22: 저장 실패를 «기록됨» 으로 알리지 않음 (R375 FAILURE-LEARNING «저장 실패는 기록 성공 주장 금지»)
if [ "$saved" = "1" ]; then
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 기록됨"}'
else
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 저장 실패 — 기록 안 됨"}'
fi
