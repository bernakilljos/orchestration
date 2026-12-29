"""e580e73d — 시험용 실패 1건으로 원인 기록 → 해결 기록 → 다음 작업에서 조회 → 재발 기록이 이어지는지 실제 명령으로 한 번 확인.
사용: python -X utf8 e580e73d_loop_20261229.py [저장소 폴더]   (임시 폴더의 시험용 DB 만 쓴다 · 운영 DB 는 열지 않음)
연결 확인이며 재발이 줄었다는 주장이 아니다. 종료 코드 0 = 네 단계 모두 이어짐."""
import importlib.util
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else Path(__file__).resolve().parents[3]).resolve()
sys.path[:0] = [str(ROOT / ".claude/scripts/tests"), str(ROOT / ".claude/hooks/prompt")]
from test_r314_e2e_scenarios import RT, _cli  # noqa: E402

os.environ["ORCH_IMPROVEMENT_RAG"] = "0"
CAUSE, FIX = "배포 목록에 설정파일 누락", "배포 목록에 config 경로 추가"


def rows(db, sql):
    c = sqlite3.connect(db)
    try:
        return c.execute(sql).fetchall()
    finally:
        c.close()


def main():
    ok = []

    def step(name, good, shown):
        ok.append(bool(good))
        print(f"[{'이어짐' if good else '끊김'}] {name}\n    {shown}")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as t:
        tmp = Path(t)
        db = tmp / ".claude/state/orca.db"

        def fail():
            return str(json.loads(_cli(tmp, RT, "record", "미반영", "dev", "배포했는데 설정파일이 빠졌잖아").stdout)["event_id"])

        def cause(ev):
            return _cli(tmp, RT, "root-cause", ev, "--cause", CAUSE, "--evidence", "deploy.list 12행에 config 없음", "--status", "confirmed").returncode

        ev = fail()
        rc, got = cause(ev), rows(db, "SELECT * FROM recurrence_events")
        step("1 원인 기록", rc == 0 and len(got) == 1 and CAUSE in repr(got), f"이벤트 {ev} · rc {rc} · 실패 기록 {len(got)}건에 원인 «{CAUSE}» {'있음' if CAUSE in repr(got) else '없음'}")
        (tmp / "t_fix.py").write_text("def test_ok():\n    assert True\n", encoding="utf-8")
        rc = _cli(tmp, RT, "fix-result", ev, "passed", "--evidence", FIX, "--test", "t_fix.py::test_ok").returncode
        got = rows(db, "SELECT status FROM recurrence_improvements")
        step("2 해결 기록", rc == 0 and got == [("VERIFIED",)], f"rc {rc} · 상태 {got}")
        spec = importlib.util.spec_from_file_location("ie", ROOT / ".claude/hooks/prompt/inject_experience.py")
        ie = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(ie)
        ie.DB = db
        seen = ie.run(SimpleNamespace(payload={"prompt": "배포 설정파일 누락 문제가 있는지 확인하고 고쳐줘"}, project_dir=str(tmp))) or ""
        step("3 다음 작업에서 조회", CAUSE in seen and "config 경로 추가" in seen, " / ".join(x.strip() for x in seen.splitlines() if "배포" in x) or "(없음)")
        ev2 = fail()
        rc, got = cause(ev2), rows(db, "SELECT status FROM recurrence_improvements")
        step("4 재발 기록", rc == 0 and got == [("REOPENED",)] and ev2 != ev, f"이벤트 {ev2} · rc {rc} · 상태 {got}")
    print(f"판정 {sum(ok)}/4")
    return 0 if ok == [True] * 4 else 1


if __name__ == "__main__":
    sys.exit(main())
