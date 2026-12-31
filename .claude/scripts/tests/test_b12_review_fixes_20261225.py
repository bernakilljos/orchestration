"""B12 설계 검증(12-25) 결함 보완 반례.

D1  «키트가 아니면 전부 전파 대상» → 키트와 무관한 저장소(시험용 임시 저장소)까지 가벼운 게이트가 되어 기존 게이트 계약이 바뀜
    → 키트를 받은 흔적(전파 기록 또는 키트 파일)이 있을 때만 대상.
D2  pre-push: python 키트 판정이 0·1 외의 값(예외·스토어 python 껍데기)이면 «키트 아님» 으로 봐 main 보호가 꺼짐(fail-open)
    → 셸 기준으로 다시 판정.
D2b 재설치 조건이 옛 표식(push-check-kit)뿐이라 이미 설치된 PC 가 옛 판정을 계속 씀 → 새 표식(kit-judge-v2).
옛 판 역검증: B12_LIB(lib 폴더) · B12_HOOKS_SH(설치 스크립트) 환경 변수.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import sys as _sys_be  # noqa: E402
_sys_be.path.insert(0, str(Path(__file__).resolve().parents[2] / "hooks" / "prompt"))
from _common import bash_exe  # noqa: E402  12-27 94차: 정본 재사용 (R346 후속 8 · System32 WSL bash 회피)

ROOT = Path(__file__).resolve().parents[3]
LIB = Path(os.environ.get("B12_LIB") or (ROOT / ".claude" / "scripts" / "lib"))
HOOKS_SH = Path(os.environ.get("B12_HOOKS_SH") or (ROOT / ".claude" / "scripts" / "install-git-hooks.sh"))


def _paths():
    spec = importlib.util.spec_from_file_location("_paths_b12fix", LIB / "paths.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _w(p: Path, text: str = "x\n") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


# ── D1 ──
def test_unrelated_repo_is_not_propagated_target(tmp_path):
    p = _paths()
    plain = tmp_path / "plain"
    plain.mkdir()
    assert p.is_propagated_target(plain) is False          # 키트와 무관 = 종전 게이트 그대로


def test_target_shapes_are_propagated_targets(tmp_path):
    p = _paths()
    fresh = tmp_path / "fresh_clone"                          # 다른 PC 새 클론: 키트 파일만 (manifest 는 git 제외)
    _w(fresh / ".claude-plugin" / "plugin.json", "{}")
    (fresh / "plugins" / "exec_orch").mkdir(parents=True)
    merged = tmp_path / "merged"                              # 전파 기록만
    _w(merged / ".claude" / "state" / "kit-merge-manifest.json", "{}")
    assert p.is_propagated_target(fresh) is True
    assert p.is_propagated_target(merged) is True
    assert p.is_propagated_target(ROOT) is False              # 키트 자신은 대상 아님


def test_regression_gate_light_only_for_targets(tmp_path, monkeypatch):
    """게이트의 가벼운 판정 분기가 키트 무관 저장소에는 켜지지 않는다 (함수 단위)."""
    sys.path.insert(0, str(LIB))
    try:
        spec = importlib.util.spec_from_file_location("_iv_b12fix", LIB / "independent_verifier.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
    finally:
        sys.path.remove(str(LIB))
    plain = tmp_path / "plain"
    plain.mkdir()
    assert iv._is_propagated_target(plain) is False


# ── D2 · D2b ──
def _g(r, *a, check=True):
    p = subprocess.run(["git", "-C", str(r), "-c", "user.email=t@example.invalid", "-c", "user.name=t", *a],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and p.returncode:
        raise AssertionError(p.stderr)
    return p


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 필요 (설치 스크립트)")
def test_broken_python_judge_falls_back_to_shell_rule(tmp_path):
    """키트 저장소에서 paths.py 판정이 예외(종료 9)로 끝나도 main 보호는 켜진 채 (판정 도구 실패 = 셸 기준)."""
    bare = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
    r = tmp_path / "kit"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    _w(r / "a.py", "x = 1\n")
    _g(r, "add", "a.py")
    _g(r, "commit", "-qm", "base")
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    for f in ("gate-isolated.py", "doc-publish.py"):
        shutil.copy(ROOT / ".claude" / "scripts" / f, r / ".claude" / "scripts" / f)
    _w(r / ".claude" / "scripts" / "lib" / "paths.py", "import sys\nsys.exit(9)\n")   # 판정 도구 고장
    (r / "setup" / "modules").mkdir(parents=True)                                       # 셸 기준 = 키트
    _g(r, "remote", "add", "origin", str(bare))
    _g(r, "push", "-q", "origin", "main")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "ORCHESTRATION_ROOT")}
    env["CLAUDE_PROJECT_DIR"] = str(r)
    subprocess.run([bash_exe(), str(HOOKS_SH)], cwd=str(r), env=env, capture_output=True)
    _w(r / "b.py", "y = 2\n")
    _g(r, "add", "b.py")
    _g(r, "commit", "-qm", "code")
    p = _g(r, "push", "origin", "main", check=False)
    assert p.returncode != 0 and "main 갱신 거부" in p.stderr, (p.returncode, p.stderr[-800:])


@pytest.mark.skipif(bash_exe() == "bash", reason="bash 필요 (설치 스크립트)")
def test_old_installed_hook_is_replaced(tmp_path):
    """옛 표식(push-check-kit)만 있는 설치본도 새 판정 판(kit-judge-v2)으로 다시 설치된다."""
    r = tmp_path / "repo"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    hook = r / ".git" / "hooks" / "pre-push"
    _w(hook, "#!/usr/bin/env bash\n# push-check-kit vcs_size_limits (옛 판)\nexit 0\n")
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "ORCHESTRATION_ROOT")}
    env["CLAUDE_PROJECT_DIR"] = str(r)
    subprocess.run([bash_exe(), str(HOOKS_SH)], cwd=str(r), env=env, capture_output=True)
    assert "kit-judge-v2" in hook.read_text(encoding="utf-8")


# ── D6 · D7 · D9 (independent_verifier 함수 단위) ──
def _iv():
    sys.path.insert(0, str(LIB))
    try:
        spec = importlib.util.spec_from_file_location("_iv_b12fix2", LIB / "independent_verifier.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
    finally:
        sys.path.remove(str(LIB))
    return iv


def test_sensitive_relevance_ignores_comments_and_init(tmp_path):
    """D7: 주석에만 나온 이름 · __init__ 함수 이름은 관련 시험이 아니다."""
    iv = _iv()
    _w(tmp_path / "tests" / "test_a.py", "# no login here\ndef test_x():\n    assert 1\n")
    _w(tmp_path / "tests" / "test_b.py", "class T:\n    def __init__(self):\n        pass\n")
    got = iv._sensitive_untested(tmp_path, ["app/login.py", "auth/__init__.py"], ["tests/test_a.py", "tests/test_b.py"])
    assert got == ["app/login.py", "auth/__init__.py"], got


def test_sensitive_relevance_real_reference_passes(tmp_path):
    iv = _iv()
    _w(tmp_path / "tests" / "test_login.py", "from app import login\n\ndef test_ok():\n    assert login\n")
    _w(tmp_path / "tests" / "test_auth.py", "import auth\n\ndef test_ok():\n    assert auth\n")
    assert iv._sensitive_untested(tmp_path, ["app/login.py", "auth/__init__.py"],
                                  ["tests/test_login.py", "tests/test_auth.py"]) == []


def test_sensitive_path_word_not_substring(tmp_path):
    """D7: author.py 는 auth 무늬에 걸려도 다른 뜻 (정책 제외 무늬) · PaymentService.java 는 낱말 단위로 민감."""
    iv = _iv()
    got = iv._sensitive_untested(tmp_path, ["docs_gen/author.py", "src/main/java/a/PaymentService.java"], [])
    assert got == ["src/main/java/a/PaymentService.java"], got


def test_sensitive_exclude_is_whole_word_only(tmp_path):
    """12-25 설계 검증: «^author» 앞부분 무늬가 authorization 까지 빼 인증 코드가 시험 없이 통과했다 ·
    payload 는 결제가 아니다. 정책 파일·기본 무늬 둘 다 같은 답이어야 한다."""
    iv = _iv()
    code = ["src/authorization.py", "src/main/java/a/AuthorizationFilter.java", "docs/authors.py",
            "api/payload.py", "app/paypal_client.py"]
    want = ["src/authorization.py", "src/main/java/a/AuthorizationFilter.java", "app/paypal_client.py"]
    assert iv._sensitive_untested(tmp_path, code, []) == want
    iv._gate_policy = lambda: {"target_light_gate": {}}          # 정책 무늬 없음 → 기본 무늬
    assert iv._sensitive_untested(tmp_path, code, []) == want


def test_kit_copy_norm_matches_merge_to_target(tmp_path):
    """D9: 대상의 CRLF 사본·AUTO-STATS 줄만 다른 사본도 전파 지문(merge-to-target.norm md5)과 같다고 본다."""
    iv = _iv()
    spec = importlib.util.spec_from_file_location("_mtt_b12fix", ROOT / ".claude" / "scripts" / "merge-to-target.py")
    mtt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mtt)
    samples = [b"a\r\nb\r\n", b"a\nb\n", "> **현재 상태** (2026-12-25): x\nbody\n".encode("utf-8")]
    for b in samples:
        assert iv._kit_norm(b) == mtt.norm(b)


def test_kit_copy_only_accepts_crlf_copy(tmp_path):
    iv = _iv()
    import hashlib
    r = tmp_path / "t"
    r.mkdir()
    _g(r, "init", "-q", "-b", "main")
    _g(r, "config", "core.autocrlf", "false")
    _w(r / ".claude" / "state" / "kit-merge-manifest.json",
       '{"plugins/x.py": "%s"}' % hashlib.md5(b"a = 1\nb = 2\n").hexdigest())
    (r / "plugins").mkdir()
    (r / "plugins" / "x.py").write_bytes(b"a = 1\r\nb = 2\r\n")             # 대상이 CRLF 로 쓴 사본
    _g(r, "add", "plugins/x.py")
    assert iv._kit_copy_only(r, ["plugins/x.py"]) is True
    (r / "plugins" / "x.py").write_bytes(b"a = 1\r\nb = 3\r\n")             # 내용이 다르면 거짓
    _g(r, "add", "plugins/x.py")
    assert iv._kit_copy_only(r, ["plugins/x.py"]) is False


def test_light_java_related_tests_by_class_name(tmp_path):
    """D6: 바뀐 Java 클래스를 식별자로 부르는 src/test 시험만 고른다 (주석 언급 X)."""
    iv = _iv()
    _w(tmp_path / "pom.xml", "<project/>")
    _w(tmp_path / "src" / "test" / "java" / "a" / "LottoServiceTest.java",
       "class LottoServiceTest { LottoService s = new LottoService(); }\n")
    _w(tmp_path / "src" / "test" / "java" / "a" / "OtherTest.java", "// LottoService 언급만\nclass OtherTest {}\n")
    got = iv._light_related_java(tmp_path, ["src/main/java/a/LottoService.java"])
    assert got == {".": ["src/test/java/a/LottoServiceTest.java"]}, got


# ── D3 · D4 · D10 (merge-to-target 함수 단위) ──
MTT = Path(os.environ.get("B12_MTT") or (ROOT / ".claude" / "scripts" / "merge-to-target.py"))


def _mtt():
    spec = importlib.util.spec_from_file_location("_mtt_b12fix3", MTT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.mark.parametrize("rel", ["src/test/java/a/LottoTest.java", "web/src/app.test.ts", "pkg/foo_test.py", "svc/x_test.go"])
def test_other_language_tests_block_template(tmp_path, rel):
    """D4: 파이썬 test_*.py 가 아니어도 대상 자신의 시험이 있으면 파이썬 시험 틀을 심지 않는다."""
    m = _mtt()
    _w(tmp_path / rel, "x\n")
    assert m._has_own_tests(tmp_path) is True


def test_planted_template_hiding_subtests_is_reported(tmp_path):
    """D3: 예전에 심은 틀(pytest.ini testpaths=tests)이 하위 backend/tests 를 가리면 보고만 하고 아무것도 쓰지 않는다."""
    m = _mtt()
    tpl = ROOT / "setup" / "templates" / "target-tests" / "pytest.ini"
    (tmp_path / "pytest.ini").write_bytes(tpl.read_bytes())
    _w(tmp_path / "tests" / "test_example.py", "def test_x():\n    pass\n")
    _w(tmp_path / "backend" / "tests" / "test_lotto.py", "def test_y():\n    pass\n")
    report, wrote = [], []
    m._target_test_template(tmp_path, True, report, writer=lambda *a: wrote.append(a))
    assert wrote == []
    assert any("가림" in r and "pytest.ini" in r for r in report), report


def test_summary_duplicate_names_and_reasonless_failure():
    """D10: 폴더 이름이 같은 두 대상은 전체 경로로 · 이유 없는 실패도 상태를 이유로."""
    m = _mtt()
    reg = ["C:/a/app", "D:/b/app", "C:/c/web"]
    res = {"C:/a/app": {"status": "ok"}, "D:/b/app": {"status": "partial", "rc": 1}, "C:/c/web": {"status": "skipped", "reason": "경로 없음"}}
    line = m._all_summary(reg, res)
    assert "등록 3개 중 성공 1 · 건너뜀 1 · 실패 1" in line
    assert "C:/a/app=성공" in line and "D:/b/app=실패(partial rc=1)" in line and "web=건너뜀(경로 없음)" in line, line


# ── D11: 등록 목록 파일을 코드에서 직접 여는 곳은 이유 있는 곳만 (나머지는 paths.registered_targets / targets_file) ──
_REG_READ_ALLOW = {
    ".claude/scripts/lib/paths.py": "정본 (targets_file · registered_targets)",
    ".claude/scripts/merge-to-target.py": "전파기 자신 — 등록(쓰기)·재시도 표식 폴더 기준 읽기 (_run_all 은 paths.targets_file)",
    ".claude/hooks/tool/approval_gate_detect.py": "훅 — lib 가져오기 비용 없이 이름만 (주석·BOM 제외)",
    ".claude/hooks/prompt/_common.py": "훅 공용 — lib 가져오기 비용 없이 (주석 제외)",
    ".claude/scripts/statusline_context.py": "상태줄 — 렌더마다 호출 (주석 제외)",
    ".claude/scripts/quality-baseline.py": "인자 없을 때 대체 목록 (주석 제외)",
    ".claude/scripts/web-control.py": "전파 보류 중 이름을 바꾼 목록 파일까지 읽음 (registered_targets 와 다른 의도)",
    ".claude/scripts/install-git-hooks.sh": "post-merge 훅 — 목록 파일 존재만 보고 전파기(--all = paths.targets_file)를 부름",
}


def test_registry_file_read_only_in_allowed_places():
    import re as _re
    # 12-25 설계 검증 P5: 큰따옴표 하나만 찾아 작은따옴표·셸 스크립트는 빠졌다 → 경로 조각으로 쓰인 곳 전부 (따옴표·/ 앞 + 따옴표 뒤 · 주석 줄 제외)
    out = subprocess.run(["git", "grep", "-n", "-E", r"""["'/\\]merge-targets\.txt["']""", "--", "*.py", "*.sh", "*.ps1", "*.bat"],
                         cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace").stdout.splitlines()
    found = set()
    for ln in out:
        f, _, rest = ln.partition(":")
        code = rest.partition(":")[2].strip()
        if code.startswith(("#", "::", "REM ")) or "/tests/" in f or "evidence" in f or "worktrees" in f:
            continue
        found.add(f)
    extra = sorted(found - set(_REG_READ_ALLOW))
    assert not extra, f"등록 목록 직접 읽기 — paths.registered_targets 로: {extra}"
    assert ".claude/scripts/adaptive-audit.py" not in found


# ── D12: 보류 유지 무늬 — 낱말 경계 · 짧은 이름 ──
RL = Path(os.environ.get("B12_RL") or (ROOT / ".claude" / "scripts" / "request-ledger.py"))


def test_keep_hold_names_word_boundary_and_short_form(tmp_path, monkeypatch):
    reg = tmp_path / "merge-targets.txt"
    reg.write_text(str(tmp_path / "api") + "\n" + str(tmp_path / "ACME_PJT") + "\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    try:
        spec = importlib.util.spec_from_file_location("_rl_b12fix", RL)
        rl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rl)
    finally:
        sys.path.remove(str(ROOT / ".claude" / "scripts" / "lib"))
    rx = rl._keep_hold_rx()
    assert not rx.search("rapid 게이트 뒤 단독 실측")        # api 가 rapid 안에 섞여 맞지 않음
    assert rx.search("게이트 뒤 api 에서 확인")
    assert rx.search("게이트 뒤 ACME 쪽 실측")                # 폴더 이름 앞부분(짧은 이름)


def test_keep_hold_short_names_and_underscore(tmp_path, monkeypatch):
    """12-25 설계 검증 P4: 대상 x·app_server 등록 때 «x 축»·«my_app»·«app_server2» 가 맞아 보류가 필요 이상 유지됐다."""
    reg = tmp_path / "merge-targets.txt"
    reg.write_text(str(tmp_path / "x") + "\n" + str(tmp_path / "app_server") + "\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    try:
        spec = importlib.util.spec_from_file_location("_rl_b12p4", RL)
        rl = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rl)
    finally:
        sys.path.remove(str(ROOT / ".claude" / "scripts" / "lib"))
    rx = rl._keep_hold_rx()
    for txt in ("게이트 뒤 x 축 실측", "게이트 뒤 my_app 실측", "게이트 뒤 app_server2 실측"):
        assert not rx.search(txt), txt
    assert rx.search("게이트 뒤 app_server 실측") and rx.search("게이트 뒤 app 쪽 실측")


def test_no_duplicate_top_level_def_in_ops_modules():
    """12-25 설계 검증: B12 가 independent_verifier._mentions 를 다른 서명으로 다시 정의해 기존 _refs 호출(:460)이
    AttributeError 로 깨졌다. 운영 모듈에서 같은 이름 최상위 함수 재정의는 의도 표시(noqa: F811)가 있을 때만 허용."""
    import ast
    root = Path(__file__).resolve().parents[3]
    bad = []
    for base in (root / ".claude" / "scripts", root / ".claude" / "hooks"):
        for p in base.rglob("*.py"):
            if "tests" in p.parts or "__pycache__" in p.parts:
                continue
            src = p.read_text(encoding="utf-8-sig", errors="replace")
            try:
                tree = ast.parse(src)
            except SyntaxError:
                continue
            lines = src.splitlines()
            seen = set()
            for n in tree.body:
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    if n.name in seen and "noqa: F811" not in lines[n.lineno - 1]:
                        bad.append(f"{p.relative_to(root)}:{n.lineno} {n.name}")
                    seen.add(n.name)
    assert not bad, bad


# ── 12-25 설계 검증 P1·P2·P3: 전파 목록 읽기·쓰기 규칙 일치 ──
def test_run_all_override_missing_or_dir_is_error(tmp_path, monkeypatch, capsys):
    """P2: 덮기 경로 오타면 «등록 0개 rc=0» 조용한 성공 · 폴더면 Traceback 이었다 → 둘 다 rc 1 + 오류 문구."""
    m = _mtt()
    for bad in (tmp_path / "nope.txt", tmp_path):
        monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(bad))
        assert m._run_all([]) == 1
        assert "등록 목록 파일이 아님 또는 없음" in capsys.readouterr().err


def test_run_all_git_bash_form_path_is_found(tmp_path, monkeypatch, capsys):
    """P1: «/c/…» 꼴 대상이 중복 판정만 변환되고 존재 검사는 원문이라 «경로 없음» 으로 빠졌다."""
    m = _mtt()
    tgt = tmp_path / "solx"
    tgt.mkdir()
    p = str(tgt).replace("\\", "/")
    bash_form = "/" + p[0].lower() + p[2:] if len(p) > 1 and p[1] == ":" else p
    reg = tmp_path / "reg.txt"
    reg.write_text(bash_form + "\n" + str(tgt) + "\n", encoding="utf-8")
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    monkeypatch.setattr(m, "_resolve_pin", lambda: None)          # 커밋 확정 전에 끝내 요약만 본다 (실제 전파 없음)
    assert m._run_all([]) == 2
    out = capsys.readouterr().out
    assert "등록 1개" in out and "경로 없음" not in out, out


def test_retry_reads_same_list_as_run_all(tmp_path, monkeypatch):
    """P3: 재시도는 환경 변수를 무시하고 운영 목록을 읽었다 (읽는 목록 ≠ _run_all)."""
    m = _mtt()
    tgt = tmp_path / "t1"
    tgt.mkdir()
    reg = tmp_path / "reg.txt"
    reg.write_text("# 주석\n" + str(tgt) + "\n", encoding="utf-8-sig")
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    seen = {}
    monkeypatch.setattr(m, "_retry_decision", lambda targets, *a, **k: (seen.setdefault("t", targets), (False, ""))[1])
    m._retry_pending(tmp_path / "kit", 0.0, lambda tip: 0, lambda: "", lambda pid: False, 10)
    assert seen.get("t") == [str(tgt)], seen


# ── 12-25 설계 검증 #2·#7 반례 (옛 판 실패 → 새 판 통과) ──
def test_dv_sensitive_full_mode_reads_test_dirs(tmp_path):
    """#2 전체 시험 모드는 tests 가 폴더 목록 — 폴더 안 시험이 로그인 코드를 부르면 «관련 시험 있음»."""
    iv = _iv()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "login.py").write_text("def f(): pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("from app import login\n", encoding="utf-8")
    assert iv._sensitive_untested(tmp_path, ["app/login.py"], ["tests"]) == []


def test_dv_sensitive_full_mode_still_blocks_untested(tmp_path):
    """#2 반대쪽: 폴더 안에 관련 시험이 없으면 그대로 차단 대상."""
    iv = _iv()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "login.py").write_text("def f(): pass\n", encoding="utf-8")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text("import os\n", encoding="utf-8")
    assert iv._sensitive_untested(tmp_path, ["app/login.py"], ["tests"]) == ["app/login.py"]


def test_dv_register_line_after_missing_newline(tmp_path):
    """#7 끝 줄바꿈 없는 목록에 등록해도 두 대상이 한 줄로 붙지 않는다."""
    m = _mtt()
    reg = tmp_path / "merge-targets.txt"
    reg.write_text("/c/pjt/a", encoding="utf-8")
    m._append_target_line(reg, r"C:\pjt\b")
    assert reg.read_text(encoding="utf-8").splitlines() == ["/c/pjt/a", r"C:\pjt\b"]
