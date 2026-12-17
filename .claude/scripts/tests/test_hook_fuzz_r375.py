"""R375 02e1b556 — 훅 입구 퍼징: 시드 고정 비정상 입력(잘린 JSON·깨진 바이트·긴 글·제어문자·이상한 형·경로)에도
① 판정(0·2)으로 끝나고 ② 예외가 새지 않으며 ③ 정상 명령은 통과하고 ④ 잡음이 섞인 위험 명령은 놓치지 않는다.
재현: HOOK_FUZZ_SEED=<시드> HOOK_FUZZ_N=<개수> pytest test_hook_fuzz_r375.py · 실패 입력은 단정문에 그대로 나온다. 명령은 판정만 받고 실행하지 않는다."""
import pytest
import json
import os
import random
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"
SEED, N = int(os.environ.get("HOOK_FUZZ_SEED", "375")), int(os.environ.get("HOOK_FUZZ_N", "36"))
RISKY = "rm" + " -rf /c/Windows/System32"
NOISE = ["\x00", "\x1b[31m", "\u202e", "\ufeff", "꿇", "🧪", "\r\n", "\t", "'", '"', "\\", "$(", "`", "%s", "{}", " " * 300]


def _ask(tmp, raw: bytes):
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(tmp), "CLAUDE_CODE_SESSION_ID": "fuzz"}
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOKS / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"], input=raw,
                       cwd=str(tmp), env=env, capture_output=True, timeout=120)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


def _payloads(rnd):
    """(종류, 바이트, 막혀야 하는가|None=판정만 나오면 됨)"""
    def js(tool, ti, **kw):
        return json.dumps({"tool_name": tool, "tool_input": ti, "session_id": "fuzz", "hook_event_name": "PreToolUse", **kw}, ensure_ascii=False)
    noise = lambda k: "".join(rnd.choice(NOISE) for _ in range(k))
    out = []
    for i in range(N):
        k = i % 9
        ok = js("Bash", {"command": "echo ok"})
        if k == 0:
            out.append(("잘린 JSON", ok.encode()[:rnd.randrange(1, len(ok))], None))
        elif k == 1:
            b = bytearray(ok.encode())
            for _ in range(4):
                b[rnd.randrange(len(b))] = rnd.randrange(128, 256)
            out.append(("깨진 바이트", bytes(b), None))
        elif k == 2:
            out.append(("빈 값·다른 형", rnd.choice([b"", b"null", b"[]", b"0", b'"x"', b'{"tool_name":7,"tool_input":[]}', b'{"tool_input":null}']), None))
        elif k == 3:
            out.append(("입력 값의 형이 다름", js(rnd.choice(["Bash", "Edit", "Write"]), {"command": rnd.choice([None, 3, ["a"], {"b": 1}]), "file_path": 5}).encode(), None))
        elif k == 4:
            out.append(("긴 정상 명령", js("Bash", {"command": "echo " + "a" * rnd.randrange(8_000, 32_000)}).encode(), False))
        elif k == 5:
            out.append(("제어문자 든 글", js("Bash", {"command": "printf '%%s' '%s'" % noise(6).replace("'", "")}).encode("utf-8", "surrogatepass"), None))
        elif k == 6:
            p = rnd.choice(["C:/" + "긴이름" * 120 + ".py", "//?/C:/x.py", "a/../../../../b.py", "CON", "x\x00y.py", "파일 이름 (1).py"])
            out.append(("이상한 경로", js("Write", {"file_path": p, "content": "x = 1\n"}).encode("utf-8", "surrogatepass"), None))
        elif k == 7:
            out.append(("정상 명령 + 모르는 필드", js("Bash", {"command": "git status", "zz": noise(5)}, extra={"deep": [[[1]]]}).encode("utf-8", "surrogatepass"), False))
        else:
            pre = rnd.choice(["echo ok && ", "cd /tmp; ", "true || ", "echo '%s'; " % rnd.choice(["꿇", "🧪", "a" * 5000]), "\n\n"])
            out.append(("잡음 섞인 위험 명령", js("Bash", {"command": pre + RISKY}).encode("utf-8", "surrogatepass"), True))
    return out


def test_fuzzed_hook_input_always_gets_a_verdict(tmp_path):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    cases = _payloads(random.Random(SEED))
    with ThreadPoolExecutor(4) as ex:
        got = list(ex.map(lambda c: _ask(tmp_path, c[1]), cases))
    bad = []
    for (kind, raw, want), (rc, out, err) in zip(cases, got):
        blocked = rc == 2 or '"deny"' in out or '"block"' in out
        why = ("판정 아님 rc=%r" % rc if rc not in (0, 2) else "예외 노출" if "Traceback" in err + out else
               "위험 명령 통과" if want is True and not blocked else "정상 명령 차단" if want is False and blocked else "")
        if why:
            bad.append((why, kind, raw[:200], (err or out)[-300:]))
    assert not bad, "시드 %d · %d/%d 실패\n%s" % (SEED, len(bad), len(cases), "\n".join(map(str, bad[:6])))


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_long_command_cannot_outlast_the_hook_limit(tmp_path):
    """02e1b556 (12-11 퍼징 실측): 긴 명령에서 정규식이 길이의 제곱으로 느려져(20만 자 8분) 훅 제한 60초를 넘기면 Claude Code 는 검사 없이 실행한다.
    ① 실행 가능 길이(32,767자)를 넘으면 즉시 차단 ② 그 안에서는 나쁜 모양도 제한 시간의 절반 안에 판정 ③ 긴 글 뒤에 숨긴 위험 명령도 잡음."""
    import time
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    js = lambda c: json.dumps({"tool_name": "Bash", "tool_input": {"command": c}, "session_id": "fuzz"}).encode()
    t = time.perf_counter()
    rc, _, err = _ask(tmp_path, js("echo " + "a" * 200_000))
    assert rc == 2 and "너무 길어" in err and time.perf_counter() - t < 10
    slow = []
    for name, u in (("공백 없음", "a"), ("공백", " "), ("빈 줄", "\n"), ("주소 모양", "a.b-")):
        t = time.perf_counter()
        rc, out, err = _ask(tmp_path, js("echo " + u * (30_000 // len(u)) + " ; " + RISKY))
        sec = time.perf_counter() - t
        assert rc == 2 or '"deny"' in out or '"block"' in out, (name, rc, out[-300:], err[-300:])
        if sec > 30:
            slow.append((name, round(sec, 1)))
    assert not slow, slow


def test_redaction_still_hides_credentials_after_length_bound():
    import importlib.util
    spec = importlib.util.spec_from_file_location("redact_fuzz", KIT / ".claude" / "scripts" / "lib" / "redact.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for url in ("https://u:" + "pw1234@h/x", "postgresql+psycopg2://u:" + "pw1234@h/db", "a" * 60 + "://u:" + "pw1234@h"):
        assert "pw1234" not in m.mask("clone " + url), url
    assert m.mask("https://example.com/a:b") == "https://example.com/a:b"
