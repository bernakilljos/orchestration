"""R375 개선 29 — ab-compare.py (같은 조건 A/B · ABBA · 원자료 append · 부트스트랩 구간)."""
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

_S = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ab_compare", _S / "ab-compare.py")
ab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ab)


def test_abba_order_balances():
    seq = ab.abba(4)
    assert seq == [("A", 0), ("B", 0), ("B", 1), ("A", 1), ("A", 2), ("B", 2), ("B", 3), ("A", 3)]
    assert sum(1 for v, _ in seq if v == "A") == 4


def _rows(a, b):
    return [{"v": "A", "rc": 0, "wall": x} for x in a] + [{"v": "B", "rc": 0, "wall": x} for x in b]


def test_clear_difference_detected():
    s = ab.summarize(_rows([10, 10.2, 9.9, 10.1, 10.0], [15, 15.1, 14.9, 15.2, 15.0]))
    assert s["verdict"] == "B 가 느림" and s["ci95"][0] > 0 and s["median_diff_b_minus_a"] == 5.0


def test_overlap_is_noise():
    s = ab.summarize(_rows([10, 12, 11, 9, 13], [11, 10, 12, 13, 9]))
    assert s["verdict"].startswith("잡음 범위")


def test_small_sample_unknown_and_failures_excluded():
    rows = _rows([10], [11, 12]) + [{"v": "A", "rc": 1, "wall": 1}, {"v": "A", "rc": 0, "wall": 5, "mem_wait_exceeded": True}]
    s = ab.summarize(rows)
    assert "UNKNOWN" in s["verdict"] and s["A"]["n"] == 1 and s["A"]["failed"] == 2


def test_load_raw_skips_truncated_line(tmp_path):
    p = tmp_path / "r.jsonl"
    p.write_text('{"v": "A", "rc": 0, "wall": 1}\n{"v": "B", "rc"', encoding="utf-8")
    assert len(ab.load_raw(p)) == 1


def test_run_once_measures_tree(tmp_path):
    r = ab.run_once([sys.executable, "-c", "import time; s=time.time()\nwhile time.time()-s<0.6: pass\nprint('done')"],
                    tmp_path, timeout=30, poll=0.1)
    assert r["rc"] == 0 and r["tail"] == "done" and r["wall"] >= 0.5
    if r["tree_cpu_sec"] is not None:
        assert r["tree_cpu_sec"] > 0.2


def test_run_once_timeout_kills(tmp_path):
    r = ab.run_once([sys.executable, "-c", "import time; time.sleep(30)"], tmp_path, timeout=1, poll=0.1)
    assert r["timed_out"] and r["rc"] is None and r["wall"] < 15


def test_end_to_end_dirs_appends_and_extends(tmp_path, capsys, monkeypatch):
    # 12-22 R375 59a5814d: 실제 PC RAM 이 AB_MEM_WAIT_PCT(80%) 이상이면 main 이 회차마다 최대 900초 기다린 뒤
    #   mem_wait_exceeded 로 표본을 빼 n=0 (부하 주입 실측: mem_start_pct 92 → 4==0 실패 · 기본값이면 시간 초과)
    #   → 이 시험은 A/B 측정·누적을 보므로 메모리 읽기를 낮게 고정 (메모리 대기 분기는 wait_memory 시험 몫)
    monkeypatch.setattr(ab, "_mem_pct", lambda: 10.0)
    a, b = tmp_path / "a", tmp_path / "b"
    # 12-12 격리 게이트(e4b17082)에서 전체 실행 중에만 실패 · 단독 통과: 0.05↔0.3초 간격(0.25초)이 부하 때 python 시작 시간 흔들림에
    #   묻혀 «차이 > 0.1초» 가 깨짐 → 간격을 1초 가까이로 넓혀 부하와 무관하게 판정 (검사 기준 0.1초는 그대로)
    for d, n in ((a, 0.05), (b, 1.0)):
        d.mkdir()
        (d / "w.py").write_text("import time; time.sleep(%s)\n" % n, encoding="utf-8")
    raw = tmp_path / "raw.jsonl"
    args = ["--dir-a", str(a), "--dir-b", str(b), "--cmd", "%s w.py" % sys.executable.replace("\\", "/"),
            "--rounds", "2", "--raw", str(raw), "--cooldown", "0.01"]
    assert ab.main(args) == 0
    assert ab.main(args) == 0                         # 같은 원자료로 다시 → 표본 확대
    rows = ab.load_raw(raw)
    assert len(rows) == 8 and sorted({r["i"] for r in rows}) == [0, 1, 2, 3]
    s = ab.summarize(rows)
    assert s["A"]["n"] == 4 and s["B"]["n"] == 4 and s["median_diff_b_minus_a"] > 0.1


def test_extract_rev_isolated(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "scripts").mkdir(parents=True)
    (r / ".claude" / "scripts" / "x.py").write_text("v=1\n", encoding="utf-8")
    for c in (["init", "-q"], ["add", "-A"], ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "i"]):
        subprocess.run(["git", *c], cwd=r, check=True, capture_output=True)
    rev = subprocess.run(["git", "rev-parse", "HEAD"], cwd=r, capture_output=True, text=True).stdout.strip()
    d = ab.extract(r, rev, tmp_path / "out")
    assert (d / ".claude" / "scripts" / "x.py").read_text(encoding="utf-8") == "v=1\n"
    assert ab.extract(r, rev, tmp_path / "out") == d   # 재사용


def test_summary_cli(tmp_path, capsys):
    p = tmp_path / "r.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in _rows([1, 2, 3], [2, 3, 4])) + "\n", encoding="utf-8")
    assert ab.main(["--summary", str(p)]) == 0
    assert "wall" in json.loads(capsys.readouterr().out)
