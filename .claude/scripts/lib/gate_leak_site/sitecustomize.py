"""회귀 게이트의 pytest 와 그 자식 파이썬이 시작할 때 자동으로 읽힌다 (R375 3e89fe64 · PYTHONPATH 에 이 폴더가 있을 때만).

운영 DB 를 «쓸 수 있게» 여는 데 성공하면 한 줄 남긴다 → 게이트가 운영 DB 변경을 «시험이 연 것» 과 «다른 세션이 쓴 것» 으로 나눈다.
막는 일은 하지 않는다 (차단은 lib/state_db 가드 몫 · 가드가 막은 시도는 연결 성공이 없어 기록되지 않는다).
기록 실패도 시험을 멈추지 않는다 — 대신 게이트가 «armed» 줄이 없으면 확인 불가로 본다.
한계: 파이썬이 아닌 프로그램, -I·-S 로 띄운 파이썬, 게이트 프로세스 트리 밖으로 넘긴 작업(예약 작업 등), 다른 DB 연결의 ATTACH 는 보이지 않는다."""
import os
import sys

_DB, _LOG = os.environ.get("GATELEAK_DB"), os.environ.get("GATELEAK_LOG")


def _paths():
    """경로 비교 정본 lib/paths.py — 기록이 켜졌을 때만 파일로 읽는다 (sys.path 를 바꾸지 않아 시험의 import 에 영향 없음)."""
    from importlib.util import module_from_spec, spec_from_file_location
    spec = spec_from_file_location("_gateleak_paths", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "paths.py"))
    m = module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _target(raw):
    """(실제 경로, 쓸 수 있는가) — URI 의 mode=ro·memory 와 immutable=1 은 쓸 수 없음."""
    s = os.fsdecode(raw)
    if not s.startswith("file:"):
        return s, True
    from urllib.parse import parse_qs, unquote
    path, _, query = s[5:].split("#", 1)[0].partition("?")
    if path.startswith("//"):
        path = "/" + path[2:].partition("/")[2]
    path = unquote(path)
    if os.name == "nt" and len(path) > 2 and path[0] == "/" and path[2] == ":":
        path = path[1:]
    q = parse_qs(query)
    return path, not (q.get("mode", [""])[-1] in ("ro", "memory") or q.get("immutable", [""])[-1] == "1")


def _install():
    import threading
    _canon = _paths().real
    want, wait = _canon(_DB), threading.local()

    def note(kind):
        try:
            who = os.environ.get("ORCH_TEST_ID") or os.environ.get("PYTEST_CURRENT_TEST") or "-"
            line = "%s\t%d\t%s\n" % (kind, os.getpid(), " ".join(who.split())[:300])
            fd = os.open(_LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, "O_BINARY", 0))
            try:
                os.write(fd, line.encode("utf-8", "backslashreplace"))
            finally:
                os.close(fd)
        except Exception:
            pass

    try:
        with open(_LOG, "rb") as fh:
            armed = b"armed\t" in fh.read(65536)
    except OSError:
        armed = False
    if not armed:
        note("armed")

    def hook(event, args):
        if event == "sqlite3.connect":
            wait.hit = False
            try:
                path, writable = _target(args[0])
                wait.hit = writable and path not in ("", ":memory:") and _canon(path) == want
            except Exception:
                pass
        elif event == "sqlite3.connect/handle" and getattr(wait, "hit", False):
            wait.hit = False
            note("open")

    sys.addaudithook(hook)


if _DB and _LOG:
    try:
        _install()
    except Exception:
        pass
