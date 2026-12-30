"""12-22 4b7ec129 — 전파되는 코드가 읽는 kit 추적 경로(.claude/<이름>)가 전파 범위(TREES) 밖이면 대상에서 조용히 빈 동작.
재현: workflow-run.py 는 전파되는데 .claude/workflows 는 안 가서 IFRS·ICMAI 의 --list = «chains: []» rc 0.
같은 종류 전체(D21): 전파 코드의 «.claude/<이름>» 참조 중 추적 파일이 있는 것은 TREES 안이거나 아래 이유 있는 예외여야 한다."""
import ast
import re
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant
ROOT = Path(__file__).resolve().parents[3]
# 전파하지 않는 이유가 있는 경로 (새로 늘릴 때는 이유를 적는다)
EXEMPT = {
    ".claude/settings.json": "merge-to-target 이 별도 3-way 병합(대상 고유 등록 보존) · 통째 복사 금지",
    ".claude/orca-workers-config.json": "대상 PC 별 워커 상한(로컬 자원 설정) · 없으면 코드 기본값",
    ".claude/design-baseline": "kit 디자인 게이트 전용 기준선",
    # (12-22 삭제: orphan-allow.txt 는 «kit sync-plugins 전용 허용 목록» 이 아니라 TREES 로 전파됨 — 대상 sync-check 가 읽는다)
    ".claude/deploy-config.env.example": "init 이 대상에서 처음 만들 때만 보는 예시 · 대상 고유 설정이 정본",
}


def _consts():
    m = ast.parse((ROOT / ".claude/scripts/merge-to-target.py").read_text(encoding="utf-8"))
    got = {}
    for n in m.body:
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("TREES", "SKIP_PARTS"):
            got[n.targets[0].id] = ast.literal_eval(n.value)
    return got["TREES"], got["SKIP_PARTS"]


def test_every_tracked_path_read_by_propagated_code_is_propagated_or_exempt():
    trees, skip = _consts()
    tracked = set(subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.split("\n"))
    rx = re.compile(r'"\.claude"\s*/\s*"([\w.\-]+)"|\.claude/([\w.\-]+)')
    inside = lambda p: any(p == t or p.startswith(t + "/") for t in trees)
    missing = {}
    for f in sorted(tracked):
        if not f.endswith((".py", ".sh")) or not inside(f) or "/tests/" in f:
            continue
        try:
            text = (ROOT / f).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for a, b in rx.findall(text):
            name = a or b
            p = ".claude/" + name
            if name in skip or inside(p) or p in EXEMPT:
                continue
            if any(x == p or x.startswith(p + "/") for x in tracked):
                missing.setdefault(p, f)
    assert not missing, missing


def test_workflows_tree_is_propagated():
    assert ".claude/workflows" in _consts()[0]


def test_exempt_entries_are_not_also_propagated():
    """예외 목록과 전파 목록이 서로 어긋나면(전파하면서 «전파 안 함» 이유가 남음) 예외 이유가 거짓이 된다.
    실측 12-22: orphan-allow.txt 를 TREES 에 넣은 뒤에도 «kit 전용» 예외가 남아 있었다."""
    trees, _ = _consts()
    both = [p for p in EXEMPT if any(p == t or p.startswith(t + "/") for t in trees)]
    assert not both, both


# 12-22 4b7ec129 같은 종류 확장(D21): «.claude/<이름>» 밖 kit 추적 경로(setup/·docs/·.ai-collab/)도 전파 코드가 참조하면
#   전파 범위 안이거나 이유 있는 예외여야 한다 (.py·.sh 외 .bat·.ps1·.js·.cmd 도 대상). 새 참조가 생기면 이 시험이 잡는다.
OTHER_EXEMPT = {
    ".ai-collab/state.json": "대상별 협업 상태 — 대상이 자기 것을 만든다 (kit 상태를 복사하면 다른 솔루션 원장 혼입)",
    "docs/deploy-history/history.md": "deploy.sh 가 대상에서 새로 쓰는 배포 이력 (kit 이력 복사 금지)",
    "docs/install/README.md": "훅 안내문에 적힌 카탈로그 위치 글자 (읽지 않음 · kit 문서)",
    "setup/modules/01-core.bat": "check-infra-sync 안내문 글자 (kit 인프라 점검용 · 읽지 않음)",
    "setup/modules/05-services.bat": "설치 감사기의 검사 대상 이름 · 대상에 없으면 «파일이 없어 검사하지 않음» 으로 적고 통과 표식을 남기지 않음",
    "setup/modules/03-settings.bat": "hook-00-init 안내문 글자 (전역 설정은 kit 설치기만 배포)",
    "setup/templates/user_style_profile.md": "merge-to-target 이 대상 .claude/state 로 복사 · inject-user-style 1순위가 그 사본",
    "setup/templates/target-CLAUDE.md": "merge-to-target·install 이 키트 스냅샷에서 읽어 대상 루트 CLAUDE.md 로 씀 (R1149 항목 4 · 대상 쪽 코드는 읽지 않음)",
    "setup/templates/settings.template.json": "kit 감사 도구 audit-15-axes 전용 (kit 에서만 실행)",
    "setup/modules/register-official-features-task.ps1":
        "대상 PC 예약 작업 등록 = 시스템 변경(승인 범주) · 대상 전파 여부 미결정 — 대상 훅은 «ps1 not found» WARN 로그만 남김 (12-22 보고)",
}
_KIT_ONLY_DOC_RX = re.compile(r"^docs/(ORCHESTRATION_|ADAPTIVE_|AI_Evolution|adaptive-audit-|architecture-patterns|caching-strategy|upgrade-analysis-)")


def test_other_tracked_paths_read_by_propagated_code_are_propagated_or_exempt():
    trees, _ = _consts()
    tracked = set(subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.split("\n"))
    rx = re.compile(r"(setup/(?:templates|modules)/[\w.\-]+|docs/[\w.\-/]+\.\w+|\.ai-collab/[\w.\-]+)")
    inside = lambda p: any(p == t or p.startswith(t + "/") for t in trees)
    missing = {}
    for f in sorted(tracked):
        if not f.endswith((".py", ".sh", ".bat", ".ps1", ".js", ".cmd")) or not inside(f) or "/tests/" in f:
            continue
        try:
            text = (ROOT / f).read_text(encoding="utf-8", errors="replace").replace("\\\\", "/").replace("\\", "/")
        except OSError:
            continue
        for p in rx.findall(text):
            p = p.rstrip(".")
            if p not in tracked or inside(p) or p in OTHER_EXEMPT or _KIT_ONLY_DOC_RX.match(p):
                continue
            missing.setdefault(p, f)
    assert not missing, missing


def test_other_exempt_entries_still_referenced():
    """이유만 남고 참조가 사라진 예외는 정리 대상 — 예외 목록이 커지기만 하지 않게."""
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, encoding="utf-8").stdout.split("\n")
    blob = ""
    for f in tracked:
        if f.endswith((".py", ".sh", ".bat", ".ps1", ".js", ".cmd")) and "/tests/" not in f and f.startswith((".claude/", "plugins/")):
            try:
                blob += (ROOT / f).read_text(encoding="utf-8", errors="replace").replace("\\", "/")
            except OSError:
                pass
    stale = [p for p in OTHER_EXEMPT if p not in blob]
    assert not stale, stale
