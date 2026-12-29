# -*- coding: utf-8 -*-
"""12-26 실측: Stop 원장 게이트가 25초 제한을 3회 연속 넘김(단독 실행 90초+) — contract_tests.pending 이 시험(768)마다
실행 기록(200)을 돌며 백그라운드 출력 파일을 «덮는지 보기 전에» 매번 다시 읽었다. 계약: 호출 1회에 출력 파일은 실행 기록마다 많아야 1번 · 판정은 그대로."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SID = "bg-read-once"


def _ct():
    spec = importlib.util.spec_from_file_location("ct_bg_once", ROOT / ".claude/scripts/lib/contract_tests.py")
    ct = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ct)
    return ct


def test_bg_output_read_at_most_once_per_run_and_verdict_kept(tmp_path, monkeypatch):
    ct = _ct()
    proj = tmp_path / "repo"
    t = proj / ".claude/scripts/tests"
    t.mkdir(parents=True)
    code = proj / ".claude/scripts/widget_core.py"
    code.write_text("x = 1\n", encoding="utf-8")
    for i in range(15):
        (t / f"test_widget_{i}.py").write_text("import widget_core\n", encoding="utf-8")
    ct.record_edit(proj, SID, str(code))
    outs = tmp_path / "outs"
    outs.mkdir()
    for i in range(8):                       # 다른 시험을 돌린 백그라운드 실행 (통과)
        o = outs / f"b{i}.output"
        o.write_text("== 3 passed in 1.0s ==\n", encoding="utf-8")
        ct.record_bash(proj, SID, f"python -m pytest .claude/scripts/tests/test_other_{i}.py", f"Output is being written to: {o.as_posix()}")
    o = outs / "cover.output"                # test_widget_0 을 돌린 백그라운드 실행 (통과)
    o.write_text("== 1 passed in 1.0s ==\n", encoding="utf-8")
    ct.record_bash(proj, SID, "python -m pytest .claude/scripts/tests/test_widget_0.py", f"Output is being written to: {o.as_posix()}")
    import builtins
    reads = []
    real_open, real_rt = builtins.open, Path.read_text

    def counting(f, *a, **k):              # 17차 결함 7: 큰 파일은 open 으로 읽으므로 read_text 만 세면 놓친다
        if str(f).endswith(".output"):
            reads.append(Path(str(f)).name)
        return real_open(f, *a, **k)

    def counting_rt(self, *a, **k):
        if self.suffix == ".output":
            reads.append(self.name)
        return real_rt(self, *a, **k)
    monkeypatch.setattr(builtins, "open", counting)
    monkeypatch.setattr(Path, "read_text", counting_rt)
    left = ct.pending(proj, SID)
    rel = ".claude/scripts/widget_core.py"
    assert rel in left and ".claude/scripts/tests/test_widget_0.py" not in left[rel], left
    assert len(left[rel]) == 14, left
    assert reads and max(reads.count(n) for n in set(reads)) <= 1, reads
    assert all(n == "cover.output" for n in reads), f"덮지 않는 실행의 출력까지 읽음: {reads}"


def test_huge_bg_output_verdict_is_fast_and_kept(tmp_path, monkeypatch):
    """결함 점검 영역2 N1: 89.7MB 출력(요약이 맨 앞 · 뒤에 find 출력) 판정이 1.6초 — 상한만큼만 읽어도 판정은 같아야 한다."""
    import time
    ct = _ct()
    big = tmp_path / "big.output"
    with open(big, "w", encoding="utf-8") as f:
        f.write("== 1 passed in 4.83s ==\n")
        line = "/c/$Recycle.Bin/x/y/z/some/long/path/name.txt\n" * 1000
        for _ in range(400):
            f.write(line)
    real = Path.read_text

    def no_whole(self, *a, **k):
        assert self.stat().st_size <= 1024 * 1024, f"큰 출력 파일을 통째로 읽음: {self.name}"
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", no_whole)
    t0 = time.process_time()      # 다른 프로세스가 CPU 를 다 쓰면 벽시계 시간은 늘어난다 (12-29 게이트 0.515초) → 이 판정이 쓴 CPU 시간만 잰다 · 기준은 그대로
    assert ct._run_ok({"bg_out": str(big)}) is True
    assert time.process_time() - t0 < 0.5
    tail = tmp_path / "tail.output"
    with open(tail, "w", encoding="utf-8") as f:
        for _ in range(400):
            f.write(line)
        f.write("== 1 failed, 2 passed in 3.0s ==\n")
    assert ct._run_ok({"bg_out": str(tail)}) is False


def _write(p, parts):
    with open(p, "w", encoding="utf-8") as f:
        for x in parts:
            f.write(x)


def test_big_output_verdict_equals_whole_read_for_any_layout(tmp_path):
    """17차 설계 검증: 앞뒤 256KB 만 보면 중간 요약(실패→통과)·경계 걸침(통과→결과 없음)에서 판정이 달랐다 → 통째 읽기와 같아야 한다."""
    ct = _ct()
    fill = "/c/x/y/z/long/path/name.txt\n" * 20000          # 약 0.6MB
    layouts = {
        "front_pass_mid_fail": (["== 1 passed in 1.0s ==\n", fill, "== 1 failed in 2.0s ==\n"] + [fill] * 4, False),
        "boundary_pass": ([fill[:256 * 1024 - 10], "== 3 passed in 1.0s ==\n"] + [fill] * 2, True),
        "mid_only_fail": ([fill] * 2 + ["== 2 failed, 1 passed in 1.0s ==\n"] + [fill] * 3, False),
        "no_summary": ([fill] * 3, None),
    }
    for name, (parts, want) in layouts.items():
        p = tmp_path / f"{name}.output"
        _write(p, parts)
        assert ct._verdict(p.read_text(encoding="utf-8")) is want, name
        assert ct._run_ok({"bg_out": str(p)}) is want, name


def test_big_output_read_once_per_process_and_in_flight_reads_tail_only(tmp_path, monkeypatch):
    """같은 파일(크기·수정 시각 같음)은 한 번만 훑고, _in_flight 의 종료 표시 확인은 끝부분만 읽는다 (85MB 통째 읽기 527ms 사례)."""
    import builtins
    import time
    ct = _ct()
    p = tmp_path / "noresult.output"
    _write(p, ["/c/x/y/z/long/path/name.txt\n" * 80000, "\nexited with code 1\n"])   # 약 2.3MB · 요약 없음
    real_open = builtins.open
    opened = []

    class _Counting:
        def __init__(self, fh):
            self._fh, self.n = fh, 0

        def read(self, *a):
            d = self._fh.read(*a)
            self.n += len(d)
            return d

        def __getattr__(self, k):
            return getattr(self._fh, k)

        def __iter__(self):
            for line in self._fh:
                self.n += len(line)
                yield line

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return self._fh.__exit__(*a)

    def counting(f, *a, **k):
        w = _Counting(real_open(f, *a, **k))
        if str(f).endswith(".output"):
            opened.append(w)
        return w
    monkeypatch.setattr(builtins, "open", counting)
    run = {"bg_out": str(p), "at": 0}
    assert ct._run_ok(run) is None and ct._run_ok(run) is None
    assert len(opened) == 1, f"같은 파일을 다시 훑음: {len(opened)}"
    opened.clear()

    def no_whole(self, *a, **k):
        raise AssertionError("통째 읽기: " + self.name)
    monkeypatch.setattr(Path, "read_text", no_whole)
    assert ct._in_flight(run, time.time()) is False      # 종료 표시 → 실행 중 아님
    assert opened and all(w.n <= 64 * 1024 for w in opened), [w.n for w in opened]


def test_round18_tail_text_normalizes_crlf_like_read_text(tmp_path):
    """18차 A1: 끝에 CRLF 줄이 많으면 바이트 기준 2000글자에서 «exited with code» 가 밀려나 끝난 실행을 실행 중으로 봤다."""
    ct = _ct()
    f = tmp_path / "out.txt"
    f.write_bytes(b"exited with code 1\n" + b"y\r\n" * 665)
    assert ct._tail_text(f, 2000) == f.read_text(encoding="utf-8")[-2000:]
    assert "exited with code" in ct._tail_text(f, 2000)


def test_round18_non_ascii_case_fold_summary_same_as_whole_read(tmp_path):
    """18차 A2: re.I 가 같은 글자로 보는 비ASCII(ſ·İ)는 lower() 거르기를 못 지나 통째 읽기와 판정이 달랐다."""
    ct = _ct()
    for body in ("== 3 pa\u017f\u017fed in 2.0s ==\n", "== 1 failed \u0130n 2.0s ==\n"):
        f = tmp_path / ("o%d.txt" % len(body))
        f.write_text("앞\n" + body + "뒤\n", encoding="utf-8")
        whole = None
        for m in ct._RX_SUMMARY.finditer(f.read_text(encoding="utf-8")):
            whole = m.group(0)
        assert ct._verdict_file(f) == (ct._verdict(whole) if whole else None)
