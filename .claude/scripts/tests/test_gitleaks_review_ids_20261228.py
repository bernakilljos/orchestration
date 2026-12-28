"""R375 USER-URGENT-20261228-1350 — 비밀값 검사에서 협업 원장의 실제 검토 번호만 줄 위치와 무관하게 제외.
임시 저장소에서 실제 훅(pre-commit-secrets.sh)과 실제 gitleaks 실행 파일로 확인한다 (모의 결과 없음). 각 시험의 기대값은 하나.
가짜 키는 실행 때 만든다 — 이 파일에 비밀값 모양의 글자를 두지 않는다.
역검증: GL_HOOK=<옛 훅> 이면 test_real_id_passes 가 실패한다."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests._gitkit import init_repo

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("GL_HOOK") or ROOT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh")
sys.path.insert(0, str(ROOT / ".claude" / "scripts" / "lib"))
import gitleaks_review_ids as gri  # noqa: E402


def _tool():
    for c in (shutil.which("gitleaks"), *(ROOT / ".claude" / "state" / "tools" / n for n in ("gitleaks.exe", "gitleaks")),
              *(Path(os.environ["ORCH_GATE_HISTORY_DIR"]) / "tools" / n for n in ("gitleaks.exe", "gitleaks") if os.environ.get("ORCH_GATE_HISTORY_DIR"))):
        if c and Path(c).is_file():
            return Path(c)
    return None


TOOL, BASH = _tool(), shutil.which("bash")
pytestmark = pytest.mark.skipif(not (TOOL and BASH), reason="gitleaks 또는 bash 없음")
TEXTS = ["첫 지시 본문", "둘째 지시 본문", "셋째 지시 본문"]


def _entropy(s):
    from math import log2
    return -sum(s.count(c) / len(s) * log2(s.count(c) / len(s)) for c in set(s))


def _real_id():
    """검사기가 실제로 잡는(엔트로피 3.5 초과) 검토 번호와 본문."""
    make = gri._key_fn()
    for i in range(2000):
        t = f"지시 본문 {i}"
        k = make("R1", "N1", t)
        if _entropy(k) > 3.6:
            return k, t
    raise AssertionError("표본 없음")


def _fake_hex():
    """검토 번호와 같은 모양(16자리 소문자 16진수)이지만 원장 본문과 맞지 않는 값."""
    for i in range(2000):
        k = hashlib.sha256(f"fake{i}".encode()).hexdigest()[:16]
        if _entropy(k) > 3.6:
            return k
    raise AssertionError("표본 없음")


@pytest.fixture()
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    init_repo(r, user=None)
    (r / "plugins").mkdir()
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "state" / "tools").mkdir(parents=True)
    for f in ("ai-collab-report.py", "lib/gitleaks_review_ids.py"):
        shutil.copyfile(ROOT / ".claude" / "scripts" / f, r / ".claude" / "scripts" / f)
    shutil.copyfile(TOOL, r / ".claude" / "state" / "tools" / TOOL.name)
    os.chmod(r / ".claude" / "state" / "tools" / TOOL.name, 0o755)
    (r / ".ai-collab").mkdir()
    return r


def _ledger(repo, items, history, pad=0):
    d = {"pad": [f"줄{i}" for i in range(pad)], "review_items_seen": {k: {"rid": "R1", "prio": "N1", "text": t} for k, t in items},
         "history": [{"key": k} for k in history]}
    (repo / ".ai-collab" / "state.json").write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _scan(repo):
    """실제 훅 종료 코드 (0 = 통과 · 2 = 차단)."""
    subprocess.run(["git", "add", "--", ".ai-collab", "*.txt", "*.json"], cwd=repo, capture_output=True)
    subprocess.run(["git", "add", "--", ".ai-collab"], cwd=repo, check=True, capture_output=True)
    for f in repo.glob("*.txt"):
        subprocess.run(["git", "add", "--", f.name], cwd=repo, check=True, capture_output=True)
    env = {**os.environ, "CLAUDE_PROJECT_DIR": repo.as_posix(), "PYTHONUTF8": "1"}
    for k in ("GITLEAKS_CONFIG", "GITLEAKS_CONFIG_TOML", "GIT_INDEX_FILE"):
        env.pop(k, None)
    r = subprocess.run([BASH, HOOK.as_posix()], input=json.dumps({"tool_input": {"command": "git commit -m x"}}), cwd=repo, env=env,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
    return r.returncode


def test_real_id_passes(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    assert _scan(repo) == 0


def test_real_id_passes_after_lines_move(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k], pad=700)
    assert _scan(repo) == 0


def test_fake_hex_in_key_field_is_detected(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k, _fake_hex()])
    assert _scan(repo) == 2


def test_fake_hex_registered_with_other_text_is_detected(repo):
    """원장 목록에 끼워 넣어도 본문으로 다시 계산한 값과 다르면 검토 번호가 아니다."""
    f = _fake_hex()
    _ledger(repo, [(f, "아무 본문")], [f])
    assert _scan(repo) == 2


def test_real_id_in_other_field_is_detected(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [])
    p = repo / ".ai-collab" / "state.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["api_key"] = k
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    assert _scan(repo) == 2


def test_secret_on_other_line_of_ledger_is_detected(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    p = repo / ".ai-collab" / "state.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["note"] = "gh" + "p_" + hashlib.sha256(b"x").hexdigest()[:36]
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    assert _scan(repo) == 2


def test_real_id_in_other_file_is_detected(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    (repo / "conf.txt").write_text(f'  "key": "{k}",\n', encoding="utf-8")
    assert _scan(repo) == 2


def test_fake_key_in_other_file_is_detected(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    (repo / "conf.txt").write_text(f'api_key = "{_fake_hex()}"\n', encoding="utf-8")
    assert _scan(repo) == 2


def test_broken_config_falls_back_to_default_scan(repo):
    """설정을 못 읽으면 통과가 아니라 기본 검사로 돌아간다."""
    lib = repo / ".claude" / "scripts" / "lib" / "gitleaks_review_ids.py"
    lib.write_text("import sys\nopen(sys.argv[2], 'w').write('[[broken')\n", encoding="utf-8")
    _ledger(repo, [], [_fake_hex()])
    assert _scan(repo) == 2


def test_repo_own_config_is_not_overridden(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    subprocess.run(["git", "add", "--", ".ai-collab"], cwd=repo, check=True, capture_output=True)
    (repo / ".gitleaks.toml").write_text("[extend]\nuseDefault = true\n", encoding="utf-8")
    assert gri.main([str(repo), str(repo / "x.toml")]) == 3


def test_no_config_file_left_behind(repo):
    k, t = _real_id()
    _ledger(repo, [(k, t)], [k])
    _scan(repo)
    assert list((repo / ".claude" / "state").glob("gitleaks-review-ids.*")) == []
