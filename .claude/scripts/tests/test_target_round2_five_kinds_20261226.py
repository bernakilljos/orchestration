"""R1149 2차 묶음 시험 — «시험 (묶음마다): 구조가 다른 가짜 프로젝트 5종에 전파» (12-26 결함 점검 영역5 #4: 2차 묶음 시험이 5종을 안 씀).

웹 화면 / 서버 / Java / 문서만 / git 이 아닌 폴더에 실제 merge-to-target 으로 전파한 뒤 대상마다:
- 항목 4: 대상이 항상 읽는 규칙(.claude/rules/*.md 중 paths 조건 없음) 합계 15,000자 이하 · 키트 전용 규칙(scope: kit) 없음
- 항목 6: 대상의 prompt-dispatch 가 예약된 키트 점검 반복(10분 결함 점검)은 막고, 제품 작업 예약·사람이 직접 넣은 같은 문장은 막지 않음
키트가 아직 커밋하지 않은 판이면 전파는 커밋된 판만 보내므로 이번 묶음 파일(규칙·훅)을 작업본에서 덧씌운다
(게이트 스냅샷처럼 커밋된 판에서는 덧씌울 것이 없어 그대로 = 실제 전파 결과)."""
import glob
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MTT = ROOT / ".claude" / "scripts" / "merge-to-target.py"
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import target_scope  # noqa: E402

KINDS = ["web", "server", "java", "docs", "nogit"]
LIMIT = 15000
OVERLAY = [".claude/scripts/lib/target_scope.py", ".claude/hooks/prompt-dispatch.py",
           ".claude/hooks/prompt/user_prompt_auto_planner.py"]
KIT_LOOP = "[LOOP] [10분 주기 결함 전수 점검] 영역 0 디스크 점검"
PRODUCT_LOOP = "[LOOP] 주문 API 응답 시간 측정 후 느린 쿼리 개선"


def _w(p: Path, text: str) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _git(cwd, *a):
    r = subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "core.autocrlf=false", *a],
                       cwd=str(cwd), capture_output=True, text=True, encoding="utf-8", errors="replace")
    assert r.returncode == 0, (a, r.stderr[-800:])


def _make(t: Path, kind: str) -> None:
    files = {"web": {"package.json": '{"name": "w"}\n', "src/App.jsx": "export default 1\n"},
             "server": {"requirements.txt": "flask\n", "app/main.py": "def h():\n    return 1\n"},
             "java": {"pom.xml": "<project/>\n", "src/main/java/App.java": "public class App {}\n"},
             "docs": {"docs/guide.md": "# 안내\n"},
             "nogit": {"main.py": "print(1)\n"}}[kind]
    for rel, txt in files.items():
        _w(t / rel, txt)


def _overlay_rules(t: Path) -> None:
    """작업본 규칙으로 맞춤: 공통 규칙은 작업본 내용 · 키트 전용(scope: kit)은 복사하지 않음 (커밋된 판이면 이미 같음).
    45차 D6: 키트 전용 사본을 조건 없이 지우면 실제 전파가 남기는 것(대상이 고친 사본 = scope-kept)을 가렸다 →
    전파가 놓은 그대로(HEAD 판 바이트)인 사본만 지운다 (merge-to-target scope 정리와 같은 조건)."""
    rules = t / ".claude" / "rules"
    rules.mkdir(parents=True, exist_ok=True)
    for p in glob.glob(str(ROOT / ".claude" / "rules" / "*.md")):
        name = os.path.basename(p)
        data = Path(p).read_bytes()
        dst = rules / name
        if target_scope.is_kit_scope(".claude/rules/" + name, data):
            # 실제 전파와 같게: 전파가 놓은 그대로의 사본(HEAD 판과 같은 바이트)만 지우고, 대상이 고친 사본은 남긴다(scope-kept)
            if dst.exists():
                head = subprocess.run(["git", "show", "HEAD:.claude/rules/" + name], cwd=str(ROOT), capture_output=True)
                if head.returncode == 0 and dst.read_bytes() in (head.stdout, data):
                    dst.unlink()
            continue
        elif not dst.exists() or dst.read_bytes() != data:
            dst.write_bytes(data)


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
    for rel in OVERLAY:
        src = (ROOT / rel).read_bytes()
        dst = t / rel
        if not dst.exists() or dst.read_bytes() != src:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src)
    _overlay_rules(t)
    return t


class _LazyTargets(dict):
    """12-27 ba92800a: 시험 1건에도 5종 전부를 실제 merge-to-target 으로 만들던 것(test_target_product_only 와 같은 결함 ·
    그쪽 [server] setup 150s 실측) → 처음 쓰는 종류만 만든다 (결과·판정 동일 · 종류끼리 공유 상태 없음)"""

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
    return _LazyTargets(tmp_path_factory.mktemp("round2_five"))


def _always_read(t: Path):
    total, names = 0, []
    for p in sorted(glob.glob(str(t / ".claude" / "rules" / "*.md"))):
        txt = Path(p).read_bytes().decode("utf-8", "replace").replace("\r\n", "\n").lstrip("﻿")
        if txt.startswith("---\n") and txt.find("\n---", 3) > 0 and \
                any(ln.startswith("paths:") for ln in txt[4:txt.find("\n---", 3)].split("\n")):
            continue
        total += len(txt)
        names.append(os.path.basename(p))
    return total, names


@pytest.mark.parametrize("kind", KINDS)
def test_round2_always_read_rules_under_limit(targets, kind):
    total, names = _always_read(targets[kind])
    assert names, "대상에 상시 규칙이 하나도 없음 (전파 실패)"
    assert total <= LIMIT, (total, names)


@pytest.mark.parametrize("kind", KINDS)
def test_round2_no_kit_only_rule_in_target(targets, kind):
    # 45차 D7: 대상 쪽 바이트로만 판정하면 앞머리 없는 옛 사본을 못 잡는다 → 키트 쪽 분류로 키트 전용 이름을 정하고 대상에 있는지 본다
    kit_only = {os.path.basename(p) for p in glob.glob(str(ROOT / ".claude" / "rules" / "*.md"))
                if target_scope.is_kit_scope(".claude/rules/" + os.path.basename(p), Path(p).read_bytes())}
    have = {os.path.basename(p) for p in glob.glob(str(targets[kind] / ".claude" / "rules" / "*.md"))}
    bad = sorted(have & kit_only) + [n for n in sorted(have - kit_only)
                                     if target_scope.is_kit_scope(".claude/rules/" + n, (targets[kind] / ".claude" / "rules" / n).read_bytes())]
    assert (len(kit_only) > 0, bad) == (True, [])


def _dispatch(t: Path, prompt: str) -> dict:
    env = dict(os.environ, CLAUDE_PROJECT_DIR=str(t), PYTHONUTF8="1")
    env.pop("CLAUDE_CODE_SESSION_ID", None)
    payload = {"prompt": prompt, "session_id": "t-round2-five", "transcript_path": str(t / "none.jsonl"),
               "hook_event_name": "UserPromptSubmit", "cwd": str(t)}
    r = subprocess.run([sys.executable, "-X", "utf8", str(t / ".claude" / "hooks" / "prompt-dispatch.py")],
                       input=json.dumps(payload, ensure_ascii=False).encode("utf-8"), cwd=str(t), env=env,
                       capture_output=True, timeout=120)
    try:
        return json.loads(r.stdout.decode("utf-8") or "{}")
    except ValueError:
        return {"_raw": r.stdout.decode("utf-8", "replace")[:300] + r.stderr.decode("utf-8", "replace")[-300:]}


@pytest.mark.parametrize("kind", KINDS)
def test_round2_kit_loop_blocked_in_target(targets, kind):
    out = _dispatch(targets[kind], KIT_LOOP)
    assert out.get("decision") == "block", out


@pytest.mark.parametrize("kind", KINDS)
def test_round2_product_loop_and_human_prompt_not_blocked(targets, kind):
    assert _dispatch(targets[kind], PRODUCT_LOOP).get("decision") != "block"
    assert _dispatch(targets[kind], KIT_LOOP.replace("[LOOP] ", "")).get("decision") != "block"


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
