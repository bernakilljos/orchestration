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
# 21차 #1: 탐침 뒤 python 호출(판정·추출·기록)도 훅 제한 10초 안 — 훅 시작부터 6초까지 남은 시간(최소 1초)
#   23차 #5: 7초 기준은 호출마다 최소 1초 보장이 겹쳐 실측 9.72초(«9초 안» 주석과 다름) → 6초 · SECONDS 는 정수라 최대 1초 늦게 보임
# 12-27 b31 게이트: 동시 기록 시험이 전체 회귀 부하에서만 6초 예산을 넘겨 «기록 안 됨» 으로 떨어짐(HEAD 판도 같음) → 시험 전용 덮어쓰기
#   HWF_BUDGET_SEC = 정수 1~120 일 때만 · 그 밖(빈 값·문자·범위 밖) = 운영 값 6 (훅 제한 10초 안) · 운영 설정에는 두지 않음
#   125차 A: 앞자리 0(08·09)은 8진수로 읽혀 산술 오류 → 운영 값
_hwf_budget=6; case "${HWF_BUDGET_SEC:-}" in ""|*[!0-9]*|0*|[0-9][0-9][0-9][0-9]*) ;; *) [ "$HWF_BUDGET_SEC" -ge 1 ] && [ "$HWF_BUDGET_SEC" -le 120 ] && _hwf_budget=$HWF_BUDGET_SEC ;; esac
_hwf_rem() { local r=$((_hwf_budget - SECONDS)); [ "$r" -lt 1 ] && r=1; echo "$r"; }
# 23차 #1·#2: 판정·추출 python 이 남은 시간에 잘리면 워커 실패를 알림 없이 버렸다 → 시간 초과라고 알린다
#   25차 #4: 추출 단계는 이미 워커로 판정된 뒤라 «확인 못 함» 은 사실과 다름 → 뒷말을 단계별로
_hwf_timeout_msg() { echo "{\"continue\": true, \"systemMessage\": \"[learning] python $1 시간 초과 — $2\"}"; }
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
# 26차 #1: tool_input 의 command 만 뽑는 awk 판정 (python 없음·판정 시간 초과 두 경로 공용)
_hwf_awk_cmd() {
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
    }' 2>/dev/null) || true   # 28차 D3: 원시 \x01 에서 awk 가 먼저 끝나면 printf 가 SIGPIPE(141) → 훅이 출력 없이 끝났다
  # 14차 결함 9: JSON 이스케이프 \u00XX(인쇄 가능 ASCII)·\/ 를 풀어 python 경로와 같은 판정 (\u0063odex-auto = codex-auto)
  # 15차 결함 1: 한 번에 하나씩 풀어 이스케이프 수의 제곱(×20000 41초) → 같은 이스케이프를 한꺼번에 바꿔 반복은 종류 수(최대 96)만
  # 15차 결함 3: \\(역슬래시 자체)를 먼저 따로 두어 \\u0063 이 두 번 풀리지 않게 (python 경로와 같은 판정)
  # 28차 D1: 역슬래시가 많은 큰 명령(200KB↑)에서 아래 bash 치환이 제곱 시간이라 판정 시간 초과 뒤 훅이 10초를 넘었다
  #   → 64KB 넘는 명령은 이스케이프를 풀지 않고 원문 그대로 판정 (\u0063odex-auto 같은 꼴은 놓칠 수 있음 · 시간 예산 우선)
  [ "${#HWF_CMD}" -gt 65536 ] && return 0
  HWF_CMD="${HWF_CMD//\\\\/$'\001'}"
  while [[ "$HWF_CMD" =~ \\u00([2-7][0-9a-fA-F]) ]]; do
    printf -v _ch "\\x${BASH_REMATCH[1]}"
    # 18차 C2: \u005c 를 «\» 로 풀면 다음 반복에서 뒤 글자와 새 이스케이프가 돼 두 번 풀렸다 → 역슬래시 자리표시로
    case "${BASH_REMATCH[1]}" in 5c|5C) _ch=$'\001' ;; esac
    HWF_CMD="${HWF_CMD//"${BASH_REMATCH[0]}"/"$_ch"}"
  done
  HWF_CMD="${HWF_CMD//\\\//\/}"
  HWF_CMD="${HWF_CMD//$'\001'/\\}"
}
if [ -z "$HWF_PY" ]; then
  # 10차 결함 3: 워커 명령일 때만 «기록 안 됨» 을 알린다 (워커 아닌 실패에 거짓 알림 X)
  # 11차 결함 1: 입력 전체가 아니라 "command" 값만 본다 — 오류 본문에 워커 이름이 있어도 명령이 워커가 아니면 조용히 (python 경로 판정과 같게)
  # 12차 F10: 입력 전체의 첫 "command" 가 아니라 tool_input 안의 command 만 (tool_response.command 오인 X)
  _hwf_awk_cmd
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
" 2>/dev/null) && _rc=0 || _rc=$?
if [ "$_rc" = 124 ]; then
  # 25차 #1: 워커가 아닌 명령에도 알림이 떴다 → 워커 명령일 때만 알림
  # 26차 #1: 입력 전체를 grep 하면 오류 본문의 워커 이름에도 알림 → python 없음 경로와 같은 awk 판정(tool_input.command 만)
  _hwf_awk_cmd
  case "$HWF_CMD" in
    *codex-auto*|*gemini-auto*|*claude-auto*|*orca-dispatch*) _hwf_timeout_msg "명령 판정" "워커 실패로 보이나 확인 못 함 · 기록 안 됨"; exit 0 ;;
  esac
  echo '{"continue": true}'; exit 0
fi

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
    # 12-26 결함 점검 영역3: 비밀값만 가리고 사용자 폴더 경로(C:/Users/<이름>·/c/Users/<이름>)는 추적 파일 failure-patterns.json 에 그대로 남았다
    #   → ~ 로 바꾼다 (셸 큰따옴표 안이라 역슬래시·따옴표는 chr 로 조립)
    _bs = chr(92)
    # 61차 D7: 드라이브 없는 /users/ (URL) 과잉 가림 · /home/<이름> 누락 · 공백 든 이름 뒤쪽 남음 → 드라이브 필수 · /home 추가 ·
    #   다음 구분자가 있으면 거기까지(공백 포함), 없으면 공백 전까지
    _sep = '[/' + _bs * 2 + ']'
    _nosep = '[^/' + _bs * 2 + chr(10) + chr(34) + chr(39) + ']'
    _noword = '[^/' + _bs * 2 + ' ' + chr(9) + chr(10) + chr(34) + chr(39) + ']'
    # 62차 D7: URL·경로의 한 글자 조각(…com/v/users/…·/srv/d/users)을 드라이브로 봐 과잉 가림 → 드라이브 앞이 낱말·. / : 이면 아님 ·
    #   구분자 없이 끝나는 이름은 뒷낱말 하나까지 가림 ('Synth User42' 와 'bob failed' 는 구분 불가 → 가리는 쪽 · 낱말 하나 잃음)
    # 65차 7b: file:///C:/Users·\\?\C:\Users 꼴은 드라이브 앞 / \ 제외 조건에 걸려 그대로 남았다 → 두 접두어만 따로 허용
    # 67차 D3: «PATH=…:/c/Users/…»·«path:C:\\Users» 는 앞 «:» 제외 조건에, /mnt/c/Users·file://localhost/C: 는 접두어에 걸려 남음 → «:» 제외 삭제·두 접두어 추가
    _home_rx = __import__('re').compile('(?i)(?:(?:file://[^/ ' + chr(9) + ']*/|' + _bs * 4 + '[?.]' + _bs * 2 + ')[a-z]:|/mnt/[a-z]|(?<![\\w./' + _bs * 2 + '])[a-z]:|(?<![\\w./' + _bs * 2 + '])/[a-z])' + _sep + '+users' + _sep + '+(?:' + _nosep + '+(?=' + _sep + ')|' + _noword + '+(?: ' + _noword + '+)?)|(?<![\\w.])/home/' + _noword + '+')
    # 67차 D3b: 경로가 아닌 곳의 사용자 이름(ls -l 소유자 칸 등)은 그대로 추적 파일에 남았다 → 실행 계정 이름(3자 이상)을 낱말 경계로 가림
    _me = (__import__('os').environ.get('USERNAME') or __import__('os').environ.get('USER') or '').strip()
    # 70차 D1: 계정 이름이 흔한 낱말(auto 등)이면 claude-auto 의 auto 까지 가려 실패 패턴 서명이 망가짐(결정적 실패) →
    #   경계에 - . / 역슬래시 포함(다른 이름의 일부는 안 가림) · kit 도구·역할 이름과 같은 계정 이름은 가리지 않음
    _edge = '0-9A-Za-z_.' + chr(92) * 2 + '/' + chr(92) + '-'
    # 71차 D6: 도구 이름(python·git·agent…) 계정은 «python: command not found» 서명을 깨뜨려 가리지 않음
    _me_rx = (__import__('re').compile('(?i)(?<![' + _edge + '])' + __import__('re').escape(_me) + '(?![' + _edge.replace('.', '') + ']|[.][0-9A-Za-z_])')
              if len(_me) >= 3 and _me.lower() not in ('auto', 'codex', 'claude', 'gemini', 'haiku', 'orca', 'dispatch', 'worker', 'user', 'admin', 'test', 'dev', 'root', 'run',
                                                 'python', 'git', 'agent', 'node', 'bash', 'npm', 'pip', 'java', 'cmd', 'shell', 'pytest') else None)
    def _clean(v, n):
        v = v if isinstance(v, str) else ''
        if not v:
            return ''
        if _mask is None:
            return '[비밀값 가림 모듈 불러오기 실패 · 원문 생략]'
        s = _home_rx.sub('~', _mask(v[:n + 3072]))
        return (_me_rx.sub('<사용자>', s) if _me_rx else s)[:n]   # 12-26 설계 검증 4차 D6·5차 D7: 가림 정규식이 긴 본문에서 제곱으로 느려짐(64KB 15초) → 자를 n + 여유 3KB 까지만 가림 (경계 비밀값은 여유 안에서 가려짐)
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
" 2>/dev/null) && _rc=0 || { _rc=$?; [ "$_rc" = 124 ] || fail_data=""; }
if [ "$_rc" = 124 ]; then _hwf_timeout_msg "실패 정보 추출" "워커 실패 기록 안 됨"; exit 0; fi

if [ -z "$fail_data" ]; then
  echo '{"continue": true}'
  exit 0
fi

# failure-patterns.json 에 append (JSON lines 형식 추가로 유지)
saved=0
{
  # 리뷰 3b4e4a5c (168e836f): 파일이 없을 때 잠금 밖에서 빈 구조를 쓰면, 먼저 끝난 기록을 늦게 온 쪽이 빈 구조로 덮을 수 있었다
  #   → 최초 생성도 아래 잠금 안의 python 이 «파일 없음 = 빈 구조» 로 처리 (잠금 밖 쓰기 없음)

  # 20차 #3: 탐침(최대 5초)과 잠금 대기(6초)를 따로 세어 훅 제한 10초를 넘겼다 → 잠금 대기 = 훅 시작부터 8초까지 남은 시간 (최소 1초)
  #   21차 #1: 기록 python 도 남은 시간으로 제한 (잠금 대기는 그보다 1초 짧게 · 잘리면 저장 실패로 알림 · 결과 파일은 임시 이름→교체라 반쯤 쓴 파일 없음)
  _hwf_lk=$(_hwf_rem); _hwf_wt=$_hwf_lk; _hwf_lk=$((_hwf_lk - 1)); [ "$_hwf_lk" -lt 1 ] && _hwf_lk=1
  # 23차 #3: 교체 직후 시간 제한에 잘리면 실제 기록됐는데 «기록 안 됨» 이라 알렸다 → 이번 기록 표지(HWF_MARK)로 파일에서 확인
  #   잠금에는 보유 기한(시간 제한 끝 + 1초)을 적어, 잘린 프로세스가 남긴 잠금을 다음 실행이 30초 기다리지 않고 회수
  #   25차 #5: $RANDOM 두 개를 구분자 없이 붙여 다른 조합이 같은 값이 됐다 → 구분자 + 시각(초)
  #   25차 #6: timeout 명령이 없으면 쓰는 쪽이 잘리지 않으니 보유 기한은 30초(옛 기준)
  HWF_MARK="hwf-$$-$RANDOM-$RANDOM-$(date +%s 2>/dev/null)"; export HWF_MARK
  HWF_LOCK_SEC="$_hwf_lk" ${HWF_TO:+$HWF_TO $_hwf_wt} "$HWF_PY" -X utf8 -I - "$PATTERNS_FILE" "$fail_data" <<'PYEOF'
import hashlib, json, os, re, sys, time
path = sys.argv[1]
entry = json.loads(sys.argv[2])
if os.environ.get("HWF_MARK"):
    entry["hook_mark"] = os.environ["HWF_MARK"]   # 23차 #3: 잘린 뒤 bash 가 기록 여부를 확인하는 표지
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
# 대기 한도 = 훅이 넘긴 남은 시간 (운영 예산 6초 − 1초 · 상한 119초는 시험용 예산 120초까지) — 종전엔 6초로 묶여 예산을 늘려도 그대로였다
deadline = time.monotonic() + min(119.0, max(1.0, float(os.environ.get("HWF_LOCK_SEC") or 6)))
# 28·30차: 파일 존재 잠금의 «죽은 잠금 회수» 는 읽기·옮기기·지우기가 원자적이지 않아 대기자 3명이면 살아 있는 잠금을 빼앗고
#   두 기록이 겹쳐 한쪽이 사라졌다(사라진 쪽도 «기록됨») → 커널 잠금(정본 lib/proc_lock.os_lock 과 같은 방식 · 훅은 -I 로 돌아 직접 구현)
#   주인이 죽으면 OS 가 풀어 주므로 회수·기한·주인 확인이 필요 없고 잠금 파일은 지우지 않는다 (옛 판이 남긴 잠금 파일도 그대로 잡힘)
while True:                                             # 12-28 게이트(cba2f981 · 12-27 도 같음): 여는 것도 기한까지 다시 시도
    try:                                                #   먼저 끝난 기록이 잠금 파일을 지우는 순간·백신 검사 순간엔 열기가 잠깐 거부된다 → 바로 «저장 실패» 로 버리던 것
        lf = open(lock, "a+b")
        break
    except PermissionError:
        if time.monotonic() > deadline:
            sys.exit(3)                                 # 끝내 못 염 = 저장 실패
        time.sleep(0.05)
    except OSError:
        sys.exit(3)
def _os_lock():
    try:
        if os.name == "nt":
            import msvcrt
            lf.seek(0)
            msvcrt.locking(lf.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
while not _os_lock():
    if time.monotonic() > deadline:
        lf.close()
        sys.exit(3)                                     # 잠금 못 얻음 = 저장 실패 (기록됨으로 알리지 않음)
    time.sleep(0.05)
try:
    # 23차 #4: 시간 제한에 잘린 프로세스의 임시 파일(.tmp.<pid>)이 영구히 남았다 → 잠금을 쥔 뒤 60초 넘은 것만 정리
    import glob
    for old in glob.glob(glob.escape(path) + ".tmp.*"):
        try:
            if time.time() - os.path.getmtime(old) > 60:
                os.remove(old)
        except OSError:
            pass
    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:                              # 최초 기록 (잠금 안에서만 만든다)
        raw = ""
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
    elif entry.get("hook_mark"):                            # 27차 W3: 중복이면 표지가 안 남아 교체 직후 잘리면 «저장 실패» → 기존 항목에 이번 표지
        for x in data["failures"]:
            if isinstance(x, dict) and x.get("tool_use_id") == tid:
                x["hook_mark"] = entry["hook_mark"]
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
    lf.close()                                          # 닫으면 커널 잠금이 풀린다
    # 기존 계약(test_168e836f: 끝나면 *.lock 없음) 유지 — Windows 는 다른 프로세스가 열고 있으면 지우기가 실패하므로
    #   아무도 기다리지 않을 때만 지워진다 (기다리는 쪽이 있으면 그대로 두어 상호 배제 유지) · POSIX 는 열린 파일도 지워져
    #   두 잠금이 생길 수 있어 지우지 않는다
    if os.name == "nt":
        try:
            os.remove(lock)
        except OSError:
            pass
PYEOF
} 2>/dev/null && saved=1 || true
# 23차 #3: 잘렸어도 이번 표지가 파일에 있으면 기록된 것
if [ "$saved" != "1" ] && [ -n "${HWF_MARK:-}" ] && grep -qF "\"$HWF_MARK\"" "$PATTERNS_FILE" 2>/dev/null; then saved=1; fi

# 12-22: 저장 실패를 «기록됨» 으로 알리지 않음 (R375 FAILURE-LEARNING «저장 실패는 기록 성공 주장 금지»)
if [ "$saved" = "1" ]; then
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 기록됨"}'
else
  echo '{"continue": true, "systemMessage": "[learning] 워커 실패 패턴 저장 실패 — 기록 안 됨"}'
fi
