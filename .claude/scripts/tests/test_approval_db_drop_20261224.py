"""12-24 임시 검토자 새 결함 3 (기준 722fb4d1): DROP TABLE 은 막는데 더 위험한 DB 통째 삭제가 승인 없이 통과.
  DROP DATABASE · DROP SCHEMA · MongoDB dropDatabase · Redis FLUSHALL·FLUSHDB → data_loss
  -f 로 SQL 파일을 실행하면(psql -f · sqlcmd -i · mysql < 파일) 그 파일 내용도 검사.
판정 결과는 사례마다 하나 (위험 dict 의 범주 = data_loss / None)."""
import importlib.util
import sys
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
HOOKS = S.parent / "hooks"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


AG = _load("ag_dbdrop", S / "approval-gate.py")
sys.path.insert(0, str(HOOKS / "prompt"))
AGD = _load("agd_dbdrop", HOOKS / "tool" / "approval_gate_detect.py")


@pytest.mark.parametrize("cmd", [
    'psql -c "DROP DATABASE prod"',
    'sqlcmd -Q "DROP SCHEMA app CASCADE"',
    "mongosh --eval 'db.dropDatabase()'",
    "redis-cli FLUSHALL",
    "redis-cli -n 3 flushdb",
])
def test_whole_db_destroy_is_data_loss(cmd):
    r = AG.detect_risk(cmd)
    assert r is not None and r["category"] == "data_loss", r


@pytest.mark.parametrize("cmd", [
    "grep -n DATABASE schema.sql",               # 낱말만
    'psql -c "CREATE DATABASE t"',
    "redis-cli GET flushall_count",
])
def test_similar_but_safe_is_not_flagged(cmd):
    assert AG.detect_risk(cmd) is None


@pytest.mark.parametrize("runner", ["psql -f {p}", "sqlcmd -i {p}", "mysql db < {p}", "sqlite3 a.db < {p}"])
def test_sql_file_contents_are_scanned(tmp_path, runner):
    sql = tmp_path / "drop_all.sql"
    sql.write_text("-- 정리\nDROP DATABASE prod;\n", encoding="utf-8")
    found, missing = AGD._script_contents(runner.format(p=sql.as_posix()), str(tmp_path))
    bodies = [b for _, b in found]
    assert any(AG.detect_risk(b) for b in bodies), (runner, found)


def test_sql_file_read_only_view_not_scanned(tmp_path):
    sql = tmp_path / "drop_all.sql"
    sql.write_text("DROP DATABASE prod;\n", encoding="utf-8")
    found, _ = AGD._script_contents("cat " + sql.as_posix(), str(tmp_path))
    assert found == []


# ── 12-24 검토자 새 결함 4: 새 main 보호(pre-push)를 한 줄로 끄는 경로 = 승인 대상 · 일반 pull·push 는 통과 ──
@pytest.mark.parametrize("cmd", [
    "mv .git/hooks/pre-push /tmp/x",
    "rm .git/hooks/pre-commit",
    "chmod -x .git/hooks/pre-push",
    "Remove-Item .git\\hooks\\pre-push",
    "git config core.hooksPath /dev/null",
    "git config --unset core.hooksPath",
    "git -c core.hooksPath=/nowhere push origin main",
    "git push --no-verify origin main",
    "git commit --no-verify -m x",
])
def test_hook_disabling_needs_approval(cmd):
    r = AG.detect_risk(cmd)
    assert r is not None and r["category"] == "system", (cmd, r)


@pytest.mark.parametrize("cmd", [
    "git pull --ff-only origin main",
    "git push origin main",
    "git config --get core.hooksPath",
    "ls .git/hooks",
    "cat .git/hooks/pre-push",
])
def test_normal_git_and_hook_reading_pass(cmd):
    assert AG.detect_risk(cmd) is None, cmd
