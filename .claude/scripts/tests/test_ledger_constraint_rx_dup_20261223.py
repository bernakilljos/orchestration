"""12-23 결함 검토 2회차 G4: _OTHER_CONSTRAINT_RX 가 2023행(판정 대기 + 다른 제약 판별 · 선행·의존·파일 충돌·실측 포함)과
2397행(게이트 파일 충돌 판별 전용)에 같은 이름으로 두 번 정의 → 뒤 정의가 앞을 덮어 «판정 대기 · 선행 의존: R354@… 결과 필요» 를
판정 대기만으로 봄 (보류 --blocked rc 4 거부 · 같은 보류도 다시 배정). 게이트 전용 정규식 이름 분리로 각자 의도대로."""
import importlib.util
import os
from pathlib import Path

SRC = Path(os.environ.get("ORCH_TEST_RL_SRC") or Path(__file__).resolve().parents[1] / "request-ledger.py").resolve()


def _mod(tmp_path, monkeypatch):
    (tmp_path / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    monkeypatch.setenv("ORCH_TEST_MODE", "1")
    sp = importlib.util.spec_from_file_location("rl_g4", SRC)
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def test_judge_wait_with_prerequisite_is_other_constraint(tmp_path, monkeypatch):
    m = _mod(tmp_path, monkeypatch)
    r = "판정 대기 · 선행 의존: R354@1234abcd 결과 필요"
    assert m._OTHER_CONSTRAINT_RX.search(r), "선행 의존은 판정 대기와 별개의 실제 제약"


def test_gate_file_conflict_only_unchanged(tmp_path, monkeypatch):
    m = _mod(tmp_path, monkeypatch)
    assert m._gate_file_conflict_only("gate122 시험 중 · 같은 파일 스테이징 충돌")
    assert not m._gate_file_conflict_only("gate122 시험 중 · 같은 파일 · 메모리 부하 실측 필요")
