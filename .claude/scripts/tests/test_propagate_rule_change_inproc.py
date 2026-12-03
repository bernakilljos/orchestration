"""R375 41차 추가 지시(속도/CPU) — propagate-rule-change 를 bash 위임에서 프로세스 안 검색으로 옮긴 것의 계약 시험.

실측 근거(2026-11-30): guide.txt·CLAUDE.md 편집 1회 post 전체 중앙값 1.1~2.1초 → 0.25~0.52초 (교대 2회·각 7표본).
격리: 프로젝트·HOME 모두 tmp_path.
"""
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[3]
HOOKS = KIT / ".claude" / "hooks"


def _load():
    sys.path.insert(0, str(HOOKS / "prompt"))
    spec = importlib.util.spec_from_file_location("prc_inproc", HOOKS / "tool" / "propagate_rule_change.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    import _common
    return m, _common


@pytest.fixture
def proj(tmp_path, monkeypatch):
    p = tmp_path / "프로젝트 폴더"
    (p / "plugins").mkdir(parents=True)
    (p / ".claude" / "rules").mkdir(parents=True)
    (p / "setup" / "templates" / "deep").mkdir(parents=True)
    (p / "CLAUDE.md").write_text("참조: foo 규칙\n", encoding="utf-8")
    (p / "guide.txt").write_text("guide.txt 자기 이름 · foo 언급\n", encoding="utf-8")
    (p / ".claude" / "rules" / "foo.md").write_text("# foo 본문\n", encoding="utf-8")
    (p / ".claude" / "rules" / "bar.md").write_text("[[foo]] 참조\n", encoding="utf-8")
    (p / ".claude" / "rules" / "baz.md").write_text("무관\n", encoding="utf-8")
    (p / "setup" / "templates" / "deep" / "t.txt").write_text("foo 배포\n", encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(p))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("TOOL_INPUT", raising=False)
    return p


def _ctx(common, file_path):
    raw = json.dumps({"tool_name": "Edit", "tool_input": {"file_path": str(file_path)}})
    return common.Ctx(raw)


def test_rule_edit_windows_path_is_handled_in_process_and_excludes_self(proj):
    m, common = _load()
    r = m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md"))
    assert isinstance(r, common.Result), "bash 위임(Spawn) 없이 프로세스 안에서 판정"
    ctx = json.loads(r.out)["hookSpecificOutput"]["additionalContext"]
    assert "[foo]" in ctx and "CLAUDE.md" in ctx and "bar.md" in ctx and "setup/templates/" in ctx
    assert "foo.md" not in ctx.split("참조:", 1)[1].split("※")[0]          # 편집한 파일 자신 제외
    assert "baz.md" not in ctx
    log = (proj / ".claude" / "logs" / "propagate.log").read_text(encoding="utf-8")
    assert "matches=" in log


def test_guide_edit_does_not_list_itself(proj):
    m, common = _load()
    r = m.run(_ctx(common, proj / "guide.txt"))
    assert r is None or "  - guide.txt" not in json.loads(r.out)["hookSpecificOutput"]["additionalContext"]


def test_non_target_file_passes_without_work(proj):
    m, common = _load()
    assert m.run(_ctx(common, proj / "src.py")) is None
    assert not (proj / ".claude" / "logs" / "propagate.log").exists()


def test_no_plugins_guard(proj):
    m, common = _load()
    os.rmdir(proj / "plugins")
    assert m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md")) is None


def test_same_references_as_original_bash_script(proj):
    """원본 스크립트(보존)와 같은 위치를 찾는다 — 차이는 의도한 자기 제외뿐 (원본은 POSIX 경로일 때만 룰 글롭에 맞음)."""
    import shutil
    if not shutil.which("bash"):
        pytest.skip("bash 없음")
    m, common = _load()
    fp = (proj / ".claude" / "rules" / "foo.md").as_posix()
    new = json.loads(m.run(_ctx(common, fp)).out)["hookSpecificOutput"]["additionalContext"]
    inp = json.dumps({"tool_input": {"file_path": fp}})
    # R375 개선 26: ["bash", …] 는 Windows(독립 CI) 에서 System32 WSL 실행기가 먼저 잡혀 UTF-16 안내문이 나왔다 → 공용 bash_exe()
    old = subprocess.run([common.bash_exe(), str(HOOKS / "propagate-rule-change.sh")], input=inp, capture_output=True, text=True,
                         encoding="utf-8", env={**os.environ}, timeout=60).stdout
    assert old.strip(), "원본 스크립트가 후보를 냈어야 함"
    for key in ("CLAUDE.md", "bar.md", "setup/templates/"):
        assert key in old and key in new


# ---- R375 42차 검토 P1: 제한 읽기(경계 보존) · 파일 상한 · 전체 예산 · 미확인 표시 ----


def test_contains_finds_match_across_chunk_boundary_and_respects_caps(tmp_path):
    import time
    m, _common = _load()
    f = tmp_path / "한글 경로" / "경계.md"
    f.parent.mkdir()
    needle = "경계걸침규칙".encode("utf-8")
    pre = b"a" * (m._CHUNK - 5)                                  # 첫 조각 끝에 일치의 앞부분이 걸치게
    f.write_bytes(pre + needle + b"\n")
    far = time.monotonic() + 30
    assert m._contains(str(f), needle, far) is True
    big = tmp_path / "큰파일.bin"
    big.write_bytes(b"x" * (m._FILE_MAX_BYTES + m._CHUNK))
    assert m._contains(str(big), b"none", far) is None             # 상한 넘으면 «없음» 이 아니라 미확인
    assert m._contains(str(f), needle, time.monotonic() - 1) is None   # 예산 초과 = 미확인
    assert m._contains(str(tmp_path / "없음.md"), needle, far) is None


def test_budget_exhaustion_is_reported_as_unknown(proj, monkeypatch):
    m, common = _load()
    monkeypatch.setattr(m, "_TOTAL_BUDGET_SEC", 0.0)
    r = m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md"))
    ctx = json.loads(r.out)["hookSpecificOutput"]["additionalContext"]
    assert "미확인" in ctx and "UNKNOWN" in ctx


# ---- R375 44차 검토 P1: 실제 읽는 양 상한 · 일반 파일만 · 순회 중단·목록 실패 = 개수 모름 ----


def test_read_amount_is_capped_and_non_regular_files_skipped(tmp_path, monkeypatch):
    import time
    m, _common = _load()
    monkeypatch.setattr(m, "_FILE_MAX_BYTES", 10)
    monkeypatch.setattr(m, "_CHUNK", 8)                          # 두 번째 조각(8~15)이 상한(10)을 넘어 일치를 담음
    f = tmp_path / "늦은일치.md"
    f.write_bytes(b"0123456789" + b"needle")                     # 상한(10바이트) 뒤에 있는 일치
    far = time.monotonic() + 30
    assert m._contains(str(f), b"needle", far) is None          # 상한 밖은 읽지 않음 = 미확인 (종전: 넘친 조각까지 검사)
    assert m._contains(str(tmp_path), b"x", far) is None        # 폴더 = 일반 파일 아님


def test_unlistable_or_interrupted_scope_reported_as_unknown_count(proj, monkeypatch):
    m, common = _load()
    real = m.os.scandir

    def boom(d):
        if str(d).endswith("rules"):
            raise PermissionError(13, "접근 거부")
        return real(d)
    monkeypatch.setattr(m.os, "scandir", boom)
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert unbounded is True                                     # 목록 실패를 빈 목록으로 숨기지 않음
    monkeypatch.setattr(m.os, "scandir", real)
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo", budget=0.0)
    assert unbounded is True                                     # 예산 초과로 순회 중단 = 개수 모름
    r = m.run(_ctx(common, proj / ".claude" / "rules" / "foo.md"))


def test_no_listing_or_walk_after_budget_exhausted(proj, monkeypatch):
    """R375 45차 P1: 예산이 끝난 뒤에도 listdir·정렬·os.walk 에 들어가던 것 → 진입 전 검사 · 개수 모름 표시."""
    m, common = _load()
    calls = []
    monkeypatch.setattr(m.os, "scandir", lambda d: calls.append(("scan", d)) or iter(()))
    monkeypatch.setattr(m.os, "listdir", lambda d: calls.append(("ls", d)) or [])
    monkeypatch.setattr(m.os, "walk", lambda *a, **k: calls.append(("walk",)) or iter(()))
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo", budget=0.0)
    assert unbounded is True and calls == []


def test_budget_checked_per_entry_inside_large_listing(proj, monkeypatch):
    """R375 46차 P1: os.listdir·os.walk 는 폴더 전체 열거를 끝낸 뒤 돌려줘 예산을 넘겼다 → 항목마다 확인 · 중단 = 개수 모름."""
    m, common = _load()
    big = proj / "setup" / "templates" / "many"
    big.mkdir(parents=True, exist_ok=True)
    for i in range(400):
        (big / f"f{i:03d}.txt").write_text("x", encoding="utf-8")
    seen = {"n": 0}
    real_scan = m.os.scandir

    class Counting:
        def __init__(self, it):
            self.it = it
        def __enter__(self):
            return self
        def __exit__(self, *a):
            self.it.close()
        def __iter__(self):
            for e in self.it:
                seen["n"] += 1
                t["now"] += 0.008                              # 느린 목록 읽기(원격·대형 폴더) 항목당 8ms → 약 190개에서 예산 끝
                yield e
    monkeypatch.setattr(m.os, "scandir", lambda d: Counting(real_scan(d)))
    t = {"now": 0.0}
    monkeypatch.setattr(m.time, "monotonic", lambda: t["now"])
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "nomatch", budget=1.5)
    assert unbounded is True
    assert seen["n"] < 300                                     # 예산 뒤 나머지 항목을 열거하지 않음 (종전 = 400 전부 열거)


def test_junction_or_symlink_dirs_are_not_followed(proj, monkeypatch):
    m, common = _load()
    outside = proj.parent / (proj.name + "_outside")
    outside.mkdir(exist_ok=True)
    (outside / "ref.txt").write_text("foo 참조", encoding="utf-8")
    tpl = proj / "setup" / "templates"
    (tpl / "deep" / "t.txt").unlink()                        # 고정 자료의 경계 안 참조 제거 → 정션 너머만 남김
    link = tpl / "jx"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        import subprocess
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)], capture_output=True)
        if r.returncode != 0:
            import pytest
            pytest.skip("링크·정션 생성 불가")
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert not any("setup/templates" in o for o in out)        # 경계 밖(정션 너머) 파일로 «참조 있음» 을 만들지 않음


def test_start_dir_junction_is_not_entered(proj, monkeypatch):
    """R375 47차 P1: 시작 폴더 자체가 정션이면 scandir 로 그대로 들어갔다 → 진입 X · 개수 모름."""
    import shutil as sh
    m, common = _load()
    outside = proj.parent / (proj.name + "_tpl_out")
    sh.copytree(proj / "setup" / "templates", outside)
    sh.rmtree(proj / "setup" / "templates")
    try:
        os.symlink(outside, proj / "setup" / "templates", target_is_directory=True)
    except (OSError, NotImplementedError):
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(proj / "setup" / "templates"), str(outside)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("링크·정션 생성 불가")
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert not any("setup/templates" in o for o in out) and unbounded is True


def test_reparse_check_failure_counts_as_unknown(proj, monkeypatch):
    """47차 P1: _reparse 의 stat 실패를 정상 제외로 숨겼다 → 미확인으로 셈."""
    m, common = _load()
    monkeypatch.setattr(m, "_reparse", lambda e: None)
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert unknown > 0


def test_entry_cap_marks_scope_unbounded(proj, monkeypatch):
    m, common = _load()
    for i in range(50):
        (proj / ".claude" / "rules" / f"x{i:02d}.md").write_text("무관\n", encoding="utf-8")
    monkeypatch.setattr(m, "_MAX_ENTRIES", 10, raising=False)
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert unbounded is True


def test_ancestor_junction_above_start_dir_is_not_entered(proj):
    """R375 49차 P1: _root_ok 가 마지막 요소만 lstat 해 상위 setup 이 정션이면 통과했다 → 프로젝트 루트부터 모든 조상 검사."""
    import shutil as sh
    m, common = _load()
    outside = proj.parent / (proj.name + "_setup_out")
    sh.copytree(proj / "setup", outside)
    sh.rmtree(proj / "setup")
    try:
        os.symlink(outside, proj / "setup", target_is_directory=True)
    except (OSError, NotImplementedError):
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(proj / "setup"), str(outside)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("링크·정션 생성 불가")
    out, unknown, unbounded = m._matches(str(proj), str(proj / "guide.txt"), "foo")
    assert not any("setup/templates" in o for o in out) and unbounded is True


@pytest.mark.parametrize("val", ["abc", "0", "-5", ""])
def test_bad_entry_cap_env_falls_back_to_default(monkeypatch, val):
    monkeypatch.setenv("PROPAGATE_SCAN_MAX_ENTRIES", val)
    m, common = _load()
    assert m._MAX_ENTRIES == 5000



def test_root_itself_junction_and_dotdot_name_are_checked(proj, tmp_path):
    """R375 50차 P1: ⓐ chain 에 루트 자체가 없어 루트가 정션이면 놓침 ⓑ «..name» 같은 정상 이름도 바깥으로 분류."""
    m, common = _load()
    j = tmp_path / "proj-junction"
    try:
        os.symlink(proj, j, target_is_directory=True)
    except (OSError, NotImplementedError):
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(j), str(proj)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("링크·정션 생성 불가")
    (proj / "..x").mkdir()
    m._SCAN_ROOT[0] = str(j)
    assert m._root_ok(str(j / "..x")) is None                     # 루트 자체가 정션 = 미확인 (종전: «..x» 를 바깥으로 보고 그 폴더만 검사 → 통과)
