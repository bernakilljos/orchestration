"""R375 a60ef0ea (12-23) — 중간 표적 시험 선택: 대상을 정적으로 알 수 없는 «스크립트 실행» 도 보수 포함.

재현(수정 전): 폴더를 열거해 스크립트를 차례로 실행하는 시험(`for f in tools.glob('*.py'): subprocess.run([sys.executable, str(f)])`)·
외부 입력으로 경로를 조립해 실행하는 시험은, 다른 시험이 바뀐 파일을 글자로 언급해 선택이 비지 않으면 조용히 빠졌다
(full 없음 = 게이트가 고른 시험만 실행 → 실제로 그 파일을 돌리는 시험이 미실행). 동적 import 는 이미 보수 포함(aaa60d14)인데
같은 종류인 subprocess 실행은 보지 않았다.
정정: static_import_targets 가 "opaque_run"(열거·외부 입력에서 온 스크립트를 인터프리터로 실행) 을 함께 돌려주고, 영향 선택의
기존 보수 포함 규칙(OPAQUE_IMPORT_WHY)이 그것도 본다. 계약 검출기가 쓰는 "opaque"(동적 import)는 그대로.
넓히지 않은 것: 인자·속성처럼 해석기가 못 따라갈 뿐인 대상(kit 실측 9개 시험 — 전부 대상 이름을 글자로 가짐)은 불투명 아님.
기대값은 손으로 적은 독립 기대값. 역검증: IV_SRC=<수정 전 판 independent_verifier.py> → ①②④ 실패 · ③⑤ 는 양쪽 통과(기존 계약).
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve()
LIB = HERE.parents[1] / "lib"
SRC = Path(os.environ.get("IV_SRC") or (LIB / "independent_verifier.py")).resolve()
sys.path.insert(0, str(LIB))                       # 옛 판을 다른 폴더에서 읽어도 형제 모듈은 현재 lib 것을 쓴다
sys.path.insert(0, str(HERE.parents[1]))
_spec = importlib.util.spec_from_file_location("iv_a60ef0ea_mid", SRC)
iv = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = iv
_spec.loader.exec_module(iv)
from tests._gitkit import init_repo  # noqa: E402

HEAD = "import os, subprocess, sys\nfrom pathlib import Path\nTOOLS = Path('tools')\n"

# 대상을 정적으로 알 수 없는 실행 — 수정 전: 미선택
DYNAMIC = {
    "tests/test_run_glob.py": HEAD + "def test_g():\n    for f in sorted(TOOLS.glob('*.py')):\n"
                                     "        subprocess.run([sys.executable, '-X', 'utf8', str(f)], check=True)\n",
    "tests/test_run_listdir.py": HEAD + "def test_l():\n    for n in os.listdir('tools'):\n"
                                        "        subprocess.Popen([sys.executable, os.path.join('tools', n)]).wait()\n",
    "tests/test_run_env.py": HEAD + "def test_e():\n    name = os.environ.get('WIDGET_NAME')\n"
                                    "    subprocess.check_call(['python', f'tools/foo_{name}.py'])\n",
    "tests/test_run_bash_names.py": HEAD + "BASH = 'bash'\nNAMES = [p.name for p in TOOLS.iterdir()]\n"
                                           "def test_b():\n    for n in NAMES:\n        subprocess.run([BASH, '-n', str(TOOLS / n)])\n",
}
# 실행 대상이 아니거나 대상이 본문에 글자로 있는 것 — 수정 전·후 모두 미선택 (보수 포함이 무관 시험으로 번지지 않는다)
STATIC = {
    "tests/test_git_only.py": HEAD + "def test_s():\n    for f in TOOLS.glob('*.py'):\n        subprocess.run(['git', 'add', str(f)])\n",
    "tests/test_inline_code.py": HEAD + "def test_i():\n    code = os.environ.get('SNIPPET')\n    subprocess.run([sys.executable, '-c', code])\n",
    "tests/test_literal_other.py": HEAD + "def test_o():\n    subprocess.run([sys.executable, str(TOOLS / 'bar_other.py')])\n",
    "tests/test_param_helper.py": HEAD + "def _cli(script, *a):\n    return subprocess.run([sys.executable, str(TOOLS / script), *a])\n"
                                         "def test_p(tmp_path):\n    assert _cli(tmp_path.name)\n",
    "tests/test_plain.py": "def test_x():\n    assert 1\n",
}


def _w(root, rel, txt):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(txt, encoding="utf-8")


def _repo(tmp_path, direct=True):
    r = tmp_path / "m"
    _w(r, "tools/foo_widget.py", "print('w')\n")
    _w(r, "tools/bar_other.py", "print('o')\n")
    if direct:                                      # 글자로 언급하는 시험 — 선택이 비지 않게 (정상 반환 오선택 조건)
        _w(r, "tests/test_direct.py", "import foo_widget\ndef test_d():\n    assert foo_widget\n")
    for rel, txt in {**DYNAMIC, **STATIC}.items():
        _w(r, rel, txt)
    _w(r, "pytest.ini", "[pytest]\ntestpaths = tests\npython_files = test_*.py\n")
    init_repo(r, user=None)
    subprocess.run(["git", "add", "-A"], cwd=r, check=True, capture_output=True)
    return r


@pytest.fixture(autouse=True)
def _clean_iv(monkeypatch):
    monkeypatch.delenv("ORCH_IMPACT_INDEX", raising=False)
    for c in ("_REF_FEATS", "_REF_STATS", "_COLLECT_CACHE"):
        getattr(iv, c, {}).clear()
    yield


# ── ① 선택: 색인·legacy 두 경로 모두 동적 실행 시험을 보수 포함 (수정 전 = 미선택) ─────────────────────────────────────────
@pytest.mark.parametrize("mode", ["1", "0"])
@pytest.mark.parametrize("rel", sorted(DYNAMIC))
def test_dynamic_script_run_is_conservatively_selected(tmp_path, monkeypatch, mode, rel):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["tools/foo_widget.py"])
    assert "tests/test_direct.py" in out["tests"], out                   # 정상 입력 (수정 전에도 통과)
    assert not out.get("full"), out                                       # 전체 회귀가 아니라 «고른 시험만» 도는 상황
    assert rel in out["tests"], sorted(out["tests"])
    assert out["why"][rel] == iv.OPAQUE_IMPORT_WHY


# ── ② 정적 해석 단위: 사유·줄 기록 · 계약 검출기 칸("opaque")과 분리 ────────────────────────────────────────────────────
@pytest.mark.parametrize("rel,origin", [
    ("tests/test_run_glob.py", "glob"), ("tests/test_run_listdir.py", "listdir"),
    ("tests/test_run_env.py", "get"), ("tests/test_run_bash_names.py", "iterdir"),
])
def test_opaque_run_reports_origin_and_keeps_import_contract(rel, origin):
    r = iv.static_import_targets(DYNAMIC[rel])
    assert r is not None
    assert r["opaque"] == []                                              # 동적 import 계약 검출기(test_aaa60d14_…)는 영향 없음
    runs = r.get("opaque_run")
    assert runs and len(runs) == 1, r
    line, _expr, why = runs[0]
    assert origin in why and DYNAMIC[rel].splitlines()[line - 1].lstrip().startswith("subprocess.")


# ── ③ 번지지 않음: 실행이 아니거나 대상이 글자로 있으면 그대로 미선택 (수정 전·후 같은 결과 — 기존 계약) ──────────────────────
@pytest.mark.parametrize("mode", ["1", "0"])
def test_static_or_non_script_runs_are_not_pulled_in(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path), ["tools/foo_widget.py"])
    assert not (set(STATIC) & set(out["tests"])), sorted(out["tests"])
    for rel, txt in STATIC.items():
        r = iv.static_import_targets(txt)
        assert r is not None and not r.get("opaque_run") and r["opaque"] == [], rel


# ── ④ 캐시 정책 판: 결과 모양이 바뀌었으므로 판을 올렸다 (옛 결과 재사용 금지) ─────────────────────────────────────────
def test_policy_version_bumped_with_result_shape():
    assert iv._STATIC_TARGET_POLICY != "static-target-1"
    assert iv._static_strings(DYNAMIC["tests/test_run_glob.py"])[1] is True
    assert iv._static_strings(STATIC["tests/test_git_only.py"])[1] is False


# ── ⑤ 약화 없음: 보수 포함만 남은 선택은 «검증 근거» 가 아니다 → 종전대로 전체 회귀 (수정 전·후 같은 결과) ────────────────────
@pytest.mark.parametrize("mode", ["1", "0"])
def test_only_conservative_picks_still_escalate_to_full(tmp_path, monkeypatch, mode):
    monkeypatch.setenv("ORCH_IMPACT_INDEX", mode)
    out = iv.impact_selection(_repo(tmp_path, direct=False), ["tools/foo_widget.py"])
    assert out.get("full") and "영향 시험을 찾지 못함" in out["full"], out
