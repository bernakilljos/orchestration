"""post_write_pycheck.py 이식 - .py 편집 직후 py_compile 검사 (systemMessage JSON · 항상 exit 0).

성공 경로는 in-process py_compile (원본은 python 하위 프로세스). 실패 시에는 원본과 같은 오류 문구를 위해
원본 방식(하위 프로세스) 으로 한 번 더 돌려 stderr 를 얻는다. 핵심 폴더면 tools/run_quick_tests.py 도 원본처럼 실행.
stdin 은 원본과 같은 방식(시스템 기본 인코딩) 으로 읽는다 - 한글이 든 경로면 원본은 깨진 경로로 compile 해 "FAIL" 이 된다
(_common.py 의 PY_STDIN_FIX 설명 참고). 출력은 원본처럼 utf-8 + errors=replace (깨진 글자는 ?).
"""
from __future__ import annotations

import json
import os
import py_compile
import sys

from _common import Result, py_child_encoding, py_stdin_text

_CODE = "import py_compile,sys; py_compile.compile(sys.argv[1], doraise=True); print('OK')"


def _run(cmd, cwd, timeout=None):
    import subprocess

    # 원본: subprocess.run(..., text=True) - 부모(원본 프로세스) 의 기본 인코딩으로 자식 출력을 읽는다
    # R375 리뷰(88f5b2c0 · 전파 솔루션 공통 대기): 종전 timeout 없음 → 대상의 tools/run_quick_tests.py 가 .py 편집마다
    #   디스패처 상한(30+3초)까지 도구 호출을 붙잡고, 결과를 버린 뒤에도 자식이 남았다. subprocess.run 은 timeout 이면 자식을 종료한다.
    #   시간 초과 = 종료 코드 None (호출부가 «미확인» 으로 표시 · PASS 아님)
    # R375 f59fda98 검토: subprocess.run 의 timeout 은 직계 자식만 끝내 손자(시험이 띄운 하위 프로세스)가 남았다 →
    #   시간 초과면 프로세스 트리 전체 종료 (Windows taskkill /T · POSIX 새 세션 killpg) · 창 플래그는 정본 child_creationflags
    from _common import child_creationflags
    posix = os.name != "nt"
    import time as _time
    start = _time.monotonic()                     # abd6da1a 검토: 예산은 프로세스 시작 전부터 (생성 지연 포함)
    p = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, stdin=subprocess.DEVNULL,
                         creationflags=0 if posix else child_creationflags(), start_new_session=posix)
    try:
        out, err = p.communicate(timeout=None if timeout is None else max(0.0, timeout - (_time.monotonic() - start)))
    except subprocess.TimeoutExpired:
        # R375 0e15bbec 검토: 25+10+5초가 디스패처 30초를 넘던 것 → 정리 예산 5초(taskkill)+회수 2초 · 상한 20초와 합쳐 최대 27초
        cleaned = _kill_tree(p)
        try:
            p.communicate(timeout=2)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            cleaned = False
        return None, "", f"시간 초과 {timeout}초" + ("" if cleaned else " · 프로세스 정리 미확인")
    enc = py_child_encoding()
    return (p.returncode, out.decode(enc, "replace").replace("\r\n", "\n").strip(),
            err.decode(enc, "replace").replace("\r\n", "\n").strip())


def _kill_tree(p) -> bool:
    """트리 종료 · 성공 여부 (taskkill 비정상 종료·시간 초과·권한 = False → 호출부가 «정리 미확인» 표시)."""
    import subprocess
    ok = True
    try:
        if os.name == "nt":
            from _common import child_creationflags, kill_own_tree
            if kill_own_tree(p.pid):
                return True
            r = subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=5,
                               stdin=subprocess.DEVNULL, creationflags=child_creationflags())
            ok = r.returncode == 0   # abd6da1a 검토: 직계가 먼저 끝나 taskkill 이 «찾을 수 없음» 이면 손자 생존을 배제 못함 → 미확인
        else:
            import signal
            os.killpg(p.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        ok = False
    try:
        p.kill()
    except OSError:
        pass
    return ok


def _quick_timeout() -> float:
    """QUICK_TESTS_TIMEOUT_SEC — 유한 1~25초만 (NaN·Infinity·음수·과대값·형식 오류 = 기본 20초 ·
    디스패처 훅 상한 30초 안에서 끝나도록 25초 상한)."""
    import math
    try:
        v = float(os.environ.get("QUICK_TESTS_TIMEOUT_SEC", "20"))
    except ValueError:
        return 20.0
    if not math.isfinite(v) or v <= 0:
        return 20.0
    return min(max(v, 1.0), 20.0)   # 0e15bbec 검토: 정리 7초 포함 30초 안 → 상한 20초


def _emit(obj) -> Result:
    text = json.dumps(obj, ensure_ascii=False)
    # 원본 sys.stdout.reconfigure(encoding="utf-8", errors="replace") - 깨진 글자(서로게이트) 는 ? 로
    return Result(0, text.encode("utf-8", "replace").decode("utf-8"), "")


def run(ctx):
    try:
        payload = json.loads(py_stdin_text(ctx))
    except Exception:
        return None
    try:
        ti = payload.get("tool_input", {}) or {}
        file_path = ti.get("file_path") or ""
        if not isinstance(file_path, str):
            return None
        if not file_path.endswith(".py"):
            return None
        project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        abs_path = file_path
        if not os.path.isabs(abs_path):
            abs_path = os.path.normpath(os.path.join(project_dir, file_path))

        lines = []
        err = ""
        try:
            py_compile.compile(abs_path, doraise=True)
            rc = 0
        except Exception:
            rc, _o, err = _run([sys.executable, "-c", _CODE, abs_path], cwd=project_dir, timeout=15)
            if rc is None:
                rc = 1   # 문법 검사 자체가 시간 초과 = 실패로 되돌림 (통과로 보지 않음)
            if rc == 0:
                err = ""
        if rc == 0:
            lines.append(f"[OK] py_compile OK: {file_path}")
        else:
            lines.append(f"[FAIL] py_compile FAIL: {file_path}")
            if err:
                lines.append(err)

        core_prefixes = ("engine" + os.sep, "storage" + os.sep, "web" + os.sep, "tools" + os.sep, "app" + os.sep)
        rel_norm = os.path.normpath(file_path)
        if rel_norm.startswith(core_prefixes):
            qt = os.path.join(project_dir, "tools", "run_quick_tests.py")
            if os.path.exists(qt):
                qt_sec = _quick_timeout()
                rc2, out2, err2 = _run([sys.executable, qt], cwd=project_dir, timeout=qt_sec)
                if rc2 is None:
                    lines.append(f"[SKIP] quick_tests 시간 초과({qt_sec:g}초) — 결과 미확인 (통과 아님 · 커밋 전 회귀 게이트에서 확인)")
                elif rc2 == 0:
                    lines.append("[OK] quick_tests OK")
                else:
                    lines.append("[FAIL] quick_tests FAIL")
                    if out2:
                        lines.append(out2[-1200:])
                    if err2:
                        lines.append(err2[-1200:])
        msg = "\n".join(lines).strip()
        # 2026-11-13 (R249): 실패를 systemMessage 로만 내면 사용자에게만 보이고 Claude 는 못 받는다 (공식 hooks 문서:
        #   systemMessage = "Warning message shown to the user" · PostToolUse 의 decision "block" = "adds the reason next to
        #   the tool result") → 문법 오류인데 고치지 않고 완료로 넘어갔다. 실패면 reason 으로 Claude 에게 되돌린다.
        if any(ln.startswith("[FAIL]") for ln in lines):
            return _emit({"decision": "block", "systemMessage": msg,
                          "reason": msg[:3000] + "\n\n이 파일을 고친 뒤 같은 검사를 다시 통과시키고 나서 완료로 보고한다."})
        return _emit({"systemMessage": msg})
    except Exception as e:
        return _emit({"systemMessage": f"Hook error: {e}"})
