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

TARGETS = ['install.bat', 'install_codex.bat', 'install_gemini.bat']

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
    r'^(\s*)(timeout\s)',        # Git 의 GNU timeout 이 PATH 앞이면 «/t» 를 시간으로 못 읽음 · 대기는 감사에 무의미
    r'^(\s*)(choice\s)',         # 5~10초 자동 선택 대기 (감사 시간만 씀)
    r'^(\s*)(install_codex\.bat)',
    r'^(\s*)(install_gemini\.bat)',
]

# 12-27 105차: 괄호 블록 안의 한 줄짜리 for /f 가 claude 를 실제로 띄움(561 «claude plugin list») — echo 로 감싸면 줄 안 «)» 가
#   바깥 블록을 닫아 «do was unexpected» → rem 으로 바꾼다 (rem 은 줄 끝까지 무시) · 블록 여는 줄(끝 «(»)은 제외
REM_PATTERNS = [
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
                new_line = f"{indent}echo [DRYRUN] {rest}"
                break
        out.append(new_line)
    return '\r\n'.join(out) + '\r\n'

# 12-28 fc9d6559 지시 5: 감싼 뒤에도 «실행될 자리» 에 남은 외부 명령 = 감사가 실제로 실행한다 → 하나라도 있으면 cmd 를 띄우지 않는다.
#   줄 앞 낱말만 보던 DESTRUCTIVE 는 «& wscript …», «(wmic …», «C:\...\wscript.exe», «if exist x wscript …» 를 놓쳤다 (wmic … terminate 도 감싸지지 않았다)
_EXTERNAL = {
    'wscript', 'cscript', 'wmic', 'powershell', 'pwsh', 'reg', 'schtasks', 'taskkill', 'start', 'winget', 'npm', 'npx', 'pip', 'python', 'py',
    'node', 'claude', 'codex', 'gemini', 'volta', 'git', 'curl', 'certutil', 'setx', 'net', 'sc', 'msiexec', 'mshta', 'rundll32', 'regsvr32',
    'bcdedit', 'netsh', 'icacls', 'takeown', 'shutdown', 'robocopy', 'xcopy', 'choco', 'scoop', 'ollama', 'docker', 'bash', 'sh', 'cmd', 'explorer',
    'install_codex', 'install_gemini',
}
_RE_IF = re.compile(r'^if\s+(?:/i\s+)?(?:not\s+)?(?:exist\s+(?:"[^"]*"|\S+)|defined\s+\S+|errorlevel\s+\d+|'
                    r'(?:"[^"]*"|[^\s=]+)\s*(?:==|\b(?:equ|neq|lss|leq|gtr|geq)\b)\s*(?:"[^"]*"|[^\s(]+))\s*', re.IGNORECASE)
_RE_FOR = re.compile(r'^for\s+(?:/[a-z](?:\s+"[^"]*")?\s+)?%%?\S\s+in\s*\(', re.IGNORECASE)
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
        if not q and (c in '&|' or (c == ')' and re.match(r'\)\s*else\b', line[i:], re.IGNORECASE))):
            out.append(cur)
            cur = ''
        else:
            cur += c
        i += 1
    return out + [cur]


def _command_word(seg):
    """조각에서 실제로 실행될 첫 낱말 (경로·따옴표·확장자 뗀 소문자) · 실행할 것이 없으면 '' · for 의 in (…) 명령은 따로 본다."""
    s = seg.strip()
    while True:
        t = s.lstrip('@( \t)')
        low = t.lower()
        if low.startswith(('else ', 'else(', 'do ', 'do(', 'call ')):
            t = t[4 if low.startswith(('else', 'call')) else 2:]
        else:
            m = _RE_IF.match(t)
            if m:
                t = t[m.end():]
        if t == s:
            break
        s = t
    if not s or s.startswith(':') or re.match(r'rem\b', s, re.IGNORECASE) or _RE_SELF_RELAUNCH.match(s):
        return ''
    w = re.match(r'"([^"]*)"|([^\s"(/;,=]+(?:[\\/][^\s"(;,=]+)*)', s)
    word = ((w.group(1) if w.group(1) is not None else w.group(2)) if w else s).replace('^', '')
    word = re.split(r'[\\/]', word.strip())[-1].lower()
    return re.sub(r'\.(?:exe|cmd|bat|com|ps1|vbs)$', '', word)


def residual_commands(text):
    """감싼 본문에서 그대로 실행될 외부 명령 [(줄 번호, 낱말, 줄)] — ^ 로 이은 줄은 한 줄로 본다."""
    found, buf, start = [], '', 0
    for no, raw in enumerate(text.splitlines(), 1):
        start = start or no
        if re.search(r'(?:^|[^^])(?:\^\^)*\^$', raw):
            buf += raw[:-1]
            continue
        line, at, buf, start = buf + raw, start, '', 0
        if re.match(r'\s*@?(?:rem\b|::)', line, re.IGNORECASE):
            continue
        for seg in _segments(line):
            body = seg.strip().lstrip('@( \t')
            m = _RE_FOR.match(body)
            if m:
                rest = body[m.end():]
                inner, _, tail = rest.partition(') do ') if ') do ' in rest else rest.partition(') do')
                if '/f' in body[:m.end()].lower() and inner.strip()[:1] in ("'", '`'):
                    w = _command_word(inner.strip()[1:])
                    if w in _EXTERNAL:
                        found.append((at, 'for:' + w, line.strip()[:160]))
                body = tail
            w = _command_word(body)
            if w in _EXTERNAL or re.match(r'[%!]', w):
                found.append((at, w, line.strip()[:160]))
    return found


def collect_errors(combined):
    errs = []
    for m in re.finditer(r"'([^']+)'\s+is not recognized", combined):
        errs.append(f"NOT_RECOGNIZED: '{m.group(1)}'")
    for m in re.finditer(r'unexpected at this time', combined):
        errs.append("UNEXPECTED_AT_THIS_TIME")
    return errs

results = []
# 12-27 영역2: 훅 바깥 상한(tool-dispatch STOP_ASYNC 90초) 안에서 끝나야 통과 표식을 남긴다 — 종전 파일당 60초 × 3 = 180초 →
#   06:48 이후 15회 강제 종료 · 표식 없음 · 격리 폴더 잔류 → 전체 예산을 나눠 쓰고, 시간 제한이면 손자 프로세스까지 끝낸다
_BUDGET = float(os.environ.get('AUDIT_DRYRUN_BUDGET_SEC') or 75)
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


for target in TARGETS:
    if not Path(target).exists():
        continue
    content = Path(target).read_text(encoding='utf-8', errors='replace')
    transformed = transform(content)
    left_over = residual_commands(transformed)
    if left_over:                                # 실행될 외부 명령이 남음 = 감사가 설치를 실제로 하게 된다 → cmd 를 한 번도 띄우지 않고 실패
        results.append((target, [f'RESIDUAL_COMMAND 줄 {n}: {w} | {ln}' for n, w, ln in left_over], None))
        continue
    # 고유 임시 파일 (종전 고정 이름 _dryrun_<name> — 세션 2~3개가 같은 Stop 시점에 겹치면 서로 덮어씀)
    # 12-27 96차 #2: 감싼 install.bat 도 echo … > 파일·mkdir·copy 는 그대로 실행된다 — 종전엔 cwd = 저장소 루트·실제 사용자 폴더라
    #   «--dryrun-skip» 이 TARGET(상대 경로)로 풀려 저장소 아래·%USERPROFILE% 에 썼다 → 실행마다 격리 폴더(cwd·TEMP·사용자 폴더)에서만
    sandbox = Path(tempfile.mkdtemp(prefix=f'_dryrun_sbx_{Path(target).stem}_', dir=str(_TMP_DIR)))
    for _d in ('home', 'temp', 'appdata', 'localappdata'):
        (sandbox / _d).mkdir()
    tmp = sandbox / f'_dryrun_{Path(target).stem}.bat'
    sbx_env = {**os.environ, 'USERPROFILE': str(sandbox / 'home'), 'HOME': str(sandbox / 'home'),
               'TEMP': str(sandbox / 'temp'), 'TMP': str(sandbox / 'temp'),
               'APPDATA': str(sandbox / 'appdata'), 'LOCALAPPDATA': str(sandbox / 'localappdata'),
               'VOLTA_HOME': str(sandbox / 'localappdata' / 'Volta')}   # 97차 #6: 실제 Volta 설치를 상속하지 않음
    tmp.write_text(transformed, encoding='utf-8')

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
        if errs:
            results.append((target, errs, combined[:2000]))
        else:
            results.append((target, [], None))
    except subprocess.TimeoutExpired:
        _o = sandbox / 'out.txt'
        results.append((target, ['TIMEOUT'], _o.read_text(encoding='utf-8', errors='replace')[-2000:] if _o.exists() else None))
    except Exception as e:
        results.append((target, [f'EXEC_ERR: {e}'], None))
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

if not any_err:
    try:
        _STAMP.parent.mkdir(parents=True, exist_ok=True)
        _STAMP.write_text(_HASH, encoding='utf-8')
    except OSError:
        pass
sys.exit(1 if any_err else 0)
