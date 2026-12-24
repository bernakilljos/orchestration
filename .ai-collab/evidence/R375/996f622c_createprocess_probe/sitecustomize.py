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
                try:   # 12-25: 부르는 쪽 콘솔 유무 — flags 0 이어도 콘솔(숨은 것 포함)이 있으면 자식은 그 콘솔을 물려받아 새 창 없음
                    import ctypes
                    _b = (ctypes.c_uint32 * 1)()   # 정본 _common.child_creationflags 와 같은 판정 (GetConsoleWindow 는 숨은 콘솔에서 NULL)
                    rec["caller_console"] = ctypes.windll.kernel32.GetConsoleProcessList(_b, 1) > 0
                except Exception:
                    rec["caller_console"] = None
                data = (json.dumps(rec, ensure_ascii=False) + "\n").encode("utf-8")
                # 12-25 selftest c4: Windows «a» 덧붙이기는 프로세스 사이 원자적이 아님(끝 이동 + 쓰기) → 80줄 중 1줄 깨짐
                #   → 옆 잠금 파일 0번 바이트를 잡고 한 번에 쓴다 (잠금 실패 = 기록만 포기 · 원래 실행은 그대로)
                import msvcrt
                with open(_OUT + ".lock", "a+b") as lk:
                    lk.seek(0)
                    msvcrt.locking(lk.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        with open(_OUT, "ab") as fh:
                            fh.write(data)
                    finally:
                        lk.seek(0)
                        msvcrt.locking(lk.fileno(), msvcrt.LK_UNLCK, 1)
            except Exception:
                pass
            return _orig(app, cmd, proc_attrs, thread_attrs, inherit, flags, env, cwd, startup)

        _winapi.CreateProcess = CreateProcess
    except Exception:
        pass
