"""12-25 사용자 «전파는 모든 솔루션에 동적으로» 4 — 이름이 다른 가짜 솔루션 3개(Python / Java / 시험 없음)를 등록하고
실제 전파(merge-to-target --all · 미리보기)와 점검(integrated-audit r8 · 대상마다 실제 미리보기)이 모두 3개를 세는지,
새로 등록한 4번째도 코드 수정 없이 자동 포함되는지. 운영 등록 목록은 건드리지 않는다 (ORCH_MERGE_TARGETS_FILE 로 임시 목록).
(종전 시험은 요약 함수에 가짜 결과를 넣거나 점검의 _run 을 바꿔 끼워, 실제 전파·점검 경로를 돌리지 않았다 — 설계 검증 B4)."""
import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MTT = ROOT / ".claude" / "scripts" / "merge-to-target.py"


def _w(p: Path, text: str = "x\n") -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def _solutions(base: Path) -> list:
    py = base / "alpha_py"
    _w(py / "backend" / "lotto.py", "def pick(n):\n    return n\n")
    _w(py / "backend" / "tests" / "test_lotto.py", "def test_x():\n    assert True\n")
    jv = base / "beta_java"
    _w(jv / "pom.xml", "<project/>\n")
    _w(jv / "src" / "main" / "java" / "a" / "Saju.java", "class Saju {}\n")
    _w(jv / "src" / "test" / "java" / "a" / "SajuTest.java", "class SajuTest { Saju s; }\n")
    nt = base / "gamma_notest"
    _w(nt / "README.txt", "no tests\n")
    return [py, jv, nt]


def _registry(path: Path, targets: list) -> None:
    lines = ["# 시험용 등록 목록 (주석은 세지 않음)", ""] + [str(t) for t in targets]
    lines.append(str(targets[0]).replace("\\", "/") + "/")          # 같은 대상을 다른 표기로 — 하나로 센다
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _env(reg: Path) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_SESSION_ID",)}
    env["ORCH_MERGE_TARGETS_FILE"] = str(reg)
    env["PYTHONUTF8"] = "1"
    return env


def _merge_all(reg: Path) -> str:
    r = subprocess.run([sys.executable, "-X", "utf8", str(MTT), "--all"], cwd=str(ROOT), env=_env(reg),
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    line = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.startswith("=== 등록")]
    assert line, (r.returncode, (r.stdout + r.stderr)[-3000:])
    return line[-1]


def _audit_r8(reg: Path, monkeypatch) -> dict:
    monkeypatch.setenv("ORCH_MERGE_TARGETS_FILE", str(reg))
    lib = str(ROOT / ".claude" / "scripts" / "lib")
    if lib not in sys.path:
        sys.path.insert(0, lib)
    spec = importlib.util.spec_from_file_location("_ia_b4", ROOT / ".claude" / "scripts" / "integrated-audit.py")
    ia = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ia)
    r8 = ia.r8_propagation()
    return {"counts": r8["target_counts"], "summary": ia.propagation_summary(r8)}


# 실제 전파를 여러 번 돌림 — 병렬 단계에서 PC 의 가상 메모리가 85% 를 넘으면 전파가 규칙대로 «자원 부족» 으로 건너뛴다(12-28 게이트 1171a2f7 · 88.2%)
#   → 단독 직렬 단계에서 (test_install_continuity_e2e 와 같은 이유 · 검사 내용은 그대로)
@pytest.mark.timing
def test_three_then_four_registered_counted_by_propagation_and_audit(tmp_path, monkeypatch):
    sols = _solutions(tmp_path)
    reg = tmp_path / "merge-targets.txt"
    _registry(reg, sols)
    head = _merge_all(reg)
    assert re.search(r"등록 3개 중 성공 3 · 건너뜀 0 · 실패 0", head), head
    au = _audit_r8(reg, monkeypatch)
    assert au["counts"] == {"registered": 3, "ok": 3, "skipped": 0, "failed": 0}, au
    assert au["summary"].startswith("등록 3개 중 성공 3"), au
    # 4번째 — 코드 수정 없이 목록에 한 줄 추가만
    d = tmp_path / "delta_new"
    _w(d / "app" / "x_test.py", "def test_y():\n    pass\n")
    _registry(reg, sols + [d])
    head4 = _merge_all(reg)
    assert re.search(r"등록 4개 중 성공 4", head4), head4
    assert "delta_new=성공" in head4, head4
    au4 = _audit_r8(reg, monkeypatch)
    assert au4["counts"]["registered"] == 4 and au4["counts"]["ok"] == 4, au4
