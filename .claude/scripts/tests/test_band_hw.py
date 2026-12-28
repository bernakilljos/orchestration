"""2026-12-04 띠 «하드웨어» — 비율(색) + 사용/전체 총량 · 고정 드라이브 전부(D: 있으면 D:) · USB·CD 제외 · 첫 렌더 CPU = 측정 중.
가짜 psutil 로 시험 (실제 장치 무관). 기대값은 입력값·정본 임계값(repair_sandbox.admission_thresholds)·색 이름표(_HW_TONE)에서 계산한다
(사용자 «하드코딩 말고 동적으로» — 기준값을 바꿔도 시험이 같은 규칙으로 따라간다)."""
import collections
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "scripts"))
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import statusline_context as sc  # noqa: E402
from repair_sandbox import admission_thresholds  # noqa: E402

GB = 2 ** 30
CT = collections.namedtuple("scputimes", "user system idle")   # 실제 psutil.cpu_times() 와 같은 튜플
TH = admission_thresholds()
WARN, CRIT = TH["constrained_pct"], TH["block_pct"]


def _fake(parts, threads=16, ram=(10.4, 15.7)):
    m = types.SimpleNamespace()
    m.cpu_times = lambda: CT(10.0, 5.0, 85.0)
    m.cpu_count = lambda logical=True: threads
    m.virtual_memory = lambda: types.SimpleNamespace(percent=100.0 * ram[0] / ram[1], used=ram[0] * GB, total=ram[1] * GB)
    m.disk_partitions = lambda all=False: [types.SimpleNamespace(device=d, mountpoint=d, fstype=fs, opts=o) for d, fs, o, _ in parts]
    usage = {d: u for d, _, _, u in parts}
    m.disk_usage = lambda mp: types.SimpleNamespace(used=usage[mp][0] * GB, total=usage[mp][1] * GB,
                                                    percent=100.0 * usage[mp][0] / usage[mp][1])
    return m


def _plain(s):
    return re.sub(r"\x1b\[[0-9;]*m", "", s)


def _gb(x):
    return "%.1f" % x if x < 100 else "%d" % round(x)


def _expect(name, used, total):
    pct = 100.0 * used / total
    return "%s %d%%(%s/%sGB)" % (name, round(pct), _gb(used), _gb(total))


def _tone(pct):
    return sc._HW_TONE["crit"] if pct >= CRIT else sc._HW_TONE["warn"] if pct >= WARN else sc._HW_TONE["ok"]


def test_totals_and_all_fixed_drives(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    fixed = [("C:\\", (187, 219)), ("D:\\", (300, 931))]
    parts = [(d, "NTFS", "rw,fixed", u) for d, u in fixed] + [("E:\\", "FAT32", "rw,removable", (1, 32)), ("F:\\", "", "cdrom", (0, 1))]
    fake = _fake(parts)
    monkeypatch.setitem(sys.modules, "psutil", fake)
    monkeypatch.setattr(sc.os, "name", "nt")
    first = _plain(sc._band_hw(str(tmp_path)))
    assert first.startswith("CPU 측정 중(%d스레드)" % fake.cpu_count())          # 첫 렌더 = 직전 값 없음
    assert _expect("RAM", 10.4, 15.7) in first
    for d, (used, total) in fixed:
        assert _expect(d.rstrip("\\"), used, total) in first                  # 고정 드라이브 전부
    assert "E:" not in first and "F:" not in first                          # USB·CD 제외
    t0, t1 = fake.cpu_times(), CT(40.0, 20.0, 140.0)
    fake.cpu_times = lambda: t1
    busy = (sum(t1) - t1.idle) - (sum(t0) - t0.idle)
    cpu = round(100.0 * busy / (sum(t1) - sum(t0)))                         # 직전 렌더 대비
    assert _plain(sc._band_hw(str(tmp_path))).startswith("CPU %d%%(%d스레드)" % (cpu, fake.cpu_count()))


def test_color_follows_canonical_thresholds(tmp_path, monkeypatch):
    """정본 임계값 아래·사이·위 세 구간을 그때그때 만들어 색이 정본 규칙대로인지 (기준값 하드코딩 없음)."""
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    total = 1000
    for pct in (max(1, WARN - 5), (WARN + CRIT) / 2, min(99.5, CRIT + 5)):
        used = total * pct / 100
        monkeypatch.setitem(sys.modules, "psutil", _fake([("C:\\", "NTFS", "rw,fixed", (used, total))], ram=(1, 16)))
        monkeypatch.setattr(sc.os, "name", "nt")
        out = sc._band_hw(str(tmp_path))
        assert "C: \x1b[%sm%d%%" % (_tone(pct), round(pct)) in out, (pct, out)


# ---- 띠 «push 완료 HH:MM» (2026-12-04 사용자 «push 했으면 표시 · 30분 뒤 사라지게») ----
def _reflog(path, entries):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join("0 1 u <u@x> %d +0900\t%s\n" % (ts, msg) for ts, msg in entries), encoding="utf-8")


def test_band_push_any_remote_and_window(tmp_path):
    import time as _t
    g = tmp_path / "repo" / ".git"
    now = 2_000_000_000
    _reflog(g / "logs" / "refs" / "remotes" / "origin" / "main", [(now - 5000, "update by push"), (now - 10, "fetch: fast-forward")])
    _reflog(g / "logs" / "refs" / "remotes" / "mirror" / "feature" / "x", [(now - 120, "update by push")])   # 다른 원격·중첩 브랜치
    out = sc._band_push(str(tmp_path / "repo" / "sub"), now=now)                                          # 하위 폴더에서도 위로 찾음
    assert out == "push 완료 %s" % _t.strftime("%H:%M", _t.localtime(now - 120))                         # fetch 는 push 아님
    later = sc._band_push(str(tmp_path / "repo"), now=now - 120 + sc._PUSH_SHOW_SEC + 1)
    assert later.startswith("push ") and "완료" not in later                                             # 30분 뒤엔 «완료» 대신 마지막 push 시각 (늘 보임)


def test_band_push_worktree_and_no_git(tmp_path):
    common = tmp_path / "main" / ".git"
    _reflog(common / "logs" / "refs" / "remotes" / "origin" / "main", [(1_000_000_100, "update by push")])
    wt = tmp_path / "wt"
    (common / "worktrees" / "wt").mkdir(parents=True)
    (common / "worktrees" / "wt" / "commondir").write_text("../..", encoding="utf-8")
    wt.mkdir()
    (wt / ".git").write_text("gitdir: %s" % (common / "worktrees" / "wt"), encoding="utf-8")            # .git 이 파일 = worktree
    assert sc._band_push(str(wt), now=1_000_000_160).startswith("push 완료 ")
    plain = tmp_path / "plain"
    plain.mkdir()
    if sc._git_common_dir(str(plain)) is None:                                                            # 임시 폴더 위에 저장소가 없는 PC
        assert sc._band_push(str(plain), now=1_000_000_160) == ""


def test_band_push_no_record_still_visible(tmp_path):
    """사용자 «무조건 나오게»: git 은 있는데 push 기록이 없으면 «push 기록 없음» (빈 값으로 숨기지 않음)."""
    (tmp_path / "r" / ".git" / "logs" / "refs" / "remotes" / "origin").mkdir(parents=True)
    assert sc._band_push(str(tmp_path / "r"), now=2_000_000_000) == "push 기록 없음"


def test_render_reads_saved_value_and_refreshes_in_background(tmp_path, monkeypatch):
    """렌더는 저장된 값만 읽는다 (psutil 측정은 백그라운드 --band-hw) · 갱신 주기 안 = 다시 띄우지 않음 · 지나면 백그라운드 1회."""
    import json
    import time
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    calls = []
    monkeypatch.setattr(sc, "_spawn_refresh", lambda script, argv=None: calls.append(argv))
    monkeypatch.setenv("BAND_HW_SEC", "20")
    assert sc._band_hw_cached(str(tmp_path)) == "" and len(calls) == 1      # 값 없음 = 빈 칸 + 측정 시작
    assert calls[0][-2:] == ["--band-hw", str(tmp_path)]
    st = tmp_path / ".claude" / "state" / "band-hw.json"
    st.write_text(json.dumps({"ts": time.time(), "hw": "CPU 1%"}), encoding="utf-8")
    assert sc._band_hw_cached(str(tmp_path)) == "CPU 1%" and len(calls) == 1  # 신선 = 재측정 없음
    st.write_text(json.dumps({"ts": time.time() - 21, "hw": "CPU 2%"}), encoding="utf-8")
    assert sc._band_hw_cached(str(tmp_path)) == "CPU 2%" and len(calls) == 2  # 오래됨 = 옛 값 표시 + 재측정


def test_worker_writes_measured_value(tmp_path, monkeypatch):
    import json
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(sc, "_band_hw", lambda cwd: "HW-" + cwd[-3:])
    assert sc._band_hw_worker(str(tmp_path)) == 0
    d = json.loads((tmp_path / ".claude" / "state" / "band-hw.json").read_text(encoding="utf-8"))
    assert d["hw"] == "HW-" + str(tmp_path)[-3:] and d["ts"] > 0


def test_worker_killed_while_measuring_leaves_no_temp_file(tmp_path):
    """12-28 결함 점검: 파일을 연 채 값을 재다가 끝나면 0바이트 임시 파일이 남았다 — 측정 중 강제 종료를 실제 프로세스로 확인."""
    import subprocess
    import sys
    from pathlib import Path
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    code = ("import sys, os; sys.path.insert(0, sys.argv[1]); import statusline_context as sc; "
            "sc._band_llm = lambda c, p: ('', 0); sc._band_hw = lambda c: os._exit(9); sc._band_hw_worker(sys.argv[2])")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(Path(sc.__file__).parent), str(tmp_path)], timeout=60, capture_output=True)
    assert (r.returncode, [p.name for p in st.iterdir()]) == (9, [])
