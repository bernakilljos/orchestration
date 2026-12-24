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
import hashlib, json, os, re, sys, time
path = sys.argv[1]
entry = json.loads(sys.argv[2])
WORKERS = ("codex-auto", "gemini-auto", "claude-auto", "orca-dispatch")

# 12-23 R375 168e836f «오류 학습 소비자»: 기록(failures[])이 /recall·/learn·/summarize 가 읽는 patterns[] 로 이어지지 않던 것.
#   실패 원문은 failures[] 에 그대로 두고 · 같은 파일의 patterns[] 에 정규화 후보(같은 워커·종료 코드·오류 첫 줄 = 한 후보 · count 누적)를 올린다.
#   새 저장소 없음 · 사람이 /learn 으로 쓴 patterns[] 항목은 건드리지 않음 · 옛 목록 형식(파일 전체가 배열)은 patterns[] 로 그대로 보존.
def signature(e):
    cmd = str(e.get("command") or "")
    worker = next((k for k in WORKERS if k in cmd), "worker")
    lines = [l.strip() for l in str(e.get("stderr_snippet") or "").splitlines()]
    lines = [l for l in lines if l and not re.match(r"Exit code -?\d+$", l)]
    first = lines[0][:200] if lines else ""
    norm = re.sub(r"\s+", " ", re.sub(r"0x[0-9a-f]+|\d+", "#", first.lower()))[:160]
    return worker, e.get("exit_code"), first, norm

def upsert(patterns, e):
    worker, code, first, norm = signature(e)
    sig = f"{worker}|{code}|{norm}"
    pid = "FP-AUTO-" + hashlib.sha256(sig.encode("utf-8")).hexdigest()[:8]
    day = str(e.get("ts") or "")[:10]
    for p in patterns:
        if isinstance(p, dict) and p.get("id") == pid:
            p["count"] = int(p.get("count") or 0) + 1
            p["last_seen"] = e.get("ts") or ""
            return pid
    patterns.append({
        "id": pid, "category": "워커 실패(자동 후보)",
        "trigger": f"{worker} 실행 실패 (종료 코드 {'모름' if code is None else code})",
        "symptom": first or "(오류 본문 없음)", "root_cause": "",
        "fix": "미확정 — 자동 기록 후보 (원인·해결은 /learn 으로 확정)", "prevention": "",
        "date": day, "last_seen": e.get("ts") or "", "count": 1,
        "source": "hook-worker-failure", "status": "candidate", "signature": sig,
    })
    return pid

# 동시 기록: 읽고-고치고-쓰기를 잠금 파일로 직렬화 (잠금 없이 둘이 겹치면 한쪽 기록이 사라짐) · 훅 제한 10초 안에서만 기다림
lock = path + ".lock"
deadline = time.monotonic() + 6
fd = None
while fd is None:
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except OSError:
        try:
            if time.time() - os.path.getmtime(lock) > 30:   # 죽은 프로세스가 남긴 잠금
                os.remove(lock)
                continue
        except OSError:
            pass
        if time.monotonic() > deadline:
            sys.exit(3)                                     # 잠금 못 얻음 = 저장 실패 (기록됨으로 알리지 않음)
        time.sleep(0.05)
try:
    os.close(fd)
    with open(path, "r", encoding="utf-8") as f:
        raw = f.read()
    # 읽기·해석 실패는 그대로 실패 (종전: 빈 구조로 덮어써 기존 patterns 를 지울 수 있었음)
    data = json.loads(raw) if raw.strip() else {}
    if isinstance(data, list):                              # 옛 목록 형식 = 패턴 목록 → 내용 그대로 patterns[] 로
        data = {"patterns": data}
    if not isinstance(data, dict):
        sys.exit(4)
    if not isinstance(data.get("failures"), list):
        data["failures"] = []
    if not isinstance(data.get("patterns"), list):
        data["patterns"] = []
    tid = entry.get("tool_use_id") or ""
    dup = bool(tid) and any(isinstance(x, dict) and x.get("tool_use_id") == tid for x in data["failures"])
    if not dup:                                             # 같은 도구 호출이 두 번 전달돼도 한 번만
        data["failures"].append(entry)
    data["failures"] = data["failures"][-100:]              # 최근 100개만 유지
    for x in data["failures"]:                              # 후보로 아직 안 올린 기록(이전 판이 쓴 것 포함)만 정규화
        if isinstance(x, dict) and not x.get("pattern_id") and not x.get("is_interrupt"):
            x["pattern_id"] = upsert(data["patterns"], x)
    tmp = f"{path}.tmp.{os.getpid()}"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        for i in range(20):                                 # Windows: 다른 프로세스가 읽는 순간엔 교체가 잠깐 거부됨
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if i == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
finally:
    try:
        os.remove(lock)
    except OSError:
        pass
PYEOF
} 2>/dev/null && saved=1 || true

# 12-22: 저장 실패를 «기록됨» 으로 알리지 않음 (R375 FAILURE-LEARNING «저장 실패는 기록 성공 주장 금지»)
if [ "$saved" = "1" ]; then
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 기록됨"}'
else
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 저장 실패 — 기록 안 됨"}'
fi
