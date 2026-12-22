"""R375 4b7ec129 (2026-12-22) — /install-to 진입점 검증 단계의 거짓 «설치 실패».

재현 [확인 · 임시 대상 실제 실행]: install-to.md 의 실행 스크립트로 새 대상에 설치하면 merge-to-target 적용·init-state-db 는
성공하는데 5단계 `sync-plugins.sh --check` 가 rc=2 (orphan 18) → «설치 실패: sync-check(rc=2)».
원인: 대상의 .claude/commands 등에는 외부 marketplace·_template 생성물 18개가 정상적으로 가지만, 그것을 orphan 에서 빼 주는
허용 목록 `.claude/orphan-allow.txt` 는 정본 전파 목록(merge-to-target.TREES) 밖이라 대상에 가지 않았다.
시험: 정본 전파 규칙(TREES·walk)이 고르는 파일만 임시 대상에 놓고, 대상 자신의 sync-plugins.py --check 로 orphan 을 본다.
"""
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / ".claude" / "scripts"
NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _merge_module():
    spec = importlib.util.spec_from_file_location("mtt_4b7ec129", SCRIPTS / "merge-to-target.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _deployed(m) -> set[str]:
    return {p for t in m.TREES for p in m.walk(ROOT, t)}


def test_orphan_allow_list_is_propagated():
    assert ".claude/orphan-allow.txt" in _deployed(_merge_module())


def test_target_sync_check_has_no_orphans_after_canonical_propagation(tmp_path):
    m = _merge_module()
    target = tmp_path / "대상"
    for rel in sorted(_deployed(m)):
        dst = target / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dst)
    r = subprocess.run([sys.executable, "-X", "utf8", str(target / ".claude" / "scripts" / "sync-plugins.py"), "--check"],
                       cwd=target, capture_output=True, timeout=300, stdin=subprocess.DEVNULL, creationflags=NW)
    out = (r.stdout + r.stderr).decode("utf-8", "replace")
    assert "Orphan 없음" in out and "orphan: 0" in out, out[-3000:]
