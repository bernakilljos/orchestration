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
# 12-30: 실제 플랜 사용량도 읽지 않는다 — 계정이 주간 99% 에 닿은 새벽 게이트에서 run_dag·라우터 시험 12건이 «멈춤선» 으로 실패했다
#   (사용량이 필요한 시험은 USAGE_RATE_CACHE 나 path 인자로 직접 만든다)
_os.environ["USAGE_RATE_CACHE"] = str(Path(tempfile.gettempdir()) / "orch-test-no-usage" / "rate-limits.json")
# 12-31: claim 시험이 이 PC 의 실제 작업본 목록에 임시 폴더를 등록하지 않게 (시험 프로세스마다 따로 · 끝나면 지움)
_os.environ["AI_COLLAB_SHARED_DIR"] = tempfile.mkdtemp(prefix="orch-test-claims-")
__import__("atexit").register(__import__("shutil").rmtree, _os.environ["AI_COLLAB_SHARED_DIR"], True)
# 12-21 R375 9243a099·d9c3c29a: 명시 실행 컨텍스트 — 시험 모듈 import 전에 설정 · 자식 프로세스는 env 로 상속 ·
#   state_db 감사 훅이 이 컨텍스트의 운영 orca.db 쓰기 연결을 차단(fail closed · 읽기 mode=ro·임시 경로는 허용)
_os.environ["ORCH_RUN_CONTEXT"] = "test"
def _protected_state_db() -> str:
    lib = Path(__file__).resolve().parents[1] / "lib"
    try:
        if str(lib) not in sys.path:
            sys.path.insert(0, str(lib))
        import orch_names as _on   # 파일 이름 정본 1곳 (물리 전환 = 승인 단계)
        name = _on.state_db_filename()
    except Exception:
        name = "orca.db"
    return str(Path(__file__).resolve().parents[3] / ".claude" / "state" / name)


_os.environ.setdefault("ORCH_PROTECTED_STATE_DB", _protected_state_db())
# 12-26 R375 9243a099: 감사 훅을 첫 시험 전에 설치 (종전: env 만 설정 · 훅은 시험 중 누가 state_db 를 import 했을 때만 걸려
#   pytest 주 프로세스·xdist 일꾼의 보호가 import 순서에 좌우) · 실행 출처 run_id = 게이트가 넘긴 값 우선, 직접 pytest 는 새로 만듦
_os.environ.setdefault("ORCH_RUN_ID", __import__("uuid").uuid4().hex)
try:
    _lib = str(Path(__file__).resolve().parents[1] / "lib")
    if _lib not in sys.path:
        sys.path.insert(0, _lib)
    import state_db as _state_db_guard  # noqa: F401  (import 시 감사 훅 설치)
except Exception as _guard_err:   # 12-26 설계 검증 7차 B5: 보호 없이 시험을 돌리지 않는다 (fail closed · 조용한 통과 X)
    raise RuntimeError("[conftest] state_db 감사 훅 설치 실패 — 운영 DB 쓰기 보호 없이 시험을 돌릴 수 없음: %r" % (_guard_err,))


def pytest_runtest_setup(item):
    """12-26 R375 9243a099 · 설계 검증 7차 B2: 실행 출처를 경계에서 명시 채널로 넘긴다 — 자식 프로세스가 PYTEST_* 를 지워도
    ORCH_TEST_ID·ORCH_WORKER_ID 는 상속돼 차단 기록(state_db.write_provenance)에 실린다."""
    _os.environ["ORCH_TEST_ID"] = item.nodeid
    # 12-27 설계 검증 87차 #7: 일꾼 ID = 이 프로세스가 xdist 일꾼일 때만 (config.workerinput) · 일꾼 안에서 띄운 중첩 pytest 는
    #   PYTEST_XDIST_WORKER 를 물려받아 바깥 일꾼 이름이 안쪽 시험 출처로 찍혔다
    _w = (getattr(getattr(item, "config", None), "workerinput", None) or {}).get("workerid")
    if _w:
        _os.environ["ORCH_WORKER_ID"] = _w
    else:
        _os.environ.pop("ORCH_WORKER_ID", None)   # 12-27 리뷰 c42018b0 9243a099: 직렬·중첩에서 물려받은 이전 일꾼 ID 가 남던 것
    # 88차 #5: 이 시험 시작 때 보인 PYTEST_XDIST_WORKER 값 — 자식(conftest 없는 안쪽 xdist 일꾼)이 이와 다른 값을 가지면
    #   물려받은 것이 아니라 진짜 안쪽 일꾼 → state_db.write_provenance 가 그 값을 쓴다 (같으면 물려받은 바깥 값 = 버림)
    _os.environ["ORCH_XDIST_SEEN"] = _os.environ.get("PYTEST_XDIST_WORKER", "")


_ORCH_ID0 = {k: _os.environ.get(k) for k in ("ORCH_TEST_ID", "ORCH_WORKER_ID", "ORCH_XDIST_SEEN")}   # 세션 시작 때 값 (중첩이면 바깥 시험 출처)


def pytest_runtest_logfinish(nodeid, location):
    """12-27 리뷰 c42018b0 9243a099: teardown 이후 출처 수명 — 시험이 끝나면 그 시험 ID 를 세션 시작 값으로 되돌린다
    (다음 setup 전·세션 끝 정리 코드의 기록이 끝난 시험 이름으로 남던 것)."""
    for _k, _v in _ORCH_ID0.items():
        if _v is None:
            _os.environ.pop(_k, None)
        else:
            _os.environ[_k] = _v


def _quiet_git_auto_maintenance(env) -> None:
    """R375 7e65e974: 시험 임시 저장소에서 git 이 commit·fetch 뒤 스스로 띄우는 자동 정리(maintenance --auto·gc --auto) 끔.
    실측: test_review_queue_r375.py 1회에 git maintenance 자식 66개 · 시험 목적과 무관 · 명시 `git maintenance`/`git gc` 호출은 그대로.
    Git 공식 GIT_CONFIG_COUNT/KEY_n/VALUE_n 방식 · 이미 있는 항목은 보존하고 뒤에 덧붙임 · 같은 키가 이미 있으면 그대로 둠."""
    try:
        n = int(env.get("GIT_CONFIG_COUNT") or 0)
    except ValueError:
        return
    have = {env.get(f"GIT_CONFIG_KEY_{i}", "").lower() for i in range(n)}
    for k, v in (("maintenance.auto", "false"), ("gc.auto", "0")):
        if k in have:
            continue
        env[f"GIT_CONFIG_KEY_{n}"], env[f"GIT_CONFIG_VALUE_{n}"] = k, v
        n += 1
    env["GIT_CONFIG_COUNT"] = str(n)


_quiet_git_auto_maintenance(_os.environ)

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
    raw = _os.environ.get("ORCH_GATE_TIMING_TESTS")
    if not raw:
        return
    try:
        # 12-26 b19: 이름 전체의 \\ 를 / 로 바꾸면 매개변수 안 pytest 이스케이프(\\uacf5)가 망가져 한글 매개변수 시험엔
        #   timing 표시가 영원히 안 붙었다 → 파일 경로 부분만 바꾼다 (independent_verifier._nid_slash 와 같은 규칙)
        want = [[t.split("::", 1)[0].replace("\\", "/"), t.split("::", 1)[1]]
                for t in json.loads(raw) if isinstance(t, str) and "::" in t]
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


def _direct_admission(config) -> None:
    """12-22 88e5e94c 1항 연결 결함: 5bcfa6d9 공용 예약 판정(independent_verifier.direct_test_admit)이 운영 호출부 0건이라
    게이트 중 직접 시작한 무거운 pytest 가 예약 없이 돌았다 → 직접 시작한 pytest 의 주 프로세스에서 같은 판정을 부른다.
    게이트 자신의 pytest(ORCH_BATCH_OUTCOMES)·xdist 일꾼·시험 안의 중첩 pytest(_gate_resv_enabled) 는 대상 아님.
    보류 = 기다렸다 재판정(C7 · 지수 대기 · 상한 ORCH_GATE_RESV_WAIT_SEC 게이트와 같음) · 상한 넘김 = 실행 안 함(미예약 실행 X).
    판정기 적재 실패 = 경고 후 실행(판정기 없이는 시험도 못 도는 경우라 막아도 얻는 것이 없음)."""
    if _os.environ.get("ORCH_BATCH_OUTCOMES") or hasattr(config, "workerinput"):
        return
    import time
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("_admit_iv", _ROOT / ".claude/scripts/lib/independent_verifier.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
    except Exception as e:  # noqa: BLE001
        sys.stderr.write(f"[직접 시험 자원 판정] 판정기 적재 실패({type(e).__name__}) — 판정 없이 실행\n")
        return
    here = Path(config.invocation_params.dir)
    # 판정기는 cwd 를 저장소 최상위로 본다(정책 .claude/config 를 cwd 기준으로 읽음) → 위치 인자를 절대 경로로 바꿔 최상위 기준으로 넘김
    # (--ignore 는 config.args 에 없어 빼지 않음 = 예상 시간을 크게 잡는 보수 쪽)
    args = []
    for a in (config.args or []):
        a = str(a)
        head, sep, tail = a.partition("::")
        args.append(str((here / head).resolve()) + sep + tail)
    cwd = _ROOT
    # 12-22 xdist 감사 3-C: 실제 일꾼 수 = 일꾼 목록(tx) 길이 — `--maxprocesses` 는 tx 만 줄이고 numprocesses 는 그대로 둔다
    #   (-n auto --maxprocesses 2 실측: numprocesses 12 · tx 2) · auto/logical 은 configure 전에 xdist 가 이미 정수로 바꿈
    tx = getattr(config.option, "tx", None)
    try:
        n = len(tx) if isinstance(tx, list) and tx else getattr(config.option, "numprocesses", None)
        workers = max(1, int(n)) if isinstance(n, int) or (isinstance(n, str) and n.isdigit()) else 1
    except (TypeError, ValueError):
        workers = 1
    wait_max = float(_os.environ.get("ORCH_GATE_RESV_WAIT_SEC", "1800") or 1800)
    t0, delay, last = time.monotonic(), 5.0, None
    while True:
        ok, why = iv.direct_test_admit(cwd, args, workers)
        if ok:
            if why.startswith("예약함"):
                config._direct_resv = iv
            if last is not None:
                sys.stderr.write(f"[직접 시험 자원 판정] 시작 — {why}\n")
            return
        if why != last:
            sys.stderr.write(f"[직접 시험 자원 판정] 보류 — {why} · 최대 {wait_max:.0f}초 재판정\n")
            last = why
        if time.monotonic() - t0 + delay > wait_max:
            pytest.exit(f"[직접 시험 자원 판정] {wait_max:.0f}초 안에 자원 몫을 얻지 못해 실행 안 함 — {why}", returncode=2)
        time.sleep(delay)
        delay = min(60.0, delay * 2)


@pytest.hookimpl(optionalhook=True)
def pytest_xdist_setupnodes(config, specs):
    """12-23 R375 ae809da9: xdist 일꾼은 execnet 이 `-X utf8` 없이 띄운다 → 주 프로세스가 UTF-8 모드여도 일꾼은 PC 기본 인코딩.
    실측(한국어 Windows): 같은 명령인데 일꾼 0 통과 · `-n 2` 실패 (test_vcs_size_limits 3건 — 자식의 UTF-8 한글 출력을 text=True 로 읽다 cp949 디코딩 실패).
    주 프로세스가 UTF-8 모드일 때만 일꾼 python 에 같은 선택지를 붙인다. 환경 변수는 넣지 않는다(시험이 띄우는 자식의 인코딩은 일꾼 0 실행과 같게) ·
    사용자가 python 을 직접 지정한 일꾼·원격 일꾼은 그대로 · xdist 가 없거나 꺼져 있으면(-p no:xdist) 이 훅은 무시된다(optionalhook)."""
    if not sys.flags.utf8_mode:
        return
    for spec in specs:
        if getattr(spec, "popen", False) and not getattr(spec, "python", None):
            spec.python = '"%s" -X utf8' % sys.executable   # execnet 이 shlex 로 나눔 — 따옴표로 공백 경로 보존


def pytest_unconfigure(config):
    iv = getattr(config, "_direct_resv", None)
    if iv is not None:
        iv._gate_release()


def pytest_configure(config):
    """게이트 밖 pytest 에서 기존 nodeid 플러그인을 재사용해 계약 실행 증거를 남긴다."""
    # 12-24: 격리 게이트(gate-isolated._isolation_env)는 TEMP 가 게이트 전용이라 pytest 기본 «pytest-of-<사용자>\pytest-N» 층이 불필요 ·
    #   그 층 때문에 긴 경로 한도(260) 를 넘던 시험 7건 → 짧은 고유 폴더(mkdtemp) 를 basetemp 로 · xdist 일꾼은 주 프로세스 값을 물려받음
    if _os.environ.get("ORCH_GATE_SHORT_BASETEMP") == "1" and not hasattr(config, "workerinput") and not config.option.basetemp:
        import tempfile as _tf   # 이 함수 뒤쪽 «import tempfile» 이 이름을 지역 변수로 만들어 모듈 이름을 못 씀
        config.option.basetemp = _tf.mkdtemp(prefix="p", dir=_tf.gettempdir())
    _direct_admission(config)
    if _os.environ.get("ORCH_BATCH_OUTCOMES"):
        return
    sid = _os.environ.get("CLAUDE_CODE_SESSION_ID")
    if not sid:
        return
    try:
        import importlib.util
        import json
        import tempfile
        import uuid
        from datetime import datetime, timezone
        spec = importlib.util.spec_from_file_location("_contract_iv", _ROOT / ".claude/scripts/lib/independent_verifier.py")
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
        run_id = uuid.uuid4().hex
        state = _ROOT / ".claude/state/contract-tests/runs"
        state.mkdir(parents=True, exist_ok=True)
        td_obj = tempfile.TemporaryDirectory(prefix="contract-nodeids-")
        td = td_obj.name
        plugin = Path(td) / "contract_nodeids.py"
        plugin.write_text(iv._BATCH_PLUGIN, encoding="utf-8")
        _os.environ["ORCH_BATCH_OUTCOMES"] = str(Path(td) / "outcomes.jsonl")
        _os.environ["ORCH_BATCH_PLANNED"] = str(Path(td) / "planned.json")
        plugin_spec = importlib.util.spec_from_file_location("contract_nodeids", plugin)
        plugin_module = importlib.util.module_from_spec(plugin_spec)
        plugin_spec.loader.exec_module(plugin_module)
        config.pluginmanager.register(plugin_module, "contract_nodeids")
        config._contract_run = (sid, run_id, state, td, td_obj, datetime.now(timezone.utc).isoformat())
        config.pluginmanager.register(_ContractNodeRun(config))
        for old in sorted(state.glob("*.json"), key=lambda p: p.stat().st_mtime)[:-200]:   # 기록은 최근 200회만
            old.unlink(missing_ok=True)
    except Exception:
        if not hasattr(config, "_contract_run"):          # 준비 도중 실패 = 환경 변수를 남기지 않는다 (하위 pytest 오염 방지)
            _os.environ.pop("ORCH_BATCH_OUTCOMES", None)
            _os.environ.pop("ORCH_BATCH_PLANNED", None)
        return


class _ContractNodeRun:
    def __init__(self, config):
        self.config = config

    def pytest_sessionfinish(self, session, exitstatus):
        info = getattr(self.config, "_contract_run", None)
        if not info:
            return
        sid, run_id, state, td, td_obj, started = info
        try:
            import json
            import os
            import re
            from pathlib import Path
            base = Path(__file__).resolve().parents[3]
            session_name = re.sub(r"[^A-Za-z0-9_-]", "_", sid)[:64]
            planned_path = Path(td) / "planned.json"
            outcomes_path = Path(td) / "outcomes.jsonl"
            planned = json.loads(planned_path.read_text(encoding="utf-8")) if planned_path.exists() else {"ids": []}
            outcomes = [json.loads(line) for line in outcomes_path.read_text(encoding="utf-8").splitlines()] if outcomes_path.exists() else []
            files = {}
            planned_files = {}
            results = {}
            for nodeid in planned.get("ids", []):
                node_file = nodeid.split("::", 1)[0].replace("\\", "/")
                node_path = Path(node_file)
                if not node_path.is_absolute():
                    node_path = _ROOT / ".claude/scripts" / node_path if not (_ROOT / node_path).exists() else _ROOT / node_path
                try:
                    rel = node_path.resolve().relative_to(base).as_posix()
                except ValueError:
                    continue
                planned_files.setdefault(rel, []).append(nodeid)
            for row in outcomes:
                nodeid = row.get("id", "")
                when = row.get("when")
                outcome = row.get("outcome")
                if when == "call" or (when == "setup" and outcome in ("failed", "skipped")) or (when == "teardown" and outcome == "failed"):
                    previous = results.get(nodeid)
                    if when == "call" or previous not in ("failed", "error"):
                        results[nodeid] = outcome
            for rel, nodeids in planned_files.items():
                files[rel] = {nodeid: results.get(nodeid, "incomplete") for nodeid in nodeids}
            doc = {"run_id": run_id, "started_at": started, "ended_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
                   "exitstatus": int(exitstatus), "planned": planned.get("ids", []), "files": files}
            target = state / f"{session_name}-{run_id}.json"
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
            os.replace(temp, target)
        except Exception:
            pass
        finally:
            _os.environ.pop("ORCH_BATCH_OUTCOMES", None)
            _os.environ.pop("ORCH_BATCH_PLANNED", None)
            td_obj.cleanup()


@pytest.fixture(autouse=True)
def _fixed_commit_memory(monkeypatch, tmp_path_factory):
    """시험 결과가 실행 PC 의 가상 메모리에 좌우되지 않게 고정 (2026-11-05: 90% 근처에서 게이트 의존 시험 18건이 갈렸다).
    메모리 게이트 자체를 시험하는 경우는 각 시험이 commit_memory 를 다시 바꾸거나 cm 을 직접 넘긴다."""
    lib = str(Path(__file__).resolve().parents[1] / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    # 12-24 R375 재발 방지(임시 검토자 5번): state_db.get_db_path 는 ORCHESTRATION_ROOT 를 먼저 본다 — 격리 게이트는 이 값을
    #   게이트 폴더로 두므로, 바깥 값이 시험으로 새면 게이트 안과 밖의 DB 위치가 달라진다(phase17 ping_pong «skip:DB 없음»).
    #   시험마다 빈 임시 폴더로 고정 · DB 위치가 필요한 시험은 지금처럼 직접 monkeypatch.setenv (이 값보다 뒤라 우선)
    monkeypatch.setenv("ORCHESTRATION_ROOT", str(tmp_path_factory.mktemp("orch_root")))
    import repair_sandbox as sb
    monkeypatch.setattr(sb, "commit_memory", lambda: {"measured": True, "used_gb": 8.0, "limit_gb": 32.0,
                                                      "free_gb": 24.0, "phys_free_gb": 24.0, "percent": 25.0})
    import orch_names as _names
    for _suf in ("MIN_COMMIT_FREE_GB", "MAX_COMMIT_PERCENT"):   # 정본·레거시 이름 둘 다 (운영자 환경이 시험에 새지 않게)
        monkeypatch.delenv(_names.env_name(_suf), raising=False)
        monkeypatch.delenv(_names.legacy_env_name(_suf), raising=False)
    for _suf in _names.ENV_MIGRATED:   # 전환한 이름의 레거시 alias 가 바깥 환경에 남아 있어도 시험 결과가 바뀌지 않게
        monkeypatch.delenv(_names.legacy_env_name(_suf), raising=False)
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
_RESOLVED: dict = {}   # __file__ 문자열 → resolve 결과 (pytest_collectreport 전용 · 프로세스 안 캐시)
_VERDICT: dict = {}    # (__file__, 임시 폴더, kit 위치) → 제거 여부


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
        p = _RESOLVED.get(f)       # 12-19 ae809da9: 같은 파일의 실제 경로는 그대로 → 파일별 1회 (종전 281회×모듈 1,200개 resolve = 수집 7초 + 이 훅 138초)
        if p is None:
            try:
                p = _RESOLVED[f] = Path(f).resolve()
            except (OSError, ValueError):
                continue
        key = (f, tmp, root)         # 판정도 (파일·임시 폴더·kit 위치) 별 1회 — is_relative_to 반복 비교 비용 제거
        drop = _VERDICT.get(key)
        if drop is None:
            drop = _VERDICT[key] = (p.is_relative_to(tmp) and not p.is_relative_to(root)
                                    and os.sep + ".claude" + os.sep in str(p))
        if drop:
            sys.modules.pop(name, None)
