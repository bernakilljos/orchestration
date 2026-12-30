"""
install.bat / setup.bat 진짜 전수조사 (dry-run 실행).

방식:
  1. install.bat 복사 -> 임시 파일
  2. destructive 명령 (powershell, copy, mkdir, reg, setx, ...) 을 echo 로 wrap
  3. admin elevation (net session, Start-Process -Verb RunAs) 우회
  4. cmd 로 실행 -> 모든 echo/rem 출력 capture
  5. 'is not recognized' / 'unexpected at this time' 검출

이게 진짜 전수조사. install.bat 자체를 끝까지 실행하는 것과 동일.
"""
import subprocess
import re
import sys
import io
import shutil
import tempfile
from pathlib import Path

_TMP_DIR = Path(tempfile.gettempdir())

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

# 대상·스탬프가 상대경로라 저장소 루트로 (audit-bat-lines.py 와 같은 이유)
import os
import hashlib
os.chdir(Path(__file__).resolve().parents[2])

TARGETS = ['install.bat', 'install_codex.bat', 'install_gemini.bat', 'setup/setup.bat', 'setup/modules/05-services.bat']

# 2026-11-18 (R288 성능 1차): Stop 마다 설치 bat 3개를 cmd 로 끝까지 돌렸다 (각 최대 60초 · skip 없음).
#   대상 파일 내용 + 이 스크립트 자체의 해시가 마지막 통과(OK) 때와 같으면 건너뛴다 (--force 로 강제).
#   실패(오류 발견)는 스탬프를 쓰지 않아 다음 Stop 에 다시 검사한다 — 감사 약화 X.
_STAMP = Path('.claude/state/audit-install-dryrun.stamp')


def _inputs_hash() -> str:
    h = hashlib.sha256()
    h.update(Path(__file__).read_bytes())
    for t_ in TARGETS:
        if Path(t_).exists():
            h.update(t_.encode()); h.update(Path(t_).read_bytes())
    for m_ in sorted(Path('setup/modules').glob('*')):     # 연결 모듈·도우미가 바뀌면 다시 검사 (예전 통과 표식이 새 결함을 가리지 않게)
        if m_.is_file():
            h.update(m_.name.encode()); h.update(m_.read_bytes())
    return h.hexdigest()


_HASH = _inputs_hash()
# 시간이 모자라 못 본 갈래가 있을 때, 이미 통과한 갈래의 이름 (첫 줄 = 해시) → 다음 실행은 남은 갈래부터 본다
_PART = _STAMP.with_suffix('.partial')
if '--force' not in sys.argv and _STAMP.exists() and _STAMP.read_text(encoding='utf-8', errors='replace').strip() == _HASH:
    sys.exit(0)

# destructive 명령 패턴 (echo 로 wrap)
DESTRUCTIVE = [
    r'^(\s*)(call\s+winget\s)',
    r'^(\s*)(call\s+npm\s)',
    r'^(\s*)(call\s+refreshenv)',
    r'^(\s*)(powershell\s)',
    r'^(\s*)(pwsh\s)',
    r'^(\s*)(copy\s+)',
    r'^(\s*)(xcopy\s)',
    r'^(\s*)(robocopy\s)',
    r'^(\s*)(mkdir\s+)',
    r'^(\s*)(rmdir\s)',
    r'^(\s*)(del\s+)',
    r'^(\s*)(reg\s+add\s)',
    r'^(\s*)(reg\s+delete\s)',
    r'^(\s*)(setx\s)',
    r'^(\s*)(attrib\s)',
    r'^(\s*)(taskkill\s)',
    r'^(\s*)(schtasks\s)',
    r'^(\s*)(start\s+)',
    r'^(\s*)(net\s+session)',
    r'^(\s*)(net\s+stop)',
    r'^(\s*)(net\s+start)',
    r'^(\s*)(where\s+)',
    r'^(\s*)(git\s+)',
    r'^(\s*)(curl\s+)',
    r'^(\s*)(certutil\s)',
    r'^(\s*)(npm\s+)',
    r'^(\s*)(pip\s+)',
    r'^(\s*)(python\s+)',
    r'^(\s*)(node\s+)',
    r'^(\s*)(claude\s+)',
    r'^(\s*)(codex\s+)',
    r'^(\s*)(gemini\s+)',
    r'^(\s*)(volta\s)',          # 12-27 97차 #6: 실제 Volta 조회·조건부 uninstall (VOLTA_HOME 상속)
    r'^(\s*)(call\s+volta\s)',
    r'^(\s*)(call\s+(?:claude|codex|gemini)\b)',   # 12-27 105차 G-1: install.bat:1060 «call claude --dangerously-skip-permissions» 가 감싸지지 않음
    r'^(\s*)(winget\s)',         # 105차: 874·989 «call» 없는 winget install (실제 시스템 설치)
    r'^(\s*)(wscript\s)',        # 12-27 영역2: 406줄 «wscript "!RA_VBS!"» 가 감사 중 실제 실행 → 인자 없는 wscript 대화 상자 21개가 남음
    r'^(\s*)(cscript\s)',
    r'^(\s*)(wmic\s)',          # 12-28 fc9d6559: «wmic process … call terminate» 3줄이 wmic 있는 PC 에서는 감사 때마다 실행된다
    r'^(\s*)(call\s+"%SCRIPT_DIR%)',   # 하위 설치(install_codex·install_gemini) 호출 — 각자 따로 감사한다
    r'^(\s*)(call\s+"[^"]*\.(?:bat|cmd)")',   # 12-29: 그 밖의 하위 bat — 검사 없이 통째로 실행된다
    r'^(\s*)(timeout\s)',        # Git 의 GNU timeout 이 PATH 앞이면 «/t» 를 시간으로 못 읽음 · 대기는 감사에 무의미
    r'^(\s*)(choice\s)',         # 5~10초 자동 선택 대기 (감사 시간만 씀)
    r'^(\s*)(install_codex\.bat)',
    r'^(\s*)(install_gemini\.bat)',
]

# 12-27 105차: 괄호 블록 안의 한 줄짜리 for /f 가 claude 를 실제로 띄움(561 «claude plugin list») — echo 로 감싸면 줄 안 «)» 가
#   바깥 블록을 닫아 «do was unexpected» → rem 으로 바꾼다 (rem 은 줄 끝까지 무시) · 블록 여는 줄(끝 «(»)은 제외
REM_PATTERNS = [
    r'^(\s*)(for\s+/f\b.*\(\'powershell\s.*_getuser\.ps1"\'\)\s+do\s+set\s+"REAL_USERNAME=[^"]*"\s*$)',          # setup.bat 의 같은 조회
    r'^(\s*)(for\s+/f\b.*[{(\'\s](?:claude|codex|gemini)\s+\w.*[^(\s]\s*$)',
    r'^(\s*)(for\s+/f\b.*\(\'powershell\s.*_orch_getuser\.ps1"\'\)\s+do\s+set\s+"REAL_USERNAME=[^"]*"\s*$)',   # 사용자 이름 조회 — 아래 «비면 %USERNAME%» 로 이어짐
    r'^(\s*)(where\s+python\b.*&&\s*if\s+exist\b.*\spython\s.*$)',                                       # echo 로 감싸도 && 뒤 python 은 실행된다
]

# admin elevation 우회 (전체 라인 skip)
SKIP_PATTERNS = [
    r'^\s*if\s+%errorlevel%\s+neq\s+0\s*\(',
    r'^\s*Start-Process\s+.*-Verb\s+RunAs',
    r'goto\s+ELEVATE',
]

# 12-27 97차 #6: install.bat:54 는 REAL_USERPROFILE 을 «C:\\Users\\<탐색기 소유자>» 로 직접 만든다 → 격리 환경 변수로 안 바뀌어
#   그 아래 if not exist … mkdir 이 실제 사용자 폴더에 썼다 → 그 정의 줄을 격리 사용자 폴더(%USERPROFILE%)로 바꾼다
_RE_REAL_PROFILE = re.compile(r'^(\s*)set\s+"REAL_USERPROFILE=[^"]*"', re.IGNORECASE)


# «if exist A if not exist B copy A B» — 줄 앞이 if 라 DESTRUCTIVE 에 걸리지 않던 파일 만들기 (12-29)
_RE_IF_COPY = re.compile(r'^(\s*(?:if\s+(?:not\s+)?exist\s+(?:"[^"]*"|\S+)\s+)+)((?:copy|xcopy|del|attrib)\s.*)$', re.IGNORECASE)


# 감싼 명령은 «성공» 으로 친다: bat 의 echo 는 errorlevel 을 바꾸지 않아, 앞의 findstr 가 남긴 1 이 그대로 «단계 실패» 로 읽혔다 (12-29 실제 실행)
_WRAP = 'ver>nul& echo [DRYRUN] '
# 그러면 «where 가 못 찾았을 때» 갈래는 한 번도 돌지 않는다 → 둘째 실행에서는 where 만 실패로 친다 ((call) = 프로세스 없이 errorlevel 1)
_NO_TOOL = ' (도구 없음)'


def tools_missing(transformed):
    # where 와 그 인자를 통째로 (call) 로 바꾼다 — 뒤에 echo 를 두면 «|| 없을 때»·«&& 있을 때» 가 echo 의 성공을 본다
    out = []
    for line in transformed.split('\r\n'):
        m = re.search(re.escape(_WRAP) + r'where\s', line, re.IGNORECASE)
        if m:
            i, q = m.end(), False
            while i < len(line) and (q or line[i] not in '&|)' or (line[i] == '&' and line[i - 1] in '<>')):
                q ^= line[i] == '"'
                i += 1
            line = line[:m.start()] + '(call) ' + line[i:]
        out.append(line)
    return '\r\n'.join(out)


def transform(content):
    out = []
    for line in content.splitlines():
        new_line = _RE_REAL_PROFILE.sub(lambda m: f'{m.group(1)}set "REAL_USERPROFILE=%USERPROFILE%"', line)
        for pat in REM_PATTERNS:
            m = re.match(pat, new_line, re.IGNORECASE)
            if m:
                new_line = f"{m.group(1)}rem [DRYRUN] {new_line[len(m.group(1)):]}"
                break
        # destructive 명령 -> echo 로 wrap
        for pat in ([] if new_line.lstrip().lower().startswith("rem [dryrun]") else DESTRUCTIVE):
            m = re.match(pat, new_line, re.IGNORECASE)
            if m:
                indent = m.group(1)
                rest = new_line[len(indent):]
                new_line = f"{indent}{_WRAP}{rest}"
                break
        cond = ''                                  # «if 조건 명령» 한 줄 — 앞이 if 라 위 표에 걸리지 않는다 (12-29: setup.bat 의 volta·powershell)
        while True:
            m = re.match(r'\s*', new_line[len(cond):])
            c = _RE_IF.match(new_line[len(cond) + m.end():])
            if not c:
                break
            cond += m.group(0) + c.group(0)
        if cond and re.match(r'(?:call\s+volta|powershell)\s', new_line[len(cond):], re.IGNORECASE):
            new_line = f"{cond}{_WRAP}{new_line[len(cond):].lstrip()}"
        m = _RE_IF_COPY.match(new_line)
        if m:
            new_line = f"{m.group(1)}{_WRAP}{m.group(2)}"
        out.append(new_line)
    return '\r\n'.join(out) + '\r\n'

# 12-28 fc9d6559 지시 5: 감싼 뒤에도 «실행될 자리» 에 남은 외부 명령 = 감사가 실제로 실행한다 → 하나라도 있으면 cmd 를 띄우지 않는다.
#   줄 앞 낱말만 보던 DESTRUCTIVE 는 «& wscript …», «(wmic …», «C:\...\wscript.exe», «if exist x wscript …» 를 놓쳤다 (wmic … terminate 도 감싸지지 않았다)
# 12-29: 위험한 명령을 나열하는 방식은 del·rd·x.vbs·w%EMPTY%script 처럼 빠지는 꼴이 계속 나왔다 → 감사 중 실행돼도 되는 명령만 나열하고 나머지는 전부 잔류로 본다
#   (격리 폴더 안에서 읽기·표시·변수만 다루는 cmd 내장 명령과 시스템 읽기 명령)
_ALLOWED = {
    'echo', 'echo.', 'set', 'setlocal', 'endlocal', 'goto', 'exit', 'shift', 'cd', 'chdir', 'pushd', 'popd', 'chcp', 'title', 'color', 'cls', 'pause',
    'ver', 'type', 'find', 'findstr', 'more', 'where', 'sort', 'verify', 'path', 'prompt', 'break', 'dir', 'tasklist',
    'mkdir', 'md',          # 새 폴더 만들기만 · 대상 폴더가 없으면 설치가 거기서 멈춰 뒤를 검사하지 못함 (작업 폴더·사용자 폴더는 격리)
}
_RE_IF = re.compile(r'^if\s+(?:/i\s+)?(?:not\s+)?(?:exist\s+(?:"[^"]*"|\S+)|defined\s+\S+|(?:errorlevel|cmdextversion)\s+\d+|'
                    r'(?:"[^"]*"|[^\s=]+)\s*(?:==|\b(?:equ|neq|lss|leq|gtr|geq)\b)\s*(?:"[^"]*"|[^\s(]+))\s*', re.IGNORECASE)
_RE_FOR = re.compile(r'^for\s+(?:/[a-z](?:\s+"[^"]*")?\s+)?%%?\S\s+in\s*\(', re.IGNORECASE)
_RE_REDIR = re.compile(r'^\d?(?:>>?|<)\s*(?:&\d|(?:"[^"]*"|[^\s&|<>()])+)\s*')           # 명령 앞 리다이렉션 («>nul wscript …» 도 실행된다)
_RE_SELF_RELAUNCH = re.compile(r'^"%ComSpec%"\s+/d\s+/c\s+\^?""%~f0"', re.IGNORECASE)    # 임시 사본 자신을 다시 부르는 정본 줄


def _segments(line):
    """따옴표·^ 를 지켜 & | && || 와 괄호에서 나눈 명령 조각 (따옴표 안 연산자는 글자)."""
    out, cur, q, i = [], '', False, 0
    while i < len(line):
        c = line[i]
        if c == '^' and not q and i + 1 < len(line):
            cur += line[i:i + 2]
            i += 2
            continue
        if c == '"':
            q = not q
        if not q and ((c in '&|' and not (c == '&' and line[i - 1:i] in ('>', '<'))) or (c == ')' and re.match(r'\)\s*else\b', line[i:], re.IGNORECASE))):
            out.append(cur)
            cur = ''
        else:
            cur += c
        i += 1
    return out + [cur]


def _words(seg):
    """조각에서 실제로 실행될 명령 낱말들 — if·else·call·do·괄호·앞 구분자(;,=)·앞 리다이렉션을 벗기고, for 는 in ('…') 안의 명령과 do 뒤를 모두 본다."""
    s = seg.strip()
    while True:
        t = s.lstrip('@( \t;,=)')
        low = t.lower()
        m = _RE_FOR.match(t)
        if m:
            rest = t[m.end():]
            cut = re.search(r'\)\s*do\b', rest, re.IGNORECASE)
            inner, tail = (rest[:cut.start()], rest[cut.end():]) if cut else (rest, '')
            out = []
            q = inner.strip()[:1]
            if '/f' in t[:m.end()].lower() and q in ("'", '`') and q:
                body = re.sub(r'\^(.)', r'\1', inner.strip()[1:].rstrip().rstrip(q))       # 안쪽 cmd 가 받는 글 (^& → &)
                out = ['for:' + w for part in _segments(body) for w in _words(part)]
            return out + (_words(tail) if tail.strip() else [])
        m = re.match(r'(?:else|do)\b', low)
        if m:
            t = t[m.end():]
        elif re.match(r'call\b', low):
            t = t[4:]
            if re.match(r'\s*:', t):                 # call :라벨 = 이 파일 안
                return []
        else:
            m = _RE_IF.match(t) or _RE_REDIR.match(t)
            if m:
                t = t[m.end():]
        if t == s:
            break
        s = t
    if not s or s.startswith(':') or re.match(r'rem\b', s, re.IGNORECASE) or _RE_SELF_RELAUNCH.match(s):
        return []
    w = re.match(r'(?:"[^"]*"|\^.|[^\s"(;,=<>])+', s)
    word = (w.group(0) if w else s).replace('"', '').replace('^', '').lower()
    if re.search(r'[\\/]\.\.', word) and not re.match(r'(?:cd|chdir)\b', word):       # «echo\\..\\..\\x.exe» 는 그 자리의 프로그램을 실행한다
        return [word]
    if re.match(r'echo[.:/\\\[\]+(]', word):               # «echo.»·«echo:» 는 echo
        word = 'echo'
    if re.match(r'(?:cd|chdir|set|exit|goto|type|ver)[./\\:]', word):          # «cd..»·«exit/b»·«goto:END»
        word = re.match(r'[a-z]+', word).group(0)
    return [word]


# 12-29: 허용된 명령도 «> 밖의 파일»·«sort /o»·폴더 만들기로 격리 폴더 밖에 쓸 수 있다 → 쓰는 자리가 격리 폴더로 풀리는 것만 통과
_RE_OUT = re.compile(r'\d?>>?\s*((?:"[^"]*"|[^\s&|<>()])+)')      # 따옴표 조각을 이어 붙인 전체가 한 경로다 («"%TEMP%"\\..\\..\\x»)
_BASE_VARS = {'temp', 'tmp', 'userprofile', 'appdata', 'localappdata', 'home', 'cd'}       # 감사가 격리 폴더 값으로 바꿔 주는 변수


_ARG_OUT = '<밖을 받는 라벨 있음>'                       # call :라벨 C:\… 이 하나라도 있으면 %1 을 격리 폴더로 보지 않는다


def _outside(path, inner):
    """격리 폴더 안이라고 말할 수 없는 쓰기 경로인가 (드라이브·네트워크·상위 폴더·값을 모르는 변수)."""
    p = re.sub(r'%~dp0' if _ARG_OUT in inner else r'%~(?:[a-z]*1|dp0)|%1', './', path.strip().replace('"', ''), count=1, flags=re.IGNORECASE)
    if _ARG_OUT not in inner:
        p = re.sub(r'%~?[a-z]*[2-9]', '', p)      # 첫 인자 = 감사가 주는 «--dryrun-skip» · 자기 폴더 = 격리 폴더
    if p.lower() in ('nul', 'con') or re.fullmatch(r'&\d', p):
        return False
    m = re.match(r'[%!](\w+)(?::~0,-1)?[%!](.*)$', p)       # !VAR:~0,-1! = 끝 글자 자르기만 (앞 몇 글자만 쓰면 C:\ 가 될 수 있다)
    if m and m.group(1).lower() in inner:
        p = m.group(2).lstrip('\\/') or '.'
    return bool(re.match(r'[\\/]', p) or '..' in p or re.search(r'[%!:]', p))


def _own_folder(text, depth):
    """«%~dp0..\\» 처럼 자기 폴더에서 depth 단계까지 올라간 자리는 격리 폴더 안 (사본을 원래 하위 폴더 깊이에 둔다)."""
    if depth:                              # 자기 폴더의 부모를 for 로 구하는 꼴 (setup.bat 의 SCRIPT_DIR)
        text = re.sub(r'\bfor\s+%%(\w)\s+in\s*\("(%SETUP_DIR[^"]*)"\)\s*do\s+set\s+"(\w+)=%%~dp\1"', r'set "\3=\2"', text, flags=re.IGNORECASE)
    return re.sub(r'%~dp0(?:\.\.[\\/]?){0,' + str(depth) + r'}(?!\.\.)', './', text, flags=re.IGNORECASE)


def _inner_vars(text):
    """모든 대입이 격리 폴더 안 경로인 변수 이름 (한 번이라도 다른 값을 받으면 제외)."""
    sets, inner = {}, set(_BASE_VARS)
    text = re.sub(r'\bfor\s+%%(\w)\s+in\s*\("([^"]*)"\)\s*do\s+set\s+"(\w+)=%%~f\1"', r'set "\3=\2"', text, flags=re.IGNORECASE)
    for m in re.finditer(r'\bset\s+"?(\w+)=([^"\r\n]*)', text, re.IGNORECASE):
        sets.setdefault(m.group(1).lower(), []).append(m.group(2).strip())
    for m in re.finditer(r'\bset\s+/p\s+"?(\w+)=', text, re.IGNORECASE):       # 입력으로 받은 값은 어디든 될 수 있다
        sets.setdefault(m.group(1).lower(), []).append('C:\\')
    inner -= {n for n in _BASE_VARS & set(sets) if any(v and _outside(v, _BASE_VARS) for v in sets[n])}
    while True:
        more = {n for n, vs in sets.items() if n not in inner | _BASE_VARS and any(vs) and all(not v or not _outside(v, inner | {n}) for v in vs)}      # 자기 값을 자르는 대입은 자기 출처를 따른다
        if not more:
            for m in re.finditer(r'\bcall\s+:\w+[ \t]+([^\r\n&|]+)', text, re.IGNORECASE):
                if any(_outside(a, inner) for a in re.findall(r'(?:"[^"]*"|[^\s<>()])+', re.sub(r'\d?>.*$', '', m.group(1)))):
                    inner = inner | {_ARG_OUT}
            return inner
        inner |= more


def _bare_command(text):
    """조각 앞의 if 조건·for … do·else·괄호·구분자를 벗긴 실제 명령 (echo 뒤 글자와 진짜 명령을 가르기 위함)."""
    s = text.strip()
    while True:
        t = s.lstrip('@( \t;,=)')
        m = _RE_FOR.match(t)
        cut = re.search(r'\)\s*do\b', t[m.end():], re.IGNORECASE) if m else None
        if cut:
            t = t[m.end() + cut.end():]
        else:
            m = re.match(r'(?:else|do)\b', t, re.IGNORECASE) or _RE_IF.match(t) or _RE_REDIR.match(t)
            if m:
                t = t[m.end():]
        if t == s:
            return s
        s = t


_RE_FOR_CMD = re.compile(r"""\bfor\s+/f(?:\s+"[^"]*")?\s+%%?\S\s+in\s*\(\s*(['`])(.*?)\1\s*\)\s*do\b""", re.IGNORECASE)


def _writes_outside(seg, inner):
    """허용된 명령 조각이 격리 폴더 밖에 쓰는가 → 사유 또는 ''."""
    says = re.match(r'(?:echo|title|set)\b', seg.lstrip('@( \t;,=)'), re.IGNORECASE)
    for m in () if says else _RE_FOR_CMD.finditer(seg):      # for /f … in ('명령') 의 명령도 별도 cmd 가 실행한다 (^& ^> 는 그 안에서 & > 가 된다) · 한 줄에 둘 이상일 수 있다
        for part in _segments(re.sub(r'\^(.)', r'\1', m.group(2))):
            why = _writes_outside(part, inner)
            if why:
                return 'for 안 ' + why
    plain = re.sub(r'\^([^&|<>^()"])', r'\1', seg)              # m^kdir = mkdir
    plain = re.sub(r'\^.', '  ', plain)
    bare = re.sub(r'"[^"]*"', lambda m: m.group(0).replace('>', ' '), plain)
    for m in _RE_OUT.finditer(re.sub(r'\d?>&\d', '', bare)):
        if _outside(m.group(1), inner):
            return '리다이렉션 ' + m.group(1)
    says = re.match(r'(?:echo|title|set)\b', _bare_command(bare), re.IGNORECASE)      # 화면 글자·변수 값 — 조건 안의 echo 라는 이름은 명령이 아니다
    m = re.search(r'(?:^|[\s(@;,=])(?:mkdir|md)(?=[\s;,="])[\s;,=]*(.+)$', bare, re.IGNORECASE)
    if m and not says:
        for a in re.findall(r'(?:"[^"]*"|[^\s<>()])+', re.sub(r'\d?>.*$', '', m.group(1))):
            if _outside(a, inner):
                return '폴더 만들기 ' + a
    m = re.search(r'(?:^|[\s(@;,=])(?:cd|chdir|pushd)(?=[\s./\\;,="])[\s;,=]*(?:/d[\s;,=]+)?((?:"[^"]*"|[^\s<>()])+)', bare, re.IGNORECASE)      # 옮겨 간 뒤의 상대 경로 쓰기도 밖이 된다
    if m and not says and _outside(m.group(1), inner):
        return '폴더 이동 ' + m.group(1)
    if re.match(r'"?sort(?:\.exe)?\b.*/o', _bare_command(bare), re.IGNORECASE):
        return 'sort /o'
    m = re.search(r'\bset\s+"(\w+)=([^"]*[&|<>][^"]*)"', plain, re.IGNORECASE) or re.search(r'\bset\s+(\w+)=(.*\^[&|<>].*)$', seg, re.IGNORECASE)
    return f'변수 {m.group(1)} 에 명령 연결 글자' if m else ''


def residual_commands(text, depth=0):
    """감싼 본문에서 그대로 실행될 허용 밖 명령 [(줄 번호, 낱말, 줄)] — ^ 로 이은 줄은 한 줄로 본다."""
    found, buf, start, inner = [], '', 0, _inner_vars(_own_folder(text, depth))
    for no, raw in enumerate(text.splitlines(), 1):
        start = start or no
        if not buf and re.match(r'\s*@?(?:rem\b|::)', raw, re.IGNORECASE):     # 주석 줄 끝의 ^ 는 다음 줄을 잇지 않는다
            start = 0
            continue
        if re.search(r'(?:^|[^^])(?:\^\^)*\^$', raw) and (buf + raw).count('"') % 2 == 0:      # 따옴표 안의 ^ 는 글자라 다음 줄을 잇지 않는다
            buf += raw[:-1]
            continue
        line, at, buf, start = buf + raw, start, '', 0
        for seg in _segments(line):
            why = _writes_outside(_own_folder(seg, depth), inner)
            if why:
                found.append((at, why, line.strip()[:160]))
            for w in _words(seg):
                name = w[4:] if w.startswith('for:') else w       # 경로가 붙은 낱말(tools\find · .\where)은 이름이 같아도 다른 프로그램일 수 있어 허용하지 않는다
                if re.sub(r'\.exe$', '', name) not in _ALLOWED or re.search(r'[%!]', w):
                    found.append((at, w, line.strip()[:160]))
    return found


def collect_errors(combined):
    errs = []
    for m in re.finditer(r"'([^']+)'\s+is not recognized", combined):
        errs.append(f"NOT_RECOGNIZED: '{m.group(1)}'")
    for m in re.finditer(r'unexpected at this time', combined):
        errs.append("UNEXPECTED_AT_THIS_TIME")
    for word in ('cannot find the batch label', 'syntax of the command is incorrect'):
        if word in combined:
            errs.append('CMD_ERROR: ' + word)
    return errs


# 한글 Windows 가 같은 오류를 알리는 글 (없는 명령 · 없는 라벨 · 구문 오류 · 예상 못 한 글자)
_KO_ERRORS = ('내부 또는 외부 명령', '일괄 레이블을 찾을 수 없습니다', '명령 구문이 올바르지 않습니다', '예상되지 않았습니다')


results = []
# 12-27 영역2: 훅 바깥 상한(tool-dispatch STOP_ASYNC 90초) 안에서 끝나야 통과 표식을 남긴다 — 종전 파일당 60초 × 3 = 180초 →
#   06:48 이후 15회 강제 종료 · 표식 없음 · 격리 폴더 잔류 → 전체 예산을 나눠 쓰고, 시간 제한이면 손자 프로세스까지 끝낸다
_BUDGET = float(os.environ.get('AUDIT_DRYRUN_BUDGET_SEC') or 70)
_T0 = __import__('time').monotonic()


def _kill_tree(pid: int) -> None:
    try:
        import psutil
        root = psutil.Process(pid)
        for c in root.children(recursive=True):
            try:
                c.kill()
            except psutil.Error:
                pass
        root.kill()
    except Exception:
        subprocess.run(['taskkill', '/F', '/T', '/PID', str(pid)], capture_output=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


skipped = []                                     # (갈래, 못 본 이유)
_done = _PART.read_text(encoding='utf-8', errors='replace').splitlines() if _PART.is_file() and '--force' not in sys.argv else []
_done = set(_done[1:]) if _done[:1] == [_HASH] else set()
for target, missing in [(t_, False) for t_ in TARGETS] + [(t_, True) for t_ in TARGETS]:
    if not Path(target).exists():
        continue
    label = target + (_NO_TOOL if missing else '')
    if label in _done:
        continue
    content = Path(target).read_text(encoding='utf-8', errors='replace')
    transformed = transform(content)
    left_over = residual_commands(transformed, len(Path(target).parent.parts))
    if missing:
        if left_over or tools_missing(transformed) == transformed:
            continue                             # 남은 명령은 첫 실행에서 이미 실패로 적었다 · where 가 없으면 갈래가 같다
        if _BUDGET - (__import__('time').monotonic() - _T0) < 5:
            skipped.append((label, '시간 부족'))
            continue
        transformed = tools_missing(transformed)
    if left_over:                                # 실행될 외부 명령이 남음 = 감사가 설치를 실제로 하게 된다 → cmd 를 한 번도 띄우지 않고 실패
        results.append((target, [f'RESIDUAL_COMMAND 줄 {n}: {w} | {ln}' for n, w, ln in left_over], None))
        continue
    # 고유 임시 파일 (종전 고정 이름 _dryrun_<name> — 세션 2~3개가 같은 Stop 시점에 겹치면 서로 덮어씀)
    # 12-27 96차 #2: 감싼 install.bat 도 echo … > 파일·mkdir·copy 는 그대로 실행된다 — 종전엔 cwd = 저장소 루트·실제 사용자 폴더라
    #   «--dryrun-skip» 이 TARGET(상대 경로)로 풀려 저장소 아래·%USERPROFILE% 에 썼다 → 실행마다 격리 폴더(cwd·TEMP·사용자 폴더)에서만
    sandbox = Path(tempfile.mkdtemp(prefix=f'_dryrun_sbx_{Path(target).stem}_', dir=str(_TMP_DIR)))
    for _d in ('home', 'temp', 'appdata', 'localappdata'):
        (sandbox / _d).mkdir()
    tmp = sandbox / Path(target).parent / f'_dryrun_{Path(target).stem}.bat'
    tmp.parent.mkdir(parents=True, exist_ok=True)
    sbx_env = {**os.environ, 'USERPROFILE': str(sandbox / 'home'), 'HOME': str(sandbox / 'home'),
               'TEMP': str(sandbox / 'temp'), 'TMP': str(sandbox / 'temp'),
               'APPDATA': str(sandbox / 'appdata'), 'LOCALAPPDATA': str(sandbox / 'localappdata'),
               'VOLTA_HOME': str(sandbox / 'localappdata' / 'Volta')}   # 97차 #6: 실제 Volta 설치를 상속하지 않음
    tmp.write_text(transformed, encoding='utf-8')
    # 서비스 파일이 없으면 설치가 그 단계를 건너뛰고 실패로 끝난다 → 빈 파일을 둔다 (모듈은 SCRIPT_DIR 을 한 단계 위로 잡는다)
    for _f in ('status-push.ps1', 'status-push-silent.vbs', 'remote-agent.ps1', 'remote-agent-silent.vbs'):
        ((tmp.parent.parent if Path(target).parent.name == 'modules' else tmp.parent) / _f).write_text('', encoding='ascii')

    left = _BUDGET - (__import__('time').monotonic() - _T0)
    try:
        if left < 5:
            raise subprocess.TimeoutExpired('cmd', 0)
        # 출력은 파이프가 아니라 파일로 — 시간 제한 뒤 손자 프로세스가 파이프를 쥐고 있으면 communicate 가 영원히 기다렸다
        outf = sandbox / 'out.txt'
        with open(outf, 'wb') as fo:
            p = subprocess.Popen(['cmd', '/d', '/c', str(tmp), '--dryrun-skip'], stdin=subprocess.PIPE, stdout=fo,
                                 stderr=subprocess.STDOUT, cwd=str(sandbox), env=sbx_env,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            try:
                p.stdin.write(b'n\nn\nn\n\n\n\n\n\n\n')   # 모든 prompt 에 N
                p.stdin.close()
            except OSError:
                pass
            try:
                p.wait(timeout=min(60, left))
            except subprocess.TimeoutExpired:
                _kill_tree(p.pid)
                p.wait(timeout=10)
                raise
        combined = outf.read_text(encoding='utf-8', errors='replace')
        errs = collect_errors(combined)
        errs += ['CMD_ERROR: ' + k for k in _KO_ERRORS if any(k.encode(e) in outf.read_bytes() for e in ('utf-8', 'cp949'))]
        if p.returncode != 0 and (not missing or p.returncode == 255):      # 도구가 없어 설치가 멈춘 것은 아래에서 미검사로 적는다, 255 는 cmd 구문 오류 · 오류 문구가 없어도 중간에 끝난 것 — 통과로 두면 뒤쪽 줄은 검사되지 않은 채 표식이 남는다
            errs.append(f'EXIT_CODE: {p.returncode}')
        if not errs and p.returncode:            # 멈춘 자리 뒤의 «도구 없음» 갈래는 돌지 않았다 → 통과로 세지 않는다
            skipped.append((label, f'종료 코드 {p.returncode} 로 중간에 멈춤'))
        else:
            results.append((label, errs, combined[:2000] if errs else None))
    except subprocess.TimeoutExpired:
        _o = sandbox / 'out.txt'
        results.append((label, ['TIMEOUT'], _o.read_text(encoding='utf-8', errors='replace')[-2000:] if _o.exists() else None))
    except Exception as e:
        results.append((label, [f'EXEC_ERR: {e}'], None))
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)   # 자기 격리 폴더만 (mkdtemp 로 만든 것)

any_err = False
for target, errs, output in results:
    if errs:
        any_err = True
        print(f"=== {target}: {len(errs)} errors ===")
        for e in errs:
            print(f"  - {e}")
        if output:
            print("--- output snippet ---")
            print(output[-1500:])
            print("---")
    else:
        print(f"=== {target}: OK ===")

_mods = [m_.name for m_ in sorted(Path('setup/modules').glob('[0-9]*.bat')) if f'setup/modules/{m_.name}' not in TARGETS]
if _mods:                                        # setup.bat 은 모듈을 부르지 않고 감사한다 → 부르는 모듈까지 본 것처럼 읽히지 않게
    print(f"=== 감사 대상 아님 (실행하지 않음): {', '.join(_mods)} ===")
_absent = [t_ for t_ in TARGETS if not Path(t_).exists()]
if _absent:
    print(f"=== 파일이 없어 검사하지 않음: {', '.join(_absent)} ===")
for label, why in skipped:
    print(f"=== {label}: 미검사 ({why}) ===")
# 키트 저장소(setup/modules 있음 · 전파 기록 없음 = lib/paths.is_kit_repo 와 같은 기준)에는 다섯 개가 모두 있어야 한다. 전파 대상에는 설치 파일이 없을 수 있어 실패로 보지 않는다
_lost = bool(_absent) and Path('setup/modules').is_dir() and not Path('.claude/state/kit-merge-manifest.json').exists()
if _lost:
    print('=== 실패: 키트의 설치 파일이 빠졌다 ===')
elif len(_absent) == len(TARGETS):               # 검사 0건은 통과가 아니므로 표식을 남기지 않는다
    print('=== 미측정: 검사한 설치 파일 0개 ===')
elif not any_err and not skipped:                # 돌지 못한 갈래가 있으면 통과 표식을 남기지 않는다 (다음에 다시)
    try:
        _STAMP.parent.mkdir(parents=True, exist_ok=True)
        _STAMP.write_text(_HASH, encoding='utf-8')
        _PART.unlink(missing_ok=True)
    except OSError:
        pass
else:
    try:
        _PART.parent.mkdir(parents=True, exist_ok=True)
        _PART.write_text('\n'.join([_HASH, *sorted(_done | {t_ for t_, e_, _ in results if not e_})]), encoding='utf-8')
    except OSError:
        pass
sys.exit(1 if any_err or skipped or _lost else 0)
