"""R375 개선 13·15·16 · 원장 항목 6 (2026-12-01) — 회귀 게이트: 주석 참조 제외 · 실행 조건·이력 · 같은 조건 재사용 · 표적 대 표적 비교.
격리: 모든 저장소 tmp_path (운영 게이트 기록 미접촉)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))
import independent_verifier as iv  # noqa: E402
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대


def _git(r, *a):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *a], cwd=str(r), check=True,
                          capture_output=True, text=True)


def _repo(tmp_path, test_body=None):
    r = tmp_path / "repo"
    (r / "src").mkdir(parents=True)
    (r / "tests").mkdir()
    (r / "src" / "mod.py").write_text("def a():\n    return 1\n", encoding="utf-8")
    (r / "tests" / "test_mod.py").write_text(test_body or (
        "import sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))\n"
        "import mod\n\ndef test_a():\n    assert mod.a() == 1\n"), encoding="utf-8")
    init_repo(r, user=None)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


def _touch_src(r, tag):
    (r / "src" / "mod.py").write_text("def a():\n    return 1\n# %s\n" % tag, encoding="utf-8")
    _git(r, "add", "src/mod.py")


def test_i13_strip_comments_keeps_code_and_strings():
    t = "# merge-to-target 주석\nx = 1  # merge-to-target 끝 주석\ncmd = 'merge-to-target.py --all'\nrem merge-to-target\n"
    out = iv._strip_comments(t)
    assert "주석" not in out and "끝 주석" not in out and "merge-to-target.py --all" in out
    assert iv._strip_comments('s = "a # b"  # c') == 's = "a # b"'                # 따옴표 안 # 는 자르지 않음


def test_i13_comment_only_references_do_not_force_full(tmp_path):
    """주석에만 이름이 나오는 파일 8개는 «공통 모듈 참조» 로 세지 않음 · 코드로 8개 참조하면 종전대로 전체 회귀."""
    r = _repo(tmp_path)
    (r / "src" / "hub_mod.py").write_text("def h():\n    return 1\n", encoding="utf-8")
    for i in range(8):
        (r / "src" / ("c%d.py" % i)).write_text("# hub_mod 를 참고만 함\nX = %d\n" % i, encoding="utf-8")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "c")
    (r / "src" / "hub_mod.py").write_text("def h():\n    return 2\n", encoding="utf-8")
    sel = iv.impact_selection(r, ["src/hub_mod.py"])
    assert not sel["full"] or "공통 모듈" not in sel["full"], sel
    for i in range(8):
        (r / "src" / ("c%d.py" % i)).write_text("import hub_mod\nX = %d\n" % i, encoding="utf-8")
    _git(r, "add", "-A")
    sel = iv.impact_selection(r, ["src/hub_mod.py"])
    assert sel["full"] and "공통 모듈" in sel["full"], sel


def test_i15_conditions_and_history_recorded(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "1")
    res = iv.regression_gate(r)
    assert res["status"] == "pass", res
    c = res["conditions_start"]
    assert ("swap_pct" in c and "top_rss_mb" in c and "python_procs" in c) or "error" in c
    rows = [json.loads(x) for x in (r / ".claude" / "logs" / "regression-gate-history.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[-1]["status"] == "pass" and rows[-1]["passed"] == 1 and rows[-1]["sec"] is not None and rows[-1]["conditions"]


def test_i16_memory_wait_records_cause(tmp_path, monkeypatch):
    """메모리 대기에 들어가면 그 순간 메모리 상위 프로세스를 기록 (대기 원인 추적)."""
    import repair_sandbox as sb
    seq = iter([{"measured": True, "percent": 85.0, "free_gb": 9, "phys_free_gb": 9},
                {"measured": True, "percent": 70.0, "free_gb": 9, "phys_free_gb": 9}])
    monkeypatch.setattr(sb, "commit_memory", lambda: next(seq))
    monkeypatch.setattr(sb, "memory_admission", lambda cm, est_gb=0: {"level": "ok"})
    monkeypatch.setenv("ORCH_GATE_MEM_WAIT_SEC", "5")
    monkeypatch.setattr("time.sleep", lambda s: None)
    res = {}
    assert iv._wait_memory_for_heavy(res) is None
    assert "top_rss_mb" in res["memory_wait_cause"] or "error" in res["memory_wait_cause"]


def test_item6_same_tree_pass_is_reused_and_invalidated(tmp_path, monkeypatch):
    """같은 스테이징 트리·코드 지문·작업 트리 코드 상태로 이미 통과 = 재사용 · 미추적 코드 파일이 생기거나 NO_REUSE 면 새로 실행."""
    r = _repo(tmp_path)
    _touch_src(r, "1")
    first = iv.regression_gate(r)
    assert first["status"] == "pass" and "reused_from" not in first
    again = iv.regression_gate(r)
    assert again["status"] == "pass" and again["reused_from"] == first["at"]
    (r / "src" / "new_helper.py").write_text("Y = 1\n", encoding="utf-8")          # 미추적 코드 = 조건 다름
    assert "reused_from" not in iv.regression_gate(r)
    third = iv.regression_gate(r)
    assert third.get("reused_from")
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    assert "reused_from" not in iv.regression_gate(r)


def test_item6_failure_only_in_full_run_is_blocked_not_regression(tmp_path):
    """작업 트리는 전체 실행·기준선은 표적 실행이라 조건이 달랐다 — 순서 의존으로 전체에서만 실패하는 시험을 «신규 회귀» 로 오판.
    수정: 작업 트리도 같은 표적으로 다시 돌려 비교 · 양쪽 표적 통과 = 순서·부하 의존 → blocked(통과 아님)."""
    body = ("import os, sys, pathlib\nsys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'src'))\n"
            "import mod\n\ndef test_a():\n    os.environ['R375_ORDER_FLAG'] = '1'\n    assert mod.a() == 1\n\n"
            "def test_b():\n    assert os.environ.get('R375_ORDER_FLAG') != '1'\n")
    r = _repo(tmp_path, body)
    _touch_src(r, "1")
    os.environ.pop("R375_ORDER_FLAG", None)
    res = iv.regression_gate(r)
    assert res["status"] == "blocked" and res["full_only_failures"] and not res["new_failures"], res
    assert "순서·부하 의존" in res["reason"]


# ── 54차 독립 검토: 재사용 만료 무한 연장·내용 지문·조회 실패·환경 변경·force_full·원자적 기록·실행 중 입력 변경 ──

def _stamp(r):
    return json.loads((r / iv.REGRESSION_STAMP).read_text(encoding="utf-8"))


def test_54_reuse_does_not_extend_expiry(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "e")
    first = iv.regression_gate(r)
    assert first["status"] == "pass" and first["tested_at"] == first["at"]
    d = _stamp(r)
    d["tested_at"] = d["at"] = d["tested_at"] - 5 * 3600            # 5시간 전 실제 시험
    (r / iv.REGRESSION_STAMP).write_text(json.dumps(d), encoding="utf-8")
    again = iv.regression_gate(r)
    assert again.get("reused_from") and again["tested_at"] == d["tested_at"]   # 재사용해도 최초 시험 시각 유지
    d = _stamp(r)
    d["tested_at"] -= 2 * 3600                                       # 최초 시험이 7시간 전이면 (at 은 방금 갱신됐어도)
    (r / iv.REGRESSION_STAMP).write_text(json.dumps(d), encoding="utf-8")
    assert "reused_from" not in iv.regression_gate(r)                # 만료 = 새로 실행


def test_54_same_size_and_mtime_content_change_is_detected(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "c")
    h = r / "src" / "helper.py"
    h.write_text("V = 1\n", encoding="utf-8")
    st = h.stat()
    first = iv.regression_gate(r)
    assert first["status"] == "pass"
    h.write_text("V = 2\n", encoding="utf-8")                        # 같은 크기
    os.utime(h, ns=(st.st_atime_ns, st.st_mtime_ns))                 # 같은 수정 시각
    assert "reused_from" not in iv.regression_gate(r)


def test_54_empty_fingerprint_never_reuses(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _touch_src(r, "z")
    iv.regression_gate(r)
    monkeypatch.setattr(iv, "_wt_code_fp", lambda c: "")             # 조회 실패
    first = iv.regression_gate(r)
    assert "reused_from" not in first
    assert "reused_from" not in iv.regression_gate(r)               # 빈 값끼리 같아도 재사용 X
    monkeypatch.undo()
    monkeypatch.setattr(iv, "_gate_env_fp", lambda c: "")
    assert "reused_from" not in iv.regression_gate(r)


def test_54_env_or_head_change_invalidates(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _touch_src(r, "v")
    iv.regression_gate(r)
    assert iv.regression_gate(r).get("reused_from")
    monkeypatch.setenv("REGRESSION_GATE_TIMEOUT_SEC", "1234")        # 게이트 관련 환경 변경
    assert "reused_from" not in iv.regression_gate(r)
    assert iv.regression_gate(r).get("reused_from")
    (r / "README.md").write_text("x\n", encoding="utf-8")
    _git(r, "add", "README.md")
    _git(r, "commit", "-q", "-m", "head 이동")                       # 기준선(HEAD) 변경
    _touch_src(r, "v")
    assert "reused_from" not in iv.regression_gate(r)


def test_54_force_full_never_reuses(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "f")
    iv.regression_gate(r)
    assert "reused_from" not in iv.regression_gate(r, force_full=True)


def test_54_stamp_written_atomically_without_leftovers(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "a")
    iv.regression_gate(r)
    iv.regression_gate(r)
    left = [p.name for p in (r / ".claude" / "state").iterdir() if p.name.endswith(".tmp")]
    assert left == [] and _stamp(r)["status"] == "pass"


def test_54_inputs_changed_during_run_is_not_reusable(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _touch_src(r, "m")
    real = iv._wt_code_fp
    calls = {"n": 0}

    def fp(c):
        calls["n"] += 1
        return real(c) if calls["n"] == 1 else "wt:바뀜"             # 시험 뒤 재계산 때 다른 값
    monkeypatch.setattr(iv, "_wt_code_fp", fp)
    res = iv.regression_gate(r)
    # 55차: 입력이 바뀐 실행은 합격 증거가 아님 → 상태 inputs_changed (원래 결과는 status_measured 로 보존 · 커밋 훅 차단)
    assert res["status"] == "inputs_changed" and res["status_measured"] == "pass"
    assert res["reusable"] is False and "wt_code" in res["inputs_changed"]
    assert _stamp(r)["status"] == "inputs_changed"
    monkeypatch.setattr(iv, "_wt_code_fp", real)
    assert "reused_from" not in iv.regression_gate(r)               # 재사용 금지 기록이라 새로 실행


# ── 55차 독립 검토: 손상 tested_at · 빈 code_tree · pytest 환경 입력 ──

def test_55_damaged_tested_at_never_reuses_and_does_not_crash(tmp_path):
    r = _repo(tmp_path)
    _touch_src(r, "d")
    iv.regression_gate(r)
    for bad in ("깨짐", None, -5, 10 ** 13):
        d = _stamp(r)
        d["tested_at"] = bad
        d["status"] = "pass"
        d.pop("reusable", None)
        (r / iv.REGRESSION_STAMP).write_text(json.dumps(d), encoding="utf-8")
        res = iv.regression_gate(r)
        assert "reused_from" not in res and res["status"] == "pass", bad


def test_55_empty_code_tree_never_reuses(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    _touch_src(r, "e2")
    iv.regression_gate(r)
    monkeypatch.setattr(iv, "code_fingerprint", lambda c: "")
    iv.regression_gate(r)
    assert "reused_from" not in iv.regression_gate(r)


def test_55_pytest_env_inputs_change_env_fingerprint(tmp_path, monkeypatch):
    r = _repo(tmp_path)
    base = iv._gate_env_fp(r)
    assert base.startswith("env:")
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k nothing")
    assert iv._gate_env_fp(r) != base                       # 시험 선택에 영향 = 다른 지문 → 재사용 X
    monkeypatch.delenv("PYTEST_ADDOPTS")
    assert iv._gate_env_fp(r) == base


def test_62_moved_or_damaged_stamp_with_empty_fingerprint_not_reused(tmp_path, monkeypatch):
    """62차 변이 #3: 빈 지문 실행은 실행 뒤 점검(inputs_changed)으로도 막혀 이 줄만 지우는 변이가 살아남았다(정상 경로 등가) →
    그 점검을 거치지 않은 stamp(옮겨 온 판·손상·옛 판)가 빈 wt_code 로 pass 를 담고 있어도 재사용 X — 이 줄이 유일한 방어."""
    r = _repo(tmp_path)
    _touch_src(r, "m3")
    first = iv.regression_gate(r)
    assert first["status"] == "pass"
    st = json.loads((r / iv.REGRESSION_STAMP).read_text(encoding="utf-8"))
    st["wt_code"] = ""                                               # 빈 지문인데 pass · reusable 표시 없음
    st.pop("reusable", None)
    (r / iv.REGRESSION_STAMP).write_text(json.dumps(st), encoding="utf-8")
    monkeypatch.setattr(iv, "_wt_code_fp", lambda c: "")             # 지금도 조회 실패
    assert "reused_from" not in iv.regression_gate(r)


def test_r375_73_collab_state_write_is_not_input_change(tmp_path):
    """73차 실측: 협업 대기 루프가 게이트 도중 .ai-collab/state.json 을 써 inputs_changed 오탐 → 그 파일은 지문 밖 · 다른 코드 변경은 그대로 감지."""
    r = _repo(tmp_path)
    (r / ".ai-collab").mkdir()
    st = r / ".ai-collab" / "state.json"
    st.write_text("{}", encoding="utf-8")
    _git(r, "add", ".")
    _git(r, "commit", "-qm", "state")
    before = iv._wt_code_fp(r)
    st.write_text('{"requests": {}}', encoding="utf-8")
    assert iv._wt_code_fp(r) == before
    (r / ".ai-collab" / "other.json").write_text("{}", encoding="utf-8")   # 다른 json 은 여전히 입력
    assert iv._wt_code_fp(r) != before


# ── R824 12-18 «실험 격리와 결과 혼용 예방»: 격리 게이트 지문(gate-isolated.env_key)과 일반 검증기 지문이 같은 pytest 환경을 본다 ──

def _load_gate_isolated():
    import importlib.util
    spec = importlib.util.spec_from_file_location("gate_isolated_r824", SCRIPTS / "gate-isolated.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_PYTEST_ENV_CASES = (("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1"), ("PYTEST_PLUGINS", "somepkg.plugin"), ("PYTEST_ADDOPTS", "-k nothing"),
                     ("PYTEST_DEBUG_TEMPROOT", "x-tmp-root"), ("PYTEST_THEME", "dark"))


def _clear_pytest_env(monkeypatch):
    for k in list(os.environ):
        if k.startswith("PYTEST_") and k != "PYTEST_CURRENT_TEST":
            monkeypatch.delenv(k, raising=False)


def test_r824_isolated_env_key_tracks_every_pytest_env_like_verifier(tmp_path, monkeypatch):
    """결함 재현(수정 전 실패): PYTEST_DISABLE_PLUGIN_AUTOLOAD 미설정→1 이 일반 검증기 지문은 바꾸는데 격리 env_key 는 그대로였다
    (격리 게이트가 플러그인 자동 적재가 다른 실행의 통과 결과를 재사용). 두 지문은 같은 입력에 같이 반응해야 한다 · 값 원문은 지문에 없음."""
    gi = _load_gate_isolated()
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    _clear_pytest_env(monkeypatch)
    base_iso, base_run = gi.env_key(), iv._env_fp_calc(tmp_path, True)
    assert base_iso and base_run.startswith("run:")
    for k, v in _PYTEST_ENV_CASES:
        monkeypatch.setenv(k, v)
        assert iv._env_fp_calc(tmp_path, True) != base_run, k          # 대조: 일반 검증기는 원래 반응
        iso = gi.env_key()
        assert iso != base_iso, k                                      # 격리 지문도 같이 반응
        assert len(v) < 4 or v not in iso
        monkeypatch.delenv(k)
        assert gi.env_key() == base_iso and iv._env_fp_calc(tmp_path, True) == base_run, k


def test_r824_pytest_env_selection_is_one_shared_source(tmp_path, monkeypatch):
    """두 경로가 같은 정본(lib/gate_env_inputs.pytest_env_items)을 쓴다 · 실행 상태 변수(PYTEST_CURRENT_TEST)는 지문에 안 들어감."""
    import gate_env_inputs as gei
    gi = _load_gate_isolated()
    assert gi.pytest_env_items is gei.pytest_env_items and iv.pytest_env_items is gei.pytest_env_items
    assert gei.pytest_env_items({"PYTEST_ADDOPTS": "a", "PYTEST_CURRENT_TEST": "t", "OTHER": "1"}) == [("PYTEST_ADDOPTS", "a")]
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    a, ra = gi.env_key(), iv._env_fp_calc(tmp_path, True)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/x.py::t (call)")
    assert gi.env_key() == a and iv._env_fp_calc(tmp_path, True) == ra


# ── R824 12-18 독립 판정(3c9df44f) «일반 지문 구조 충돌»: k=v 를 | 로 이어 붙이던 _env_fp_calc → 구조화 정규 직렬화 ──
_COLLIDE_A = {"PYTEST_A": "x|PYTEST_DISABLE_PLUGIN_AUTOLOAD=1"}            # 합성 경계값 (운영 설정 제안 아님)
_COLLIDE_B = {"PYTEST_A": "x", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}


def _fp_with(monkeypatch, tmp_path, env, run_only):
    _clear_pytest_env(monkeypatch)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    return iv._env_fp_calc(tmp_path, run_only)


@pytest.mark.parametrize("run_only", [True, False])
def test_r824_env_fp_value_with_separator_does_not_collide(tmp_path, monkeypatch, run_only):
    """결함 재현(수정 전 실패 · 같은 raw·같은 hash): A 의 값 안 «|이름=값» 과 B 의 별도 변수는 실제 설정이 다르다 → 다른 지문 (run_only·전체 둘 다)."""
    r = tmp_path if run_only else _repo(tmp_path)
    a = _fp_with(monkeypatch, r, _COLLIDE_A, run_only)
    b = _fp_with(monkeypatch, r, _COLLIDE_B, run_only)
    assert a and b and a != b
    assert a.startswith("run:" if run_only else "env:")                 # 접두사 계약 유지
    assert "PYTEST_DISABLE_PLUGIN_AUTOLOAD" not in a and "x|" not in a  # 값 원문은 해시에만


@pytest.mark.parametrize("run_only", [True, False])
def test_r824_env_fp_structured_keeps_normal_contracts(tmp_path, monkeypatch, run_only):
    """정상 옵션 변경 = 다른 지문 · 설정 순서·실행 상태 변수·무관 변수 = 같은 지문 (구조화로 바뀐 계약 없음)."""
    r = tmp_path if run_only else _repo(tmp_path)
    base = _fp_with(monkeypatch, r, {"PYTEST_ADDOPTS": "-q", "PYTEST_PLUGINS": "p1"}, run_only)
    assert _fp_with(monkeypatch, r, {"PYTEST_ADDOPTS": "-x", "PYTEST_PLUGINS": "p1"}, run_only) != base
    assert _fp_with(monkeypatch, r, {"PYTEST_PLUGINS": "p1", "PYTEST_ADDOPTS": "-q"}, run_only) == base   # 넣는 순서 무관
    _fp_with(monkeypatch, r, {"PYTEST_ADDOPTS": "-q", "PYTEST_PLUGINS": "p1"}, run_only)
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/x.py::t (call)")
    monkeypatch.setenv("SOME_UNRELATED_VAR_R824", "1")
    assert iv._env_fp_calc(r, run_only) == base


def test_r824_env_fp_plugin_list_boundary_is_structured(tmp_path, monkeypatch):
    """플러그인 이름·판 경계: 이름 안의 «=»·«,» 가 다른 플러그인 묶음과 같은 문자열이 되지 않는다 (종전 «이름=판» 을 «,» 로 이어 붙임)."""
    from importlib import metadata as md

    class _Dist:
        def __init__(self, v):
            self.version = v

    class _EP:
        def __init__(self, name, v):
            self.name, self.dist = name, _Dist(v)

    class _EPS(list):
        def select(self, group):
            return self if group == "pytest11" else []

    _clear_pytest_env(monkeypatch)
    monkeypatch.setattr(md, "entry_points", lambda: _EPS([_EP("a=1,b", "2")]))
    one = iv._env_fp_calc(tmp_path, True)
    monkeypatch.setattr(md, "entry_points", lambda: _EPS([_EP("a", "1"), _EP("b", "2")]))
    two = iv._env_fp_calc(tmp_path, True)
    assert one and two and one != two


def test_r824_env_fp_collision_not_reused_via_real_gate(tmp_path, monkeypatch):
    """실제 재사용 소비 경로(iv.regression_gate): A 조건의 통과를 B 조건에서 재사용하지 않는다 (수정 전: 같은 지문 → 재사용)."""
    _clear_pytest_env(monkeypatch)
    monkeypatch.delenv("REGRESSION_GATE_NO_REUSE", raising=False)
    r = _repo(tmp_path)
    _touch_src(r, "collide")
    for k, v in _COLLIDE_A.items():
        monkeypatch.setenv(k, v)
    first = iv.regression_gate(r)
    assert first["status"] == "pass" and "reused_from" not in first
    assert iv.regression_gate(r).get("reused_from") == first["at"]               # 같은 조건 = 재사용 (대조)
    _clear_pytest_env(monkeypatch)
    for k, v in _COLLIDE_B.items():
        monkeypatch.setenv(k, v)
    assert "reused_from" not in iv.regression_gate(r)                            # 다른 설정 = 불인정


# ── R824 12-18 (R375.md «첫 변경»·928b9809): 옵션 변경 = 과거 통과 불인정 · 같은 조건 = 재사용 · 정보 불명 = 재사용 금지 · 운영 재사용 OFF 유지 ──
# 실제 재사용 판정 경로(iv.regression_gate · gate-isolated.run → reusable) 로 증명한다 (지문 함수만 비교하는 위 시험의 보강).
_OPT_VAR = "PYTEST_THEME"                      # 시험 결과엔 영향 없는 무해한 PYTEST_* 값 — «이름이 PYTEST_ 로 시작» 만으로 지문이 반응해야 함


def _gi_repo(tmp_path):
    repo = tmp_path / "girepo"
    repo.mkdir()
    init_repo(repo, user=None)
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "t")
    (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    _git(repo, "commit", "-qm", "init")
    (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
    _git(repo, "add", "a.py")
    return repo


def _gi_runner(calls):
    import time

    def runner(wt):
        calls.append(wt)
        p = wt / ".claude" / "state" / "regression-gate.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"tree": _git(wt, "write-tree").stdout.strip(), "status": "pass", "at": int(time.time())}),
                     encoding="utf-8")
        return 0
    return runner


def test_r824_option_change_not_reused_same_condition_reused_via_real_gate(tmp_path, monkeypatch):
    """①② 일반 검증기 실제 경로: 같은 조건 반복 = 재사용(안정성) · PYTEST_* 옵션이 바뀌면 같은 트리의 이전 pass 를 불인정 · 되돌려도 방금 기록은 새 조건 기록이라 불인정."""
    _clear_pytest_env(monkeypatch)
    monkeypatch.delenv("REGRESSION_GATE_NO_REUSE", raising=False)
    r = _repo(tmp_path)
    _touch_src(r, "opt")
    first = iv.regression_gate(r)
    assert first["status"] == "pass" and "reused_from" not in first
    assert iv.regression_gate(r).get("reused_from") == first["at"]               # ② 같은 조건 = 재사용
    assert iv.regression_gate(r).get("reused_from")                              # ② 반복해도 안정
    monkeypatch.setenv(_OPT_VAR, "dark")
    changed = iv.regression_gate(r)
    assert changed["status"] == "pass" and "reused_from" not in changed          # ① 옵션 바뀜 = 과거 결과 불인정 (새로 실행)
    assert iv.regression_gate(r).get("reused_from") == changed["at"]             # 새 조건이 안정되면 그 조건끼리 재사용
    monkeypatch.setenv(_OPT_VAR, "light")                                        # 값만 달라도 불인정
    assert "reused_from" not in iv.regression_gate(r)
    monkeypatch.delenv(_OPT_VAR)                                                 # 옵션 제거도 조건 변경
    assert "reused_from" not in iv.regression_gate(r)


def test_r824_option_change_not_reused_via_isolated_gate(tmp_path, monkeypatch):
    """①② 격리 게이트 실제 경로(gate-isolated.run → reusable → 실제 env_key): PYTEST_DISABLE_PLUGIN_AUTOLOAD 등 모든 PYTEST_* 변경 = 다시 시험 · 같은 조건 = 재사용."""
    gi = _load_gate_isolated()
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])                    # 패키지 목록만 고정 (6초 조회 생략)
    _clear_pytest_env(monkeypatch)
    repo = _gi_repo(tmp_path)
    monkeypatch.setenv("ORCH_GATE_WORKTREE", str(tmp_path / "wt"))
    calls = []
    assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == 1
    assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == 1             # ② 같은 조건 = 재사용
    assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == 1
    n = 1
    for k, v in _PYTEST_ENV_CASES:
        monkeypatch.setenv(k, v)
        assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == n + 1, k   # ① 옵션 바뀜 = 다시 시험
        n += 1
        assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == n, k       # 새 조건 안정 = 재사용
        monkeypatch.delenv(k)
        assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == n + 1, k   # 제거 = 또 조건 변경
        n += 1
    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/x.py::t (call)")           # 기존 무시 변수 = 조건 아님 → 재사용
    assert gi.run(repo, _gi_runner(calls)) == 0 and len(calls) == n


def test_r824_unknown_env_or_failed_shared_source_never_reuses(tmp_path, monkeypatch):
    """③ 정보 불명 = 재사용 금지. 정본(gate_env_inputs) import 실패 → 격리 env_key None → 같은 트리·HEAD·기록이어도 불인정 ·
    일반 검증기는 정본 없으면 모듈 적재 자체가 실패(fail-closed) · pytest 플러그인 목록 조회 실패 = 지문 빈 값 = 재사용 안 함."""
    gi = _load_gate_isolated()
    monkeypatch.setitem(gi._ENV_CACHE, "pkgs", ["pkg==1.0"])
    assert gi.env_key()                                                          # 대조: 정상일 땐 지문 있음
    good = {"tree": "t", "status": "pass", "isolated": {"head": "h", "env": gi.env_key()}}
    assert gi.reusable(good, "t", "h")
    monkeypatch.setattr(gi, "pytest_env_items", None)                            # 정본 못 불러온 상태
    assert gi.env_key() is None and not gi.reusable(good, "t", "h")
    # 실제 import 실패 경로: 정본 모듈을 불러올 수 없게 한 새 프로세스
    code = ("import sys, importlib.util\n"
            "sys.modules['gate_env_inputs'] = None\n"
            "spec = importlib.util.spec_from_file_location('gi_x', sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
            "m._ENV_CACHE['pkgs'] = ['p==1']\n"
            "print('GEI', m._GEI, m.env_key())\n"
            "sys.path.insert(0, sys.argv[2])\n"
            "try:\n    import independent_verifier\n    print('IV loaded')\nexcept ImportError:\n    print('IV ImportError')\n")
    out = subprocess.run([sys.executable, "-I", "-c", code, str(SCRIPTS / "gate-isolated.py"), str(SCRIPTS / "lib")],
                         capture_output=True, text=True, timeout=120).stdout
    assert "GEI None None" in out and "IV ImportError" in out, out
    # 환경 정보 불명 (패키지 목록 못 읽음 · pytest 플러그인 목록 못 읽음)
    monkeypatch.undo()
    gi2 = _load_gate_isolated()
    monkeypatch.setitem(gi2._ENV_CACHE, "pkgs", None)
    assert gi2.env_key() is None
    from importlib import metadata as _md

    def boom():
        raise RuntimeError("entry points unreadable")
    monkeypatch.setattr(_md, "entry_points", boom)
    assert iv._env_fp_calc(tmp_path, True) == ""
    _clear_pytest_env(monkeypatch)
    r = _repo(tmp_path)
    _touch_src(r, "unk")
    a, b = iv.regression_gate(r), iv.regression_gate(r)
    assert "reused_from" not in a and "reused_from" not in b                    # 지문 불명끼리 같아도 재사용 X


def test_r824_production_reuse_off_switches_kept(tmp_path, monkeypatch):
    """④ 운영 재사용 OFF 유지: (a) nodeid 단위 재사용은 그림자만(mode off · 판정 불변) (b) REGRESSION_GATE_NO_REUSE=1 은 환경 지문 값이 아니라
    «재사용 스위치»로 동작(지문엔 안 들어감 → 켜도 지문 불변, 그러나 재사용은 막힘)."""
    import inspect
    sh = iv.reuse_shadow(Path("."), None, {"env_run_fp": "x"})
    assert sh["mode"] == "off" and sh["status"] == "UNKNOWN"
    src = inspect.getsource(iv.reuse_shadow)
    assert '"mode": "off"' in src and '"mode": "on"' not in src and "reuse_mode" not in src   # 켜는 분기 없음
    _clear_pytest_env(monkeypatch)
    r = _repo(tmp_path)
    fp = iv._gate_env_fp(r)
    monkeypatch.setenv("REGRESSION_GATE_NO_REUSE", "1")
    assert iv._gate_env_fp(r) == fp                                              # 스위치는 지문 입력이 아님
    _touch_src(r, "off")
    a, b = iv.regression_gate(r), iv.regression_gate(r)
    assert a["status"] == "pass" and "reused_from" not in a and "reused_from" not in b   # 스위치 ON = 재사용 없음
