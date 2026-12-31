"""R375 128b0e41 병목 5 (12-15 부록 C): 판정 대기 조회가 후보마다 검토 파일 전 이력을 git log -G 로 다시 검색(1.15초/후보).
HEAD 별 결과 기억 + 조상이면 뒤 범위만 검색 — 최신성(새 판정 감지)·리셋·조회 실패(-1) 의미는 그대로인지 확인한다.
운영 저장소·state 는 건드리지 않는다 (임시 저장소 · ROOT 주입)."""
import importlib.util
import subprocess as sp
from pathlib import Path

import pytest

LEDGER_PY = Path(__file__).resolve().parents[1] / "request-ledger.py"
KEY = "abcd1234ffff0000"


@pytest.fixture
def rl():
    spec = importlib.util.spec_from_file_location("rl_ts_cache", LEDGER_PY)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / ".ai-collab" / "reviews").mkdir(parents=True)
    (repo / ".claude" / "state").mkdir(parents=True)
    g = lambda *a: sp.run(["git", "-C", str(repo), *a], capture_output=True, text=True, check=True)  # noqa: E731
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    f = repo / ".ai-collab" / "reviews" / "R9.md"
    f.write_text("메모: abcd1234 참고만\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".claude/state/\n", encoding="utf-8")
    g("add", ".")
    g("commit", "-q", "-m", "mention")
    return repo, g, f


def _count_pickaxe(rl, monkeypatch):
    calls = []
    real = sp.run

    def spy(cmd, *a, **k):
        if isinstance(cmd, list) and "log" in cmd and "-G" in cmd:
            calls.append([c for c in cmd if ".." in c])
        return real(cmd, *a, **k)
    monkeypatch.setattr(sp, "run", spy)
    return calls


def test_same_head_reuses_without_history_search(rl, tmp_path, monkeypatch):
    """같은 HEAD 로 다시 물으면 -G 전 이력 검색을 다시 하지 않는다 (종전: 매번 1회)."""
    repo, g, f = _repo(tmp_path)
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 changes_requested: 보완\n", encoding="utf-8")
    g("commit", "-qam", "verdict")
    rl.ROOT = repo
    calls = _count_pickaxe(rl, monkeypatch)
    a = rl._review_commit_ts("R9", KEY)
    b = rl._review_commit_ts("R9", KEY)
    assert a > 0 and a == b
    assert len(calls) == 1                         # 두 번째는 캐시


def test_new_verdict_after_cache_detected_by_range(rl, tmp_path, monkeypatch):
    """캐시 뒤에 새 판정 커밋이 오면 범위(옛 HEAD..HEAD)만 검색해 새 시각을 돌려준다 (최신성)."""
    repo, g, f = _repo(tmp_path)
    rl.ROOT = repo
    assert rl._review_commit_ts("R9", KEY) == 0     # 언급만 = 판정 없음 → 0 을 기억
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 approved\n", encoding="utf-8")
    g("commit", "-qam", "verdict", "--date", "2030-01-01T00:00:00")
    calls = _count_pickaxe(rl, monkeypatch)
    ts = rl._review_commit_ts("R9", KEY)
    assert ts > 0
    assert len(calls) == 1 and calls[0], "조상 HEAD 가 있으면 범위 검색이어야 함"


def test_reset_to_non_ancestor_recomputes_full(rl, tmp_path):
    """기억한 HEAD 가 지금 HEAD 의 조상이 아니면(리셋·다른 브랜치) 전체 다시 검색 — 사라진 판정을 남기지 않는다."""
    repo, g, f = _repo(tmp_path)
    base = g("rev-parse", "HEAD").stdout.strip()
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 rejected\n", encoding="utf-8")
    g("commit", "-qam", "verdict")
    rl.ROOT = repo
    assert rl._review_commit_ts("R9", KEY) > 0
    g("reset", "-q", "--hard", base)
    assert rl._review_commit_ts("R9", KEY) == 0


def test_git_failure_is_unknown_even_with_cache(rl, tmp_path):
    """캐시가 있어도 git 조회 실패 = -1 (UNKNOWN) — 캐시로 승인·판정 상태를 대신하지 않는다."""
    repo, g, f = _repo(tmp_path)
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 accepted\n", encoding="utf-8")
    g("commit", "-qam", "verdict")
    rl.ROOT = repo
    assert rl._review_commit_ts("R9", KEY) > 0
    (repo / ".git").rename(repo / ".git-off")
    assert rl._review_commit_ts("R9", KEY) == -1


def test_corrupt_cache_file_falls_back(rl, tmp_path):
    """캐시 파일 손상 = 없는 것으로 보고 다시 계산."""
    repo, g, f = _repo(tmp_path)
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 partial\n", encoding="utf-8")
    g("commit", "-qam", "verdict")
    rl.ROOT = repo
    (repo / ".claude" / "state" / "review-ts-cache.json").write_text("{깨짐", encoding="utf-8")
    assert rl._review_commit_ts("R9", KEY) > 0


def test_review_wait_shares_head_checks_across_candidates(rl, monkeypatch):
    """12-17 Stop 지연: 커밋 직후 후보마다 HEAD·조상 확인을 되풀이하지 않는다 · 단독 호출은 매번 새로 확인한다."""
    import subprocess
    import types
    keys = [f"{i:08d}aaaabbbb" for i in range(6)]
    calls, old, new = [], "a" * 40, "b" * 40
    cache = {f"{rl.ROOT}|R9|{k[:8]}": {"head": old, "ts": 5.0} for k in keys}

    def fake(args, **_):
        a = args[3:]
        calls.append(a[0])
        return types.SimpleNamespace(returncode=0, stdout=new + "\n" if a[0] == "rev-parse" else "")
    monkeypatch.setattr(subprocess, "run", fake)
    monkeypatch.setattr(rl, "_review_ts_cache_read", lambda: cache)
    monkeypatch.setattr(rl, "_review_ts_cache_write", lambda c: None)
    events = [{"cid": f"R9@{k}", "event": "end", "result": "done", "at": "2026-12-17T00:00:00+00:00"} for k in keys]
    assert rl.dispatch_review_wait(events) == {e["cid"] for e in events}
    assert calls == ["rev-parse", "merge-base", "log"]              # 후보 6개여도 질문은 각 1번
    assert all(v == {"head": new, "ts": 5.0} for v in cache.values()) and rl._REVIEW_TS_MEMO is None
    calls.clear()
    rl._review_commit_ts("R9", keys[0])
    rl._review_commit_ts("R9", keys[0])
    assert calls == ["rev-parse", "rev-parse"]


def test_range_diff_read_once_for_many_candidates_same_answer_20261222(rl, tmp_path, monkeypatch):
    """12-22 Stop TIMEOUT 실측: 검토 파일이 바뀐 범위에서 후보마다 -G 로 같은 diff 를 다시 뽑음(18개) → 범위 diff 1회 + 후보별 대조.
    답은 -G 전체 검색과 같아야 한다 (판정 줄이 바뀐 후보만 새 시각 · 언급만/다른 후보는 이전 시각 유지)."""
    repo, g, f = _repo(tmp_path)
    keys = [f"{i:08x}ffff0000" for i in range(1, 9)]
    f.write_text(f.read_text(encoding="utf-8") + "".join(f"- {k[:8]} partial: 1차\n" for k in keys), encoding="utf-8")
    g("commit", "-qam", "v1")
    rl.ROOT = repo
    first = {k: rl._review_commit_ts("R9", k) for k in keys}          # 캐시 채움 (HEAD v1)
    import time as _t
    _t.sleep(1.1)                                                     # 커밋 시각 초 단위 구분
    f.write_text(f.read_text(encoding="utf-8") + f"- {keys[2][:8]} approved: 2차\n- 메모 {keys[5][:8]} 언급만\n", encoding="utf-8")
    g("commit", "-qam", "v2")
    calls = _count_pickaxe(rl, monkeypatch)
    rl._REVIEW_TS_MEMO = {}
    try:
        got = {k: rl._review_commit_ts("R9", k) for k in keys}
    finally:
        rl._REVIEW_TS_MEMO = None
    assert calls == []                                               # 후보별 -G 없음 (범위 diff 1회)
    assert got[keys[2]] > first[keys[2]]                             # 판정 줄이 바뀐 후보만 새 시각
    assert all(got[k] == first[k] for k in keys if k != keys[2])     # 언급만(keys[5])·다른 후보 = 이전 시각
    (repo / ".claude" / "state" / "review-ts-cache.json").unlink()
    full = {k: rl._review_commit_ts("R9", k) for k in keys}          # 캐시 없이 -G 전체 검색과 같은 답
    assert full == got


def _diverge(g, f, upstream="", mine=""):
    """기준 커밋에서 갈라져: 원격 쪽 커밋 1개 · 내 쪽 커밋 1개(캐시는 여기서 만든다). 돌려준 함수를 부르면 내 커밋을 원격 위로 옮긴다(rebase)."""
    base = g("rev-parse", "HEAD").stdout.strip()
    other = f.parents[2] / "code.txt"
    g("checkout", "-q", "-b", "up")
    f.write_text(f.read_text(encoding="utf-8") + (upstream or "잡담\n"), encoding="utf-8")
    g("commit", "-qam", "upstream", "--date", "2030-01-01T00:00:00")
    g("checkout", "-q", "-b", "mine", base)
    other.write_text("x", encoding="utf-8")
    if mine:
        f.write_text(f.read_text(encoding="utf-8") + mine, encoding="utf-8")
    g("add", ".")
    g("commit", "-qm", "mine")
    return lambda: g("rebase", "-q", "-X", "ours", "up")


@pytest.mark.parametrize("upstream", ["", "2. abcd1234 approved\n"])
def test_rebase_continues_from_fork_without_full_search(rl, tmp_path, monkeypatch, upstream):
    """12-31 Stop TIMEOUT: push 전 rebase 뒤 전체 이력을 다시 찾지 않고, 답은 전체 검색과 같다."""
    repo, g, f = _repo(tmp_path)
    f.write_text(f.read_text(encoding="utf-8") + "1. abcd1234 changes_requested\n", encoding="utf-8")
    g("commit", "-qam", "verdict", "--date", "2020-01-01T00:00:00")
    rl.ROOT = repo
    rebase = _diverge(g, f, upstream)
    before = rl._review_commit_ts("R9", KEY)
    assert before > 0
    rebase()
    calls = _count_pickaxe(rl, monkeypatch)
    got = rl._review_commit_ts("R9", KEY)
    assert calls and all(calls), "범위 없는 전체 검색을 함"
    (repo / ".claude/state/review-ts-cache.json").unlink()
    assert got == rl._review_commit_ts("R9", KEY)                               # 저장값 없이 전체 검색한 답


def test_rebase_after_own_review_edit_recomputes_full(rl, tmp_path, monkeypatch):
    """갈라진 뒤 내 쪽에서 검토 파일을 바꿨으면 저장값을 이어 쓰지 않는다."""
    repo, g, f = _repo(tmp_path)
    rl.ROOT = repo
    old = _diverge(g, f, mine="3. abcd1234 rejected\n")
    assert rl._review_commit_ts("R9", KEY) > 0
    del old
    g("checkout", "-q", "up")                                                   # 내 판정 커밋이 이력에서 사라짐
    calls = _count_pickaxe(rl, monkeypatch)
    assert rl._review_commit_ts("R9", KEY) == 0
    assert calls == [[]]
