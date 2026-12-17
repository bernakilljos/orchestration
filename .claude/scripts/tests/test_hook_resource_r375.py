"""R375 개선 19 (2026-12-01): Hook 별 CPU 시간 + 디스패처 최대 메모리 기록 — 기존 tool-dispatch.log 형식 불변 · 별도 jsonl."""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[2] / "hooks" / "tool-dispatch.py"


def _load():
    sys.path.insert(0, str(HOOK.parent))
    spec = importlib.util.spec_from_file_location("td_res_test", HOOK)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_resource_log_written_with_cpu_and_peak(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    m._write_resource_log("pre", "Bash", 12.5, [("a", 3.0, 1.5), ("b[spawn]", 9.0, None)])
    row = json.loads((tmp_path / ".claude" / "logs" / "hook-resource.jsonl").read_text(encoding="utf-8"))
    assert row["event"] == "pre" and row["hooks"] == {"a": [3.0, 1.5], "b[spawn]": [9.0, None]}
    assert row["peak_rss_mb"] is None or row["peak_rss_mb"] > 0


@pytest.mark.skipif(os.name != "nt", reason="Windows 의사 핸들 인자 형식 회귀")
def test_peak_rss_measured_on_windows():
    """실측 결함 회귀: GetProcessMemoryInfo 인자 형식이 없으면 의사 핸들(-1) OverflowError 로 늘 None."""
    assert (_load()._peak_rss_mb() or 0) > 0


@pytest.mark.skipif(os.name != "nt", reason="Windows 프로세스 핸들 CPU")
def test_child_cpu_ms_after_exit():
    m = _load()
    p = subprocess.Popen([sys.executable, "-c", "s=0\nfor i in range(3_000_000): s+=i"])
    p.wait()
    v = m._child_cpu_ms(p)
    assert v is not None and v > 0


def test_resource_log_rotates_over_cap(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    lp = tmp_path / ".claude" / "logs" / "hook-resource.jsonl"
    lp.parent.mkdir(parents=True)
    lp.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    m._write_resource_log("post", "Edit", 1.0, [])
    assert (lp.parent / "hook-resource.jsonl.1").exists() and lp.stat().st_size < 1024


def test_62_calls_keep_order_duplicates_outcome_and_cid(tmp_path, monkeypatch):
    """62차 M06: 이름 dict 는 같은 hook 2회 호출을 하나로 합침 → calls 에 호출 단위(순서·결과·상관 ID) 보존."""
    m = _load()
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    m._write_resource_log("pre", "Bash", 5.0, [("a", 1.0, 0.5), ("a", 2.0, None), ("b", 1.0, 0.1)],
                          ["ok", "block", "error"], "toolu_x")
    row = json.loads((tmp_path / ".claude" / "logs" / "hook-resource.jsonl").read_text(encoding="utf-8"))
    assert row["cid"] == "toolu_x"
    assert [(c["seq"], c["name"], c["outcome"]) for c in row["calls"]] == [(0, "a", "ok"), (1, "a", "block"), (2, "b", "error")]
    assert list(row["hooks"]) == ["a", "b"]                         # 종전 dict 는 호환 유지 (중복이 사라지는 것이 결함 원인)


@pytest.mark.timing   # 벽시계 제한이 있는 시험 — 병렬 부하에서만 실패(12-17 게이트 055b074f) · 기준은 그대로, 단독 실행
def test_required_control_without_verdict_blocks_and_helper_does_not(tmp_path):
    """2edc2bbd: 필수 제어가 오류·시간 초과로 판정을 못 내면 실제 디스패처가 막음(rc 2 · 사유) · 보조 훅 실패와 정상 None 은 통과."""
    hooks = tmp_path / ".claude" / "hooks"
    (hooks / "tool").mkdir(parents=True)
    (tmp_path / ".claude" / "logs").mkdir()
    (hooks / "tool" / "boom.py").write_text("def run(ctx):\n    raise RuntimeError('깨짐')\n", encoding="utf-8")
    (hooks / "tool" / "slow.py").write_text("import time\ndef run(ctx):\n    time.sleep(60)\n", encoding="utf-8")
    (hooks / "tool" / "quiet.py").write_text("def run(ctx):\n    return None\n", encoding="utf-8")
    code = ("import sys,importlib.util as u;sys.path.insert(0,sys.argv[2]);s=u.spec_from_file_location('td',sys.argv[1]);"
            "m=u.module_from_spec(s);s.loader.exec_module(m);m.ROOT=sys.argv[3];m.TOOL_DIR=sys.argv[2];"
            "m.PRE[:]=[(sys.argv[4],sys.argv[5],'Bash',-2.5,None)];sys.exit(m.main(['pre']))")

    def run(name, mod):
        return subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(HOOK), str(hooks / "tool"), str(tmp_path), name, mod],
                              input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "git commit -m x"}}),
                              capture_output=True, text=True, encoding="utf-8", timeout=60)
    for rc in (1, 127, -9, 3221225786):                                        # 9b0ea075: 비정상 종료 코드 = 판정 없음
        (hooks / "tool" / "rc.py").write_text(f"from _common import Result\ndef run(ctx):\n    return Result({rc}, '', '죽음')\n", encoding="utf-8")
        r = run("secret-scan", "rc")
        assert r.returncode == 2 and f"종료 코드 {rc}" in r.stderr and "죽음" in r.stderr, (rc, r.stderr)
        assert run("log_bash_command", "rc").returncode == 0, rc               # 보조 훅은 종전대로
    (hooks / "tool" / "rc.py").write_text("from _common import Result\ndef run(ctx):\n    return Result(0, '', '')\n", encoding="utf-8")
    assert run("secret-scan", "rc").returncode == 0
    (hooks / "tool" / "rc.py").write_text("from _common import Result\ndef run(ctx):\n    return Result(2, '', '원래 사유')\n", encoding="utf-8")
    r = run("secret-scan", "rc")
    assert r.returncode == 2 and "원래 사유" in r.stderr and "판정을 내지 못함" not in r.stderr
    for name, mod in (("secret-scan", "boom"), ("approval-gate-detect", "slow")):
        r = run(name, mod)
        assert r.returncode == 2 and name in r.stderr and {"boom": "깨짐", "slow": "초과"}[mod] in r.stderr, (name, r.stderr)
    assert run("secret-scan", "quiet").returncode == 0
    assert run("log_bash_command", "boom").returncode == 0
    assert run("log_bash_command", "slow").returncode == 0


def test_every_hook_is_classified_and_required_ones_are_registered():
    m = _load()
    by = {h[0]: h for h in m.PRE}
    assert m.REQUIRED_PRE <= set(by)
    assert all("Edit" not in by[n][2] for n in m.REQUIRED_PRE)        # 훅이 깨져도 고칠 길은 남김
    SPAWN = "SPAWN secret-scan: TIMEOUT (spawn 결과 버림)"
    got = dict(m._close_required([("secret-scan", None), ("scope-lock", None), ("approval-gate-detect", None)], [SPAWN]))
    assert got["secret-scan"].rc == 2 and got["scope-lock"] is None and got["approval-gate-detect"] is None


@pytest.mark.parametrize("flags", [0, 0x08000000] if os.name == "nt" else [0])
def test_54b3_no_window_spawn_keeps_output_exit_code_and_timeout(tmp_path, monkeypatch, flags):
    """54b3547d: 창 방지 옵션을 켜든(콘솔 없는 부모) 끄든(물려받음) 공통 실행부가 출력·오류 출력·종료 코드·시간 초과를 그대로 전달."""
    m = _load()
    import _common
    monkeypatch.setattr(m, "ROOT", str(tmp_path))
    monkeypatch.setattr(_common, "child_creationflags", lambda depth=0: flags)
    (tmp_path / "ok.sh").write_text("cat; echo 한글출력; echo 오류글 >&2; exit 7\n", encoding="utf-8", newline="\n")
    (tmp_path / "slow.sh").write_text("sleep 30\n", encoding="utf-8", newline="\n")
    res, err = m._spawn_collect(m._spawn_start(_common.Spawn("ok.sh"), b"in:"), 30)
    assert err is None and (res.rc, res.out, res.err) == (7, "in:한글출력\n", "오류글\n")
    box = m._spawn_start(_common.Spawn("slow.sh"), b"")
    res, err = m._spawn_collect(box, 1)
    assert res is None and "TIMEOUT" in err                                            # 시간 초과는 성공·빈 결과로 바뀌지 않음
    assert box["proc"].wait(timeout=15) is not None                                     # 남은 프로세스 없음


def test_broken_dispatcher_blocks_instead_of_running_unchecked(tmp_path):
    """2edc2bbd (검토 ac9357d0 «디스패처 자체 실패»): 디스패처가 문법 오류·예외·비정상 코드로 끝나면 종전엔 1 = 통과 → 모든 검사가 빠짐.
    바깥 막: 판정 0·2 는 그대로 · 그 밖은 차단 · 훅을 고치는 Edit 는 허용 · 등록도 이 막을 거침."""
    import json
    import shutil
    import subprocess
    import sys
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(HOOK.with_name("pre-dispatch-guard.py"), hooks)

    def run(body, tool="Bash", **ti):
        (hooks / "tool-dispatch.py").write_text(body, encoding="utf-8")
        raw = json.dumps({"tool_name": tool, "tool_input": ti or {"command": "echo 한글"}}, ensure_ascii=False)
        r = subprocess.run([sys.executable, "-X", "utf8", str(hooks / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"],
                           input=raw, capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout, r.stderr
    ok = "import sys\nd = sys.stdin.buffer.read().decode('utf-8')\nassert sys.argv[1:] == ['pre'] and '한글' in d\nprint('{}')\nsys.exit(%s)\n"
    assert run(ok % 0) == (0, "{}\n", "") and run(ok % 2)[0] == 2                      # 정상 판정은 그대로 (입력·인자 전달)
    broken = {"문법": "def (:\n", "예외": "raise RuntimeError('x')\n", "코드1": "import sys; sys.exit(1)\n", "판정 없이 끝": "x = 1\n",
              "입력 읽은 뒤 죽음": "import sys; sys.stdin.buffer.read(); 1/0\n"}
    for name, body in broken.items():
        rc, _, err = run(body)
        assert rc == 2 and "[차단]" in err, name
        assert run(body, "Write", file_path=str(tmp_path / "src" / "a.py"))[0] == 2, name   # 제품 파일 쓰기도 검사 없이 X
        rc, _, err = run(body, "Edit", file_path=str(hooks / "tool-dispatch.py"))
        assert rc == 0 and "[경고]" in err, name                                            # 고치는 길은 열어 둠
    assert run(broken["문법"], "Edit", file_path=str(hooks / ".." / ".." / "src" / "a.py"))[0] == 2   # 경로 우회 X
    s = json.loads((HOOK.parents[1] / "settings.json").read_text(encoding="utf-8"))
    cmds = [h["command"] for m in s["hooks"]["PreToolUse"] for h in m["hooks"]]
    assert cmds == ['python -X utf8 "$CLAUDE_PROJECT_DIR/.claude/hooks/pre-dispatch-guard.py" tool-dispatch.py pre']


def test_824576f2_hung_dispatcher_times_out_to_block(tmp_path):
    """824576f2: 디스패처가 같은 프로세스에서 멈추면(무한 대기) 바깥 막도 판정을 못 돌려줬다 → 호스트 timeout 은 PreToolUse 를 막지 않음
    (공식 hooks 문서 «a timed-out command hook doesn't block the tool call»). 고침 ① 내부 기한 안에 차단(고치는 Edit 는 경고 통과)
    ② 등록에 onFailure=block (C 코드 정지·막 자체 사망·python 실행 불가는 호스트가 차단) ③ 기한 < 등록 timeout ④ 전파도 onFailure 동기화."""
    import importlib.util
    import json
    import shutil
    import subprocess
    import sys
    import time
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    shutil.copy(HOOK.with_name("pre-dispatch-guard.py"), hooks)
    (hooks / "tool-dispatch.py").write_text("import time" + chr(10) + "while True:" + chr(10) + "    time.sleep(0.05)" + chr(10),
                                            encoding="utf-8")
    env = dict(__import__("os").environ, GUARD_DEADLINE_S="1.5")

    def run(tool, **ti):
        raw = json.dumps({"tool_name": tool, "tool_input": ti}, ensure_ascii=False)
        t0 = time.monotonic()
        r = subprocess.run([sys.executable, "-X", "utf8", str(hooks / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"],
                           input=raw, capture_output=True, text=True, encoding="utf-8", env=env, timeout=30)
        return r.returncode, r.stderr, time.monotonic() - t0
    rc, err, dt = run("Bash", command="echo hi")
    assert rc == 2 and "[차단]" in err and "시간 초과" in err and dt < 15, (rc, err, dt)
    rc, err, _ = run("Edit", file_path=str(hooks / "tool-dispatch.py"))
    assert rc == 0 and "[경고]" in err                                                      # 고치는 길은 열어 둠
    s = json.loads((HOOK.parents[1] / "settings.json").read_text(encoding="utf-8"))
    g = [h for m in s["hooks"]["PreToolUse"] for h in m["hooks"] if "pre-dispatch-guard.py" in h["command"]]
    assert len(g) == 1 and g[0].get("onFailure") == "block"
    spec = importlib.util.spec_from_file_location("pdg_824", HOOK.with_name("pre-dispatch-guard.py"))
    pdg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pdg)
    assert pdg.GUARD_DEADLINE_S < g[0]["timeout"]                                          # 호스트보다 먼저 스스로 판정
    spec = importlib.util.spec_from_file_location("m2t_824", HOOK.parents[1] / "scripts" / "merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._kit_json = lambda rel: json.loads((HOOK.parents[2] / rel).read_text(encoding="utf-8"))
    old = json.loads(json.dumps(s).replace(', "onFailure": "block"', ""))
    assert "onFailure" not in json.dumps(old)
    out = m.merge_settings(s, old, [])
    assert [h.get("onFailure") for x in out["hooks"]["PreToolUse"] for h in x["hooks"]
            if "pre-dispatch-guard.py" in h["command"]] == ["block"]                           # 대상에도 전파


def test_target_settings_move_to_guard_without_double_run():
    """전파: 대상의 옛 등록(tool-dispatch.py pre)은 새 등록으로 바뀌고 둘이 함께 돌지 않는다 · post·stop 등록은 그대로."""
    import importlib.util
    import json
    spec = importlib.util.spec_from_file_location("m2t_guard", HOOK.parents[1] / "scripts" / "merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m._kit_json = lambda rel: json.loads((HOOK.parents[2] / rel).read_text(encoding="utf-8"))
    kit = json.loads((HOOK.parents[1] / "settings.json").read_text(encoding="utf-8"))
    old = json.loads(json.dumps(kit).replace('pre-dispatch-guard.py\\" tool-dispatch.py pre', 'tool-dispatch.py\\" pre'))
    assert json.dumps(old) != json.dumps(kit)
    out = m.merge_settings(kit, old, [])
    g = lambda d, ev: [h["command"] for x in d["hooks"][ev] for h in x["hooks"]]
    assert g(out, "PreToolUse") == g(kit, "PreToolUse")
    assert sorted(g(out, "PostToolUse")) == sorted(g(kit, "PostToolUse")) and g(out, "Stop") == g(kit, "Stop")


def test_78e4_statusline_cache_keeps_other_session_values(tmp_path, monkeypatch):
    """78e49824 «다중 세션 read-modify-write 유실»: 내 명령이 도는 동안 다른 세션이 저장한 값이 남는다 · 손상 파일이면 내 값으로 새로 씀."""
    import importlib.util
    import json
    import subprocess
    spec = importlib.util.spec_from_file_location("sl_78e4", HOOK.parents[1] / "scripts" / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    f = tmp_path / ".claude" / "state" / "statusline-cmd-cache.json"
    f.parent.mkdir(parents=True)
    f.write_text(json.dumps({"old": {"ts": 1, "out": "o", "argv": []}}), encoding="utf-8")

    def slow(argv, **kw):                                                  # 실행 중에 다른 세션이 저장
        f.write_text(json.dumps({"other": {"ts": 2, "out": "x", "argv": []}}), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "mine", "")
    monkeypatch.setattr(subprocess, "run", slow)
    assert m._cached_cmd(str(tmp_path), "me", ["cmd"], 60)[:2] == (0, "mine")
    d = json.loads(f.read_text(encoding="utf-8"))
    assert set(d) == {"other", "me"}

    def corrupt(argv, **kw):
        f.write_text("{깨짐", encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0, "again", "")
    monkeypatch.setattr(subprocess, "run", corrupt)
    m._cached_cmd(str(tmp_path), "me2", ["cmd"], 60)
    assert "me2" in json.loads(f.read_text(encoding="utf-8")) and not list(f.parent.glob("*.tmp"))


def test_78e4_statusline_cache_single_flight_refresh(tmp_path, monkeypatch):
    """78e49824 «중복 refresh 경쟁»: 기한이 지난 값을 다른 세션이 갱신 중(잠금 보유)이면 명령을 다시 돌리지 않고 지난 값 ·
    잠금이 풀려 있으면 이 세션이 갱신 · 지난 값이 없으면 잠금과 무관하게 실행 (첫 렌더가 빈칸으로 남지 않게)."""
    import importlib.util
    import json
    import subprocess
    import sys as _sys
    _sys.path.insert(0, str(HOOK.parents[1] / "scripts" / "lib"))
    import proc_lock
    spec = importlib.util.spec_from_file_location("sl_78e4b", HOOK.parents[1] / "scripts" / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "statusline-cmd-cache.json").write_text(json.dumps({"k": {"ts": 1, "rc": 0, "out": "old", "argv": ["c"]}}), encoding="utf-8")
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "new", ""))
    held = proc_lock.try_lock(str(st / "statusline-cmd-k.lock"))          # 다른 세션이 갱신 중
    try:
        assert m._cached_cmd(str(tmp_path), "k", ["c"], 60)[:2] == (0, "old") and calls == []
        assert m._cached_cmd(str(tmp_path), "none", ["c"], 60)[:2] == (0, "new") and len(calls) == 1   # 지난 값 없음 = 실행
    finally:
        proc_lock.release(held)
    assert m._cached_cmd(str(tmp_path), "k", ["c"], 60)[:2] == (0, "new") and len(calls) == 2


def test_78e4_cold_cache_waits_for_owner_then_falls_back(tmp_path, monkeypatch):
    """12-12 ChatGPT 재판정: 첫 렌더(지난 값 없음)에 다른 세션이 갱신 중이면 실행하지 않고 그 결과를 기다려 받는다 ·
    주인이 값 없이 끝나면(잠금 해제) 직접 실행 — 첫 렌더 가용성 유지 (실측 .ai-collab/evidence/R375/78e4_cold_cache_measure.py)."""
    import importlib.util
    import json
    import subprocess
    import sys as _sys
    import threading
    import time as _time
    _sys.path.insert(0, str(HOOK.parents[1] / "scripts" / "lib"))
    import proc_lock
    spec = importlib.util.spec_from_file_location("sl_78e4c", HOOK.parents[1] / "scripts" / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    f = st / "statusline-cmd-cache.json"
    calls = []
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "mine", ""))

    held = proc_lock.try_lock(str(st / "statusline-cmd-k.lock"))          # 주인 세션이 첫 렌더 실행 중
    def owner_done():
        _time.sleep(0.3)
        f.write_text(json.dumps({"k": {"ts": _time.time(), "rc": 0, "out": "owner", "argv": ["c"]}}), encoding="utf-8")
        proc_lock.release(held)
    threading.Thread(target=owner_done).start()
    assert m._cached_cmd(str(tmp_path), "k", ["c"], 60)[:2] == (0, "owner") and calls == []

    held2 = proc_lock.try_lock(str(st / "statusline-cmd-k2.lock"))        # 주인이 값 없이 실패
    threading.Thread(target=lambda: (_time.sleep(0.3), proc_lock.release(held2))).start()
    assert m._cached_cmd(str(tmp_path), "k2", ["c"], 60)[:2] == (0, "mine") and len(calls) == 1


def test_required_stop_gate_without_verdict_blocks_once_then_passes_with_warning(tmp_path):
    """12-15 R375 1521 «필수 Hook 예외»: 원장 Stop 게이트가 죽거나(rc 1) 시간을 넘기면 종전엔 통과였다 →
    1회 차단(사유) · 같은 Stop 연쇄(stop_hook_active)에서 또 실패하면 무한 차단 대신 통과 + 경고 · 보조 Stop 훅 실패는 종전대로 통과."""
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    (tmp_path / "boom.py").write_text("import sys\nsys.stderr.write('ledger broken\\n')\nsys.exit(1)\n", encoding="utf-8")
    (tmp_path / "slow.py").write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
    (tmp_path / "ok.py").write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    code = ("import sys,importlib.util as u;sys.path.insert(0,sys.argv[2]);s=u.spec_from_file_location('td',sys.argv[1]);"
            "m=u.module_from_spec(s);s.loader.exec_module(m);m.ROOT=sys.argv[3];m.STOP_ASYNC[:]=[];"
            "m._stop_detach_async=lambda raw,pr=None: None;"
            "m.STOP_SYNC[:]=[(sys.argv[4],'python',sys.argv[5],(),float(sys.argv[6]),None)];sys.exit(m.main(['stop']))")

    def run(name, script, active=False, tmo=10):
        return subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(HOOK), str(HOOK.parent), str(tmp_path), name, script, str(tmo)],
                              input=json.dumps({"session_id": "s", "stop_hook_active": active}),
                              capture_output=True, text=True, encoding="utf-8", timeout=90)
    r = run("stop-request-ledger-gate", "boom.py")
    assert r.returncode == 2 and "판정을 내지 못함" in r.stderr and "ledger broken" in r.stderr, r.stderr
    r = run("stop-request-ledger-gate", "slow.py", tmo=1)
    assert r.returncode == 2 and "판정을 내지 못함" in r.stderr, r.stderr
    r = run("stop-request-ledger-gate", "boom.py", active=True)                 # 연쇄 재실패 = 무한 차단 X
    assert r.returncode == 0 and "다시 판정을 못 냄" in r.stdout, (r.stdout, r.stderr)
    assert run("stop-request-ledger-gate", "ok.py").returncode == 0               # 정상 통과는 그대로
    assert run("stop-six-guards", "boom.py").returncode == 0                      # 보조 Stop 훅 실패 = 종전대로


# ── L4 B안 (결정 30798f94 1항): 이벤트 생산 시 실제 환경·코드 출처 ──────────────────────────
def _kit(m, tmp_path, monkeypatch, body="x = 1\n"):
    root = tmp_path / "k"
    for d in (".claude/hooks/tool", ".claude/hooks/prompt", ".claude/scripts/lib", ".claude/state", ".claude/logs"):
        (root / d).mkdir(parents=True, exist_ok=True)
    for rel in (".claude/hooks/tool/a.py", ".claude/hooks/prompt/_common.py", ".claude/scripts/lib/b.py", ".claude/hooks/tool-dispatch.py"):
        (root / rel).write_bytes(body.encode())
        os.utime(root / rel, (1_700_000_000, 1_700_000_000))
    monkeypatch.setattr(m, "ROOT", str(root))
    monkeypatch.setattr(m, "HOOKS_DIR", str(root / ".claude/hooks"))
    monkeypatch.setattr(m, "TOOL_DIR", str(root / ".claude/hooks/tool"))
    monkeypatch.setattr(m, "__file__", str(root / ".claude/hooks/tool-dispatch.py"))
    return root


def test_l4_event_carries_env_and_code_of_what_ran(tmp_path, monkeypatch):
    m = _load()
    root = _kit(m, tmp_path, monkeypatch)
    m._write_resource_log("pre", "Bash", 1.0, [])
    row = json.loads((root / ".claude/logs/hook-resource.jsonl").read_text(encoding="utf-8"))
    import re
    assert re.fullmatch(r"e:[0-9a-f]{12}", row["env"]) and re.fullmatch(r"c:[0-9a-f]{12}", row["code"])
    import getpass
    import platform
    assert platform.node().lower() not in json.dumps(row).lower() and getpass.getuser().lower() not in json.dumps(row).lower()


def test_l4_code_id_follows_content_not_time_or_line_ending(tmp_path, monkeypatch):
    m = _load()
    root = _kit(m, tmp_path, monkeypatch, "x = 1\n")
    _, first = m._provenance()
    _kit(m, tmp_path, monkeypatch, "x = 1\r\n")                       # 줄 끝만 다른 설치본 = 같은 코드
    assert m._provenance()[1] == first
    lib = root / ".claude/scripts/lib/b.py"
    lib.write_text("x = 2\n")
    os.utime(lib, (1_700_000_100, 1_700_000_100))
    assert m._provenance()[1] not in (None, first)


def test_l4_unknown_when_code_changed_after_start_or_unreadable(tmp_path, monkeypatch):
    m = _load()
    root = _kit(m, tmp_path, monkeypatch)
    f = root / ".claude/hooks/tool/a.py"
    os.utime(f, (m._T_START + 60, m._T_START + 60))                    # 실행 시작 뒤 바뀐 코드 = 무엇을 돌렸는지 모름
    assert m._provenance()[1] is None
    monkeypatch.setattr(m, "TOOL_DIR", str(root / "없음"))
    env, code = m._provenance()
    assert env and code is None                                       # 못 읽어도 예외 없이 미측정


def test_l4_unchanged_code_is_not_read_again(tmp_path, monkeypatch):
    m = _load()
    _kit(m, tmp_path, monkeypatch)
    first = m._provenance()
    import builtins
    real, opened = builtins.open, []
    monkeypatch.setattr(builtins, "open", lambda p, *a, **k: opened.append(str(p)) or real(p, *a, **k))
    assert m._provenance() == first and not [p for p in opened if p.endswith(".py")]
