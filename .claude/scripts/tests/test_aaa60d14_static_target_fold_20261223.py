"""R375 aaa60d14 긴급 정정 (USER-CORRECTION-20261223-AAA60D14 · 12-23).

철회: «계약 시험 test_repo_has_no_opaque_dynamic_import 가 조립 이름 반례를 막는다» 는 틀렸다 — 종전 검출기는 인자 근처에
길이 3 이상 문자열 조각 하나만 있으면 통과시켰고('mod_' + 입력값 통과), 영향 선택(색인·legacy·raw·도우미 전이)은 조립된 이름을
복원하지 않아 «"foo_" + "widget"» 로 불러오는 시험이 조용히 빠졌다.
정정: «상수로 끝까지 접을 수 있을 때만 투명» 인 정적 대상 해석(independent_verifier.static_import_targets) 한 곳을
 ① 계약 검출기 ② 색인·legacy·raw 시험 선택 ③ 도우미 전이가 같이 쓴다. 접히면 정확한 대상 선택 · 안 접히면 계약에서 검출 +
 실행 선택에서는 그 시험을 보수 포함. eval 없음.
이 파일의 기대값은 공통 함수 출력이 아니라 손으로 적은 독립 기대값이다 (두 경로가 같다는 것만으로 합격 아님).
역검증: IV_SRC=<수정 전 판 independent_verifier.py> · AAA_DET_SRC=<수정 전 판 test_aaa60d14_dynamic_import_literal_20261219.py>
"""
from __future__ import annotations

import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve()
LIB = HERE.parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
DET = Path(os.environ.get("AAA_DET_SRC") or HERE.with_name("test_aaa60d14_dynamic_import_literal_20261219.py")).resolve()
sys.path.insert(0, str(SRC.parent))
sys.path.insert(0, str(HERE.parents[1]))
_spec = importlib.util.spec_from_file_location("iv_aaa60d14_fold", SRC)
iv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = iv
_spec.loader.exec_module(iv)
_dspec = importlib.util.spec_from_file_location("aaa60d14_detector", DET)
det = importlib.util.module_from_spec(_dspec)
_dspec.loader.exec_module(det)
from tests._gitkit import init_repo  # noqa: E402

IMP = "import importlib, importlib.util, sys, glob\nfrom pathlib import Path\nLIB = Path('lib')\n"


def _opaque(body: str):
    return det.opaque_dynamic_imports(IMP + body)


def _targets(body: str):
    r = iv.static_import_targets(IMP + body)
    assert r is not None
    return sorted(r["targets"]), r["opaque"]


# ── ① 계약 검출기: 반례 4개 (수정 전 검출기는 문자열 조각 하나로 통과) ───────────────────────────────────────────────
@pytest.mark.parametrize("body", [
    "name = input()\nimportlib.import_module('mod_' + name)\n",                                   # + 결합 (조각 'mod_' 4자)
    "name = input()\nimportlib.import_module('%s_widget' % name)\n",                              # % 서식
    "name = input()\nimportlib.import_module(f'{name}_widget')\n",                                # 접히지 않는 f-string
    "for p in LIB.glob('test_*.py'):\n    importlib.util.spec_from_file_location(p.stem, p)\n",   # glob + spec_from_file_location
], ids=["concat", "percent", "fstring", "glob"])
def test_detector_flags_assembled_and_glob(body):
    assert _opaque(body), "조립·무늬 대상이 투명으로 통과됨"


@pytest.mark.parametrize("body", [
    "importlib.util.spec_from_file_location('m', LIB / 'test_*.py')\n",          # 무늬 글자가 든 조각 = 완전한 대상 아님
    "importlib.import_module(sys.argv[1])\n",                                    # 외부 입력
    "importlib.import_module(f'{input()}_widget')\n",
    "A = 'foo'\nimportlib.import_module(f'{A!r}_widget')\n",                     # 변환 지정
    "A = 'foo'\nimportlib.import_module(f'{A:>10}_widget')\n",                   # 서식 지정
    "A = 'foo'\nimportlib.import_module('{:>10}_widget'.format(A))\n",
    "A = 'foo'\nimportlib.import_module('{a}_widget'.format(a=A))\n",            # 키워드 인자 서식
    "A = 'foo'\nimportlib.import_module('%(a)s_widget' % {'a': A})\n",
    "A = 'foo'\nimportlib.import_module('%5s_widget' % A)\n",                    # 폭 지정 (자원 상한 · 허용 꼴 아님)
    "A = 'foo'\nimportlib.import_module('%s_%s' % (A,))\n",                      # 서식 예외 (인자 부족) — 예외 없이 불투명
    "A = 'foo'\nimportlib.import_module('{1}_widget'.format(A))\n",              # 서식 예외 (IndexError)
    "A = 'foo'\nimportlib.import_module('%d_widget' % A)\n",                     # 서식 예외 (TypeError)
    "A = 'foo'\nA = 'bar'\nimportlib.import_module(A + '_widget')\n",            # 재대입된 상수
    "A = 'foo'\ndef g():\n    global A\n    A = input()\nimportlib.import_module(A + '_widget')\n",   # 함수가 전역을 바꿈
    "A = 'foo'\ndef f(A):\n    importlib.import_module(A + '_widget')\n",        # 스코프: 인자가 모듈 상수를 가림 · 호출부 없음
    "A = 'foo'\ndef f():\n    A = input()\n    importlib.import_module(A + '_widget')\n",             # 스코프: 지역 대입이 가림
    "def load(p):\n    importlib.util.spec_from_file_location('m', p)\nkw = {}\nload(**kw)\n",       # **kwargs 호출
    "importlib.import_module(" + " + ".join(["'ab'"] * 300) + ")\n",             # 자원 상한: 아주 긴 식
    "importlib.import_module('" + "a" * 700 + "' + '" + "b" * 700 + "')\n",      # 자원 상한: 결과 길이
])
def test_detector_opaque_counterexamples(body):
    assert _opaque(body)
    targets, opaque = _targets(body)
    assert opaque and targets == []


@pytest.mark.parametrize("body,expected", [
    ("importlib.import_module('foo_' + 'widget')\n", ["foo_widget"]),
    ("importlib.import_module('%s_%s' % ('foo', 'widget'))\n", ["foo_widget"]),
    ("A = 'foo'\nimportlib.import_module(f'{A}_widget')\n", ["foo_widget"]),
    ("A = 'foo'\nimportlib.import_module('{}_{}'.format(A, 'widget'))\n", ["foo_widget"]),
    ("A = 'foo'\nimportlib.import_module('{0}_widget'.format(A))\n", ["foo_widget"]),
    ("N = 3\nimportlib.import_module('mod%d_x' % N)\n", ["mod3_x"]),
    ("P = LIB / ('foo_' + 'widget.py')\nimportlib.util.spec_from_file_location('m', P)\n", ["foo_widget.py"]),   # 기존 Path 조합
    ("P = LIB / 'lib' / 'proc_lock.py'\nimportlib.util.spec_from_file_location('m', str(P))\n", ["proc_lock.py"]),
    ("for m in ('alpha_mod', 'beta_mod'):\n    importlib.import_module(m)\n", ["alpha_mod", "beta_mod"]),          # 유한 상수 목록
    ("for m in ('alpha', 'beta'):\n    importlib.import_module(m + '_mod')\n", ["alpha_mod", "beta_mod"]),
    ("def load(name):\n    return importlib.util.spec_from_file_location(name, LIB / (name + '.py'))\n"
     "load('foo_widget')\nload('bar_other')\n", ["bar_other.py", "foo_widget.py"]),                                # 같은 파일 호출부 전부 상수
    ("def load(tag, path=None):\n    return importlib.util.spec_from_file_location(tag, path)\n"
     "load('m', path=LIB / 'foo_widget.py')\n", ["foo_widget.py"]),                                                # 키워드 인자 호출
    ("importlib.util.spec_from_file_location(name='m', location=LIB / 'foo_widget.py')\n", ["foo_widget.py"]),
    ("import os\nS = os.environ.get('X_SRC') or (LIB / 'foo_widget.py')\nimportlib.util.spec_from_file_location('m', S)\n",
     ["foo_widget.py"]),                                                                                           # 환경 값 or 기본 경로
    ("A = 'foo'\ndef f():\n    importlib.import_module(A + '_widget')\n", ["foo_widget"]),                         # 함수 안에서 모듈 상수 읽기
])
def test_fully_folded_targets_are_exact(body, expected):
    targets, opaque = _targets(body)
    assert opaque == [] and targets == expected
    assert _opaque(body) == []


def test_helper_import_contract_kept():
    """시험 모듈에서 가져온 대상 이름 = «선택된 시험 모듈 import 상속» 규칙이 담당 (기존 계약) — 투명."""
    assert _opaque("from test_helper_scn import SCRIPT\nimportlib.util.spec_from_file_location('m', SCRIPT)\n") == []
    assert _opaque("from somewhere import SCRIPT\nimportlib.util.spec_from_file_location('m', SCRIPT)\n")


def test_no_eval_and_syntax_error_is_none():
    assert iv.static_import_targets("def (:\n") is None
    src = Path(SRC).read_text(encoding="utf-8")
    a = src.index("def static_import_targets")
    block = src[src.rindex("_STATIC_TARGET_POLICY =", 0, a):a + 4000]
    tree = ast.parse(src)
    names = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "eval(" not in block and "exec(" not in block and "literal_eval" not in block
    assert "eval" not in names


def test_cache_follows_policy_version(monkeypatch):
    """캐시 정책 버전: 판정 규칙 판이 바뀌면 같은 본문도 다시 계산한다 (옛 결과 재사용 금지)."""
    assert iv._REF_POLICY != "ref-1"                                  # 지문 내용이 바뀌었으므로 판 올림
    text = IMP + "importlib.import_module('foo_' + 'widget')\n"
    iv._REF_FEATS.clear()
    r1 = iv._static_targets_cached(text)
    assert iv._static_targets_cached(text) is r1                      # 같은 판 = 재사용
    monkeypatch.setattr(iv, "_STATIC_TARGET_POLICY", "static-target-test")
    r2 = iv._static_targets_cached(text)
    assert r2 is not r1 and r2["policy"] == "static-target-test"


# ── ②③ 실행 선택: 색인·legacy 두 경로 각각 독립 기대값 ────────────────────────────────────────────────────────────
def _w(root, rel, txt):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")


ASSEMBLED = {
    "tests/test_concat.py": "import importlib\ndef test_c():\n    assert importlib.import_module('foo_' + 'widget')\n",
    "tests/test_pct.py": "import importlib\ndef test_p():\n    assert importlib.import_module('%s_widget' % 'foo')\n",
    "tests/test_fstr.py": "import importlib\nP = 'foo'\ndef test_f():\n    assert importlib.import_module(f'{P}_widget')\n",
    "tests/test_fmt.py": "import importlib\ndef test_m():\n    assert importlib.import_module('{}_{}'.format('foo', 'widget'))\n",
}
GLOB = ("import importlib.util\nfrom pathlib import Path\ndef test_g():\n"
        "    for p in (Path(__file__).parent.parent / 'lib').glob('*.py'):\n"
        "        assert importlib.util.spec_from_file_location(p.stem, p)\n")


def _repo(tmp_path):
    r = tmp_path / "h"
    _w(r, "lib/foo_widget.py", "def f():\n    return 1\n")
    _w(r, "lib/bar_other.py", "def g():\n    return 2\n")
    _w(r, "tests/test_direct.py", "import foo_widget\ndef test_d():\n    assert foo_widget\n")     # 글자로 언급 (선택이 비지 않게)
    for rel, txt in ASSEMBLED.items():
        _w(r, rel, txt)
    _w(r, "tests/test_glob_loader.py", GLOB)
    _w(r, "tests/test_other_concat.py", "import importlib\ndef test_o():\n    assert importlib.import_module('bar_' + 'other')\n")
    _w(r, "tests/test_unrelated.py", "import bar_other\ndef test_u():\n    assert 1\n")
    # 도우미 전이: 조립된 대상 이름을 가진 도우미 시험 ← 그것을 import 하는 시험 ← 그 도우미를 조립 이름으로 불러오는 시험
    _w(r, "tests/test_helper_asm.py", "SCRIPT = 'foo_' + 'widget.py'\ndef test_h():\n    assert SCRIPT\n")
    _w(r, "tests/test_consumer_asm.py", "from test_helper_asm import SCRIPT\ndef test_k():\n    assert SCRIPT\n")
    _w(r, "tests/test_dyn_helper.py", "import importlib\ndef test_y():\n    assert importlib.import_module('test_' + 'helper_asm')\n")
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
@pytest.mark.parametrize("rel", sorted(ASSEMBLED))
def test_selection_restores_assembled_name(tmp_path, monkeypatch, mode, rel):
    """정상 반환 오선택 반례: 다른 시험(test_direct)이 글자로 언급해 선택이 비지 않을 때, 조립 이름으로 불러오는 시험도 선택된다."""
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["lib/foo_widget.py"])
    assert "tests/test_direct.py" in out["tests"], out                    # 정상 입력 (수정 전에도 통과)
    assert not out.get("full"), out
    assert rel in out["tests"], out["tests"]


@pytest.mark.parametrize("mode", ["1", "0"])
def test_selection_exact_set_and_conservative_glob(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["lib/foo_widget.py"])
    assert not out.get("full"), out
    expected = {"tests/test_direct.py", *ASSEMBLED, "tests/test_glob_loader.py",       # glob = 접히지 않음 → 보수 포함
                "tests/test_helper_asm.py",                                            # 조립된 'foo_widget.py' 를 가진 도우미
                "tests/test_consumer_asm.py",                                          # 그 도우미를 import (대상 참조 상속)
                "tests/test_dyn_helper.py"}                                            # 그 도우미를 조립 이름으로 import (전이)
    assert set(out["tests"]) == expected, sorted(set(out["tests"]) ^ expected)
    assert "보수 포함" in out["why"]["tests/test_glob_loader.py"]
    assert "tests/test_other_concat.py" not in out["tests"] and "tests/test_unrelated.py" not in out["tests"]


@pytest.mark.parametrize("mode", ["1", "0"])
def test_selection_other_target_is_exact(tmp_path, monkeypatch, mode):
    """bar_other 변경 → 'bar_' + 'other' 시험과 글자 언급 시험 · foo 쪽 조립 시험은 안 들어온다 (glob 만 보수 포함)."""
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["lib/bar_other.py"])
    assert not out.get("full"), out
    assert set(out["tests"]) == {"tests/test_other_concat.py", "tests/test_unrelated.py", "tests/test_glob_loader.py"}, out["tests"]


@pytest.mark.parametrize("mode", ["1", "0"])
def test_changed_helper_selects_assembled_importer(tmp_path, monkeypatch, mode):
    """③ 도우미 전이: 바뀐 시험 모듈을 조립 이름('test_' + 'helper_asm')으로 불러오는 시험도 따라온다."""
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["tests/test_helper_asm.py"])
    assert "tests/test_consumer_asm.py" in out["tests"]                   # 기존 계약 (글자 import)
    assert "tests/test_dyn_helper.py" in out["tests"], out["tests"]
    assert "tests/test_glob_loader.py" in out["tests"]                    # 접히지 않는 동적 import = 보수 포함
    assert "tests/test_unrelated.py" not in out["tests"] and "tests/test_concat.py" not in out["tests"]


@pytest.mark.parametrize("mode", ["1", "0"])
def test_deleted_moved_unrelated_still_work(tmp_path, monkeypatch, mode):
    """기존 정상/삭제/이동/무관: 삭제·이동된 파일 이름도 같은 규칙으로 선택 · 문서만 바꾸면 선택 없음."""
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    r = _repo(tmp_path)
    subprocess.run(["git", "mv", "lib/bar_other.py", "lib/bar_moved.py"], cwd=r, check=True, capture_output=True)
    (r / "lib/foo_widget.py").unlink()
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    out = iv.impact_selection(r, ["lib/foo_widget.py", "lib/bar_other.py", "lib/bar_moved.py"])
    if not out.get("full"):
        assert {"tests/test_direct.py", "tests/test_concat.py", "tests/test_other_concat.py",
                "tests/test_unrelated.py"} <= set(out["tests"]), out["tests"]
    else:
        assert "tests/test_direct.py" in out["tests"] and "tests/test_concat.py" in out["tests"], out
    _w(r, "docs/a.md", "x\n")
    doc = iv.impact_selection(r, ["docs/a.md"])
    assert doc["tests"] == [] and not doc.get("full")


@pytest.mark.parametrize("mode", ["1", "0"])
def test_normal_literal_selection_unchanged(tmp_path, monkeypatch, mode):
    """정상 입력 (수정 전 판에서도 통과): 글자로 언급한 시험은 선택 · 무관 시험은 제외."""
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["lib/foo_widget.py"])
    assert "tests/test_direct.py" in out["tests"] and "tests/test_unrelated.py" not in out["tests"]
    assert det.opaque_dynamic_imports("import importlib, sys\nfor m in sys.argv[1:]:\n    importlib.import_module(m)\n")
    assert det.opaque_dynamic_imports("import importlib.util\nP = ROOT / 'lib' / 'proc_lock.py'\n"
                                      "spec = importlib.util.spec_from_file_location('m', P)\n") == []


def test_deep_assembly_does_not_crash():
    """12-24 검토 B2: 항 450개 조립식 import 대상 → 종전 ast.unparse RecursionError 로 static_import_targets 예외 (영향 선택 중단)
    · 지금은 «접을 수 없음» 으로 opaque 에 남고 끝난다 (보수 처리 그대로)."""
    t = "import importlib\nx = input()\nimportlib.import_module(%s)\n" % "+".join(["x"] * 450)
    r = iv.static_import_targets(t)
    assert r is not None and r["opaque"] and r["opaque"][0][0] == 3
