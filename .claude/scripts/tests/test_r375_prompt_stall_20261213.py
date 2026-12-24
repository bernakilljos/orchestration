"""R375-P0-PROMPT-STALL (2026-12-13) — UserPromptSubmit 디스패처 전체 기한·필수 훅·ctx 격리·출력 뒤 상한.

수정 전 결함 (prompt-dispatch.py 3760f167 시점):
- 각 훅 join(6초) 에 남은 예산을 반영하지 않아 12초 상한을 넘겨 최대 18초 (settings timeout 15초 → 강제 종료)
- 필수 ledger-auto-register 가 맨 끝이라 앞 훅이 느리면 «전체 상한 초과» 로 조용히 건너뜀 · 실패도 문맥에 표시 안 함
- 시간 초과로 버린 스레드가 공유 ctx 의 hook 이름을 덮어 mark 가 엉뚱한 훅에 기록
- 출력 뒤 로그·trace 가 상한 없이 프로세스 종료를 붙잡음

실제 훅 모듈 대신 가짜 모듈로 디스패처 main() 만 시험한다 (os._exit 때문에 하위 프로세스에서).
"""
import pytest
import json
import subprocess
import sys
import textwrap
import time
from pathlib import Path

DISPATCH = Path(__file__).resolve().parents[2] / "hooks" / "prompt-dispatch.py"

DRIVER = textwrap.dedent(r'''
    import importlib.util, json, sys, time, types
    cfg = json.loads(sys.argv[2])
    spec = importlib.util.spec_from_file_location("pd", sys.argv[1])
    pd = importlib.util.module_from_spec(spec); spec.loader.exec_module(pd)
    import _common
    def _slow_trace(*a, **k):
        time.sleep(cfg.get("trace_sleep", 0))
    _common.trace_emit = _slow_trace
    pd._write_log = lambda lines: open(cfg["log"], "a", encoding="utf-8").write("\n".join(lines) + "\n")
    pd.TOTAL_BUDGET_SEC = cfg["budget"]; pd.HOOK_TIMEOUT_SEC = cfg["hook_to"]; pd.POST_BUDGET_SEC = cfg.get("post", 1.0)
    hooks = []
    for name, behave in cfg["hooks"]:
        mod = types.ModuleType("fake_" + name.replace("-", "_"))
        def run(ctx, _b=behave, _n=name):
            if _b.startswith("sleep:"):
                time.sleep(float(_b[6:]))
                ctx.mark("late")
                return "OUT " + _n
            if _b == "raise":
                raise RuntimeError("boom")
            ctx.mark("ok")
            return "OUT " + _n
        mod.run = run
        sys.modules[mod.__name__] = mod
        hooks.append((name, mod.__name__))
    pd.HOOKS = hooks
    sys.exit(pd.main([]))
''')


def _run(tmp_path, hooks, budget=1.5, hook_to=0.8, trace_sleep=0.0, post=1.0):
    drv = tmp_path / "drv.py"
    drv.write_text(DRIVER, encoding="utf-8")
    log = tmp_path / "pd.log"
    cfg = {"hooks": hooks, "budget": budget, "hook_to": hook_to, "trace_sleep": trace_sleep, "post": post, "log": str(log)}
    payload = json.dumps({"session_id": "test-sess-1234", "prompt": "x"}).encode()
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-X", "utf8", str(drv), str(DISPATCH), json.dumps(cfg)],
                       input=payload, capture_output=True, timeout=60,
                       env={**__import__("os").environ, "PROMPT_INJECT_DEDUPE": "0"})
    wall = time.perf_counter() - t0
    out = json.loads(r.stdout.decode("utf-8") or "{}")
    ctx_text = out.get("hookSpecificOutput", {}).get("additionalContext", "")
    return r, wall, ctx_text, (log.read_text(encoding="utf-8") if log.exists() else "")


def test_normal_all_hooks_fast(tmp_path):
    r, wall, text, log = _run(tmp_path, [["user-approval", "ok"], ["a", "ok"], ["ledger-auto-register", "ok"]])
    assert r.returncode == 0, r.stderr
    assert text.split("\n\n") == ["OUT user-approval", "OUT a", "OUT ledger-auto-register"]  # 출력 순서 = HOOKS 순서
    assert "TIMEOUT" not in log and "SKIP" not in log


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_slow_optional_cannot_exceed_budget_and_required_still_runs(tmp_path):
    hooks = [["user-approval", "ok"], ["s1", "sleep:5"], ["s2", "sleep:5"], ["s3", "sleep:5"], ["ledger-auto-register", "ok"]]
    r, wall, text, log = _run(tmp_path, hooks, budget=1.5, hook_to=0.8)
    assert r.returncode == 0, r.stderr
    assert "OUT ledger-auto-register" in text          # 맨 끝에 있어도 예산 때문에 건너뛰지 않음
    assert "SKIP s3" in log or "TIMEOUT s3" in log
    assert wall < 1.5 + 1.0 + 1.5, wall                 # 기한 + 출력 뒤 상한 + 프로세스 기동 여유 (수정 전: 0.8×3 = 2.4초 대기 + 기동)


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_remaining_budget_shortens_each_wait(tmp_path):
    # 예산 1.0 · 훅 상한 0.8 · 느린 훅 2개 → 둘째는 0.2초만 기다려야 한다 (수정 전 0.8초)
    r, wall, text, log = _run(tmp_path, [["s1", "sleep:5"], ["s2", "sleep:5"]], budget=1.0, hook_to=0.8)
    line = [ln for ln in log.splitlines() if "total=" in ln][0]
    total_ms = float(line.split("total=")[1].split("ms")[0])
    assert total_ms < 1300, line


def test_required_failure_is_explicit(tmp_path):
    r, wall, text, log = _run(tmp_path, [["user-approval", "raise"], ["a", "ok"], ["ledger-auto-register", "sleep:5"]],
                              budget=3.0, hook_to=0.5)
    assert r.returncode == 0, r.stderr
    assert "[필수 훅 실패 · user-approval]" in text and "승인 무효" in text
    assert "[필수 훅 실패 · ledger-auto-register]" in text
    assert "OUT a" in text


def test_abandoned_thread_does_not_hijack_next_hook_marks(tmp_path):
    # s1 은 0.3초 뒤 시간 초과로 버려지고 0.6초에 mark("late") — 다음 훅 b 의 이름으로 기록되면 안 됨
    r, wall, text, log = _run(tmp_path, [["s1", "sleep:0.6"], ["b", "sleep:0.5"]], budget=3.0, hook_to=0.3, post=1.0)
    assert "b.late" not in log, log


@pytest.mark.timing   # 벽시계 제한 10초 이하 — 병렬 부하와 겹치면 실패 (12-17 R824) · 기준 그대로 단독 실행
def test_post_output_logging_is_bounded(tmp_path):
    r, wall, text, log = _run(tmp_path, [["a", "ok"]], trace_sleep=10, post=0.5)
    assert r.returncode == 0
    assert "OUT a" in text
    assert wall < 0.5 + 2.5, wall                        # 수정 전: trace 10초를 기다림


def _run_raw(tmp_path, payload: bytes):
    drv = tmp_path / "drv.py"
    drv.write_text(DRIVER, encoding="utf-8")
    log = tmp_path / "pd.log"
    cfg = {"hooks": [["a", "ok"]], "budget": 3, "hook_to": 2, "trace_sleep": 0, "post": 1.0, "log": str(log)}
    r = subprocess.run([sys.executable, "-X", "utf8", str(drv), str(DISPATCH), json.dumps(cfg)],
                       input=payload, capture_output=True, timeout=60,
                       env={**__import__("os").environ, "PROMPT_INJECT_DEDUPE": "0"})
    return r, (log.read_text(encoding="utf-8") if log.exists() else "")


def test_02e1_non_utf8_prompt_is_flagged_not_silently_replaced(tmp_path):
    """02e1b556 «비 UTF-8 지시 손실»: 종전 errors=replace 로 조용히 대체 → 손상 알림을 맨 앞에 주입 + 로그 INPUT-LOSSY · 정상 입력은 알림 없음."""
    bad = b'{"session_id":"s","prompt":"\xea\xb0\x80 \xff\xfe \xeb\x82\x98"}'
    r, log = _run_raw(tmp_path, bad)
    assert r.returncode == 0
    ctx = json.loads(r.stdout.decode("utf-8"))["hookSpecificOutput"]["additionalContext"]
    assert ctx.startswith("[입력 인코딩 손상]") and "2곳" in ctx and "OUT a" in ctx
    assert "INPUT-LOSSY" in log
    good = json.dumps({"session_id": "s", "prompt": "정상 지시"}, ensure_ascii=False).encode("utf-8")
    r2, log2 = _run_raw(tmp_path / "g" if (tmp_path / "g").mkdir() is None else tmp_path, good)
    assert "입력 인코딩 손상" not in r2.stdout.decode("utf-8") and "INPUT-LOSSY" not in log2


def test_user_approval_gets_own_longer_timeout(tmp_path):
    """12-23 사용자 «6초말고 12초로»: 승인 훅은 일반 상한(hook_to)보다 길게 기다린다 (종전 6초 초과 → 승인 기록 버림)."""
    r, wall, text, log = _run(tmp_path, [["user-approval", "sleep:1.5"], ["a", "ok"], ["ledger-auto-register", "ok"]],
                              budget=3.0, hook_to=0.8)
    assert r.returncode == 0, r.stderr
    assert "OUT user-approval" in text
    assert "TIMEOUT user-approval" not in log


def test_approval_timeout_fits_outer_settings_timeout():
    import importlib.util
    spec = importlib.util.spec_from_file_location("pd_cfg", DISPATCH)
    pd = importlib.util.module_from_spec(spec); spec.loader.exec_module(pd)
    assert pd.HOOK_TIMEOUT_OVERRIDE.get("user-approval") == 12.0
    worst = sum(pd.HOOK_TIMEOUT_OVERRIDE.get(n, pd.HOOK_TIMEOUT_SEC) for n in pd.REQUIRED_HOOKS) + pd.POST_BUDGET_SEC
    for f in (DISPATCH.parents[1] / "settings.json", DISPATCH.parents[2] / "setup" / "templates" / "settings.template.json"):
        cfg = json.loads(f.read_text(encoding="utf-8"))
        to = [h["timeout"] for g in cfg["hooks"]["UserPromptSubmit"] for h in g["hooks"] if "prompt-dispatch.py" in h["command"]]
        assert to and to[0] > worst, (f, to, worst)
