#!/bin/bash
# hook-worker-failure.sh — 워커 실패 시 자동으로 exec_learning JSON에 패턴 기록
#
# 트리거: PostToolUseFailure (Bash), SessionEnd
# 입력: stdin JSON (tool_name, tool_input, tool_response)
# 출력: {"continue": true} + .claude/learning/failure-patterns.json 업데이트

set -euo pipefail

# 12-26 설계 검증 11차 결함 4: 옛 find-python.sh source 제거 — .claude 사본에선 저장소 상위 폴더의 파일을 실행했고 결과 PYTHON 도 쓰는 곳이 없었다 (python 은 아래 HWF_PY 탐침)

# CLAUDE_PROJECT_DIR 가 정본 — 없을 때 pwd 로 빠지면 cd 한 소스 폴더 안에 .claude/ 가 생긴다(10-26 nextjs/src/app/pet)
REPO_ROOT="${CLAUDE_PROJECT_DIR:-$(cd "$(dirname "$0")/../../.." && pwd)}"
LEARNING_DIR="$REPO_ROOT/.claude/learning"
PATTERNS_FILE="$LEARNING_DIR/failure-patterns.json"

mkdir -p "$LEARNING_DIR"

# 12-26 설계 검증 8차 D8: 앞쪽 python 이 깨져 있으면(Windows Store 스텁 등) 기록이 통째로 사라졌다 → on_error 와 같이 PATH 의 후보 전부를 실행해 본다
HWF_PY=""
HWF_CUT=""
HWF_TO=""; command -v timeout >/dev/null 2>&1 && HWF_TO="timeout"
# 21차 #1: 탐침 뒤 python 호출(판정·추출·기록)도 훅 제한 10초 안 — 훅 시작부터 7초까지 남은 시간(최소 1초 · SECONDS 는 정수라 최대 1초 늦게 보이고 bash·시간 제한 여유 1초 → 끝 9초 안)
_hwf_rem() { local r=$((7 - SECONDS)); [ "$r" -lt 1 ] && r=1; echo "$r"; }
# 18차 C4: 후보마다 3초여도 멈추는 후보가 3개면 훅 제한(10초)을 넘겼다 → 탐침 전체 5초 예산 · 남은 예산이 후보 제한
_hwf_t0=$SECONDS
while IFS= read -r _p; do
  _hwf_left=$((5 - (SECONDS - _hwf_t0)))
  [ "$_hwf_left" -le 0 ] && { HWF_CUT=1; break; }   # 20차 #4: 예산이 끝나 뒤 후보를 못 본 것과 python 이 없는 것을 구분
  [ "$_hwf_left" -gt 3 ] && _hwf_left=3
  # 10차 결함 2: 실제로 쓰는 꼴(-X utf8 · json)로 탐침 — `-c ""` 만 통과하는 python2·스텁을 고르면 뒤의 정상 python 을 버리고 조용히 실패
  # 12차 F9: 종료 코드만 보면 아무것도 안 하고 0 으로 끝나는 python 을 골랐다 → 출력까지 대조 · 12차 F2: -I(작업 폴더·사용자 site 를 모듈 경로에서 뺌)
  # 13차 결함 5: 고정 글자 «ok» 대조는 printf ok 만 하는 가짜도 통과 → 매번 다른 수를 계산·JSON 으로 내게 해 대조
  _n=$((RANDOM + 1000))
  # 15차 결함 4: 멈추는 python 이 앞에 있으면 훅 제한(10초)을 넘겼다 → 후보마다 3초 제한
  [ -n "$_p" ] || continue
  _o=$(${HWF_TO:+$HWF_TO $_hwf_left} "$_p" -X utf8 -I -c "import json, sys; sys.stdout.write(json.dumps([$_n * 7]))" 2>/dev/null) && _rc=0 || _rc=$?   # set -e 아래라 실패 대입이 훅을 끝냈다 → 종료 코드만 받는다
  if [ "$_o" = "[$((_n * 7))]" ]; then HWF_PY="$_p"; break; fi
  # 21차 #2: 후보 제한(3초)이 아니라 남은 예산으로 잘린 것이면 «python 없음» 이 아니다 (마지막 후보면 위 break 판정에 안 걸렸다)
  [ "$_rc" = 124 ] && [ "$_hwf_left" -lt 3 ] && HWF_CUT=1
done <<EOF_PY
$(type -aP python python3 py 2>/dev/null)
EOF_PY
# 입력 파싱
INPUT=$(cat)
if [ -z "$HWF_PY" ]; then
  # 10차 결함 3: 워커 명령일 때만 «기록 안 됨» 을 알린다 (워커 아닌 실패에 거짓 알림 X)
  # 11차 결함 1: 입력 전체가 아니라 "command" 값만 본다 — 오류 본문에 워커 이름이 있어도 명령이 워커가 아니면 조용히 (python 경로 판정과 같게)
  # 12차 F10: 입력 전체의 첫 "command" 가 아니라 tool_input 안의 command 만 (tool_response.command 오인 X)
  HWF_CMD=""
  # 13차 결함 4: tool_input 안 1단계 "command" 값만 (중괄호·중첩 객체가 있어도)
  # 14차 결함 3: bash 글자 단위 훑기(${s:i:1})는 입력 길이의 제곱 시간(40KB 14초 > 훅 10초) → grep 으로 문자열·구조 기호 토큰만 한 번에 뽑는다(선형)
  # 15차 결함 2 보완: grep 토큰화는 잘린 조각의 닫히지 않은 문자열을 따옴표마다 끝까지 다시 훑어(제곱 · 5MB 오류 본문 90초+)
  #   → awk 로 한 번만 훑는다 (LC_ALL=C 바이트 단위 · 문자열은 시작 위치만 기억해 substr 1회 = 선형)
  #   tool_input 첫 객체의 1단계 키 "command" 값(같은 키 두 번이면 마지막 = json 과 같음 · 키 글자를 \u0061 꼴로 쓴 키 포함)
  # 18차 C1: 키 이스케이프를 «comm\u0061nd» 한 꼴만 알아봐 \u0063ommand·comman\u0064 에서 json 과 판정이 갈렸다 → 키를 풀어 비교
  HWF_CMD=$(printf '%s' "$INPUT" | LC_ALL=C awk -v RS='\001' '
    function unesc(k,   o, j) {
      if (length(k) > 64 || index(k, "\\") == 0) return k
      o = ""
      for (j = 1; j <= length(k); j++) {
        if (substr(k, j, 6) ~ /^\\u00[2-7][0-9a-fA-F]$/) { o = o HX[tolower(substr(k, j + 4, 2))]; j += 5 }
        else o = o substr(k, j, 1)
      }
      return o
    }
    BEGIN { for (q = 32; q <= 127; q++) HX[sprintf("%02x", q)] = sprintf("%c", q) }   # 20차 #1: 정규식이 \u007f 도 받으니 표도 127 까지 (빈 글자로 풀려 command\u007f 가 command 가 됐다)
    {
      s = $0; n = length(s); p = index(s, "\"tool_input\""); if (!p) exit
      i = p + 12
      while (i <= n && substr(s, i, 1) ~ /[ \t\r\n:]/) i++
      if (substr(s, i, 1) != "{") exit
      d = 0; ins = 0; st = 0; key = ""; col = 0; have = 0; cmd = ""
      for (; i <= n; i++) {
        c = substr(s, i, 1)
        if (ins) {
          if (c == "\\") { i++; continue }
          if (c == "\"") {
            ins = 0; v = substr(s, st, i - st)
            if (d == 1) { if (col) { if (unesc(key) == "command") { cmd = v; have = 1 }; col = 0 } else key = v }
          }
          continue
        }
        if (c == "\"") { ins = 1; st = i + 1; continue }
        if (c == "{" || c == "[") { d++; col = 0; continue }
        if (c == "}" || c == "]") { d--; if (d <= 0) break; continue }
        if (c == ":") { if (d == 1) col = 1; continue }
        if (c == ",") { col = 0; continue }
      }
      if (have) printf "%s", cmd
    }' 2>/dev/null)
  # 14차 결함 9: JSON 이스케이프 \u00XX(인쇄 가능 ASCII)·\/ 를 풀어 python 경로와 같은 판정 (\u0063odex-auto = codex-auto)
  # 15차 결함 1: 한 번에 하나씩 풀어 이스케이프 수의 제곱(×20000 41초) → 같은 이스케이프를 한꺼번에 바꿔 반복은 종류 수(최대 96)만
  # 15차 결함 3: \\(역슬래시 자체)를 먼저 따로 두어 \\u0063 이 두 번 풀리지 않게 (python 경로와 같은 판정)
  HWF_CMD="${HWF_CMD//\\\\/$'\001'}"
  while [[ "$HWF_CMD" =~ \\u00([2-7][0-9a-fA-F]) ]]; do
    printf -v _ch "\\x${BASH_REMATCH[1]}"
    # 18차 C2: \u005c 를 «\» 로 풀면 다음 반복에서 뒤 글자와 새 이스케이프가 돼 두 번 풀렸다 → 역슬래시 자리표시로
    case "${BASH_REMATCH[1]}" in 5c|5C) _ch=$'\001' ;; esac
    HWF_CMD="${HWF_CMD//"${BASH_REMATCH[0]}"/"$_ch"}"
  done
  HWF_CMD="${HWF_CMD//\\\//\/}"
  HWF_CMD="${HWF_CMD//$'\001'/\\}"
  case "$HWF_CMD" in
    *codex-auto*|*gemini-auto*|*claude-auto*|*orca-dispatch*)
      if [ -n "$HWF_CUT" ]; then echo '{"continue": true, "systemMessage": "[learning] python 확인 시간 초과(멈춘 후보) — 워커 실패 기록 안 됨"}'
      else echo '{"continue": true, "systemMessage": "[learning] 실행 가능한 python 없음 — 워커 실패 기록 안 됨"}'; fi ;;
    *) echo '{"continue": true}' ;;
  esac
  exit 0
fi

# 워커 실패 인지 여부 판단: Bash 도구이고 명령이 codex-auto/gemini-auto/claude-auto 포함
cmd=$(echo "$INPUT" | ${HWF_TO:+$HWF_TO $(_hwf_rem)} "$HWF_PY" -X utf8 -I -c "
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
# 12-26 R375 B14: 명령·오류 원문의 비밀값을 가린 뒤 자른다 (자른 뒤 가리면 경계에 걸친 토큰 앞부분이 남음)
#   가림 모듈(.claude/scripts/lib/redact.py)을 못 불러오면 원문 생략 표시 · Windows python 이 읽도록 경로는 cygpath -m
# 10차 결함 4: 첫 후보를 훅 파일 기준으로 — .claude 사본에서 $SCRIPT_DIR 은 저장소 상위 폴더라 그 아래 다른 판·가짜 redact.py 를 먼저 불렀다
#   후보: 훅 옆 ../scripts/lib(.claude/hooks 사본) → 훅 기준 킷 최상위(plugins/<p>/hooks 원본) · 둘 다 없으면 원문 생략
# 11차 결함 2: 작업 저장소(CLAUDE_PROJECT_DIR = 다른 저장소일 수 있음) 후보 제거 · 아래 python 은 파일 경로로만 불러온다(cwd·site-packages 의 같은 이름 모듈 X)
HWF_HOOKDIR="$(cd "$(dirname "$0")" && pwd)"
# 12차 F1: 사본마다 후보는 하나 — .claude/hooks 사본 = ../scripts/lib · plugins/<p>/hooks 원본 = ../../../.claude/scripts/lib
#   (.claude 사본에 대체 후보를 두면 그 경로가 저장소 상위 폴더라 바깥 모듈을 실행했다) · 없으면 원문 생략
if [ "$(basename "$(dirname "$HWF_HOOKDIR")")" = ".claude" ]; then
  HWF_LIBDIR="$HWF_HOOKDIR/../scripts/lib"
else
  HWF_LIBDIR="$HWF_HOOKDIR/../../../.claude/scripts/lib"
fi
if command -v cygpath >/dev/null 2>&1; then HWF_LIBDIR="$(cygpath -m "$HWF_LIBDIR")"; fi
export HWF_LIBDIR
fail_data=$(echo "$INPUT" | ${HWF_TO:+$HWF_TO $(_hwf_rem)} "$HWF_PY" -X utf8 -I -c "
import json, sys, datetime
try:
    data = json.load(sys.stdin)
    # 공식 PostToolUseFailure 입력 = 최상위 error·tool_use_id·is_interrupt (code.claude.com/docs/en/hooks#posttoolusefailure-input · 12-22 확인)
    #   종전엔 tool_response.stderr/exit_code 만 읽어 실제 실패가 exit_code 0·빈 stderr 로 기록됨 (R375 FAILURE-LEARNING 재현)
    #   옛 형태(tool_response) 는 호환으로 계속 읽음 · 종료 코드를 못 찾으면 None (0 = 성공으로 오기록 X)
    import re as _re, os as _os
    try:
        import importlib.util as _ilu
        _rp = _os.path.join(_os.environ.get('HWF_LIBDIR', ''), 'redact.py')
        if not _os.path.isfile(_rp):
            raise ImportError(_rp)
        _sp = _ilu.spec_from_file_location('hwf_redact', _rp)
        _rm = _ilu.module_from_spec(_sp)
        _sp.loader.exec_module(_rm)
        _mask = _rm.mask
    except Exception:
        _mask = None
    def _clean(v, n):
        v = v if isinstance(v, str) else ''
        if not v:
            return ''
        if _mask is None:
            return '[비밀값 가림 모듈 불러오기 실패 · 원문 생략]'
        return _mask(v[:n + 3072])[:n]   # 12-26 설계 검증 4차 D6·5차 D7: 가림 정규식이 긴 본문에서 제곱으로 느려짐(64KB 15초) → 자를 n + 여유 3KB 까지만 가림 (경계 비밀값은 여유 안에서 가려짐)
    cmd = _clean(data.get('tool_input', {}).get('command', ''), 500)
    resp = data.get('tool_response') if isinstance(data.get('tool_response'), dict) else {}
    err = data.get('error')
    err = err if isinstance(err, str) else ''
    stderr = _clean(err or str(resp.get('stderr') or ''), 1000)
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

  # 20차 #3: 탐침(최대 5초)과 잠금 대기(6초)를 따로 세어 훅 제한 10초를 넘겼다 → 잠금 대기 = 훅 시작부터 8초까지 남은 시간 (최소 1초)
  #   21차 #1: 기록 python 도 남은 시간으로 제한 (잠금 대기는 그보다 1초 짧게 · 잘리면 저장 실패로 알림 · 결과 파일은 임시 이름→교체라 반쯤 쓴 파일 없음)
  _hwf_lk=$(_hwf_rem); _hwf_wt=$_hwf_lk; _hwf_lk=$((_hwf_lk - 1)); [ "$_hwf_lk" -lt 1 ] && _hwf_lk=1
  HWF_LOCK_SEC="$_hwf_lk" ${HWF_TO:+$HWF_TO $_hwf_wt} "$HWF_PY" -X utf8 -I - "$PATTERNS_FILE" "$fail_data" <<'PYEOF'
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
deadline = time.monotonic() + min(6.0, max(1.0, float(os.environ.get("HWF_LOCK_SEC") or 6)))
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
