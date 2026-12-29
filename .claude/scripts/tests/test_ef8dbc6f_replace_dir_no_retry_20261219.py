"""R375 ef8dbc6f: 원자 교체(os.replace) 재시도가 «확정 실패»(대상 자리에 폴더)와 «일시 잠금»(공유 위반)을 구분한다.
Windows 는 대상이 폴더여도 PermissionError(WinError 5) → 종전엔 풀릴 수 없는데 상한까지 재시도(원장 10초 · 회로 1초 · 기준선 약 2초).
5e20506c(next-actions 읽기 10.4→0.3초)와 같은 종류 — 적용 범위를 같은 교체 루프 3곳으로 넓힘. 일시 잠금 재시도·실패 결과는 그대로."""
import importlib.util
import os
import sys
import time
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS / "lib"))


def _load(name, rel):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture(scope="module")
def rl():
    return _load("_rl_ef8", "request-ledger.py")


@pytest.fixture(scope="module")
def qb():
    return _load("_qb_ef8", "quality-baseline.py")


def _dir_target(tmp_path):
    d = tmp_path / "target.json"
    d.mkdir()
    return d


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_ledger_write_dir_target_fails_fast(rl, tmp_path):
    d = _dir_target(tmp_path)
    t0 = time.monotonic()
    with pytest.raises(Exception):
        rl._atomic_write(d, b"{}")
    assert time.monotonic() - t0 < 1.0
    assert d.is_dir() and not list(tmp_path.glob("*.tmp"))       # 폴더 그대로 · 임시 파일 정리


@pytest.mark.parametrize("err", [IsADirectoryError(21, "Is a directory"), OSError(28, "No space left on device")])
@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_ledger_write_non_permission_error_cleans_tmp(rl, tmp_path, monkeypatch, err):
    """CI Linux 참고 단계 실측(7dc46a1d): 폴더 대상 교체가 PermissionError 가 아니라 IsADirectoryError →
    재시도 루프 밖으로 바로 나가 임시 파일이 남던 것. Windows 에서도 같은 분기를 오류 주입으로 재현."""
    target = tmp_path / "ledger.json"
    def _boom(src, dst):
        raise err
    monkeypatch.setattr(rl.os, "replace", _boom)
    t0 = time.monotonic()
    with pytest.raises(OSError):
        rl._atomic_write(target, b"{}")
    assert time.monotonic() - t0 < 1.0
    assert not list(tmp_path.glob("*.tmp"))                         # 임시 파일 정리
    assert not target.exists()                                       # 저장하지 않음


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_baseline_write_dir_target_fails_fast(qb, tmp_path):
    d = _dir_target(tmp_path)
    t0 = time.monotonic()
    with pytest.raises(Exception):
        qb._atomic_write(d, b"{}")
    assert time.monotonic() - t0 < 0.5
    assert d.is_dir() and not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_circuit_save_dir_target_fails_fast(tmp_path):
    import failure_circuit as fc
    d = _dir_target(tmp_path)
    c = fc.FailureCircuit.__new__(fc.FailureCircuit)
    c.state_path, c.state, c._save_failed = d, {"x": 1}, False
    t0 = time.monotonic()
    c._save()
    assert time.monotonic() - t0 < 0.3
    assert c._save_failed is True and d.is_dir()


@pytest.mark.parametrize("which", ["rl", "qb"])
def test_transient_lock_still_retried(which, rl, qb, tmp_path, monkeypatch):
    """공유 위반(대상은 파일) = 일시 잠금 → 종전처럼 재시도해서 성공."""
    mod = rl if which == "rl" else qb
    dst = tmp_path / "f.json"
    dst.write_bytes(b"old")
    real = os.replace
    n = {"v": 0}

    def flaky(a, b):
        if n["v"] < 2:
            n["v"] += 1
            raise PermissionError(32, "sharing violation")
        return real(a, b)
    monkeypatch.setattr(mod.os, "replace", flaky)
    mod._atomic_write(dst, b"new")
    assert dst.read_bytes() == b"new" and n["v"] == 2
