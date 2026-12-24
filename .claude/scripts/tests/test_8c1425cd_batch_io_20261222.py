"""R375 8c1425cd (N6 Batch I/O) 12-22 — Stop 원장 게이트의 git 호출 묶음 + 실패 단위·폴백·SQLite 트랜잭션 잠금/롤백.

실측(r824_t06 · 8c1425cd_dev): Stop 1회 git 19개 중 `ls-tree` 6개(contract_tests._gate_verified 5 · _gate_in_flight 1)와
`rev-parse HEAD` 6개(request-ledger._git_line_time) 가 같은 질문의 반복.
- 트리 여러 개 → `git cat-file --batch` 1개 프로세스로 트리 객체를 읽어 경로별 blob 확인 (실패 단위 = 트리·경로 1건)
- 묶음 프로세스 실패·시간 초과 → 종전 트리별 ls-tree 로 폴백 + `.claude/logs/batch-io-fallback.log` 기록 (조용한 폴백 X)
- HEAD 는 같은 프로세스 안에서 HEAD·ref·packed-refs 파일이 그대로면 1번만 묻는다 (커밋되면 다시 묻기)
- SQLite: 묶음 쓰기(state_db.tx) 는 잠금 때 기존 busy_timeout 대기를 그대로 쓰고, 중간 실패 = 롤백 (반쪽 기록 0)
운영 저장소·운영 DB 는 건드리지 않는다 (모두 tmp)."""
import base64
import importlib.util
import json
import os
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import orch_names as _orch_names  # noqa: E402  (12-23 3490ba71: DB 파일 이름은 명칭 변환기 정본)

SCRIPTS = Path(__file__).resolve().parents[1]
LIB = SCRIPTS / "lib"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ct = _load("ct_8c1425cd", LIB / "contract_tests.py")
REL, TEST = ".claude/scripts/widget_core.py", ".claude/scripts/tests/test_widget.py"


def _g(root, *a):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                          check=True, capture_output=True, text=True).stdout.strip()


def _repo(tmp_path, n_trees=3):
    """작업본 = 마지막 트리와 같은 내용. 트리 n개 (서로 다른 unrelated 파일 내용 → 트리 id 다름 · 수정 파일·시험은 같은 blob)."""
    (tmp_path / ".claude/scripts/tests").mkdir(parents=True)
    (tmp_path / REL).write_text("VALUE = 1\n", encoding="utf-8")
    (tmp_path / TEST).write_text("def test_one():\n    assert True\n", encoding="utf-8")
    _g(tmp_path, "init", "-q")
    trees = []
    for i in range(n_trees):
        (tmp_path / "unrelated.txt").write_text(f"{i}\n", encoding="utf-8")
        _g(tmp_path, "add", "-A")
        trees.append(_g(tmp_path, "write-tree"))
    return trees


def _gate_file(tmp_path, name, tree, status="pass"):
    z = base64.b64encode(zlib.compress(b"tests/test_widget.py::test_one\tpassed")).decode()
    st = tmp_path / ".claude/state"
    st.mkdir(parents=True, exist_ok=True)
    (st / name).write_text(json.dumps({"status": status, "tree": tree,
                                       "node_sets": {"complete": True, "missing": [], "executed_z": z}}), encoding="utf-8")


class _GitCount:
    """git 프로세스 수 (subprocess.run 도 내부에서 Popen 을 쓰므로 Popen 하나만 센다)."""

    def __init__(self, monkeypatch, fail_batch=None):
        self.argv = []
        real = subprocess.Popen
        outer = self

        class P(real):
            def __init__(self, args, *a, **k):
                if isinstance(args, (list, tuple)) and args and "git" in os.path.basename(str(args[0])).lower():
                    outer.argv.append([str(x) for x in args])
                    if fail_batch and "cat-file" in args:
                        args = fail_batch(args)
                super().__init__(args, *a, **k)
        monkeypatch.setattr(subprocess, "Popen", P)

    def subs(self):
        out = []
        for a in self.argv:
            it = iter(a[1:])
            for x in it:
                if x in ("-C", "-c"):
                    next(it, None)
                    continue
                out.append(x)
                break
        return out


def _log(tmp_path):
    p = tmp_path / ".claude/logs/batch-io-fallback.log"
    return p.read_text(encoding="utf-8") if p.is_file() else ""


# ── 1. 여러 게이트 트리 = git 묶음 1회 (HEAD 판: 트리마다 ls-tree → 1 + 트리 수) ──────────────────────
def test_gate_verified_many_trees_one_batch(tmp_path, monkeypatch):
    trees = _repo(tmp_path, 4)
    for i, tr in enumerate(trees):
        _gate_file(tmp_path, f"regression-gate.t{i}.json", tr)
    gc = _GitCount(monkeypatch)
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert gc.subs().count("ls-tree") == 0 and len(gc.argv) == 2, gc.subs()     # hash-object 1 + cat-file 1
    assert _log(tmp_path) == ""                                                  # 정상 경로 = 폴백 기록 없음


def test_gate_verified_single_tree_keeps_existing_path(tmp_path, monkeypatch):
    """기존 계약(test_gate_lookup_asks_git_only_for_wanted_paths): 트리 1개면 종전 ls-tree 1회 그대로 (묶어도 이득 없음)."""
    trees = _repo(tmp_path, 1)
    _gate_file(tmp_path, "regression-gate.x.json", trees[0])
    gc = _GitCount(monkeypatch)
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert gc.subs().count("ls-tree") == 1 and "cat-file" not in gc.subs()


# ── 2. 실패 단위 = 건: 없는 트리·다른 내용 트리가 섞여도 나머지는 정상 판정 ─────────────────────────────
def test_missing_tree_fails_only_that_item(tmp_path, monkeypatch):
    trees = _repo(tmp_path, 2)
    _gate_file(tmp_path, "regression-gate.a.json", "0" * 40)                     # 객체 없음 (gc 된 트리 등)
    _gate_file(tmp_path, "regression-gate.b.json", "not-a-tree id")              # 형식 틀림
    _gate_file(tmp_path, "regression-gate.c.json", trees[1])                     # 정상
    os.utime(tmp_path / ".claude/state/regression-gate.c.json", (1, 1))          # 가장 오래된 = 마지막 순서
    _GitCount(monkeypatch)
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert _log(tmp_path) == ""                                                  # 건 단위 실패는 폴백 아님


def test_tree_blobs_per_item_equivalence(tmp_path):
    """묶음 결과 = 트리별 ls-tree 결과 (경로 있음·없음·대소문자 다름·한글·공백 경로 · 없는 트리)."""
    (tmp_path / "a b").mkdir()
    (tmp_path / "a b/한글 파일.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / "Up.txt").write_text("u\n", encoding="utf-8")
    trees = _repo(tmp_path, 2)
    names = sorted([REL, TEST, "a b/한글 파일.txt", "up.txt", "Up.txt", "nope/x.py", "unrelated.txt"])
    got = ct._tree_blobs(tmp_path, [*trees, "f" * 40], names, "test")

    def ls(tr):
        r = subprocess.run(["git", "-C", str(tmp_path), "-c", "core.quotepath=off", "ls-tree", "-r", tr, "--", *names],
                           capture_output=True, text=True, encoding="utf-8")
        return {ln.split("\t", 1)[1]: ln.split()[2] for ln in r.stdout.splitlines() if "\t" in ln} if r.returncode == 0 else {}
    assert got == {tr: ls(tr) for tr in [*trees, "f" * 40]}
    assert got[trees[0]]["unrelated.txt"] != got[trees[1]]["unrelated.txt"] and got["f" * 40] == {}


# ── 3. 묶음 프로세스 실패·시간 초과 = 종전 트리별 경로 + 기록 (HEAD 판: 기록 없음) ───────────────────────
def test_batch_spawn_failure_falls_back_and_logs(tmp_path, monkeypatch):
    trees = _repo(tmp_path, 3)
    for i, tr in enumerate(trees):
        _gate_file(tmp_path, f"regression-gate.t{i}.json", tr)
    gc = _GitCount(monkeypatch, fail_batch=lambda a: [str(tmp_path / "no-such-git.exe")])
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert gc.subs().count("ls-tree") == 3                                       # 종전 경로로 같은 판정
    log = _log(tmp_path)
    assert "gate_verified" in log and "폴백" in log, log


def test_batch_timeout_falls_back_and_logs(tmp_path, monkeypatch):
    trees = _repo(tmp_path, 2)
    for i, tr in enumerate(trees):
        _gate_file(tmp_path, f"regression-gate.t{i}.json", tr)
    monkeypatch.setattr(ct, "BATCH_TIMEOUT_S", 1.0, raising=False)
    hang = [sys.executable, "-c", "import time; time.sleep(60)"]                 # 응답 없는 묶음 프로세스
    _GitCount(monkeypatch, fail_batch=lambda a: hang)
    t = time.monotonic()
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert time.monotonic() - t < 30                                             # 묶음은 시간 상한에서 끊김
    assert "시간 초과" in _log(tmp_path), _log(tmp_path)


def test_batch_bad_output_falls_back(tmp_path, monkeypatch):
    """묶음 응답 형식이 깨지면(다른 프로그램·손상) 결과를 믿지 않고 종전 경로."""
    trees = _repo(tmp_path, 2)
    for i, tr in enumerate(trees):
        _gate_file(tmp_path, f"regression-gate.t{i}.json", tr)
    junk = [sys.executable, "-c", "import sys\nfor l in sys.stdin: print('garbage', flush=True)"]
    _GitCount(monkeypatch, fail_batch=lambda a: junk)
    assert ct._gate_verified(tmp_path, {REL: [TEST]}) == {REL: {TEST}}
    assert "폴백" in _log(tmp_path)


# ── 4. 도는 중 게이트 트리 여러 개도 묶음 1회 (HEAD 판: 트리마다 ls-tree) ──────────────────────────────
def test_gate_in_flight_many_live_trees_one_batch(tmp_path, monkeypatch):
    pytest.importorskip("psutil")
    trees = _repo(tmp_path, 3)
    st = tmp_path / ".claude/state"
    st.mkdir(parents=True, exist_ok=True)
    now = time.time()
    for i, tr in enumerate(trees):
        (st / f"gate-isolated-{i}.running.json").write_text(json.dumps({"tree": tr, "pid": os.getpid(), "started": now}),
                                                             encoding="utf-8")
    gc = _GitCount(monkeypatch)
    assert ct._gate_in_flight(tmp_path, [REL, TEST], now) == {REL, TEST}
    assert gc.subs().count("ls-tree") == 0 and len(gc.argv) == 2, gc.subs()


# ── 5. HEAD 는 ref 상태가 같으면 1번만 · 커밋하면 다시 묻는다 (HEAD 판: 매번 rev-parse) ───────────────
@pytest.fixture()
def rl(tmp_path, monkeypatch):
    m = _load("rl_8c1425cd", SCRIPTS / "request-ledger.py")
    (tmp_path / ".ai-collab/reviews").mkdir(parents=True)
    (tmp_path / ".ai-collab/reports").mkdir(parents=True)
    (tmp_path / ".claude/state").mkdir(parents=True)
    (tmp_path / ".ai-collab/reviews/R375.md").write_text("- r1\n", encoding="utf-8")
    (tmp_path / ".ai-collab/reports/R375.md").write_text("- p1\n", encoding="utf-8")
    monkeypatch.setattr(m, "ROOT", tmp_path)
    return m


def test_line_time_head_asked_once_until_commit(rl, tmp_path, monkeypatch):
    _g(tmp_path, "init", "-q")
    _g(tmp_path, "add", "-A")
    _g(tmp_path, "commit", "-q", "-m", "c1")
    gc = _GitCount(monkeypatch)
    for _ in range(3):                                                           # Stop 1회 안의 dev_residual 3번 꼴
        f = rl._git_line_time("R375")
        assert f("review", 1) and f("report", 1)
    assert gc.subs().count("rev-parse") == 1, gc.subs()
    p = tmp_path / ".ai-collab/reviews/R375.md"
    p.write_text("- r1\n- r2\n", encoding="utf-8")
    _g(tmp_path, "commit", "-q", "-am", "c2")                                    # ref 파일이 바뀜 → 다시 묻기
    n0 = gc.subs().count("rev-parse")
    assert rl._git_line_time("R375")("review", 2)                                # 새 커밋의 줄 = 시각 있음 (낡은 HEAD 재사용 X)
    assert gc.subs().count("rev-parse") == n0 + 1


def test_line_time_failure_not_memoized(rl, tmp_path, monkeypatch):
    """git 저장소 아님 = 매번 실패 그대로 (실패를 기억해 재사용하지 않음 · 결과 None)."""
    gc = _GitCount(monkeypatch)
    for _ in range(2):
        assert rl._git_line_time("R375")("review", 1) is None
    assert gc.subs().count("rev-parse") == 2


# ── 6. SQLite 묶음 쓰기: 잠금 = 기존 busy_timeout 대기 재사용 · 중간 실패 = 롤백 (코드 변경 없음 · 계약 확인) ──
_MID_FAIL = r"""
import sys
sys.path.insert(0, sys.argv[1])
import state_db
with state_db.tx() as c:
    c.execute("CREATE TABLE IF NOT EXISTS b_t (n INTEGER)")
try:
    with state_db.tx() as c:
        for i in range(100):
            c.execute("INSERT INTO b_t VALUES (?)", (i,))
            if i == 57:
                raise RuntimeError("mid")
except RuntimeError:
    print("RAISED", flush=True)
"""

_HOLD = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import state_db
with state_db.tx() as c:
    c.execute("CREATE TABLE IF NOT EXISTS b_t (n INTEGER)")
with state_db.tx() as c:
    c.execute("INSERT INTO b_t VALUES (-1)")
    print("LOCKED", flush=True)
    time.sleep(float(sys.argv[2]))
"""

_BATCH = r"""
import sys, time, sqlite3
sys.path.insert(0, sys.argv[1])
import state_db
t = time.time()
try:
    with state_db.tx() as c:
        for i in range(200):
            c.execute("INSERT INTO b_t VALUES (?)", (i,))
    print(f"OK {time.time() - t:.2f}", flush=True)
except sqlite3.OperationalError as e:
    print(f"ERR {e} {time.time() - t:.2f}", flush=True)
"""


def _env(tmp_path):
    (tmp_path / ".claude/scripts").mkdir(parents=True, exist_ok=True)
    (tmp_path / ".claude/state").mkdir(parents=True, exist_ok=True)
    return {**os.environ, "ORCHESTRATION_ROOT": str(tmp_path), "PYTHONUTF8": "1"}


def _rows(tmp_path):
    import sqlite3
    c = sqlite3.connect(_orch_names.state_db_path(tmp_path))
    try:
        return sorted(r[0] for r in c.execute("SELECT n FROM b_t"))
    finally:
        c.close()


def test_sqlite_batch_mid_failure_rolls_back_everything(tmp_path):
    r = subprocess.run([sys.executable, "-c", _MID_FAIL, str(LIB)], env=_env(tmp_path), capture_output=True, text=True, timeout=60)
    assert "RAISED" in r.stdout, r.stderr
    assert _rows(tmp_path) == []                                                 # 58행 넣다 실패 → 0행 (부분 기록 없음)


def test_sqlite_batch_waits_on_lock_then_commits_all(tmp_path):
    env = _env(tmp_path)
    h = subprocess.Popen([sys.executable, "-c", _HOLD, str(LIB), "1.5"], env=env, stdout=subprocess.PIPE, text=True)
    assert h.stdout.readline().strip() == "LOCKED"
    w = subprocess.run([sys.executable, "-c", _BATCH, str(LIB)], env=env, capture_output=True, text=True, timeout=60)
    h.communicate(timeout=30)
    assert w.stdout.startswith("OK"), w.stdout + w.stderr                        # busy_timeout 안에 풀림 → 기다렸다 전부 기록
    assert _rows(tmp_path) == sorted([-1, *range(200)])


@pytest.mark.timing
def test_sqlite_batch_lock_past_busy_timeout_writes_nothing(tmp_path):
    env = _env(tmp_path)
    h = subprocess.Popen([sys.executable, "-c", _HOLD, str(LIB), "9"], env=env, stdout=subprocess.PIPE, text=True)
    assert h.stdout.readline().strip() == "LOCKED"
    w = subprocess.run([sys.executable, "-c", _BATCH, str(LIB)], env=env, capture_output=True, text=True, timeout=60)
    h.communicate(timeout=30)
    assert w.stdout.startswith("ERR") and "locked" in w.stdout, w.stdout + w.stderr
    assert _rows(tmp_path) == [-1]                                               # 잠금 실패한 묶음 200행 = 0행 · 잡고 있던 쪽만
