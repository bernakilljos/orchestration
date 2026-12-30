"""protect-critical-files.sh 이식 — config.py · .env 등 핵심 파일 편집 차단 (exit 2)."""
from __future__ import annotations

from _common import Result, bash_field, bash_read, state_db_names


def _in_kit_repo() -> bool:
    """이 훅이 들어 있는 저장소가 키트인가 (정본 lib/paths.is_kit_repo · 판정 실패 = 키트로 보고 종전처럼 막음)."""
    import os
    import sys
    repo = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", ".."))
    lib = os.path.join(repo, ".claude", "scripts", "lib")
    try:
        if lib not in sys.path:
            sys.path.insert(0, lib)
        import paths  # noqa: PLC0415
        return bool(paths.is_kit_repo(repo))
    except Exception:  # noqa: BLE001
        return True


def run(ctx):
    inp = bash_read(ctx.raw)
    if '"file_path"' not in inp:
        return None
    f = bash_field(inp, "file_path")
    if not f:
        return None
    # JSON 의 \ 와 OS 의 \ 를 모두 / 로, 연속 / 압축
    norm = f.replace("\\\\", "/").replace("\\", "/")
    while "//" in norm:
        norm = norm.replace("//", "/")
    # 예외: .claude/settings*.json 은 Claude 본인이 관리
    if (norm.endswith("/.claude/settings.json") or norm.endswith("/.claude/settings.local.json")
            or norm in (".claude/settings.json", ".claude/settings.local.json")):
        return None
    base = norm[norm.rfind("/") + 1:]
    # 12-26 R1149: 전파 대상(키트 저장소가 아닌 곳)에서는 config.py·main.py·settings.json 이 그 프로젝트의 제품 파일이다
    #   → 이름만으로 막으면 제품 개발이 막혔다 (가짜 서버 프로젝트 app/main.py 수정 거부 실측) · 키트가 넣은 파일이면
    #   block_kit_file_edit 가 따로 막는다 · .env·DB·원장 같은 안전장치는 대상에서도 그대로
    if base in ("config.py", "main.py", "settings.json") and not _in_kit_repo():
        return None
    # 2026-11-08: 승인 상태 DB·Ledger 를 Write/Edit 로 직접 고치는 경로 (스크립트 경유만)
    if base in ("config.py", "settings.json", "main.py", ".env", ".env.local", "deploy-config.env",
                *state_db_names(), "sessions.db", "request-ledger.json"):
        return Result(2, "", "BLOCKED: %s is a protected file. Do not modify.\n" % base)
    return None
