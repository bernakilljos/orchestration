"""R375 641ed5fa: 보고서 전용 별도 인덱스 게시 — 기본 인덱스의 무관한 코드·만료 게이트에 막히지 않되,
코드 혼입·변수/없는 경로·비밀값은 그대로 차단 (임시 저장소에서만 · 실제 저장소 커밋 X)."""
import json
import os
import shutil
import subprocess
from pathlib import Path

KIT = Path(__file__).resolve().parents[3]
VERB = "git " + "commit"


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "hooks").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "state").mkdir(parents=True)
    (r / ".ai-collab" / "reports").mkdir(parents=True)
    (r / "plugins").mkdir()                                                # kit 프로젝트 표시 (훅 가드)
    for h in ("pre-commit-full-check.sh", "secret-scan.sh"):
        shutil.copy(KIT / ".claude" / "hooks" / h, r / ".claude" / "hooks" / h)
    (r / ".claude" / "scripts" / "lib" / "independent_verifier.py").write_text("# 게이트 대상 존재 표시\n", encoding="utf-8")
    g = lambda *a, env=None: subprocess.run(["git", *a], cwd=r, capture_output=True, text=True, env=env, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    (r / "a.md").write_text("ok\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-qm", "init")
    return r, g


def _idx(r, g, name, files):
    p = (r.parent / ("idx_" + name)).as_posix()
    env = dict(os.environ, GIT_INDEX_FILE=p)
    g("read-tree", "HEAD", env=env)
    g("add", *files, env=env)
    return p


def _hook(r, hook, cmd):
    raw = json.dumps({"tool_input": {"command": cmd}}, ensure_ascii=False)
    p = subprocess.run(["bash", str(r / ".claude" / "hooks" / hook)], input=raw, capture_output=True, text=True,
                       encoding="utf-8", cwd=r, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(r)))
    return 2 if (p.returncode == 2 or '"deny"' in p.stdout) else p.returncode


def test_report_only_index_passes_while_main_index_has_ungated_code(tmp_path):
    r, g = _repo(tmp_path)
    (r / "tool.py").write_text("x = 1\n", encoding="utf-8")
    g("add", "tool.py")                                                    # 기본 인덱스 = 게이트 기록 없는 코드
    (r / ".ai-collab" / "reports" / "R1.md").write_text("보고\n", encoding="utf-8")
    (r / ".ai-collab" / "state.json").write_text("{}\n", encoding="utf-8")
    rep = _idx(r, g, "rep", [".ai-collab/reports/R1.md", ".ai-collab/state.json"])
    mix = _idx(r, g, "mix", [".ai-collab/reports/R1.md", "tool.py"])
    H = "pre-commit-full-check.sh"
    assert _hook(r, H, f"GIT_INDEX_FILE={rep} {VERB} -m r") == 0          # 보고서만 = 통과 (state.json 은 코드 아님)
    assert _hook(r, H, f"{VERB} -m r") == 2                                # 기본 인덱스 코드 = 종전대로 게이트 필수
    assert _hook(r, H, f"GIT_INDEX_FILE={mix} {VERB} -m r") == 2          # 별도 인덱스에 코드 혼입 = 차단
    assert _hook(r, H, f"GIT_INDEX_FILE=$X {VERB} -m r") == 2             # 변수 경로 = 인정 안 함
    assert _hook(r, H, f"GIT_INDEX_FILE={rep}.none {VERB} -m r") == 2     # 없는 파일 = 인정 안 함
    st = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=r, capture_output=True, text=True).stdout.split()
    assert st == ["tool.py"]                                               # 기본 인덱스 불변


def test_secret_in_report_only_index_is_still_blocked(tmp_path):
    r, g = _repo(tmp_path)
    (r / ".ai-collab" / "reports" / "R1.md").write_text("token ghp_" + "A" * 36 + "\n", encoding="utf-8")
    (r / ".ai-collab" / "reports" / "R2.md").write_text("깨끗\n", encoding="utf-8")
    leak = _idx(r, g, "leak", [".ai-collab/reports/R1.md"])
    clean = _idx(r, g, "clean", [".ai-collab/reports/R2.md"])
    assert _hook(r, "secret-scan.sh", f"GIT_INDEX_FILE={leak} {VERB} -m r") == 2   # 수정 전엔 접두사 때문에 검사 0 (통과)
    assert _hook(r, "secret-scan.sh", f"GIT_INDEX_FILE={clean} {VERB} -m r") == 0
