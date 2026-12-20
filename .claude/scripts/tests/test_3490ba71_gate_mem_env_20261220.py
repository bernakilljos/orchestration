"""R375 3490ba71 (2026-12-20): 게이트 메모리·분할 조정값 7개를 orch_names 정본(ORCH_)으로 읽기 — 레거시 이름 이행 호환.
정본 우선 · 정본 없을 때만 레거시 · 시험 자식 환경에서는 두 이름 모두 제거 · 기본값 불변."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import independent_verifier as iv  # noqa: E402
import orch_names as names  # noqa: E402

MIG = ("GATE_PHYS_FREE_GB", "GATE_MEM_FREE_GB", "GATE_MEM_MIN_GB", "GATE_MEM_MARGIN_X", "GATE_MEM_MARGIN_GB",
       "GATE_CHUNKS", "GATE_CHUNK_PHYS_MIN_GB")


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    for s in MIG:
        monkeypatch.delenv(names.env_name(s), raising=False)
        monkeypatch.delenv(names.legacy_env_name(s), raising=False)


def test_migrated_list_moved_out_of_pending():
    assert set(MIG) <= set(names.ENV_MIGRATED) and not set(MIG) & set(names.ENV_PENDING)


def test_defaults_unchanged():
    assert iv._gate_mem_need(None) == (2.0, 3.0)
    assert iv._gate_mem_need([1.2, 3.0]) == (5.0, 3.0)


def test_legacy_name_still_honored(monkeypatch):
    monkeypatch.setenv(names.legacy_env_name("GATE_PHYS_FREE_GB"), "4.5")
    monkeypatch.setenv(names.legacy_env_name("GATE_MEM_FREE_GB"), "2.5")
    assert iv._gate_mem_need(None) == (2.5, 4.5)


def test_canonical_wins_over_legacy(monkeypatch):
    monkeypatch.setenv(names.legacy_env_name("GATE_MEM_MARGIN_X"), "9")
    monkeypatch.setenv(names.env_name("GATE_MEM_MARGIN_X"), "2")
    monkeypatch.setenv(names.env_name("GATE_MEM_MARGIN_GB"), "1")
    assert iv._gate_mem_need([3.0])[0] == 7.0                        # 3.0 × 2 + 1 (레거시 9 무시)


def test_operator_env_strips_both_names():
    for s in MIG:
        assert names.env_name(s) in iv.GATE_OPERATOR_ENV and names.legacy_env_name(s) in iv.GATE_OPERATOR_ENV
    assert len(set(iv.GATE_OPERATOR_ENV)) == len(iv.GATE_OPERATOR_ENV)


def test_loads_by_file_path_without_lib_on_sys_path():
    """gate55 실측 회귀: gate-isolated 는 이 모듈을 경로로 직접 로드 · gate_env_inputs 는 이미 sys.modules 에 있음 · lib 미등록."""
    import subprocess
    lib = Path(__file__).resolve().parents[1] / "lib"
    code = ("import sys,importlib.util\n"
            "sys.path=[p for p in sys.path if not p.rstrip('/\\\\').endswith('lib')]\n"
            f"L={str(lib)!r}\n"
            "s=importlib.util.spec_from_file_location('gate_env_inputs',L+'/gate_env_inputs.py');m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);sys.modules['gate_env_inputs']=m\n"
            "s=importlib.util.spec_from_file_location('_iv',L+'/independent_verifier.py');m=importlib.util.module_from_spec(s);"
            "s.loader.exec_module(m);print(m._names.ENV_PREFIX)\n")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], capture_output=True, text=True, timeout=120,
                       cwd=str(Path(__file__).resolve().parents[3]))
    assert r.returncode == 0 and r.stdout.strip() == "ORCH_", r.stderr[-800:]
