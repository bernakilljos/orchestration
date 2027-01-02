"""block-visible-windows.sh 이식 (e39d316 판) - 세션이 보이는 창(CMD·PowerShell·서버 콘솔)을 띄우기 전에 차단 (exit 2).

판정: (1) 명령 자체가 창을 연다 (start /b·/min 없이 · cmd /k · Start-Process -WindowStyle Hidden·-NoNewWindow 없이)
      (2) 명령이 실행하는 .bat/.cmd/.ps1 파일 안에 (1) 이 있다 (cd "DIR" 의 DIR 기준으로 상대 경로 해석)
우회: 명령에 ALLOW_VISIBLE_WINDOW=1.
원본의 bash [[ =~ ]] 는 nocasematch + POSIX ERE ([[:space:]]) 이다 - 같은 의미의 python 정규식으로 옮겼다.
판정의 정본은 이 파일 하나다 — .sh 는 이것을 부르는 껍데기(2026-10-25 사이클 881: 두 벌이 어긋나 637 처럼 한쪽만 고쳐지던 것).
  /c/... 는 직접 C:/... 로, /tmp 같은 다른 POSIX 경로는 cygpath 로 푼다.
읽기만 하는 명령(grep·sed·cat·git …)으로 시작하는 조각은 판정에서 뺀다 — 인자·heredoc 글은 실행되지 않는다.
"""
from __future__ import annotations

import json
import os
import re

from _common import Result, bash_read
_S = r"[ \t\n\r\f\v]"
_I = re.I
_RE_COMMENT = re.compile(r"^" + _S + r"*(rem" + _S + r"|::|#)", _I)
_RE_START = re.compile(r"(^|[ \t\n\r\f\v&|(])start" + _S, _I)
# 18차 B1: 해석기 글(os.system('start …'))·백틱(`start x`)을 펼치면 start 앞이 따옴표·백틱 → 명령줄 판정만 경계에 포함
#   19차 #1: 파일 안 줄(.bat/.ps1)은 따옴표를 지우지 않으므로 넓힌 경계를 쓰면 `echo "start cmd here"` 설명 글을 막았다 → 종전 경계
_RE_START_CMDLINE = re.compile(r"(^|[ \t\n\r\f\v&|('\"`])start" + _S, _I)
# `npm run start`·`next start`·`yarn start` 는 cmd 의 start 가 아니라 하위 명령이다
#   (2026-10-17: start-3000.bat:63 의 Hidden 줄을 이것 때문에 막아 3000 재기동이 막혔다)
_RE_SUBCMD_START = re.compile(r"\b(run|next|npm|yarn|pnpm)" + _S + r"+start\b", _I)
# 01-02 결함 점검 영역 2 (실기록 1회): `… | Sort-Object Start | Format-Table` 의 Start 는 속성 이름 → 이 명령들의 인자 안에서만 뺀다
_RE_PS_PROPS = re.compile(r"(?<!\|)\|\s*(?:(?:Sort|Select|Group|Measure)-Object|Format-(?:Table|List|Wide))\b[^|;&(){}\r\n\"'`]*", _I)
_RE_PS_START_PROP = re.compile(r"\bstart(?![\w-])", _I)
_RE_HIDDEN_START = re.compile(_S + r"//?(b|min)(" + _S + r"|\Z)", _I)   # 11-29: Git Bash 의 //b(MSYS 가 /b 로 되돌림) 도 창 없음
_RE_PROG = re.compile(r'(cmd|powershell|pwsh|python|py' + _S + r'|\.exe|\.bat|\.cmd|%PY%|"%)', _I)
# 19차 #4: `cmd /d /k`·`cmd /q /k` 처럼 /k 앞에 다른 스위치가 와도 창이 뜬다
_RE_CMDK = re.compile(r"cmd(\.exe)?(?:" + _S + r"+//?[a-jl-z](?::\S*)?)*" + _S + r"+//?k(" + _S + r"|\Z)", _I)
# 2026-10-26 외부 AI 지적: cmd //c "start ..." Git Bash 패턴 추가 감지
_RE_CMDC_START = re.compile(r"cmd(\.exe)?" + _S + r"+//?c" + _S + r"+[\"']?start" + _S, _I)
_RE_SP = re.compile(r"Start-Process", _I)
# 2026-11-29 P0 (사용자 "창이 연속으로 생기고 B:/ 드라이브를 찾을 수 없다"): Git Bash(MSYS) 는 네이티브 exe 에 넘기는 `/b` 를 `B:/` 로
#   바꾼다(실측 python -c argv: /b→B:/ · /c→C:/ · /MIR→C:/Program Files/Git/MIR). bash 명령줄의 `start "" /b 프로그램` 은 /usr/bin/start 가
#   `cmd //c start "" B:/ 프로그램` 으로 넘겨 창이 뜨고 그 오류가 난다 — 12:09 다른 세션의 `start "" /b mysqld.exe` 가 그 꼴. 통과 조건:
#   `MSYS_NO_PATHCONV=1`·`MSYS2_ARG_CONV_EXCL` 이 같은 줄에 있거나, `//b`·`//min` 로 적었거나(MSYS 가 `/b` 로 되돌림), `cmd //c "start …"`
#   처럼 따옴표 문자열 안(인자 하나라 변환 안 됨). .bat 파일 안의 `start /b` 는 cmd 가 읽으므로 그대로 창 없음.
_RE_MSYS_OFF = re.compile(r"MSYS_NO_PATHCONV=1|MSYS2_ARG_CONV_EXCL=", _I)
_RE_DBL_SLASH_B = re.compile(_S + r"//(b|min)(" + _S + r"|\Z)", _I)
# 79차 결함 점검: 큰따옴표 안 \" 에서 문자열을 끝내 manual-add "… \"제목\" …" 의 뒤 글자를 따옴표 밖 명령으로 봤다 → bash 규칙대로 \ 다음 글자는 건너뜀
_RE_SHELL_QUOTED = re.compile(r'"(?:[^"\\]|\\.)*"|\'[^\']*\'')   # 셸 따옴표 문자열(인자 하나 · 명령 아님)
#: 17차 설계 검증: 해석기 꼴을 -c·-Command 로만 좁히자 `powershell "Start-Process x"`·`bash -lc`·`python -c`·`node -e` 가 지워졌다 →
#   조각의 명령이 해석기이고 그 앞에 스크립트 파일 인자가 없으면(= 따옴표가 실행할 글일 수 있음) 내용을 본다 · 큰따옴표 안 $( )·백틱은 늘 실행
_RE_INTERP_WORD = re.compile(r"(^|[\s/\\])(bash|sh|zsh|dash|ksh|cmd(\.exe)?|powershell(\.exe)?|pwsh(\.exe)?|python[0-9.]*(\.exe)?|py|"
                             r"node(\.exe)?|deno|perl|ruby|wsl(\.exe)?|eval|source|\.)(\s|$)", re.I)
_RE_SCRIPT_ARG = re.compile(r"\S\.(py|pyw|js|mjs|cjs|ts|sh|bash|ps1|psm1|bat|cmd|pl|rb)(\s|$)", re.I)


def _quoted_is_code(prefix: str, q: str, subst: bool = True) -> bool:
    """bash 명령줄의 따옴표 문자열 q 가 실행될 글인지 (prefix = 그 앞 글).
    True = 내용을 판정에 넣는다 · False = 인자 하나(설명·검색어)라 지운다.
    18차 B2: 해석기 뒤에 위치 인자(스크립트 파일 · 확장자 없어도)나 python -m 모듈이 먼저 오면 따옴표는 그 스크립트의 인자 →
      내용을 보지 않는다 (`python -m pytest -k "start cmd"`·`sh ./configure "…"` 오탐) · 코드 옵션(-c·-lc·-e·-Command·/c·/k) 이 먼저면 코드."""
    if subst and q.startswith('"') and ("$(" in q or "`" in q):
        return True
    seg = re.split(r"[;&|\n(]", _RE_SHELL_QUOTED.sub(" ", prefix))[-1]
    m = _RE_INTERP_WORD.search(seg)
    if not m:
        return False
    name = m.group(2).lower()
    if name in ("eval", "source", "."):
        return not _RE_SCRIPT_ARG.search(seg[m.end() - 1:])
    toks = seg[m.end() - 1:].split()
    takes_arg = {"-x", "-w", "-o", "--rcfile", "--init-file", "-r", "--require", "-executionpolicy"}
    skip = False
    for t in toks:
        if skip:
            skip = False
            continue
        lt = t.lower()
        if lt in ("/c", "//c", "/k", "//k", "-command", "-c", "-e", "-encodedcommand", "--eval", "-p", "--print") \
                or re.fullmatch(r"-[a-z]*[ce]", lt):
            return True
        if lt == "-m" and name.startswith(("python", "py")):
            return False
        if lt.startswith("-") or lt.startswith("/"):
            if lt in takes_arg:
                skip = True
            continue
        if _RE_INTERP_WORD.fullmatch(" " + t + " ") or _RE_INTERP_WORD.search(" " + t.replace("\\", "/").rsplit("/", 1)[-1] + " "):
            # 19차 #2: `wsl cmd.exe /c "start x"` — 위치 인자가 또 다른 해석기면 스크립트가 아니라 다음 해석기
            name = _RE_INTERP_WORD.search(" " + t.replace("\\", "/").rsplit("/", 1)[-1] + " ").group(2).lower()
            continue
        return False   # 위치 인자 = 스크립트 파일 → 따옴표는 그 인자
    return True


_RE_QUOTED_START = re.compile(r"""cmd(\.exe)?""" + _S + r"""+//?c""" + _S + r"""+["'][^"']*\bstart\b""", _I)
_RE_SP_HIDDEN = re.compile(r"(-WindowStyle" + _S + r"+Hidden|-NoNewWindow)", _I)
_RE_CDQ = re.compile(r'cd' + _S + r'+"([^"]+)"', _I)
_RE_CD = re.compile(r"cd" + _S + r"+([^ \t\n\r\f\v&;]+)", _I)
_RE_FILE = re.compile(r"([A-Za-z]:[\\/][^\"' \t\n\r\f\v]*|[^\"' \t\n\r\f\v]*)\.(bat|cmd|ps1)", _I)

# 18차 B3: `cmd.exe /k`·`CMD /K`·`sTart` 가 대소문자·.exe 때문에 사전 거르기에서 빠져 검사 없이 통과 → 소문자로 비교
_GATE = ("start", "cmd /k", "cmd //k", "cmd /c", "cmd //c", "cmd.exe", ".bat", ".cmd", ".ps1")


_RE_GATE_CMD = re.compile(r"\bcmd(\.exe)?\b", _I)   # 19차 #4: `cmd  /k`·`cmd /d /k` 는 부분 문자열 «cmd /k» 에 안 걸림


def _gate_hit(s: str) -> bool:
    low = s.lower()
    return any(g in low for g in _GATE) or bool(_RE_GATE_CMD.search(low))

# 읽기만 하는 명령 — 인자는 글·파일 경로일 뿐 실행되지 않는다. 이 명령으로 시작하는 조각은 판정에서 뺀다.
#   (2026-10-25 사이클 881: `grep -n taskkill memcheck.ps1` · `grep "Start-Process\|start " x.ps1` ·
#    `git commit -F - <<EOF … start cmd …` 처럼 인자·heredoc 글에 든 낱말·파일까지 '실행' 으로 보고 막았다)
#   find(-exec)·xargs·bash·python 은 남을 실행하므로 넣지 않는다.
_READERS = frozenset((
    "grep", "egrep", "fgrep", "rg", "sed", "awk", "gawk", "cat", "head", "tail", "less", "more", "wc",
    "diff", "cmp", "md5sum", "sha1sum", "sha256sum", "file", "ls", "stat", "echo", "printf", "git",
    "sort", "uniq", "cut", "tr", "iconv", "od", "xxd", "strings", "basename", "dirname", "realpath",
    "readlink", "test", "[", "cygpath",
))
_PREFIX_WORDS = frozenset(("env", "time", "nohup", "command", "builtin", "exec"))
_RE_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_RE_HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?")
_RE_MSYS_DRIVE = re.compile(r"^/([A-Za-z])(/|$)")


def _child_creationflags() -> int:
    """R791 Q01: 자식 창 숨김 정본(_common.child_creationflags) — 콘솔 있으면 0(물려받음) · 없으면 CREATE_NO_WINDOW · 헬퍼 실패 = 숨김."""
    try:
        from _common import child_creationflags
        return child_creationflags(1)
    except Exception:  # noqa: BLE001
        return 0x08000000 if os.name == "nt" else 0


def _segments(cmd: str) -> list:
    """명령을 실행 단위 조각으로 — 따옴표 밖의 && || ; | & 줄바꿈에서 자른다. heredoc 본문은 그 조각에 붙인다."""
    segs, cur, q, i, n = [], [], None, 0, len(cmd)
    line_start = 0   # cur 안에서 지금 줄이 시작된 위치

    def flush():
        s = "".join(cur)
        if s.strip():
            segs.append(s)
        cur.clear()

    while i < n:
        c = cmd[i]
        if q:
            cur.append(c)
            if c == q:
                q = None
            elif c == "\\" and q == '"' and i + 1 < n:
                cur.append(cmd[i + 1])
                i += 1
            i += 1
            continue
        if c in "'\"":
            q = c
            cur.append(c)
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            cur.append(c)
            cur.append(cmd[i + 1])
            i += 2
            continue
        if c == "\n":
            m = _RE_HEREDOC.search("".join(cur[line_start:]))
            if m:
                delim = m.group(1)
                j = i + 1
                while j <= n:
                    k = cmd.find("\n", j)
                    k = n if k < 0 else k
                    body_line = cmd[j:k]
                    cur.append("\n" + body_line)
                    j = k + 1
                    if body_line.strip() == delim:
                        break
                i = j
                flush()
                line_start = 0
                continue
            flush()
            line_start = 0
            i += 1
            continue
        if c in ";|&":
            flush()
            line_start = 0
            i += 2 if (c in "|&" and i + 1 < n and cmd[i + 1] == c) else 1
            continue
        cur.append(c)
        i += 1
    flush()
    return segs


def _without_heredoc_body(seg: str) -> str:
    """조각의 heredoc 본문(<<'EOF' … EOF)을 떼고 명령 줄만 — 본문은 stdin 데이터라 셸이 실행하지 않는다.
    (2026-11-29 kit 세션 지적: python - <<'EOF' 안의 '창 차단 start /b' 같은 글자가 bare start 판정에 걸렸다)"""
    head, nl, _body = seg.partition("\n")
    return head if (nl and _RE_HEREDOC.search(head)) else seg


def _is_reader(seg: str) -> bool:
    # 17차 설계 검증 결함 6: `echo "$(cmd /k x)"` 처럼 읽기 명령 인자 안의 명령 치환은 셸이 실행한다 → 읽기 조각으로 빼지 않는다
    #   (heredoc 본문은 stdin 데이터라 명령 줄만 본다)
    if "$(" in _without_heredoc_body(seg) or "`" in _without_heredoc_body(seg):
        return False
    for w in seg.split():
        w = w.lstrip("({!")
        if not w or _RE_ASSIGN.match(w) or w in _PREFIX_WORDS or w in ("do", "then", "else", "elif"):   # 셸 예약어 뒤가 실제 명령
            continue
        w = w.strip("'\"").replace("\\", "/").rsplit("/", 1)[-1].lower()
        if w.endswith(".exe"):
            w = w[:-4]
        return w in _READERS
    return True   # 빈 조각


def _msys_to_win(p: str) -> str:
    """/c/work/x → C:/work/x (Git Bash 드라이브 표기). 다른 POSIX 경로는 그대로."""
    m = _RE_MSYS_DRIVE.match(p)
    return (m.group(1).upper() + ":/" + p[m.end():]) if m else p

MSG_1 = "BLOCKED(창 예방): %s\n"
MSG_2 = ("  → 테스트·검증은 창 없이: run_in_background 로 직접 실행 (예: python run.py …) · 프로젝트에 숨김 모드가 있으면 그것 "
         "· bash 에서 start /b 는 /b 가 B:/ 로 바뀌어 창이 뜬다(MSYS) → MSYS_NO_PATHCONV=1 cmd //c 'start \"\" /b …' 또는 "
         "powershell Start-Process … -WindowStyle Hidden\n")
MSG_3 = "  → 테스트로 띄운 프로세스는 끝나면 닫는다 (원래 떠 있던 서버는 원래 방식으로 되돌린다).\n"
MSG_4 = "  → 사용자가 창을 원하면 명령 앞에 ALLOW_VISIBLE_WINDOW=1\n"


_RE_DQ_SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


def _quoted_view(prefix: str, q: str) -> str:
    """따옴표 문자열을 판정에 넣을 모습 — 코드면 내용 전체 · 스크립트 인자인 큰따옴표면 실제 실행되는 $( )·백틱 안쪽만.
    60차(같은 오탐 3회째 · 12-26): manual-add "12-26 $(date +%H:%M) … start …" 처럼 큰따옴표 안에 $( ) 가 하나만 있어도
    설명 글 전체를 명령으로 봐서 막았다 (실행되는 것은 date 뿐)."""
    if _quoted_is_code(prefix, q, subst=False):
        return " " + q[1:-1] + " "
    if q.startswith('"') and ("$(" in q or "`" in q):
        found = _RE_DQ_SUBST.findall(q)
        # 61차 D1: 치환 안에 괄호가 겹치거나(`$( (cmd /k x) )`) 안쪽 따옴표에서 문자열이 잘려(`"$(cmd /k "x")"`) 다 뽑지 못하면
        #   종전처럼 내용 전체를 코드로 본다 (놓치는 쪽보다 막는 쪽)
        # 62차 D2: 안쪽 따옴표·역슬래시·case 패턴의 «)» 에서 치환이 일찍 닫혀 («$(printf '%s' ')' ; cmd /k x)») 뒤쪽을 놓침 →
        #   안쪽에 따옴표·역슬래시·case 가 있으면 괄호 짝을 믿을 수 없으니 내용 전체
        # 65차 회귀: 주석 «#» 안의 «)» 는 치환을 닫지 않는다 («$(echo a # )⏎cmd /k x)») → «#» 가 있어도 내용 전체
        if len(found) != q.count("$(") + q.count("`") // 2 or any(re.search(r"[('\"\\#{]|\bcase\b", a or b) for a, b in found):
            return " " + q[1:-1] + " "
        return " ; " + " ; ".join((a or b) for a, b in found) + " ; "
    return " "


def _opens_window(line: str, in_bash: bool = False) -> bool:
    """in_bash=True 는 Bash 도구 명령줄(Git Bash 가 실행) · False 는 .bat/.ps1 파일 안의 줄."""
    if _RE_COMMENT.search(line):
        return False
    bare = _RE_PS_PROPS.sub(lambda m: _RE_PS_START_PROP.sub(" ", m.group(0)), _RE_SUBCMD_START.sub(" ", line))
    # 12-25 (실기록 2회 오탐 + 놓침): Bash 명령줄의 따옴표 문자열은 인자 하나 → 지우고 본다 ("… the start command …" 오탐) ·
    #   해석기(bash/sh -c · cmd /c · powershell -Command · eval)에 넘기는 따옴표 문자열은 따옴표만 벗겨 내용을 본다
    #   (종전엔 따옴표 바로 뒤 start 가 낱말 경계로 안 잡혀 bash -c "start x.exe" 를 놓침) · 파일 안 줄(in_bash=False)은 그대로
    probe = _RE_SHELL_QUOTED.sub(
        lambda m: _quoted_view(bare[:m.start()], m.group(0)), bare) if in_bash else bare
    rs = _RE_START_CMDLINE if in_bash else _RE_START
    if rs.search(probe) and not _RE_HIDDEN_START.search(probe) and _RE_PROG.search(probe):
        return True
    # 2026-11-29 오탐(kit 세션 지적): 따옴표 문자열 안의 글자(request-ledger --evidence "… 창 차단 …")는 인자 하나일 뿐 명령이
    #   아니다 → 셸 따옴표 문자열을 지운 글에서만 bare start 를 본다 (approval_gate_detect R256 «실행되지 않는 언급» 과 같은 원리).
    #   cmd //c "start …" 도 따옴표 안이라 자연히 빠진다.
    unq = _RE_SHELL_QUOTED.sub(" ", bare)
    if (in_bash and _RE_START.search(unq) and _RE_HIDDEN_START.search(unq) and _RE_PROG.search(unq)
            and not _RE_MSYS_OFF.search(line) and not _RE_DBL_SLASH_B.search(unq)):
        return True   # 2026-11-29: bash 의 bare `start … /b` = MSYS 가 /b 를 B:/ 로 바꿔 창 + 드라이브 오류
    # 12-26 결함 점검 영역2 N2: start 만 따옴표를 지운 글로 보고 cmd /k·cmd //c start·Start-Process 는 원래 줄로 봐서
    #   manual-add "…(Start-Process 숨김)…" 같은 설명 인자에 막혔다 → Bash 명령줄은 세 판정 모두 probe(해석기 인자만 펼침) 기준
    view = probe if in_bash else line
    if _RE_CMDK.search(view):
        return True
    # 2026-10-26: cmd //c "start ..." Git Bash 패턴 (/b·/min 없이)
    if _RE_CMDC_START.search(view) and not _RE_HIDDEN_START.search(view):
        return True
    if _RE_SP.search(view) and not _RE_SP_HIDDEN.search(view):
        return True
    return False


def _keep_script_path_quote(m) -> str:
    """따옴표 문자열이 «스크립트 경로 하나» 면 그대로(실행 대상일 수 있음) · 문장(설명·근거 글)이면 공백으로 지운다.
    경로 = 내용이 .bat/.cmd/.ps1 로 끝나고 공백으로 나뉜 조각이 3개 이하 ("C:\\Program Files\\x.ps1" 유지)."""
    s = m.group(0)[1:-1].strip()
    if re.search(r"\.(bat|cmd|ps1)$", s, _I) and len(s.split()) <= 3:
        return m.group(0)
    return " "


def _extract_cmd(inp: str) -> str:
    tag = '"command":'
    i = inp.find(tag)
    cmd = inp[i + len(tag):] if i >= 0 else inp
    if cmd.startswith('"'):
        cmd = cmd[1:]
    if cmd.startswith(' "'):
        cmd = cmd[2:]
    for sep in ('", "', '","', '"}'):
        j = cmd.find(sep)
        if j >= 0:
            cmd = cmd[:j]
    cmd = cmd.replace("\\\\", "\\")   # JSON 의 \\ -> \
    cmd = cmd.replace('\\"', '"')    # JSON 의 \" -> "
    return cmd


def _is_posix_abs(p: str) -> bool:
    return p.startswith("/")


def _posix_to_win(p: str) -> str:
    """/tmp/x 같은 Git Bash 경로 → Windows 경로 (cygpath · 드물다). 못 풀면 빈 문자열."""
    import subprocess  # L6 12-15: 드문 경로에서만 적재 (매 Bash 호출 import 비용 제거)
    try:
        r = subprocess.run(["cygpath", "-m", p], capture_output=True, timeout=5, creationflags=_child_creationflags())
        out = r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        out = ""
    # 81차 설계 검증 D6: cygpath 를 못 쓰면 "" → 스크립트 안 검사를 건너뛰었다(판정 불가 = 통과)
    #   → Git Bash 의 /tmp 는 TEMP 폴더이므로 그 경우만 직접 푼다 (그 밖 POSIX 경로는 종전대로 "")
    if not out and (p == "/tmp" or p.startswith("/tmp/")):
        import tempfile
        out = tempfile.gettempdir().replace("\\", "/") + p[4:]
    return out


# 47차 V1: \s 는 줄바꿈도 받아 «bash -n<줄바꿈>./x.bat» (두 번째 줄이 실행됨)이 통과했다 → 공백·탭만
_RE_BASH_N_ONLY = re.compile(r"bash(?:\.exe)?(?:[ \t]+--no(?:rc|profile))*[ \t]+-n(?:[ \t]+--no(?:rc|profile))*[ \t]+[A-Za-z0-9_./:\\][A-Za-z0-9_./:\\-]*")   # 49차 C1: 파일 자리는 - 로 시작하지 않음


def _bash_n_only(cmd: str) -> bool:
    """명령 전체가 `bash -n <파일>` 하나 (앞 변수 대입·연결·치환·따옴표·리다이렉션 없음 · BASH_ENV·ENV 환경 없음)."""
    if os.environ.get("BASH_ENV") or os.environ.get("ENV"):
        return False
    return bool(_RE_BASH_N_ONLY.fullmatch(cmd.strip()))


# ── PowerShell 도구 (12-29) ─────────────────────────────────────────────────
#   읽기 명령·따옴표·줄 이음이 bash 와 달라 따로 본다: 문자열과 주석은 데이터, 명령 자리의 낱말만 실행.
_PS_HERE = re.compile(r"@'\n.*?\n'@|@\"\n.*?\n\"@", re.S)
_PS_TOKEN = re.compile(r"`.|'(?:[^']|'')*'|\"(?:[^\"`]|`.|\"\")*\"|<#.*?#>|(?<!\S)#[^\n]*", re.S)
_PS_HIDDEN = re.compile(r"-(?:WindowStyle|Win[a-z]*|W)[\s:]+[\"']?(?:Hidden|1)\b|-(?:NoNew[a-z]*|NNW)\b(?!:\s*\$false)", _I)
_PS_HIDDEN_SPLAT = re.compile(r"WindowStyle[\"']?\s*=\s*[\"']?Hidden|NoNewWindow[\"']?\s*=\s*\$true", _I)
_PS_LEAD = re.compile(r"^(?:[\s&({!]|\.(?=[\s\0(])|@(?=\()|\$[\w:.]+(?:\[[^\]\n]{0,80}\])?\s*=(?!=)|(?:return|try|else|do|finally)\b(?!-)|\[void\])*", _I)


_PS_SCRIPT = re.compile(r"\.(?:bat|cmd|ps1)$", _I)


def _ps_statements(cmd: str) -> list:
    """(판정용 글, 자리표를 되돌리는 함수) 목록 — 문자열은 «\0번호\0» 으로 바꿔 두고 자른다."""
    cmd = re.sub(r"`\r?\n", " ", cmd.replace("\r\n", "\n"))
    kept = []

    def hide(m):
        if m.group(0).startswith(("#", "<#")):
            return " "
        if m.group(0)[0] == "`":                 # 따옴표 밖의 `' 는 글자 하나 — 문자열의 시작이 아니다
            return "_"
        kept.append(m.group(0))
        return "\0%d\0" % (len(kept) - 1)
    body = _PS_TOKEN.sub(hide, _PS_HERE.sub(hide, cmd))
    back = lambda s: re.sub(r"\0(\d+)\0", lambda m: kept[int(m.group(1))], s)
    return [(s, back) for s in re.split(r"[;\n|{}]|&&|\|\|", body) if s.strip()]


def _script_opens(p: str, name: str) -> str:
    """실행할 .bat/.cmd/.ps1 안에 창을 여는 줄이 있으면 사유, 없으면 "" (줄 이음은 한 명령으로 붙여 본다)."""
    try:
        with open(p, "rb") as fh:
            data = fh.read().decode("utf-8", "surrogateescape").replace("\r\n", "\n")
    except OSError:
        return ""
    data = re.sub(r"[ \t]*" + ("`" if name.lower().endswith(".ps1") else r"\^") + r"[ \t]*\n", lambda m: " \1", data)
    if name.lower().endswith(".ps1"):            # start·saps 는 별칭이라 줄 판정(.exe·.bat 이름 기준)이 놓친다
        for code, back in _ps_statements(data.replace("\1", " ")):
            w = code[_PS_LEAD.match(code).end():].split()
            if len(w) > 1 and w[0].lower() in ("start", "saps") and w[1][:1] != "=" and not _PS_HIDDEN.search(back(code)) and not re.search(r"\s@\w", code):
                return "%s 이 보이는 창을 연다 → %s" % (name, back(code).strip()[:100])
    n = 1
    for line in data.split("\n"):
        if _opens_window(line.replace("\1", " ")):
            return "%s:%d 이 보이는 창을 연다 → %s" % (name, n, line.replace("\1", " ")[:100])
        n += 1 + line.count("\1")
    return ""


def _ps_path(s: str, base: str) -> str:
    p = _msys_to_win(s.replace("\\", "/"))
    return p if re.match(r"[A-Za-z]:/|/", p) else base.replace("\\", "/") + "/" + p


def _ps_text(words: list, back) -> str:
    """안쪽 PowerShell 이 받을 글 — 통째로 따옴표에 든 한 낱말이면 그 겹만 벗긴다."""
    text = " ".join(back(x) for x in words)
    if m := re.fullmatch(r"@(['\"])\n(.*)\n\1@", text, re.S):
        return m[2]
    return text[1:-1] if len(words) == 1 and len(text) > 1 and text[0] == text[-1] and text[0] in "'\"" else text


def _ps_reason(cmd: str, depth: int = 0) -> str:
    base = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    for code, back in _ps_statements(cmd):
        raw = back(code)
        lead = _PS_LEAD.match(code).end()
        words = code[lead:].split()
        if not words:
            continue
        w = [back(x).strip("'\"()") for x in words]
        h, run = w[0].replace("\\", "/").rsplit("/", 1)[-1].lower().removesuffix(".exe"), []
        if code[lead:lead + 1] == "\0" and not re.search(r"&|\.(?=\s|$)", code[:lead]):      # 따옴표 글은 & 나 . 이 앞에 있어야 실행된다 · @('run.bat') 는 목록
            continue
        if h in ("cd", "set-location", "sl", "push-location", "pushd") and len(w) > 1:
            base = _ps_path(next((x for x in w[1:] if not x.startswith("-")), "."), base)
        elif words[1:2] and re.match(r"=(?!=)", words[1]):      # @{ start = 1 } · 이름 = 값
            continue
        elif h in ("ii", "invoke-item") and len(w) > 1:
            return "명령이 보이는 창을 연다: " + raw.strip()[:120]
        elif h in ("iex", "invoke-expression") and depth < 3:
            why = _ps_reason(_ps_text(words[1:], back), depth + 1)
            if why:
                return why
        elif h in ("start-process", "saps", "start"):
            seen = re.sub(r"(-W\w*[\s:]+)(\0\d+\0)", lambda m: m[1] + back(m[2]), code, flags=_I)      # 인자 문자열 속 «-WindowStyle Hidden» 은 이 명령의 옵션이 아니다
            if not _PS_HIDDEN.search(seen) and not (re.search(r"\s@\w", code) and _PS_HIDDEN_SPLAT.search(cmd)):
                return "명령이 보이는 창을 연다: " + raw.strip()[:120]
            run += [x for v in w[1:] for x in ([v] if _PS_SCRIPT.search(v) and os.path.isfile(v) else re.split(r"[\s,'\"]+", v)) if _PS_SCRIPT.search(x)]      # 숨겨 띄워도 안의 start 는 새 창을 연다
        elif h == "cmd":
            k = next((i for i, x in enumerate(w[1:], 1) if re.fullmatch(r"/[ck]", x, _I)), 0)
            if k and w[k].lower() == "/k":
                return "명령이 보이는 창을 연다: " + raw.strip()[:120]
            rest = " ".join(w[k + 1:]).strip() if k else ""
            at = base                            # /c 뒤 글은 cmd 가 & 로 나눠 차례로 실행한다 (cd 는 그 안에서만)
            whole = os.path.isfile(_ps_path(rest, at))      # 빈칸 든 경로 하나
            for part in [rest] if whole else re.split(r"[&|]+", rest):
                part = re.sub(r"^(?:[\s(@]|call\s)+", "", part, flags=_I)
                if re.match(r"start\b", part, _I) and not re.search(r"\s/(?:b|min)(?:\s|$)", part, _I):
                    return "명령이 보이는 창을 연다: " + raw.strip()[:120]
                if m := re.match(r"(?:cd|chdir|pushd)\s+(?:/d\s+)?\"?([^\"]+)", part, _I):
                    at = _ps_path(m[1].strip(), at)
                    continue
                one = part.strip() if whole or os.path.isfile(_ps_path(part.strip(), at)) else (re.match(r"\"([^\"]+)\"|(\S*)", part) or [""])[0].strip('"')
                if _PS_SCRIPT.search(one):
                    run.append(_ps_path(one, at))
            w = []
        elif h in ("powershell", "pwsh"):
            k = 1                                # 옵션을 건너뛴 첫 자리 · -Command 뒤 · -File 뒤가 실행할 글
            while k < len(w) and w[k][:1] == "-" and not re.fullmatch(r"-(?:c|com[a-z]*|f|fi[a-z]*)", w[k], _I):
                k += 1 + bool(re.fullmatch(r"-(?:ex[a-z]*|ep|v|ve[a-z]*|w|wi[a-z]*|wo[a-z]*|wd|inp[a-z]*|if|o|of|outp[a-z]*|ps[a-z]*|conf[a-z]*|cus[a-z]*|s|se[a-z]*)", w[k], _I))
            named = k < len(w) and w[k][:1] == "-"
            asfile = named and w[k][:2].lower() == "-f"
            k += named
            if w[k:] and _PS_SCRIPT.search(w[k]) and (asfile or (not named and os.path.isfile(_ps_path(w[k], base)))):
                run.append(w[k])                 # 빈칸 든 경로를 다시 자르지 않는다
            elif depth < 3 and w[k:] and not asfile:
                why = _ps_reason("Set-Location '%s'; %s" % (base.replace("'", "''"), _ps_text(words[k:], back)), depth + 1)
                if why:
                    return why
            w = []
        for s in [*w[:1], *run]:
            if not _PS_SCRIPT.search(s):
                continue
            p = _ps_path(s, base)
            why = _script_opens(p, s.replace("\\", "/").rsplit("/", 1)[-1]) if os.path.isfile(p) else ""
            if why:
                return why
    return ""


def _run_inner(ctx):
    inp = bash_read(ctx.raw)
    if "ALLOW_VISIBLE_WINDOW=1" in inp:
        return None
    try:
        d = json.loads(ctx.raw)
    except Exception:  # noqa: BLE001
        d = None
    if isinstance(d, dict) and d.get("tool_name") == "PowerShell":
        cmd = (d.get("tool_input") or {}).get("command")
        why = _ps_reason(cmd) if isinstance(cmd, str) and re.search(r"start|saps|invoke-item|\bii\b|cmd|\.bat|\.ps1|powershell|pwsh", cmd, _I) else ""
        return Result(2, "", MSG_1 % why + "  → PowerShell 에서는 Start-Process … -WindowStyle Hidden (또는 -NoNewWindow)\n" + MSG_3 + MSG_4) if why else None
    if not _gate_hit(inp):
        return None
    try:   # 줄바꿈(\n)·따옴표가 제대로 풀려야 조각을 나눌 수 있다 — 옛 글자 치환은 실패할 때만
        cmd = json.loads(ctx.raw)["tool_input"]["command"]
        if not isinstance(cmd, str):
            raise TypeError
    except Exception:
        cmd = _extract_cmd(inp)
    run_segs = [s for s in _segments(cmd) if not _is_reader(s)]
    if not run_segs:
        return None
    reason = ""
    for s in run_segs:
        if _opens_window(_without_heredoc_body(s), in_bash=True):
            reason = "명령이 보이는 창을 연다: " + s.strip()[:120]
            break
    # 12-26 설계 검증 44차: 읽기 전용 명령을 «데이터»로 보는 완화(heredoc 본문·for 목록·python 스크립트 분석)는
    #   함수·별칭·따옴표 cd·export·바꿔치기·git 설정으로 HEAD 가 막던 실행을 통과시켰다(39·40·43·44차 반복) → 모두 걷어냄 ·
    #   예외는 명령 전체가 `bash -n <파일 1개>` 하나뿐일 때만 (문법 검사 = 실행 안 함 · 연결·치환·변수·리다이렉션 없음)
    if not reason and _bash_n_only(cmd):
        return None
    if not reason:
        base = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        m = _RE_CDQ.search(cmd)
        if m:
            base = m.group(1)
        else:
            m = _RE_CD.search(cmd)
            if m:
                base = m.group(1)
        base = _msys_to_win(base.replace("\\", "/"))
        # 12-06 R375 85107b6e 오탐: --evidence "c8192580 setup/scripts/claude-terminal.ps1 · …" 처럼 따옴표 문장 안의 스크립트
        #   이름(데이터)을 실행 대상으로 읽어 막았다 → 따옴표 문자열은 그 자체가 스크립트 경로일 때만 남긴다
        #   (-File "C:\a b\x.ps1" · "run.bat" 은 유지 · 문장 속 언급은 제거 · 위 bare start 판정과 같은 원리).
        rest = _RE_SHELL_QUOTED.sub(_keep_script_path_quote, "\n".join(run_segs))
        # 12-26 결함 점검 영역2 N2: `for f in install.bat:486; do …` 의 목록 낱말은 실행 대상이 아니다 (그 파일 안 줄로 막던 오탐)
        #   단 결함 점검 영역3 S4: 본문이 그 변수를 실행하면(`for f in a.bat; do cmd //c "$f"; done`) 목록 파일이 실행 대상 → 남긴다
        #   (읽기 명령·변수 대입 조각에서만 쓰이면 목록은 데이터)
        def _for_list(m):
            ref = re.compile(r"\$\{?" + re.escape(m.group(1)) + r"\b")
            runs = [x for x in run_segs if ref.search(x) and not re.match(r"\s*(?:do\s+)?\w+=\S*\s*$", x)
                    and not re.match(r"\s*for\s", x)]
            return m.group(0) if runs or "$(" in m.group(0) or "`" in m.group(0) else " "   # 목록 안 명령 치환은 실행된다
        rest = re.sub(r"\bfor\s+(\w+)\s+in\s+[^;\n]*", _for_list, rest)
        while True:
            m = _RE_FILE.search(rest)
            if not m:
                break
            f = m.group(0)
            k = rest.find(f)
            rest = rest[k + len(f):] if k >= 0 else ""
            f = re.sub(r"^[$(`<=]+", "", f)   # $(./x.bat) · `./x.bat` · <x.bat — 명령 치환·리다이렉션 기호는 경로가 아님
            f = _msys_to_win(f.replace("\\", "/"))
            if re.match(r"[A-Za-z]:/", f):
                p = f
            elif os.name != "nt":
                # 37211dd4: 비 Windows 에는 cygpath 가 없어 _posix_to_win 이 "" → 경로가 "/x.ps1" 로 깨져 스크립트 안 검사를 건너뛰었다
                #   (Linux CI 3.14 rc 0 원인) → POSIX 경로는 그대로 사용
                p = f if f.startswith("/") else base + "/" + f
            elif f.startswith("/"):
                p = _posix_to_win(f)
            else:
                p = (_posix_to_win(base) if _is_posix_abs(base) else base) + "/" + f
            if not p:
                continue
            if not os.path.isfile(p):
                continue
            try:
                with open(p, "rb") as fh:
                    data = fh.read().decode("utf-8", "surrogateescape")
            except OSError:
                continue
            lines = data.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            # 줄 잇기(ps1 끝 ` · bat 끝 ^)는 한 명령으로 붙여 본다 — memcheck.ps1:31 의 Start-Process 는
            #   -WindowStyle Hidden 이 33줄에 있는데 31줄만 보고 막았다 (사이클 881)
            cont = "`" if f.lower().endswith(".ps1") else "^"
            logical, buf, buf_n = [], "", 0
            for n, line in enumerate(lines, 1):
                if line.endswith("\r"):
                    line = line[:-1]
                if not buf:
                    buf_n = n
                if line.rstrip().endswith(cont):
                    buf += line.rstrip()[:-1] + " "
                    continue
                logical.append((buf_n, buf + line))
                buf = ""
            if buf:
                logical.append((buf_n, buf))
            for n, line in logical:
                if _opens_window(line):
                    reason = "%s:%d 이 보이는 창을 연다 → %s" % (f[f.rfind("/") + 1:], n, line[:100])
                    break
            if reason:
                break
    if reason:
        return Result(2, "", MSG_1 % reason + MSG_2 + MSG_3 + MSG_4)
    return None


def run(ctx):
    """2026-10-26 외부 AI 지적: fail-closed 정책 적용.
    hook 자체 exception 시 → GATE 매치한 명령만 BLOCK (안전 쪽 default)."""
    try:
        return _run_inner(ctx)
    except Exception as e:  # noqa: BLE001
        # fail-closed: GATE 매치 명령에서 hook 오류 발생 시 BLOCK (위험 쪽 default)
        try:
            inp = bash_read(ctx.raw)
            if _gate_hit(inp) and "ALLOW_VISIBLE_WINDOW=1" not in inp:
                return Result(2, "",
                    "BLOCKED(창 예방 · fail-closed): hook 검사 중 오류 발생 — 안전상 차단\n"
                    f"  → err: {type(e).__name__}: {str(e)[:120]}\n"
                    "  → 확실히 안전하면 ALLOW_VISIBLE_WINDOW=1 로 bypass\n")
        except Exception:
            # 결함 점검 영역3 S2: 막는 쪽 처리에서 다시 실패하면 그대로 통과했다 → 원문 글자로 한 번 더 보고, 그것도 안 되면 막는다
            safe = False
            try:
                raw = str(getattr(ctx, "raw", "") or "")
                safe = bool(raw) and (not _gate_hit(raw) or "ALLOW_VISIBLE_WINDOW=1" in raw)
            except Exception:  # noqa: BLE001
                safe = False
            if not safe:
                return Result(2, "", "BLOCKED(창 예방 · fail-closed): hook 검사와 입력 읽기 모두 실패 — 안전상 차단\n"
                                     "  → 확실히 안전하면 ALLOW_VISIBLE_WINDOW=1 로 bypass\n")
        return None  # non-GATE 명령은 통과 (평상 동작 유지)

if __name__ == "__main__":   # block-visible-windows.sh 껍데기가 부른다 (stdin = 훅 페이로드)
    import sys
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

    class _Ctx:
        def __init__(self, raw):
            self.raw = raw

    res = run(_Ctx(sys.stdin.read()))
    if res is not None:
        sys.stderr.write(res.err)
        sys.exit(res.rc)
    sys.exit(0)
