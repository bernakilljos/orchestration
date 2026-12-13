#!/usr/bin/env python
"""R375 a3137f0e — 4환경(형상관리 없음 / git init / .svn 표식만 / 둘 다) 대표 진입점 실측.

쓰기가 일어나는 진입점은 임시 복사본에서만 실행한다 (kit 의 .claude/hooks·scripts·config·settings.json·plugins 를
임시 폴더에 복사 · 진입점은 복사본 경로로 실행하므로 __file__ 기준 ROOT 도 임시 폴더) · HOME·USERPROFILE·CLAUDE_CONFIG_DIR 도 임시.
실제 저장소 .claude/state·logs 는 실행 전후 수정 시각을 비교해 기록만 한다 (다른 세션 쓰기와 구분 불가 → 참고).
출력: a3137f0e_env_probe.json · 사용: python -X utf8 a3137f0e_env_probe.py
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
KIT = HERE.parents[2]
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
IGN = shutil.ignore_patterns("__pycache__", "tests", "*.pyc", "*.bak*", "node_modules")


def scrub(s: str, tmp: str) -> str:
    s = (s or "").replace(tmp, "<TMP>").replace(tmp.replace("\\", "/"), "<TMP>")
    home = str(Path.home())
    for h in (home, home.replace("\\", "/"), "/c/Users/" + Path.home().name, "C:/Users/" + Path.home().name):
        s = s.replace(h, "%USERPROFILE%")
    return s.replace(Path.home().name, "<user>") if len(Path.home().name) >= 3 else s


def first_line(s):
    for ln in (s or "").splitlines():
        if ln.strip():
            return ln.strip()[:220]
    return ""


def snapshot_real():
    out = {}
    for d in (KIT / ".claude" / "state", KIT / ".claude" / "logs"):
        if d.is_dir():
            for p in d.rglob("*"):
                try:
                    if p.is_file():
                        out[str(p.relative_to(KIT))] = p.stat().st_mtime
                except OSError:
                    pass
    return out


def make_env(base: Path, name: str):
    env_dir = base / name
    env_dir.mkdir(parents=True)
    (env_dir / ".claude").mkdir()
    for sub in ("hooks", "scripts", "config"):
        src = KIT / ".claude" / sub
        if src.is_dir():
            shutil.copytree(src, env_dir / ".claude" / sub, ignore=IGN)
    shutil.copy2(KIT / ".claude" / "settings.json", env_dir / ".claude" / "settings.json")
    shutil.copytree(KIT / "plugins", env_dir / "plugins", ignore=IGN)
    (env_dir / "_home").mkdir()
    setup = []
    if name in ("git_init", "both"):
        r = subprocess.run(["git", "init", "-q", str(env_dir)], capture_output=True, text=True, creationflags=CREATE_NO_WINDOW)
        setup.append(f"git init rc={r.returncode}")
    if name in ("svn_marker", "both"):
        (env_dir / ".svn").mkdir()
        setup.append(".svn 빈 폴더 생성 (svn 미설치 · 가짜 표식)")
    return env_dir, setup


def entries(env_dir: Path):
    py = sys.executable
    c = env_dir / ".claude"
    tool_in = json.dumps({"session_id": "probe-a3137f0e", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                          "tool_input": {"command": "git status"}, "cwd": str(env_dir)})
    prompt_in = json.dumps({"session_id": "probe-a3137f0e", "hook_event_name": "UserPromptSubmit",
                            "prompt": "환경 의존성 실측 시험 입력", "cwd": str(env_dir)})
    return [
        ("E1 vcs_capability kind", [py, "-X", "utf8", str(c / "scripts" / "lib" / "vcs_capability.py"), "kind", str(env_dir)], None, 60),
        ("E2 prompt-dispatch (UserPromptSubmit)", [py, "-X", "utf8", str(c / "hooks" / "prompt-dispatch.py")], prompt_in, 120),
        ("E3 pre-dispatch-guard → tool-dispatch pre (Bash git status)",
         [py, "-X", "utf8", str(c / "hooks" / "pre-dispatch-guard.py"), "tool-dispatch.py", "pre"], tool_in, 90),
        ("E4 request-ledger status", [py, "-X", "utf8", str(c / "scripts" / "request-ledger.py"), "status"], None, 60),
        ("E5 session-snapshot-save", [py, "-X", "utf8", str(c / "scripts" / "session-snapshot-save.py")], None, 60),
    ]


def main():
    base = Path(tempfile.mkdtemp(prefix="a3137f0e_probe_"))
    tmp = str(base)
    before = snapshot_real()
    t0 = time.time()
    results = []
    envs = {}
    try:
        for name in ("none", "git_init", "svn_marker", "both"):
            env_dir, setup = make_env(base, name)
            envs[name] = setup
            env = dict(os.environ)
            env.update({"CLAUDE_PROJECT_DIR": str(env_dir), "HOME": str(env_dir / "_home"),
                        "USERPROFILE": str(env_dir / "_home"), "CLAUDE_CONFIG_DIR": str(env_dir / "_home" / ".claude"),
                        "PYTHONIOENCODING": "utf-8"})
            for label, cmd, stdin, to in entries(env_dir):
                st = time.time()
                try:
                    r = subprocess.run(cmd, input=(stdin or "").encode("utf-8"), capture_output=True, cwd=str(env_dir),
                                       env=env, timeout=to, creationflags=CREATE_NO_WINDOW)
                    rc, out, err = r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
                except subprocess.TimeoutExpired as e:
                    rc, out, err = "TIMEOUT", (e.stdout or b"").decode("utf-8", "replace"), (e.stderr or b"").decode("utf-8", "replace")
                state_files = sorted(str(p.relative_to(env_dir)).replace("\\", "/") for p in (env_dir / ".claude" / "state").rglob("*")
                                     if p.is_file()) if (env_dir / ".claude" / "state").is_dir() else []
                results.append({"env": name, "entry": label, "rc": rc, "sec": round(time.time() - st, 2),
                                "stdout_first": scrub(first_line(out), tmp), "stderr_first": scrub(first_line(err), tmp),
                                "stderr_has_traceback": "Traceback" in err,
                                "temp_state_files_after": len(state_files)})
    finally:
        shutil.rmtree(base, ignore_errors=True)
    after = snapshot_real()
    changed = sorted(k for k, v in after.items() if before.get(k) != v)
    out = {"python": sys.version.split()[0], "envs": envs, "results": results,
           "real_repo_state_logs_changed_during_probe": changed, "probe_window_sec": round(time.time() - t0, 1),
           "temp_removed": not base.exists()}
    (HERE / "a3137f0e_env_probe.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in results:
        print(r["env"], "|", r["entry"], "| rc", r["rc"], "|", r["stderr_first"][:120])
    print("real changed:", len(changed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
