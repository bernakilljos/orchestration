"""R1109 A 등급 점검 스크립트: 못 잰 영역을 통과로 적지 않고, 새 실패와 이어진 실패를 가른다 (임시 저장소에서 실제 실행)."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from tests._gitkit import init_repo

S = Path(__file__).resolve().parents[1]


def _scan(repo, last):
    p = subprocess.run([sys.executable, "-X", "utf8", "-B", str(S / "defect-scan-core.py"), str(repo), str(last)], capture_output=True, text=True,
                       encoding="utf-8", timeout=180)
    assert p.returncode == 0, p.stderr[-800:]
    return {r["area"]: r for r in map(json.loads, p.stdout.splitlines())}


def _repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    init_repo(r)
    (r / "a.txt").write_text("1", encoding="utf-8")
    subprocess.run(["git", "add", "a.txt"], cwd=r, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i"], cwd=r, check=True)
    return r


def test_areas_that_cannot_be_measured_are_not_pass(tmp_path):
    got = _scan(_repo(tmp_path), tmp_path / "last.json")
    assert {k: v["status"] for k, v in got.items() if k != "ruff 실행"} == {        # ruff 는 도구 설치 여부에 달림
        "갇힌 코드": "pass", "앞선 커밋": "unmeasured", "야간 백업": "unmeasured",
        "CI 실패 무시 개수": "unmeasured", "승인 게이트 로드 실패 차단": "unmeasured", "우회 회귀": "unmeasured"}


def test_new_failure_is_listed_once_then_counted(tmp_path):
    r, last = _repo(tmp_path), tmp_path / "last.json"
    f = r / "b.txt"
    f.write_text("1", encoding="utf-8")
    os.utime(f, (time.time() - 7200,) * 2)
    seen = [_scan(r, last)["갇힌 코드"] for _ in range(2)]
    assert [(x["status"], x["new"], x["repeat"], x["evidence"]) for x in seen] == [("fail", 1, 1, ["b.txt:1 (2시간)"]), ("fail", 0, 2, [])]


def test_failures_not_listed_yet_are_listed_next_time(tmp_path):
    """한 번에 12건까지만 보여 주는데 나머지도 «이미 봄» 으로 적어 이름이 끝내 나오지 않았다."""
    r, last = _repo(tmp_path), tmp_path / "last.json"
    for i in range(20):
        f = r / f"f{i:02}.txt"
        f.write_text("1", encoding="utf-8")
        os.utime(f, (time.time() - 7200,) * 2)
    runs = [_scan(r, last)["갇힌 코드"] for _ in range(3)]
    named = [{e.split(":")[0] for e in x["evidence"] if ":1 (" in e} for x in runs]
    assert named[0] | named[1] == {f"f{i:02}.txt" for i in range(20)} and named[2] == set() and [x["count"] for x in runs] == [20] * 3


def test_ci_ignore_baseline_survives_a_broken_record(tmp_path):
    """기록이 깨졌을 때 늘어난 값이 새 기준이 되면 늘어난 것을 놓친다."""
    r, last = _repo(tmp_path), tmp_path / "last.json"
    wf = r / ".github" / "workflows" / "ci.yml"
    wf.parent.mkdir(parents=True)
    wf.write_text("a || true\n", encoding="utf-8")
    _scan(r, last)
    _scan(r, last)                     # 두 번째 실행이 앞 기록(.prev)을 남긴다
    last.write_text("{", encoding="utf-8")
    wf.write_text("a || true\nb || true\n", encoding="utf-8")
    assert _scan(r, last)["CI 실패 무시 개수"]["status"] == "fail"


def test_gate_load_check_passes_on_this_tree():
    p = subprocess.run([sys.executable, "-X", "utf8", "-B", str(S / "gate-load-check.py")], capture_output=True, text=True, encoding="utf-8", timeout=300)
    assert {k: v["ok"] for k, v in json.loads(p.stdout).items()} == dict.fromkeys(("대조", "정상", "문법 오류", "빈 파일", "없음"), True)
