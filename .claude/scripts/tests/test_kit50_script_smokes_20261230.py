"""12-30 «키트 결함 50건» 50번 — 자동 시험 밖에 있던 scripts/test-*.py 를 실제로 돌린다 · 운영 DB 를 지우거나 비우지 않는가.

종전: test-state-db.py 가 운영 orca.db 를 지우고 test-metrics.py 가 metrics 를 비웠다. 여기서는 «운영» 자리에 표식 DB 를 두고 그대로인지 본다."""
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
ISOLATED = ["test-state-db.py", "test-metrics.py", "test-router.py", "test-watchdog.py", "test-h1-h2-h4-e2e.py",
            "test-phase1-e2e-real.py",          # 12-30: 운영 목표 표에 등록하던 것 → 임시 루트로 격리
            "test-phase1-vertical-poc.py"]      # 12-30: 자기 임시 폴더 안에서만 동작(상태 DB 를 열지 않음) — 종전 사유 «운영 목표 표에 등록함» 은 사실과 달랐다
# 여기서 돌리지 않는 것과 이유 (새 파일이 생기면 둘 중 한 곳에 넣어야 통과)
NOT_RUN = {"test-haiku.py": "키가 있으면 유료 호출", "test-statusline-widths.py": "실행 중 화면 상태 파일을 잠시 바꿈 · 옛 줄 구성 기준"}
# 자식으로 띄우는 스크립트들이 «자기 파일 위치» 로 상태 폴더를 정하는 것 — 임시 루트로는 떼어 놓을 수 없어 키트 사본 안에서 돌린다
IN_COPY = ["test-workflow-full-chain-e2e.py", "test-workflow-run-e2e.py"]


def _prod(tmp_path):
    db = tmp_path / ".claude" / "state" / "orca.db"
    db.parent.mkdir(parents=True)
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE metrics (id INTEGER)")
    c.execute("INSERT INTO metrics VALUES (7)")
    c.commit()
    c.close()
    return db


@pytest.mark.parametrize("name", IN_COPY)
def test_workflow_script_passes_inside_a_kit_copy(tmp_path, name):
    kit, src = tmp_path / "kit", S.parent
    skip = shutil.ignore_patterns("tests", "__pycache__", "logs", "*.log", "*.pyc")
    for d in ("scripts", "hooks", "workflows", "config"):
        shutil.copytree(src / d, kit / ".claude" / d, ignore=skip)
    home = tmp_path / "home"
    home.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("GIT_", "ANTHROPIC_", "CLAUDE", "ORCH"))}
    env.update(ORCHESTRATION_ROOT=str(kit), CLAUDE_PROJECT_DIR=str(kit), HOME=str(home), USERPROFILE=str(home))
    r = subprocess.run([sys.executable, "-X", "utf8", str(kit / ".claude" / "scripts" / name)], env=env, cwd=kit,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0 and "FAIL: 0" in r.stdout, r.stdout[-2500:] + r.stderr[-800:]
    assert not (kit / ".claude" / ".claude").exists()
    if "full-chain" in name:                     # 자식이 실제로 사본 안에 기록했다 = 이 저장소의 상태 폴더를 쓰지 않았다
        assert (kit / ".claude" / "state" / "snapshots" / "post.json").is_file()


def test_snapshot_sees_a_change_in_a_repo_relative_file(tmp_path):
    """snapshot.py 가 저장소 루트를 .claude 로 잘못 잡아, 상대 경로 파일은 늘 MISSING 이라 바뀌어도 «변화 0» 이었다 (12-30 사본 실행에서 발견)."""
    lib = tmp_path / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    shutil.copy(S / "lib" / "snapshot.py", lib)
    f = tmp_path / "src.txt"

    def snap(cmd):
        r = subprocess.run([sys.executable, "-X", "utf8", str(lib / "snapshot.py"), cmd, "--files", "src.txt"], cwd=tmp_path,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        return json.loads(r.stdout)
    f.write_text("a", encoding="utf-8")
    snap("pre")
    f.write_text("bb", encoding="utf-8")
    snap("post")
    assert snap("diff")["changed"] == 1


@pytest.mark.parametrize("name", ISOLATED)
def test_script_passes_and_leaves_production_db_alone(tmp_path, name):
    db = _prod(tmp_path)
    before = db.read_bytes()
    r = subprocess.run([sys.executable, "-X", "utf8", str(S / name)], env={**os.environ, "ORCHESTRATION_ROOT": str(tmp_path)},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert db.read_bytes() == before and sorted(p.name for p in db.parent.iterdir()) == ["orca.db"]
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-800:]


@pytest.mark.parametrize("seed", [18, 25])      # 고치기 전 실패하던 값: 18 = 전부 승인 필요 · 25 = 전부 자동 허용
def test_phase1_e2e_does_not_depend_on_the_random_pick(tmp_path, seed):
    name = str(S / "test-phase1-e2e-real.py")
    code = f"import random, runpy; random.seed({seed}); runpy.run_path({name!r}, run_name='__main__')"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], env={**os.environ, "ORCHESTRATION_ROOT": str(tmp_path)},
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout[-1500:] + r.stderr[-800:]


def test_every_script_is_run_or_explained():
    have = {p.name for p in S.glob("test-*.py")}
    assert have - set(ISOLATED) - set(IN_COPY) - set(NOT_RUN) == set()


def test_destructive_scripts_isolate_before_opening_the_db():
    for p in S.glob("test-*.py"):
        src = p.read_text(encoding="utf-8", errors="replace")
        if re.search(r"db_path\.unlink|DELETE FROM|init_schema\(", src):
            assert "smoke_env.isolate()" in src and src.index("smoke_env.isolate()") < src.index("from state_db import"), p.name


def test_isolated_scripts_do_not_open_the_kit_db_by_file_location():
    """자기 파일 위치(ROOT)로 상태 DB 를 열면 ORCHESTRATION_ROOT 를 바꿔도 운영 DB 에 쓴다 — 위 «표식 DB 그대로» 검사로는 잡히지 않는 경로."""
    for name in ISOLATED:
        src = (S / name).read_text(encoding="utf-8", errors="replace")
        assert "state_db_path(ROOT)" not in src, name
        if "import supervisor" in src or "from supervisor import" in src:      # supervisor 는 CLAUDE_PROJECT_DIR 로 DB 를 정한다
            assert 'os.environ["CLAUDE_PROJECT_DIR"]' in src and src.index('os.environ["CLAUDE_PROJECT_DIR"]') < src.index("supervisor import"), name


def test_scripts_that_commit_drop_inherited_git_env():
    """git 훅 안에서 돌면 GIT_DIR·GIT_INDEX_FILE 이 실제 저장소를 가리킨다 — 임시 저장소에 커밋하는 스크립트는 git 을 부르기 전에 지운다."""
    seen = 0
    for name in ISOLATED:
        src = (S / name).read_text(encoding="utf-8", errors="replace")
        if '["git"' in src and '"commit"' in src:
            seen += 1
            assert 'startswith("GIT_")' in src and src.index('startswith("GIT_")') < src.index('["git"'), name
    assert seen >= 1


def test_isolate_refuses_when_state_db_already_loaded():
    code = f"import sys; sys.path.insert(0, {str(S / 'lib')!r}); import state_db, smoke_env; smoke_env.isolate()"
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode != 0 and "RuntimeError" in r.stderr


def test_snapshot_does_not_call_an_unseen_file_unchanged(tmp_path):
    """앞뒤 기록에 없거나 읽지 못한 파일을 «변화 0» 이라 하고, 쓰다 끊긴 기록에는 오류로 죽던 것."""
    lib = tmp_path / ".claude" / "scripts" / "lib"
    lib.mkdir(parents=True)
    shutil.copy(S / "lib" / "snapshot.py", lib)
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")

    def run(cmd, files):
        r = subprocess.run([sys.executable, "-X", "utf8", str(lib / "snapshot.py"), cmd, "--files", files], cwd=tmp_path,
                           capture_output=True, text=True, encoding="utf-8", timeout=60)
        return r.returncode, json.loads(r.stdout or "{}")
    run("pre", "a.txt,gone.txt")
    run("post", "a.txt,gone.txt")
    assert run("diff", "a.txt") == (0, {"changed": 0, "files": []})
    rc, d = run("diff", "a.txt,gone.txt,never.txt")
    assert rc == 1 and d["changed"] == 0 and d["unmeasured"] == ["gone.txt", "never.txt"]
    assert run("diff", "")[0] == 1      # 볼 파일을 주지 않으면 검사한 것이 없다
    for broken in ('{"label": "po', "[]", '{"files": {"a.txt": {"size": 1}}}', '{"files": []}'):
        (tmp_path / ".claude" / "state" / "snapshots" / "post.json").write_text(broken, encoding="utf-8")
        rc, d = run("diff", "a.txt")
        assert rc == 1 and (d.get("error") or d.get("unmeasured") == ["a.txt"]), broken
    run("post", "a.txt")
    run("pre", "a.txt")      # 새 회차 — 지난 회차의 «뒤» 기록으로 비교하지 않는다
    (tmp_path / "a.txt").write_text("22", encoding="utf-8")
    rc, d = run("diff", "a.txt")
    assert rc == 1 and d["error"]
    assert not list((tmp_path / ".claude" / "state" / "snapshots").glob("*.tmp"))
