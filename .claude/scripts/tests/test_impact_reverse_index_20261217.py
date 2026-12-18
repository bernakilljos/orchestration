"""R824 2순위 (d3e67c3f) — 참조 지문 색인·역방향 조회·수집 설정 지문 키 (independent_verifier · contract_tests).

지키는 것: 색인은 가속 수단일 뿐 — 선택 결과(시험·전체 회귀 사유·근거)는 기존 판정과 같아야 한다.
역검증: 색인 판정을 일부러 망가뜨리면 (1) 기존 판정과의 대조 시험이 실제로 달라지고 (2) shadow 가 기존 결과로 되돌린다.
"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import contract_tests as ct  # noqa: E402
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402

KIT = Path(__file__).resolve().parents[3]
N = {"foo_mod", "foo-mod"}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.delenv("ORCA_IMPACT_INDEX", raising=False)
    iv._REF_FEATS.clear()
    iv._REF_STATS.clear()
    iv._COLLECT_CACHE.clear()
    yield
    iv._REF_FEATS.clear()
    iv._COLLECT_CACHE.clear()


def _git(cwd, *a):
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=cwd, check=True, capture_output=True)


def _w(root, rel, txt):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")
    return p


def _legacy(cwd, changed):
    os.environ["ORCA_IMPACT_INDEX"] = "0"
    try:
        return iv.impact_selection(cwd, changed)
    finally:
        del os.environ["ORCA_IMPACT_INDEX"]


def _both(cwd, changed):
    """(색인 결과, 기존 판정 결과) — 같아야 한다."""
    new = iv.impact_selection(cwd, changed)
    old = _legacy(cwd, changed)
    assert new == old, {"index": new, "legacy": old}
    return new


def _by_ref(sel):
    """참조 근거로 고른 시험만 (git 이력 «함께 수정됨» 근거는 내용과 무관하게 붙으므로 뺀다)."""
    return {t for t in sel["tests"] if not sel["why"][t].startswith("과거")}


# ── 1. 지문 판정 = 기존 판정 (_refs · _mentions) ─────────────────────────────────────────────
_SOURCES = [
    ("a.py", "import foo_mod\n"),
    ("a.py", "from lib.foo_mod import x\n"),
    ("a.py", "from lib import foo_mod\n"),
    ("a.py", "from . import *\nx = foo_mod.run()\n"),
    ("a.py", "x = obj.foo_mod\n"),
    ("a.py", "spec = load('.claude/scripts/foo-mod.py')\n"),
    ("a.py", "REG = [('a', 'foo_mod', 3)]\n"),
    ("a.py", "subprocess.run(['bash', 'hooks/foo-mod.sh'])\n"),
    ("a.py", "cmd = 'python foo-mod.py --x'\n"),
    ("a.py", "cmd = 'bash run foo-mod.sh now'\n"),
    ("a.py", "p = 'lib\\\\foo_mod.py'\n"),
    ("a.py", "p = f'{base}/foo_mod/{x}'\n"),
    ("a.py", "p = 'x' * 3 + 'foo_mod/'\n"),
    ("a.py", '"""foo-mod 와 같은 방식으로 처리한다."""\n'),
    ("a.py", "# foo_mod 를 쓴다\nx = 1\n"),
    ("a.py", "msg = 'foo_mod 결과를 확인하세요 (안내 문장)'\n"),
    ("a.py", "msg = 'see foo_mod.py for details'\n"),              # 빈칸 있고 경로 글자 없음 → 끝이 .py 도 아님
    ("a.py", "msg = 'details in foo_mod.py'\n"),                   # 끝이 .py → 참조
    ("a.py", "y = foo_module + 1\n"),
    ("a.py", "y = 'xfoo_mod.py'\n"),
    ("a.py", "y = '--foo_mod.py'\n"),
    ("a.py", "y = 'a/' + 'b' * 2100 + '/foo_mod.py'\n"),
    ("a.py", "y = '" + "b" * 2100 + " /foo_mod.py'\n"),            # 2000자 이상 · 끝이 .py → 명령·경로 조건으로 참조
    ("a.py", "y = '" + "b" * 2100 + " /foo_mod.x z'\n"),           # 2000자 이상 · 조건 밖 → 참조 아님
    ("a.py", "def (:\n foo_mod"),                                   # 문법 오류 → 글자 판정
    ("a.py", "def (:\n # foo_mod\n"),                               # 문법 오류 + 주석뿐
    ("a.py", "x = 1\x00\nfoo_mod\n"),                               # NUL → ValueError/SyntaxError → 글자 판정
    ("a.py", ""),
    ("a.sh", "bash foo-mod.sh\n"),
    ("a.sh", "# bash foo-mod.sh\necho hi\n"),
    ("a.sh", "echo ok  # foo_mod 참고\n"),
    ("a.sh", "echo 'a # b' foo_mod\n"),
    ("a.ps1", "& .\\foo_mod.ps1\r\n"),
    ("a.bat", "rem foo_mod\r\ncall foo-mod.bat\r\n"),
    ("a.js", "// foo_mod\nrequire('./foo_mod')\n"),
    ("a.ts", "import x from './my-foo_mod'\n"),
]
_NAMESETS = [N, {"foo_mod"}, {"foo-mod"}, {"run", "hooks"}, {"my file", "foo_mod"}, {"foo.mod"}, {"x" * 300}, set(),
             {"한글_모듈", "한글-모듈"}, {"b"}]


@pytest.mark.parametrize("names", _NAMESETS, ids=lambda n: "|".join(sorted(n))[:24] or "empty")
def test_feature_verdict_equals_legacy_verdict(names):
    for path, text in _SOURCES + [("k.py", "import 한글_모듈\n"), ("k.sh", "bash 한글-모듈.sh\n")]:
        assert iv._feat_refs(iv._ref_features(path, text), path, text, names) == iv._refs(path, text, names), (path, text, names)
        assert iv._feat_refs(iv._ref_features(path, text, True), path, text, names, raw=True) == iv._mentions(text, names), \
            ("raw", path, text, names)


def test_feature_verdict_equals_legacy_on_real_kit_files():
    """실제 kit 파일(큰 파일 포함)과 실제 이름으로 대조 — 합성 사례가 놓친 구문을 잡는다."""
    lib = KIT / ".claude" / "scripts" / "lib"
    files = sorted(lib.glob("*.py"))[:18] + sorted((KIT / ".claude" / "hooks").glob("*.sh"))[:8] + \
        sorted((KIT / "setup" / "modules").glob("*.bat"))[:4]
    assert len(files) >= 12                                       # 표본 하한 (0건 통과 방지)
    stems = ["state_db", "independent_verifier", "contract_tests", "route", "request-ledger", "tool-dispatch", "common",
             "gate-isolated", "repair_sandbox", "usage_offload", "install", "sync-plugins", "json", "subprocess"]
    checked = 0
    for f in files:
        text = f.read_text(encoding="utf-8", errors="replace")
        rel = f.relative_to(KIT).as_posix()
        feat, raw = iv._ref_features(rel, text), iv._ref_features(rel, text, True)
        for s in stems:
            v = iv._name_variants(s + ".py")
            assert iv._feat_refs(feat, rel, text, v) == iv._refs(rel, text, v), (rel, s)
            assert iv._feat_refs(raw, rel, text, v, raw=True) == iv._mentions(text, v), ("raw", rel, s)
            checked += 1
    assert checked >= 12 * len(stems)


# ── 2. 내용 해시 + 파서/판정 버전별 1회 ───────────────────────────────────────────────────────
def _count_parse(monkeypatch):
    calls = {"n": 0}
    real = ast.parse

    def parse(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    monkeypatch.setattr(ast, "parse", parse)
    return calls


def test_same_content_is_parsed_once_and_key_has_content_kind_version(monkeypatch):
    calls = _count_parse(monkeypatch)
    text = "import foo_mod\n"
    a = iv._ref_features("x/a.py", text)
    assert iv._ref_features("y/b.py", text) is a and calls["n"] == 1          # 같은 내용 = 경로가 달라도 1회 (동명·사본)
    assert iv._ref_features("x/a.py", text + "\n")[0] == "ast" and calls["n"] == 2   # 내용이 다르면 다시
    assert iv._ref_features("x/a.sh", text)[0] == "text" and calls["n"] == 2  # 같은 내용이라도 종류가 다르면 다른 지문
    assert iv._ref_features("x/a.py", text, True)[0] == "text"                # raw = 주석 포함 낱말
    monkeypatch.setattr(iv, "_REF_POLICY", "ref-test-next")
    assert iv._ref_features("x/a.py", text) is not a and calls["n"] == 3      # 판정 버전이 바뀌면 옛 지문을 쓰지 않는다
    (key,) = [k for k in iv._REF_FEATS if k[3] == "ref-test-next"]
    assert len(key[0]) == 64 and key[1] == "py" and key[2] == tuple(sys.version_info[:3])
    assert iv._REF_STATS["hit"] == 1 and iv._REF_STATS["miss"] == 5


def test_feature_cache_is_bounded(monkeypatch):
    monkeypatch.setattr(iv, "_REF_FEAT_MAX", 4)
    for i in range(11):
        assert iv._feat_refs(iv._ref_features("a.py", "import foo_mod\nx = %d\n" % i), "a.py", "", N) is True
    assert len(iv._REF_FEATS) <= 4 and iv._REF_STATS["evict"] >= 2


def test_same_size_and_mtime_edit_is_seen(tmp_path):
    """mtime/size 를 믿지 않는다 — 크기·수정 시각이 같아도 내용이 바뀌면 판정이 바뀐다."""
    r = _repo(tmp_path)
    f = r / "lib" / "caller_one.py"
    st = f.stat()
    assert "tests/test_caller.py" in _by_ref(_both(r, ["lib/core_util.py"]))
    old = f.read_text(encoding="utf-8")
    new = old.replace("core_util", "core_utiX")
    assert len(new.encode()) == len(old.encode())
    f.write_text(new, encoding="utf-8")
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))
    assert f.stat().st_size == st.st_size and f.stat().st_mtime_ns == st.st_mtime_ns
    sel = _both(r, ["lib/core_util.py"])
    assert "tests/test_caller.py" not in _by_ref(sel) and "tests/test_core.py" in _by_ref(sel)


# ── 3. 기존 선택과 같은 결과 (반례 묶음) ──────────────────────────────────────────────────────
def _repo(tmp_path, git=True):
    r = tmp_path / "r"
    _w(r, "pytest.ini", "[pytest]\ntestpaths = tests\npython_files = test_*.py\n")
    _w(r, "lib/core_util.py", "def f():\n    return 1\n")
    _w(r, "lib/caller_one.py", "from lib import core_util\n\ndef g():\n    return core_util.f()\n")
    _w(r, "lib/dyn_loader.py", "import importlib\nM = importlib.import_module('lib.' + 'core_util')\nREG = [('a', 'core_util', 1)]\n")
    _w(r, "lib/path_user.py", "import subprocess\nsubprocess.run(['python', 'lib/core_util.py'])\n")
    _w(r, "lib/broken_syntax.py", "def (:\n    core_util\n")
    _w(r, "lib/talker.py", '"""core_util 을 설명만 하는 문서 문자열."""\nmsg = "core_util 결과를 확인하세요"\n')
    _w(r, "tools/run-job.sh", "#!/bin/bash\n# core_util 주석\npython lib/caller_one.py\n")
    _w(r, "app/same_name.py", "x = 1\n")
    _w(r, "web/same_name.py", "y = 2\n")
    _w(r, "app/uses_same.py", "import same_name\n")
    _w(r, "tests/test_core.py", "from lib import core_util\n\ndef test_a():\n    assert core_util.f() == 1\n")
    _w(r, "tests/test_caller.py", "import caller_one  # 호출자 시험\n\ndef test_b():\n    assert 1\n")
    _w(r, "tests/test_job.py", "# run-job 을 돌려 본다\n\ndef test_c():\n    assert 1\n")
    _w(r, "tests/test_same.py", "import uses_same\n\ndef test_d():\n    assert 1\n")
    _w(r, "tests/test_unrelated.py", "def test_e():\n    assert 1\n")
    if git:
        init_repo(r, user=None)
        _git(r, "add", "-A")
        _git(r, "commit", "-qm", "base")
    return r


def test_reverse_lookup_changed_to_callers_to_tests(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    monkeypatch.setattr(iv, "_REF_INVERSE_AFTER", 0)                             # 첫 조회부터 역방향 색인 (기본은 조회가 쌓인 뒤)
    sel = _both(r, ["lib/core_util.py"])
    # 바뀐 파일 → 호출자(import · 동적 등록표 · 경로 문자열 · 문법 오류 파일의 글자 판정) → 관련 시험
    assert _by_ref(sel) == {"tests/test_core.py", "tests/test_caller.py", "tests/test_job.py"}, sel
    iv._REF_STATS.clear()
    idx = iv._RefIndex(r, ["lib/caller_one.py", "lib/dyn_loader.py", "lib/path_user.py", "lib/broken_syntax.py",
                           "lib/talker.py", "tools/run-job.sh", "app/same_name.py"])
    users = idx.users({"core_util"}, {"lib/core_util.py"})
    assert users == ["lib/caller_one.py", "lib/dyn_loader.py", "lib/path_user.py", "lib/broken_syntax.py"]   # 안내 문장·주석은 호출 아님
    assert users == [p for p in idx.corpus if iv._refs(p, idx.text(p), {"core_util"})]                        # 기존 판정과 같은 목록·순서
    assert idx.users({"caller_one"}, set()) == ["tools/run-job.sh"]
    assert idx.users({"my file"}, set()) == []                                                                # 낱말 꼴 아님 → 기존 판정으로
    assert iv._REF_STATS.get("inverse_build") == 1 and iv._REF_STATS.get("fallback", 0) >= 1                  # 역방향 색인은 1회만 구축


def test_added_deleted_renamed_files_match_legacy(tmp_path):
    r = _repo(tmp_path)
    _w(r, "lib/new_helper.py", "from lib import core_util\n")                         # 추가 (untracked)
    _w(r, "tests/test_new_helper.py", "import new_helper\n\ndef test_n():\n    assert 1\n")
    assert _both(r, ["lib/new_helper.py"])["full"]                                     # 추적 전 시험은 목록에 없음 → 범위 미정 → 전체
    _git(r, "add", "lib/new_helper.py", "tests/test_new_helper.py")                    # staged
    assert "tests/test_new_helper.py" in _both(r, ["lib/new_helper.py"])["tests"]
    (r / "lib" / "caller_one.py").unlink()                                             # 삭제 (unstaged) — 목록엔 있고 읽기는 실패
    sel = _both(r, ["lib/caller_one.py", "lib/core_util.py"])
    assert "tests/test_caller.py" in sel["tests"] and "tests/test_core.py" in sel["tests"]
    _git(r, "mv", "lib/path_user.py", "lib/path_runner.py")                            # 이름 변경 (staged)
    sel = _both(r, ["lib/path_user.py", "lib/path_runner.py", "lib/core_util.py"])
    assert "tests/test_core.py" in sel["tests"]


def test_staged_unstaged_mixed_reads_worktree_content(tmp_path):
    r = _repo(tmp_path)
    _w(r, "lib/talker.py", "import core_util\n")                 # staged: 참조 생김
    _git(r, "add", "lib/talker.py")
    _w(r, "tests/test_talker.py", "import talker\n\ndef test_t():\n    assert 1\n")
    _git(r, "add", "tests/test_talker.py")
    assert "tests/test_talker.py" in _by_ref(_both(r, ["lib/core_util.py"]))
    _w(r, "lib/talker.py", "x = 1\n")                             # unstaged: 참조 사라짐 (작업본 내용이 기준)
    assert "tests/test_talker.py" not in _by_ref(_both(r, ["lib/core_util.py"]))


def test_same_basename_in_two_folders_matches_legacy(tmp_path):
    r = _repo(tmp_path)
    a, b = _both(r, ["app/same_name.py"]), _both(r, ["web/same_name.py"])
    assert "tests/test_same.py" in _by_ref(a) and a["tests"] == b["tests"]     # 이름 기반 — 동명 파일은 보수적으로 같은 후보


def test_unreadable_file_and_non_git_match_legacy(tmp_path, monkeypatch):
    r = _repo(tmp_path, git=False)                                             # Git 아님 → 폴더를 훑는 목록
    sel = _both(r, ["lib/core_util.py"])
    assert "tests/test_core.py" in sel["tests"] and "tests/test_caller.py" in sel["tests"]
    real = Path.read_text

    def read_text(self, *a, **k):
        if self.name in ("caller_one.py", "test_core.py"):
            raise PermissionError("읽기 실패 (시험)")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    sel = _both(r, ["lib/core_util.py"])                                       # 읽기 실패 = 참조 근거 없음 (기존과 같은 결과 · 예외 X)
    assert "tests/test_core.py" not in sel["tests"] and "tests/test_caller.py" not in sel["tests"]


def test_full_regression_reasons_are_unchanged(tmp_path):
    r = _repo(tmp_path)
    for i in range(9):
        _w(r, "lib/user_%02d.py" % i, "import core_util\n")
    _w(r, "lib/db.py", "x = 1\n")
    _w(r, "lib/lonely_mod.py", "x = 1\n")
    _git(r, "add", "-A")
    assert "공통 모듈" in _both(r, ["lib/core_util.py"])["full"]
    assert "tests/test_core.py" in _both(r, ["lib/core_util.py"])["tests"]      # 전체 회귀여도 직접 참조 시험은 먼저 돌릴 목록에
    assert "이름이 짧아" in _both(r, ["lib/db.py"])["full"]
    assert "전체 회귀" in _both(r, ["lib/lonely_mod.py"])["full"]
    assert _both(r, ["tests/conftest.py"])["full"] and _both(r, ["docs/x.md"]) == {"tests": [], "full": None, "why": {}}
    assert "대량" in _both(r, ["lib/user_%02d.py" % (i % 9) if i < 9 else "lib/gen_%03d.py" % i for i in range(45)])["full"]


def test_reverse_index_is_built_only_after_enough_lookups_with_same_answers(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    corpus = ["lib/caller_one.py", "lib/dyn_loader.py", "lib/path_user.py", "lib/broken_syntax.py", "lib/talker.py",
              "tools/run-job.sh", "app/same_name.py", "app/uses_same.py"]
    monkeypatch.setattr(iv, "_REF_INVERSE_AFTER", 3)
    idx, queries = iv._RefIndex(r, corpus), [{"core_util"}, {"caller_one"}, {"same_name"}, {"core_util"}, {"run-job", "run_job"}, {"nothing_here"}]
    got = []
    for i, q in enumerate(queries):
        got.append(idx.users(q, set()))
        assert (idx._inv is not None) == (i >= 3)                                # 4번째 조회부터 색인
    assert got == [[p for p in corpus if iv._refs(p, idx.text(p), q)] for q in queries]   # 훑기·색인 어느 쪽이든 기존 판정과 같음
    assert got[0] == got[3] and got[2] == ["app/uses_same.py"] and got[5] == []
    assert iv._REF_STATS["inverse_build"] == 1


# ── 4. 역검증 — 색인이 틀리면 드러나고, 기존 결과로 돌아간다 ─────────────────────────────────
def test_broken_index_is_detected_and_shadow_returns_legacy(tmp_path, monkeypatch):
    r = _repo(tmp_path, git=False)
    good = _both(r, ["lib/core_util.py"])
    monkeypatch.setattr(iv, "_feat_refs", lambda *a, **k: False)               # 색인 판정을 일부러 망가뜨림 (전부 «참조 아님»)
    broken = iv.impact_selection(r, ["lib/core_util.py"])
    assert broken != good and set(good["tests"]) - set(broken["tests"])        # 대조 시험이 실제로 누락을 본다
    with pytest.raises(AssertionError):
        _both(r, ["lib/core_util.py"])
    monkeypatch.setenv("ORCA_IMPACT_INDEX", "shadow")
    out = iv.impact_selection(r, ["lib/core_util.py"])
    mis = out.pop("index_mismatch")
    assert out == good and mis["tests_only_legacy"] and not mis["tests_only_index"]
    assert iv._REF_STATS["shadow_mismatch"] == 1


def test_shadow_same_and_legacy_switch_and_exception_fallback(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    good = _legacy(r, ["lib/core_util.py"])
    assert iv._REF_STATS.get("miss", 0) == 0                                    # 기존 경로는 색인을 건드리지 않는다
    monkeypatch.setenv("ORCA_IMPACT_INDEX", "shadow")
    assert iv.impact_selection(r, ["lib/core_util.py"]) == good and iv._REF_STATS["shadow_same"] == 1
    monkeypatch.delenv("ORCA_IMPACT_INDEX")

    def boom(*a, **k):
        raise RuntimeError("색인 고장 (시험)")
    monkeypatch.setattr(iv, "_ref_features", boom)
    assert iv.impact_selection(r, ["lib/core_util.py"]) == good and iv._REF_STATS["index_error"] == 1


def test_second_call_reuses_features_without_reparsing(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    calls = _count_parse(monkeypatch)
    first = iv.impact_selection(r, ["lib/core_util.py"])
    cold = calls["n"]
    assert cold >= 5                                                            # 코드 파일마다 1회 (표본 하한)
    assert iv.impact_selection(r, ["lib/core_util.py"]) == first and calls["n"] == cold     # 온: 다시 파싱 0
    _w(r, "lib/caller_one.py", "from lib import core_util\nz = 3\n")             # 증분: 바뀐 1개만 다시
    iv.impact_selection(r, ["lib/core_util.py"])
    assert calls["n"] == cold + 1
    calls["n"] = 0
    _legacy(r, ["lib/core_util.py"])
    assert calls["n"] > cold                                                    # 기존 경로는 (바뀐 파일·호출자) × 코드 파일마다 다시 파싱


# ── 5. 수집 설정 캐시 — cwd 만 키로 쓰던 stale 재현과 보완 ────────────────────────────────────
def _collect_repo(tmp_path):
    r = tmp_path / "c"
    _w(r, "pytest.ini", "[pytest]\ntestpaths = tests\npython_files = test_*.py\n")
    _w(r, "tests/test_ok.py", "def test_a():\n    assert 1\n")
    _w(r, "tests/check_other.py", "def test_b():\n    assert 1\n")
    _w(r, "spec/test_far.py", "def test_c():\n    assert 1\n")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    return r


def test_collect_rules_follow_pytest_ini_change_in_same_process(tmp_path):
    r = _collect_repo(tmp_path)
    assert iv._collectable(r, "tests/test_ok.py") and not iv._collectable(r, "tests/check_other.py")
    assert not iv._collectable(r, "spec/test_far.py")
    (k1,) = list(iv._COLLECT_CACHE)
    _w(r, "pytest.ini", "[pytest]\ntestpaths = tests spec\npython_files = check_*.py test_*.py\n")   # 캐시를 비우지 않고 설정만 바꿈
    assert iv._collectable(r, "tests/check_other.py") and iv._collectable(r, "spec/test_far.py")
    k2 = [k for k in iv._COLLECT_CACHE if k != k1][0]
    assert k1[0] == k2[0] == str(r) and k1[1] != k2[1]                          # 같은 cwd · 다른 지문
    # 역검증: 종전처럼 cwd 만으로 찾으면(= 새 지문에 옛 값을 돌려주면) 옛 범위가 나온다 → 이 시험이 그 결함을 실제로 가른다
    iv._COLLECT_CACHE[k2] = iv._COLLECT_CACHE[k1]
    assert not iv._collectable(r, "tests/check_other.py") and not iv._collectable(r, "spec/test_far.py")


def test_collect_rules_follow_test_file_list_change(tmp_path):
    r = tmp_path / "n"
    _w(r, "a/test_one.py", "def test_a():\n    assert 1\n")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    assert iv._collectable(r, "a/test_one.py") and not iv._collectable(r, "b/test_two.py")   # 설정 없음 → 시험 파일 폴더
    _w(r, "b/test_two.py", "def test_b():\n    assert 1\n")
    _git(r, "add", "-A")
    assert iv._collectable(r, "b/test_two.py")                                  # 시험 파일 목록이 바뀌면 다시 계산
    sel = iv.impact_selection(r, ["b/test_two.py"])
    assert sel["tests"] == ["b/test_two.py"]


def test_collect_cache_is_bounded(tmp_path, monkeypatch):
    r = _collect_repo(tmp_path)
    monkeypatch.setattr(iv, "_COLLECT_CACHE_MAX", 3)
    for i in range(8):
        _w(r, "pytest.ini", "[pytest]\ntestpaths = tests\npython_files = test_*.py v%d_*.py\n" % i)
        assert iv._collectable(r, "tests/test_ok.py")
    assert len(iv._COLLECT_CACHE) <= 3


# ── 6. 계약 시험 조회 (contract_tests) ───────────────────────────────────────────────────────
def _ct_repo(tmp_path):
    t = tmp_path / ".claude" / "scripts" / "tests"
    _w(tmp_path, ".claude/scripts/tests/conftest.py", 'collect_ignore = ["test_skipme.py"]\n')
    _w(tmp_path, ".claude/scripts/tests/test_uses.py", "import my_tool\n")
    _w(tmp_path, ".claude/scripts/tests/test_dash.py", "# my-tool 을 돌린다\n")
    _w(tmp_path, ".claude/scripts/tests/test_near.py", "import my_tool_extra\nx = 'xmy_tool'\n")
    _w(tmp_path, ".claude/scripts/tests/test_skipme.py", "import my_tool\n")
    _w(tmp_path, ".claude/scripts/tests/sub/test_deep.py", "run('my_tool.py')\n")
    _w(tmp_path, "tests/test_root.py", "import my_tool\n")
    return t


def test_contract_tests_parse_conftest_once_per_folder_and_same_result(tmp_path, monkeypatch):
    _ct_repo(tmp_path)
    calls = _count_parse(monkeypatch)
    want = [".claude/scripts/tests/sub/test_deep.py", ".claude/scripts/tests/test_dash.py",
            ".claude/scripts/tests/test_uses.py", "tests/test_root.py"]
    assert ct.contract_tests_for(tmp_path, ".claude/scripts/my_tool.py") == want     # 수집 제외·비슷한 이름은 빠짐
    assert calls["n"] == 1                                                            # conftest 는 폴더당 1회 (종전: 시험 파일마다)
    assert ct.contract_tests_for(tmp_path, ".claude/scripts/my-tool.sh") == want
    assert ct.contract_tests_for(tmp_path, ".claude/scripts/db.py") == []
    assert ct.contract_tests_for(tmp_path, "tests/test_root.py") == ["tests/test_root.py"]


def test_contract_tests_snapshot_reads_once_and_is_not_kept(tmp_path, monkeypatch):
    _ct_repo(tmp_path)
    reads = {"n": 0}
    real = Path.read_text

    def read_text(self, *a, **k):
        reads["n"] += self.name.startswith("test_")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    snap: dict = {}
    a = ct.contract_tests_for(tmp_path, ".claude/scripts/my_tool.py", snap)
    n1 = reads["n"]
    assert n1 == 5 and ct.contract_tests_for(tmp_path, ".claude/scripts/other_tool.py", snap) == [] and reads["n"] == n1
    _w(tmp_path, ".claude/scripts/tests/test_uses.py", "x = 1\n")                     # snap 없이 부르면 늘 새로 읽는다 (오래된 본문 X)
    b = ct.contract_tests_for(tmp_path, ".claude/scripts/my_tool.py")
    assert ".claude/scripts/tests/test_uses.py" in a and ".claude/scripts/tests/test_uses.py" not in b and reads["n"] > n1


def test_contract_tests_unreadable_test_is_skipped(tmp_path, monkeypatch):
    _ct_repo(tmp_path)
    real = Path.read_text

    def read_text(self, *a, **k):
        if self.name == "test_uses.py":
            raise PermissionError("읽기 실패 (시험)")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    got = ct.contract_tests_for(tmp_path, ".claude/scripts/my_tool.py")
    assert ".claude/scripts/tests/test_uses.py" not in got and "tests/test_root.py" in got


# ── R375 aaa60d14: 불확실하면 보수 판정 (색인·기존 경로 같은 규칙) ─────────────────────────────
def test_aaa60d14_unreadable_reference_file_forces_full(tmp_path, monkeypatch):
    r = _repo(tmp_path, git=False)
    real = Path.read_text

    def read_text(self, *a, **k):
        if self.name == "caller_one.py":
            raise PermissionError("읽기 실패 (시험)")
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    sel = _both(r, ["lib/core_util.py"])                       # 종전: full None → 읽지 못한 호출자의 시험이 조용히 빠짐
    assert sel["full"] and "읽기 실패" in sel["full"] and "caller_one.py" in sel["full"]
    assert "tests/test_core.py" in sel["tests"]                 # 직접 참조 시험은 그대로 먼저


@pytest.mark.parametrize("dep", ["requirements.txt", "requirements-dev.txt", "pyproject.toml", "sub/package.json", "poetry.lock"])
def test_aaa60d14_dependency_only_change_is_full(tmp_path, dep):
    r = _repo(tmp_path)
    sel = _both(r, [dep])                                      # 종전: tests [] · full None = 게이트가 시험 0개
    assert sel["full"] and "의존성" in sel["full"]


def test_aaa60d14_doc_only_change_stays_empty(tmp_path):
    r = _repo(tmp_path)
    assert _both(r, ["docs/x.md"]) == {"tests": [], "full": None, "why": {}}     # 과잉 보수 X (기존 계약)
