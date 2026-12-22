#!/usr/bin/env bash
# verify-subagent-confidence.sh — SubagentStop
# Subagent 결과에서 confidence ≤ 4 인데 PASS 찍힌 케이스 감지 (failure-mode.md § Failure mode)
set -e

PROJECT_ROOT="${CLAUDE_PROJECT_DIR:-$PWD}"
LOG_DIR="${PROJECT_ROOT}/.claude/logs"
mkdir -p "$LOG_DIR"
LOG="${LOG_DIR}/subagent-confidence.log"

# Sub-project guard
[ -d "${PROJECT_ROOT}/plugins" ] || exit 0

INPUT=$(cat 2>/dev/null || echo "")
[ -z "$INPUT" ] && exit 0

# subagent 마지막 보고 추출 — 12-22: 실제 SubagentStop 입력엔 result/output/response 필드가 없다(subagent-last-payload.json 실측)
#   → agent_transcript_path 의 마지막 assistant 글을 읽는다 (옛 필드는 있으면 우선 · 호환)
PY=$(command -v python || command -v python3 || echo "")
[ -z "$PY" ] && exit 0
PARSED=$(printf '%s' "$INPUT" | "$PY" -X utf8 -c '
import json, sys
try:
    d = json.loads(sys.stdin.read() or "{}")
except Exception:
    d = {}
# 12-22 a14ab928: 공식 SubagentStop 입력 = last_assistant_message (code.claude.com/docs/en/hooks · 설치본 2.1.354 입력 실측) —
#   대화 기록 파일이 없는 에이전트(16:35 실측 a27ec3ca…)도 검사 · 없을 때만 옛 필드 → 대화 기록 순
out = d.get("last_assistant_message") or d.get("result") or d.get("output") or d.get("response") or ""
out = out if isinstance(out, str) else ""
tp = d.get("agent_transcript_path") or ""
# a14ab928 실측(17:06 agent a85edbb3…): 최종 보고는 글이 아니라 SubagentHandback 도구 호출 입력(message)으로 나간다 — 마지막 «글» 은
#   그 앞의 진행 문장이라 그것만 읽으면 실제 보고를 놓친다 → 대화 기록의 마지막 assistant 항목이 그 도구 호출이면 그 message 가 보고
hand, last_text = "", ""
if tp:
    try:
        with open(tp, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-400:]
        for ln in reversed(lines):
            try:
                o = json.loads(ln)
            except Exception:
                continue
            m = o.get("message") or {}
            if not isinstance(m, dict) or m.get("role") != "assistant":
                continue
            c = m.get("content")
            items = [x for x in (c or []) if isinstance(x, dict)] if not isinstance(c, str) else []
            hb = [x for x in items if x.get("type") == "tool_use" and x.get("name") == "SubagentHandback"]
            if hb and isinstance(hb[-1].get("input"), dict) and str(hb[-1]["input"].get("message") or "").strip():
                hand = str(hb[-1]["input"]["message"])
                break
            txt = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in items if x.get("type") == "text")
            if txt.strip():
                last_text = txt
                break
    except OSError:
        pass
out = hand or out or last_text
print(json.dumps({"id": d.get("agent_id") or d.get("id") or "unknown", "active": bool(d.get("stop_hook_active")), "out": out}, ensure_ascii=False))
' 2>/dev/null)
OUTPUT=$(printf '%s' "$PARSED" | "$PY" -X utf8 -c 'import json,sys; print(json.loads(sys.stdin.read() or "{}").get("out",""))' 2>/dev/null)
AGENT_ID=$(printf '%s' "$PARSED" | "$PY" -X utf8 -c 'import json,sys; print(json.loads(sys.stdin.read() or "{}").get("id","unknown"))' 2>/dev/null)
STOP_ACTIVE=$(printf '%s' "$PARSED" | "$PY" -X utf8 -c 'import json,sys; print(1 if json.loads(sys.stdin.read() or "{}").get("active") else 0)' 2>/dev/null)

[ -z "$OUTPUT" ] && exit 0

# 12-22 (사용자 «할 수 있는 걸 안 하고 미확인이라 함»): 실패를 «원인 미확인·추정·부하 탓» 으로 보고하면서 다시 돌린 흔적이 없으면
#   1회 종료 차단 → 그 에이전트가 지금 단독 재현·오류 원문 확보 후 다시 보고 (stop_hook_active 면 통과 = 무한 반복 X)
#   a14ab928: 판정 정본 = lib/real_repair_chain.unproven_failure (Stop 원장 검사와 공용 · 부정문 «재실행은 하지 않았습니다» 는 흔적 아님 ·
#   시험 종류 무관) · 기록 = subagent-confidence.log + 요청 추적(trace.py emit · 추적번호 있을 때)
LIB="$(cd "$(dirname "$0")/../scripts/lib" 2>/dev/null && pwd || echo "")"
if [ "$STOP_ACTIVE" != "1" ] && [ -n "$LIB" ] && [ -f "$LIB/real_repair_chain.py" ]; then
  VERDICT=$(printf '%s' "$OUTPUT" | "$PY" -X utf8 "$LIB/real_repair_chain.py" unproven 2>/dev/null || echo "")
  if printf '%s' "$VERDICT" | grep -q '"unproven": true'; then
    echo "[$(date +%F_%T)] [UNPROVEN] 실패 원인 추정만 · 재실행 흔적 없음 (agent=$AGENT_ID)" >> "$LOG"
    "$PY" -X utf8 "$LIB/trace.py" emit "{\"kind\": \"subagent\", \"step\": \"unproven-failure\", \"status\": \"fail\", \"error\": \"실패 원인 추정만 · 재실행 흔적 없음\", \"evidence\": \"agent:$AGENT_ID\"}" >/dev/null 2>&1 || true
    "$PY" -X utf8 -c 'import json; print(json.dumps({"decision": "block", "reason": "실패를 원인 미확인·추정으로만 보고했습니다 — 끝내기 전에 지금 그 시험(또는 명령)만 단독으로 다시 돌려 재현 여부를 판정하세요: python .claude/scripts/lib/real_repair_chain.py repro <작업 폴더> \"<실패한 명령>\" 3 <처음 rc> (시험 종류 무관 · 판정 NORMAL/TRANSIENT/DETERMINISTIC/ENVIRONMENT/UNKNOWN · 오류 원문은 출력의 raw_path · 브라우저·화면이면 Playwright 로 직접 띄워 스크린샷·console 확인). 판정과 rc 목록·원문 경로를 적고, HELD_* 가 나오면 다시 돌리지 말고 재개 조건(next)을 적은 뒤 끝내세요."}, ensure_ascii=False))'
    exit 0
  fi
fi

# confidence 추출 (다양한 패턴)
CONFIDENCE=$(echo "$OUTPUT" | grep -oiE 'confidence[^0-9]{0,5}([0-9]+)' | head -1 | grep -oE '[0-9]+' | head -1)
[ -z "$CONFIDENCE" ] && CONFIDENCE=$(echo "$OUTPUT" | grep -oiE '신뢰도[^0-9]{0,5}([0-9]+)' | head -1 | grep -oE '[0-9]+' | head -1)
[ -z "$CONFIDENCE" ] && exit 0

# PASS 라벨 감지
PASS_SIGN=0
# 12-22: [OK] 문자 집합(O·K 한 글자) → 문자 그대로 · a14ab928: 주석이 줄 끝 `&& PASS_SIGN=1` 을 먹어 경고가 안 나던 것 (PASS 없는 보고는 set -e 로 rc 1)
if echo "$OUTPUT" | grep -qiE '\bPASS\b|통과|\[OK\]'; then PASS_SIGN=1; fi

# Safety 점수 추출 (있으면)
SAFETY=$(echo "$OUTPUT" | grep -oiE 'safety[^0-9]{0,5}([0-9]+)' | head -1 | grep -oE '[0-9]+' | head -1)

echo "[$(date +%F_%T)] agent=$AGENT_ID confidence=$CONFIDENCE pass=$PASS_SIGN safety=${SAFETY:-na}" >> "$LOG"

# 위반 2종 — a14ab928 #11: 둘 다 걸리면 JSON 2개가 이어 출력돼 훅 출력 파싱 실패(Extra data) → 문구를 모아 JSON 1개로
WARN=""
# 위반: confidence ≤ 4 AND PASS = 허위 PASS
if [ "$CONFIDENCE" -le 4 ] && [ "$PASS_SIGN" = "1" ]; then
  echo "[VIOLATION] confidence=$CONFIDENCE 인데 PASS 찍음 (agent=$AGENT_ID)" >> "$LOG"
  WARN="[WARN] Subagent confidence=$CONFIDENCE 인데 PASS 라벨. failure-mode.md § Failure mode 위반 가능. 재검토 필요."
fi

# Safety ≤ 7 이면 FAIL 강제 (failure-mode.md § PASS/FAIL 룰)
if [ -n "$SAFETY" ] && [ "$SAFETY" -le 7 ] && [ "$PASS_SIGN" = "1" ]; then
  echo "[VIOLATION] safety=$SAFETY 인데 PASS (agent=$AGENT_ID)" >> "$LOG"
  WARN="${WARN:+$WARN }[WARN] Subagent safety=$SAFETY (≤7) 인데 PASS. failure-mode.md § PASS 자격 미달."
fi

if [ -n "$WARN" ]; then
  printf '{\n  "systemMessage": "%s"\n}\n' "$WARN"
fi

exit 0
