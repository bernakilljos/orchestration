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
# 결함 점검 12-29 영역 2: 10초 제한 초과 재발(09:05·09:43) — 막는 경로에서 python 을 8번 띄웠다 → 판정·표식 이름·출력 문구를 여기 한 번에 만든다
LIB="$(cd "$(dirname "$0")/../scripts/lib" 2>/dev/null && pwd || echo "")"
PARSED=$(printf '%s' "$INPUT" | "$PY" -X utf8 -c '
import hashlib, json, sys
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
hand, last_text, first_user = "", "", ""
if tp:
    # 58차 결함 3: 대안 안내는 지시서(첫 user 글)가 실행·쓰기를 금지했을 때만
    try:
        with open(tp, encoding="utf-8", errors="replace") as f:
            for ln in f:
                try:
                    o = json.loads(ln)
                except Exception:
                    continue
                m = o.get("message") or {}
                if isinstance(m, dict) and m.get("role") == "user":
                    c = m.get("content")
                    first_user = c if isinstance(c, str) else "\n".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))
                    break
    except OSError:
        pass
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
import re
# 59차 D3·D4: «수정 금지» 만으로는 실행 금지가 아님(시험은 돌릴 수 있음) · «실행하지 마세요»·«돌리지 마» 꼴은 놓쳤다
# 60차 D3: «쓰기 금지» 만으로는 시험 실행은 할 수 있다 → 실행 자체·repro 를 금지했을 때만
# 61차 D3: «운영 배포 실행 금지»·«무거운 묶음은 돌리지 말고» 처럼 일부만 금지한 지시서까지 잡았다 → 실행 금지는 구절 맨 앞(대상 없이)만 ·
#   repro 금지는 훅이 요구하는 조치 자체를 금지한 것이라 유지
# 62차 D3: «시험(은)» 대안에 구절 시작 조건이 없어 «무거운 시험은 실행하지 말고»·«전체 시험은 실행 금지» 같은 일부 금지도 잡음 →
#   «시험(은)» 도 구절 맨 앞 또는 «…말고·않고» 뒤일 때만 («수정하지 말고 시험도 실행하지 마» = 전체 금지 · 앞에 꾸미는 말이면 그 시험만)
# 65·66차: 62차 D3 의 «구절 맨 앞만» 이 전면 금지 10꼴을 놓치고(«결함 점검: 실행 금지»·«쓰기/실행 금지»·«시험은 돌리지 마»·«절대 실행하지 마») ·
#   «… 말고 실행 금지 대상» 오탐을 만듦 → 금지 꼴은 넓게(스테이징 판) 잡고, 일부 금지는 두 가지로만 뺀다:
#   ① 금지 바로 앞 낱말이 대상을 꾸미는 말(«무거운 시험은»·«운영 배포») ② 지시서에 실행 허락(«표적만 실행»·«시험은 돌려»)
# 67차 D2: «실행·쓰기 금지»·«실행/쓰기 금지»·«실행 및 쓰기 금지»·«실행도 금지» 를 놓침 (스테이징 판은 잡음) → 실행 뒤 나열 1개·«도» 허용
# 69차 R2: «실행 일절 금지»·«실행·쓰기·수정 금지»(나열 2개+)·«실행 불가» 를 놓침 → 수식어 일절·전혀 · 나열 3개까지 · «실행 불가»
_BAN = re.compile(r"실행(?:\s*(?:·|/|,|및|와|과|이나)\s*[가-힣A-Za-z]{1,6}){0,3}\s*(?:을|를|은|는|도)?\s*(?:(?:절대|일절|전혀)\s*)?(?:금지|불가)|읽기\s*전용(?!\s*(?:점검|작업|모드)?\s*(?:이|은|는|가)?\s*(?:아니|아님|아닌))|read-?only|(?:실행|돌리)(?:하지|지)\s*(?:마|말)|실행(?:은|는|을)\s*하지\s*(?:마|말)|(?:실행하|돌리)면\s*안\s*(?:된다|됨|돼|됩니다)|pytest\s*(?:을|를|은|는|도)?\s*(?:쓰|하)지\s*(?:마|말)(?!고\s[^\n.;]{0,80}?(?:돌려|돌리세요|돌려라|실행해|재현해|재현하라)(?!\s*(?:보지|서는|선|도|주지)))|repro[^\n]{0,40}금지", re.I)
# 67차 D2b: 허락 문구를 «결과는 실행 순서대로»·«메인만 실행»·«판정은 실행 없이» 에서도 찾아 금지 전체를 풀었다 → 시험 대상 낱말 바로 뒤의 실행만
# 69차 R2: «표적 nodeid 만 실행해도 됨»·«표적 시험은 돌려도 됨»·«pytest 표적 실행은 허용» 을 놓침 → 대상 낱말과 실행 사이 낱말 2개까지 · «도·해도·은 허용»
_ALLOW = re.compile(r"(?:시험|테스트|pytest|표적|단위)[^\s·,;]{0,200}(?:\s+[^\s·,;]{1,200}){0,2}?\s*(?:만|은|는|도)?\s*(?:실행|돌려|돌리세요)(?:해도|해라|하라|해줘|해|하세요|한다|도|은\s*허용)?(?!\s*(?:금지|하지|주지|보지|말|마|않|안\s*(?:함|됨|됩|된|돼)|불가|없이))(?=\s|$|[·,.;)])")
_WHOLE = ("절대", "모든", "모두", "아무", "아무것도", "어떤", "어떤것도", "무엇도", "일절", "일체", "전혀", "명령", "명령을", "명령도", "명령은", "코드", "python", "python이나", "이나", "말고", "않고", "그리고")
_TEST = ("시험", "시험은", "시험도", "시험을", "테스트", "테스트는", "테스트도", "테스트를", "pytest", "pytest는", "은", "는", "도", "를", "을")
def _whole_ban(t, m):
    seg = re.split(r"[·,;\n:|().!?—]", t[max(0, m.start() - 60):m.start()])[-1]
    for w in reversed(seg.split()):
        w = w.strip("*—-.`\"")
        if w in ("말고", "않고", "그리고"):
            return True
        if (not w or w in _WHOLE or w in ("것도", "쓰기도", "수정도", "편집도", "읽기도") or w.endswith(("와", "과", "/", "및"))
                or w in _TEST):
            continue
        return False
    return True
forbid = (not _ALLOW.search(first_user)) and any(_whole_ban(first_user, m) for m in _BAN.finditer(first_user))
# 결함 점검 12-29 영역 2: 점검 지시서의 «읽기만»·«pytest, 시험 함수 직접 호출 … 금지»·«[금지] … pytest» 를 실행 금지로 못 알아봐
#   게이트가 도는 중에 재실행을 요구했다 → 구절 맨 앞의 «읽기만» 과, 꾸미는 말(전체·무거운) 없이 pytest 자체를 금지한 구절
_READ = re.compile(r"(?:^|[\n.:·—(-])[ \t]*\**읽기만(?!\**\s*(?:하지\s*(?:말|마|않)|하는\s*(?:것|게|건)(?:이|은|만|으로는|으론)?\s*(?:아니|아닌|아님|부족|금지|안\s)|하는\s*것(?:으로|에서)(?:만)?\s*(?:끝내|그치|멈추|마치)지\s*(?:마|말|않)|아니|이\s*아니|하면\s*안|해서는\s*안|해선\s*안|으로))(?=\**(?:$|[\s.,)·]|합|하고|한다))")
#   설계 검증 12-29: «pytest» 와 «금지» 사이를 정규식 하나로 재면 다른 금지를 잡거나 놓치고, 나열이 길면 시간이 폭증했다
#   → 구절을 잘라 pytest 가 나열의 첫머리이고 그 나열이 «금지» 로 끝나는지 본다. 가운데 항목이 «확인·점검» 으로 끝나면(«pytest, ruff 확인, 커밋 금지») 할 일과 금지가 섞인 줄이라 금지로 보지 않는다
_MOD = {"은", "는", "도", "를", "을", "이", "이번에는", "이번엔", "이번", "지금은", "지금", "현재", "사용", "실행", "호출", "자체", "직접", "절대", "모두", "전부", "일절", "-q", "-v", "--quiet"}
def _only_pytest(s):
    return all(w in _MOD or re.sub(r"(?:은|는|도|를|을|이)$", "", w) in _MOD for w in s.split())
_LISTSEP = re.compile(r"[,·/]|(?:및|와|과|나|등|등의)(?=\s)")
_OTHER = re.compile(r"(?:커밋|푸시|수정|편집|쓰기|삭제|변경|배포|건너뛰기|push|commit)\s*(?:은|는)$", re.I)
_VERB = re.compile(r"(?:고쳐|고치고|고쳐라|돌려|돌리고|해라|하라|하고|해서|하며|하면|해줘|하세요|합니다|한다|실행해|재현해|확인해|보고해)$")
def _test_ban(t):
    for ln in re.split(r"[\n.;]", t):
        for m in list(re.finditer(r"(?<![가-힣A-Za-z_])pytest", ln, re.I))[:20]:
            rest = ln[m.end():m.end() + 160]
            k = rest.find("금지")
            if k < 0 or re.search(r"(?:실패한|깨진|고친|기존|전체|무거운|느린|큰)\s+$", ln[max(0, m.start() - 12):m.start()]):
                continue
            if re.match(r"(?:은|는|가|이)?\s*(?:하지\s*않|아님|아니|아닌)", rest[k + 2:]):
                continue
            items = _LISTSEP.split(re.sub(r"\([^)]*\)", "", rest[:k]))
            if not _only_pytest(items[0]) or any(_VERB.search(x.strip()) for x in items[1:]):
                continue
            if len(items) > 1 and re.search(r"(?:은|는)\s*(?:실행|사용)$", items[0].strip()):      # «pytest 는 실행, 커밋 금지»
                continue
            if len(items) > 1 and _OTHER.search(items[-1].strip()):
                continue
            if any(re.search(r"(?:확인|점검|통과)(?:\s*(?:후|뒤|한\s*(?:후|뒤))(?=\s|$)|$)", x.strip()) for x in items[1:]):
                continue
            return True
    return any(re.search(r"(?<![가-힣A-Za-z_])pytest(?=\s*(?:실행|호출)?\s*(?:[,·/.;)]|$))", m[1], re.I) for m in re.finditer(r"\[금지[^\]\n]*\]([^\n]{0,300})", t))
_STRONG = re.compile(r"(?:만들어|작성해|호출해|실행해)(?:서)?\s[^\n.;]{0,20}?(?:확인|재현|검증)(?:해(?!도)|하라|하세요|한다)|(?:python|스크립트)[^\n.;]{0,20}?실행해(?:서|라)(?!는)|재현\s*(?:스크립트|명령)[을를]?\s*(?:돌려|실행해)(?!\s*(?:보지|주지|서는|선))|(?:시험|테스트|pytest|표적|단위)[^\n·.;]{0,20}?(?:돌려(?!\s*(?:보지|주지|서는|선))|돌리세요|만\s*실행|실행(?:해도(?!\s*안)|하세요|한다|은\s*허용))")
if not forbid:
    #   «1단계: 읽기만. 2단계: … 검증을 돌려라» 처럼 뒤 단계에서 실행을 시키면 전체가 실행 금지는 아니다
    forbid = bool((_READ.search(first_user) and not _ALLOW.search(first_user)
                   and not re.search(r"(?:시험|테스트|pytest|검증|스크립트|\.py)\s*(?:을|를|도|까지)?\s*(?:돌려(?!\s*(?:보지|주지|서는|선))|돌리세요|돌린다(?![가-힣])|(?:돌린|실행한)\s*(?:뒤|후|다음)(?!에?\s*(?:생긴|나온|남은|만들어진|쌓인))|(?:돌리고|실행하고)(?![^.\n]{0,40}금지)|실행해(?!도|\s*(?:서는|선|주지)))|(?:시험|테스트|pytest)\s*(?:을|를|도|까지)?\s*(?:해라|(?:(?:돌릴|실행할)\s*것(?=\s*(?:$|[.,)\n]))|수행(?=\s*(?:$|[.,)\n]|하라|해라|하세요|할\s*것\s*(?:$|[.,)\n]))))(?![^.,\n]{0,24}(?:금지|없|불가|하지\s*(?:마|말|않)|안\s*(?:된|돼|됨))))|재현(?:해(?=[\s,.]|라|$)|해서(?!는)|하라|할\s*것(?=\s*(?:$|[.,)\n]))|하세요|하고(?!\s*싶))(?!\s*(?:보지|주지|볼))(?![^.,\n]{0,24}(?:금지|없|불가|하지\s*(?:마|말|않)|안\s*(?:된|돼|됨)))", first_user))
                  or (_test_ban(first_user) and not _STRONG.search(first_user)))
aid = str(d.get("agent_id") or d.get("id") or "unknown")
unproven = False
if out and sys.argv[1:] and sys.argv[1] and not d.get("stop_hook_active"):
    try:
        sys.path.insert(0, sys.argv[1])
        from real_repair_chain import unproven_failure
        # 59차 D2: «코드 읽기 판단(실행 안 함)» 표기 줄 빼기는 지시서가 실행을 금지한 점검에만 (실행할 수 있으면 표기로 피하지 못함)
        unproven = bool(unproven_failure(out, static_ok=forbid)["unproven"])
    except Exception as e:
        print("[verify-subagent-confidence] 판정 실패: %s: %s" % (type(e).__name__, e), file=sys.stderr)
emit = json.dumps({"kind": "subagent", "step": "unproven-failure", "status": "fail", "error": "실패 원인 추정만 · 재실행 흔적 없음", "evidence": "agent:" + aid}, ensure_ascii=False)
if forbid:
    why = ("실패를 원인 미확인·추정으로만 보고했습니다 — 지시서가 실행을 금지한 점검이므로 다시 돌리지 말고, 실패라고 적은 항목마다 "
           "«실행함(명령·rc)» / «코드 읽기 판단(실행 안 함 · 지시서 금지)» 으로 나눠 적고 끝내세요 — 메인이 재현합니다.")
else:
    why = ("실패를 원인 미확인·추정으로만 보고했습니다 — 끝내기 전에 지금 그 시험(또는 명령)만 단독으로 다시 돌려 재현 여부를 판정하세요: "
           "python .claude/scripts/lib/real_repair_chain.py repro <작업 폴더> \"<실패한 명령>\" 3 <처음 rc> (시험 종류 무관 · 판정 NORMAL/TRANSIENT/DETERMINISTIC/ENVIRONMENT/UNKNOWN · "
           "오류 원문은 출력의 raw_path · 브라우저·화면이면 Playwright 로 직접 띄워 스크린샷·console 확인). 판정과 rc 목록·원문 경로를 적고, "
           "HELD_* 가 나오면 다시 돌리지 말고 재개 조건(next)을 적은 뒤 끝내세요.")
why += " 마지막 답은 앞 보고를 대신하므로 표와 근거 전문을 다시 넣으세요."
block = json.dumps({"decision": "block", "reason": why}, ensure_ascii=False)
# 1행 = 활성 판정 표식이름 id · 2행 = 추적 기록 · 3행 = 차단 출력 · 4행부터 보고 글 (바이트 그대로 = CRLF 바꿈 없음 · 59차 D8)
head = "%d %d %s %s" % (bool(d.get("stop_hook_active")), unproven, hashlib.sha1(aid.encode("utf-8", "replace")).hexdigest(), re.sub(r"[\x00\r\n]", " ", aid))
sys.stdout.buffer.write("\n".join((head, emit, block, out)).encode("utf-8", "replace"))
' "$LIB" 2>>"$LOG") || true
NL=$'\n'
case "$PARSED" in *"$NL"*"$NL"*"$NL"*) ;; *) exit 0 ;; esac   # 보고 글이 없거나 판정 스크립트가 죽음(사유는 로그)
_META=${PARSED%%"$NL"*}; _REST=${PARSED#*"$NL"}
EMIT=${_REST%%"$NL"*}; _REST=${_REST#*"$NL"}
BLOCK=${_REST%%"$NL"*}; OUTPUT=${_REST#*"$NL"}
STOP_ACTIVE=${_META%% *}; _META=${_META#* }; UNPROVEN=${_META%% *}; _META=${_META#* }
MARK_NAME=${_META%% *}; AGENT_ID=${_META#* }

[ -z "$OUTPUT" ] && exit 0

# 12-22 (사용자 «할 수 있는 걸 안 하고 미확인이라 함»): 실패를 «원인 미확인·추정·부하 탓» 으로 보고하면서 다시 돌린 흔적이 없으면
#   1회 종료 차단 → 그 에이전트가 지금 단독 재현·오류 원문 확보 후 다시 보고 (stop_hook_active 면 통과 = 무한 반복 X)
#   a14ab928: 판정 정본 = lib/real_repair_chain.unproven_failure (Stop 원장 검사와 공용 · 부정문 «재실행은 하지 않았습니다» 는 흔적 아님 ·
#   시험 종류 무관) · 기록 = subagent-confidence.log + 요청 추적(trace.py emit · 추적번호 있을 때)
if [ "$STOP_ACTIVE" != "1" ] && [ -n "$LIB" ] && [ -f "$LIB/real_repair_chain.py" ]; then
  # 58차 결함 2: 첫 차단 뒤 메인이 말을 걸어 재개된 턴은 stop_hook_active=false 로 들어와 같은 에이전트가 또 막혔다
  #   (a6c48c8a·a3e434fa 3분 새 2회) → 같은 agent_id 는 1회만 막는다 (표식 = state 아래 · 하루 지난 표식은 정리)
  MARK_DIR="${PROJECT_ROOT}/.claude/state/subagent-unproven-blocked.d"
  # 59차 D5: 문자 바꾸기·80자 자르기로 다른 에이전트 이름이 겹쳤다 → agent_id 의 sha1
  MARK="${MARK_DIR}/${MARK_NAME}"
  if [ "$UNPROVEN" = "1" ] && [ -e "$MARK" ]; then
    echo "[$(date +%F_%T)] [UNPROVEN-REPEAT] 이미 1회 막은 에이전트 · 통과 (agent=$AGENT_ID)" >> "$LOG"
  elif [ "$UNPROVEN" = "1" ]; then
    # 59차 D6·D7: 표식을 못 쓰면 막지 않는다(Stop 원장 검사와 같은 규칙) · 표식은 «대기 → 차단 출력 성공 → 확정» 순서
    #   (차단 출력 전에 끊기면 대기 표식만 남아 다음 종료가 다시 1회 막는다 = 한 번도 안 막고 통과하는 일 없음)
    # 60차 D1: 정리(find·os.remove) 실패가 set -e 로 훅 전체를 끝내 차단이 안 나갔다 → 정리 실패는 무시
    mkdir -p "$MARK_DIR" 2>/dev/null && { find "$MARK_DIR" -type f -mmin +1440 -exec "$PY" -X utf8 -c 'import os,sys
for p in sys.argv[1:]:
    try:
        os.remove(p)
    except OSError:
        pass' {} + 2>/dev/null || true; }
    if ! { : > "$MARK.pending"; } 2>/dev/null; then
      echo "[$(date +%F_%T)] [UNPROVEN-NOMARK] 표식을 못 써 막지 않음 (agent=$AGENT_ID)" >> "$LOG"
      exit 0
    fi
    echo "[$(date +%F_%T)] [UNPROVEN] 실패 원인 추정만 · 재실행 흔적 없음 (agent=$AGENT_ID)" >> "$LOG"
    # 훅이 제한 시간(10초)을 넘기면 이미 낸 출력도 버려진다 → 느려질 수 있는 추적 기록은 떼어 놓고, 차단 출력 → 표식 확정으로 바로 끝낸다
    ( "$PY" -X utf8 "$LIB/trace.py" emit "$EMIT" </dev/null >/dev/null 2>&1 & ) || true
    printf '%s\n' "$BLOCK" && { mv -f "$MARK.pending" "$MARK" 2>/dev/null || true; }   # 61차 D12: mv 실패가 set -e 로 rc 1 → 차단 무시 방지
    exit 0
  fi
fi

# confidence 추출 (다양한 패턴)
# 결함 점검 12-26 #9: 아무 숫자나 잡아 «confidence=34 safety=1458» 이 기록되고 «confidence: 0.92» 는 0 으로 읽혀 허위 PASS 위반 오탐 →
#   0~1 소수는 ×10 · «N%» 는 ÷10 · 그래도 0~10 밖이면 점수가 아님(판정 안 함)
#   68차 D1·D7: «1.0/10»·«0.5/10» 을 ×10 해 허위 PASS 경고가 사라짐(회귀) · 첫 매치만 봐 뒤의 정상 점수 누락 · 긴 소수 판정 안 함
#   → «N/분모» 는 분모로 환산 · 매치를 차례로 보며 처음으로 0~10 이 되는 값 · 길이 상한 12
_score() {
  # 69차 R3: «(0~10): 8» 의 범위 0 을 점수로 · «1.0 (10점 만점)» 을 ×10 → 범위 표기는 건너뛰고 «10점 만점» 은 분모 10
  # 75차 #7: «30 / 100» 처럼 띄어 쓴 분모를 무시 → 빗금 앞뒤 공백 허용
  # 75차 #6·R1-c: 범위와 점수 사이 낱말 «0-10 척도에서 9»·«(0~10 척도): 3» 을 4바이트까지만 허용해 점수를 못 읽음 → 16바이트(한글 5자)
  # 74차 R1-a·b: 범위 구분자 – ～ to · «4점 (5점 만점)» · 73차 D5: 소수 범위 «(0.0~1.0): 0.9» 를 0 으로 읽음 → 범위 양 끝 소수 허용 · 72차 #1·#3: 범위를 버리기만 해 «(0~100): 30» 을 판정 안 함(허위 PASS 놓침) · «N점 만점» 은 10 만 → 범위 위 끝·만점 N 을 분모로
  # 12-28 R375#4: LANG 없는 환경(CI·훅 실행)의 grep 은 바이트 단위라 «점?» 이 마지막 바이트만 선택 → «1.0 (10점 만점)» 을 10점으로 읽음 → (점)?
  echo "$OUTPUT" | grep -oiE "$1[^0-9]{0,5}(\(?[0-9]+(\.[0-9]+)? ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)?\)?[^0-9]{0,16})?[0-9]+(\.[0-9]+)?(%| ?/ ?[0-9]+| ?(점)? ?\(? ?[0-9]+ ?점 ?만점| ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)?| ?\( ?[0-9]+(\.[0-9]+)? ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)? ?\))?" |
    awk 'found { next } { r = $0; d = 0; sub(/^[^0-9]*/, "", r)
      if (match(r, /^[0-9]+(\.[0-9]+)? ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)?/)) { split(substr(r, 1, RLENGTH), a, /(~|-|–|～| ?to ?)/); d = a[2] + 0
        sub(/^[0-9]+(\.[0-9]+)? ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)?\)?[^0-9]*/, "", r); if (r == "") next }   # 72차 #2: 범위만 있고 점수 없음(«(0~10): 미측정») = 점수 아님
      if (r ~ /만점/) { t = r; sub(/^[0-9.]+[^0-9]*/, "", t); d = t + 0; sub(/[^0-9.].*$/, "", r) }
      if (match(r, /\( ?[0-9]+(\.[0-9]+)? ?(~|-|–|～| ?to ?) ?[0-9]+(\.[0-9]+)? ?\)$/)) {   # 73차 D6: 범위가 값 뒤 «3 (0~5)»
        split(substr(r, RSTART + 1, RLENGTH - 2), a, /(~|-|–|～| ?to ?)/); d = a[2] + 0; r = substr(r, 1, RSTART - 1); sub(/ +$/, "", r) }
      p = (r ~ /%$/); sub(/%$/, "", r)
      if (r ~ /\//) { d = substr(r, index(r, "/") + 1) + 0; r = substr(r, 1, index(r, "/") - 1) }
      if (length(r) > 12) next; v = r + 0
      if (d > 0) v = v * 10 / d; else if (p) v = v / 10; else if (r ~ /\./ && v <= 1) v = v * 10
      if (v < 0 || v > 10) next; printf "%d", (v > int(v)) ? int(v) + 1 : int(v); found = 1 }   # 76차 D7: 반올림이면 4.4 를 4 로 봐 «4 이하» 경고 → 올림(4 초과는 5)'
  return 0
}
CONFIDENCE=$(_score 'confidence')
[ -z "$CONFIDENCE" ] && CONFIDENCE=$(_score '신뢰도')
[ -z "$CONFIDENCE" ] && exit 0

# PASS 라벨 감지
PASS_SIGN=0
# 12-22: [OK] 문자 집합(O·K 한 글자) → 문자 그대로 · a14ab928: 주석이 줄 끝 `&& PASS_SIGN=1` 을 먹어 경고가 안 나던 것 (PASS 없는 보고는 set -e 로 rc 1)
if echo "$OUTPUT" | grep -qiE '\bPASS\b|통과|\[OK\]'; then PASS_SIGN=1; fi

# Safety 점수 추출 (있으면)
SAFETY=$(_score 'safety')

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
