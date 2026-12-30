"""R1109 영역별 점검 스크립트: 심어 둔 결함을 찾고, 못 잰 영역을 통과로 적지 않는다 (임시 저장소에서 실제 실행)."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from tests._gitkit import init_repo

S = Path(__file__).resolve().parents[1]


def _scan(root, last, *area):
    p = subprocess.run([sys.executable, "-X", "utf8", "-B", str(S / "defect-scan-area.py"), *map(str, area), "--root", str(root), "--last", str(last)],
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert p.returncode == 0, p.stderr[-800:]
    return {r["area"]: r for r in map(json.loads, p.stdout.splitlines())}


def _w(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    init_repo(r)
    _w(r / ".claude/state/keep", "")
    _w(r / ".claude/hooks/ok.sh", "")
    _w(r / ".claude/settings.json", json.dumps({"hooks": {"Stop": [{"hooks": [{"command": "bash .claude/hooks/ok.sh"}]}]}}))
    (r / ".claude/scripts").mkdir()
    shutil.copy(S / "sync-plugins.py", r / ".claude/scripts")
    (r / ".claude/scripts/lib").mkdir(exist_ok=True)
    shutil.copy(S / "lib/paths.py", r / ".claude/scripts/lib")
    for p in ("p1", "p2"):
        _w(r / f"plugins/{p}/commands/a.md", "같음\n")
    _w(r / ".claude/scripts/tests/test_a.py", "def test_a():\n    assert 1\n")
    return r


def test_planted_defects_are_found_and_counted(tmp_path):
    r, last = _repo(tmp_path), tmp_path / "last"
    first = _scan(r, last)      # last = 기록 폴더
    assert [first[k]["status"] for k in (4, 6, 7, 11)] == ["pass", "pass", "pass", "unmeasured"]      # 추세는 첫 회가 기준
    _w(r / ".claude/state/gate-isolated.x.running.json", '{"pid": 999999999}')
    _w(r / ".claude/settings.json", json.dumps({"hooks": {"Stop": [{"hooks": [{"command": "bash .claude/hooks/gone.sh"}]}]}}))
    _w(r / "plugins/p2/commands/a.md", "다름\n")
    _w(r / ".claude/scripts/tests/test_b.py", "def test_b():\n    print(1)\n")
    got = [_scan(r, last) for _ in range(2)]
    assert [[(g[k]["status"], g[k]["count"], g[k]["new"], g[k]["repeat"], len(g[k]["evidence"])) for k in (4, 6, 7, 11)] for g in got] == [
        [("fail", 1, 1, 1, 1)] * 4, [("fail", 1, 0, 2, 0)] * 4]


def test_missing_inputs_and_unknown_area_are_unmeasured(tmp_path):
    (tmp_path / "empty").mkdir()
    got = _scan(tmp_path / "empty", tmp_path / "last", 4, 5, 6, 7, 11)
    assert {k: v["status"] for k, v in got.items()} == dict.fromkeys((4, 5, 6, 7, 11), "unmeasured")


def test_plugin_hooks_and_dispatcher_lists_are_checked(tmp_path):
    """plugins/ 아래 훅과, 이름에 밑줄이 있거나 이름과 모듈이 다른 디스패처 항목이 검사에서 빠지던 것 · 목록을 못 읽으면 미측정."""
    r, last = _repo(tmp_path), tmp_path / "last"
    cmd = [{"command": 'bash "$CLAUDE_PROJECT_DIR/plugins/p1/hooks/gone.sh"'}, {"command": "python .claude/hooks/tool-dispatch.py pre"}]
    _w(r / ".claude/settings.json", json.dumps({"hooks": {"PreToolUse": [{"hooks": cmd}]}}))
    names = "PRE = [('a_b', 'a_b', 1), ('x-y', 'other', 1)]\nPOST = [('p', 'p')]\nSUB = [('p', 'p')]\n"
    _w(r / ".claude/hooks/tool-dispatch.py", names + "STOP_ASYNC = [('s', 'bash', 'plugins/p1/hooks/stop.sh')]\nSTOP_SYNC = [('p', 'p')]\n")
    _w(r / ".claude/hooks/tool/p.py", "")
    got = _scan(r, last, 6)[6]
    _w(r / ".claude/hooks/tool-dispatch.py", "PRE = {}\n")
    assert (got["status"], sorted(x.split(":")[0].split()[-1] for x in got["evidence"]), _scan(r, last, 6)[6]["status"]) == (
        "fail", ["a_b", "other", "plugins/p1/hooks/gone.sh", "plugins/p1/hooks/stop.sh"], "unmeasured")


def test_missing_state_folder_stays_unmeasured(tmp_path):
    """점검이 상태 폴더를 만들어 «폴더 없음» 이 «이상 없음» 으로 바뀌던 것."""
    init_repo(tmp_path)
    cmd = [sys.executable, "-X", "utf8", "-B", str(S / "defect-scan-area.py"), "4", "--root", str(tmp_path)]
    got = [json.loads(subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=120).stdout)["status"] for _ in range(2)]
    assert (got, (tmp_path / ".claude").exists()) == (["unmeasured"] * 2, False)


def test_other_path_spellings_in_settings_are_checked(tmp_path):
    r = _repo(tmp_path)
    cmd = [{"command": c} for c in ('bash "$CLAUDE_PROJECT_DIR"/.claude/hooks/a.sh', "bash ./.claude/hooks/b.sh", 'bash "${CLAUDE_PROJECT_DIR:-.}/.claude/hooks/c.sh"')]
    _w(r / ".claude/settings.json", json.dumps({"hooks": {"Stop": [{"hooks": cmd}]}}))
    assert _scan(r, tmp_path / "last", 6)[6]["count"] == 3


def test_skipped_class_counts_and_real_removal_becomes_the_new_base(tmp_path):
    """클래스에 붙인 건너뜀이 0으로 세어지던 것 · 시험을 실제로 줄이면 계속 미측정이던 것(두 번 같은 수면 새 기준)."""
    r, last = _repo(tmp_path), tmp_path / "last"
    f = r / ".claude/scripts/tests/test_b.py"
    _w(f, "import pytest\n\n\n@pytest.mark.skip\nclass TestB:\n    def test_b(self):\n        assert 1\n")
    note = _scan(r, last, 11)[11]["note"]
    f.unlink()
    assert ("건너뜀 1" in note, [_scan(r, last, 11)[11]["status"] for _ in range(2)]) == (True, ["unmeasured", "pass"])


def test_growth_after_growth_and_hidden_items_are_shown(tmp_path):
    """한 번 늘어난 뒤 더 늘어도 근거가 비고, 12건 넘는 새 항목은 다시 보이지 않던 것."""
    r, last = _repo(tmp_path), tmp_path / "last"
    _scan(r, last, 11)
    seen = []
    for n in (1, 15):
        _w(r / ".claude/scripts/tests/test_b.py", "".join(f"def test_b{i}():\n    print(1)\n\n\n" for i in range(n)))
        seen.append(len(_scan(r, last, 11)[11]["evidence"]))
    seen.append(len(_scan(r, last, 11)[11]["evidence"]))
    assert seen == [1, 13, 2]


def test_folder_skill_with_the_same_name_is_a_twin(tmp_path):
    """폴더형 스킬(이름/SKILL.md)은 사본 충돌 검사에 들어가지 않아 다른 내용이 서로 덮어도 통과로 나왔다."""
    r = _repo(tmp_path)
    for p, text in (("p1", "하나"), ("p2", "둘")):
        _w(r / f"plugins/{p}/skills/same/SKILL.md", text)
    got = _scan(r, tmp_path / "last", 7)[7]
    assert got["status"] == "fail" and "same/SKILL.md" in json.dumps(got, ensure_ascii=False), got
