"""R375 e6c322c8 잔여 증거 (12-21 리뷰 e0902ade «실제 cwd/wrapper/interpreter statusline 격리 렌더»).

실제 유효 statusLine 명령(설정 우선순위 local > project > user 중 정의된 것)을 그대로 bash 로 실행하되
대상은 HEAD 의 .claude·.ai-collab 를 git archive 로 푼 격리 사본 · cwd 는 사본 안의 다른 하위 폴더.
두 경로를 모두 실측: A = python-path.txt 없음(find-python.sh 대체 경로) · B = python-path.txt 있음(고정 인터프리터).
실제 저장소 .claude/state 파일 수정 시각이 렌더 전후 같아야 함(격리 확인). 읽기 전용 · 실제 설정 변경 X.
실행: python -X utf8 .ai-collab/evidence/R375/e6c322c8_statusline_isolated_render.py
"""
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).with_name("e6c322c8_statusline_isolated_render_20261221.json")


def _settings_cmd():
    """우선순위: local > project > user (code.claude.com/docs/en/settings) — statusLine 을 정의한 가장 높은 범위."""
    user = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "settings.json"
    for scope, p in (("local", ROOT / ".claude" / "settings.local.json"),
                     ("project", ROOT / ".claude" / "settings.json"), ("user", user)):
        try:
            sl = json.loads(p.read_text(encoding="utf-8")).get("statusLine")
        except (OSError, ValueError):
            continue
        if isinstance(sl, dict) and sl.get("command"):
            return scope, sl["command"]
    return None, None


def _state_mtimes():
    st = ROOT / ".claude" / "state"
    return {p.name: p.stat().st_mtime_ns for p in st.iterdir() if p.is_file()}


def _render(iso: Path, cmd: str, cwd: Path, stdin_obj: dict):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(iso))
    t0 = time.monotonic()
    r = subprocess.run(["bash", "-c", cmd], input=json.dumps(stdin_obj), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", cwd=str(cwd), env=env, timeout=120)
    out = r.stdout
    return {"rc": r.returncode, "ms": round((time.monotonic() - t0) * 1000), "lines": len(out.splitlines()),
            "fallback_fix_kit": out.strip() == "[FIX] kit", "stdout_sha12": hashlib.sha256(out.encode()).hexdigest()[:12],
            "first_line": (out.splitlines() or [""])[0][:120], "stderr_tail": r.stderr[-300:]}


def _interp(iso: Path):
    """wrapper 와 같은 규칙으로 고른 인터프리터 경로 (python-path.txt → find-python.sh → python)."""
    sh = ('ROOT="$1"; PY=""; [ -r "$ROOT/.claude/state/python-path.txt" ] && IFS= read -r PY < "$ROOT/.claude/state/python-path.txt"; '
          'PY="${PY%$\'\\r\'}"; if [ -z "$PY" ] || ! command -v "$PY" >/dev/null 2>&1; then '
          '[ -r "$ROOT/.claude/hooks/find-python.sh" ] && . "$ROOT/.claude/hooks/find-python.sh"; PY="${PYTHON:-python}"; fi; '
          'command -v "$PY"; "$PY" -c "import sys;print(sys.version.split()[0])"')
    r = subprocess.run(["bash", "-c", sh, "x", str(iso)], capture_output=True, text=True, timeout=60)
    lines = r.stdout.strip().splitlines()
    return {"path": lines[0] if lines else "", "version": lines[1] if len(lines) > 1 else ""}


def main():
    scope, cmd = _settings_cmd()
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True).stdout.strip()
    arc = subprocess.run(["git", "-C", str(ROOT), "archive", "--format=tar", "HEAD", ".claude", ".ai-collab"],
                         capture_output=True, timeout=300).stdout
    with tempfile.TemporaryDirectory(prefix="orch-sl-iso-", ignore_cleanup_errors=True) as td:   # 끝나면 자기 임시 사본 자동 정리
        return _run(Path(td) / "kit", arc, scope, cmd, head)


def _run(iso, arc, scope, cmd, head):
    with tarfile.open(fileobj=io.BytesIO(arc)) as tf:
        tf.extractall(iso, filter="data")
    (iso / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    sub = iso / ".claude" / "scripts"
    stdin_obj = {"session_id": "isolated-e6c322c8", "cwd": str(sub),
                 "workspace": {"project_dir": str(iso), "current_dir": str(sub)},
                 "model": {"id": "claude-opus-5-5", "display_name": "Opus 5.5"}}
    before = _state_mtimes()
    runs = {}
    pp = iso / ".claude" / "state" / "python-path.txt"
    if pp.exists():
        pp.unlink()
    runs["A_find_python"] = {"interpreter": _interp(iso), **_render(iso, cmd, sub, stdin_obj)}
    real_pp = ROOT / ".claude" / "state" / "python-path.txt"
    if real_pp.is_file():
        shutil.copyfile(real_pp, pp)
        runs["B_python_path_txt"] = {"interpreter": _interp(iso), **_render(iso, cmd, sub, stdin_obj)}
    else:
        runs["B_python_path_txt"] = "실제 python-path.txt 없음 — 측정 안 함"
    # 렌더가 띄운 백그라운드 갱신(분리 자식)이 어디에 쓰는지 — 격리 사본 state 가 30초간 안정될 때까지 관찰
    iso_st = iso / ".claude" / "state"
    seen, stable, t_end = {}, 0, time.monotonic() + 60
    while time.monotonic() < t_end and stable < 3:
        cur = {p.name: p.stat().st_mtime_ns for p in iso_st.iterdir() if p.is_file()}
        stable = stable + 1 if cur == seen else 0
        seen = cur
        time.sleep(10)
    runs["late_writes_in_isolated_state"] = sorted(seen)
    after = _state_mtimes()
    changed = sorted(k for k in before if after.get(k) != before[k])
    res = {"measured_at": time.strftime("%Y-%m-%d %H:%M:%S"), "kit_head": head, "effective_scope": scope,
           "command": cmd, "isolated_root_kind": "git archive HEAD (.claude·.ai-collab) → 임시 폴더",
           "cwd_kind": "격리 사본 .claude/scripts (프로젝트 루트와 다른 cwd)", "runs": runs,
           "real_state_files_changed_during_render": changed,
           "note": "실제 저장소 state 변경 목록은 다른 세션·게이트가 같은 시각에 쓴 파일도 포함될 수 있음 — 렌더 대상은 격리 사본"}
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
