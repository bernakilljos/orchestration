# 996f622c 관측 도구 (12-25 · 증거 전용 · kit 코드 아님) — PYTHONPATH 에 이 폴더를 넣을 때만 켜진다.
# Windows 의 모든 자식 생성(subprocess·os.spawn·multiprocessing)이 거치는 _winapi.CreateProcess 를 감싸
# 실제 creation_flags 숫자 · env 인자(None = 부모 환경 상속) · 호출 위치(kit 안 첫 프레임)를 jsonl 한 줄로 남긴다.
# 기록이 실패해도 원래 CreateProcess 는 반드시 실행한다 (관측이 동작을 바꾸지 않음).
import os
import sys

_OUT = os.environ.get("ORCH_996F_PROBE_OUT")

if _OUT and sys.platform == "win32":
    try:
        import _winapi
        import json
        import time

        _orig = _winapi.CreateProcess
        _ROOT = os.path.normcase(os.environ.get("ORCH_996F_PROBE_ROOT", ""))

        def _site():
            f = sys._getframe(2)
            first = None
            while f is not None:
                fn = os.path.normcase(f.f_code.co_filename)
                if first is None and "subprocess" not in fn and "multiprocessing" not in fn and "sitecustomize" not in fn:
                    first = (f.f_code.co_filename, f.f_lineno)
                if _ROOT and fn.startswith(_ROOT) and "996f622c_createprocess_probe" not in fn:
                    return f.f_code.co_filename, f.f_lineno
                f = f.f_back
            return first or ("?", 0)

        def CreateProcess(app, cmd, proc_attrs, thread_attrs, inherit, flags, env, cwd, startup):
            try:
                path, line = _site()
                rec = {"t": round(time.time(), 3), "pid": os.getpid(), "flags": int(flags),
                       "env": "inherit" if env is None else ("empty" if not env else "custom"),
                       "env_keeps_probe": (env is None) or ("ORCH_996F_PROBE_OUT" in str(env)),
                       "file": path, "line": line, "cmd": str(cmd)[:160]}
                with open(_OUT, "a", encoding="utf-8") as fh:  # 줄 단위 append · 한 줄 = 한 번 write
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            except Exception:
                pass
            return _orig(app, cmd, proc_attrs, thread_attrs, inherit, flags, env, cwd, startup)

        _winapi.CreateProcess = CreateProcess
    except Exception:
        pass
