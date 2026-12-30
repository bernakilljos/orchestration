"""R375 aaa60d14 잔여 — 실행 시 조립되는 동적 import 의 영향도 선택 보수성 감시.

impact_selection(lib/independent_verifier.py) 은 파일 본문에 바뀐 모듈 이름이 글자로 나오는지로 참조를 찾는다.
동적 import(import_module·__import__·spec_from_file_location·run_path·run_module)의 대상 이름이 그 파일
어디에도 글자로 없으면(목록 열거·외부 입력으로 조립) 참조를 못 찾아 영향 시험에서 빠질 수 있다.
12-19 실측: 생산 코드 41곳·시험 84곳 모두 대상 파일 이름 리터럴이 같은 파일에 있음 → 이 불변식을 시험으로 고정한다.
새로 이름 없는 동적 import 가 생기면 이 시험이 실패 → 그 파일을 영향도 규칙(전체 회귀 또는 명시 목록)에 넣고 예외 목록에 사유와 함께 추가.
"""
import ast
import subprocess
from pathlib import Path

import pytest

import sys  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
# 사유 있는 예외만 (경로: 사유) — 영향도 판정 대상이 아닌 증거 재현 스크립트
_ALLOW = {
    ".claude/scripts/tests/test_sqlite_workload_20261217.py": "역검증 시험 · 대상 = 환경 변수 NO_SRC 로 준 nightly-optimize 옛 판 사본 · 없으면 정본 모듈(_load) · kit 가 import 하지 않음",
    ".claude/scripts/tests/test_rag_lock_owner_20261226.py": "역검증 시험 · 대상 = 환경 변수 UPAP_PATH 로 준 user_prompt_auto_planner 옛 판 사본 · 없으면 정본 모듈(_mod) · kit 가 import 하지 않음",
    ".ai-collab/evidence/R375/52603ca4_decision_replay_20261218.py": "증거 재생 스크립트 · 대상 = 명령줄로 준 ai-collab-report 수정 전/후 판 · kit 가 import 하지 않음 (12-23 정정: 종전엔 문자열 조각으로 통과)",
    ".ai-collab/evidence/R375/d9a7f80d_fp_bench_20261222.py": "증거 측정 스크립트 · 대상 = 명령줄로 준 statusline_context 사본(수정 전/후 비교) · kit 가 import 하지 않음",
    ".ai-collab/evidence/R375/r824_t06_batch_bench_20261222.py": "증거 측정 스크립트 · 대상 = 같은 파일 안 측정 대상 표(script) · kit 가 import 하지 않음",
    ".ai-collab/evidence/R375/3fec6744_tab_reuse_measure_20261229.py": "증거 측정 스크립트 · 대상 = 명령줄로 준 web-control 수정 전/후 판 · kit 가 import 하지 않음",
    ".claude/hooks/pre-dispatch-guard.py": "훅 실행기 · 대상 = settings 등록 훅 이름(argv) · 바뀐 등록 훅은 impact_selection «hook 등록 파일» 규칙(직접 시험 없으면 전체 회귀)",
    ".claude/hooks/prompt-dispatch.py": "프롬프트 훅 디스패처 · 대상 모듈 = 같은 파일 순서 표(order) · 디스패처 자신이 모듈 이름을 글자로 가져 참조 색인에 잡힘",
    ".claude/hooks/prompt/_common.py": "load_script(name) · 대상 이름은 호출 파일이 글자 상수로 넘김 — 아래 test_load_script_callers_pass_literal_names 가 고정 (호출 파일이 참조 색인에 직접 잡힘)",
    ".claude/hooks/tool-dispatch.py": "훅 디스패처 · 대상 모듈 = 같은 파일 등록표 · impact_selection «hook 등록 파일» 규칙이 등록표를 읽어(_hook_registrations) 직접 시험 없으면 전체 회귀 (12-23 정정: 종전엔 문자열 조각으로 통과)",
    ".claude/scripts/sot-drift-check.py": "정본 대조 검사기 · 대상 = .claude/config/official-pricing.json «consumers» 의 module(지금 lib/record_call.py) · 소비자를 config 로 넘기는 설계 (12-24 게이트 c45a3e5f 에서 검출 · kit 가 이 파일을 import 하지 않음 · resume-last-24h.py:188 가 파일 경로로 적재 — 그 줄이 «sot-drift-check.py» 글자를 가져 참조 색인에 잡힘)",
    ".claude/scripts/tests/test_r375_a79d_dispatch_starvation_20261214.py": "다중 프로세스 일꾼 인자 튜플로 경로 전달 · 같은 파일 SCRIPT 상수에 'request-ledger.py' 리터럴(본문 언급으로 선택됨)",
}


def opaque_dynamic_imports(text: str):
    """대상을 «상수로 끝까지 접을 수 없는» 동적 import 목록 [(줄, 인자)].
    12-23 USER-CORRECTION-20261223-AAA60D14: 종전 검출기는 인자 근처에 길이 3 이상 문자열 조각 하나만 있으면 통과시켰다
    ('mod_' + 입력값 · '%s_x' % 입력값 · glob 무늬) → 영향 선택과 같은 정적 해석(independent_verifier.static_import_targets)을
    그대로 쓴다 — 검출기와 선택이 다른 기준을 갖지 않는다. 문법 오류는 SyntaxError (종전과 같음)."""
    res = iv.static_import_targets(text)
    if res is None:
        raise SyntaxError("정적 해석 불가 (문법 오류)")
    return [(line, expr) for line, expr, _why in res["opaque"]]


def _tracked_py():
    r = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "*.py"], cwd=ROOT,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return [p for p in r.stdout.splitlines() if p.strip()]


def test_detector_flags_assembled_name_and_passes_literal():
    # 역검증: 목록 열거·외부 입력 조립은 잡고, 이름 리터럴이 있으면 통과
    bad = "import importlib, sys\nfor m in sys.argv[1:]:\n    importlib.import_module(m)\n"
    bad2 = "import importlib\nname = input()\nimportlib.import_module('x' + name)\n"
    good = "import importlib.util\nP = ROOT / 'lib' / 'proc_lock.py'\nspec = importlib.util.spec_from_file_location('m', P)\n"
    good2 = "import importlib\nfor m in ('alpha_mod', 'beta_mod'):\n    importlib.import_module(m)\n"
    assert opaque_dynamic_imports(bad)
    assert opaque_dynamic_imports(bad2)  # 'x' 는 이름 길이 미달 + input 조합 → 이름 추적 불가로 잡혀야 함
    assert opaque_dynamic_imports(good) == []
    assert opaque_dynamic_imports(good2) == []


def test_short_prefix_only_is_opaque():
    src = "import importlib\nname = input()\nimportlib.import_module('m_' + name)\n"
    # 'm_' 은 2글자 → 이름으로 추적 불가 = 불투명
    assert opaque_dynamic_imports(src)


def test_repo_has_no_opaque_dynamic_import():
    found = {}
    for rel in _tracked_py():
        if rel in _ALLOW:
            continue
        p = ROOT / rel
        try:
            text = p.read_text(encoding="utf-8")
            hits = opaque_dynamic_imports(text)
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        if hits:
            found[rel] = hits
    assert not found, ("이름 리터럴 없는 동적 import — impact_selection 이 참조를 못 찾음 · "
                       "영향도 규칙 보강 또는 _ALLOW 에 사유 추가: %r" % found)


def test_allow_list_entries_have_reason():
    """75차 #9: 사유가 빈 문자열이어도 허용됐다 → 항목마다 사유 글자가 있어야 한다."""
    empty = [rel for rel, why in _ALLOW.items() if not str(why or "").strip()]
    assert not empty, empty


def test_allow_list_entries_still_exist():
    tracked = set(_tracked_py())
    for rel in _ALLOW:
        assert rel in tracked, "예외 목록의 파일이 사라짐 — 목록에서 제거: " + rel


def test_allow_list_entries_are_still_opaque():
    """예외는 실제로 접히지 않는 곳만 — 해석 가능해진 파일이 목록에 남으면(불필요한 예외) 실패."""
    for rel in _ALLOW:
        assert opaque_dynamic_imports((ROOT / rel).read_text(encoding="utf-8")), "이제 대상이 해석됨 — 목록에서 제거: " + rel


def test_load_script_callers_pass_literal_names():
    """_ALLOW «.claude/hooks/prompt/_common.py» 의 근거 고정: load_script 호출부는 전부 이름을 글자 상수로 넘긴다."""
    bad = []
    for rel in _tracked_py():
        if not rel.startswith(".claude/"):
            continue
        try:
            tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        except (OSError, SyntaxError, UnicodeDecodeError, ValueError):
            continue
        for n in ast.walk(tree):
            if isinstance(n, ast.Call) and getattr(n.func, "id", getattr(n.func, "attr", None)) == "load_script":
                arg = n.args[0] if n.args else None
                if not (isinstance(arg, ast.Constant) and isinstance(arg.value, str)):
                    bad.append("%s:%d" % (rel, n.lineno))
    assert not bad, "load_script 에 상수가 아닌 이름 — 호출 파일이 참조 색인에 안 잡힘: %r" % bad


@pytest.mark.parametrize("src", [
    "import importlib\nname = input()\nimportlib.import_module('mod_' + name)\n",
    "import importlib\nname = input()\nimportlib.import_module('%s_widget' % name)\n",
    "import importlib\nname = input()\nimportlib.import_module(f'{name}_widget')\n",
    "import importlib.util, pathlib\nfor p in pathlib.Path('lib').glob('test_*.py'):\n    importlib.util.spec_from_file_location(p.stem, p)\n",
])
def test_detector_flags_fragment_only_assembly(src):
    """12-23 정정 반례: 문자열 조각이 3자 이상이어도 대상이 끝까지 접히지 않으면 불투명."""
    assert opaque_dynamic_imports(src)


# ── 시험 모듈 사이 import (12-19 실측 빈틈) ─────────────────────────────────────────────
import os  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests._gitkit import init_repo  # noqa: E402


def _w(root, rel, txt):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")


def _repo(tmp_path):
    r = tmp_path / "h"
    _w(r, "lib/foo_widget.py", "def f():\n    return 1\n")
    _w(r, "lib/bar_other.py", "def g():\n    return 2\n")
    # 도우미 시험: 대상 이름을 본문에 가짐
    _w(r, "tests/test_helper_scn.py", "import pathlib\nSCRIPT = pathlib.Path('lib') / 'foo_widget.py'\n"
                                      "def test_h():\n    assert SCRIPT.name\n")
    # 소비 시험: 대상 이름 없이 도우미에서 SCRIPT 만 가져옴
    _w(r, "tests/test_consumer_a.py", "from test_helper_scn import SCRIPT\ndef test_c():\n    assert SCRIPT\n")
    _w(r, "tests/test_consumer_b.py", "def test_d():\n    import test_helper_scn\n    assert test_helper_scn\n")
    # 무관 시험
    _w(r, "tests/test_unrelated.py", "import bar_other\ndef test_u():\n    assert 1\n")
    init_repo(r, user=None)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    return r


@pytest.fixture(autouse=True)
def _clean_iv(monkeypatch):
    monkeypatch.delenv("ORCH_IMPACT_INDEX", raising=False)
    for c in ("_REF_FEATS", "_REF_STATS", "_COLLECT_CACHE"):
        getattr(iv, c, {}).clear()
    yield


@pytest.mark.parametrize("mode", ["1", "0"])
def test_changed_helper_test_selects_its_importers(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    out = iv.impact_selection(r, ["tests/test_helper_scn.py"])
    assert "tests/test_consumer_a.py" in out["tests"] and "tests/test_consumer_b.py" in out["tests"], out
    assert "tests/test_unrelated.py" not in out["tests"]


@pytest.mark.parametrize("mode", ["1", "0"])
def test_target_change_selects_tests_importing_selected_helper(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    out = iv.impact_selection(r, ["lib/foo_widget.py"])
    if out.get("full"):
        pytest.skip("전체 회귀 사유 발생 — 이 표본에서 선택 범위 검사 불가: %s" % out["full"])
    assert "tests/test_helper_scn.py" in out["tests"], out
    assert "tests/test_consumer_a.py" in out["tests"], out          # 대상 참조 상속
    assert "tests/test_unrelated.py" not in out["tests"]


def test_docs_only_change_still_selects_nothing(tmp_path):
    r = _repo(tmp_path)
    _w(r, "docs/a.md", "x\n")
    out = iv.impact_selection(r, ["docs/a.md"])
    assert out["tests"] == [] and not out.get("full")
