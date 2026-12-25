"""12-25 결함 점검 영역0: 게이트·분할 실행 임시 폴더(orca-gate-nodes-*·orca-batch-*)가 강제 종료로 남으면 정리 규칙이 없어
12-11 부터 30개 쌓였다 → retention.json 에 3일 규칙 · cleanup-pollution.sh 의 판정 코드(max_age_days)로 실제 대조."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _gate_names(repo: Path):
    """12-26 설계 검증 D3: 게이트 폴더 이름을 시험에 직접 적지 않고 gate-isolated 의 정본(worktree_path · 게시 검사 = +"-pub")에서 만든다
    — 이름 규칙이 바뀌면 이 시험이 잡는다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_gi_ret", ROOT / ".claude" / "scripts" / "gate-isolated.py")
    gi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gi)
    env = os.environ.pop("ORCH_GATE_WORKTREE", None)
    try:
        snap = gi.worktree_path(repo, "0123456789ab" + "0" * 28).name
        new = gi.worktree_path(repo, "fedcba987654" + "0" * 28).name
    finally:
        if env is not None:
            os.environ["ORCH_GATE_WORKTREE"] = env
    return snap + "-pub", new + "-pub", snap


def _retention_py() -> str:
    """cleanup-pollution.sh 의 보존 규칙 파이썬 본문 (heredoc PYEOF) — 같은 코드로 판정."""
    sh = (ROOT / ".claude" / "scripts" / "cleanup-pollution.sh").read_text(encoding="utf-8")
    m = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", sh, re.S)
    assert m, "보존 규칙 본문을 찾지 못함"
    return m.group(1)


def _run(proj: Path, tmp: Path):
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    return subprocess.run([sys.executable, "-X", "utf8", "-", str(proj)], input=_retention_py(), text=True,
                          encoding="utf-8", capture_output=True, env=env, timeout=120)


def test_old_gate_temp_dirs_removed_fresh_kept(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()       # 보고 파일(retention-report.json) 쓰는 곳 · 실제 kit 엔 늘 있음
    rules = json.loads((ROOT / ".claude" / "config" / "retention.json").read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("type") == "max_age_days" and r.get("base") == "TEMP"]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = {}
    pub_old, pub_new, snap = _gate_names(proj)
    for name in ("orca-gate-nodes-old1", "orca-batch-old1", "orca-gate-nodes-new1", "orca-batch-new1", "orca-other-old1",
                 "orch-gate-abc~old1", "orch-gate-abc~new1", "orch-gate-abc",
                 pub_old, pub_new, snap, "orch-gate-other-tool-pub"):
        d = tmp / name
        d.mkdir()
        (d / "outcomes.jsonl").write_text("{}\n", encoding="utf-8")
        if name.startswith("orch-gate-abc~"):   # 시험이 만든 읽기 전용 git 객체 (Windows 가 삭제 거부)
            ro = d / "p1" / ".git" / "objects" / "ab" / "cd"
            ro.parent.mkdir(parents=True)
            ro.write_text("x", encoding="utf-8")
            os.chmod(ro, 0o400)
        if name.endswith("old1") or name in ("orch-gate-abc", pub_old, snap, "orch-gate-other-tool-pub"):
            os.utime(d, (old, old))
        made[name] = d
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert not made["orca-gate-nodes-old1"].exists()
    assert not made["orca-batch-old1"].exists()
    assert made["orca-gate-nodes-new1"].exists()        # 실행 중일 수 있는 새 폴더는 그대로
    assert made["orca-batch-new1"].exists()
    assert made["orca-other-old1"].exists()             # 규칙에 없는 이름은 지우지 않음
    assert not made["orch-gate-abc~old1"].exists()      # 강제 종료로 남은 게이트 전용 임시 폴더 (읽기 전용 파일까지)
    assert made["orch-gate-abc~new1"].exists()
    assert made["orch-gate-abc"].exists()               # ~ 없는 기본 게이트 폴더는 대상 아님
    assert not made[pub_old].exists()   # 12-26: 강제 종료로 남은 게시 검사 폴더
    assert made[pub_new].exists()       # 게시 검사 중일 수 있는 새 폴더
    assert made[snap].exists()   # -pub 없는 스냅샷 게이트 폴더는 대상 아님
    assert made["orch-gate-other-tool-pub"].exists()    # 자리 수가 다른 다른 도구 이름은 대상 아님
