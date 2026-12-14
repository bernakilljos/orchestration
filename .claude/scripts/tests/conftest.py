#!/usr/bin/env python3
"""
Pytest fixtures for orchestration_v1 tests.

Provides:
- sample_db: Temporary SQLite database with orca schema
- mock_claude: Mock Anthropic API response
- tmp_project: Temporary kit project directory
- fake_hook_event: Mock hook event (UserPromptSubmit, PostToolUse, etc.)
"""

import pytest
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import Mock, MagicMock
import json
from datetime import datetime

# 시험은 HOME·USERPROFILE 로 격리한다 — 실행한 계정의 CLAUDE_CONFIG_DIR 이 새어 들어오면 실제 계정 폴더를 읽는다 (필요한 시험은 직접 설정)
import os as _os
_os.environ.pop("CLAUDE_CONFIG_DIR", None)

# 자체 main() 러너 스크립트 (test_*(result) 형식) — 직접 실행으로 검증 · pytest 수집 시 fixture 'result' 없음 오류 33건
collect_ignore = ["test_phase2_e2e.py", "test_phase3_auto_e2e.py", "test_phase5_self_healing.py"]

# §86 전파 대상(kit-merge-manifest.json 있음 · kit 에는 없음)에서만 «해당 없음» 을 SKIP 으로 구분.
# kit 에서는 이 규칙이 적용되지 않는다 — 파일이 사라지거나 git 이 깨지면 그대로 FAIL.
_ROOT = Path(__file__).resolve().parents[3]
_KIT_ONLY = {   # 시험 이름 → kit 에만 있고 전파하지 않는 파일
    "test_status_push_never_puts_token_in_git_url": "status-push.ps1",
    "test_remote_commands_gated_and_dashboard_token_free": "status-push.ps1",
    "test_remote_agent_capture_event_gated_r266": "remote-agent.ps1",   # R317: 등록 누락으로 IFRS·ICMAI 에서만 FAIL (R266 이후)
    "test_worker_runs_codex_in_isolated_worktree": "codex-auto.bat",
    "test_dashboard_uses_documented_git_config_env": "dashboard.py",
    "test_global_command_installer_points_at_existing_source": "setup/modules/03-settings.bat",
}
_NEEDS_GIT = {  # git 저장소(HEAD·worktree·ls-files)가 있어야 의미 있는 시험
    "test_sparse_estimate_excludes_large_assets", "test_reservation_and_total_cap_block_creation",
    "test_concurrent_creates_never_overcommit", "test_lifecycle_protects_active_and_retained",
    "test_dead_process_reservation_is_released", "test_tracked_ps1_with_korean_code_have_bom",
    "test_other_owner_repo_still_read_not_false_pass",
}


def _is_git_repo(root):
    import subprocess
    try:
        return subprocess.run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],
                              capture_output=True, text=True, timeout=10).stdout.strip() == "true"
    except (OSError, subprocess.SubprocessError):
        return False


def _mark_timing(items):
    """R824 2단계: 회귀 게이트가 넘긴 시간 민감 시험 목록(과거 «전체 실행에서만 실패» 기록)에 timing 마커 — 실행 순서만 바뀜.
    nodeid 의 경로 기준이 실행 위치마다 달라(저장소 최상위 · .claude/scripts) 파일 경로 끝부분 + 시험 이름으로 대조."""
    raw = _os.environ.get("ORCA_GATE_TIMING_TESTS")
    if not raw:
        return
    try:
        want = [t.replace("\\", "/").split("::", 1) for t in json.loads(raw) if isinstance(t, str) and "::" in t]
    except ValueError:
        return
    for item in items:
        path = Path(str(item.fspath)).as_posix()
        tail = item.nodeid.split("::", 1)[-1]
        if any(path.endswith(f) and tail == n for f, n in want):
            item.add_marker(pytest.mark.timing)


def pytest_collection_modifyitems(config, items):
    _mark_timing(items)
    if not (_ROOT / ".claude" / "state" / "kit-merge-manifest.json").is_file():
        return                                    # kit 또는 전파 대상 아님 → 기존 판정 그대로
    git_ok = None
    for item in items:
        name = item.name.split("[")[0]
        need = _KIT_ONLY.get(name)
        if need and not (_ROOT / need).exists():
            item.add_marker(pytest.mark.skip(reason=f"해당 없음: kit 전용 파일 {need} 은 전파 대상에 없음"))
        elif name in _NEEDS_GIT:
            if git_ok is None:
                git_ok = _is_git_repo(_ROOT)
            if not git_ok:
                item.add_marker(pytest.mark.skip(reason="해당 없음: 전파 대상이 git 저장소가 아님"))


@pytest.fixture(autouse=True)
def _fixed_commit_memory(monkeypatch):
    """시험 결과가 실행 PC 의 가상 메모리에 좌우되지 않게 고정 (2026-11-05: 90% 근처에서 게이트 의존 시험 18건이 갈렸다).
    메모리 게이트 자체를 시험하는 경우는 각 시험이 commit_memory 를 다시 바꾸거나 cm 을 직접 넘긴다."""
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"measured": True, "used_gb": 8.0, "limit_gb": 32.0,
                                                      "free_gb": 24.0, "phys_free_gb": 24.0, "percent": 25.0})
    monkeypatch.delenv("ORCA_MIN_COMMIT_FREE_GB", raising=False)
    monkeypatch.delenv("ORCA_MAX_COMMIT_PERCENT", raising=False)
    # R824 12-14: 게이트 범위·운영자 조정 변수가 바깥에서 새어 와도 시험 결과가 바뀌지 않게 (정본 목록 = independent_verifier)
    try:
        import independent_verifier as _iv
        for _k in (*_iv.GATE_SCOPE_ENV, *_iv.GATE_OPERATOR_ENV):
            monkeypatch.delenv(_k, raising=False)
    except Exception:  # noqa: BLE001 — 정본을 못 불러오면 최소 목록
        for _k in ("ORCH_GATE_HISTORY_DIR", "ORCH_GATE_WORKTREE"):
            monkeypatch.delenv(_k, raising=False)


@pytest.fixture
def sample_db():
    """Create temporary in-memory SQLite database with orca.db schema."""
    conn = sqlite3.connect(":memory:")
    cursor = conn.cursor()
    
    # Create minimal orca.db schema
    cursor.execute("""
        CREATE TABLE conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id TEXT NOT NULL,
            turn INTEGER NOT NULL,
            role TEXT CHECK(role IN ('user','assistant','tool','system')),
            content TEXT NOT NULL,
            ts TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE workers (
            worker_id TEXT PRIMARY KEY,
            model TEXT,
            status TEXT,
            heartbeat TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            tasks_completed INTEGER DEFAULT 0
        )
    """)
    
    cursor.execute("""
        CREATE TABLE tasks (
            task_id TEXT PRIMARY KEY,
            status TEXT,
            worker_id TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            completed_at TIMESTAMP
        )
    """)
    
    cursor.execute("""
        CREATE TABLE approval_requests (
            task_id TEXT PRIMARY KEY,
            command TEXT,
            category TEXT,
            status TEXT DEFAULT 'waiting_approval',
            requested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture
def mock_claude():
    """Mock Anthropic API response."""
    mock = Mock()
    mock.messages.create.return_value = Mock(
        content=[Mock(text="Test response")],
        stop_reason="end_turn",
        usage=Mock(input_tokens=10, output_tokens=20)
    )
    return mock


@pytest.fixture
def tmp_project():
    """Create temporary project directory with minimal kit structure."""
    tmpdir = tempfile.TemporaryDirectory()
    proj_path = Path(tmpdir.name)
    
    # Create minimal directory structure
    (proj_path / ".claude" / "state").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "logs").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "tasks" / "done").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "tasks" / "locks").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "hooks").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "scripts" / "lib").mkdir(parents=True, exist_ok=True)
    (proj_path / ".claude" / "skills").mkdir(parents=True, exist_ok=True)
    (proj_path / "plugins").mkdir(parents=True, exist_ok=True)
    
    yield proj_path
    tmpdir.cleanup()


@pytest.fixture
def fake_hook_event():
    """Create mock hook event payload."""
    return {
        "event_type": "UserPromptSubmit",
        "session_id": "sess_test_123",
        "timestamp": datetime.now().isoformat(),
        "content": "Test user prompt",
        "role": "user",
        "metadata": {
            "tool_name": "Read",
            "file_path": "/test/path"
        }
    }


@pytest.fixture
def mock_structured_logger(tmp_project):
    """Mock structured logger for testing."""
    logger_state = {"logs": []}
    
    def log(level, message, **kwargs):
        entry = {
            "level": level,
            "message": message,
            "timestamp": datetime.now().isoformat(),
            **kwargs
        }
        logger_state["logs"].append(entry)
    
    logger_state["log"] = log
    return logger_state


# R346 후속 (2026-11-20): 시험 모듈이 임시 kit 사본에서 불러온 모듈이 sys.modules 에 남으면, 뒤에 수집되는 시험의
#   `import state_db` 가 그 사본을 받아 엉뚱한 DB 를 쓴다 (새 clone 전체 실행에서만 · 단독 실행은 통과 → Windows CI 필수 실패).
#   모듈 하나의 수집이 끝날 때마다, kit 밖 임시 폴더에서 온 모듈을 sys.modules 에서 뺀다 (이미 잡은 참조는 그대로라 그 시험엔 영향 없음).
def pytest_collectreport(report):
    import os
    try:
        tmp = Path(tempfile.gettempdir()).resolve()
        root = _ROOT.resolve()
    except OSError:
        return
    for name, mod in list(sys.modules.items()):
        f = getattr(mod, "__file__", None)
        if not f:
            continue
        try:
            p = Path(f).resolve()
        except (OSError, ValueError):
            continue
        if p.is_relative_to(tmp) and not p.is_relative_to(root) and os.sep + ".claude" + os.sep in str(p):
            sys.modules.pop(name, None)
