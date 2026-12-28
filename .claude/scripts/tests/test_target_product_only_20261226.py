"""12-26 사용자 지시 R1149 1차 묶음 — 전파 대상은 자기 제품 개발만.

구조가 다른 가짜 프로젝트 5종(웹 화면 / 서버 / Java / 문서만 / git 이 아닌 폴더)에 실제 merge-to-target 으로 전파한 뒤
그 대상의 사전 훅(tool-dispatch.py pre)과 시작 훅(hook-00-init.sh)을 그대로 돌려 확인:
- 제품 코드 수정·커밋이 막히지 않는다 · 키트 파일 수정은 막힌다 · 프로젝트가 만든 .claude 파일 수정은 된다
- 안전장치(삭제 보호)가 그대로 작동한다 · 세션 시작 규칙 10줄 이내 · 신고함 → 다음 전파 때 키트가 모음
- 판정 코드에 프로젝트 이름·종류로 나누는 부분이 없다
키트가 아직 커밋하지 않은 판(개발 중)이면 전파는 커밋된 판만 보내므로, 이번 묶음의 파일만 작업본에서 덧씌운다
(게이트 스냅샷처럼 커밋된 판에서는 덧씌울 것이 없어 그대로 = 실제 전파 결과)."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MTT = ROOT / ".claude" / "scripts" / "merge-to-target.py"
NEW_FILES = [".claude/scripts/lib/target_scope.py", ".claude/hooks/tool/block_kit_file_edit.py",
             ".claude/hooks/tool-dispatch.py", "plugins/exec_orch/hooks/hook-00-init.sh",
             ".claude/hooks/tool/protect_critical_files.py", ".claude/hooks/pre-commit-full-check.sh"]
KINDS = ["web", "server", "java", "docs", "nogit"]

# 12-28: 실제 훅을 띄워 훅의 시간 제한 안에 판정이 나오는지 보는 시험들 — 병렬 부하(CPU 100%)에서 훅이 TIMEOUT 으로 안전 차단해
#   매개변수 하나씩 «전체 실행에서만 실패» 로 게이트를 버렸다(7건 학습) → 파일 전체를 직렬 단계에서 실행 (단언·개수 그대로)
pytestmark = pytest.mark.timing


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *a],
                       cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, (a, r.stdout[-500:], r.stderr[-800:])
    return r.stdout


def _make(t: Path, kind: str) -> None:
    if kind == "web":
        _w(t / "package.json", '{"name": "w", "scripts": {"test": "echo ok"}}\n')
        _w(t / "src" / "App.jsx", "export default function App() { return null }\n")
    elif kind == "server":
        _w(t / "requirements.txt", "flask\n")
        _w(t / "app" / "main.py", "def handler():\n    return 1\n")
        _w(t / "tests" / "test_main.py", "def test_x():\n    assert 1\n")
    elif kind == "java":
        _w(t / "pom.xml", "<project><modelVersion>4.0.0</modelVersion></project>\n")
        _w(t / "src" / "main" / "java" / "App.java", "public class App {}\n")
    elif kind == "docs":
        _w(t / "docs" / "guide.md", "# 안내\n")
    else:
        _w(t / "main.py", "print(1)\n")


def _build_target(base: Path, kind: str) -> Path:
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("CLAUDE_PROJECT_DIR", None)
    t = base / kind
    t.mkdir()
    _make(t, kind)
    if kind != "nogit":
        _git(t, "init", "-q")
        _git(t, "add", "-A")
        _git(t, "commit", "-qm", "init")
    r = subprocess.run([sys.executable, "-X", "utf8", str(MTT), str(t), "--apply"], cwd=str(ROOT), env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    assert r.returncode == 0, (kind, r.stdout[-2000:], r.stderr[-1500:])
    man_p = t / ".claude" / "state" / "kit-merge-manifest.json"
    man = json.loads(man_p.read_text(encoding="utf-8"))
    for rel in NEW_FILES:                         # 개발 중(미커밋) 판 덧씌움 — 커밋된 판이면 이미 같은 내용
        src = (ROOT / rel).read_bytes()
        dst = t / rel
        if not dst.exists() or dst.read_bytes() != src:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src)
        man[rel] = hashlib.md5(src.replace(b"\r\n", b"\n")).hexdigest()
    man_p.write_text(json.dumps(man, ensure_ascii=False, indent=0), encoding="utf-8")
    return t


class _LazyTargets(dict):
    """12-27 ba92800a 임계 경로 실측: 이 module fixture 가 시험 하나에도 5종 전부를 실제 merge-to-target 으로 만들어
    게이트 시간 민감 직렬 단계에서 [server] 한 건의 setup 이 150.13s (직렬 단계 396s 의 38%) · 병렬 단계에서도 이 모듈 시험을 받은
    일꾼마다 5번 → 처음 쓰는 종류만 만든다 (만든 결과·판정은 종전과 같음 · 종류끼리 공유 상태 없음)"""

    def __init__(self, base: Path):
        super().__init__()
        self._base = base
        self._err: dict = {}

    def __missing__(self, kind: str) -> Path:
        if kind not in KINDS:
            raise KeyError(kind)
        if kind in self._err:          # 99차: 만들다 실패한 종류는 같은 예외를 다시 (반쯤 남은 폴더에 다시 mkdir → FileExistsError 로 원인이 가려지던 것)
            raise self._err[kind]
        try:
            self[kind] = _build_target(self._base, kind)
        except BaseException as e:     # noqa: BLE001 — 기록 뒤 그대로 다시 올림 (통과로 바꾸지 않음)
            self._err[kind] = e
            raise
        return self[kind]


@pytest.fixture(scope="module")
def targets(tmp_path_factory):
    return _LazyTargets(tmp_path_factory.mktemp("product_only"))


def _pre(t: Path, tool: str, tool_input: dict):
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(t), PYTHONUTF8="1")
    payload = json.dumps({"tool_name": tool, "tool_input": tool_input, "session_id": "t-product-only",
                          "cwd": str(t), "hook_event_name": "PreToolUse"})
    r = subprocess.run([sys.executable, "-X", "utf8", str(t / ".claude" / "hooks" / "tool-dispatch.py"), "pre"],
                       input=payload, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env=env, cwd=str(t), timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def _product_file(t: Path) -> Path:
    for rel in ("src/App.jsx", "app/main.py", "src/main/java/App.java", "docs/guide.md", "main.py"):
        if (t / rel).exists():
            return t / rel
    raise AssertionError("제품 파일 없음")


@pytest.mark.parametrize("kind", KINDS)
def test_product_file_edit_is_not_blocked(targets, kind):
    t = targets[kind]
    p = _product_file(t)
    rc, out = _pre(t, "Edit", {"file_path": str(p), "old_string": "a", "new_string": "b"})
    assert rc == 0 and "키트에서 고치세요" not in out, (rc, out[-800:])


@pytest.mark.parametrize("kind", KINDS)
def test_kit_file_edit_is_blocked_with_guidance(targets, kind):
    t = targets[kind]
    rc, out = _pre(t, "Edit", {"file_path": str(t / ".claude" / "hooks" / "tool-dispatch.py"), "old_string": "a", "new_string": "b"})
    assert rc == 2 and "키트에서 고치세요" in out and "target_scope.py report" in out, (rc, out[-800:])
    rc2, out2 = _pre(t, "Write", {"file_path": str(t / ".claude" / "rules" / "best-practices.md").replace("\\", "/"), "content": "x"})
    assert rc2 == 2 and "키트에서 고치세요" in out2, (rc2, out2[-800:])


@pytest.mark.parametrize("kind", KINDS)
def test_project_own_claude_file_edit_is_allowed(targets, kind):
    t = targets[kind]
    rc, out = _pre(t, "Write", {"file_path": str(t / ".claude" / "rules" / "my-product-rule.md"), "content": "# 제품 규칙\n"})
    assert rc == 0 and "키트에서 고치세요" not in out, (rc, out[-800:])


@pytest.mark.parametrize("kind", KINDS)
def test_safety_guard_still_blocks_mass_delete(targets, kind):
    t = targets[kind]
    rc, out = _pre(t, "Bash", {"command": "rm -rf " + str(_product_file(t).parent).replace("\\", "/")})
    assert rc == 2, (rc, out[-800:])


@pytest.mark.parametrize("kind", ["web", "server", "java", "docs"])
def test_product_commit_is_not_blocked(targets, kind):
    t = targets[kind]
    p = _product_file(t)
    p.write_text(p.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    _git(t, "add", str(p.relative_to(t)))
    g = subprocess.run([sys.executable, "-X", "utf8", str(t / ".claude" / "scripts" / "lib" / "independent_verifier.py"), "regression-gate"],
                       cwd=str(t), env=dict(os.environ, CLAUDE_PROJECT_DIR=str(t), PYTHONUTF8="1"), capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=600)      # 대상의 가벼운 제품 게이트 (실제 순서: 게이트 → 커밋)
    rc, out = _pre(t, "Bash", {"command": 'git commit -m "제품 수정"'})
    assert rc == 0, (rc, out[-600:], g.stdout[:1500], g.stderr[-400:])
    assert "guide.txt" not in out                                   # 키트 전용 동반 문서 규칙이 대상 커밋에 걸리지 않음
    _git(t, "reset", "-q", "HEAD")


def test_kit_doc_rule_not_applied_to_target_setup_folder(targets):
    """대상이 자기 setup/·scripts 폴더를 가져도 키트 배포 문서(guide.txt·BUILD.md)를 요구하지 않는다 (키트에서만 적용)."""
    t = targets["docs"]
    _w(t / "setup" / "modules" / "01-install.bat", "@echo off\r\n")
    _git(t, "add", "setup/modules/01-install.bat")
    try:
        rc, out = _pre(t, "Bash", {"command": 'git commit -m "설치 스크립트"'})
        assert "guide.txt" not in out and "BUILD.md" not in out, (rc, out[-800:])
    finally:
        _git(t, "reset", "-q", "HEAD")
        shutil.rmtree(t / "setup")


@pytest.mark.parametrize("kind", KINDS)
def test_session_start_rules_short_and_only_in_target(targets, kind):
    t = targets[kind]
    bash = shutil.which("bash")
    assert bash
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(t))
    r = subprocess.run([bash, str(t / "plugins" / "exec_orch" / "hooks" / "hook-00-init.sh")], capture_output=True,
                       text=True, encoding="utf-8", errors="replace", env=env, cwd=str(t), timeout=120)
    lines = r.stdout.splitlines()
    i = next(n for n, x in enumerate(lines) if x.startswith("[전파 대상 규칙]"))
    block = lines[i:i + 10]
    assert any("제품 개발만" in x for x in block) and any("신고함" in x for x in block)
    rules = lines[i:]
    rules = rules[:next((n for n, x in enumerate(rules) if not x.strip()), len(rules))]   # 31차 T1: 규칙 블록(첫 빈 줄 전까지)만
    assert len(rules) <= 10, rules


def test_kit_repo_gets_no_rules_and_no_block():
    sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
    import target_scope as ts
    assert ts.session_rules(ROOT) == ""
    assert ts.kit_owned(ROOT, ROOT / ".claude" / "hooks" / "tool-dispatch.py") is False


def test_broken_manifest_does_not_block_and_says_unknown(targets):
    t = targets["server"]
    man_p = t / ".claude" / "state" / "kit-merge-manifest.json"
    keep = man_p.read_bytes()
    try:
        man_p.write_text("{깨짐", encoding="utf-8")
        rc, out = _pre(t, "Edit", {"file_path": str(t / ".claude" / "hooks" / "tool-dispatch.py"), "old_string": "a", "new_string": "b"})
        assert rc == 0 and "확인 못 함" in out, (rc, out[-800:])
    finally:
        man_p.write_bytes(keep)


def test_inbox_report_is_collected_once_and_partial_line_waits(targets, tmp_path):
    t = targets["web"]
    r = subprocess.run([sys.executable, "-X", "utf8", str(t / ".claude" / "scripts" / "lib" / "target_scope.py"), "report",
                        "상태줄이 느림", ".claude/statusline.sh"], cwd=str(t), env=dict(os.environ, CLAUDE_PROJECT_DIR=str(t)),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.returncode == 0, r.stderr
    inbox = t / ".claude" / "state" / "kit-inbox.jsonl"
    with open(inbox, "ab") as f:
        f.write('{"symptom": "반쯤 쓴'.encode("utf-8"))           # 끝줄이 아직 덜 써짐
    sys.path.insert(0, str(ROOT / ".claude" / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("mtt_inbox", MTT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    kit = tmp_path / "kit"
    (kit / ".claude" / "scripts").mkdir(parents=True)
    shutil.copytree(ROOT / ".claude" / "scripts" / "lib", kit / ".claude" / "scripts" / "lib")
    first = m._collect_inbox(t, kit)
    assert first.startswith("신고함: 새 1건"), first
    got = [json.loads(x) for x in next((kit / ".claude" / "state" / "target-inbox").glob("*.jsonl")).read_text(encoding="utf-8").splitlines()]
    assert got[0]["symptom"] == "상태줄이 느림" and got[0]["file"] == ".claude/statusline.sh" and got[0]["at"]
    assert m._collect_inbox(t, kit) == "신고함: 새 신고 없음"
    with open(inbox, "ab") as f:
        f.write(' 줄"}\n'.encode("utf-8"))                        # 줄이 끝나면 다음 전파에 읽힘
    assert m._collect_inbox(t, kit).startswith("신고함: 새 1건")
    assert inbox.exists()                                         # 대상 파일은 지우지 않음


def test_no_project_name_or_kind_branching_in_code():
    """구분은 키트 저장소인가/아닌가 하나뿐 — 판정 코드에 프로젝트 이름·종류 분기 문자열 없음."""
    bad = ["ifrs", "icmai", "lotto", "resume", "react", "spring", "java", "django", "flask", "node", "web", "server", "앱", "웹", "서버"]
    for rel in (".claude/scripts/lib/target_scope.py", ".claude/hooks/tool/block_kit_file_edit.py"):
        code = "\n".join(x for x in (ROOT / rel).read_text(encoding="utf-8").splitlines() if not x.lstrip().startswith("#"))
        code = code.split('"""', 2)[-1]                           # 모듈 설명 문서 제외
        low = code.lower()
        hit = [w for w in bad if w in low]
        assert not hit, (rel, hit)


def test_review_exceptions_and_protections(targets):
    """5줄 독립 검토 반영: #1 루트 문서 허용 · #2 고정 목록 허용 · #3 전파 기록·고정 목록 거부 · #4 disableAllHooks 거부 ·
    #7 대소문자·/c/ 경로 · #9 NotebookEdit · 서버 이름 main.py 제품 파일 허용(종전 이름만으로 거부)."""
    t = targets["server"]
    ok = lambda tool, ti: _pre(t, tool, ti)
    assert ok("Edit", {"file_path": str(t / "CLAUDE.md"), "old_string": "a", "new_string": "b"})[0] == 0
    assert ok("Write", {"file_path": str(t / "app" / "config.py"), "content": "X = 1\n"})[0] == 0
    for rel in (".claude/state/kit-merge-manifest.json", ".claude/state/kit-merge-pin.txt"):
        rc, out = ok("Write", {"file_path": str(t / rel), "content": "{}"})
        assert rc == 2 and "전파 기록·고정 목록" in out, (rel, rc, out[-500:])
    rc, out = ok("Write", {"file_path": str(t / ".claude" / "settings.local.json"), "content": '{"disableAllHooks": true}'})
    assert rc == 2 and "disableAllHooks" in out, (rc, out[-500:])
    assert ok("Write", {"file_path": str(t / ".claude" / "settings.local.json"), "content": '{"env": {"A": "1"}}'})[0] == 0
    kit = t / ".claude" / "hooks" / "tool-dispatch.py"
    # 같은 파일을 가리키는 다른 표기 — Windows = 대소문자·/c/ 꼴 · POSIX 는 대소문자가 다르면 다른 파일이라 /./ 와 // 표기로
    same = ((str(kit).upper(), "/" + str(kit)[0].lower() + str(kit)[2:].replace("\\", "/")) if os.name == "nt"
            else (str(kit).replace("/.claude/", "/./.claude//"), str(kit.parent / ".." / "hooks" / kit.name)))
    for p in same:
        rc, out = ok("Edit", {"file_path": p, "old_string": "a", "new_string": "b"})
        assert rc == 2 and "키트에서 고치세요" in out, (p, rc, out[-500:])
    rc, out = ok("NotebookEdit", {"notebook_path": str(kit), "new_source": "x"})
    assert rc == 2 and "키트에서 고치세요" in out, (rc, out[-500:])
    pin = t / ".claude" / "state" / "kit-merge-pin.txt"
    pin.write_text(".claude/hooks/tool-dispatch.py\n", encoding="utf-8")
    try:
        assert ok("Edit", {"file_path": str(kit), "old_string": "a", "new_string": "b"})[0] == 0
    finally:
        pin.unlink()


def test_design_review_31_bypasses_closed(targets):
    """설계 검증 31차 반례: D3 MultiEdit · D2 설정의 키트 훅 등록 삭제·이스케이프 disableAllHooks·깨진 JSON ·
    D8 NTFS 대체 스트림 · D9 전파 상태 파일(kit-merge-*) — 모두 거부 · 프로젝트 고유 설정 변경과 프로젝트 훅 삭제는 허용."""
    t = targets["web"]
    kit = t / ".claude" / "hooks" / "tool-dispatch.py"
    rc, out = _pre(t, "MultiEdit", {"file_path": str(kit), "edits": [{"old_string": "a", "new_string": "b"}]})
    assert rc == 2 and "키트에서 고치세요" in out, (rc, out[-500:])
    rc, out = _pre(t, "Edit", {"file_path": str(kit) + "::$DATA", "old_string": "a", "new_string": "b"})
    assert rc == 2 and "키트에서 고치세요" in out, (rc, out[-500:])
    for rel in (".claude/state/kit-merge-provenance.json", ".claude/state/kit-merge-recovery.jsonl"):
        rc, out = _pre(t, "Write", {"file_path": str(t / rel), "content": "{}"})
        assert rc == 2 and "전파 기록" in out, (rel, rc, out[-500:])
    st = t / ".claude" / "settings.json"
    rc, out = _pre(t, "Write", {"file_path": str(st), "content": '{"hooks": {}}'})
    assert rc == 2 and "키트 훅 등록 삭제" in out, (rc, out[-500:])
    rc, out = _pre(t, "Write", {"file_path": str(st), "content": '{"disable\\u0041llHooks": true}'})
    assert rc == 2 and "disableAllHooks" in out, (rc, out[-500:])
    rc, out = _pre(t, "Write", {"file_path": str(st), "content": '{"hooks": '})
    assert rc == 2 and "JSON 이 깨짐" in out, (rc, out[-500:])
    cur = json.loads(st.read_text(encoding="utf-8"))
    cur["env"] = dict(cur.get("env") or {}, MY_APP_PORT="3000")
    assert _pre(t, "Write", {"file_path": str(st), "content": json.dumps(cur)})[0] == 0
    loc = t / ".claude" / "settings.local.json"
    own = {"hooks": {"PostToolUse": [{"matcher": "Write", "hooks": [{"type": "command", "command": "npm run lint"}]}]}}
    loc.write_text(json.dumps(own), encoding="utf-8")
    try:
        assert _pre(t, "Write", {"file_path": str(loc), "content": '{"hooks": {}}'})[0] == 0   # 프로젝트가 만든 훅 삭제는 허용
    finally:
        loc.unlink()


def test_inbox_rewritten_file_is_read_from_start(tmp_path):
    """31차 D4: 신고함을 비우고 다시 써서 크기가 이전 위치보다 커져도 앞부분이 바뀌었으면 처음부터 읽는다 (종전 30건 중 26건 유실)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ts_d4", ROOT / ".claude" / "scripts" / "lib" / "target_scope.py")
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    inbox = tmp_path.joinpath(*ts.INBOX_REL)
    inbox.parent.mkdir(parents=True)
    line = lambda i: json.dumps({"at": "t", "symptom": "s%02d" % i, "file": "f"}) + "\n"
    inbox.write_text("".join(line(i) for i in range(4)), encoding="utf-8")
    items, mark = ts.read_reports(tmp_path, "0")
    assert [x["symptom"] for x in items] == ["s00", "s01", "s02", "s03"]
    inbox.write_text("".join(line(i) for i in range(10, 40)), encoding="utf-8")     # 비운 뒤 30건
    items, _ = ts.read_reports(tmp_path, mark)
    assert len(items) == 30 and items[0]["symptom"] == "s10"
    inbox.write_text("".join(line(i) for i in range(4)) + line(4), encoding="utf-8")  # 같은 앞부분 + 1건 = 새 1건만
    assert [x["symptom"] for x in ts.read_reports(tmp_path, mark)[0]] == ["s04"]


def test_design_review_32_w1_hook_registration_change_denied(tmp_path):
    """32차 W1: 키트 훅 등록의 command 만 남기고 matcher·이벤트 키·type·timeout 을 바꿔 사실상 끄는 것도 거부 ·
    프로젝트 훅 추가와 env 변경은 허용."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("ts_w1", ROOT / ".claude" / "scripts" / "lib" / "target_scope.py")
    ts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ts)
    man = tmp_path.joinpath(".claude", "state", "kit-merge-manifest.json")
    man.parent.mkdir(parents=True)
    man.write_text(json.dumps({".claude/hooks/tool-dispatch.py": "x"}), encoding="utf-8")   # 실제 형식 = 경로 → 해시
    cmd = 'python -X utf8 "$CLAUDE_PROJECT_DIR/.claude/hooks/tool-dispatch.py" pre'
    base = {"hooks": {"PreToolUse": [{"matcher": "Edit|Write|Bash", "hooks": [{"type": "command", "command": cmd, "timeout": 30}]}]}}
    st = tmp_path / ".claude" / "settings.json"
    st.write_text(json.dumps(base), encoding="utf-8")

    def verdict(d):
        return ts._settings_verdict(tmp_path, ".claude/settings.json", json.dumps(d))[0]

    import copy
    for change in ("matcher", "event", "type", "timeout"):
        d = copy.deepcopy(base)
        g = d["hooks"]["PreToolUse"][0]
        if change == "matcher":
            g["matcher"] = "NeverMatches"
        elif change == "event":
            d["hooks"] = {"PreToolUseX": d["hooks"]["PreToolUse"]}
        elif change == "type":
            g["hooks"][0]["type"] = "prompt"
        else:
            g["hooks"][0]["timeout"] = 0.001
        assert verdict(d) == "deny", change
    d = copy.deepcopy(base)
    d["env"] = {"MY_APP_PORT": "3000"}
    d["hooks"]["PostToolUse"] = [{"matcher": "Write", "hooks": [{"type": "command", "command": "npm run lint"}]}]
    assert verdict(d) == "allow"


def test_design_review_32_w5_inbox_symptoms_shown(tmp_path):
    """32차 W5: 모은 신고를 건수만이 아니라 증상·파일까지 전파 출력에 보인다 (앞 5건 + 나머지 건수)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mtt_w5", os.environ.get("W5_MTT_PATH") or MTT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    t, kit = tmp_path / "tgt", tmp_path / "kit"
    inbox = t / ".claude" / "state" / "kit-inbox.jsonl"
    inbox.parent.mkdir(parents=True)
    rows = [{"at": "t", "symptom": "증상%02d" % i, "file": "f%02d.py" % i} for i in range(7)]
    inbox.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    (kit / ".claude" / "scripts").mkdir(parents=True)
    shutil.copytree(ROOT / ".claude" / "scripts" / "lib", kit / ".claude" / "scripts" / "lib")
    out = m._collect_inbox(t, kit)
    assert out.startswith("신고함: 새 7건")
    assert "증상00 (f00.py)" in out and "증상04 (f04.py)" in out and "증상05" not in out and "외 2건" in out


def test_design_review_32_w7_retired_list_cleared_on_failure(tmp_path):
    """32차 W7: 은퇴 목록을 못 쓰면(스냅샷 빈 목록·쓰기 오류) 옛 목록을 지운다 — 남으면 다시 들어온 키트 파일이 수정 허용됨."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("mtt_w7", os.environ.get("W7_MTT_PATH") or MTT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    p = tmp_path / ".claude" / "state" / "kit-merge-retired.json"
    p.parent.mkdir(parents=True)
    p.write_text(json.dumps([".claude/hooks/back.py"]), encoding="utf-8")

    class Empty:
        def paths(self, tree):
            return []
    m._write_retired(tmp_path, {".claude/hooks/back.py": "x"}, Empty())
    assert not p.exists()


def test_design_review_32_w2_shell_write_to_kit_file_denied(tmp_path, monkeypatch):
    """32차 W2: Bash·PowerShell 로 키트 파일 쓰기·삭제·전파 기록 삭제는 거부 · 읽기·제품 파일 쓰기·확정 못 하는 대상은 통과."""
    import importlib.util
    hook = os.environ.get("W2_HOOK_PATH") or str(ROOT / ".claude" / "hooks" / "tool" / "block_kit_file_edit.py")
    sys.path[:0] = [str(ROOT / ".claude" / "hooks" / "prompt"), str(ROOT / ".claude" / "scripts" / "lib")]
    spec = importlib.util.spec_from_file_location("bkfe_w2", hook)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    t = tmp_path / "proj"
    (t / ".claude" / "hooks").mkdir(parents=True)
    (t / ".claude" / "hooks" / "guard.py").write_text("x", encoding="utf-8")
    (t / ".claude" / "state").mkdir(parents=True)
    (t / ".claude" / "state" / "kit-merge-manifest.json").write_text(json.dumps({".claude/hooks/guard.py": "h"}), encoding="utf-8")
    (t / "app").mkdir()
    monkeypatch.setattr(m, "REPO", str(t))
    monkeypatch.chdir(t)

    class C:
        def __init__(self, tool, cmd):
            self.payload = {"tool_name": tool, "tool_input": {"command": cmd}, "session_id": "w2"}

    def rc(tool, cmd):
        r = m.run(C(tool, cmd))
        return r.rc if r is not None else 0

    assert rc("Bash", "echo x > .claude/hooks/guard.py") == 2
    assert rc("Bash", "rm .claude/state/kit-merge-manifest.json") == 2
    assert rc("PowerShell", "Set-Content -Path .claude/hooks/guard.py -Value 1") == 2
    assert rc("Bash", "cat .claude/hooks/guard.py") == 0
    assert rc("Bash", "echo x > app/main.py") == 0
    assert rc("Bash", "echo x > $F") == 0


def test_lazy_targets_failed_build_reraises_same_error(tmp_path, monkeypatch):
    """99차: 지연 생성이 실패하면 같은 종류의 다음 접근이 반쯤 남은 폴더 때문에 FileExistsError 로 원인을 가렸다 → 같은 예외를 다시"""
    import sys as _sys
    mod = _sys.modules[__name__]
    calls = []

    def boom(base, kind):
        calls.append(kind)
        (base / kind).mkdir()                       # 실제 첫 동작(mkdir) 뒤 실패하는 경우 재현
        raise AssertionError("merge 실패 " + kind)

    monkeypatch.setattr(mod, "_build_target", boom)
    lt = mod._LazyTargets(tmp_path)
    for _ in range(2):
        with pytest.raises(AssertionError, match="merge 실패 server"):
            lt["server"]
    assert calls == ["server"]                      # 두 번째는 다시 만들지 않고 같은 사유
