"""12-24 임시 검토자 새 결함 2·5·6 (기준 722fb4d1): 없는 이름(ruff F821)으로 실행 즉시 죽던 코드.
  2  independent_verifier._maven_failures — deadline 이 있으면 time 미정의 NameError (Maven 프로젝트 게이트 전부 사망 · 12-17~)
  5  verify-render-coverage.py — 모듈 첫 줄의 sys 미정의로 실행 즉시 NameError (11-18~ · 렌더 빈칸 검사 5주 정지)
  6  재발 방지 — .claude 아래 F821 0건 유지 (ruff 가 있으면 검사 · 없으면 건너뜀 사유 표기)
판정 결과는 시험마다 하나."""
import importlib.util
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

S = Path(__file__).resolve().parents[1]
ROOT = S.parents[1]


def _iv():
    spec = importlib.util.spec_from_file_location("iv_f821", S / "lib" / "independent_verifier.py")
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(S / "lib"))
    spec.loader.exec_module(m)
    return m


def test_maven_failures_with_deadline_returns_instead_of_name_error(tmp_path, monkeypatch):
    iv = _iv()
    (tmp_path / "m").mkdir()
    monkeypatch.setattr(iv, "_find_mvn", lambda cwd, mod: None)          # mvn 없음 → rc 2 (실행 오류) 로 끝나야 함
    fails, summary, rc = iv._maven_failures(tmp_path, ["m"], 30, deadline=time.monotonic() + 60)
    assert rc == 2 and fails == set(), (summary, rc)


def test_maven_failures_budget_spent_returns_rc3(tmp_path):
    iv = _iv()
    (tmp_path / "m").mkdir()
    fails, summary, rc = iv._maven_failures(tmp_path, ["m"], 30, deadline=time.monotonic() - 1)
    assert rc == 3 and "시간 예산 소진" in summary


def test_render_coverage_script_starts(tmp_path):
    r = subprocess.run([sys.executable, "-X", "utf8", str(S / "verify-render-coverage.py"), str(tmp_path)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    assert "NameError" not in (r.stderr + r.stdout), r.stderr[-400:]


@pytest.mark.skipif(shutil.which("ruff") is None and importlib.util.find_spec("ruff") is None,
                    reason="ruff 미설치 — requirements.txt 의 ruff 를 설치해야 검사 (커밋은 pre-commit-full-check.sh §6 회귀 게이트 기록 요구로 이 시험을 거침 · 훅 안에 ruff 따로 없음)")
def test_no_undefined_names_under_claude():
    r = subprocess.run([sys.executable, "-m", "ruff", "check", "--select", "F821", "--no-cache", "--output-format", "concise",
                        str(ROOT / ".claude")], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 0, r.stdout[-1500:]
