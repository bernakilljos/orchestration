"""approval-gate-detect.sh 이식 (3184b27 판) - 위험 명령(5 카테고리) 감지 시 approval-gate 등록 + 차단 (exit 2).

위험 판정 detect_risk / 등록 request_approval 은 approval-gate.py 의 함수를 in-process 로 호출한다 (정본 1곳 · python 하위 프로세스 0개).
원본의 1차 필터(위험 단어가 하나도 없으면 python 을 띄우지 않고 통과) 도 같은 의미로 유지한다.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time


def _child_creationflags() -> int:
    """R791 Q01: 자식 창 숨김 정본(_common.child_creationflags) — 콘솔 있으면 0(물려받음) · 없으면 CREATE_NO_WINDOW · 헬퍼 실패 = 숨김."""
    try:
        from _common import child_creationflags
        return child_creationflags(1)
    except Exception:  # noqa: BLE001
        return 0x08000000 if os.name == "nt" else 0


def _exc_only(e: BaseException) -> str:
    """예외 한 줄 — traceback 은 실패 때만 불러옴 (R375 23차: 매 Bash 호출 약 46ms 불러오기 비용 제거)."""
    import traceback
    return "".join(traceback.format_exception_only(type(e), e))


from _common import Result, append_text, bash_read, ensure_dir, load_script, project_guard, project_path


class _LazyRe:
    """L6 12-15: 모듈 전역 정규식 21개를 처음 쓸 때 컴파일 — 매 Bash 호출 import 때 전부 컴파일하던 비용(단독 13.9ms) 제거 ·
    대부분 호출은 앞쪽 빠른 판정에서 끝나 일부만 쓴다. 속성은 컴파일된 Pattern 에 그대로 위임 (동작 동일)."""
    __slots__ = ("_args", "_pat")

    def __init__(self, *args):
        self._args, self._pat = args, None

    def __getattr__(self, name):
        pat = self._pat
        if pat is None:
            pat = self._pat = re.compile(*self._args)
        return getattr(pat, name)

_S = r"[ \t\n\r\f\v]"
_RISKWORD = _LazyRe(
    r"drop|truncate|delete|rm" + _S + r"|git" + _S + r"+(push|reset|branch)|sudo|curl|wget|runas|chmod|batch|daily-limit|setx|"
    r"reg" + _S + r"+(add|delete)|alembic|systemctl|npm" + _S + r"+publish|docker" + _S + r"+push|gh" + _S + r"+release|terraform|"
    r"\biex\b|invoke-expression|set-executionpolicy|setenvironmentvariable|verb" + _S + r"+runas|"
    # 12-25 규칙 문서 정합: 비밀값 이름 export (detect_risk security 새 꼴) · aws s3 --recursive
    r"export" + _S + r"+\w*(?:key|token|secret)|aws" + _S + r"+s3|"
    # 2026-11-08 P0·P1 확장 (push 변형·자기 승인·직접 유료 호출·삭제·배포·DB·설정)
    r"push|clean|checkout|restore|stash|rmtree|remove-item|find|kubectl|vercel|netlify|firebase|scp|"
    r"codex|gemini|claude|anthropic|openai|googleapis|approv|reject|decide|update|insert|replace|dispatch|"
    r"settings|\.env|set-content|add-content|out-file|tee|cp" + _S + r"|mv" + _S + r"|copy|move|"
    r"revert|svnadmin|"   # 2026-11-13 R251 SVN 파괴 작업 (svn revert -R · svnadmin)
    # 12-24 설계 검증 실측: approval-gate.py 에 있는 꼴(FLUSHALL·core.hooksPath·--no-verify·MpPreference)이 이 1차 거르기에 없어
    #   훅 경로에서 검사 자체가 안 돌았다 (명령에 다른 위험 낱말이 같이 있을 때만 걸림) → 같은 낱말을 1차에도
    # 12-28 05d5f0da: git -C <폴더> reset·branch 는 «git reset» 으로 붙어 있지 않아 1차에서 빠졌다
    r"reset|branch|symbolic-ref|reflog|worktree|\btag\b|prune|erase|filter_repo|"
    r"node|shred|base64|openssl|filter-repo|\b[nrt]?r[di]\b|rmdir|recurse|[-/]e(?:c|n[a-z]*)?(?:" + _S + r"+|:)\W{0,2}[a-z0-9+/]{16}|\b[nrt]?dd\b|:" + _S + r"*\d?>|"     # 12-29 R1109 우회 목록 (update-ref 는 위 update, filter-branch 는 branch 로 걸린다)
    r"flush|no-verify|hookspath|disableallhooks|mppreference|disablerealtime|advfirewall",
    re.I)


def _extract_cmd(inp: str) -> str:
    # 2026-11-08: JSON 으로 읽는다 — 문자열 자르기는 명령 안의 \"} 에서 끊겨 뒷부분(실제 위험 명령)이 검사에서 빠졌다
    try:
        d = json.loads(inp)
    except ValueError:
        d = None
    if isinstance(d, dict):
        ti = d.get("tool_input") if isinstance(d.get("tool_input"), dict) else d
        if isinstance(ti.get("command"), str):
            return ti["command"]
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
    cmd = cmd.replace('\\"', '"')     # JSON 의 \" -> "
    cmd = cmd.replace("\\\\", "\\")   # JSON 의 \\ -> \
    return cmd


def _strip_git_commit_message(cmd: str) -> str:
    """2026-10-26 외부 AI 지적: git commit -m 안 message body (문자열 '언급') 는 실행 대상 X.
    실행 vs 언급 구분 — msg body 안 위험 문자열은 매칭 제외.
    "DROP TABLE DB 실행" (위험) vs "feat: DROP TABLE 패턴 fix" (문서 기록) 구분."""
    # R323 (11-19 IFRS·ICMAI 사본 재현): IFRS 는 SVN — `svn commit -m "… git push 정책 …"` 메시지가 push 실행으로 판정돼
    #   «승인으로도 실행하지 않음» 차단. 메시지 걷어 내기를 svn commit·ci 에도 같게 적용 (메시지 밖 명령은 그대로 판정)
    if not re.search(r'\bgit\s+commit\b|\bsvn\s+(?:commit|ci)\b', cmd):
        return cmd
    # 2026-11-09: 따옴표 친 구분자(<<'EOF')만 — 따옴표 없는 heredoc·큰따옴표 안의 $( ) ` 는 셸이 실행하므로 가리지 않는다
    # heredoc: -m "$(cat <<'EOF' ... EOF\n)"
    cmd2 = re.sub(
        r'-m\s+"\$\(cat\s+<<-?\s*([\'"])([A-Za-z0-9_]+)\1\s*\n.*?\n\2\s*\n\s*\)"',
        '-m "<MSG>"', cmd, flags=re.S
    )
    # heredoc: -F - <<'EOF' ... EOF (표준 입력으로 메시지)
    cmd2 = re.sub(
        r"(-F\s*-\s*)<<-?\s*(['\"])([A-Za-z0-9_]+)\2[^\n]*\n.*?\n\3(?=\s*(?:\n|$))",
        r"\1<<'MSG'\n<MSG>\nMSG", cmd2, flags=re.S
    )
    # 단순 -m "..." 또는 -m '...'
    cmd2 = re.sub(r'-m\s+"([^"]*)"', lambda m: m.group(0) if ("$(" in m.group(1) or "`" in m.group(1))
                  else '-m "<MSG>"', cmd2)
    cmd2 = re.sub(r"-m\s+'[^']*'", "-m '<MSG>'", cmd2)
    return cmd2


_SEARCH_CMDS = ("grep", "egrep", "fgrep", "rg", "ag", "findstr")


def _bash_drive(p: str) -> str:
    """Git Bash 드라이브 꼴 /c/... → c:/... (12-26 경로 래칫: 같은 변환 두 곳을 한 곳으로)."""
    return re.sub(r"^/([a-zA-Z])/", r"\1:/", p)


def _leading_cd_base(parts: list) -> str:
    """§84 첫 세그먼트가 `cd <절대 경로>` 이고 그 뒤에 작업 위치를 바꾸는 명령이 더 없으며 폴더가 실제로 있을 때만 그 경로.
    (2026-11-11 재현: `cd /c/pjt/orchestration_v1; python .claude/scripts/auto-save-next-actions.py manual-add "…Git…push…"`
     → 상대 경로라 인자를 글로 보지 못해 git push 로 판정)"""
    segs = [p for p in parts if p.strip() and not re.fullmatch(r"\s*(?:&&|\|\||;|\n)\s*", p)]
    if not segs:
        return ""
    m = re.fullmatch(r"\s*cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)\s*", segs[0])
    if not m or any(_RX_CHDIR.search(x) for x in segs[1:]):
        return ""
    d = m.group(1).strip("\"'")
    d = _bash_drive(d)
    return d if os.path.isabs(d) and os.path.isdir(d) else ""


# 12-26 설계 검증 6차: 금지 목록(위치 바꿀 수단 열거)은 `\cd`·`c''d`·`${U:-cd}`·env --chdir·python -c os.chdir 등 15종으로 뚫림
#   → 허용 목록으로 바꿈: 아래 꼴과 정확히 맞을 때만 맨 앞 cd 를 인정하고 그 밖은 전부 종전처럼 거부
#   `cd <드라이브 경로(/c/… 또는 C:/…) · 역슬래시·$·백틱 없음> && <셸·파이썬> [옵션] <상대 스크립트> [인자…] [2>&1] [| 읽기 필터…]`
_LEAD_CD_INTERP = {"bash", "sh", "python", "python3", "py"}
# 12-26 설계 검증 9차 1·2: sort(--compress-program·-o)·uniq(출력 파일 인자)는 다른 프로그램 실행·파일 쓰기가 돼 제외
_LEAD_CD_FILTERS = {"head", "tail", "grep", "wc", "cat"}
# 12-26 설계 검증 7차 A1: 경로의 `[ ] ? * ~ { } # !` 는 셸이 펼침·주석·기록 확장으로 바꿀 수 있어 cd 경로에서도 제외
#   12-26 B14 3차 게이트: `~` 는 단어 맨 앞에서만 펼쳐진다(bash) · 이 경로는 `/`·드라이브로 시작하므로 중간 `~` 는 그대로 →
#   허용 (게이트 임시 폴더 `orch-gate-…~해시`·8.3 짧은 이름 `<USER>~1` 경로가 거부되던 것) · 뒤쪽 인자의 `~` 거부는 그대로
_LEAD_CD_CH = r"[^\s;&|'\"\\$`\[\]?*{}#!]*"


def _lead_cd_head_rx(posix: bool):
    """cd 뒤 절대 경로 꼴 — Windows 는 드라이브 경로만(/tmp 등은 셸마다 다른 폴더) · POSIX 는 / 로 시작하면 그대로 절대 경로 (12-28 R375#4: Linux 에서 늘 거부되던 것)."""
    return re.compile(r"cd[ \t]+(" + ("/" + _LEAD_CD_CH + "|" if posix else "") + "/[a-zA-Z]/" + _LEAD_CD_CH + "|[A-Za-z]:/" + _LEAD_CD_CH + r")[ \t]*&&[ \t]*")


_RX_LEAD_CD_HEAD = _lead_cd_head_rx(os.name != "nt")
_RX_LEAD_CD_OPT = re.compile(r"-(?:[uBEI]+|X)$")  # python 옵션 중 위치·실행 대상을 바꾸지 않는 것만 (-c·-m·-S X · bash -s 는 표준 입력을 실행 = X · 12-26 점검)


def _lead_cd_unsafe(cmd: str) -> bool:
    """맨 앞 `cd` 를 지문 기준 폴더로 인정할 수 없으면 True — 허용 목록 꼴이 아니면 전부 True (12-26 설계 검증 4차 D1 · 6차 F1~F16)."""
    import shlex
    c = cmd.strip()
    m = _RX_LEAD_CD_HEAD.match(c)
    if not m:
        return True
    rest = c[m.end():]
    # 12-26 설계 검증 7차 A4: `2>&1` 은 독립 낱말일 때만 뺀다 (문자열 치환은 `x2>&1.sh` 의 리다이렉션을 숨겼다)
    norm = re.sub(r"(?<!\S)2>&1(?!\S)", " ", rest)
    # 셸이 펼치거나 풀어 쓰는 글자는 어디에 있든(따옴표 안 포함) 거부 — 실행 대상을 셸 단계에서 바꿀 수 있음
    #   7차 A1·A2: 경로 펼침 `[ ] ? * ~` · 주석 `#` · 기록 확장 `!` 도 포함
    if re.search(r"[\\$`\n\r;<>&(){}\[\]?*~#!]|\|\|", norm):
        return True
    stages = norm.split("|")
    try:
        toks = [shlex.split(s) for s in stages]
    except ValueError:
        return True
    if not toks or any(not t for t in toks):
        return True
    main = toks[0]
    if main[0] not in _LEAD_CD_INTERP or main[0] != stages[0].split()[0]:
        return True  # 첫 낱말에 따옴표·경로 장식이 붙은 꼴('bash'·/bin/bash 등)도 거부
    i = 1
    while i < len(main) and main[i].startswith("-"):
        if not _RX_LEAD_CD_OPT.match(main[i]):
            return True
        i += 2 if main[i] == "-X" else 1
    if i >= len(main):
        return True
    script = main[i]
    # 12-26 설계 검증 9차 3: 지문(_RX_SCRIPT)이 잡는 꼴(.sh·.py 로 끝남)만 — `run.py.`·확장자 없음은 지문이 비어 승인 뒤 내용 바뀜을 못 잡음
    if not re.fullmatch(r"[\w./-]+\.(?:sh|py)", script):
        return True
    if os.path.isabs(script) or re.match(r"^(?:/|[A-Za-z]:|~)", script) or ".." in script.replace("\\", "/").split("/"):
        return True
    # 7차 A3·A5: cd 폴더 안에 실제 파일로 있어야 한다 — 없으면 bash 는 PATH 에서 찾아 실행하고, python 은 폴더·zip 의 __main__ 을 실행
    base = _bash_drive(m.group(1))
    if not os.path.isfile(os.path.join(base, script)):
        return True
    for t in toks[1:]:
        if t[0] not in _LEAD_CD_FILTERS:
            return True
    return False


def _shell_quote_spans(seg: str):
    """셸과 같은 규칙으로 따옴표 구간 [(시작, 끝)] — 짝이 안 맞으면 None (2026-11-15 R256 · appr-7d5799dacb11:
    정규식 '[^']*'|"[^"]*" 는 큰따옴표 안의 \\" 를 끝으로 읽어 `grep -n "a\\|\\"git push\\|'git push" f` 의 뒷부분이
    따옴표 밖으로 드러났다). 작은따옴표 안은 이스케이프 없음 · 큰따옴표 안은 \\ 다음 글자를 건너뛴다."""
    spans, i, n = [], 0, len(seg)
    while i < n:
        c = seg[i]
        if c == "\\":
            i += 2
            continue
        if c == "'":
            j = seg.find("'", i + 1)
            if j < 0:
                return None
            spans.append((i, j + 1))
            i = j + 1
            continue
        if c == '"':
            j = i + 1
            while j < n and seg[j] != '"':
                j += 2 if seg[j] == "\\" else 1
            if j >= n:
                return None
            spans.append((i, j + 1))
            i = j + 1
            continue
        i += 1
    return spans


#: 검색 결과를 받아도 그것을 실행하지 않는 파이프 뒤 명령 (그 밖 — bash·sh·xargs·python 등 — 으로 넘기면 가리지 않는다)
_PIPE_INERT = set(_SEARCH_CMDS) | {"head", "tail", "wc", "sort", "uniq", "cut", "tr", "less", "more", "column", "nl"}


#: 12-18 R375 P0 S6(a) (appr-4c3468a98593): `grep -rnE "…approve\(…" 폴더 | … | awk -F: '{print $1}' | sort | uniq -c` 처럼
#:   검색 결과의 칸만 찍는 awk 단계가 끼면 «실행될 수 있는 파이프» 로 보고 검색어를 가리지 않아, 검색어 속 글자가 자기 승인 호출로 차단됐다.
#:   awk 는 프로그램이 «{print $N…}» 하나뿐일 때만 읽기 전용 (system·getline·파이프·리다이렉트·변수 대입이 있으면 그대로 검사).
_RX_AWK_PRINT_ONLY = _LazyRe(r"\s*awk(?:\s+-F\s*(?:'[^']{1,3}'|[^\s'\"|;&<>$`]{1,3}))?"
                             r"\s+'\{\s*print(?:\s+\$(?:\d+|NF)(?:\s*,\s*\$(?:\d+|NF))*)?\s*;?\s*\}'\s*")


def _raw_pipe_stages(seg: str, spans: list) -> list:
    """따옴표 밖의 단일 '|' 로 나눈 원문 단계 (따옴표 안 글자 보존 · _mask_search_segment 의 뼈대 나누기와 같은 경계)."""
    cuts, k = [], 0
    for i, ch in enumerate(seg):
        while k < len(spans) and spans[k][1] <= i:
            k += 1
        if k < len(spans) and spans[k][0] <= i < spans[k][1]:
            continue
        if ch == "|" and seg[i - 1:i] != "|" and seg[i + 1:i + 2] != "|":
            cuts.append(i)
    out, last = [], 0
    for c in cuts:
        out.append(seg[last:c])
        last = c + 1
    out.append(seg[last:])
    return out


def _mask_search_segment(seg: str) -> str:
    """검색 명령 세그먼트의 검색어만 '__PATTERN__' 으로 — 따옴표 짝 불일치·실행되는 파이프 뒤 명령이면 그대로."""
    spans = _shell_quote_spans(seg)
    if spans is None:
        return seg
    skel, last = [], 0
    for a, b in spans:
        skel.append(seg[last:a] + "''")
        last = b
    skel.append(seg[last:])
    stages = re.split(r"(?<!\|)\|(?!\|)", "".join(skel))
    raw_stages = _raw_pipe_stages(seg, spans)
    for n, st in enumerate(stages[1:], 1):
        w = st.strip().split()
        name = os.path.basename(w[0]).lower() if w else ""
        if name == "awk" and len(raw_stages) == len(stages) and _RX_AWK_PRINT_ONLY.fullmatch(raw_stages[n]):
            continue     # 칸만 찍는 awk — 받은 줄을 실행하지 않는다
        if name not in _PIPE_INERT:
            return seg   # 검색 결과를 다른 명령이 받아 실행할 수 있음 (grep … | bash)
    out, last = [], 0
    for a, b in spans:
        q = seg[a:b]
        # 큰따옴표 안 명령 치환은 셸이 실행한다 — 가리지 않는다 (2026-11-15 이전에는 이것까지 가렸다)
        out.append(seg[last:a] + (q if q.startswith('"') and ("$(" in q or "`" in q) else "'__PATTERN__'"))
        last = b
    out.append(seg[last:])
    return "".join(out)


# 2026-11-15 (R256 · appr-2b6e593318ef): `python - <<'EOF'` 본문이 guide.txt 문장을 고치는 데이터 처리일 뿐인데,
#   문자열 안의 'git push' 를 실제 push 로 판정했다. 본문이 «명령을 실행할 수 없는 코드» 로 확정될 때만 본문의 push 단어를
#   무력화한다 (다른 위험 패턴 판정에는 본문을 그대로 쓴다). 확정 조건 = 문법 트리 허용 목록:
#   import 는 아래 모듈만 · eval/exec/__import__/getattr 등 금지 · 밑줄 시작 이름·속성(dunder) 금지 · os/sys.modules/
#   subprocess 같은 모듈 속성 금지 · .git/hooks·core.hooksPath 문자열 금지 (훅 파일에 push 를 써서 나중에 실행하는 경로).
_PY_SAFE_MODULES = {"re", "json", "sys", "pathlib", "collections", "itertools", "functools", "textwrap", "datetime",
                    "time", "math", "hashlib", "io", "string", "difflib", "csv", "glob", "fnmatch", "unicodedata",
                    "statistics", "dataclasses", "typing", "codecs", "operator", "enum", "bisect", "heapq", "copy",
                    "pprint", "decimal", "fractions", "random", "struct", "base64", "html", "__future__"}
_PY_BAD_NAMES = {"eval", "exec", "compile", "__import__", "getattr", "setattr", "delattr", "globals", "locals", "vars",
                 "breakpoint", "help", "open_code"}
_PY_BAD_ATTRS = {"os", "sys", "subprocess", "shutil", "importlib", "builtins", "ctypes", "posix", "nt", "pty", "socket",
                 "modules", "system", "popen", "startfile", "spawnl", "spawnv", "execv", "execl", "execvp", "execlp",
                 "run", "call", "check_call", "check_output", "Popen", "loader", "load_module", "exec_module"}
_RX_GIT_HOOK_TEXT = _LazyRe(r"\.git[\\/]+hooks|hooksPath", re.I)


def _py_data_only(src: str) -> bool:
    import ast
    try:
        tree = ast.parse(src)
    except (SyntaxError, ValueError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] not in _PY_SAFE_MODULES for a in node.names):
                return False
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in _PY_SAFE_MODULES:
                return False
            if any(a.name in _PY_BAD_ATTRS or a.name.startswith("_") or a.name == "*" for a in node.names):
                return False
        elif isinstance(node, ast.Name):
            if node.id in _PY_BAD_NAMES or node.id.startswith("__"):
                return False
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("_") or node.attr in _PY_BAD_ATTRS:
                return False
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _RX_GIT_HOOK_TEXT.search(node.value):
                return False
    return True


_RX_PY_HEREDOC = _LazyRe(
    r"((?:^|(?<=[;&\n]))[ \t]*(?:py|python(?:3(?:\.\d+)?)?)(?:\.exe)?(?:[ \t]+(?:-X[ \t]+utf8|-Xutf8|-[uBIEs]))*"
    r"[ \t]+-(?:[ \t]+[^\n<>|;&`]*?)?[ \t]*<<-?[ \t]*(['\"])(\w+)\2([^\n]*))\n(.*?)\n(\3)(?=[ \t]*(?:\n|$))", re.S)
_RX_OUT_TAIL = _LazyRe(r"\s*(?:2>&1)?\s*(?:\|\s*(?:tail|head)(?:\s+-n)?\s+-?\d+)?\s*")


def _neutralize_py_data_heredoc(cmd: str) -> str:
    def _sub(m):
        head, tail_after, body = m.group(1), m.group(4), m.group(5)
        if "$(" in head or not _RX_OUT_TAIL.fullmatch(tail_after or "") or not _py_data_only(body):
            return m.group(0)
        # 12-06 R375 85107b6e: push 글자만 지우던 것 → 본문 속 다른 위험 글자(권한 상승 명령·.ps1 이름 · 보고서 글)도 실행으로
        #   읽혀 «cd + 상대 경로 스크립트» 차단이 났다. ast 로 «프로세스·셸 실행 불가 데이터 코드» 가 확정된 본문은 통째로 비운다.
        return "%s\npass\n%s" % (head, m.group(6))
    return _RX_PY_HEREDOC.sub(_sub, cmd)


def _strip_inert_text(cmd: str, cwd: str = "") -> str:
    """2026-10-30: 실행되지 않는 '언급' 만 제외 (위험 명령 차단 자체는 그대로).
    ① cat 이 파일로만 쓰는 heredoc 본문 (`cat >> f <<'EOF' ... EOF`) — 파이프로 셸에 넘기면 제외 X
    ② 검색 명령(grep·rg 등) 세그먼트의 따옴표 검색어 — 같은 줄의 다른 명령 세그먼트는 그대로 검사
    ③ (R256) 명령을 실행할 수 없는 `python - <<'EOF'` 본문의 push 단어
    bash/sh 등으로 실행되는 heredoc 은 손대지 않는다.
    cwd = 훅이 받은 세션 작업 위치 — 명령에 작업 위치 변경(cd 등)이 전혀 없을 때만 상대 경로 해석 기준 (R256)."""
    # hook 입력은 JSON 이라 줄바꿈이 '\\n' 문자로 들어온다 → 실제 줄바꿈으로 (실측: 미변환 시 heredoc 인식 0)
    # R323 (11-19 실측): 실제 줄바꿈이 이미 있는 명령까지 바꾸면 python 본문의 '\r\n'·'\n' 문자열 표기가 줄바꿈으로 깨져
    #   문법 오류 → «데이터 전용» 판정 실패 → 본문 속 push 언급이 실행으로 남아 문서 수정 명령이 «승인으로도 못 푸는» 차단.
    #   이스케이프만 있고 실제 줄바꿈이 하나도 없을 때만 바꾼다 (원래 목적: 한 줄로 들어온 heredoc 인식)
    if "\n" not in cmd:
        cmd = cmd.replace("\\n", "\n").replace("\\t", "\t")

    def _heredoc(m):
        head = m.group(1)
        # .git/hooks 로 쓰는 본문은 나중에 git 이 실행한다 (R256) — 가리지 않는다
        if ">" in head and "|" not in head and not _RX_GIT_HOOK_TEXT.search(head):
            return f"{head}\n<DOC>\n{m.group(2)}"
        return m.group(0)
    cmd = re.sub(r"((?:^|(?<=[;&\n]))\s*cat\b[^\n]*?<<-?\s*['\"]?(\w+)['\"]?[^\n]*)\n.*?\n(\2)(?=\s*(?:\n|$))",
                 lambda m: _heredoc(type("M", (), {"group": lambda s, i: (m.group(0), m.group(1), m.group(3))[i]})()),
                 cmd, flags=re.S)
    cmd = _neutralize_py_data_heredoc(cmd)
    parts = re.split(r"(\s*(?:&&|\|\||;|\n)\s*)", cmd)
    base = _leading_cd_base(parts)
    if not base and cwd and not _RX_CHDIR.search(cmd):
        c = _bash_drive(cwd.replace("\\", "/"))
        base = c if os.path.isabs(c) and os.path.isdir(c) else ""
    for i, seg in enumerate(parts):
        words = seg.strip().split()
        if words and os.path.basename(words[0]).lower() in _SEARCH_CMDS:
            # 2026-11-12 (R245): 자리표시자에 '<' '>' 를 쓰면 따옴표를 뺀 검사형이 «> settings.json» 리다이렉트로
            #   읽혀 `grep '…' .claude/settings.json` 같은 조회를 «보호 설정 파일 덮어쓰기» 로 차단했다.
            parts[i] = _mask_search_segment(seg)
        elif words and _inert_args_segment(seg, base):
            parts[i] = _RX_QUOTED.sub(_mask_inert_quote, seg)
    return "".join(parts)


# 2026-11-09: 실행되지 않는 인자 안의 '언급' (예: manual-add "… git push 승인 대기") 오탐.
#   문자열 제외가 아니라 «이 세그먼트는 인자를 실행하지 않는다» 가 확정될 때만 따옴표 안을 가린다:
#   ① 첫 명령이 출력 전용(echo·printf·Write-Host·Write-Output) 또는 허용 목록 kit 스크립트(HEAD 와 같은 내용)
#   ② 따옴표 밖에 파이프·리다이렉트·heredoc·명령 치환이 없음 ③ 따옴표 안에 명령 치환($( · `) 없음
#   셸·인터프리터 래퍼(bash -c · eval · python -c · cmd /c · powershell -Command · xargs) 는 해당 없음 → 그대로 검사.
_RX_QUOTED = _LazyRe(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
_INERT_LEADERS = {"echo", "printf", "write-host", "write-output"}
#: 인자를 파일에 글로만 적는 kit 스크립트 — 2026-11-15 (R256 · appr-04a492249c3f) request-ledger.py add·complete 추가
#:   (cmd_add·cmd_complete 는 인자를 Ledger JSON·추적 기록에 문자열로만 저장 · subprocess·exec 없음 · HEAD 와 같은 내용일 때만)
#:   2026-11-16 (R258 · appr-739c70c388b5) approval-gate.py withdraw — 사유를 승인 기록에 문자열로만 저장 (대기 → 만료 · 실행 없음)
_INERT_KIT_SCRIPTS = {("auto-save-next-actions.py", "manual-add"),
                      ("request-ledger.py", "add"), ("request-ledger.py", "complete"),
                      ("approval-gate.py", "withdraw"),
                      # 12-18 R375 P0 S6(b) (appr-05361655ab08): hold-next 사유 문장 속 명령 이름(유료 모델 호출 등)을 실행으로 판정 —
                      #   cmd_hold_next 는 후보 ID·사유를 세션 보류 기록·dispatch-log 에 문자열로만 저장 (subprocess·exec 없음 · HEAD 와 같은 내용일 때만)
                      ("request-ledger.py", "hold-next"),
                      ("approval-gate.py", "detect")}   # R293 detect 는 문자열 판정·출력만 (실행·기록 X) — 인자의 위험 단어 = 언급
_RX_PY = _LazyRe(r"^(?:py|python(?:3(?:\.\d+)?)?)(?:w)?(?:\.exe)?$", re.I)


def _mask_inert_quote(m):
    q = m.group(0)
    if q.startswith('"') and ("$(" in q or "`" in q):
        return q
    return "'<TEXT>'"


_KIT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_PY_SAFE_FLAGS = {"-u", "-B", "-I", "-E", "-s", "-Xutf8"}


def _same_as_head(rel: str, kw: dict) -> bool:
    """작업본이 HEAD 커밋 내용과 같은가 — Git 필터 적용 해시 또는 원본 바이트 해시 중 하나가 HEAD 와 같으면 같음.
    R375 (2026-11-25): 줄 끝이 전부 CRLF 인 파일을 CRLF 그대로 커밋하면 core.autocrlf=true 의 hash-object 가 LF 로 바꿔 계산해
    바이트까지 같은 파일을 «바뀜» 으로 판정했다 (줄 끝이 섞인 파일은 변환하지 않아 우연히 통과) → 원본 바이트 해시도 본다.
    어느 쪽이든 커밋된 내용과 같아야 하므로 허용 범위는 넓어지지 않는다."""
    import subprocess
    head = subprocess.run(["git", "rev-parse", "HEAD:" + rel], **kw).stdout.strip()
    if not head:
        return False
    # 12-30: 원본 바이트 해시는 git 을 부르지 않고 계산 (hash-object --no-filters 와 같은 값) — 스크립트 여러 개를 읽는 조회 명령이
    #   파일마다 git 3번씩 불러 검사 5초를 넘기던 것. 해시 형식이 다르면(sha256 저장소) 종전대로 git 에 묻는다
    plain = [["hash-object", "--no-filters", rel]]
    if len(head) == 40:
        with open(os.path.join(kw["cwd"], rel), "rb") as f:
            data = f.read()
        if hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest() == head:
            return True
        plain = []
    for args in [["hash-object", rel]] + plain:
        if subprocess.run(["git", *args], **kw).stdout.strip() == head:
            return True
    return False


def _kit_script_unchanged(path: str) -> bool:
    """허용 kit 스크립트는 «이 kit 저장소의 그 파일» 이고 kit HEAD 와 내용이 같을 때만 (2026-11-09 리뷰 MUST 3:
    경로 끝만 보면 다른 저장소에 커밋한 같은 이름 스크립트가 통과). 확인 실패 = 해당 없음 (fail-closed)."""
    import subprocess
    try:
        name = os.path.basename(path)
        want = os.path.realpath(os.path.join(_KIT_ROOT, ".claude", "scripts", name))
        if os.path.normcase(os.path.realpath(path)) != os.path.normcase(want):
            return False
        kw = dict(cwd=_KIT_ROOT, capture_output=True, text=True, timeout=2, creationflags=_child_creationflags())
        rel = ".claude/scripts/" + name
        inside = subprocess.run(["git", "rev-parse", "--is-inside-work-tree"], **kw).stdout.strip() == "true"
        if not inside:
            # §84 전파 대상은 git 저장소가 아닐 수 있다 (IFRS·ICMAI 실측) → 전파 매니페스트(merge-to-target 이 기록한
            #   kit 사본 해시 · 줄끝 LF 통일 md5)와 같을 때만 «kit 의 그 파일» 로 인정. 매니페스트 없음·불일치 = 해당 없음
            import hashlib
            import json
            man = os.path.join(_KIT_ROOT, ".claude", "state", "kit-merge-manifest.json")
            with open(man, "r", encoding="utf-8") as f:
                want_h = json.load(f).get(rel)
            with open(want, "rb") as f:
                got_h = hashlib.md5(f.read().replace(b"\r\n", b"\n")).hexdigest()
            return bool(want_h) and want_h == got_h
        return _same_as_head(rel, kw)
    except Exception:  # noqa: BLE001
        return False


def _inert_args_segment(seg: str, base: str = "") -> bool:
    # §84 맨 끝 출력 다듬기(2>&1 · | tail/head -N)는 인자를 실행하지 않는다 — 그것만 떼고 판정 (다른 파이프는 그대로 불허)
    #   12-18 S6(b): 출력 다듬기가 이어진 꼴(| tail -1 | cut -c1-90)·반복문 안(`do <명령>`)도 같은 명령 — 실제 차단된 형태
    seg = re.sub(r"(?:\s+2>&1)?(?:\s*\|\s*(?:(?:tail|head)(?:\s+-n)?\s+-?\d+|cut\s+-c\s*[\d,-]+))*\s*$", "", seg)
    seg = re.sub(r"^\s*do\s+", "", seg)
    skeleton = _RX_QUOTED.sub("''", seg)
    # 2026-11-09 리뷰 MUST 1·2: 셸이 따옴표 짝을 정규식과 다르게 읽는 문자(\ ^ $' $")·백그라운드 & ·
    #   짝 안 맞는 따옴표가 따옴표 밖에 있으면 판정하지 않는다 (가리지 않음 → 그대로 검사)
    if (re.search(r"[|<>`&^]|\$\(|\$'|\$\"", skeleton) or "\\" in skeleton   # 리뷰 재공격 MUST: ' 우회
            or skeleton.count("'") % 2 or '"' in skeleton):
        return False
    words = skeleton.split()
    env_prefix = False
    while words and re.match(r"^\w+=", words[0]):     # VAR=값 접두
        words = words[1:]
        env_prefix = True
    if not words:
        return False
    lead = words[0].lower()                            # 경로 붙은 ./echo · 가짜 python 은 해당 없음 (리뷰 재공격 SHOULD)
    if lead in _INERT_LEADERS:
        return True
    if not _RX_PY.match(lead) or env_prefix:          # PYTHONPATH= 등은 인자를 볼 코드를 바꿀 수 있음 (리뷰 SHOULD 4)
        return False
    raw_words = seg.split()
    while raw_words and re.match(r"^\w+=", raw_words[0]):
        raw_words = raw_words[1:]
    rest = raw_words[1:]
    while rest and rest[0].startswith("-"):           # 허용 옵션만 (리뷰 SHOULD 5) · -c·-m 등 나머지는 해당 없음
        if rest[0] == "-X" and len(rest) > 1 and rest[1] == "utf8":
            rest = rest[2:]
        elif rest[0] in _PY_SAFE_FLAGS:
            rest = rest[1:]
        else:
            return False
    if len(rest) < 2:
        return False
    script = _bash_drive(rest[0])
    name = os.path.basename(script).lower()
    if (name, rest[1].lower()) not in _INERT_KIT_SCRIPTS:
        return False
    # 상대 경로는 셸과 훅의 작업 위치가 다를 수 있어 해당 없음 (리뷰 SHOULD 6)
    #   §84: 명령 맨 앞 `cd <절대 경로>` 1회로 기준 폴더가 확정되면 그 기준으로 해석 (kit HEAD 내용 일치 조건 유지)
    if not os.path.isabs(script) and base:
        script = os.path.join(base, script)
    return os.path.isabs(script) and os.path.isfile(script) and _kit_script_unchanged(script)


_RX_SCRIPT = _LazyRe(r"""(?:"([^"]+\.(?:ps[dm]?1|py|sh|bat|cmd))"|'([^']+\.(?:ps[dm]?1|py|sh|bat|cmd))'|"""
                        r"""([^\s"'`;|&<>()]+\.(?:ps[dm]?1|py|sh|bat|cmd)))(?![\w.])""", re.I)


class _ArtifactRefused(Exception):
    """스크립트 내용을 확정할 수 없는 명령 — 승인으로 풀지 않고 차단 (사유를 사용자에게 그대로 보인다)."""


_RX_CHDIR = _LazyRe(r"(?:^|[;&|\n(]\s*)(?:cd|pushd|chdir|set-location|push-location|sl)\b|-workingdirectory\b", re.I)
_ART_MAX_FILES = 20
_ART_MAX_SPLITS = 200      # `=` 를 나눠 보는 총횟수 — 넘으면 파일을 하나씩 확인하느라 훅이 수십 초 걸린다
_ART_TIMEOUT_SEC = 2.5


def _artifacts(cmd: str, raw_cwd: str) -> dict:
    """명령이 실행하는 스크립트 파일의 sha256 (2026-11-09 · 승인 후 내용 변경 차단).
    없는 파일은 'missing' — 승인 때 없던 파일이 실행 때 생겨도 다름으로 잡힌다.
    확정할 수 없으면 _ArtifactRefused (2026-11-09 리뷰: UNC 경로 open 이 42초 걸려 훅 시간 초과 → 디스패처가 통과시킴 ·
    20개 초과를 조용히 버림 · cd 뒤 상대 경로는 다른 파일을 가리킴)."""
    import importlib.util  # Git Bash /c/… 경로·환경 변수·상대 경로 정규화 정본(ensure_ps1_bom._norm) 재사용
    import threading
    spec = importlib.util.spec_from_file_location(
        "_agd_ps1_bom", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ensure_ps1_bom.py"))
    bom = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bom)
    paths: list = []
    chdir = bool(_RX_CHDIR.search(cmd))
    # 12-26 R375 B14: 맨 앞 `cd <있는 절대 폴더>` 1회뿐이면 셸이 실행할 파일이 확정된다 → 그 폴더 기준으로 지문 (§84 정본 재사용)
    #   종전엔 cd 가 하나라도 있으면 거부(승인으로도 안 풀림 · 24h 18회) · 중간 cd·cd 2번·없는 폴더·상대 cd 는 그대로 거부
    lead = _leading_cd_base(re.split(r"(\s*(?:&&|\|\||;|\n)\s*)", cmd)) if chdir else ""
    if lead and _lead_cd_unsafe(cmd):
        # 12-26 설계 검증 4차 D1·D8: 구간 첫 낱말만 보는 _RX_CHDIR 는 `{ cd B;}`·`command cd`·`eval`·`.`/source·`-c`·`||` 를 못 봐
        #   지문(A 기준)과 실제 실행(B)이 갈림 → 뒤쪽 어디에든 위치 바꿀 수단이 있으면 맨 앞 cd 를 인정하지 않는다 (종전처럼 거부)
        lead = ""
    if lead:
        chdir, raw_cwd = False, lead

    def _add(raw):
        expanded = os.path.expandvars(os.path.expanduser(raw))
        if expanded.startswith(("\\\\", "//")):  # UNC·\\?\·\\.\ 장치 경로 모두 여기 해당 — 열지 않는다
            raise _ArtifactRefused("네트워크·장치 경로 스크립트(%s)는 내용을 확정할 수 없음" % raw)
        if chdir and not (os.path.isabs(expanded) or re.match(r"^/[a-zA-Z]/", expanded)):
            raise _ArtifactRefused("작업 위치를 바꾸는 명령(cd 등)과 상대 경로 스크립트(%s)가 함께 있음 — 절대 경로로 실행" % raw)
        p = os.path.normcase(os.path.abspath(bom._norm(raw, raw_cwd or os.getcwd())))
        if p not in paths:
            paths.append(p)

    def _is_abs(s):
        s = os.path.expandvars(os.path.expanduser(s))
        return os.path.isabs(s) or bool(re.match(r"^(?:[a-zA-Z]:[\\/]|/|\\\\)", s))

    splits = 0
    names = 0            # 상한은 명령에 적힌 스크립트 수로 센다 (= 뒤를 함께 보는 것까지 세어 11개짜리가 막히던 것)
    for m in _RX_SCRIPT.finditer(cmd):
        raw = next(g for g in m.groups() if g).strip()
        had = len(paths)
        _add(raw)        # 글자 그대로의 경로 — cd 로 위치를 모르면 여기서 거부
        # `이름=경로`·`--옵션=경로`·`$이름=경로` 는 = 뒤 파일의 내용도 함께 본다. = 뒤만 보면 안 된다: `bash d=/x.sh`·`bash - --f=/x.sh` 는
        #   «d=»·«--f=» 폴더 아래 파일을 실행한다 (12-30 설계 검증 40·41회차 — 대입·옵션인 경우만 가려내려던 판정은 `-`·"--"·줄 잇기로 뚫렸다)
        #   상대 경로도 본다 (42회차: `R=s/run.sh bash $R` 의 내용이 바뀌어도 지문이 그대로였다) · 지문을 더할 뿐이라 허용이 넓어지지 않는다
        #   이름의 모양은 가리지 않는다 (A[0]=·--a.b=·x.y= 도 같은 꼴) · 절대 경로 안의 = 는 폴더 이름이라 나누지 않는다
        names += len(paths) > had
        while "=" in raw and not _is_abs(raw):
            splits += 1
            if splits > _ART_MAX_SPLITS:
                raise _ArtifactRefused("스크립트 경로 앞의 = 가 %d개를 넘어 내용을 확정할 수 없음" % _ART_MAX_SPLITS)
            raw = raw.split("=", 1)[1]
            if raw:
                _add(raw)
    if names > _ART_MAX_FILES:
        raise _ArtifactRefused("실행 스크립트가 %d개로 상한 %d개 초과" % (names, _ART_MAX_FILES))
    out: dict = {}

    def _hash_all():
        for p in paths:
            try:
                with open(p, "rb") as f:
                    # R364 (2026-11-23): 줄바꿈만 LF 로 맞춰 해시 — .gitattributes(eol=crlf)로 git pull·stash·checkout 이
                    #   LF↔CRLF 를 바꿀 때마다 같은 스크립트의 승인이 조용히 무효가 되던 교착 원인 (내용 변경은 그대로 차단)
                    out[p] = hashlib.sha256(f.read().replace(b"\r\n", b"\n")).hexdigest()
            except OSError:
                out[p] = "missing"
        out["__done__"] = "1"

    th = threading.Thread(target=_hash_all, daemon=True)
    th.start()
    th.join(_ART_TIMEOUT_SEC)
    if out.pop("__done__", None) is None:
        raise _ArtifactRefused("스크립트 내용 확인이 %.1f초 안에 끝나지 않음 (네트워크 드라이브 등)" % _ART_TIMEOUT_SEC)
    return dict(out)


#: 2026-11-10 §75 — 실행하는 셸 스크립트의 «내용» 도 위험 판정 (종전엔 해시만 계산 · 명령줄이 `bash /abs/x.sh` 면
#:   1차 필터에서 바로 통과 → 스크립트 안 `claude -p`·전역 명령 덮어쓰기가 승인 없이 실행된 사고).
#:   .py 는 대상 아님 (시험 데이터 오탐 · 문자열 차단은 보안 근거 아님 — 알려진 한계) · $VAR 로 조립한 경로는 따라가지 못함.
# 12-24 검토자 새 결함 3: .sql 추가 — psql -f · sqlcmd -i · mysql < 파일 로 실행하는 SQL 본문도 위험 검사 (cat·head 등 조회는 종전대로 제외)
_RX_SHELL_SCRIPT = _LazyRe(r"""(?:"([^"]+\.(?:ps[dm]?1|sh|bash|bat|cmd|sql))"|'([^']+\.(?:ps[dm]?1|sh|bash|bat|cmd|sql))'|"""
                              # 02e1b556 (12-11 퍼징): 시작 경계가 없으면 공백 없는 긴 글의 모든 위치에서 끝까지 다시 훑어 길이의 제곱으로 느려졌다
                              #   (1.6만 자 3.3초 · 20만 자 약 8분 → 훅 시간 초과 = 검사 없이 실행) · 일치 결과는 같음 (왼쪽 우선이라 늘 글의 시작에서 일치)
                              r"""(?<![^\s"'`;|&<>()$])([^\s"'`;|&<>()$]+\.(?:ps[dm]?1|sh|bash|bat|cmd|sql)))(?![\w.])""", re.I)
_RX_CD_TARGET = _LazyRe(r"""(?:^|[;&|\n(]\s*)(?:cd|pushd|chdir|set-location|sl)\s+(?:"([^"]+)"|'([^']+)'|([^\s;&|)]+))""", re.I)
_SCAN_MAX_BYTES = 512 * 1024
_SCAN_DEPTH = 2
#: 2026-11-11 §77 오탐: `rm -f x.sh` (스크립트 파일 삭제) 를 실행으로 보고 본문을 검사함.
#:   실행하지 않는 명령의 피연산자일 때만 제외 — 파이프로 넘기거나 eval·source·xargs·$()·백틱이 있으면 제외 안 함 (보수적).
#:   cp·mv 는 옮긴 뒤 실행될 수 있어 그대로 검사.
_NON_EXEC_CMDS = {"rm", "del", "erase", "ls", "dir", "cat", "type", "head", "tail", "stat", "wc", "file", "du",
                  "md5sum", "sha1sum", "sha256sum", "grep", "remove-item", "ri", "get-filehash", "get-item",
                  "test-path", "get-content", "gc"}
_NON_EXEC_GIT = {"add", "rm", "diff", "log", "show", "status", "blame"}
_RX_INDIRECT_EXEC = _LazyRe(r"\b(?:eval|source|xargs|iex|invoke-expression)\b|\$\(|`", re.I)
#: 2026-11-21 사이클 1080: `git diff -- x.bat | head -30` 의 x.bat 을 실행으로 보고 본문 setx 로 차단(사이클 1079 2회).
#:   파이프 뒤 단계가 전부 출력만 거르는 명령이면 내용이 실행될 길이 없다 — sed(e 명령)·awk(system)·셸·xargs 는 제외.
_PIPE_READ_ONLY = {"head", "tail", "grep", "egrep", "fgrep", "wc", "sort", "uniq", "cut", "less", "more", "nl"}


def _pipe_tail_read_only(text: str, bar: int) -> bool:
    """text[bar] 의 '|' 뒤 파이프 단계가 모두 읽기 전용 필터인가 (확실할 때만 True)."""
    i = bar
    while i < len(text) and text[i] == "|" and text[i:i + 2] != "||":
        start = i + 1
        ends = [j for j in (text.find(c, start) for c in ";&|\n)") if j != -1]
        end = min(ends) if ends else len(text)
        stage = text[start:end]
        if _RX_INDIRECT_EXEC.search(stage) or re.search(r"[<>]", stage):
            return False
        words = stage.split()
        if not words or os.path.basename(words[0].strip("\"'")).lower() not in _PIPE_READ_ONLY:
            return False
        i = end
    return not (i < len(text) and text[i] == ")")   # ( … | head ) | bash — 묶음 출력이 어디로 갈지 여기서 모름


#: B7 (12-25): 백업으로 쓴 파일을 뒤에서 다시 쓸 때만 읽기로 보는 명령 (전역 _NON_EXEC_CMDS 는 넓히지 않음)
#:   cp 는 넣지 않는다 — 내용을 다른 이름으로 옮겨 뒤에서 실행할 수 있음 (cat x.sh > b.sh; cp b.sh run.sh; bash run.sh · 12-25 설계 검증 반례)
_REUSE_READ_CMDS = {"diff", "cmp"}


def _reused_as_exec(text: str, after: int, name: str) -> bool:
    """after 뒤에 name(리다이렉트로 쓴 파일) 이 다시 나올 때, 그중 하나라도 실행 자리면 True (확실히 읽기뿐일 때만 False).
    B7 (12-25): 종전엔 이름이 다시 나오기만 해도 실행 → 실기록 2,057 명령 중 백업 뒤 diff 24건 오탐.
    뒤 자리 판정은 위치가 늘어나는 쪽으로만 재귀 → 끝남 · 판정 중 예외 = 실행으로 봄 (fail-closed)."""
    if not name:
        return False
    try:
        i = text.find(name, after)
        while i != -1:
            s = i
            while s > after and text[s - 1] not in " \t\n;&|(\"'":
                s -= 1
            if not _non_exec_operand(text, s):
                words = [w for w in re.split(r"\s+", text[max(text.rfind(c, 0, s) for c in ";&|\n(") + 1:s].strip()) if w]
                if not (words and os.path.basename(words[0].strip("\"'")).lower() in _REUSE_READ_CMDS):
                    return True
            i = text.find(name, i + len(name))
        return False
    except Exception:  # noqa: BLE001 — 판정 불가 = 실행으로 봄
        return True


def _non_exec_operand(text: str, pos: int) -> bool:
    """pos 의 스크립트 경로가 «실행하지 않는 명령의 피연산자» 인가 (확실할 때만 True).

    R351 (2026-11-20): 종전엔 명령 '어딘가' 에 $( · 백틱 · eval 이 하나만 있어도 모든 피연산자 예외를 껐다 →
    `git add hook.sh; s=$(date +%s)` 가 hook.sh 실행으로 판정돼 본문 검사·승인 요청 (세션 실측 2건).
    이제 그 피연산자가 $( ) · 백틱 안에 있거나, 같은 명령 구간에 간접 실행이 있을 때만 예외를 끈다 (보수적 유지)."""
    # 12-25 독립 검토(Opus) 우회 8꼴: 2>&1·/dev/null 리다이렉트는 같은 길이 공백으로 바꿔 구간 경계(&)·리다이렉트 판정에서 뺀다
    #   (cat x.sh 2>&1 | bash 가 & 에서 구간이 끊겨 파이프 검사를 피하던 것 · grep x f.sh 2>/dev/null 같은 읽기는 그대로 예외)
    text = re.sub(r"[0-9&]?>>?\s*/dev/null|2>&1", lambda m: " " * len(m.group(0)), text)
    prefix = text[:pos]
    if prefix.count("`") % 2 == 1:
        return False   # 백틱 안
    depth = 0
    for _m in re.finditer(r"\$\(|\)", prefix):   # 12-30: 한 글자씩 돌던 것 — 긴 스크립트에서 검사 시간(5초) 초과로 조회 명령이 막힘 (판정 같음)
        if _m.group(0) == "$(":
            depth += 1
        elif depth:
            depth -= 1
    if depth:
        return False   # $( … ) 안 — 출력이 실행될 수 있음
    starts = [text.rfind(c, 0, pos) for c in ";&|\n("]
    seg_start = max(starts) + 1
    ends = [i for i in (text.find(c, pos) for c in ";&|\n)") if i != -1]
    seg_end = min(ends) if ends else len(text)
    if seg_start > 0 and text[seg_start - 1] == "(":
        return False   # 12-25: ( … ) · <( … ) · >( … ) 안 — 묶음 출력이 셸로 갈 수 있음 ((cat x.sh) | bash · bash <(cat x.sh))
    if seg_end < len(text) and text[seg_end] == ")":
        return False   # 12-25: 묶음 끝 — 뒤에서 출력이 어디로 갈지 이 구간만으로 모름
    for _rd in re.finditer(r">>?\s*(\S+)", text[pos:seg_end]):
        # 12-25: 경로 뒤 리다이렉트 — 대상이 프로세스 치환(>(bash))이거나, 쓴 파일을 같은 명령 뒤에서 다시 부르면 실행으로 본다
        #   (cat x.sh > run.sh; bash run.sh) · 그 밖(git show HEAD:x.sh > 백업.sh)은 읽기 그대로 — 나중 실행은 그때 파일이 있어 검사됨
        #   실기록 2,030 명령 재판정: 무조건 > 를 실행으로 보면 36건(백업·복원)이 새로 실행 판정 = 오탐
        _tgt = _rd.group(1).strip("\"'")
        if _tgt.startswith("(") or _reused_as_exec(text, seg_end, os.path.basename(_tgt)):
            return False
    if _RX_INDIRECT_EXEC.search(text[seg_start:seg_end]):
        return False   # 같은 명령 구간의 eval·source·xargs·$()·백틱
    if (seg_end < len(text) and text[seg_end] == "|" and text[seg_end:seg_end + 2] != "||"
            and not _pipe_tail_read_only(text, seg_end)):
        return False   # 출력이 다음 명령으로 넘어감 (cat x.sh | bash) — head·grep 같은 필터뿐이면 실행 아님
    words = [w for w in re.split(r"\s+", text[seg_start:pos].strip()) if w]
    while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
        words.pop(0)   # VAR=x 접두
    if not words:
        return False   # 경로가 첫 단어 = 직접 실행
    first = os.path.basename(words[0].strip("\"'")).lower()
    if first.endswith(".exe"):
        first = first[:-4]
    if first == "git":
        rest = words[1:]
        while len(rest) >= 2 and rest[0] in ("-C", "-c"):   # git -C <폴더> / -c k=v 다음이 하위 명령 (§78 오탐)
            rest = rest[2:]
        return bool(rest) and rest[0].lower() in _NON_EXEC_GIT
    # 79차 결함 점검 영역2 ①: 미커밋 셸 파일을 «bash -n»(문법 검사)·«sed -n '줄,줄p'»(줄 출력)로 읽기만 해도 실행으로 보고
    #   본문의 삭제 명령으로 승인 요청 18회 → 두 꼴만 정확히 읽기로 본다 (sed 의 e·w 명령·-i 는 실행·쓰기라 숫자 줄 범위 p 만)
    opts = words[1:]
    # 80차 회귀: «sed -n 1,9p --file=x.sh» 는 x.sh 를 sed 명령으로 실행 → 경로가 옵션 값(-로 시작하는 낱말에 붙음)이면 두 꼴 모두 제외
    if text[pos:pos + 1] == "-" or (pos > 0 and text[pos - 1] == "="):
        return first in _NON_EXEC_CMDS
    if first in ("bash", "sh") and "-n" in opts and all(w in ("-n", "--norc", "--noprofile") for w in opts):
        return True
    if (first == "sed" and len(opts) == 2 and opts[0] == "-n"
            and re.fullmatch(r"""(['"]?)\d+(?:,(?:\d+|\$))?p\1""", opts[1])):
        return True
    return first in _NON_EXEC_CMDS


def _kit_tracked_unchanged(path: str) -> bool:
    """kit 저장소 안의 파일이 HEAD 커밋 내용 그대로인가 (확인 실패 = 아님 · fail-closed)."""
    import subprocess
    try:
        real = os.path.normcase(os.path.realpath(path))
        root = os.path.normcase(os.path.realpath(_KIT_ROOT))
        if not real.startswith(root + os.sep):
            return False
        rel = os.path.relpath(os.path.realpath(path), os.path.realpath(_KIT_ROOT)).replace("\\", "/")
        kw = dict(cwd=_KIT_ROOT, capture_output=True, text=True, timeout=2, creationflags=_child_creationflags())
        return _same_as_head(rel, kw)
    except Exception:  # noqa: BLE001
        return False


def _script_contents(raw_cmd: str, raw_cwd: str) -> tuple:
    """명령이 실행하는 셸 스크립트 본문 [(경로, 내용)] + 아직 없는 스크립트 여부.
    중첩 호출은 _SCAN_DEPTH 단계까지 · kit 에 커밋된 그대로인 스크립트는 제외 · 확정 불가 = _ArtifactRefused."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_agd_ps1_bom2", os.path.join(os.path.dirname(os.path.abspath(__file__)), "ensure_ps1_bom.py"))
    bom = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bom)
    found: list = []
    missing = False
    seen: set = set()
    queue = [(raw_cmd, raw_cwd or os.getcwd(), 0, bool(_RX_CHDIR.search(raw_cmd)))]
    while queue:
        text, base, depth, chdir = queue.pop(0)
        tn = text.replace("\\n", "\n")
        for m in _RX_SHELL_SCRIPT.finditer(tn):
            if _non_exec_operand(tn, m.start()):
                continue   # §77 삭제·조회 대상일 뿐 실행 아님
            raw = next(g for g in m.groups() if g).strip()
            raw = re.sub(r"^-{1,2}[A-Za-z][\w-]*=", "", raw)   # 12-25: --file=x.sh · --rcfile=x.sh 붙여 쓰기 (경로 전체가 없는 파일로 보여 검사 빠짐)
            # 80차 R4-b: «sed -f경로» 짧은 옵션 붙여 쓰기도 같은 빈틈 (경로가 «-f…» 로 보여 없는 파일 → 검사 빠짐)
            # 82차 D5: «sed -nf경로»·«-Ef경로» 처럼 인자 없는 옵션과 묶으면 한 글자만 벗겨 «f경로» 가 되어 검사 빠짐 →
            #   sed 는 묶음 안 첫 f 뒤 전부가 스크립트 파일 (GNU sed 짧은 옵션 묶음 규칙) · 다른 명령은 종전대로 한 글자
            # 83차 #3: 명령어 앞 경계를 경로(/usr/bin/sed · C:/…/sed.exe)·따옴표("sed")·gsed·변수($SED · 따라갈 수 없으니 sed 로 보고 검사 = 안전한 쪽)까지
            # 83차 #4: 묶음에 -i 가 있으면 그 뒤는 백업 접미사(GNU sed -i[SUFFIX]) → 스크립트 파일 아님 (인자 없는 옵션 n·E·r·s·u·z 만 앞에 허용)
            # 84차 D3: 대소문자(SED·sed.EXE 실행됨)·따옴표 변수("$SED")·${SED:-sed}·$(which sed)·백틱 = 따라갈 수 없으니 sed 로 보고 검사 (안전한 쪽)
            _sedf = re.match(r"^-[nErsuz]*f(?=[^-=])", raw) if re.search(
                r"(?:^|[\s;&|(])(?:[\"']?(?:[^\s;&|()\"']*[/\\])?g?sed(?:\.exe)?[\"']?|[\"']?\$(?:\{[^}\n]*\}|\w+)[\"']?|\$\([^)\n]*\)|`[^`\n]*`)\s[^;&|\n]*$", tn[:m.start()], re.I) else None
            raw = raw[_sedf.end():] if _sedf else re.sub(r"^-[A-Za-z](?=[^-=])", "", raw)
            expanded = os.path.expandvars(os.path.expanduser(raw))
            if "$" in expanded or "%" in expanded:
                continue   # 셸 변수로 조립한 경로 — 따라갈 수 없음 (한계)
            if expanded.startswith(("\\\\", "//")):
                raise _ArtifactRefused("네트워크·장치 경로 스크립트(%s)는 내용을 확정할 수 없음" % raw)
            relative = not (os.path.isabs(expanded) or re.match(r"^/[a-zA-Z]/", expanded))
            bases = [base]
            if chdir and relative:   # cd 뒤 상대 경로 — 셸이 어느 폴더 기준으로 읽을지 모르므로 후보 폴더 전부 검사 (보수적)
                for t in _RX_CD_TARGET.findall(text.replace("\\n", "\n")):
                    t = next(x for x in t if x)
                    if "$" not in t and "%" not in t:
                        bases.append(bom._norm(t, base))
            cands = [os.path.normcase(os.path.abspath(bom._norm(raw, b))) for b in bases]
            exist = [p for p in cands if os.path.isfile(p)]
            if not exist:
                missing = missing or depth == 0
                continue
            for p in exist:
                if p in seen:
                    continue
                seen.add(p)
                if len(seen) > _ART_MAX_FILES:
                    raise _ArtifactRefused("실행 스크립트가 상한 %d개 초과" % _ART_MAX_FILES)
                if _kit_tracked_unchanged(p):
                    continue
                with open(p, "rb") as f:
                    body = f.read(_SCAN_MAX_BYTES + 1)
                if len(body) > _SCAN_MAX_BYTES:
                    raise _ArtifactRefused("스크립트(%s)가 %dKB 를 넘어 내용 검사 불가" % (raw, _SCAN_MAX_BYTES // 1024))
                content = body.decode("utf-8", "replace")
                found.append((p, content))
                if depth + 1 < _SCAN_DEPTH:
                    queue.append((content, os.path.dirname(p), depth + 1, bool(_RX_CHDIR.search(content))))
    return found, missing


def _scan_scripts(raw_cmd: str, cmd: str, raw_cwd: str, detect) -> tuple:
    """(위험 dict 또는 None, {경로: sha256}) — 시간 제한 안에서. 시간 초과 = _ArtifactRefused.
    스크립트 참조는 실행되지 않는 글(파일로만 쓰는 heredoc·검색어)을 걷어 낸 cmd 에서만 찾는다 (오탐 방지)."""
    import threading
    box: dict = {}

    def _work():
        try:
            box["r"] = _script_contents(cmd, raw_cwd)
        except BaseException as e:  # noqa: BLE001
            box["e"] = e
    th = threading.Thread(target=_work, daemon=True)
    th.start()
    th.join(_ART_TIMEOUT_SEC * 2)
    if "e" in box:
        raise box["e"]
    if "r" not in box:
        raise _ArtifactRefused("스크립트 내용 검사가 %.1f초 안에 끝나지 않음" % (_ART_TIMEOUT_SEC * 2))
    found, missing = box["r"]
    hashes = {p: hashlib.sha256(c.encode("utf-8", "surrogateescape")).hexdigest() for p, c in found}
    if missing:   # 같은 명령 안에서 만드는 스크립트 (cat > x.sh <<EOF …; bash x.sh) — 가리기 전 원문 전체를 검사
        r = detect(raw_cmd.replace("\\n", "\n"))
        if r:
            r = dict(r, description="아직 없는 스크립트를 만들어 실행 · " + (r.get("description") or ""))
            return r, hashes
    body_detect = getattr(detect, "in_script", detect)
    for p, content in found:
        # R351: 줄 전체 주석(# …)은 실행되지 않음 — 주석 속 '-> settings.json' 이 '설정 파일 덮어쓰기' 로 판정되던 오탐 · 줄 끝 주석은 그대로 검사
        r = body_detect("\n".join(ln for ln in content.splitlines() if not ln.lstrip().startswith("#")))
        if r:
            return dict(r, description="스크립트 %s 안: %s" % (os.path.basename(p), r.get("description") or "")), hashes
    return None, hashes


_RX_GIT_PUSH = _LazyRe(r"\bgit\b[^;&|\n]*\bpush\b", re.I)
_RX_GIT_C = _LazyRe(r"\bgit\b(?:\s+-[^\s]+(?:\s+\S+)?)*?\s+(?:-C\b|--git-dir\b|--work-tree\b)", re.I)


def _push_head(cmd: str, raw_cwd: str):
    """push 명령이면 지금 HEAD (2026-11-09: 승인이 명령 글자만 묶어, 승인 뒤 커밋이 늘어도 그대로 올라가던 결함).
    저장소를 확정할 수 없으면(cd·git -C·--git-dir) _ArtifactRefused — 승인으로도 실행하지 않는다."""
    import subprocess
    plain = re.sub(r"[\"'\\^`]", "", cmd)
    if not _RX_GIT_PUSH.search(plain) or re.search(r"\bstash\s+push\b", plain, re.I):
        return None
    if _RX_CHDIR.search(plain) or _RX_GIT_C.search(plain):
        raise _ArtifactRefused("작업 위치를 바꾸는 명령(cd·git -C 등)과 push 가 함께 있어 올라갈 커밋을 확정할 수 없음")
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=raw_cwd or None, capture_output=True, text=True, timeout=3,
                           creationflags=_child_creationflags())
    except Exception as e:  # noqa: BLE001
        raise _ArtifactRefused("올라갈 커밋(HEAD) 확인 실패: %s" % type(e).__name__)
    head = r.stdout.strip()
    if r.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40,64}", head):
        raise _ArtifactRefused("올라갈 커밋(HEAD) 확인 실패")
    # HEAD 가 아닌 것을 올리는 push (커밋 해시 직접 지정 · 전체 ref · 미러) 는 범위를 확정할 수 없다
    tail = plain[_RX_GIT_PUSH.search(plain).end():]
    if re.search(r"(?<![\w-])[0-9a-f]{7,64}(?![\w-])|--all\b|--mirror\b|(?<![\w/])@\{", tail, re.I):
        raise _ArtifactRefused("커밋 해시·--all·--mirror 로 올릴 대상을 지정해 승인 범위를 확정할 수 없음 — Broker 경로로")
    return head


def _push_scope(raw_cwd: str, head: str) -> dict:
    """push 승인 범위: HEAD · 로컬 브랜치·태그 전체 · 현재 브랜치 · 원격 설정(URL 은 해시만)."""
    import subprocess
    out = {"git:HEAD": head, "git:refs": _local_refs(raw_cwd)}
    try:
        br = subprocess.run(["git", "symbolic-ref", "-q", "--short", "HEAD"], cwd=raw_cwd or None,
                            capture_output=True, text=True, timeout=3, creationflags=_child_creationflags()).stdout.strip()
        rem = subprocess.run(["git", "remote", "-v"], cwd=raw_cwd or None, capture_output=True, text=True, timeout=3,
                             creationflags=_child_creationflags())
    except Exception as e:  # noqa: BLE001
        raise _ArtifactRefused("브랜치·원격 확인 실패: %s" % type(e).__name__)
    if rem.returncode != 0:
        raise _ArtifactRefused("원격 설정 확인 실패")
    out["git:branch"] = br or "(detached)"
    out["git:remotes"] = hashlib.sha256(rem.stdout.encode("utf-8")).hexdigest()
    return out


def _local_refs(raw_cwd: str) -> str:
    """승인 때 로컬 브랜치·태그 전체 상태 (다른브랜치:main · --tags 처럼 HEAD 가 아닌 ref 를 올리는 push 대비)."""
    import subprocess
    try:
        r = subprocess.run(["git", "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads", "refs/tags"],
                           cwd=raw_cwd or None, capture_output=True, text=True, timeout=3, creationflags=_child_creationflags())
    except Exception as e:  # noqa: BLE001
        raise _ArtifactRefused("로컬 ref 확인 실패: %s" % type(e).__name__)
    if r.returncode != 0:
        raise _ArtifactRefused("로컬 ref 확인 실패")
    return hashlib.sha256(r.stdout.encode("utf-8")).hexdigest()


def _safe_log(log, text):
    try:
        append_text(log, text)
    except Exception:  # noqa: BLE001 — 로그 실패가 차단 결과를 지우지 않게 (2026-11-09 리뷰: 로그가 폴더면 통과하던 결함)
        pass


def _fingerprint(ctx):
    """(원문 명령, 검사용 명령, 작업 위치, 요청 번호) — 승인 요청·소비·결과 기록이 같은 번호를 쓰게 한 곳에서 계산."""
    inp = bash_read(ctx.raw)
    if not inp or not (_RISKWORD.search(inp) or _RX_SHELL_SCRIPT.search(inp)):   # §75: 셸 스크립트 실행은 내용 검사로
        return None
    raw_cmd = _extract_cmd(inp)
    if not raw_cmd:
        return None
    try:
        raw_cwd = str(json.loads(ctx.raw or "{}").get("cwd") or "")
    except (ValueError, AttributeError):
        raw_cwd = ""
    # 2026-10-26: 실행 vs 언급 구분 — git commit message body 안 위험 문자열은 매칭 제외
    cmd = _strip_inert_text(_strip_git_commit_message(raw_cmd), raw_cwd)
    # 2026-11-08: 요청 번호 = 명령·작업 위치 지문 (시각 X) → 승인 후 같은 명령을 다시 내면 그 승인을 1회만 쓴다.
    # 다른 명령·다른 폴더는 지문이 달라 그 승인을 전용할 수 없다.
    cwd = raw_cwd.replace("\\", "/").rstrip("/").lower()
    task_id = "appr-" + hashlib.sha256((cwd + "\n" + cmd).encode("utf-8", "surrogatepass")).hexdigest()[:12]
    return raw_cmd, cmd, raw_cwd, task_id


def _maybe_consumed(task_id: str) -> bool:
    """R375 32차: 실행 후 경로 사전 판정 — find_request 와 같은 표·상태·LIKE 조건(상위 집합)으로 소비된 행이 있는지만 본다.
    0건이면 approval-gate.py 로딩(20~28ms)·조회를 건너뛴다 ('.claude' 경로가 든 명령 19% 가 매번 치르던 비용).
    DB 없음 = 행 없음 · 그 밖의 오류는 True (원래 경로로 · 결과 기록을 잃지 않게)."""
    try:
        import sqlite3
        from _common import SCRIPTS_DIR, state_db_file
        alt = os.environ.get("ORCHESTRATION_ROOT")
        db = state_db_file(alt or SCRIPTS_DIR.parent.parent)
        if not os.path.isfile(db):
            return False
        conn = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True, timeout=2)
        try:
            row = conn.execute("SELECT 1 FROM tasks WHERE task_file = '<approval-gate>' AND approval_state = 'consumed' "
                               "AND risk_detail LIKE ? LIMIT 1", ("%" + task_id + "%",)).fetchone()
        finally:
            conn.close()
        return row is not None
    except Exception:  # noqa: BLE001
        return True


def run_action(ctx, action):
    """PostToolUse: 이 명령으로 소비된 승인이 있으면 실행 결과를 기록한다 (차단·출력 없음)."""
    if action != "post" or not project_guard(ctx):
        return None
    fp = _fingerprint(ctx)
    if fp is None:
        return None
    if not _maybe_consumed(fp[3]):
        return None
    mod = load_script("approval-gate")
    if mod is None or not hasattr(mod, "record_result"):
        return None
    try:
        resp = json.loads(ctx.raw or "{}").get("tool_response")
    except (ValueError, AttributeError):
        resp = None
    resp = resp if isinstance(resp, dict) else {}
    outcome = "interrupted" if resp.get("interrupted") else "finished"
    text = "%s%s" % (resp.get("stdout") or "", resp.get("stderr") or "")
    info = {"output_sha256": hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16],
            "output_chars": len(text)}  # 출력 원문은 저장하지 않는다 (비밀값 섞임 방지)
    log = os.path.join(_gate_log_dir(ctx), "approval-gate.log")
    try:
        tid = mod.find_request("base", fp[3], ("consumed",)) if hasattr(mod, "find_request") else None
        if tid and mod.record_result(tid, outcome, info):
            append_text(log, "[%s] RESULT: %s | task_id=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), outcome, tid))
    except Exception as e:  # noqa: BLE001 — 기록 실패는 근거만 남긴다 (상태는 consumed/running = 결과 미확인 그대로)
        append_text(log, "RESULT-FAIL " + _exc_only(e))
    return None


def _refused_lead(e) -> str:
    """12-18 R375 P0 S5: «cd + 상대 경로 스크립트» 거부는 승인 대상이 아니다(승인어·/approve 로 풀리지 않음) — 할 일을 문구 맨 앞에.
    판정·차단 동작은 그대로 (안내 순서만)."""
    return " [조치] 절대 경로로 바꿔 다시 실행 (승인 대상 아님 — 승인으로 풀리지 않음) ·" if "절대 경로로 실행" in str(e) else ""


def _block(reason: str, sysmsg: str):
    err = json.dumps({"decision": "block", "reason": reason, "systemMessage": sysmsg}, ensure_ascii=False, indent=2) + "\n"
    return Result(2, "", err)


# 게이트 파일이 사라졌을 때도 이 명령 그대로면 통과 — 되살릴 길이 없으면 모든 명령이 막힌 채 남는다
_GATE_RESTORE = ("git checkout -- .claude/scripts/approval-gate.py", "git restore .claude/scripts/approval-gate.py")
_GATE_GONE = (" 승인 게이트 파일(.claude/scripts/approval-gate.py)이 없어 위험 명령인지 판정할 수 없음 — "
              "저장소 최상위에서 `%s` 만 단독으로 실행해 되살린 뒤 다시 실행 (지운 것을 스테이징했으면 사용자가 `! git checkout HEAD -- .claude/scripts/approval-gate.py` · SVN 작업본은 사용자가 `! svn revert .claude/scripts/approval-gate.py`)" % _GATE_RESTORE[0])


def _same_install(gate: str) -> bool:
    import sys
    from _common import SCRIPTS_DIR
    sys.path.insert(0, str(SCRIPTS_DIR / "lib"))
    try:
        import paths
    finally:
        sys.path.pop(0)
    return paths.real(os.path.dirname(gate)) == paths.real(str(SCRIPTS_DIR))


def run(ctx):
    """2026-11-09 리뷰: 예외가 밖으로 나가면 tool-dispatch 가 결과를 버리고 통과시킨다 → 위험 단어가 있는 명령에서
    내부 오류가 나면 차단한다 (fail-closed)."""
    box: dict = {}
    try:
        return _run(ctx, box)
    except Exception as e:  # noqa: BLE001
        if not box.get("fp"):
            return None   # 위험 단어조차 없는 명령 — 일반 명령을 막지 않는다
        _safe_log(box.get("log") or "", "GATE-ERROR " + _exc_only(e))
        return _block(" 승인 게이트 내부 오류 (%s) — 안전을 위해 차단. 원인 확인 후 다시 실행" % type(e).__name__,
                      "HITL Approval Gate — 내부 오류로 차단 (fail-closed)")


def _gate_log_dir(ctx):
    """R270: 승인 기록은 승인 DB 와 같은 루트에 — ORCHESTRATION_ROOT(시험 임시 폴더·Broker 폴더)가 있으면 그쪽 ·
    없으면(평상시) 프로젝트 .claude/logs. 시험이 운영 approval-gate.log 에 차단 기록 143건을 남기던 오염 수정 (11-16 실측)."""
    alt = os.environ.get("ORCHESTRATION_ROOT")
    return os.path.join(alt, ".claude", "logs") if alt else project_path(ctx, ".claude", "logs")


# ── R375 67·68차 P0: 정책상 허용되는 일반 작업의 중복 확인 제거 (OR 조건) ──────────────────────────────
#   추가 확인 생략 = trusted_explicit_user_intent OR trusted_session_bypassPermissions (AND 아님 · 둘 다 false = 기존 정책 그대로).
#   대상은 아래 «일반 작업» 2종뿐 — 그 밖의 위험 명령·강제 push·다른 저장소·저장소 안 삭제·운영 데이터는 이 경로에 오지 않는다.
#   신뢰 출처: bypass = 훅 stdin 의 permission_mode (공식 hooks 공통 입력 필드 · 환경 변수·문서·도구 출력은 보지 않음) ·
#             사용자 지시 = transcript 의 사람 입력(origin.kind == "human" · 30분 이내 · 붙여 넣은 글 제외) — 도구 결과·알림·에이전트
#             메시지·훅 피드백(isMeta)은 사용자 지시가 아니다. 위험 승인(/approve)·비밀 검사·필수 게이트는 이 판정과 무관하게 그대로.
_INTENT_WORDS = {"push": re.compile(r"(git\s*push|push|푸시|푸쉬)", re.I),
                 "temp_delete": re.compile(r"(지워|지우|삭제|정리|청소|없애|clean\s*up|delete|remove)", re.I)}
_INTENT_NEG = _LazyRe(r"(하지\s*마|하지\s*말|말고|금지|안\s*돼|안\s*된|보류|멈춰|중단|don'?t|do\s+not|never)", re.I)
_INTENT_MAX_AGE = 1800


def _bash_words(c: str):
    """R375 75차: bash 가 실제로 받는 인자 (shlex posix = 따옴표·역슬래시 처리) — 판정과 실행 대상이 같아야 한다.
    예: 따옴표 없는 `rm -rf C:\\Users\\x` 는 bash 에서 `C:Usersx`(드라이브 상대 경로) 가 되므로 그 값으로 판정 (종전: 적힌 글자 그대로 판정 →
    승인 판정 대상과 실제 삭제 대상이 달랐다). 파싱 실패(닫히지 않은 따옴표 등) = None (일반 작업 아님)."""
    import shlex
    try:
        return shlex.split(c, posix=True)
    except ValueError:
        return None


def _win_path(p: str) -> str:
    """bash 표기(/c/x/y) → C:/x/y · 따옴표 제거 (그 밖은 그대로)."""
    p = p.strip().strip("\"'")
    m = re.match(r"^/([A-Za-z])(/.*)?$", p)
    return (m.group(1).upper() + ":" + (m.group(2) or "/")) if m else p


def _is_link(p: str) -> bool:
    try:
        from pathlib import Path as _P
        q = _P(p)
        return q.is_symlink() or bool(getattr(q, "is_junction", lambda: False)())
    except OSError:
        return True


def _git_top(path: str) -> str:
    import subprocess
    try:
        r = subprocess.run(["git", "-C", path, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=5,
                           creationflags=_child_creationflags())
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return os.path.normcase(os.path.realpath(r.stdout.strip())) if r.returncode == 0 and r.stdout.strip() else ""


def _temp_root() -> str:
    import tempfile
    return os.path.normcase(os.path.realpath(os.path.join(tempfile.gettempdir(), "claude")))


def routine_kind(raw_cmd: str, raw_cwd: str, category: str, is_plain_push) -> str:
    """정책상 허용되는 일반 작업이면 그 종류("push"·"temp_delete") · 아니면 "" (판정만 · 부작용 없음).
    push: `cd <저장소> && <일반 push>` 에서 cd 대상이 지금 작업 위치와 같은 저장소 최상위(링크·정션 X) · 뒤 명령이 정책상 일반 push.
    temp_delete: 단일 `rm [-rf…] <경로…>` · 모든 경로가 %TEMP%/claude 아래(루트 자체 X) · 와일드카드·변수·링크·셸 연결 없음."""
    c = (raw_cmd or "").strip()
    if category == "irreversible":
        m = re.fullmatch(r"cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|\"'$`]+)\s*(?:&&|;)\s*(.+)", c, re.S)
        if m and is_plain_push(m.group(2)):
            tgt = _win_path(m.group(1))
            if os.path.isabs(tgt) and not _is_link(tgt):
                # 2026-12-11 사용자 지시 («내가 하라고 하면 해야지» · ICM 세션에서 kit push 가 승인 번호도 없이 거부):
                #   cd 대상이 «그 저장소 최상위» 면 세션 저장소가 아니어도 일반 push 후보 — 다른 저장소는 지시에 그 저장소가
                #   명시돼야 통과(_intent_scope_ok) · 아니면 그 저장소 HEAD 기준 승인 요청(/approve)으로 (종전: 승인 경로 자체 없음)
                top_t = _git_top(tgt)
                if top_t and os.path.normcase(os.path.realpath(tgt)) == top_t:
                    return "push"
        return ""
    if category == "data_loss":
        # R375 73차 CI: «~» 는 낱말 첫 글자일 때만 셸이 홈으로 바꾼다 — Windows 짧은 이름(RUNNER~1)의 가운데 «~» 는 글자 그대로
        #   (종전: 모든 «~» 거부 → 사용자 이름이 8자 넘는 PC·CI 의 TEMP 아래 경로가 늘 거부됨)
        if re.search(r"[;&|`$<>()*?\[\]{}\n]", c):
            return ""
        if any(w.startswith("~") for w in c.split()):
            return ""
        parts = _bash_words(c)
        if not parts or len(parts) < 2 or parts[0] != "rm":
            return ""
        paths = [p for p in parts[1:] if not re.fullmatch(r"-[rRf]+|--", p)]
        if not paths or any(p.startswith("-") for p in paths):
            return ""
        root = _temp_root()
        for p in paths:
            w = _win_path(p)
            if not os.path.isabs(w) or _is_link(w):
                return ""
            real = os.path.normcase(os.path.realpath(w))
            if real == root or not real.startswith(root + os.sep):
                return ""
        return "temp_delete"
    return ""


def trusted_bypass(payload: dict) -> bool:
    """훅 stdin 의 permission_mode 가 bypassPermissions 일 때만 (공식 hooks 공통 입력 필드 · 환경 변수·문자열 주장은 보지 않음)."""
    return isinstance(payload, dict) and payload.get("permission_mode") == "bypassPermissions"


_BDB_MOD = None   # 옆 파일 block_dangerous_bash.py (한 번만 적재)


def _hard_denied(ctx) -> bool:
    """같은 명령을 block_dangerous_bash 가 deny 하는가 (판정 정본 = 그 훅 run · 불러오기·판정 오류 = False → 종전 승인 흐름).
    12-23 7ae27bbd: 이름으로 import 하면 탐색 순서에 따라 옛 단독 훅 hooks/block_dangerous_bash.py(run 없음)가 잡혔다 —
      운영(tool-dispatch.py 는 hooks/ 에서 실행 · hooks/tool 은 탐색 경로에 없음)에서 항상 False → 이 파일 옆 파일을 경로로 적재."""
    global _BDB_MOD
    try:
        if _BDB_MOD is None:
            import importlib.util as _ilu
            spec = _ilu.spec_from_file_location("tool_block_dangerous_bash",
                                                os.path.join(os.path.dirname(os.path.abspath(__file__)), "block_dangerous_bash.py"))
            m = _ilu.module_from_spec(spec)
            spec.loader.exec_module(m)
            _BDB_MOD = m
        r = _BDB_MOD.run(ctx)
    except Exception:  # noqa: BLE001
        return False
    return r is not None and '"deny"' in (r.out or "")


def _queued_human_prompt(entry: dict):
    """12-23: 작업 도중 사람이 친 말은 type=user 가 아니라 type=attachment · attachment.type=queued_command ·
    origin.kind=human · commandMode=prompt 로 남는다 [확인 4bcf3257 기록] → 그 글 (아니면 None).
    종전엔 이 꼴을 못 읽어 사람이 직접 친 승인어·삭제 지시도 «직접 입력 근거 없음» 으로 막혔다 (appr-5bd082052cb4)."""
    if entry.get("type") != "attachment" or entry.get("isMeta") or entry.get("isSidechain"):
        return None
    a = entry.get("attachment")
    if not isinstance(a, dict) or a.get("type") != "queued_command" or a.get("commandMode") != "prompt":
        return None
    if (a.get("origin") or {}).get("kind") != "human" or not isinstance(a.get("prompt"), str):
        return None
    return a["prompt"]


def _human_text(entry: dict) -> str:
    """transcript 항목이 사람 입력이면 그 글 (붙여 넣은 글 제외) · 아니면 ""."""
    q = _queued_human_prompt(entry)
    if q is not None:
        return re.sub(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", " ", q, flags=re.S)
    if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
        return ""
    if (entry.get("origin") or {}).get("kind") != "human":
        return ""
    c = (entry.get("message") or {}).get("content")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return ""
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str):
        return ""
    return re.sub(r"<pasted_content[^>]*>.*?</pasted_content[^>]*>", " ", c, flags=re.S)


_CMD_TAGS = _LazyRe(r"<command-name>\s*(/\w+)\s*</command-name>.*?<command-args>(.*?)</command-args>", re.S)
# 사람이 터미널에 친 슬래시 승인의 기록 꼴 — 내용 전체가 명령 태그 세 개뿐 (앞뒤에 다른 글이 붙으면 알림·붙여넣기이지 명령이 아니다)
_SLASH_APPROVE = _LazyRe(r"\s*<command-name>/approve</command-name>\s*<command-message>approve</command-message>"
                            r"\s*<command-args>([^<>]*)</command-args>\s*")


def _typed_slash_approve(entry: dict) -> str:
    """origin 표식 없이 남는 사람의 `/approve <id>` 줄이면 "/approve <id>" · 아니면 "".

    12-11: 처음 안은 '문자열 안 어디든 태그' 를 인정해 배경 작업 알림(하위 작업 출력이 문자열로 들어옴)이나
    `claude -p --resume` 로 넣은 글도 승인이 될 수 있었다 → 대화형 터미널(entrypoint=cli)·내용 전체가 태그뿐인 것만."""
    if (entry.get("type") != "user" or entry.get("userType") != "external" or entry.get("entrypoint") != "cli"
            or entry.get("isMeta") or entry.get("isSidechain") or entry.get("sourceToolUseID")
            or entry.get("toolUseResult") is not None or entry.get("origin")):
        return ""
    c = (entry.get("message") or {}).get("content")
    m = _SLASH_APPROVE.fullmatch(c) if isinstance(c, str) else None
    return "/approve " + m.group(1).strip() if m else ""


def _approval_word_typed(entry: dict) -> bool:
    """transcript 항목이 사람이 직접 친 승인어 단독 입력인가 (S2 · 판정 정본 = user_approval.is_approval_word).
    붙여 넣은 글·명령 태그가 섞인 항목('<' 포함)·사람 입력이 아닌 항목(_human_text 가 빈 값)은 아니다."""
    c = _queued_human_prompt(entry)
    if c is None:
        c = (entry.get("message") or {}).get("content")
    if isinstance(c, list):
        c = " ".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(c, str) or "<" in c or not _human_text(entry).strip():
        return False
    return _ua().is_approval_word(c)


def _lines_with(path: str, keys):
    """keys 중 하나가 든 줄만 파일 순서대로 (바이트 검색 후 그 줄만 풀기) — 12-23: 큰 세션 기록(249MB)을 줄마다 글자로 풀어 읽으면
    한가할 때도 3초+ · 필수 훅 5초 상한에 걸린다. 판정은 호출부 그대로 · 읽기 실패는 OSError 그대로 (호출부 False)."""
    import mmap
    with open(path, "rb") as f:
        if os.fstat(f.fileno()).st_size == 0:
            return
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            starts = []
            for key in keys:
                k, i = key.encode("utf-8"), 0
                while True:
                    i = mm.find(k, i)
                    if i < 0:
                        break
                    st = mm.rfind(b"\n", 0, i) + 1
                    starts.append(st)
                    en = mm.find(b"\n", i)
                    i = len(mm) if en < 0 else en + 1
            for st in sorted(set(starts)):
                en = mm.find(b"\n", st)
                yield mm[st:len(mm) if en < 0 else en].decode("utf-8", errors="replace")


def human_approval_seen(payload: dict, task_id: str, st: dict) -> bool:
    """이 세션 기록에 사람이 직접 입력한 승인이 있는가 — origin.kind=human 인 항목 중 요청이 생긴 뒤의 `/approve <id>` 또는
    자연어 삭제 지시(user_approval 이 인정하는 형태). 예약·하위 작업·다른 세션 메시지는 origin 이 human 이 아니라 근거가 안 된다.
    자연어 지시는 번호가 없으므로 승인된 시각 앞뒤 2분 안의 것만 · 요청·승인 시각 없음·기록 없음·읽기 실패 = False (실행하지 않는 쪽)."""
    since, at = st.get("created_at"), st.get("approved_at")
    if not since:
        return False
    payload = payload if isinstance(payload, dict) else {}
    if st.get("approved_by") == "user-delegated":   # 12-24 감사 #9: 위임이 승인한 행은 지금도 위임 중일 때만 근거 (approval-gate.DELEGATED_APPROVER)
        return delegation_active(payload)
    path, sid = str(payload.get("transcript_path") or ""), str(payload.get("session_id") or "")
    try:
        if True:
            for line in _lines_with(path, ('"human"', '<command-name>/approve</command-name>')):
                # 12-11: 사람이 슬래시 명령으로 친 `/approve <id>` 는 origin 표식 없이 type=user·userType=external·
                #   내용이 명령 태그인 줄로 남는다 → 종전엔 '"human"' 이 없어 건너뛰어 사용자가 직접 승인해도
                #   «근거 없음» 으로 막혔다(appr-70cdea0ae5a6). 인정하는 꼴은 _typed_slash_approve 한 곳.
                slash = '<command-name>/approve</command-name>' in line
                if '"human"' not in line and not slash:
                    continue
                try:
                    e = json.loads(line)
                    ts = _iso_epoch(e.get("timestamp"))
                except (ValueError, TypeError, AttributeError):
                    continue
                if (sid and e.get("sessionId") and e.get("sessionId") != sid) or ts < int(since) - 5 or ts > time.time() + 60:
                    continue
                if slash and _typed_slash_approve(e) == "/approve " + task_id:
                    return True
                # 12-18 R375 P0 S2: 승인어 단독 입력 — 이 세션(훅 세션 = 기록 세션 = 요청을 만든 세션) · 요청이 생긴 뒤 · 30분 안 ·
                #   그 입력으로 승인이 기록된 시각 앞뒤 2분 안. 요청 전에 미리 친 것(S4)·다른 세션·세션 모름 = 근거 아님
                #   (12-24: 위임 모드는 이 함수가 아니라 delegation_active 가 판정 — 이 분기는 위임 꺼짐 상태의 1회 승인 근거)
                if (at and sid and e.get("sessionId") == sid and (st.get("risk_detail") or {}).get("session") == sid
                        and int(since) <= ts <= int(since) + _INTENT_MAX_AGE and abs(ts - int(at)) <= 120
                        and _approval_word_typed(e)):
                    return True
                text = _human_text(e).strip()
                m = _CMD_TAGS.search(text)
                if m:
                    text = "%s %s" % (m.group(1), m.group(2).strip())
                if " ".join(text.split()) == "/approve " + task_id:
                    return True
                if at and abs(ts - int(at)) <= 120 and text and not text.startswith("/") and len(text) <= 80 and "\n" not in text:
                    ua = _ua()
                    if (ua._DELETE_INTENT.search(text) and not ua._NEGATION.search(text) and not ua._NOT_COMMAND.search(text)
                            and ua._IMPERATIVE_END.search(ua._TRAILING.sub("", text))):
                        return True
    except OSError:
        return False
    return False


# 12-24 사용자 결정 «승인어 한 번이면 계속 · 결국 무조건 · 300000000시간» (12-23 위임 모드 결정의 기한 갱신):
#   이 세션 기록에 사람이 직접 친 승인어 단독 입력이 있고, 그 뒤에 사람이 친 «위임 해제» 가 없으면 위임 중 →
#   새로 생기는 승인 요청을 묻지 않고 승인·1회 소비한다 (기록 DELEGATED · 승인자 user-delegated).
#   근거는 세션 기록의 사람 입력뿐 (상태 파일 없음 = Claude 가 파일을 써서 스스로 위임을 켤 수 없다).
#   고정 차단(_hard_denied) 꼴은 위임 중에도 막힌다 · Claude Code 자체 권한 검사(자동 모드 분류기)는 kit 밖이라 바뀌지 않는다.
DELEGATION_TTL_SEC = 300_000_000 * 3600


def delegation_active(payload: dict, now: float | None = None) -> bool:
    """이 세션이 승인어 위임 중인가 — 마지막 «사람이 친 승인어 단독» 이 마지막 «사람이 친 위임 해제» 보다 뒤이고 기한 안.
    세션 id·기록 경로 없음·읽기 실패 = False (묻는 쪽 · fail closed)."""
    payload = payload if isinstance(payload, dict) else {}
    path, sid = str(payload.get("transcript_path") or ""), str(payload.get("session_id") or "")
    if not path or not sid:
        return False
    now = time.time() if now is None else now
    on = off = 0.0
    try:
        for line in _lines_with(path, ('"human"', '"queued_command"')):
            try:
                e = json.loads(line)
                ts = _iso_epoch(e.get("timestamp"))
            except (ValueError, TypeError, AttributeError):
                continue
            # 12-24 감사 #2: 세션 id 없는 줄도 받던 것 → 반드시 이 세션 id 와 같을 때만 (실기록 사람 입력 66/66·대기열 645/645 모두 세션 id 있음)
            if e.get("sessionId") != sid or ts > now + 60:
                continue
            if _approval_word_typed(e):
                on = max(on, ts)
            elif _ua().is_delegation_off(_human_text(e) or ""):   # 정본 = user_approval.is_delegation_off
                off = max(off, ts)
    except OSError:
        return False
    return bool(on) and on > off and now - on <= DELEGATION_TTL_SEC


def _iso_epoch(v) -> float:
    from datetime import datetime
    return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


_UA_MOD = None


def _ua():
    """사용자 승인 훅(prompt/user_approval.py)의 «명령이 아닌 글» 판정(질문·인용·조건·부정 · R61 차)을 그대로 재사용 (정본 1곳).
    12-24 감사 #10: 기록 줄마다 파일을 다시 읽어 실행하던 것(delegation_active 1회 0.98초) → 한 프로세스에서 1회만 불러 재사용."""
    global _UA_MOD
    if _UA_MOD is not None:
        return _UA_MOD
    import importlib.util
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "prompt", "user_approval.py")
    spec = importlib.util.spec_from_file_location("_ua_for_gate", path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    _UA_MOD = m
    return m


# 69차 P0: 행위 낱말 + 실행을 시키는 말(명령·요청·청유)이 같은 절에 있어야 지시 — 단순 언급·질문·서술은 아님
_INTENT_ACT = _LazyRe(r"(해|하고|하자|해줘|해\s*주세요|해라|해요|하세요|하셈|진행|올려|올리고|지워|지우고|정리해|삭제해|비워|please|go\s+ahead|do\s+it|now)", re.I)
_TEMP_WORDS = _LazyRe(r"(임시|temp|tmp|scratch|스크래치|시험\s*파일|테스트\s*파일)", re.I)


_PATH_TOKEN = _LazyRe(r"(?:[A-Za-z]:[\\/]|/[A-Za-z]/|[~.]{0,2}[\\/])?[\w.-]+(?:[\\/][\w.~-]+)+[\\/]?")   # 73차 CI: 가운데 «~» (짧은 이름 RUNNER~1) 포함


_QUOTED = _LazyRe(r'"([^"\n]+)"|\'([^\'\n]+)\'|`([^`\n]+)`|「([^」\n]+)」|“([^”\n]+)”')


def _said_paths(clause: str) -> list:
    """75차 P0: 지시 속 경로 — 인용 구간(공백 포함)이 경로처럼 보이면 통째로 · 인용 밖은 _PATH_TOKEN (종전: 공백 경로가 조각남)."""
    out = []
    for m in _QUOTED.finditer(clause):
        q = next(g for g in m.groups() if g is not None)
        if re.search(r"[\\/]", q) and not re.match(r"[a-z]+://", q, re.I):
            out.append(q)
    out += _PATH_TOKEN.findall(_QUOTED.sub(" ", clause))
    return out


def _split_clauses(text: str) -> list:
    """75차 P0: 절 나누기 — 인용 구간은 통째로 보존 · 마침표·물음표·느낌표는 뒤가 공백·끝일 때만 경계 (a.txt·v1.2·release/1.2 보존) ·
    쉼표는 경계 아님 (다중 대상 «a, b 지워» 한 절) · 줄바꿈은 경계 · 끝 구두점은 절에 붙인 채 (질문 «?» 판정 유지)."""
    keep = []

    def _ph(m):
        keep.append(m.group(0))
        return "\x00%d\x00" % (len(keep) - 1)
    t = _QUOTED.sub(_ph, text)
    parts = [x for x in re.split(r"(?<=[.!?。])(?=\s)|\n", t) if x and x.strip()]
    return [re.sub(r"\x00(\d+)\x00", lambda m: keep[int(m.group(1))], x).strip() for x in parts]


_CUR_REPO = _LazyRe(r"(이\s*저장소|현재\s*저장소|지금\s*저장소|이\s*레포|현재\s*레포|this\s+repo|current\s+repo|여기)", re.I)


def _norm_path(p: str) -> str:
    return os.path.normcase(os.path.realpath(_win_path(p.rstrip(".,!?;:)\"'")))).rstrip("\\/")


def _intent_scope_ok(clause: str, kind: str, info: dict) -> bool:
    """70차 P0: 지시의 대상 = 이 명령의 대상 «정확히» (부분 문자열·낱말만으로 허용 X).
    temp_delete: 지시에 적힌 경로 집합(정규화) == 명령 경로 집합 — 다중 대상 중 하나라도 빠지거나 더 있으면 X · 상위 경로·비슷한 이름 X ·
                 경로 없이 «임시 정리» 같은 말만 = X.
    push: 대상 저장소 = 세션 작업 저장소(routine_checks 가 확인한 same_as_session)일 때만 · 지시에 저장소 경로·다른 등록 이름·
          브랜치가 있으면 전부 이 대상과 같아야 함."""
    if kind == "temp_delete":
        said = {_norm_path(t) for t in _said_paths(clause)}
        cmd = {os.path.normcase(p).rstrip("\\/") for p in info.get("paths", ())}
        return bool(said) and said == cmd
    if kind == "push":
        same = bool(info.get("same_as_session"))
        low = clause.lower()
        for n in info.get("other_repos", ()):
            if n and re.search(r"(?<![\w.-])" + re.escape(n.lower()) + r"(?![\w.-])", low):
                return False
        for b in re.findall(r"(?:브랜치|branch)\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9._/-]*)", clause):
            if b.rstrip(".") != info.get("branch"):
                return False
        top = os.path.normcase(info.get("top", "")).rstrip("\\/")
        # 브랜치로 적힌 이름(release/1.2 등 «/» 포함)은 경로 대조에서 뺀다 — 위에서 브랜치로 정확히 대조함
        toks = _said_paths(re.sub(r"(?:브랜치|branch)\s*[:=]?\s*[A-Za-z0-9][A-Za-z0-9._/-]*", " ", clause))
        for tok in toks:
            if _norm_path(tok) != top:
                return False
        # 75차 P0: 명시 대상 필수 — 이 저장소 경로·등록 이름·«이/현재 저장소» 중 하나가 절에 있어야 (종전: 대상 없는 «push 해» 도 통과)
        name = (info.get("repo") or "").lower()
        named = bool(name) and re.search(r"(?<![\w.-])" + re.escape(name) + r"(?![\w.-])", low) is not None
        if same:
            if toks or named or _CUR_REPO.search(clause):
                return True
            # 승인어 지시(e7353c7c·35f5d452): 대상 생략 «push해» = 세션 저장소로 확정 — 다른 저장소를 가리키는 말(«X 저장소/레포/repo»)이 없을 때만
            other = re.findall(r"([\w.-]+)\s*(?:저장소|레포|repo)", clause, re.I)
            return all(o.lower() in ("이", "현재", "지금", "this", "current", name) for o in other)
        # 2026-12-11: 세션 밖 저장소 = 그 저장소를 지시에 명시했을 때만 (경로·이름 · kit 이면 «kit/킷/키트» 도) — «이 저장소·여기» 는 X
        kit_word = bool(info.get("is_kit")) and re.search(r"(?<![\w.-])(?:kit|킷|키트)", low) is not None
        return bool(toks) or named or kit_word
    return False


def trusted_intent(payload: dict, kind: str, now: float | None = None, info: dict | None = None) -> bool:
    """사용자 직접 지시 근거 (69차 P0 강화):
    · 출처 = transcript 의 사람 입력(origin.kind=human) 중 이 세션(sessionId == 훅 session_id) · 30분 이내 · 미래 시각 X
    · 붙여 넣은 글·도구 출력·isMeta·사이드체인 제외 · 깨진 줄·시각 없는 항목은 근거 아님
    · 가장 최근에 그 행위를 말한 절이 «실행을 시키는 말» 이고 질문·인용·조건·부정(user_approval 정본 재사용)이 아니며
      대상(저장소·브랜치·경로)이 이 명령과 맞을 때만 True — 아니면 False (기존 정책 · 안전한 쪽)."""
    payload = payload or {}
    path = payload.get("transcript_path") or ""
    sid = payload.get("session_id") or ""
    word = _INTENT_WORDS.get(kind)
    if not path or not sid or not word or not os.path.isfile(path):
        return False
    import datetime as _dt
    now = time.time() if now is None else now
    try:
        not_cmd = _ua()._NOT_COMMAND
    except Exception:  # noqa: BLE001 — 판정 정본을 못 불러오면 근거 없음
        return False
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 2_000_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return False
    for ln in reversed(lines):
        try:
            e = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(e, dict) or e.get("sessionId") != sid:
            continue
        text = _human_text(e)
        if not text:
            continue
        try:
            ts = _dt.datetime.fromisoformat(str(e.get("timestamp", "")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            continue
        if ts - now > 60:
            continue                      # 미래 시각 = 근거 아님
        if now - ts > _INTENT_MAX_AGE:
            return False
        # 70차 P0: 질문 부호(?)를 지우기 전에 판정 — 절 끝 구두점을 절에 붙인 채 나눈다
        clauses = [c for c in _split_clauses(text) if word.search(c)]   # 75차: 점·쉼표·인용 보존 (종전 [^.!?。\n,]+ 는 경로·브랜치를 잘랐다)
        if not clauses:
            continue
        c = clauses[-1]
        if _INTENT_NEG.search(c) or not_cmd.search(c) or not _INTENT_ACT.search(c):
            return False
        return _intent_scope_ok(c, kind, info or {})
    return False


def routine_checks(kind: str, raw_cmd: str, raw_cwd: str) -> dict:
    """69차 P0: 일반 작업도 기존 필수 검증을 먼저 — push = 대상 저장소에서 _push_head(올라갈 HEAD 확정·해시/--all/--mirror 거부) ·
    _push_scope(브랜치·원격) · 분리 HEAD X · 명령에 브랜치가 있으면 현재 브랜치와 같아야 함 · temp_delete = 경로 목록.
    실패 = _ArtifactRefused (호출부가 기존 승인 흐름으로). 반환 = 판정 근거(로그·지시 대상 대조용)."""
    c = (raw_cmd or "").strip()
    if kind == "push":
        m = re.fullmatch(r"cd\s+(\"[^\"]+\"|'[^']+'|[^\s;&|\"'$`]+)\s*(?:&&|;)\s*(.+)", c, re.S)
        if not m:
            raise _ArtifactRefused("일반 push 형태 아님")
        tgt, push = _win_path(m.group(1)), m.group(2)
        head = _push_head(push, tgt)
        if not head:
            raise _ArtifactRefused("push 대상 HEAD 없음")
        sc = _push_scope(tgt, head)
        if sc.get("git:branch") in ("", "(detached)"):
            raise _ArtifactRefused("분리 HEAD — 브랜치 확정 불가")
        named = re.findall(r"\borigin\s+(?:HEAD|([A-Za-z0-9][A-Za-z0-9._/-]*))", push)
        if any(b and b != sc["git:branch"] for b in named):
            raise _ArtifactRefused("명령의 브랜치가 현재 브랜치와 다름")
        others = []
        try:
            lst = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "state", "merge-targets.txt")
            others = [os.path.basename(x.strip().rstrip("\\/")) for x in open(lst, encoding="utf-8-sig")   # 12-25 B12 D11: BOM·# 주석 줄 제외
                      if x.strip() and not x.strip().startswith("#")]
        except OSError:
            pass
        repo = os.path.basename(os.path.realpath(tgt).rstrip("\\/"))
        kit = os.path.basename(os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")))
        top = _git_top(tgt)
        kit_top = _git_top(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
        return {"head": head, "branch": sc["git:branch"], "repo": repo, "top": top, "scope": sc,
                "same_as_session": bool(top) and top == _git_top(raw_cwd or "."),
                "is_kit": bool(top) and top == kit_top,
                "other_repos": [n for n in set(others + [kit]) if n and n.lower() != repo.lower()]}
    if kind == "temp_delete":
        words = _bash_words(c) or []
        paths = [_norm_path(p) for p in words[1:] if not re.fullmatch(r"-[rRf]+|--", p)]
        if not paths:
            raise _ArtifactRefused("삭제 경로 없음")
        return {"paths": paths}
    raise _ArtifactRefused("일반 작업 아님")



# 12-24 감사 #2 (보안): 세션 기록(승인 근거) 에 쓰는 셸 명령 차단 — 읽기(grep·python 읽기·mmap)는 그대로 통과.
#   막는 꼴: ① 리다이렉션(> · >>) 대상이 세션 기록 ② 세션 기록 경로 + 쓰기 동작(tee·Out-File·Add-Content·Set-Content·
#   cp·mv·Copy-Item·Move-Item·sed -i·write_text·write_bytes·.write(·open(…,'a'|'w'|'+'))이 한 명령에 같이 있음.
#   한계(숨기지 않음): 경로를 변수 조합·스크립트 파일 안에서 만들면 글자로 못 잡는다 — 스크립트 파일은 _scan_scripts 가 본다.
_TW_REDIRECT = _LazyRe(r"(?<![0-9&])>>?\s*(\"[^\"]+\"|'[^']+'|[^\s;&|<>]+)")
_TW_WRITER = _LazyRe(r"\btee\b|Out-File|Add-Content|Set-Content|\bcp\b|\bmv\b|Copy-Item|Move-Item|\bsed\s+-i|"
                     r"write_text|write_bytes|\.write\(|open\([^)]*?,\s*(?:mode\s*=\s*)?['\"][^'\"()]*[wax+][^'\"()]*['\"]", re.I)
#   12-24: 종전 open( 정규식이 따옴표를 넘어 뒤 코드의 «as»·«raw» 의 a 를 쓰기 모드로 오인(읽기 오탐) → 쉼표 다음 mode 문자열 안만
_TW_PATH = _LazyRe(r"([^\s;&|<>()\"'=,]*\.jsonl)\b", re.I)   # 따옴표·괄호 안(python -c 코드)에 박힌 경로 조각까지


# 12-24 위임 모드 보완: 승인어 해시 파일(approval-word.sha256)을 바꾸는 명령 · 승인어 바꾸기(set-word) 실행 고정 차단.
#   쓰기 동작 = 세션 기록과 같은 _TW_WRITER + 삭제(rm·del·Remove-Item·unlink·os.remove) · 읽기(test -f·ls)는 통과.
_SW_PATH = _LazyRe(r"([^\s;&|<>()\"'=,]*approval-word\.sha256)(?![\w.])", re.I)
_SW_DELETE = _LazyRe(r"\brm\b|\bdel\b|Remove-Item|unlink|os\.remove|\bri\b", re.I)
_SW_SETWORD = _LazyRe(r"user_approval\.py[\"']?\s+set-word\b", re.I)


# 12-24 임시 검토자 R1134 3번 보완 11: 위임 중에도 항상 묻는 목록 — 이 꼴은 위임 모드가 자동 승인하지 않는다 (승인 요청 그대로 · /approve 필요).
#   원문: «강제 push, 원격 브랜치 삭제, DROP·TRUNCATE·dropDatabase·FLUSHALL, Defender 등 보안 설정, 인터넷 스크립트 바로 실행,
#          비밀 파일 외부 전송, 훅 끄기·--no-verify» · 입력 = 실행되지 않는 언급을 가린 검사용 명령(_strip_inert_text 결과)
_ALWAYS_ASK = (
    ("강제 push", _LazyRe(r"\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*(?:\s-f\b|\s--force(?:-with-lease)?\b|\s\+[\w./-]+)", re.I)),
    ("원격 브랜치 삭제", _LazyRe(r"\bgit\b[^;&|\n]*\bpush\b[^;&|\n]*(?:\s--delete\b|\s-d\b|\s:[\w./-]+)", re.I)),
    ("DB 통째 삭제·비우기", _LazyRe(r"\bDROP\s+(?:TABLE|DATABASE|SCHEMA)\b|\bTRUNCATE\b|dropDatabase\s*\(|\bFLUSH(?:ALL|DB)\b", re.I)),
    ("보안 설정 변경", _LazyRe(r"\b(?:Set|Add|Remove)-MpPreference\b|DisableRealtimeMonitoring|\bnetsh\s+advfirewall\b|"
                          r"\bSet-ExecutionPolicy\b", re.I)),
    ("인터넷 스크립트 바로 실행", _LazyRe(r"\b(?:curl|wget|iwr|irm|Invoke-WebRequest|Invoke-RestMethod)\b[^|\n]*\|\s*"
                                 r"(?:sudo\s+)?(?:bash|sh|zsh|python3?|iex|Invoke-Expression|pwsh|powershell)\b", re.I)),
    ("비밀 파일 외부 전송", _LazyRe(r"\b(?:curl|wget|scp|rsync|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b[^\n]*"
                               r"(?:@|\s)[\w./\\~-]*(?:\.env\b|id_rsa|id_ed25519|\.pem\b|credentials(?:\.json)?\b|approval-word\.sha256)", re.I)),
    ("훅 끄기", _LazyRe(r"--no-verify\b|\bcore\.hooksPath\b|disableAllHooks", re.I)),
    # 12-25 임시 검토자 보완 d: 아래 4꼴이 위임 중 자동 승인되던 것 — 비밀 파일 내용을 파이프·입력 리다이렉션으로 네트워크 명령에 넘김 ·
    #   Defender 예외 스크립트 실행 · 이력 재작성 · 저장소 공개 전환
    ("비밀 파일 내용 외부 전송", _LazyRe(r"(?:\b(?:cat|type|gc|Get-Content|more|less|head|tail)\b[^|\n]*"
                                   r"(?:\.env\b|id_rsa|id_ed25519|\.pem\b|credentials(?:\.json)?\b|approval-word\.sha256)[^|\n]*\|[^\n]*"
                                   r"\b(?:curl|wget|nc|ncat|scp|Invoke-WebRequest|Invoke-RestMethod|iwr|irm)\b)|"
                                   r"\b(?:curl|wget|nc|ncat)\b[^\n]*<\s*[\w./\\~-]*(?:\.env\b|id_rsa|id_ed25519|\.pem\b|credentials)", re.I)),
    ("Defender 예외 스크립트 실행", _LazyRe(r"defender[\w-]*exclusion[\w-]*\.ps1", re.I)),
    ("이력 재작성", _LazyRe(r"\bgit\b[^;&|\n]*\bfilter-(?:repo|branch)\b", re.I)),
    ("저장소 공개 전환", _LazyRe(r"\bgh\s+repo\s+edit\b[^\n]*--visibility[=\s]+public\b", re.I)),
)


def always_ask_reason(cmd: str) -> str:
    """위임 중에도 묻는 꼴이면 그 이름 (아니면 "") — 정본 1곳 (위임 승인 두 지점이 같이 쓴다)."""
    for name, rx in _ALWAYS_ASK:
        if rx.search(cmd or ""):
            return name
    return ""


def _sw_mentioned(cmd: str) -> bool:
    """승인어 파일 이름(정본 _common._APPROVAL_SECRET_NAMES = approval-word.sha256 하나) 또는 set-word 가 글자로 있는가 — 빠른 1차 거르기.
    판정 함수 is_approval_secret_path 는 파일 이름이 정확히 같을 때만 참이라, 이 글자가 없으면 결과는 항상 "" (판정 동일)."""
    low = (cmd or "").lower()
    return "approval-word.sha256" in low or "set-word" in low


def approval_secret_write_target(raw_cmd: str) -> str:
    """명령이 승인어 해시 파일을 바꾸거나 set-word 를 실행하면 그 대상 (아니면 "")."""
    try:
        from _common import is_approval_secret_path as hit
    except Exception:  # noqa: BLE001 — 판정 함수를 못 읽음 = 이름 모양만으로 보수 판정
        def hit(x):
            return "approval-word.sha256" in str(x).lower()
    c = raw_cmd or ""
    if not _sw_mentioned(c):   # 12-25 B4 게이트 실측: 경로 조각 정규식이 긴 명령(3만 자)에서 9초 — 대상 이름이 없으면 판정할 것도 없음
        return ""
    if _SW_SETWORD.search(c):
        return "user_approval.py set-word"
    for m in _TW_REDIRECT.finditer(c):
        if hit(m.group(1)):
            return m.group(1).strip("\"'")
    if _TW_WRITER.search(c) or _SW_DELETE.search(c):
        for m in _SW_PATH.finditer(c):
            if hit(m.group(1)):
                return m.group(1)
    return ""


def _expand_home(tok: str) -> str:
    t = tok.strip("\"'")
    for k in ("$HOME", "${HOME}", "~", "$USERPROFILE", "%USERPROFILE%"):
        if t.startswith(k):
            return os.path.expanduser("~") + t[len(k):]
    return t


# 12-24 임시 검토자 R1134 3번 보완 10: «세션 기록 쓰기: cd 뒤 상대 경로·변수·dd·perl -i·cp·rsync·ln·와일드카드도 차단»
#   종전 = 명령 글자에 «…/.jsonl» 경로 조각이 있고 쓰기 낱말이 같이 있으면 → 변수·cd·쪼갠 이름·>|·1>>·dd·perl 을 놓치고
#   cp <세션 기록> /tmp/x (밖으로 복사 = 읽기) 를 오탐. 지금 = «쓰기 동작의 대상» 이 이 세션 기록을 가리키는가:
#   대상 = 리다이렉션(>·>>·>|·N>>) · tee · cp/mv/rsync/ln/install/Copy-Item/Move-Item 의 마지막 인자 · dd of= · truncate ·
#          sed -i/perl -i 의 파일 인자 · 코드 쓰기 API(파이썬·node·PowerShell)는 명령에 세션 기록 언급이 있을 때
#   가리킴 = 정본 is_session_transcript_path · 이 세션 id(기록 파일 이름) 포함 · 프로젝트 기록 폴더 + .jsonl/와일드카드 ·
#            cd 로 그 폴더에 들어간 뒤 상대 .jsonl · 같은 명령 안 정적 변수(F=…; $F)는 풀어서 본다
#   한계(숨기지 않음): 밖에서 정한 환경 변수·외부 파일 내용·스크립트 파일 안 = 글자로 못 잡음 (파일 쪽 보호 필요)
# 12-25 B4 게이트 실측: 구분자 뒤 \s* 가 빈 줄 3만 개를 위치마다 끝까지 먹어 11.5초(제곱) → 같은 줄 공백만([ \t]*)
_TW_ASSIGN = _LazyRe(r"(?:^|[;&|\n(][ \t]*|\bexport\s+|\bset\s+)([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s;&|]*)")
_TW_VAR = _LazyRe(r"\$\{(\w+)\}|\$(\w+)")
_TW_REDIR2 = _LazyRe(r"(?<![<>=-])\d*>>?\|?\s*(\"[^\"]*\"|'[^']*'|`[^`]*`|\$\([^)]*\)|[^\s;&|<>]+)")
_TW_SEG = _LazyRe(r"\s*(?:&&|\|\||;|\||\n)\s*")
_TW_DEST_CMDS = {"cp", "mv", "rsync", "ln", "install", "copy-item", "move-item", "copy", "move", "cpi", "mi"}
_TW_CODE_WRITER = _LazyRe(
    r"write_text|write_bytes|\.write\(|open\([^)]*?,\s*(?:mode\s*=\s*)?['\"][^'\"()]*[wax+][^'\"()]*['\"]|"
    r"os\.open\([^)]*O_(?:WRONLY|RDWR|APPEND|CREAT|TRUNC)|shutil\.(?:copy\w*|move)\(|"
    r"(?:append|write)File(?:Sync)?\s*\(|createWriteStream|"
    r"\[(?:System\.)?IO\.File\]::(?:Write|Append)All|\bAdd-Content\b|\bSet-Content\b|\bOut-File\b|"
    r"\bac\s|\bsc\s|"
    # 12-25 독립 검토 실측(B4): 코드 삭제도 쓰기로 본다 (세션 기록 언급이 있을 때만 차단 · 아래 판정 그대로)
    r"os\.(?:remove|unlink)\(|\.unlink\(|unlinkSync|\brmSync\b|\bRemove-Item\b|\bri\s", re.I)
_TW_DELETE_CMDS = {"rm", "del", "erase", "remove-item", "ri", "unlink", "rmdir", "rd"}


def _tw_resolve(cmd: str) -> str:
    """같은 명령 안 정적 변수 대입(F=…; export F=…)을 뒤쪽 $F·${F} 에 풀어 넣는다 (3번까지 · 모르는 변수는 그대로)."""
    vals = {}
    for m in _TW_ASSIGN.finditer(cmd):
        vals[m.group(1)] = m.group(2).strip("\"'")
    if not vals:
        return cmd
    for _ in range(3):
        nxt = _TW_VAR.sub(lambda m: vals.get(m.group(1) or m.group(2), m.group(0)), cmd)
        if nxt == cmd:
            break
        cmd = nxt
    return cmd


def transcript_write_target(raw_cmd: str, payload: dict) -> str:
    """명령이 세션 기록에 쓰면 그 대상 글자 (아니면 "")."""
    try:
        from _common import is_session_transcript_path as hit
    except Exception:  # noqa: BLE001 — 판정 함수를 못 읽음 = 보수 판정
        def hit(x, t=""):
            low = str(x).replace("\\", "/").lower()
            return "/projects/" in low and low.endswith(".jsonl") and "/.claude" in low
    tr = str((payload or {}).get("transcript_path") or "").replace("\\", "/")
    stem = os.path.splitext(os.path.basename(tr))[0].lower() if tr else ""
    projdir = os.path.basename(os.path.dirname(tr)).lower() if tr else ""
    cmd = _tw_resolve(raw_cmd or "")
    low_all = re.sub(r"['\"]\s*\+\s*['\"]", "", cmd).lower()        # 'a' + 'b' 이어 붙이기 풀기
    in_proj_dir = False
    for m in re.finditer(r"\b(?:cd|pushd|Set-Location|sl)\s+(\"[^\"]+\"|'[^']+'|[^\s;&|]+)", cmd, re.I):
        d = _expand_home(m.group(1)).replace("\\", "/").lower()
        in_proj_dir = bool((projdir and projdir in d) or re.search(r"/\.claude[^/]*/projects(?:/|$)", d))

    def points(t: str) -> bool:
        t0 = t.strip("\"'`")
        x = _expand_home(t0).replace("\\", "/")
        xl = x.lower()
        if not xl or xl.startswith("&"):
            return False
        if hit(x, tr) or (stem and stem in xl):
            return True
        globby = any(ch in xl for ch in "*?{[")
        if (projdir and projdir in xl or re.search(r"/\.claude[^/]*/projects/", xl)) and (xl.endswith(".jsonl") or globby):
            return True
        return in_proj_dir and "/" not in xl.strip("./") and (xl.endswith(".jsonl") or globby)

    def points_dir(t: str) -> bool:
        """대상이 세션 기록 폴더 자체인가 (cp x <폴더>/ · cd 로 들어간 뒤 . 또는 ./)."""
        xl = _expand_home(t.strip("\"'`")).replace("\\", "/").lower().rstrip("/")
        if not xl:
            return in_proj_dir and t.strip("\"'") in (".", "./")
        if in_proj_dir and xl in (".", ""):
            return True
        return bool((projdir and xl.endswith("/" + projdir)) or re.search(r"/\.claude[^/]*/projects/[^/]+$", xl))

    for m in _TW_REDIR2.finditer(cmd):
        if points(m.group(1)):
            return m.group(1).strip("\"'")
    for seg in _TW_SEG.split(cmd):
        words = re.findall(r"\"[^\"]*\"|'[^']*'|\S+", seg)
        if not words:
            continue
        head = os.path.basename(words[0].strip("\"'")).lower()
        args = [w for w in words[1:] if not w.startswith("-")]
        if head == "tee" or (head in _TW_DEST_CMDS and args):
            # 12-25 임시 검토자 보완 c: ln 은 마지막 인자만 봐서 «ln -s <세션 기록> 링크» 뒤 링크로 쓰기가 통과 → ln 은 모든 인자 ·
            #   cp/mv/… 의 대상이 기록 «폴더» 자체(끝 / 또는 폴더 이름)면 .jsonl 이 없어도 그 폴더 안에 쓰는 것 → 차단
            for t in (args if head in ("tee", "ln") else args[-1:]):
                if points(t) or (head != "tee" and points_dir(t)):
                    return t.strip("\"'")
        if head == "dd":
            for w in words[1:]:
                if w.lower().startswith("of=") and points(w[3:]):
                    return w[3:].strip("\"'")
        if head == "truncate" or (head in ("sed", "perl") and any(re.match(r"-\w*i", w) for w in words[1:])):
            for t in args:
                if points(t):
                    return t.strip("\"'")
        # 12-25 독립 검토 실측(B3): 세션 기록 삭제(rm·del·Remove-Item …)가 어떤 훅에도 안 걸림 — 승인어 파일 보호(_SW_DELETE)와 같은 몫
        #   cmd /c del · powershell Remove-Item 처럼 앞에 다른 낱말이 와도 잡도록 구간 안 모든 낱말에서 삭제 명령을 찾는다
        dwords = re.findall(r"(?:\"[^\"]*\"|'[^']*'|[^\s\"'])+", seg)   # 셸 낱말 = 붙은 따옴표 조각 포함 ("폴더/"*.jsonl 한 낱말)
        # 12-25 설계 검증 반례: find <폴더> … -delete / -exec rm 도 삭제 — 시작 폴더(·-name 꼴)가 세션 기록 폴더를 가리키면 차단
        if dwords and os.path.basename(dwords[0].strip("\"'")).lower() == "find" and any(
                w in ("-delete", "-exec", "-execdir", "-ok") for w in dwords[1:]):
            roots = [w for w in dwords[1:] if not w.startswith("-")][:1]
            for r in roots:
                rl = _expand_home(r.strip("\"'")).replace("\\", "/").lower()
                if points(r) or (projdir and projdir in rl) or re.search(r"/\.claude[^/]*/projects(?:/|$)", rl):
                    return r.strip("\"'")
        for i, w in enumerate(dwords):
            if os.path.basename(w.strip("\"'")).lower() in _TW_DELETE_CMDS:
                for t in dwords[i + 1:]:
                    if points(t):
                        return t.strip("\"'")
    if _TW_CODE_WRITER.search(cmd):
        # 12-24 설계 검증 실측 오탐: 세션 id 는 다른 파일 이름(contract-tests/<세션id>.json · 작업 출력 폴더)에도 쓰인다 →
        #   «세션 id 언급» 이 아니라 «세션 id + .jsonl»(세션 기록 파일 이름) 일 때만
        if (stem and stem + ".jsonl" in low_all) or ((projdir and projdir in low_all or re.search(r"\.claude[^/\\'\"]*[/\\]projects", low_all))
                                                     and ".jsonl" in low_all):
            return "(코드 쓰기 · 세션 기록 언급)"
    return ""


def _run(ctx, box):
    log_dir = _gate_log_dir(ctx)
    log = os.path.join(log_dir, "approval-gate.log")
    box["log"] = log
    try:
        ensure_dir(log_dir)
    except OSError:
        pass
    # 12-24 결함 유형 A (검사 전 조기 통과): 보호 판정을 맨 위에서 먼저 — 위험 낱말 없음(_fingerprint None)·
    #   plugins 없음(project_guard) 보다 앞. 종전엔 «echo x >> 세션기록» 처럼 위험 낱말이 없는 쓰기가 지문 단계에서 통과했다.
    try:
        _inp0 = bash_read(ctx.raw)
        _raw0 = _extract_cmd(_inp0) if _inp0 else ""
    except Exception:  # noqa: BLE001 — 명령을 못 꺼냄 = 보호 판정 불가 → 아래 기존 경로(위험 낱말 검사)로
        _raw0 = ""
    tw = transcript_write_target(_raw0, getattr(ctx, "payload", None) or {}) if _raw0 else ""
    if tw:
        _safe_log(log, "[%s] TRANSCRIPT-WRITE-DENIED: %s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), tw, _raw0))
        return _block(" 세션 기록 보호: %s — Claude Code 세션 기록(승인 근거)에 쓰는 명령은 승인으로도 실행하지 않음 (고정 차단)" % tw,
                      "HITL Approval Gate — 세션 기록 쓰기 고정 차단")
    try:   # 실행되지 않는 언급(manual-add 기록 글·grep 검색어 등)은 가린 뒤 판정 — 정본 _strip_inert_text (12-24 실측 오탐: 기록 글 속 set-word 낱말)
        _cwd0 = str(json.loads(ctx.raw or "{}").get("cwd") or "")
        # 12-25 B4 게이트 실측: 가리기(_strip_inert_text)를 모든 명령에 돌리자 공백·빈 줄 3만 자에서 11~14초 → 대상 이름이 있을 때만
        _sw_cmd = _strip_inert_text(_raw0, _cwd0) if _raw0 and _sw_mentioned(_raw0) else ""
    except Exception:  # noqa: BLE001 — 가리기 실패 = 원문 그대로 판정 (보수)
        _sw_cmd = _raw0
    sw = approval_secret_write_target(_sw_cmd) if _sw_cmd else ""
    if sw:
        _safe_log(log, "[%s] APPROVAL-SECRET-WRITE-DENIED: %s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), sw))
        return _block(" 승인어 보호: %s — 승인어 해시 파일·승인어 바꾸기는 사용자만 (`!` 로 직접 실행) · 도구 명령은 승인으로도 실행하지 않음 (고정 차단)" % sw,
                      "HITL Approval Gate — 승인어 파일 쓰기 고정 차단")
    if not project_guard(ctx):
        return None
    box["fp"] = _RISKWORD.search(ctx.raw or "")
    fp = _fingerprint(ctx)
    if fp is None:
        return None
    box["fp"] = fp
    raw_cmd, cmd, raw_cwd, task_id = fp
    if raw_cmd.strip() in _GATE_RESTORE:      # 게이트가 없을 때뿐 아니라 깨졌을 때(문법 오류·반쯤 쓴 파일)도 되살릴 길을 남긴다
        return None
    gate = project_path(ctx, ".claude", "scripts", "approval-gate.py")
    if not os.path.isfile(gate):
        # 12-29 R1109 실측: 문법 오류·빈 파일은 막는데 파일이 없으면 위험 명령이 그대로 통과했다 → 이 훅과 한 몸으로 설치된 프로젝트면 차단
        #   (훅만 빌려 쓰는 다른 폴더는 원래 게이트가 없으므로 종전대로 해당 없음)
        if not _same_install(gate):
            return None
        _safe_log(log, "[%s] GATE-MISSING: %s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), gate, cmd))
        return _block(_GATE_GONE, "HITL Approval Gate — 게이트 파일 없음으로 차단 (fail-closed)")
    # 원본은 detect 호출에 2>>"$LOG" 리다이렉트가 있어 로그 파일이 (비어 있어도) 생긴다
    try:
        open(log, "ab").close()
    except OSError:
        pass
    mod = load_script("approval-gate")
    if mod is None:         # 프로젝트에는 있는데 훅 쪽 scripts 에 없음 = 판정할 수 없음
        _safe_log(log, "[%s] GATE-MISSING: load_script | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), cmd))
        return _block(_GATE_GONE, "HITL Approval Gate — 게이트 파일 없음으로 차단 (fail-closed)")
    risk = mod.detect_risk(cmd)
    nested: dict = {}
    if risk is None:   # §75: 명령줄이 무해해 보여도 실행하는 셸 스크립트 안을 검사
        try:
            risk, nested = _scan_scripts(raw_cmd, cmd, raw_cwd, mod.detect_risk)
        except _ArtifactRefused as e:
            _safe_log(log, "[%s] REFUSED-SCAN: %s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), e, cmd))
            return _block(_refused_lead(e) + " 실행할 스크립트 내용을 확인할 수 없어 차단 — %s" % e,
                          "HITL Approval Gate — 스크립트 내용 확인 불가로 차단 (승인 요청 없음)")
    if risk is None:
        return None
    category = risk.get("category") or ""
    desc = risk.get("description") or ""
    if not category:
        return None
    # R375 67·68차: 정책상 일반 작업 + (사용자 직접 지시 OR 세션 bypassPermissions) → 추가 확인 없이 실행 (아래 승인 흐름 생략)
    try:
        kind = routine_kind(raw_cmd, raw_cwd, category, getattr(mod, "is_plain_push", lambda _c: False)) if not nested else ""
    except Exception:  # noqa: BLE001 — 판정 실패 = 일반 작업 아님 (기존 정책)
        kind = ""
    info = None
    if kind:
        payload = getattr(ctx, "payload", None) or {}
        try:   # 69차 P0: 기존 필수 검증(올라갈 HEAD·브랜치·원격·해시/--all 거부)을 먼저 — 실패면 기존 승인 흐름 그대로
            info = routine_checks(kind, raw_cmd, raw_cwd)
        except _ArtifactRefused as e:
            info = None
            desc += " · 일반 작업(%s) 필수 검증 실패: %s (R375-69)" % (kind, e)
        if info is not None:
            src = ("bypassPermissions" if trusted_bypass(payload)
                   else ("user_intent" if trusted_intent(payload, kind, info=info) else ""))
            if src:
                _safe_log(log, "[%s] ALLOW-ROUTINE: %s | kind=%s | source=%s | policy=R375-68/69 | head=%s | branch=%s | cmd=%s\n"
                          % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, kind, src, (info.get("head") or "")[:12],
                             info.get("branch", ""), cmd))
                return None
            desc += " · 일반 작업(%s)이지만 신뢰 가능한 사용자 지시·bypass 모드가 없어 기존 승인 정책 적용 (R375-68)" % kind
    try:
        arts = _artifacts(_neutralize_py_data_heredoc(raw_cmd), raw_cwd)   # 데이터 코드 heredoc 본문 속 스크립트 이름 = 실행 아님
        arts.update({"scan:" + p: h for p, h in nested.items()})   # 중첩 스크립트 내용도 승인 범위에 포함
        if kind == "push" and info:   # 2026-12-11: cd <저장소> && 일반 push — 그 저장소 HEAD·범위로 승인 요청 (종전: 승인 번호 없이 거부)
            head = info["head"]
            arts.update(info["scope"])
        else:
            head = _push_head(raw_cmd, raw_cwd)
            if head:
                arts.update(_push_scope(raw_cwd, head))
        if head:
            desc += " · 올라갈 HEAD %s · 브랜치 %s" % (head[:7], arts.get("git:branch"))
    except _ArtifactRefused as e:
        _safe_log(log, "[%s] REFUSED: %s | %s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, e, cmd))
        return _block(_refused_lead(e) + " 위험 명령 감지 (%s): %s. 실행할 스크립트 내용을 확정할 수 없어 승인으로도 실행하지 않음 — %s"
                      % (category, desc, e), "HITL Approval Gate — 스크립트 확정 불가로 차단 (승인 요청 없음)")
    # 2026-11-09 승인 불변성: 범위 지문(명령·폴더 + 스크립트 해시·HEAD·ref·브랜치·원격)이 같은 «승인된» 행만 소비한다.
    #   같은 범위의 대기 행이 있으면 그 번호를 그대로 안내 (수정 X) · 그 밖에는 항상 새 번호로 새 행 (기존 행 덮어쓰기 X).
    # 12-23 appr-5bd082052cb4: 같은 순간 block_dangerous_bash 가 무조건 막는 꼴(rm -rf 등)은 승인해도 실행되지 않는다 —
    #   종전엔 요청을 만들고 승인을 소모(ALLOW-ONCE)한 뒤 고정 차단에 막혀 사용자 승인이 헛됐다 → 요청·소모 없이 안내만
    if _hard_denied(ctx):
        _safe_log(log, "[%s] HARD-DENIED: %s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, cmd))
        return _block(" 위험 명령 감지 (%s): %s. 이 명령 꼴은 고정 차단(block_dangerous_bash)이라 승인해도 실행되지 않음 — 승인 요청을 만들지 않음 · "
                      "rm -rf 대신 승인 게이트가 검사하는 꼴(명령줄에 직접 쓴 python -c \"import shutil; shutil.rmtree(...)\")로 다시 실행 — 스크립트 파일 안 삭제는 게이트가 내용을 검사하지 않으므로 쓰지 않는다" % (category, desc),
                      "HITL Approval Gate — 고정 차단 꼴이라 승인 요청 없음")
    scope = mod.scope_key(task_id, arts)
    try:
        approved = mod.find_request("scope", scope, ("approved",))
        if approved and not human_approval_seen(ctx.payload, approved, mod.status(approved) or {}):
            # 검토 f48ff9d4 (11c50bb8): 승인 기록만으로는 사람이 했다는 근거가 아니다 → 세션 기록의 사람 입력과 대조 (못 찾으면 실행 X)
            _safe_log(log, "[%s] UNVERIFIED-APPROVAL: %s | task_id=%s | cmd=%s\n"
                      % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, approved, cmd))
            return _block(" 위험 명령 감지 (%s): %s. 승인 기록 %s 은 있으나 이 세션 기록에서 사용자가 직접 입력한 근거를 찾지 못해 실행하지 않음 — "
                          "사용자가 이 세션에서 /approve %s 를 직접 입력해야 한다" % (category, desc, approved, approved),
                          "HITL Approval Gate — 승인 출처 미확인 task_id=%s" % approved)
        if approved and mod.consume_approval(approved, artifacts=arts) == "consumed":
            _safe_log(log, "[%s] ALLOW-ONCE: %s | task_id=%s | cmd=%s\n"
                      % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, approved, cmd))
            return None
    except Exception as e:  # noqa: BLE001 — 확인 실패 = 차단 유지 (fail-closed)
        _safe_log(log, _exc_only(e))
    req_id = None
    note = ""
    try:
        req_id = mod.find_request("scope", scope, ("waiting",))
        # R374/R375: 실행 도구·글자만 바뀐 «같은 작업»(위험 범주 + 대상 경로가 같음) 이면 새 번호를 만들지 않는다.
        #   승인은 원래 명령(범위 지문)에만 쓰이므로 — 그 요청의 원래 명령을 그대로 실행하라고 안내 (승인 전용 X · 차단 유지)
        op = (mod.operation_key(raw_cmd, category, raw_cwd, risk.get("description") or "")
              if (not req_id and hasattr(mod, "operation_key")) else "")
        if op and arts:   # 실행 대상 내용(스크립트 해시·올라갈 HEAD 등)도 같아야 같은 작업 — 승인 뒤 내용이 바뀌면 새 요청
            import hashlib as _hl
            op = _hl.sha256((op + "\n" + json.dumps(arts, sort_keys=True, ensure_ascii=True)).encode("utf-8")).hexdigest()[:16]
        same_op = mod.find_request("op", op, ("approved", "waiting")) if op else None
        if same_op:
            # 2026-12-02 (사용자 지시) — 실행 가능 시간(ttl)이 지난 «승인됨» 을 계속 재사용 안내해 새 요청이 영영 안 생기던 교착
            #   (appr-08220d80dd1d) → 만료로 닫고 새 요청 등록으로 넘어간다(허가 아님 · 새 번호는 사용자 승인 필요).
            _st0 = mod.status(same_op) or {}
            if (_st0.get("approval_state") == "approved"
                    and int(_st0.get("approved_at") or 0) < int(time.time()) - int(getattr(mod, "APPROVAL_TTL_SEC", 1800))):
                # R375 73차 P0: consume_approval 을 빌려 쓰면 조회 뒤 새로 갱신된 유효 승인을 소비할 수 있었다 →
                #   만료 전용 조건부 경로(읽은 승인 세대 그대로 + 실제 ttl 경과일 때만) · 처리 뒤 상태를 다시 읽어 새 요청 여부 판단
                if hasattr(mod, "expire_if_stale"):
                    mod.expire_if_stale(same_op, _st0.get("approved_at"))
                _st1 = mod.status(same_op) or {}
                if _st1.get("approval_state") not in ("approved", "waiting"):
                    same_op = None
        if same_op:
            st = mod.status(same_op) or {}
            orig = ((st.get("risk_detail") or {}).get("command") or "")[:300]
            state = st.get("approval_state") or ""
            _safe_log(log, "[%s] SAME-OP: %s | task_id=%s | op=%s | cmd=%s\n"
                      % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, same_op, op, cmd))
            if state == "waiting" and scope == ((st.get("risk_detail") or {}).get("scope") or scope) \
                    and not always_ask_reason(cmd) and delegation_active(getattr(ctx, "payload", None) or {}):
                # 12-24 위임 모드: 같은 범위의 대기 요청이면 그 번호를 승인·소비 (범위가 다르면 아래 새 요청 경로가 아니라 종전 안내)
                if not (mod.approve(same_op, mod.DELEGATED_APPROVER) or {}).get("error") \
                        and mod.consume_approval(same_op, artifacts=arts) == "consumed":
                    _safe_log(log, "[%s] DELEGATED: %s | task_id=%s | cmd=%s\n"
                              % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, same_op, cmd))
                    return None
            how = ("이미 승인됨 — 원래 명령을 글자 그대로 같은 폴더에서 다시 실행하면 1회 실행된다"
                   if state == "approved" else
                   "사용자 승인 대기 중 — 사용자에게 같은 번호 하나만 안내 (새 번호 없음)")
            return _block(" 위험 명령 감지 (%s): %s. 같은 대상에 대한 같은 작업 요청 %s 가 이미 있다 (%s) — 실행 도구·글자를 바꿔도 "
                          "새 승인 번호를 만들지 않는다. 원래 명령: %s"
                          % (category, desc, same_op, how, orig),
                          "HITL Approval Gate — 같은 작업 요청 재사용 task_id=%s | category=%s" % (same_op, category))
        if not req_id:
            # R363 승인 교착 방지: 같은 범주 대기 요청이 이미 있으면 (명령을 바꿔 새 번호가 생기는 경우) 그 사실과 옛 번호를 함께 안내
            try:
                prev = [r["task_id"] for r in mod.recent_waiting(category, 1800, scope)][:3]
            except Exception:  # noqa: BLE001 — 안내 보조 정보일 뿐 · 실패해도 차단은 그대로
                prev = []
            if prev:
                note = (" · [승인 교착 주의] 같은 범주 대기 요청(%s)이 이미 있다 — 명령 글자를 바꾸면 범위가 달라져 옛 번호를 승인해도 "
                        "이 명령에는 쓰이지 않는다. 옛 요청의 명령을 글자 그대로 다시 실행하거나, 옛 요청은 withdraw 하고 위 새 번호 하나만 안내할 것"
                        % ", ".join(prev))
            if mod.find_request("base", task_id, ("approved", "waiting")):
                desc = "승인 뒤 실행 대상(스크립트 내용·올라갈 커밋 등)이 바뀌어 이전 요청을 쓰지 않음 — 새 요청 확인 후 승인 · " + desc
            sess = str((getattr(ctx, "payload", None) or {}).get("session_id") or "")
            try:
                req_id = mod.new_request(cmd, category, desc, arts, task_id, scope, op=op, session=sess)
            except TypeError:   # 옛 approval-gate (op·session 인자 없음)
                try:
                    req_id = mod.new_request(cmd, category, desc, arts, task_id, scope, op=op)
                except TypeError:
                    req_id = mod.new_request(cmd, category, desc, arts, task_id, scope)
            _safe_log(log, "[%s] REQUEST: %s | task_id=%s | scope=%s\n"
                      % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, req_id, scope))
    except Exception as e:  # noqa: BLE001
        _safe_log(log, _exc_only(e))
    # 12-24 위임 모드: 사람이 친 승인어로 위임 중이면 방금 만든 요청을 묻지 않고 승인·1회 소비 (실패 = 종전대로 차단·안내)
    _aa = always_ask_reason(cmd) if req_id else ""
    if _aa:
        note += " · [위임 중에도 묻는 꼴: %s] 위임 모드여도 자동 승인하지 않음 — /approve %s" % (_aa, req_id)
    if req_id and not _aa:
        try:
            if delegation_active(getattr(ctx, "payload", None) or {}):
                res = mod.approve(req_id, mod.DELEGATED_APPROVER)
                if not res.get("error") and mod.consume_approval(req_id, artifacts=arts) == "consumed":
                    _safe_log(log, "[%s] DELEGATED: %s | task_id=%s | cmd=%s\n"
                              % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, req_id, cmd))
                    return None
        except Exception as e:  # noqa: BLE001 — 위임 판정·기록 실패 = 묻는 쪽 (fail closed)
            _safe_log(log, _exc_only(e))
    shown = req_id or "(요청 등록 실패)"
    _safe_log(log, "[%s] BLOCK: %s | task_id=%s | cmd=%s\n" % (time.strftime("%Y-%m-%d_%H:%M:%S"), category, shown, cmd))
    return _block(" 위험 명령 감지 (%s): %s. 사용자가 프롬프트에 승인어(단독 입력 · 위임 모드) 또는 /approve %s · 거부는 /reject %s [reason] 입력 — "
                  "Claude 는 승인 명령을 실행하지 않는다. 승인 후 같은 명령을 같은 폴더에서 1회 실행 가능 (30분)%s"
                  % (category, desc, shown, shown, note),
                  "HITL Approval Gate — task_id=%s | category=%s | 사용자 /approve <id> 후 같은 명령 1회" % (shown, category))
