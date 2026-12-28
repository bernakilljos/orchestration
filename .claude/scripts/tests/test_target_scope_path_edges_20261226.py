"""R1149 반례 c2 (경로 경계: 공백·한글 경로·없는 파일·권한 없음) — 키트 파일 판정(lib/target_scope.decide)과
훅의 결과 내용 계산(block_kit_file_edit._after)이 경계 경로에서 판정이 바뀌거나 예외로 죽지 않는지 확인.

결함 점검 12-26 영역5 #6: 항목 2·3 은 done 인데 c2 시험이 없었다.
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]


def _load(name, rel, extra_path=None):
    if extra_path and extra_path not in sys.path:
        sys.path.insert(0, extra_path)
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ts = _load("ts_edges", ".claude/scripts/lib/target_scope.py")
sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt")]
bk = _load("bk_edges", ".claude/hooks/tool/block_kit_file_edit.py", str(ROOT / ".claude" / "hooks" / "tool"))

KIT_FILES = [".claude/hooks/tool-dispatch.py", ".claude/rules/공통 규칙.md", ".claude/skills/a b/스킬.md",
             ".claude/hooks/없는 파일.py"]


@pytest.fixture()
def target(tmp_path):
    t = tmp_path / "대상 폴더 one"            # 한글 + 공백이 든 대상 루트
    man = t / ".claude" / "state" / "kit-merge-manifest.json"
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({k: "0" * 32 for k in KIT_FILES}, ensure_ascii=False), encoding="utf-8")
    for k in KIT_FILES[:3]:                    # 마지막 키트 파일은 일부러 만들지 않음 (없는 파일)
        p = t / k
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n", encoding="utf-8")
    prod = t / "src" / "제품 화면" / "App 1.jsx"
    prod.parent.mkdir(parents=True)
    prod.write_text("a\n", encoding="utf-8")
    return t


def _v(t, path):
    return ts.decide(t, str(path))[0]


def test_korean_and_space_paths_keep_verdict(target):
    assert [_v(target, target / k) for k in KIT_FILES[:3]] == ["deny", "deny", "deny"]
    assert _v(target, target / "src" / "제품 화면" / "App 1.jsx") == "allow"
    assert _v(target, target / ".claude" / "rules" / "프로젝트 규칙.md") == "allow"   # 프로젝트가 만든 .claude 파일


def test_backslash_and_forward_slash_same_verdict(target):
    k = target / ".claude" / "rules" / "공통 규칙.md"
    # POSIX 에서 \\ 는 구분자가 아니라 파일 이름 글자 → 키트 파일이 아닌 다른 이름 (Windows 는 같은 파일)
    assert (_v(target, str(k).replace("/", "\\")), _v(target, str(k).replace("\\", "/"))) == ("deny" if os.name == "nt" else "allow", "deny")


def test_missing_files(target):
    assert _v(target, target / ".claude" / "hooks" / "없는 파일.py") == "deny"      # 기록에 있으나 아직 없는 키트 파일
    assert _v(target, target / "src" / "새 파일 2.py") == "allow"                    # 새 제품 파일
    assert _v(target, target / "없는 폴더" / "깊은 곳" / "x.py") == "allow"


def test_after_on_missing_or_unreadable_file_does_not_raise(target):
    ti = {"old_string": "a", "new_string": "b"}
    assert bk._after(ti, str(target / "src" / "없는 파일.py")) == "b"               # 없는 파일 = 새 내용만
    d = target / "src" / "폴더 자리"                                                  # 파일 자리에 폴더 = 읽기 오류(권한·IsADirectory)
    d.mkdir()
    assert bk._after(ti, str(d)) == "b"


def _deny_read(p):
    """실제 읽기 거부 (Windows ACL) — chmod 읽기 전용은 Windows 에서 읽기를 막지 않는다 (48차 C3)."""
    import getpass
    import subprocess
    r = subprocess.run(["icacls", str(p), "/deny", getpass.getuser() + ":(R)"], capture_output=True, text=True)
    if r.returncode != 0:
        pytest.skip("icacls 로 읽기 거부를 걸 수 없음: " + (r.stderr or r.stdout)[-200:])


def _undeny(p):
    import getpass
    import subprocess
    subprocess.run(["icacls", str(p), "/remove:d", getpass.getuser()], capture_output=True, text=True)


@pytest.mark.skipif(os.name != "nt", reason="ACL 읽기 거부는 Windows 시험")
def test_permission_denied_files_keep_verdict(target):
    """c2 «권한 없음»: 키트 파일·제품 파일 자체를 읽을 수 없어도 판정은 그대로 (decide 는 경로·기록만 본다) ·
    _after 는 읽기 실패 시 새 내용만 돌려준다 (예외로 죽지 않음)."""
    kit = target / ".claude" / "rules" / "공통 규칙.md"
    prod = target / "src" / "제품 화면" / "App 1.jsx"
    for p in (kit, prod):
        _deny_read(p)
    try:
        with pytest.raises(PermissionError):
            kit.read_text(encoding="utf-8")             # 정말 읽기가 막혔는지 먼저 확인
        got = (_v(target, kit), _v(target, prod), bk._after({"old_string": "a", "new_string": "b"}, str(prod)))
    finally:
        for p in (kit, prod):
            _undeny(p)
    assert got == ("deny", "allow", "b")


@pytest.mark.skipif(os.name != "nt", reason="ACL 읽기 거부는 Windows 시험")
def test_permission_denied_manifest_is_unknown(target):
    """c2 «권한 없음»: 전파 기록을 읽을 수 없으면 확인 못 함(unknown) = 막지 않음."""
    man = target / ".claude" / "state" / "kit-merge-manifest.json"
    _deny_read(man)
    try:
        got = ts.decide(target, str(target / ".claude" / "hooks" / "tool-dispatch.py"))[0]
    finally:
        _undeny(man)
    assert got == "unknown"


def test_unreadable_manifest_is_unknown_not_crash(target):
    man = target / ".claude" / "state" / "kit-merge-manifest.json"
    man.unlink()
    man.mkdir()                                  # 기록 자리에 폴더 = 읽기 오류 → 확인 못 함(막지 않음)
    k = target / ".claude" / "hooks" / "tool-dispatch.py"
    assert ts.decide(target, str(k))[0] in ("unknown",)
