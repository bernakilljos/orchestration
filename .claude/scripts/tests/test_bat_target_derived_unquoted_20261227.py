"""12-27 설계 검증 112차: 설치 대상 경로에서 만든 변수(set "X=%TARGET%…")가 따옴표 밖에서 %X% 로 쓰이면
경로 속 & ( ) 가 명령으로 해석된다 (15-auto-dev 41·52·102 실측) → 따옴표 밖은 지연 확장 !X! 만 허용.
cmd 따옴표 규칙: 줄의 « 글자마다 안/밖이 바뀐다 (\\" 도 따옴표로 셈). rem·:: 줄은 제외."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
EXT = "." + "bat"
_ENTRY = [ROOT / ("install" + EXT), ROOT / "setup" / ("setup" + EXT)]


_DIRS = [ROOT, ROOT / "setup", ROOT / "setup" / "modules", ROOT / ".claude" / "scripts"]


def _calls(text):
    """call "…\\이름.bat" 의 이름 (rem·:: 줄 제외 · 113차 D4)"""
    out = set()
    for ln in text.splitlines():
        s = _code(ln)
        if s is None:                                            # 115차 D8: @rem 도 주석
            continue
        for path in re.findall(r'(?i)\bcall\s+(?:"([^"]+\.' + EXT[1:] + r')"|([^\s"&|<>]+\.' + EXT[1:] + r'))(?![\w.])', s):   # 115차 D7: 따옴표 없는 call 도
            path = path[0] or path[1]
            path = re.sub(r"%~[a-z]*\d|%\w+%|!\w+!", "/", path)        # %~dp0·%MOD%·!X! = 폴더 자리
            out.add(re.split(r"[\\/]", path)[-1][: -len(EXT)])
    return out


def _code(ln):
    """116차 C4·C5: 주석 줄(rem·@rem·::)은 None · 따옴표 밖 «& rem …» 뒤쪽은 주석이라 잘라 냄 (call 수집·위반 검사 공용)"""
    s = ln.strip()
    if re.match(r"(?i)(@?rem\b|::)", s):
        return None
    inside = False
    for k, ch in enumerate(s):
        if ch == '"':
            inside = not inside
        elif ch == "&" and not inside and re.match(r"(?i)&\s*@?rem\b", s[k:]):
            return s[:k].rstrip()
    return s


def _called_modules():
    """설치 진입점에서 call 로 닿는 bat 전부 (모듈 + kit 스크립트 · 닿는 것을 따라 끝까지 · 113차 D1)
    — 수동 모듈(18·20 등)은 진입점이 부르지 않아 빠짐 · 이름을 못 찾으면 시험이 실패 (조용히 건너뛰지 않음 · 113차 D4)"""
    seen, todo, found = set(), list(_ENTRY), []
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        for n in sorted(_calls(f.read_text(encoding="utf-8", errors="replace"))):
            hit = [d / (n + EXT) for d in _DIRS if (d / (n + EXT)).is_file()]
            assert hit, f"{f.name} 이 부르는 {n}{EXT} 를 kit 안에서 못 찾음"
            if hit[0] not in seen:
                found.append(hit[0])
                todo.append(hit[0])
    return sorted(set(found) - set(_ENTRY))


FILES = _ENTRY + _called_modules()


def _outside(line):
    out, inside = [], False
    for ch in line:
        if ch == '"':
            inside = not inside
            continue
        if not inside:
            out.append(ch)
    return "".join(out)


def _violations(text):
    derived = {"TARGET"}
    for m in re.finditer(r'(?im)^\s*set\s+"?(\w+)=[^"\n]*[%!]TARGET[%!]', text):   # 116차 C6: 따옴표 없는 set X=%TARGET%… 도 파생
        derived.add(m.group(1).upper())
    bad = []
    for n, ln in enumerate(text.splitlines(), 1):
        s = _code(ln)
        if not s:                                                # 116차 C4: @rem 줄도 주석
            continue
        o = _outside(s)
        for v in re.findall(r"%(\w+)%", o):
            if v.upper() in derived:
                bad.append((n, v, s[:100]))
    return bad


def test_derived_target_vars_not_unquoted():
    got = {}
    for f in FILES:
        b = _violations(f.read_text(encoding="utf-8", errors="replace"))   # 113차 D4: 없는 파일을 조용히 건너뛰지 않음
        if b:
            got[f.name] = b
    assert got == {}, got


def test_called_module_list_is_not_empty():
    names = {f.name for f in _called_modules()}
    assert {"15-auto-dev" + EXT, "install_codex" + EXT, "init" + EXT} <= names, sorted(names)


def test_rem_call_is_not_counted():
    assert _calls('rem call "%MOD%\\99-old' + EXT + '"\n@rem call "%MOD%\\98-old' + EXT + '"\ncall "%MOD%\\01-core' + EXT + '" x\n') == {"01-core"}


def test_unquoted_call_is_counted():
    assert _calls('call .claude\\scripts\\codex' + EXT + ' %*\n') == {"codex"}


def test_checker_catches_unquoted_echo():
    t = 'set "W=%TARGET%\\x.bat"\necho Copied to %W%\nschtasks /tr "\\"%W%\\""\necho ok "%W%"\necho !W!\n'
    assert [v[0] for v in _violations(t)] == [2, 3]


def test_at_rem_and_trailing_rem_are_comments():
    """116차 C4·C5: @rem 줄의 %TARGET% · «& rem call …» 뒤쪽은 세지 않음 · C6: 따옴표 없는 set 파생은 셈"""
    got = (_violations("@rem echo %TARGET%\n"),
           _calls('echo a & rem call "x\\y' + EXT + '"\n'),
           [v for _n, v, _s in _violations("set X=%TARGET%\\z\necho %X%\n")])
    assert got == ([], set(), ["TARGET", "X"])   # set 줄 자신의 따옴표 밖 %TARGET% 도 위반
