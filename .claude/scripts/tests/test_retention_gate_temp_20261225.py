"""12-25 결함 점검 영역0: 게이트·분할 실행 임시 폴더(orca-gate-nodes-*·orca-batch-*)가 강제 종료로 남으면 정리 규칙이 없어
12-11 부터 30개 쌓였다 → retention.json 에 3일 규칙 · cleanup-pollution.sh 의 판정 코드(max_age_days)로 실제 대조."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _gate_names(repo: Path):
    """12-26 설계 검증 D3: 게이트 폴더 이름을 시험에 직접 적지 않고 gate-isolated 의 정본(worktree_path · 게시 검사 = +"-pub")에서 만든다
    — 이름 규칙이 바뀌면 이 시험이 잡는다."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("_gi_ret", ROOT / ".claude" / "scripts" / "gate-isolated.py")
    gi = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gi)
    env = os.environ.pop("ORCH_GATE_WORKTREE", None)
    try:
        snap = gi.worktree_path(repo, "0123456789ab" + "0" * 28).name
        new = gi.worktree_path(repo, "fedcba987654" + "0" * 28).name
    finally:
        if env is not None:
            os.environ["ORCH_GATE_WORKTREE"] = env
    return snap + "-pub", new + "-pub", snap


def _retention_py() -> str:
    """cleanup-pollution.sh 의 보존 규칙 파이썬 본문 (heredoc PYEOF) — 같은 코드로 판정."""
    sh = Path(os.environ.get("CP_SRC") or ROOT / ".claude" / "scripts" / "cleanup-pollution.sh").read_text(encoding="utf-8")   # CP_SRC = 옛 판 역검증
    m = re.search(r"<<'PYEOF'[^\n]*\n(.*?)\nPYEOF", sh, re.S)
    assert m, "보존 규칙 본문을 찾지 못함"
    return m.group(1)


def _run(proj: Path, tmp: Path):
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp))
    return subprocess.run([sys.executable, "-X", "utf8", "-", str(proj)], input=_retention_py(), text=True,
                          encoding="utf-8", capture_output=True, env=env, timeout=120)


def test_old_gate_temp_dirs_removed_fresh_kept(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()       # 보고 파일(retention-report.json) 쓰는 곳 · 실제 kit 엔 늘 있음
    rules = json.loads((ROOT / ".claude" / "config" / "retention.json").read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("type") == "max_age_days" and r.get("base") == "TEMP"]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = {}
    pub_old, pub_new, snap = _gate_names(proj)
    for name in ("orca-gate-nodes-old1", "orca-batch-old1", "orca-gate-nodes-new1", "orca-batch-new1", "orca-other-old1",
                 "orch-gate-abc~old1", "orch-gate-abc~new1", "orch-gate-abc",
                 pub_old, pub_new, snap, "orch-gate-other-tool-pub"):
        d = tmp / name
        d.mkdir()
        (d / "outcomes.jsonl").write_text("{}\n", encoding="utf-8")
        if name.startswith("orch-gate-abc~"):   # 시험이 만든 읽기 전용 git 객체 (Windows 가 삭제 거부)
            ro = d / "p1" / ".git" / "objects" / "ab" / "cd"
            ro.parent.mkdir(parents=True)
            ro.write_text("x", encoding="utf-8")
            os.chmod(ro, 0o400)
        if name.endswith("old1") or name in ("orch-gate-abc", pub_old, snap, "orch-gate-other-tool-pub"):
            os.utime(d, (old, old))
        made[name] = d
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert not made["orca-gate-nodes-old1"].exists()
    assert not made["orca-batch-old1"].exists()
    assert made["orca-gate-nodes-new1"].exists()        # 실행 중일 수 있는 새 폴더는 그대로
    assert made["orca-batch-new1"].exists()
    assert made["orca-other-old1"].exists()             # 규칙에 없는 이름은 지우지 않음
    assert not made["orch-gate-abc~old1"].exists()      # 강제 종료로 남은 게이트 전용 임시 폴더 (읽기 전용 파일까지)
    assert made["orch-gate-abc~new1"].exists()
    assert made["orch-gate-abc"].exists()               # ~ 없는 기본 게이트 폴더는 대상 아님
    assert not made[pub_old].exists()   # 12-26: 강제 종료로 남은 게시 검사 폴더
    assert made[pub_new].exists()       # 게시 검사 중일 수 있는 새 폴더
    assert made[snap].exists()   # -pub 없는 스냅샷 게이트 폴더는 대상 아님
    assert made["orch-gate-other-tool-pub"].exists()    # 자리 수가 다른 다른 도구 이름은 대상 아님


def test_65_project_state_tmp_and_repro_lock_rules(tmp_path):
    """65차: 새 PROJECT 규칙(재현 잠금 · state 원자 쓰기 임시 파일) 시험이 없었고 «*.tmp.*» 가 pid 아닌 이름(keep.tmp.json)까지 지웠다.
    RET_JSON 으로 옛 규칙 파일을 지정해 역검증."""
    proj = tmp_path / "proj"
    st = proj / ".claude" / "state"
    (st / "repro-locks").mkdir(parents=True)
    (proj / ".claude" / "config").mkdir()
    (proj / ".claude" / "learning").mkdir()
    src = Path(os.environ.get("RET_JSON") or ROOT / ".claude" / "config" / "retention.json")
    rules = json.loads(src.read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("type") == "max_age_days" and r.get("base") == "PROJECT"
                      and r.get("glob", "").startswith((".claude/state/", ".claude/learning/"))]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = {}
    for rel in ("next-actions.md.tmp.31960", "keep.tmp.json", "fresh.md.tmp.123", "repro-locks/a.lock", "repro-locks/b.lock",
                "rag-running"):
        f = st / rel
        f.write_text("x", encoding="utf-8")
        if rel not in ("fresh.md.tmp.123", "repro-locks/b.lock"):
            os.utime(f, (old, old))
        made[rel] = f
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert not made["next-actions.md.tmp.31960"].exists()   # 강제 종료로 남은 pid 꼬리 임시 파일
    assert not made["repro-locks/a.lock"].exists()           # 끝난 재현 잠금
    assert made["fresh.md.tmp.123"].exists()                 # 쓰는 중일 수 있는 새 임시 파일
    assert made["repro-locks/b.lock"].exists()
    assert made["keep.tmp.json"].exists()                    # pid 꼬리가 아닌 이름은 대상 아님
    # 70차 D5: 짧은 숫자 꼬리(cache.tmp.2.json · dir.tmp.7)는 pid 아님 - 남김
    for nm in ("cache.tmp.2.json", "dir.tmp.7"):
        f = st / nm
        f.write_text("x", encoding="utf-8")
        os.utime(f, (old, old))
    _run(proj, tmp)
    assert (st / "cache.tmp.2.json").exists() and (st / "dir.tmp.7").exists()
    lt = proj / ".claude" / "learning" / "failure-patterns.json.tmp.4242"   # 67차 L5
    lt.write_text("x", encoding="utf-8")
    os.utime(lt, (old, old))
    lf = proj / ".claude" / "learning" / "failure-patterns.json.tmp.5151"   # 70차 D6: 쓰는 중일 수 있는 새 임시 파일
    lf.write_text("x", encoding="utf-8")
    r = _run(proj, tmp)
    assert not lt.exists()
    assert lf.exists()
    assert not made["rag-running"].exists()                  # 12-26 영역4: 회수 안 되던 오래된 의미 검색 잠금


def test_area0_agd_and_qb_mut_leftovers(tmp_path):
    """12-26 23시 영역0: 시험 잔재 agd-<8자>(3,982개)·qb-mut-NN-<8자>(13개)에 규칙이 없었다. RET_JSON 으로 옛 규칙 파일 역검증."""
    proj = tmp_path / "proj"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    src = Path(os.environ.get("RET_JSON") or ROOT / ".claude" / "config" / "retention.json")
    rules = json.loads(src.read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("type") == "max_age_days" and r.get("base") == "TEMP"]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = {}
    for name, aged in (("agd-__8gm52q", True), ("agd-ab12cd34", False), ("agd-other-tool-dir", True),
                       ("qb-mut-00-edtd9g80", True), ("qb-mut-01-7bzqyemf", False), ("qb-mut-x-abc", True),
                       ("agd-cache-01", True), ("qb-mut-07-notes.md", True),   # 74차 R2-a: 같은 자리 수 다른 이름
                       ("agd-kit-abcdefgh", True),                            # 74차 R2-c: agd-kit-* 규칙과 겹침·빠짐 없음
                       ("agd-ABCDEFGH", True), ("qb-mut-01-ABCDEFGH", True)):  # 75차 #8: 대문자는 규칙 밖 (Windows glob 은 대소문자 무시)
        d = tmp / name
        d.mkdir()
        if aged:
            os.utime(d, (old, old))
        made[name] = d
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert not made["agd-__8gm52q"].exists()        # 3일 지난 시험 잔재
    assert not made["qb-mut-00-edtd9g80"].exists()
    assert made["agd-ABCDEFGH"].exists() and made["qb-mut-01-ABCDEFGH"].exists()   # 75차 #8
    assert made["agd-ab12cd34"].exists()            # 실행 중일 수 있는 새 폴더
    assert made["qb-mut-01-7bzqyemf"].exists()
    assert made["agd-other-tool-dir"].exists()      # 자리 수가 다른 이름은 대상 아님
    assert made["qb-mut-x-abc"].exists()
    assert made["agd-cache-01"].exists() and made["qb-mut-07-notes.md"].exists()
    assert not made["agd-kit-abcdefgh"].exists()      # agd-kit-* 규칙이 지움 (새 규칙과 겹쳐도 결과 같음)


def test_76_d6_trailing_slash_and_dot_globs_still_apply(tmp_path):
    """76차 D6: 대소문자 거름이 «trail-*/»·«./dot-*» 꼴 규칙을 비교 못 해 3일 지난 폴더도 안 지웠다 (CP_SRC 로 옛 판 역검증)."""
    proj = tmp_path / "proj"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    rules = {"rules": [{"name": "끝 빗금", "base": "TEMP", "glob": "trail-*/", "type": "max_age_days", "days": 3},
                       {"name": "앞 ./", "base": "TEMP", "glob": "./dot-*", "type": "max_age_days", "days": 3}]}
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = []
    for name in ("trail-a", "dot-b"):
        d = tmp / name
        d.mkdir()
        os.utime(d, (old, old))
        made.append(d)
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert [d.exists() for d in made] == [False, False]


def test_area0_bench_data_dir_rule(tmp_path):
    """12-27 00시 영역0: 세션 즉석 벤치 r375_bench5_* 16.5GB 에 규칙이 없었다 (RET_JSON 으로 옛 규칙 역검증)."""
    proj = tmp_path / "proj"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    src = Path(os.environ.get("RET_JSON") or ROOT / ".claude" / "config" / "retention.json")
    rules = json.loads(src.read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("type") == "max_age_days" and r.get("base") == "TEMP"]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    tmp = tmp_path / "temp"
    tmp.mkdir()
    old = time.time() - 4 * 86400
    made = {}
    # 79차 R4-a·b: 번호 뒤 숫자 아닌 글자·파일·mkdtemp 꼴 아닌 이름은 유지 · 두 자리 번호는 정리
    names = (("r375_bench5_cw_b7xfw", True, False), ("r375_bench5_new", False, True), ("r375_benchmark", True, True),
             ("r375_bench5abc_keep", True, True), ("r375_bench5x_y", True, True), ("r375_bench5_file.txt", True, True),
             ("r375_bench12_abcd_123", True, False))
    for name, aged, _keep in names:
        d = tmp / name
        if name.endswith(".txt"):
            d.write_text("x", encoding="utf-8")
        else:
            d.mkdir()
        if aged:
            os.utime(d, (old, old))
        made[name] = d
    r = _run(proj, tmp)
    assert r.returncode == 0, r.stderr
    assert [made[n].exists() for n, _a, _k in names] == [k for _n, _a, k in names]


def test_logs_of_gates_blocked_before_start_are_removed(tmp_path):
    """12-29 영역0: 시작 전에 막힌 게이트의 기록에는 [regression-gate] 가 없어 7일이 지나도 남았다. 새 기록과 다른 도구의 로그는 그대로 둔다."""
    proj, tmp = tmp_path / "proj", tmp_path / "temp"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    tmp.mkdir()
    rules = json.loads((ROOT / ".claude" / "config" / "retention.json").read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if r.get("glob") == "gate*.log"]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    for name, text, days in (("gate_old.log", "[gate-isolated] 사전 검사에서 멈춤", 8), ("gate_new.log", "[gate-isolated] 사전 검사에서 멈춤", 6),
                             ("gate_run.log", "[regression-gate] 실행", 8), ("gateway.log", "다른 도구의 기록", 8)):
        (tmp / name).write_text(text, encoding="utf-8")
        at = time.time() - days * 86400
        os.utime(tmp / name, (at, at))
    r = _run(proj, tmp)
    assert (r.returncode, sorted(p.name for p in tmp.iterdir())) == (0, ["gate_new.log", "gateway.log"]), r.stdout + r.stderr


def test_discover_keeps_leading_dot_of_hidden_folders(tmp_path):
    """2027-01-01: 경로 앞의 점을 지워 .claude/state/x 가 claude/state/x 로 적히고 «.claude/…» 규칙·제외 목록과 대조가 늘 실패했다."""
    proj = tmp_path / "proj"
    for rel in (".claude/config", ".claude/state/old_backup", ".claude/backups/kit-merge-1", ".claude/skipme_backup", "work/old_backup"):
        (proj / rel).mkdir(parents=True)
        (proj / rel / "f.bin").write_bytes(b"x" * 2048)
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps({
        "rules": [{"name": "r", "type": "keep_newest", "keep": 9, "base": "PROJECT", "glob": ".claude/backups/kit-merge-*"}],
        "discover": {"name_regex": "_backup|kit-merge", "min_mb": 0.001, "max_depth": 3, "skip": [".claude/skipme_backup"]},
    }), encoding="utf-8")
    (tmp_path / "temp").mkdir()
    r = _run(proj, tmp_path / "temp")
    assert r.returncode == 0, r.stderr
    rep = json.loads((proj / ".claude" / "state" / "retention-report.json").read_text(encoding="utf-8"))
    assert sorted(f["path"] for f in rep["large_unruled"]) == [".claude/state/old_backup", "work/old_backup"]


def test_claim_test_folders_left_by_killed_runs(tmp_path):
    """2027-01-02 영역0: conftest 가 만든 orch-test-claims-* 는 시험이 강제 종료되면 남는데 정리 규칙이 없었다."""
    proj, tmp = tmp_path / "proj", tmp_path / "temp"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    rules = json.loads((ROOT / ".claude" / "config" / "retention.json").read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if "orch-test-claims" in r.get("glob", "")]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    for name, days in (("orch-test-claims-zx39i4ij", 4), ("orch-test-claims-5pnzm9bo", 2), ("orch-test-claims-my-own-notes", 4)):
        (tmp / name).mkdir(parents=True)
        at = time.time() - days * 86400
        os.utime(tmp / name, (at, at))
    r = _run(proj, tmp)
    assert (r.returncode, sorted(p.name for p in tmp.iterdir())) == (0, ["orch-test-claims-5pnzm9bo", "orch-test-claims-my-own-notes"]), r.stdout + r.stderr


def test_old_screen_lock_files_are_collected_after_3_days(tmp_path):
    """2027-01-02 영역0: 잠금을 TEMP 에 두던 옛 design-gate.py 가 남긴 orch-screens-*.lock 2,609개에 정리 규칙이 없었다."""
    proj, tmp = tmp_path / "proj", tmp_path / "temp"
    (proj / ".claude" / "config").mkdir(parents=True)
    (proj / ".claude" / "state").mkdir()
    tmp.mkdir()
    rules = json.loads((ROOT / ".claude" / "config" / "retention.json").read_text(encoding="utf-8"))
    rules["rules"] = [r for r in rules["rules"] if "orch-screens" in r.get("glob", "")]
    (proj / ".claude" / "config" / "retention.json").write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    for name, days in (("orch-screens-0123456789ab.lock", 4), ("orch-screens-ba9876543210.lock", 2), ("orch-screens-my-notes.lock", 4)):
        (tmp / name).touch()
        at = time.time() - days * 86400
        os.utime(tmp / name, (at, at))
    r = _run(proj, tmp)
    assert (r.returncode, sorted(p.name for p in tmp.iterdir())) == (0, ["orch-screens-ba9876543210.lock", "orch-screens-my-notes.lock"]), r.stdout + r.stderr
