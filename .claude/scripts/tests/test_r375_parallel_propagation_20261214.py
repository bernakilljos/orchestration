"""R375 12-14 사용자 지시 «Git·검토·배포·전파까지 파이프라인 병렬화 · 연쇄 전역 차단 제거» — merge-to-target 전파 시험.

격리: kit·대상 모두 tmp_path (운영 대상·실제 merge-targets.txt 사용 X). 가짜 kit = git 저장소 + merge-to-target.py·lib/proc_lock.py 사본
→ 모듈 KIT 가 자연히 가짜 kit (자식 프로세스도 같은 사본 실행). 자원 판정은 부모(같은 프로세스)에서 monkeypatch.
"""
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1]
GIT_ENV = ["-c", "user.email=t@t", "-c", "user.name=t", "-c", "commit.gpgsign=false"]


def _git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *GIT_ENV, *a], check=True, capture_output=True, text=True).stdout.strip()


def _commit(kit, files: dict, msg: str) -> str:
    for rel, text in files.items():
        p = kit / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    _git(kit, "add", "-A")
    _git(kit, "commit", "-qm", msg)
    return _git(kit, "rev-parse", "HEAD")


def _tree(root: Path) -> dict:
    """대상 파일 바이트 지도 — 감사 기록(백업 폴더·복구 원장 kit-merge-recovery.jsonl·잠금 파일)은 되돌림 대상이 아니라 제외."""
    out = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root).as_posix()
        if (f.is_file() and "/backups/" not in "/" + rel and not rel.endswith(".lock")
                and not rel.endswith("kit-merge-recovery.jsonl")):
            out[rel] = hashlib.sha256(f.read_bytes()).hexdigest()
    return out


STACKS = {"node": ("package.json", '{"name": "n"}\n'), "maven": ("pom.xml", "<project/>\n"),
          "python": ("pyproject.toml", "[project]\nname='p'\n"), "dotnet": ("app.csproj", "<Project/>\n")}


@pytest.fixture
def kit(tmp_path, monkeypatch):
    k = tmp_path / "kit"
    (k / ".claude" / "scripts" / "lib").mkdir(parents=True)
    shutil.copy2(SRC / "merge-to-target.py", k / ".claude" / "scripts" / "merge-to-target.py")
    shutil.copy2(SRC / "lib" / "proc_lock.py", k / ".claude" / "scripts" / "lib" / "proc_lock.py")
    _git(k, "init", "-q", "-b", "main")   # 12-24 P2: 전파는 main 에 포함된 커밋만 — kit 정본 브랜치 이름(main)으로 (git 기본값 master 면 «main 참조 없음» 으로 보류)
    a = _commit(k, {".claude/rules/r1.md": "규칙 v1\n", ".claude/hooks/h.sh": "echo v1\n", "plugins/p/x.md": "플러그인 v1\n"}, "A")
    for n in ("KIT_MERGE_WORKTREE", "KIT_MERGE_PIN_SHA", "KIT_MERGE_SKIP_SAME", "KIT_MERGE_LOCK_WAIT_S", "KIT_MERGE_EMIT_RESULT"):
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv("KIT_MERGE_POLL_S", "0.05")
    monkeypatch.setenv("KIT_MERGE_RETRY_BACKOFF_S", "0.1")
    spec = importlib.util.spec_from_file_location("m2t_par_" + str(abs(hash(str(k)))), k / ".claude" / "scripts" / "merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    assert m.KIT == k
    return m, k, a


def _targets(tmp_path, names):
    out = []
    for n in names:
        t = tmp_path / f"tgt_{n}"
        (t / ".claude" / "state").mkdir(parents=True)
        f, body = STACKS[n]
        (t / f).write_text(body, encoding="utf-8")
        out.append(t)
    return out


def _register(k, targets):
    st = k / ".claude" / "state"
    st.mkdir(parents=True, exist_ok=True)
    (st / "merge-targets.txt").write_text("".join(f"{t}\n" for t in targets), encoding="utf-8")


def _run(m, monkeypatch, *argv):
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", *argv])
    return m.main()


def _kid(k, *argv, env=None):
    e = dict(os.environ, **(env or {}))
    return subprocess.Popen([sys.executable, "-X", "utf8", str(k / ".claude" / "scripts" / "merge-to-target.py"), *argv],
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=e)


def _result(out: bytes) -> dict:
    lines = [ln for ln in out.decode("utf-8", "replace").splitlines() if ln.startswith("KIT_MERGE_RESULT ")]
    return json.loads(lines[-1][len("KIT_MERGE_RESULT "):]) if lines else {}


def test_parallel_independent_targets(kit, tmp_path, monkeypatch, capsys):
    """독립 대상 3개(스택 다름) = 동시 실행 · 모두 같은 커밋 판 · 대상별 결과 요약 · 소요 기록."""
    m, k, a = kit
    ts = _targets(tmp_path, ["node", "maven", "python"])
    _register(k, ts)
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (3, "normal", "시험"))
    rc = _run(m, monkeypatch, "--all", "--apply")
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "최대 동시 3" in out
    for t in ts:
        assert (t / ".claude/rules/r1.md").read_text(encoding="utf-8") == "규칙 v1\n"
        assert (t / "plugins/p/x.md").read_text(encoding="utf-8") == "플러그인 v1\n"
        assert f"ok           rc=0" in out and str(t) in out
        st = json.loads(m._state_path(t).read_text(encoding="utf-8"))
        assert st["applied_head"] == a and st["applied_complete"] is True and st["state"] == "done"
    runs = [json.loads(x) for x in (k / ".claude/logs/merge-to-target-runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {r["target"] for r in runs} == {str(t) for t in ts} and all(r["peak_parallel"] == 3 for r in runs)


def test_missing_target_folder_is_recorded(kit, tmp_path, monkeypatch, capsys):
    """12-29: 등록돼 있는데 폴더가 없는 대상은 실행 기록에 안 남아, 웹·상태줄이 옛 «성공» 을 마지막 결과로 보였다."""
    m, k, _a = kit
    ts = [*_targets(tmp_path, ["node"]), tmp_path / "gone"]
    _register(k, ts)
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (1, "normal", "시험"))
    _run(m, monkeypatch, "--all", "--apply")
    runs = [json.loads(x) for x in (k / ".claude/logs/merge-to-target-runs.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {Path(r["target"]).name: (r["status"], r["reason"]) for r in runs}["gone"] == ("skipped", "경로 없음")


def test_same_target_concurrent_runs_serialized(kit, tmp_path):
    """같은 대상 동시 실행 2개 = 잠금 대기로 직렬 · 하나만 적용 · 다른 하나는 같은 커밋 적용됨을 보고 건너뜀."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["node"])
    env = {"KIT_MERGE_LOCK_WAIT_S": "120", "KIT_MERGE_SKIP_SAME": "1", "KIT_MERGE_EMIT_RESULT": "1", "KIT_MERGE_PIN_SHA": a}
    p1, p2 = _kid(k, str(t), "--apply", env=env), _kid(k, str(t), "--apply", env=env)
    o1, o2 = p1.communicate(timeout=300)[0], p2.communicate(timeout=300)[0]
    r = sorted([_result(o1), _result(o2)], key=lambda x: x.get("status", ""))
    assert [x.get("status") for x in r] == ["ok", "skipped"], (o1.decode("utf-8", "replace"), o2.decode("utf-8", "replace"))
    assert "이미 적용" in r[1]["reason"] and p1.returncode == 0 and p2.returncode == 0
    assert (t / ".claude/rules/r1.md").read_text(encoding="utf-8") == "규칙 v1\n"


def test_old_commit_after_new_is_refused(kit, tmp_path, monkeypatch, capsys):
    """새 커밋 적용 뒤 옛 커밋 실행(늦게 끝난 옛 실행) = 거부 · 대상은 새 판 그대로 (역배포 없음)."""
    m, k, a = kit
    b = _commit(k, {".claude/rules/r1.md": "규칙 v2\n"}, "B")
    (t,) = _targets(tmp_path, ["maven"])
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", b)
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    assert (t / ".claude/rules/r1.md").read_text(encoding="utf-8") == "규칙 v2\n"
    before = _tree(t)
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", a)
    capsys.readouterr()
    assert _run(m, monkeypatch, str(t), "--apply") == 1
    assert "역배포 거부" in capsys.readouterr().out
    assert _tree(t) == before
    assert json.loads(m._state_path(t).read_text(encoding="utf-8"))["applied_head"] == b


def test_one_target_failure_others_succeed(kit, tmp_path, monkeypatch, capsys):
    """한 대상이 중간에 실패(폴더 자리에 파일) → 그 대상만 실행 전 바이트로 되돌림 · 나머지는 적용 · 전체 rc 에 실패 반영."""
    m, k, a = kit
    ts = _targets(tmp_path, ["node", "python", "dotnet"])
    bad = ts[1]
    (bad / "plugins").write_text("폴더가 아니라 파일\n", encoding="utf-8")     # plugins/ 쓰기에서 예외 (rules·hooks 는 먼저 씀)
    before = _tree(bad)
    _register(k, ts)
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (3, "normal", "시험"))
    rc = _run(m, monkeypatch, "--all", "--apply")
    out = capsys.readouterr().out
    assert rc & 2, out
    assert _tree(bad) == before, out                                          # 쓴 rules·hooks 도 되돌려 실행 전과 같음
    st = json.loads(m._state_path(bad).read_text(encoding="utf-8"))
    assert st["last"]["status"] == "rolled_back" and "applied_head" not in st
    assert "되돌림" in st["last"]["reason"] and "일치" in st["last"]["reason"]
    for t in (ts[0], ts[2]):
        assert (t / "plugins/p/x.md").read_text(encoding="utf-8") == "플러그인 v1\n"
        assert json.loads(m._state_path(t).read_text(encoding="utf-8"))["last"]["status"] == "ok"


def test_injected_network_failure_mid_target_exact_rollback(kit, tmp_path, monkeypatch, capsys):
    """대상 중간 쓰기에서 네트워크 오류 주입 → 이 실행이 쓴 파일 전부 실행 전 바이트로 복원 · 재시도 가능 표시 · 적용 기록 없음."""
    m, k, a = kit
    b = _commit(k, {".claude/rules/r1.md": "규칙 v2\n", ".claude/hooks/h.sh": "echo v2\n", "plugins/p/x.md": "플러그인 v2\n"}, "B")
    (t,) = _targets(tmp_path, ["python"])
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", a)
    assert _run(m, monkeypatch, str(t), "--apply") == 0                       # 옛 판 A 설치 (kit 소유 판 = 다음 전파에서 교체 대상)
    (t / "own.txt").write_text("대상 고유\n", encoding="utf-8")
    before = _tree(t)
    real = m._write_atomic
    calls = {"n": 0}

    def flaky(*aa, **kw):
        calls["n"] += 1
        if calls["n"] == 3:
            raise ConnectionResetError(10054, "주입: 연결 끊김")
        return real(*aa, **kw)
    monkeypatch.setattr(m, "_write_atomic", flaky)
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", b)
    assert _run(m, monkeypatch, str(t), "--apply") == 2
    assert calls["n"] == 3
    assert _tree(t) == before                                                 # 교체된 2개 = 옛 바이트 · 새로 만든 것 없음
    st = json.loads(m._state_path(t).read_text(encoding="utf-8"))
    assert st["last"]["status"] == "rolled_back" and st["last"]["retryable"] is True
    assert st["applied_head"] == a                                            # 실패 실행은 적용 커밋을 바꾸지 않음
    monkeypatch.setattr(m, "_write_atomic", real)
    capsys.readouterr()
    assert _run(m, monkeypatch, str(t), "--apply") == 0                       # 재시도 = 정상 적용 (복구 필요 경고 없음)
    assert "복구 필요" not in capsys.readouterr().out
    assert (t / ".claude/rules/r1.md").read_text(encoding="utf-8") == "규칙 v2\n"


def test_restart_after_kill_resumes_idempotently(kit, tmp_path, monkeypatch, capsys):
    """중간에 죽은 실행(상태 running · 일부 파일만 새 판) → 재실행이 감지·같은 커밋으로 마저 적용 · 그다음 자동 실행은 건너뜀."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["dotnet"])
    (t / ".claude/rules").mkdir(parents=True)
    (t / ".claude/rules/r1.md").write_text("규칙 v1\n", encoding="utf-8")         # 죽기 전 1개만 쓰였음
    sp = m._state_path(t)
    sp.parent.mkdir(parents=True, exist_ok=True)
    sp.write_text(json.dumps({"state": "running", "head": a, "pid": 999999}), encoding="utf-8")
    monkeypatch.setenv("KIT_MERGE_PIN_SHA", a)
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    assert "중단됨" in capsys.readouterr().out
    assert (t / "plugins/p/x.md").read_text(encoding="utf-8") == "플러그인 v1\n"
    st = json.loads(sp.read_text(encoding="utf-8"))
    assert st["state"] == "done" and st["applied_head"] == a and st["applied_complete"] is True
    before = _tree(t)
    monkeypatch.setenv("KIT_MERGE_SKIP_SAME", "1")
    assert _run(m, monkeypatch, str(t), "--apply") == 0
    assert "이미 적용" in capsys.readouterr().out and _tree(t) == before


def test_resource_shortage_shrinks_then_recovers(kit, tmp_path, monkeypatch, capsys):
    """자원 부족(0) = 새 대상 시작 안 함 → 회복(1→2)하면 이어서 · 동시 수는 판정값을 넘지 않음."""
    m, k, a = kit
    ts = _targets(tmp_path, ["node", "maven", "python"])
    _register(k, ts)
    seq = iter([0, 0, 0, 1, 1, 1, 1])
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (next(seq, 2), "시험", "시험"))
    rc = _run(m, monkeypatch, "--all", "--apply")
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "[자원] 동시 실행 0" in out and "[자원] 동시 실행 1" in out and "[자원] 동시 실행 2" in out
    peak = int(out.split("최대 동시 ")[1].split(")")[0])
    assert 1 <= peak <= 2
    assert all((t / ".claude/rules/r1.md").exists() for t in ts)


def test_resource_never_recovers_bounded_and_untouched(kit, tmp_path, monkeypatch, capsys):
    """자원이 끝내 0 이면 상한 대기 뒤 전부 «자원 부족 · 재시도 가능» 으로 끝냄 (무한 대기 X · 대상 변경 0)."""
    m, k, a = kit
    ts = _targets(tmp_path, ["node", "maven"])
    _register(k, ts)
    befores = [_tree(t) for t in ts]
    monkeypatch.setenv("KIT_MERGE_ADMISSION_WAIT_S", "0.3")
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (0, "blocked", "시험 blocked"))
    assert _run(m, monkeypatch, "--all", "--apply") == 2
    out = capsys.readouterr().out
    assert out.count("자원 부족") >= 2 and "재시도 가능" in out
    assert [_tree(t) for t in ts] == befores


def test_transient_failure_retried_bounded_others_unaffected(kit, tmp_path, monkeypatch, capsys):
    """일시 오류 대상만 상한 안에서 재시도 · 계속 실패하면 재시도 한도 뒤 종료 (무한 반복 X) · 다른 대상 결과는 그대로."""
    m, k, a = kit
    ts = _targets(tmp_path, ["node", "maven", "python"])
    _register(k, ts)
    monkeypatch.setenv("KIT_MERGE_RETRY_MAX", "2")
    monkeypatch.setattr(m, "_admission_slots", lambda prior=None: (3, "normal", "시험"))
    calls = {}

    def fake(t, args, env, timeout):
        calls[t] = calls.get(t, 0) + 1
        if t == str(ts[0]) and calls[t] == 1:
            return {"target": t, "status": "failed", "rc": 2, "retryable": True, "reason": "주입: 네트워크", "out": "", "sec": 0}
        if t == str(ts[1]):
            return {"target": t, "status": "failed", "rc": 2, "retryable": True, "reason": "주입: 계속 끊김", "out": "", "sec": 0}
        return {"target": t, "status": "ok", "rc": 0, "retryable": False, "reason": "", "out": "", "sec": 0}
    monkeypatch.setattr(m, "_run_target_child", fake)
    rc = _run(m, monkeypatch, "--all", "--apply")
    out = capsys.readouterr().out
    assert calls == {str(ts[0]): 2, str(ts[1]): 3, str(ts[2]): 1}, calls
    assert rc == 2 and "재시도 가능" in out


def test_dry_run_summary_is_wired_and_windows_safe(kit, tmp_path, monkeypatch, capsys):
    """df85 dryrun_diff_summary 가 실제 미리보기에 연결 · Windows(statvfs 없음)에서도 죽지 않음 · 대상 변경 0."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["node"])
    before = _tree(t)
    assert _run(m, monkeypatch, str(t)) == 0
    out = capsys.readouterr().out
    assert "[DRY-RUN] 변경 요약: +" in out and "복구 계획" in out
    assert _tree(t) == before


def test_multi_stack_and_worktree_git_file_are_discovered(kit, tmp_path):
    """12-17 df85 «다중 스택·worktree .git 파일»: 종전 elif 는 첫 스택만 · .git 파일(worktree)은 VCS 없음으로 봤다 · 대표 스택은 그대로."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["node"])
    for n in ("python", "dotnet"):
        (t / STACKS[n][0]).write_text(STACKS[n][1], encoding="utf-8")
    (t / ".git").write_text("gitdir: /somewhere/worktrees/x\n", encoding="utf-8")
    d = m.discover_target_manifest(t)
    assert [s["stack"] for s in d["stacks"]] == ["node", "dotnet", "python"]
    assert d["stack"] == "node" and d["test_commands"] == ["npm test", "npm run test"] and d["vcs"] == "git"
    e = m.discover_target_manifest(tmp_path / "없는폴더")
    assert e["stack"] is None and e["stacks"] == [] and e["vcs"] is None and e["test_commands"] == []


def test_monorepo_submodules_are_discovered_without_writing(kit, tmp_path, monkeypatch, capsys):
    """12-17 df85 잔여 «하위 폴더 모노레포»: 종전엔 루트만 봐서 하위 프로젝트가 미리보기에 없었다 · 표시만(명령 실행·대상 변경 0)."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["node"])
    (t / STACKS["node"][0]).write_text('{"name": "r", "workspaces": ["packages/*"]}', encoding="utf-8")
    for d, n in (("packages/web", "node"), ("services/api", "python"), ("node_modules/x", "node"), ("a/b/c/d", "node")):
        (t / d).mkdir(parents=True)
        (t / d / STACKS[n][0]).write_text(STACKS[n][1], encoding="utf-8")
    d = m.discover_target_manifest(t)
    assert [(x["path"], x["stack"], x["declared"]) for x in d["modules"]] == [("packages/web", "node", True), ("services/api", "python", False)]
    # 12-17 3차: 선언 없는 깊은 폴더(a/b/c/d)는 모듈 목록엔 여전히 없지만 «없음» 이 아니라 사유로 남는다 (그 밖의 사유는 0)
    assert d["module_issues"] == ["루트 선언 없는 깊이 3단계 초과 폴더 1곳의 표식 파일은 모듈로 판정하지 않음(예: a/b/c/d)"]
    assert [s["stack"] for s in d["stacks"]] == ["node"]
    before = _tree(t)
    assert _run(m, monkeypatch, str(t)) == 0 and _tree(t) == before
    out = capsys.readouterr().out
    assert "[하위 모듈 감지] services/api · python · 루트 선언 없음 · 테스트 명령(표시만 · 실행 안 함)" in out
    assert "[하위 모듈 감지] 일부 미확인: 루트 선언 없는 깊이 3단계 초과 폴더 1곳" in out and "a/b/c/d" in out


def test_monorepo_incomplete_walk_is_reported_not_hidden(kit, tmp_path, monkeypatch):
    """상한에 걸리거나 루트 manifest 가 깨졌으면 «하위 모듈 없음» 으로 단정하지 않고 사유를 남긴다."""
    import tech_discovery as td
    m, k, a = kit
    (t,) = _targets(tmp_path, ["node"])
    (t / STACKS["node"][0]).write_text("{깨진", encoding="utf-8")
    monkeypatch.setattr(td, "WALK_LIMIT", 0)
    why = " ".join(m.discover_target_manifest(t)["module_issues"])
    assert "형식 오류" in why and "상한 도달" in why


# ── 12-17 3차 (검토 INDEPENDENT-20261217-6F8A3447 1번): 루트가 선언한 경로는 깊이 고정 없이 · 못 본 범위는 사유로 ──

DEEP = "apps/domain/team/service"


def _mono(tmp_path, workspaces, dirs=(DEEP,)):
    (t,) = _targets(tmp_path, ["node"])
    (t / "package.json").write_text(json.dumps({"name": "r", "workspaces": workspaces}), encoding="utf-8")
    for d in dirs:
        (t / d).mkdir(parents=True, exist_ok=True)
        (t / d / "package.json").write_text('{"name": "x"}\n', encoding="utf-8")
    return t


def _mods(d):
    return [(x["path"], x["stack"], x["declared"]) for x in d["modules"]]


@pytest.mark.parametrize("ws", [[DEEP], ["./" + DEEP + "/"], ["apps/**"], ["apps/**/service"], ["apps/*/*/*"], ["apps/*/team/serv?ce"]])
def test_declared_deep_workspace_is_found_at_any_depth(kit, tmp_path, monkeypatch, capsys, ws):
    """루트 workspaces 가 선언한 깊이 4 경로(리터럴·** ·* glob) — 종전엔 깊이 1~3 만 봐서 사유 없이 빠졌다. 표시만 · 대상 변경 0."""
    m, k, a = kit
    t = _mono(tmp_path, ws)
    d = m.discover_target_manifest(t)
    assert _mods(d) == [(DEEP, "node", True)] and d["module_issues"] == []
    before = _tree(t)
    assert _run(m, monkeypatch, str(t)) == 0 and _tree(t) == before
    assert f"[하위 모듈 감지] {DEEP} · node · 루트 선언 있음 · 테스트 명령(표시만 · 실행 안 함)" in capsys.readouterr().out


def test_declared_deeper_than_four_and_duplicates_are_single_entries(kit, tmp_path):
    """깊이를 한 단계 더 늘려도 코드 수정 없이 찾는다(깊이 6) · 같은 폴더를 여러 선언이 가리켜도 1건."""
    m, k, a = kit
    six = "a1/b2/c3/d4/e5/f6"
    t = _mono(tmp_path, [six, "a1/**/f6", "packages/web", "packages/*", "./packages/web/"], dirs=(six, "packages/web"))
    d = m.discover_target_manifest(t)
    assert _mods(d) == [(six, "node", True), ("packages/web", "node", True)] and d["module_issues"] == []


def test_declared_deep_survives_file_cap_and_glob_budget_overrun_is_reported(kit, tmp_path, monkeypatch):
    """예산: 선언 없는 탐색이 파일 상한에 걸려도 선언된 깊은 경로는 찾고 상한 사유는 남는다 · ** 가 폴더 예산을 넘으면 그 사실을 남긴다."""
    import tech_discovery as td
    m, k, a = kit
    t = _mono(tmp_path, [DEEP])
    (t / "aaa").mkdir()
    for i in range(30):
        (t / "aaa" / f"f{i:02}.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(td, "WALK_LIMIT", 10)
    d = m.discover_target_manifest(t)
    assert _mods(d) == [(DEEP, "node", True)]
    assert any("상한 도달" in w for w in d["module_issues"]) and not any("예산" in w for w in d["module_issues"])
    t2 = _mono(tmp_path / "second", ["libs/**"], dirs=[f"libs/m{i:02}/sub" for i in range(12)])
    monkeypatch.setattr(td, "WALK_LIMIT", 5)
    d2 = m.discover_target_manifest(t2)
    why = " ".join(d2["module_issues"])
    assert "선언 경로 탐색 예산(폴더 5곳) 초과" in why and len(d2["modules"]) < 12


def test_declared_path_outside_target_is_never_read(kit, tmp_path, monkeypatch):
    """루트 밖 선언(../x · 드라이브 절대 경로)은 읽지 않고 사유만 · 앞 «/» 가 떨어진 절대 경로는 루트 안 경로로만 해석(없으면 사유)."""
    m, k, a = kit
    out_dir = tmp_path / "x"
    out_dir.mkdir()
    (out_dir / "package.json").write_text('{"name": "outside"}', encoding="utf-8")
    # 12-18 CI(Linux) 실패: 드라이브 문자가 없는 절대 경로는 앞 «/» 가 떨어져 루트 안 경로로 해석된다(위 계약) → 두 모양을 모두 넣고 기대 수를 모양대로 센다
    absolute = out_dir.as_posix()
    no_drive = re.sub(r"^[A-Za-z]:", "", absolute)
    declared = list(dict.fromkeys(["../x", absolute, no_drive, "/abs/x", "pkgs/../../x"]))
    t = _mono(tmp_path, declared, dirs=())
    seen = []
    real_listdir = os.listdir
    monkeypatch.setattr(os, "listdir", lambda p=".": (seen.append(str(p)), real_listdir(p))[1])
    d = m.discover_target_manifest(t)
    assert d["modules"] == [] and not [p for p in seen if Path(p).resolve() == out_dir.resolve()]
    why = d["module_issues"]
    assert sum("대상 루트 밖" in w for w in why) == (3 if absolute != no_drive else 2), why
    assert sum("찾을 수 없음" in w for w in why) == 2 and len(why) == len(declared), why      # 선언마다 사유 1개 · 말없이 빠진 것 없음
    assert any("abs/x" in w and "찾을 수 없음" in w for w in why), why


def test_declared_link_or_junction_is_not_followed(kit, tmp_path, monkeypatch, record_property):
    """선언 경로가 symlink·junction 이면 따라가지 않고 사유를 남긴다 (리터럴·glob 둘 다).
    링크를 만들 수 없는 환경이면 건너뛰지 않고, 못 만든 사유를 기록한 뒤 경로 해석을 흉내 내 같은 판정을 확인한다."""
    m, k, a = kit
    outside = tmp_path / "outside_pkg"
    outside.mkdir()
    (outside / "package.json").write_text('{"name": "o"}', encoding="utf-8")
    t = _mono(tmp_path, ["linked", "pkgs/*"], dirs=("pkgs/real",))
    made, why_not = [], []
    for dst in (t / "linked", t / "pkgs" / "jn"):
        try:
            os.symlink(outside, dst, target_is_directory=True)
            made.append("symlink")
        except (OSError, NotImplementedError) as e1:
            try:
                import _winapi
                _winapi.CreateJunction(str(outside), str(dst))
                made.append("junction")
            except Exception as e2:  # noqa: BLE001
                why_not.append(f"{dst.name}: symlink {type(e1).__name__} · junction {type(e2).__name__}")
                dst.mkdir()
                (dst / "package.json").write_text('{"name": "sim"}', encoding="utf-8")
    record_property("link_fixture", ", ".join(made) or "만들 수 없음: " + " / ".join(why_not))
    print("link fixture:", made, why_not)
    if why_not:                                           # 실제 링크 없음 → 해석 결과만 흉내 (사유는 위에 기록)
        real = os.path.realpath
        monkeypatch.setattr(os.path, "realpath",
                            lambda p, *x, **y: str(outside) if os.path.basename(str(p)) in ("linked", "jn") else real(p, *x, **y))
    d = m.discover_target_manifest(t)
    assert _mods(d) == [("pkgs/real", "node", True)]
    why = [w for w in d["module_issues"] if "링크" in w]
    assert len(why) == 2 and any("linked" in w for w in why) and any("pkgs/jn" in w for w in why), d["module_issues"]
    # 선언이 없어도 같다: 순회가 junction 을 따라가 찾은 표식 파일을 모듈로 올리지 않고 사유로 남긴다
    (t / "package.json").write_text('{"name": "r"}', encoding="utf-8")
    d = m.discover_target_manifest(t)
    assert _mods(d) == [("pkgs/real", "node", False)]
    if not why_not:                                       # 순회가 링크를 따라가지 않는 환경(실제 symlink)이면 볼 것이 없어 사유도 없다
        seen_by_walk = made[0] == "junction"
        assert bool([w for w in d["module_issues"] if "링크" in w and "linked" in w]) == seen_by_walk, d["module_issues"]


def test_walk_never_lists_folder_behind_junction(kit, tmp_path, monkeypatch):
    """판정 046be70a: 결과를 버리는 것으로는 부족하다 — 연결 폴더 뒤의 대상 밖 폴더를 나열(scandir)한 횟수가 0 이어야 한다."""
    m, k, a = kit
    outside = tmp_path / "outside_pkg"
    (outside / "deep").mkdir(parents=True)
    (outside / "deep" / "package.json").write_text('{"name": "o"}', encoding="utf-8")
    t = _mono(tmp_path, ["pkgs/*"], dirs=("pkgs/real",))
    try:
        import _winapi
        _winapi.CreateJunction(str(outside), str(t / "apps_link"))
        _winapi.CreateJunction(str(outside), str(t / "pkgs" / "jn"))
    except (ImportError, OSError) as e:
        pytest.skip(f"junction 을 만들 수 없음: {type(e).__name__}")
    real, seen = os.scandir, []

    def spy(p="."):
        seen.append(os.path.normcase(os.path.realpath(os.fspath(p))))
        return real(p)
    monkeypatch.setattr(os, "scandir", spy)
    d = m.discover_target_manifest(t)
    out = os.path.normcase(os.path.realpath(outside))
    assert seen and not [x for x in seen if x == out or x.startswith(out + os.sep)]
    assert _mods(d) == [("pkgs/real", "node", True)]
    assert [w for w in d["module_issues"] if "링크" in w and "apps_link" in w], d["module_issues"]      # 안 본 곳은 사유로 남김


def test_declared_dir_read_failure_is_reported(kit, tmp_path, monkeypatch):
    """선언 패턴의 폴더를 나열하지 못하면(권한 등) «선언 모듈 없음» 이 아니라 읽기 실패 사유."""
    m, k, a = kit
    t = _mono(tmp_path, ["libs/*/*/*/*"], dirs=("libs/a/b/c/d",))
    real = os.scandir

    def deny(p="."):
        if os.path.basename(str(p)) == "b":
            raise PermissionError(13, "denied", str(p))
        return real(p)
    monkeypatch.setattr(os, "scandir", deny)
    d = m.discover_target_manifest(t)
    assert d["modules"] == []
    assert any("libs/a/b" in w and "폴더 읽기 실패(PermissionError)" in w for w in d["module_issues"]), d["module_issues"]


def test_discovery_module_import_failure_is_reported(kit, tmp_path, monkeypatch):
    """탐색 모듈을 불러오지 못해도 미리보기는 살아 있고 «하위 모듈 없음» 으로 단정하지 않는다."""
    m, k, a = kit
    t = _mono(tmp_path, [DEEP])
    monkeypatch.setitem(sys.modules, "tech_discovery", None)
    d = m.discover_target_manifest(t)
    assert d["modules"] == [] and d["stack"] == "node"
    assert d["module_issues"] == ["하위 폴더 탐색 모듈을 불러올 수 없음(ModuleNotFoundError)"]


def test_unsupported_missing_excluded_and_markerless_declarations_are_reported(kit, tmp_path):
    """미지원 패턴(중괄호·부정·조각 안 **)·없는 경로·제외 폴더 안 선언·표식 파일 없는 선언 폴더 = 각각 사유 (조용히 빠지지 않음)."""
    m, k, a = kit
    t = _mono(tmp_path, ["packages/{a,b}", "!packages/a", "pk**g/x", "nope/deep/er/dir/x", "node_modules/x", ".hidden/y", "docs/guide/v1/ko"],
              dirs=("packages/a", "node_modules/x", ".hidden/y"))
    (t / "docs/guide/v1/ko").mkdir(parents=True)
    (t / "docs/guide/v1/ko" / "Cargo.toml").write_text("[package]\n", encoding="utf-8")
    d = m.discover_target_manifest(t)
    assert _mods(d) == [("packages/a", "node", False)]
    why = d["module_issues"]
    assert sum("미지원 형식" in w for w in why) == 3, why
    assert any("nope/deep/er/dir/x" in w and "찾을 수 없음" in w for w in why), why
    assert sum("제외 폴더" in w for w in why) == 2, why
    assert any("docs/guide/v1/ko" in w and "표식 파일 없음" in w for w in why), why


@pytest.mark.parametrize("body,held", [('{"DRY_RUN_ONLY": true}', True), ("{깨진", True), ("[1]", True), ('{"DRY_RUN_ONLY": "no"}', True),
                                       ('{"DRY_RUN_ONLY": false, "TIMEOUT_S": 9}', False), ("{}", False)])
def test_target_policy_is_really_consumed_on_apply(kit, tmp_path, monkeypatch, capsys, body, held):
    """12-17 df85 «실제 소비/오류 처리»: 종전엔 «공통정책 병합» 이라고 출력만 하고 DRY_RUN_ONLY 대상·깨진 정책에도 썼다.
    보류 = 대상 파일 변경 0 · --force 도 못 넘음 · 쓰이지 않는 항목은 미리보기에 그렇게 표시."""
    m, k, a = kit
    (t,) = _targets(tmp_path, ["python"])
    (t / ".claude" / "propagate-override.json").write_text(body, encoding="utf-8")
    before = _tree(t)
    assert _run(m, monkeypatch, str(t)) == 0 and _tree(t) == before          # 미리보기는 늘 가능
    out = capsys.readouterr().out
    assert ("--apply 는 보류됨" in out) == held and ("적용되지 않는 항목: TIMEOUT_S" in out) == ("TIMEOUT_S" in body)
    rc = _run(m, monkeypatch, str(t), "--apply", *(["--force"] if held else []))
    if held:
        assert rc == 2 and _tree(t) == before and "[보류]" in capsys.readouterr().out
    else:
        assert rc == 0 and (t / ".claude" / "rules" / "r1.md").is_file()
