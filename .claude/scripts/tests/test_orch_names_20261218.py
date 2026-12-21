"""R375 ORCH 명칭 단일화 (2026-12-18 사용자 확정) — 정본 이름 맵·레거시 alias adapter·잘못된 접두사 탐지.

1) 신규 ORCH_ 이름 동작  2) 레거시 alias 동등 동작  3) 충돌 시 ORCH 우선 + 진단
4) 실제 소비자(state_db·repair_sandbox·router·broker)가 adapter 를 탄다
5) 물리 이름(DB·전역 큐)은 한 곳 — 새 이름으로 두 번째 DB/큐를 만들지 않는다
6) 새 레거시 접두사·새 orca 경로·orcl/orcr 표기 탐지 (허용 = alias 정의 한 곳 · 감사 이력 · 이 시험)
운영 상태(.claude/state · ~/.claude)에 쓰지 않는다 (tmp_path 만).
"""
import importlib
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
LIB = SCRIPTS / "lib"
ROOT = SCRIPTS.parents[1]
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

import orch_names as names  # noqa: E402

LEGACY = names.LEGACY_ENV_PREFIX          # 레거시 접두사 글자는 정본 모듈에서만 가져온다


@pytest.fixture()
def clean(monkeypatch):
    names._diag_seen.clear()
    names._conflicts.clear()
    for suf in ("HOOK_DB_TIMEOUT", "SPOOL_DRAIN_SEC", "MEM_ADMISSION_STATE", "ROUTE_UNVERIFIED_MAX_TOKENS",
                "BROKER_INBOX", "MAX_COMMIT_PERCENT", "ZZ_PROBE"):
        monkeypatch.delenv(names.env_name(suf), raising=False)
        monkeypatch.delenv(names.legacy_env_name(suf), raising=False)
    return monkeypatch


# ── 1~3) adapter 계약 ─────────────────────────────────────────────────────
def test_canonical_name_only(clean):
    clean.setenv("ORCH_ZZ_PROBE", "new")
    r = names.env_lookup("ORCH_ZZ_PROBE")
    assert (r["value"], r["source"], r["conflict"]) == ("new", "canonical", False)
    assert names.env_get("ZZ_PROBE") == "new" == names.env_get(LEGACY + "ZZ_PROBE")   # 어떤 표기로 물어도 같다


def test_legacy_alias_equivalent(clean):
    clean.setenv(LEGACY + "ZZ_PROBE", "old")
    r = names.env_lookup("ORCH_ZZ_PROBE")
    assert (r["value"], r["source"], r["name"]) == ("old", "legacy", LEGACY + "ZZ_PROBE")
    assert names.env_get("ORCH_ZZ_PROBE", "d") == "old"


def test_absent_returns_default(clean):
    assert names.env_get("ORCH_ZZ_PROBE", "d") == "d"
    assert names.env_get("ORCH_ZZ_PROBE") is None
    assert names.env_lookup("ORCH_ZZ_PROBE")["source"] is None


def test_conflict_prefers_canonical_and_diagnoses(clean, capsys):
    clean.setenv("ORCH_ZZ_PROBE", "new")
    clean.setenv(LEGACY + "ZZ_PROBE", "old")
    assert names.env_get("ORCH_ZZ_PROBE") == "new"
    assert names.env_get("ORCH_ZZ_PROBE") == "new"                     # 두 번 읽어도 진단은 1줄
    err = capsys.readouterr().err
    assert err.count("[orch-names]") == 1 and "ORCH_ZZ_PROBE" in err
    assert names.env_conflicts() == [{"canonical": "ORCH_ZZ_PROBE", "legacy": LEGACY + "ZZ_PROBE", "used": "canonical"}]


def test_same_value_both_set_is_not_conflict(clean, capsys):
    clean.setenv("ORCH_ZZ_PROBE", "v")
    clean.setenv(LEGACY + "ZZ_PROBE", "v")
    assert names.env_lookup("ORCH_ZZ_PROBE")["conflict"] is False
    assert capsys.readouterr().err == "" and names.env_conflicts() == []


def test_empty_canonical_still_wins(clean):
    clean.setenv("ORCH_ZZ_PROBE", "")                                   # 있음(빈 값) = 신규 이름 우선 — 레거시로 되돌아가지 않음
    clean.setenv(LEGACY + "ZZ_PROBE", "old")
    assert names.env_get("ORCH_ZZ_PROBE", "d") == ""


def test_legacy_env_in_use_reports_state_without_values(clean, monkeypatch):
    env = {LEGACY + "HOOK_DB_TIMEOUT": "secret-1", LEGACY + "GATE_TIMING_TESTS": "2", LEGACY + "NOPE": "x",
           "ORCH_HOOK_DB_TIMEOUT": "secret-2", "PATH": "p"}
    got = {u["legacy"]: u for u in names.legacy_env_in_use(env)}
    assert got[LEGACY + "HOOK_DB_TIMEOUT"]["state"] == "migrated" and got[LEGACY + "HOOK_DB_TIMEOUT"]["conflict"] is True
    # 12-22 9bb9e8c3: GATE_TIMING_TESTS 는 전환 끝남 (보류 목록 빔) · pending 분기는 보류 목록을 주입해 따로 확인
    assert got[LEGACY + "GATE_TIMING_TESTS"]["state"] == "migrated" and got[LEGACY + "NOPE"]["state"] == "unknown"
    monkeypatch.setattr(names, "ENV_PENDING", ("NOPE",))
    assert {u["legacy"]: u for u in names.legacy_env_in_use(env)}[LEGACY + "NOPE"]["state"] == "pending"
    assert "secret" not in repr(got)                                     # 값은 내보내지 않는다


def test_migrated_and_pending_lists_do_not_overlap():
    assert not set(names.ENV_MIGRATED) & set(names.ENV_PENDING)
    assert len(set(names.ENV_MIGRATED)) == len(names.ENV_MIGRATED)


# ── 4) 실제 소비자 ─────────────────────────────────────────────────────────
def test_state_db_budget_new_legacy_conflict(clean):
    import state_db
    assert state_db.hook_db_budget() == state_db.HOOK_DB_BUDGET_DEFAULT
    clean.setenv(LEGACY + "HOOK_DB_TIMEOUT", "1.5")
    assert state_db.hook_db_budget() == 1.5                              # 레거시 alias 동등
    clean.setenv("ORCH_HOOK_DB_TIMEOUT", "2.5")
    assert state_db.hook_db_budget() == 2.5                              # 충돌 = ORCH 우선
    clean.delenv(LEGACY + "HOOK_DB_TIMEOUT")
    assert state_db.hook_db_budget() == 2.5                              # 신규 이름 단독
    clean.setenv("ORCH_HOOK_DB_TIMEOUT", "nan")
    assert state_db.hook_db_budget() == state_db.HOOK_DB_BUDGET_DEFAULT  # 값 검증은 그대로


def test_state_db_path_uses_single_physical_name(clean, tmp_path):
    import state_db
    clean.setenv("ORCHESTRATION_ROOT", str(tmp_path))
    p = state_db.get_db_path()
    assert p == names.state_db_path(tmp_path) and p.name == names.PHYSICAL["state_db"]["current"]
    assert not p.exists()                                                # 경로 조회만으로 DB 를 만들지 않는다
    assert sorted(x.name for x in (tmp_path / ".claude" / "state").iterdir()) == []   # 두 번째(목표 이름) DB 도 없음


def test_repair_sandbox_thresholds_new_legacy_conflict(clean):
    import repair_sandbox as sb
    base = sb.admission_thresholds({})["block_pct"]
    clean.setenv(LEGACY + "MAX_COMMIT_PERCENT", "93")
    assert sb.admission_thresholds({})["block_pct"] == 93.0 != base
    clean.setenv("ORCH_MAX_COMMIT_PERCENT", "95")
    assert sb.admission_thresholds({})["block_pct"] == 95.0
    clean.delenv(LEGACY + "MAX_COMMIT_PERCENT")
    assert sb.admission_thresholds({})["block_pct"] == 95.0


def test_repair_sandbox_state_path_alias(clean, tmp_path):
    import repair_sandbox as sb
    clean.setenv(LEGACY + "MEM_ADMISSION_STATE", str(tmp_path / "old.json"))
    assert sb._admission_state_path() == tmp_path / "old.json"
    clean.setenv("ORCH_MEM_ADMISSION_STATE", str(tmp_path / "new.json"))
    assert sb._admission_state_path() == tmp_path / "new.json"


def test_broker_inbox_alias(clean, tmp_path):
    import broker
    clean.setenv(LEGACY + "BROKER_INBOX", str(tmp_path / "old"))
    assert broker.find_inbox(tmp_path) == tmp_path / "old"
    clean.setenv("ORCH_BROKER_INBOX", str(tmp_path / "new"))
    assert broker.find_inbox(tmp_path) == tmp_path / "new"


def _run_py(code, args, env, cwd):
    return subprocess.run([sys.executable, "-X", "utf8", "-I", "-c", "import sys; sys.path.insert(0, '.'); " + code, *args],
                          capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(cwd), timeout=120)


def _bare_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith((names.ENV_PREFIX, LEGACY)) and k != "PYTHONPATH"}
    env.update(extra)
    return env


def test_broker_standalone_copy_reads_new_then_legacy(tmp_path):
    """복사 설치(broker.py 한 파일 · orch_names 없음) — 뜨고, 정본 이름 우선, 옛 이름만 있어도 읽는다 (base 동작 보존 · 묶음 F 에서 삭제)."""
    import shutil
    shutil.copy(LIB / "broker.py", tmp_path / "broker.py")
    code = "import broker; print(broker._names.__module__ == 'broker', broker.find_inbox(sys.argv[1]))"
    new, old = str(tmp_path / "new"), str(tmp_path / "old")
    r = _run_py(code, [str(tmp_path)], _bare_env(**{"ORCH_BROKER_INBOX": new, LEGACY + "BROKER_INBOX": old}), tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["True", new]                                   # 대체 읽기 사용 · 정본 우선
    r = _run_py(code, [str(tmp_path)], _bare_env(**{LEGACY + "BROKER_INBOX": old}), tmp_path)
    assert r.returncode == 0 and r.stdout.split() == ["True", old]             # 옛 이름만 = 읽음
    r = _run_py("import broker; print(broker._env('ORCH_BROKER_DEV'))", [], _bare_env(**{LEGACY + "BROKER_DEV": "1"}), tmp_path)
    assert r.returncode == 0 and r.stdout.strip() == "1"


def _broker_code_files():
    """broker-setup.ps1 의 $CodeFiles — 설치 스크립트에서 직접 읽는다 (시험에 목록을 따로 적지 않음)."""
    m = re.search(r"^\$CodeFiles = @\(([^)]*)\)", _text(SCRIPTS / "broker-setup.ps1"), re.M)
    assert m, "broker-setup.ps1 $CodeFiles 를 찾지 못함"
    return [x.strip().strip("'").replace("\\", "/") for x in m.group(1).split(",")]


def test_broker_setup_copy_set_includes_name_map_and_imports(tmp_path):
    """Broker 설치 사본(= $CodeFiles 만 복사) 에서 state_db·repair_sandbox·broker 가 import 된다 · preflight ACL 목록에도 포함."""
    import shutil
    files = _broker_code_files()
    assert "lib/orch_names.py" in files and "lib/state_db.py" in files
    assert 'SCRIPTS / "lib" / "orch_names.py"' in _text(LIB / "broker.py")      # preflight: 신뢰 밖 계정이 쓸 수 있으면 실행 안 함
    (tmp_path / "scripts" / "lib").mkdir(parents=True)
    for c in files:
        shutil.copy(SCRIPTS / c, tmp_path / "scripts" / c)
    lib = tmp_path / "scripts" / "lib"
    r = _run_py("import state_db, repair_sandbox, broker; print(state_db._names.__name__, broker._names.__name__, "
                "state_db.hook_db_budget(), repair_sandbox.admission_thresholds({})['constrained_pct'])", [],
                _bare_env(**{LEGACY + "HOOK_DB_TIMEOUT": "1.5", "ORCH_MEM_CONSTRAINED_PERCENT": "55"}), lib)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["orch_names", "orch_names", "1.5", "55.0"]


def test_partial_lib_copy_without_name_map_still_imports(tmp_path):
    """orch_names 가 빠진 부분 복사본(옛 4파일 구성) — 훅 의존 lib 가 import 실패로 멈추지 않고 신·구 이름을 읽는다."""
    import shutil
    lib = tmp_path / "lib"
    lib.mkdir()
    for c in ("state_db.py", "repair_sandbox.py", "broker.py"):
        shutil.copy(LIB / c, lib / c)
    code = ("import state_db, repair_sandbox, broker; print(state_db._names.__module__, state_db.hook_db_budget(), "
            "repair_sandbox.admission_thresholds({})['constrained_pct'], state_db._names.state_db_filename())")
    r = _run_py(code, [], _bare_env(**{LEGACY + "HOOK_DB_TIMEOUT": "1.5", LEGACY + "MEM_CONSTRAINED_PERCENT": "55"}), lib)
    assert r.returncode == 0, r.stderr
    assert r.stdout.split() == ["state_db", "1.5", "55.0", names.PHYSICAL["state_db"]["current"]]
    r = _run_py(code, [], _bare_env(**{LEGACY + "HOOK_DB_TIMEOUT": "1.5", "ORCH_HOOK_DB_TIMEOUT": "2.5"}), lib)
    assert r.returncode == 0 and r.stdout.split()[1] == "2.5"                  # 대체 읽기도 정본 우선


def test_orch_names_is_stdlib_only_and_runs_isolated(tmp_path):
    """Broker 사본(`python -I`)·복사 설치본에서 lib 폴더만으로 동작."""
    env = {k: v for k, v in os.environ.items() if not k.startswith((names.ENV_PREFIX, LEGACY))}
    env[LEGACY + "HOOK_DB_TIMEOUT"] = "1"
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(LIB / "orch_names.py"), "doctor"],
                       capture_output=True, text=True, encoding="utf-8", env=env, cwd=str(tmp_path), timeout=60)
    assert r.returncode == 0, r.stderr
    assert '"count": 1' in r.stdout and '"state": "migrated"' in r.stdout


# ── 5) 물리 이름 단일 출처 ─────────────────────────────────────────────────
def _text(p: Path) -> str:
    try:
        return p.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return ""


def test_global_queue_bats_match_name_map():
    """전역 큐 bat 3개가 쓰는 폴더 이름 = 정본 맵의 현재 물리 이름 (bat 은 Python 을 못 불러 글자로 들고 있다 → 어긋나면 큐가 둘)."""
    q = names.PHYSICAL["global_queue"]["current"]
    want = r'set "ORCH_QUEUE_ROOT=%USERPROFILE%\.claude' + "\\" + q + '"'
    for f in ("codex-auto-global.bat", "gemini-auto-global.bat", q + "-dispatch.bat"):
        s = _text(SCRIPTS / f)
        assert s.count(want) == 1, f
        assert LEGACY + "ROOT" not in s, f
    assert names.global_queue_root("H") == Path("H") / ".claude" / q


def test_auto_dispatch_paths_come_from_name_map():
    s = _text(SCRIPTS / "auto-dispatch.py")
    assert "orch_names.global_queue_root()" in s and "orch_names.state_db_path(PROJECT_ROOT)" in s
    assert '"' + names.PHYSICAL["state_db"]["current"] + '"' not in s


# ── 6) 잘못된 접두사 탐지 ──────────────────────────────────────────────────
_SCAN_DIRS = (".claude/scripts", ".claude/hooks", ".claude/commands", ".claude/skills", ".claude/rules", ".claude/config",
              ".claude/workflows", ".claude-plugin", ".github", "plugins", "setup")
_SCAN_ROOT_FILES = ("docker-compose.yml", "install.bat", "CLAUDE.md", "README.md", ".env.example", "Dockerfile",
                    ".claude/settings.json")
_TEXT_EXT = {".py", ".sh", ".bat", ".cmd", ".ps1", ".json", ".md", ".yml", ".yaml", ".txt", ".iss", ".vbs", ".toml", ".js"}
_ENV_RX = re.compile(r"(?<![A-Za-z0-9_])" + re.escape(LEGACY) + r"[A-Z][A-Z0-9_]*")
_TYPO_RX = re.compile(r"(?<![A-Za-z])orc[lr](?![a-z])", re.I)
# 이번 묶음에서 손대지 않은 파일 (다른 작업과 겹침 · 다음 묶음) — 전환 끝난 이름이 여기 남아 있어도 이 시험이 막지 않는다
_DEFERRED_FILES = {"guide.txt"}
_SELF = Path(__file__).name


def _active_files():
    for d in _SCAN_DIRS:
        base = ROOT / d
        if not base.is_dir():
            continue
        for dp, dns, fns in os.walk(base):
            dns[:] = [x for x in dns if x not in ("__pycache__", "node_modules", ".git", "worktrees", "fixtures")]
            for fn in fns:
                p = Path(dp) / fn
                if p.suffix.lower() in _TEXT_EXT or p.name == "Dockerfile":
                    yield p
    for fn in _SCAN_ROOT_FILES:
        if (ROOT / fn).is_file():
            yield ROOT / fn


def _legacy_env_hits(files):
    bad = []
    for p in files:
        if p.name in (_SELF, "orch_names.py") or p.name in _DEFERRED_FILES:
            continue
        for i, line in enumerate(_text(p).splitlines(), 1):
            if len(line) > 4000:
                continue
            for m in _ENV_RX.finditer(line):
                suf = m.group(0)[len(LEGACY):]
                if suf in names.ENV_PENDING or any(suf.endswith("_") and s.startswith(suf) for s in names.ENV_PENDING):
                    continue                                              # 다음 묶음 (목록은 줄어들기만)
                bad.append(f"{p.relative_to(ROOT).as_posix()}:{i}:{m.group(0)}")
    return bad


def test_no_new_legacy_env_names_in_active_files():
    """전환 끝난 이름·처음 보는 이름을 레거시 접두사로 다시 쓰면 실패 (허용 = orch_names.py · 이 시험 · ENV_PENDING)."""
    bad = _legacy_env_hits(_active_files())
    assert not bad, "레거시 접두사 환경변수 발견 — ORCH_ 로 쓰고 orch_names.env_get 으로 읽을 것:\n" + "\n".join(bad[:40])


def test_detector_catches_injected_violation(tmp_path):
    """역검증 — 위반을 넣으면 잡고, 정본 이름은 통과 (보류 목록은 12-22 에 비었음)."""
    f = tmp_path / "x.py"
    f.write_text('a = os.environ.get("%sHOOK_DB_TIMEOUT")\nb = "%sBRAND_NEW"\nc = "%sGATE_TIMING_TESTS"\nd = "ORCH_OK"\n'
                 % (LEGACY, LEGACY, LEGACY), encoding="utf-8")
    global ROOT
    keep, ROOT = ROOT, tmp_path
    try:
        bad = _legacy_env_hits([f])
    finally:
        ROOT = keep
    # 12-22 9bb9e8c3: 보류 목록이 비어 예전 보류 이름(GATE_TIMING_TESTS)도 전환 끝난 이름 = 위반
    assert bad == [f"x.py:1:{LEGACY}HOOK_DB_TIMEOUT", f"x.py:2:{LEGACY}BRAND_NEW", f"x.py:3:{LEGACY}GATE_TIMING_TESTS"]


# 지금 있는 레거시 이름 경로 (rename = 호출부·manifest·settings·sync·setup 을 함께 바꾸는 다음 묶음) — 줄어들기만 한다
_LEGACY_PATHS_PENDING = {
    ".claude/commands/orcauto-start.md", ".claude/commands/orcauto-stop.md", ".claude/orca-workers-config.json",
    ".claude/scripts/orca-10min-loop.bat", ".claude/scripts/orca-10min-loop.py", ".claude/scripts/orca-dispatch.bat",
    ".claude/scripts/orca-status.sh", ".claude/scripts/switch-orca-tasks-to-s4u.ps1", ".claude/skills/exec_orca-auto.md",
    "plugins/exec_orch/commands/orcauto-start.md", "plugins/exec_orch/commands/orcauto-stop.md",
    "plugins/exec_orch/skills/exec_orca-auto.md", "setup/modules/19-orca-10min-loop.bat",
}


def _tracked():
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files"], capture_output=True, text=True, encoding="utf-8", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return [x for x in r.stdout.splitlines() if x] if r.returncode == 0 and r.stdout.strip() else None


def test_no_new_legacy_named_paths():
    files = _tracked()
    if files is None:                                                     # git 이 없는 사본 = 측정 불가 (통과로 세지 않음)
        pytest.skip("git ls-files 불가 — 경로 이름 검사 미측정")
    rx = re.compile(r"orc[alr](?![a-z])|orcauto", re.I)
    hits = {f for f in files if not f.startswith((".ai-collab/", "docs/")) and rx.search(f)}
    new = sorted(hits - _LEGACY_PATHS_PENDING)
    assert not new, "레거시 이름으로 새 파일 추가 금지 (orch 로): " + ", ".join(new)


def test_no_orcl_orcr_typo_in_active_files():
    bad = []
    for p in _active_files():
        if p.name == _SELF:
            continue
        for i, line in enumerate(_text(p).splitlines(), 1):
            if len(line) <= 4000 and _TYPO_RX.search(line):
                bad.append(f"{p.relative_to(ROOT).as_posix()}:{i}")
    assert not bad, "orcl/orcr 표기 (정본 = orch):\n" + "\n".join(bad[:40])


# ── 7) 물리 이름 리터럴 — 기준선(줄어들기만) + 전환 가드 ────────────────────────
# 물리 전환(승인 단계 (e)) 은 PHYSICAL 의 current 를 target 으로 바꾸는 것. 그때 코드에 옛 글자가 남아 있으면
# 일부는 새 DB/큐를, 일부는 옛 DB/큐를 써서 기록이 둘로 갈린다 → 리터럴이 0 이 되기 전에는 전환을 막는다.
_BASELINE = Path(__file__).resolve().parent / "fixtures" / "orch_legacy_literal_baseline.json"
_LIT_KEYS = ("state_db", "global_queue")


def _literal_rx(key):
    cur = names.PHYSICAL[key]["current"] if names.PHYSICAL[key]["current"] != names.PHYSICAL[key]["target"] else _LEGACY_PHYSICAL[key]
    if key == "state_db":
        return re.compile(r"(?<![A-Za-z0-9_])" + re.escape(cur) + r"(?![A-Za-z0-9_])")
    return re.compile(r"\.claude[/\\]+" + re.escape(cur) + r"(?![A-Za-z0-9_.-])")


def _legacy_physical():
    import json
    return json.loads(_BASELINE.read_text(encoding="utf-8"))["legacy_names"]


_LEGACY_PHYSICAL = _legacy_physical() if _BASELINE.is_file() else {k: names.PHYSICAL[k]["current"] for k in _LIT_KEYS}


def _literal_counts(files=None):
    """{key: {파일: 개수}} — 활성 파일 중 시험·정본 맵 제외 (시험은 임시 DB 를 직접 만들 수 있다)."""
    out = {k: {} for k in _LIT_KEYS}
    rxs = {k: _literal_rx(k) for k in _LIT_KEYS}
    for p in (_active_files() if files is None else files):
        rel = p.relative_to(ROOT).as_posix()
        if "/tests/" in rel or p.name == "orch_names.py":
            continue
        txt = "\n".join(ln for ln in _text(p).splitlines() if len(ln) <= 4000)
        for k, rx in rxs.items():
            n = len(rx.findall(txt))
            if n:
                out[k][rel] = n
    return out


def _over_baseline(now, base):
    bad = []
    for k in _LIT_KEYS:
        for f, n in sorted(now[k].items()):
            if n > base.get(k, {}).get(f, 0):
                bad.append(f"{k}: {f} {base.get(k, {}).get(f, 0)} → {n}")
    return bad


def _flip_violations(physical, now):
    """current 가 target 으로 바뀐 물리 이름인데 옛 글자가 코드에 남은 곳."""
    bad = []
    for k in _LIT_KEYS:
        if physical[k]["current"] == physical[k]["target"] and now[k]:
            bad.append(f"{k}: 옛 이름 리터럴 {sum(now[k].values())}건 / {len(now[k])}파일 남음")
    return bad


def test_physical_literals_do_not_grow():
    """DB 파일·전역 큐 이름을 글자로 쓰는 곳은 기준선보다 늘 수 없다 — 경로는 state_db.get_db_path()/orch_names 로."""
    import json
    assert _BASELINE.is_file(), "기준선 없음: python tests/test_orch_names_20261218.py --write-baseline"
    base = json.loads(_BASELINE.read_text(encoding="utf-8"))["counts"]
    bad = _over_baseline(_literal_counts(), base)
    assert not bad, "물리 이름 리터럴 추가 금지 (orch_names.state_db_path / global_queue_root 사용):\n" + "\n".join(bad[:40])


def test_literal_guard_catches_added_literal(tmp_path):
    """역검증 — 새 파일·기존 파일에 리터럴이 늘면 잡고, 줄어든 것은 통과."""
    base = {"state_db": {"a.py": 1}, "global_queue": {}}
    cur = _LEGACY_PHYSICAL
    assert _over_baseline({"state_db": {"a.py": 1}, "global_queue": {}}, base) == []
    assert _over_baseline({"state_db": {}, "global_queue": {}}, base) == []
    assert len(_over_baseline({"state_db": {"a.py": 2, "new.py": 1}, "global_queue": {"q.sh": 1}}, base)) == 3
    f = tmp_path / "x.py"
    f.write_text('p = root / ".claude" / "state" / "%s"\nq = "~/.claude/%s/tasks"\nr = "my_%s"\n'
                 % (cur["state_db"], cur["global_queue"], cur["state_db"]), encoding="utf-8")
    global ROOT
    keep, ROOT = ROOT, tmp_path
    try:
        got = _literal_counts([f])
    finally:
        ROOT = keep
    assert got == {"state_db": {"x.py": 1}, "global_queue": {"x.py": 1}}


def test_physical_switch_blocked_while_literals_remain():
    """물리 전환 가드 — current 를 target 으로 바꾼 맵에서는 남은 리터럴이 위반 (지금 맵에서는 전환 전이라 위반 0)."""
    now = _literal_counts()
    assert _flip_violations(names.PHYSICAL, now) == [], "리터럴이 남은 채 PHYSICAL current 를 바꿨다 (N2 선행 필요)"
    flipped = {k: {"current": v["target"], "target": v["target"]} for k, v in names.PHYSICAL.items()}
    if any(now[k] for k in _LIT_KEYS):                                         # 리터럴이 남아 있는 동안은 전환 시도 = 위반이어야 한다
        assert _flip_violations(flipped, now), "가드가 전환을 막지 못함"
    for k in _LIT_KEYS:                                                        # 전환 전: resolver 는 옛(현재) 이름만 돌려준다
        assert names.PHYSICAL[k]["current"] != names.PHYSICAL[k]["target"] or not now[k]


if __name__ == "__main__" and "--write-baseline" in sys.argv:
    import json
    _BASELINE.parent.mkdir(parents=True, exist_ok=True)
    _c = _literal_counts()
    _BASELINE.write_text(json.dumps({"note": "물리 이름 리터럴 기준선 — 줄어들기만 한다 (다시 쓰기 = 줄었을 때만)",
                                     "legacy_names": {k: names.PHYSICAL[k]["current"] for k in _LIT_KEYS},
                                     "counts": _c}, ensure_ascii=False, indent=1, sort_keys=True) + "\n",
                         encoding="utf-8", newline="\n")
    print({k: (len(v), sum(v.values())) for k, v in _c.items()})
