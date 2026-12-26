"""hook-09-ocr-verify.sh 이식 - 산출물 빌드/렌더 스크립트 실행 후 OCR/fit/여백 자동 검증 (systemMessage).

빌드 명령이 아니면 즉시 통과 (대부분의 Bash 호출). 해당될 때만 (검증 스크립트 다수 실행) 원본에 위임한다.
"""
from __future__ import annotations

import json
import re

from _common import Spawn, bash_field, bash_read

_BUILD = re.compile(
    r"(build|generate|render)-[a-z0-9-]+-(ppt|pptx|doc|diagrams|pdf|html)\.py|build-[a-z0-9-]+-doc\.py|render-[a-z0-9-]+\.py")


def run(ctx):
    inp = bash_read(ctx.raw)
    low = inp.lower()                                   # 59차 D10: 앞 단계 필터도 대소문자 무관 (BUILD-Q4-PPT.PY)
    if "build-" not in low and "generate-" not in low and "render-" not in low:
        return None
    tool = ""
    try:                                                # 50차 D1·D2: JSON 을 풀어 원래 명령(줄바꿈·큰따옴표 그대로)으로 판정
        d = json.loads(ctx.raw)
        cmd = d.get("tool_input", {}).get("command") or ""
        tool = str(d.get("tool_name") or "")
    except (ValueError, AttributeError, TypeError):
        cmd = bash_field(inp, "command")
    if not _executes_build(cmd, ps=(tool == "PowerShell")):
        return None
    return Spawn(".claude/hooks/hook-09-ocr-verify.sh")


# 12-26 결함 점검 영역1 #6: 명령 글자에 스크립트 이름만 있어도(grep·ls·cat) 검사가 돌아 outputs/ppt* 보고서 전부를 다시 썼다
#   → 빌드 스크립트를 실제로 실행하는 단위 명령일 때만.
# 50차 D1: 첫 낱말만 보면 HEAD 가 잡던 실행(xargs·timeout·nohup·time·env·if/do·cmd /c·& 'python'·줄바꿈)을 놓쳤다 → 감싸는 낱말을 벗김
# 50차 D3: 해석기 인자 어디에든 이름이 있으면 참이던 것 → 해석기 뒤 «첫 스크립트 인자» 가 빌드 스크립트일 때만 (-m·-c·- 표준입력·bash -n = 실행 아님)
_WRAP = {"nohup", "time", "exec", "command", "builtin", "if", "then", "do", "else", "elif", "while", "until", "!", "&", "{"}
_RUNNERS = {"uv", "poetry", "pdm", "pipenv", "rye", "hatch", "pipx"}   # 51차 #3: «<도구> run <명령>» = 뒤 명령을 실행
_NODE_VAL = {"-r", "--require", "--import", "--loader", "--experimental-loader", "--env-file", "--conditions", "-C"}  # 51차 #7
# 52차 #1·#2: nice·env 가 _WRAP 에도 있어 옵션 벗기기가 안 돌던 것 · sudo -u bob·timeout -s KILL 의 값을 명령으로 보던 것
#   → 뒤에 옵션·값이 오는 감싸기는 여기만 두고, 값을 받는 옵션은 다음 낱말까지 건너뛴다
_WRAP_VAL = {"xargs": {"-I", "-n", "-P", "-d", "-L", "-s", "-E", "-a", "--delimiter", "--max-args", "--max-procs", "--arg-file"},
             "timeout": {"-s", "-k", "--signal", "--kill-after"},
             "nice": {"-n", "--adjustment"},
             "env": {"-u", "-C", "--unset", "--chdir"},
             "sudo": {"-u", "-g", "-h", "-p", "-C", "-D", "-r", "-t", "-U", "--user", "--group", "--host", "--prompt", "--chdir"},
             "doas": {"-u", "-C"}}
_WRAP_OPT = set(_WRAP_VAL)                                 # 51차 #3: sudo python X 를 놓치던 것
_RUN_VAL = {"--with", "--with-requirements", "--with-editable", "--python", "-p", "--project", "--directory", "--group",
            "--extra", "--env-file", "--index", "--index-url", "-E", "--spec"}   # 52차 #4: uv run --with rich python X
_PY = re.compile(r"^(?:python[0-9.]*|py)$", re.I)
_SH = {"bash", "sh", "zsh", "dash"}
_PS = {"powershell", "pwsh"}
_SAPS_PARAMS = {"-filepath", "-path", "-argumentlist", "-args", "-wait", "-nonewwindow", "-passthru", "-windowstyle",
                "-workingdirectory", "-verb", "-redirectstandardoutput", "-redirectstandarderror",
                "-redirectstandardinput", "-credential", "-loaduserprofile", "-usenewenvironment"}
_OPS = {";", "&&", "||", "|", "&", "(", ")", ";;", "|&"}


def _base(tok: str) -> str:
    b = tok.replace("\\", "/").rsplit("/", 1)[-1].lower()
    return b[:-4] if b.endswith(".exe") else b


def _heredoc(line: str):
    """52차 #5: 따옴표 밖의 << 만 히어독 시작 (echo "a <<EOF"·python -c "x=1<<y" 는 아님) · <<< here-string 도 아님."""
    q = None
    i = 0
    while i < len(line):
        c = line[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"':
                i += 1
        elif c in "'\"":
            q = c
        elif line.startswith("<<", i) and not line.startswith("<<<", i) and (i == 0 or line[i - 1] != "<"):
            m = re.match(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?", line[i:])
            if m:
                return i, m.group(1)
            i += 2
            continue
        i += 1
    return None


def _segments(cmd: str):
    import shlex
    text = (cmd or "").replace("\\", "/").replace("$(", " ; ").replace("`", " ; ")
    end = None
    pend = ""                                              # 51차 #6: 따옴표가 줄을 넘으면 닫힐 때까지 이어 붙여 한 번에 나눈다
    lines = text.splitlines()
    for k, line in enumerate(lines):
        if end is not None:                                # 히어독 본문 = 데이터 (실행 아님)
            if line.strip() == end:
                end = None
            continue
        if not pend:
            m = _heredoc(line)                             # 51차 #5·52차 #5: here-string·따옴표 안 << 는 히어독 아님
            if m:
                end = m[1]
                line = line[:m[0]]
        line = pend + line
        # 71차 D2: shlex 가 따옴표를 지워 start "build" python … 의 ASCII 제목을 프로그램으로 봤다 → cmd 의 start 는 따옴표 친 첫 인자가 늘 제목이니
        #   따옴표가 지워지기 전에 제목 표식(§)을 붙여 프로그램 이름 꼴에서 벗어나게 한다
        # 76차 D5: /d·/v:on·/e:on 같은 다른 스위치도 · 75차 #3: cmd /c start "build" python … 은 start 앞이 «/c » 라 표식이 안 붙어 build 를 프로그램으로 봄 → cmd 스위치 뒤도 경계
        line = re.sub(r'((?:^|[;&|(]|\bcmd(?:\.exe)?\s+(?:/{1,2}[a-z](?::\S+)?\s+)+)\s*start\s+)"([^"\n]+)"', r'\1"\2§"', line, flags=re.I)
        # 80차 R2-b: cmd 스위치 뒤 작은따옴표 제목 — bash·PowerShell 이 큰따옴표로 바꿔 cmd 에 넘기므로 cmd 에겐 제목 (그 밖 위치는 PowerShell 규칙 그대로)
        line = re.sub(r"(\bcmd(?:\.exe)?\s+(?:/{1,2}[a-z](?::\S+)?\s+)+start\s+)'([^'\n]+)'", r"\1'\2§'", line, flags=re.I)
        try:
            lx = shlex.shlex(line, posix=True, punctuation_chars=";&|()")
            lx.whitespace_split = True
            toks = list(lx)
            pend = ""
        except ValueError:
            if k + 1 < len(lines):
                pend = line + "\n"
                continue
            toks = line.split()
            pend = ""
        cur = []
        for t in toks:
            if t in _OPS:
                if cur:
                    yield cur
                cur = []
            else:
                cur.append(t)
        if cur:
            yield cur


def _rejoin(toks: list) -> str:
    """77차 R3-a: 낱말을 공백으로 이어 다시 나누면 «Build PPT§» 같은 따옴표 친 공백 든 낱말이 둘로 쪼개져 제목 표식이 뒤 낱말로 밀렸다
    → 공백 든 «제목 표식(§)» 낱말만 다시 묶는다 · cmd /c "python X" 처럼 따옴표로 묶은 명령은 다시 나눠야 하므로 그대로."""
    import shlex
    # 80차 R2-a: 공백 든 프로그램 경로(«C:/Program Files/…/python.exe»)·빈 제목("")도 쪼개지거나 사라졌다 →
    #   낱말이 하나뿐(= cmd /c "python X" 처럼 명령 전체를 묶은 것)이면 다시 나누고, 여럿이면 공백 든·빈 낱말을 다시 묶는다
    if len(toks) == 1:
        return toks[0]
    return " ".join(shlex.quote(t) if (not t or re.search(r"\s", t)) else t for t in toks)


def _seg_exec(toks: list, depth: int = 0) -> bool:
    i = 0
    while i < len(toks):                                   # 감싸는 낱말·변수 대입 벗기기
        t = toks[i]
        b = _base(t)
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t) or b in _WRAP:
            i += 1
        elif b in _WRAP_OPT:
            i += 1
            while i < len(toks) and (toks[i].startswith("-") or re.match(r"^\d+(?:\.\d+)?[smhd]?$", toks[i])
                                     or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i])):
                i += 2 if toks[i] in _WRAP_VAL[b] else 1
        elif b == "cmd":
            i += 1
            while i < len(toks) and re.fullmatch(r"/{1,2}[a-z](?::\S*)?", toks[i], re.I):   # 76차 D5: /d·/v:on·/e:on 도 스위치
                i += 1
            if depth < 2 and i < len(toks):                # 51차 #4: cmd //c "python X" = 따옴표로 묶인 뒤 명령을 다시 나눠 판정
                return _executes_build(_rejoin(toks[i:]), depth + 1, ps=False)   # 79차 R3-a: cmd 안은 cmd 규칙 (따옴표 첫 인자 = 창 제목)
        else:
            break
    toks = toks[i:]
    if not toks:
        return False
    head = _base(toks[0])
    if _BUILD.fullmatch(head):                             # 스크립트를 바로 실행 (./render-x.py)
        return True
    rest = toks[1:]
    if head in _RUNNERS and rest[:1] == ["run"]:          # 51차 #3: uv run python X 의 python 을 스크립트로 보던 것
        k = 1
        while k < len(rest) and rest[k].startswith("-"):
            k += 2 if rest[k] in _RUN_VAL else 1
        return depth < 3 and _seg_exec(rest[k:], depth + 1)
    if _PY.match(head) or head == "node":
        j = 0
        while j < len(rest):
            a = rest[j]
            if a in ("-m", "-c", "-") or (head == "node" and a in ("-e", "--eval", "-p", "--print")):
                return False                               # 모듈·명령 문자열·표준입력 = 그 스크립트 실행 아님
            if head == "node" and a in _NODE_VAL:
                j += 2
                continue
            if a in ("-X", "-W", "-Q"):
                j += 2
                continue
            if a.startswith("-"):
                j += 1
                continue
            return bool(_BUILD.fullmatch(_base(a)))
        return False
    if head in _SH:
        j = 0
        while j < len(rest):
            a = rest[j]
            short = a.startswith("-") and not a.startswith("--")
            if short and "n" in a[1:]:
                return False                               # bash -n = 문법 검사만
            if a in ("-o", "+o", "-O", "+O"):              # 52차 #3: bash -o pipefail 의 값을 스크립트로 보던 것
                j += 2
                continue
            if short and "c" in a[1:] and depth < 2:       # 51차 #2: -lc·-ec 처럼 묶인 -c 를 놓치던 것
                return j + 1 < len(rest) and _executes_build(rest[j + 1], depth + 1)
            if a.startswith("-"):
                j += 1
                continue
            return bool(_BUILD.fullmatch(_base(a)))
        return False
    # 57차 결함 5: PowerShell 의 숨김 실행 형태(창 금지 규칙이 권하는 형태)와 식 실행을 빌드로 못 보던 것
    if head in ("start-process", "saps") and depth < 3:
        fp, args, pos, j = None, [], [], 0
        while j < len(rest):
            a = rest[j]
            al = a.lower()
            if al in ("-filepath", "-path"):
                fp = rest[j + 1] if j + 1 < len(rest) else None
                j += 2
            elif al in ("-argumentlist", "-args"):
                j += 1                                     # '-X','utf8',… 처럼 «-» 로 시작하는 값도 있다 → 다음 매개변수 이름까지
                while j < len(rest) and rest[j].lower() not in _SAPS_PARAMS:
                    args.append(rest[j].replace(",", " "))
                    j += 1
            elif al in ("-windowstyle", "-workingdirectory", "-verb", "-redirectstandardoutput",
                        "-redirectstandarderror", "-redirectstandardinput", "-credential"):
                j += 2
            elif a.startswith("-"):
                j += 1
            else:
                pos.append(a)
                j += 1
        if fp is None and pos:
            fp, pos = pos[0], pos[1:]
        return bool(fp) and _executes_build(" ".join([fp] + (args or pos)), depth + 1)
    def _is_program(w):
        # 69차 R8: shutil.which 에 기대 PATH 에 따라 결과가 바뀌었다(system32 빠지면 notepad 를 제목으로 봄) → PATH 무관 규칙:
        #   cmd 의 start 는 따옴표 없는 첫 낱말을 제목으로 보지 않는다 · shlex 가 따옴표를 지워 구분할 수 없으니
        #   ASCII 실행 파일 이름 꼴이면 프로그램, 한글 등 그 밖(«빌드» 같은 창 제목)이면 제목으로 본다
        return bool(re.fullmatch(r"[A-Za-z0-9_.\-\\/:~]+", w))
    # 60차 D5: cmd 의 start "" /b … (창 금지 규칙이 권하는 꼴) 와 PowerShell 별칭 start -WindowStyle Hidden … 를 못 봤다
    if head == "start" and depth < 3:
        if rest and rest[0].startswith("-"):               # PowerShell Start-Process 별칭 (61차 D5: 첫 인자만 봄 · python -X 오판)
            return _seg_exec(["start-process"] + rest, depth + 1)
        k = 0
        if _PS_MODE and rest and rest[0].endswith("§"):    # PowerShell: start "notepad" x.py = notepad 실행 · start "python" b.py = python 실행
            return _executes_build(_rejoin([rest[0][:-1]] + rest[1:]), depth + 1)
        # 62차 D5: shlex 가 따옴표를 지워 start "빌드" python … 의 제목을 프로그램으로 봤다 → 다음 낱말이 해석기면 제목으로 건너뜀
        # 65차 5b: «start notepad python x.py» 는 메모장 실행인데 notepad 를 제목으로 건너뜀 → 첫 낱말이 실행 파일이면 제목 아님
        if rest and (rest[0] == "" or rest[0].endswith("§") or (len(rest) > 1 and not rest[0].startswith("/") and not _is_program(rest[0]) and (rest[1].startswith("/") or
                                                            bool(_PY.match(_base(rest[1]))) or _base(rest[1]).lower() in _PS))):
            k = 1                                          # 창 제목 자리 ("" 또는 «빌드» — 따옴표는 shlex 가 지움)
        while k < len(rest) and rest[k].startswith("/"):   # /b /min /wait /d 경로 등
            k += 2 if rest[k].lower() in ("/d",) else 1
        return _executes_build(_rejoin(rest[k:]), depth + 1)
    if head in ("invoke-expression", "iex") and depth < 3:
        return _executes_build(" ".join(a for a in rest if a.lower() != "-command"), depth + 1)
    if head in _PS:
        for j, a in enumerate(rest):
            if a.lower() in ("-command", "-c") and depth < 2:
                return j + 1 < len(rest) and _executes_build(" ".join(rest[j + 1:]), depth + 1, ps=True)   # 79차 R3-b: powershell 안은 PS 규칙
            if a.lower() == "-file":
                return j + 1 < len(rest) and bool(_BUILD.fullmatch(_base(rest[j + 1])))
        return False
    return False


_SUBST = re.compile(r"\$\(([^()]*)\)|`([^`]*)`")


_PS_MODE = False   # 75차 후보: PowerShell 도구의 start(= Start-Process)는 따옴표 친 첫 인자가 «프로그램» (cmd 는 «창 제목»)


def _executes_build(cmd: str, depth: int = 0, ps: bool | None = None) -> bool:
    global _PS_MODE
    if ps is not None:   # 바깥 호출만 지정 · 안쪽 재귀는 그대로 물려받음
        old, _PS_MODE = _PS_MODE, ps
        try:
            return _executes_build(cmd, depth)
        finally:
            _PS_MODE = old
    # 52차 #6: X="$(python X)" 는 큰따옴표가 치환을 한 낱말로 묶어 놓쳤다 → 치환 안 명령을 따로 판정
    if depth < 3:
        for m in _SUBST.finditer(cmd or ""):
            if _executes_build(m.group(1) if m.group(1) is not None else m.group(2), depth + 1):
                return True
    return any(_seg_exec(seg, depth) for seg in _segments(cmd))
