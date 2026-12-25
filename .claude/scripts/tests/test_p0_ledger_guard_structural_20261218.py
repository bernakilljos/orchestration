# -*- coding: utf-8 -*-
"""P0 후속 (18b6beed 지적): 운영 원장 보호가 시험 표시 변수(PYTEST_CURRENT_TEST·ORCH_TEST_MODE)에만 의존하지 않는다.

반례 4종을 실제 경로로 확인한다 (운영 파일은 건드리지 않음 · 가짜 TEMP 를 써서 «TEMP 밖» 도 임시 폴더 안에서 재현):
  ① 환경 누락: 시험 변수를 지운 별도 프로세스가 TEMP 사본 스크립트로 TEMP 밖 원장에 쓰기 → 거부·파일 미생성
  ② LEDGER_ALLOW_OPERATIONAL_WRITE=1 해제 변수: TEMP 사본 스크립트에는 효과 없음
  ③ TEMP 아래 실제 운영 설치(스크립트·원장 모두 TEMP 아래) → 정상 기록 (오탐 없음)
  ④ 운영 설치(스크립트가 TEMP 밖) + 시험 변수 없음 → 막지 않음 (운영 흐름 유지)
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / ".claude/scripts/request-ledger.py"


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


@pytest.fixture
def fake_temp(tmp_path, monkeypatch):
    ft = tmp_path / "faketemp"
    ft.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(ft))
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("ORCH_TEST_MODE", raising=False)
    monkeypatch.delenv("LEDGER_ALLOW_OPERATIONAL_WRITE", raising=False)
    monkeypatch.delenv("ORCH_RUN_CONTEXT", raising=False)   # 12-26 9243a099: 명시 실행 컨텍스트도 시험 신호 → «시험 변수 없는 운영» 모사에서 함께 뺀다 (fixture 끝에 복원)
    return ft


def _no_test_env():
    """pytest 는 본문 실행 단계에서 PYTEST_CURRENT_TEST 를 다시 넣는다 → 본문 안에서 지운다 (fixture 정리만으로는 남음)."""
    for k in ("PYTEST_CURRENT_TEST", "ORCH_TEST_MODE", "LEDGER_ALLOW_OPERATIONAL_WRITE"):
        os.environ.pop(k, None)


def _copy_into(dst_dir: Path) -> Path:
    d = dst_dir / ".claude/scripts"
    d.mkdir(parents=True)
    return Path(shutil.copy2(SRC, d / "request-ledger.py"))


def test_temp_copy_without_env_cannot_write_outside_temp(fake_temp, tmp_path):
    m = _load(_copy_into(fake_temp / "gatecopy"), "rl_g1")
    _no_test_env()
    real = tmp_path / "realproj/.claude/state/request-ledger.json"
    with pytest.raises(m.LedgerError):
        m._guard_operational(real)
    with pytest.raises(m.LedgerError):
        m._guard_operational(real.with_name("dispatch-log.jsonl"))


def test_override_flag_does_not_unlock_temp_copy(fake_temp, tmp_path, monkeypatch):
    m = _load(_copy_into(fake_temp / "gatecopy"), "rl_g2")
    _no_test_env()
    monkeypatch.setenv("LEDGER_ALLOW_OPERATIONAL_WRITE", "1")
    with pytest.raises(m.LedgerError):
        m._guard_operational(tmp_path / "realproj/.claude/state/request-ledger.json")


def test_operational_install_under_temp_is_not_blocked(fake_temp):
    m = _load(_copy_into(fake_temp / "proj"), "rl_g3")
    _no_test_env()
    m._guard_operational(fake_temp / "proj/.claude/state/request-ledger.json")   # 예외 없음


def test_operational_install_outside_temp_without_test_env_is_not_blocked(fake_temp, tmp_path):
    m = _load(_copy_into(tmp_path / "opsproj"), "rl_g4")                         # 스크립트가 가짜 TEMP 밖
    _no_test_env()
    m._guard_operational(tmp_path / "opsproj/.claude/state/request-ledger.json")  # 예외 없음


def test_env_flag_override_still_works_for_non_copy(fake_temp, tmp_path, monkeypatch):
    m = _load(_copy_into(tmp_path / "opsproj"), "rl_g5")
    _no_test_env()
    monkeypatch.setenv("ORCH_TEST_MODE", "1")
    target = tmp_path / "opsproj/.claude/state/request-ledger.json"
    with pytest.raises(m.LedgerError):
        m._guard_operational(target)
    monkeypatch.setenv("LEDGER_ALLOW_OPERATIONAL_WRITE", "1")
    m._guard_operational(target)                                                 # 종전 계약 유지


def test_separate_process_env_stripped_refuses_and_writes_nothing(tmp_path):
    """별도 프로세스: 자식 TEMP 를 가짜 폴더로 · 시험 변수 전부 제거 · CLAUDE_PROJECT_DIR = 가짜 TEMP 밖 → add 거부, 원장 미생성."""
    ft = tmp_path / "faketemp"
    script = _copy_into(ft / "gatecopy")
    shutil.copytree(ROOT / ".claude/scripts/lib", script.parent / "lib")
    real = tmp_path / "realproj"
    (real / ".claude/state").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTEST_CURRENT_TEST", "ORCH_TEST_MODE", "LEDGER_ALLOW_OPERATIONAL_WRITE")}
    env.update(TEMP=str(ft), TMP=str(ft), TMPDIR=str(ft), CLAUDE_PROJECT_DIR=str(real), PYTHONUTF8="1",
               CLAUDE_CODE_SESSION_ID="s-p0-guard")
    r = subprocess.run([sys.executable, "-X", "utf8", str(script), "add", "P0 구조 판정 반례"],
                       env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert r.returncode != 0, r.stdout + r.stderr
    assert "운영 원장 쓰기 차단" in (r.stdout + r.stderr)
    assert not (real / ".claude/state/request-ledger.json").exists()
