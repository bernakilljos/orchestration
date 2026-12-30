"""설계 검증 33차 #4: 설치가 .claude 를 통째로 복사해 키트 전용 규칙(scope: kit)도 대상에 들어갔다 →
target_scope.prune_kit_rules 가 «키트에서 scope: kit 이고 키트 판과 바이트가 같은» 사본만 지운다 · install.sh 가 복사 뒤 부른다.
환경 변수 TS_PATH 로 옛 판 지정 (역검증)."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"
sys.path.insert(0, str(LIB))
_spec = importlib.util.spec_from_file_location("ts_prune", os.environ.get("TS_PATH") or LIB / "target_scope.py")
ts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ts)

KIT_ONLY = b"---\nscope: kit\n---\n# kit only\n"
COMMON = b"# common\n"


def _kit(tmp: Path) -> Path:
    k = tmp / "kit"
    (k / ".claude" / "rules").mkdir(parents=True)
    (k / ".claude" / "rules" / "kit-only.md").write_bytes(KIT_ONLY)
    (k / ".claude" / "rules" / "edited.md").write_bytes(KIT_ONLY)
    (k / ".claude" / "rules" / "common.md").write_bytes(COMMON)
    return k


def test_prune_removes_only_identical_kit_only_copies(tmp_path):
    k, t = _kit(tmp_path), tmp_path / "tgt"
    shutil.copytree(k / ".claude", t / ".claude")
    (t / ".claude" / "rules" / "edited.md").write_bytes(KIT_ONLY + b"- target edit\n")
    (t / ".claude" / "rules" / "own.md").write_bytes(b"---\nscope: kit\n---\n# target own\n")
    assert ts.prune_kit_rules(k, t) == ["kit-only.md"]
    assert sorted(p.name for p in (t / ".claude" / "rules").glob("*.md")) == ["common.md", "edited.md", "own.md"]


def test_prune_never_touches_kit_itself(tmp_path):
    k = _kit(tmp_path)
    assert ts.prune_kit_rules(k, k) == []
    assert (k / ".claude" / "rules" / "kit-only.md").exists()


@pytest.mark.skipif(shutil.which("bash") is None or shutil.which("tar") is None, reason="bash/tar 없음")
def test_install_sh_copy_block_prunes_kit_only_rules(tmp_path):
    k, t = _kit(tmp_path), tmp_path / "tgt"
    shutil.copytree(LIB, k / ".claude" / "scripts" / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    s = (ROOT / "install.sh").read_bytes().decode("utf-8").replace("\r\n", "\n")
    blk = s[s.index("# >>> kit-copy"):s.index("# <<< kit-copy")]
    sh = tmp_path / "copy.sh"
    sh.write_text("set -e\nSCRIPT_DIR=\"$1\"\nTARGET=\"$2\"\n" + blk + "echo COPIED\n", encoding="utf-8", newline="\n")
    r = subprocess.run([shutil.which("bash"), str(sh), k.as_posix(), t.as_posix()], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (t / ".claude" / "rules" / "common.md").exists() and not (t / ".claude" / "rules" / "kit-only.md").exists()


def _with_settings(tmp):
    k = _kit(tmp)
    (k / ".claude" / "scripts").mkdir(exist_ok=True)
    for f in ("settings.json", "scripts/kit-only-hooks.json"):
        shutil.copy(ROOT / ".claude" / f, k / ".claude" / f)
    t = tmp / "tgt"
    shutil.copytree(k / ".claude", t / ".claude")
    return k, t


def test_fresh_copy_loses_only_the_kit_only_start_hooks(tmp_path):
    """R1149 항목 5: 새 설치는 settings.json 을 통째로 복사해 다음 전파 전까지 11개가 대상에서 돌았다."""
    k, t = _with_settings(tmp_path)
    r = subprocess.run([sys.executable, "-X", "utf8", str(LIB / "target_scope.py"), "prune-kit-rules", str(k), str(t)], capture_output=True, text=True, encoding="utf-8", timeout=60)
    want = json.loads((ROOT / ".claude/scripts/kit-only-hooks.json").read_text(encoding="utf-8"))["SessionStart"]
    old, new = (json.loads((d / ".claude" / "settings.json").read_text(encoding="utf-8")) for d in (k, t))
    cmds = lambda s: [h["command"] for m in s["hooks"]["SessionStart"] for h in m["hooks"]]
    assert (r.returncode, "시작 훅 정리 11개" in r.stdout, cmds(new)) == (0, True, [c for c in cmds(old) if not any("/" + w in c for w in want)])
    old["hooks"].pop("SessionStart"), new["hooks"].pop("SessionStart")
    assert old == new


def test_edited_target_settings_and_the_kit_itself_are_left_alone(tmp_path):
    k, t = _with_settings(tmp_path)
    p = t / ".claude" / "settings.json"
    p.write_bytes(p.read_bytes() + b"\n")
    before = p.read_bytes()
    assert (ts.prune_kit_hooks(k, t), ts.prune_kit_hooks(k, k), p.read_bytes() == before) == (0, 0, True)


def test_failed_prune_is_told_apart_from_nothing_to_do(tmp_path, capsys):
    """목록을 못 읽어도 «정리 0개» 만 나와 키트 전용 훅이 대상에 남은 것을 알 수 없었다."""
    k, t = _with_settings(tmp_path)
    (k / ".claude/scripts/kit-only-hooks.json").unlink()
    assert (ts.prune_kit_hooks(k, t), "FileNotFoundError" in capsys.readouterr().err) == (0, True)
    (t / ".claude/settings.json").unlink()
    assert (ts.prune_kit_hooks(k, t), capsys.readouterr().err) == (0, "")
