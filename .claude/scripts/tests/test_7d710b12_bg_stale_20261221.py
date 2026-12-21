"""R375 7d710b12 보완 (12-21 리뷰 62edd73a): 강제 종료된 일반 백그라운드 시험 = 출력만 남아도 실행 중 아님.
반례: 요약·종료 표시 없는 출력 파일이 3시간 동안 _in_flight=True (Stop 이 «실행 중» 으로 통과시킴)."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import contract_tests as ct  # noqa: E402


def _run(tmp_path, body="....\n", idle=1200):
    f = tmp_path / "x.output"
    f.write_text(body, encoding="utf-8")
    old = time.time() - idle
    os.utime(f, (old, old))
    return {"at": time.time(), "targets": [".claude/scripts/tests/test_foo_bar.py"], "ok": None, "bg_out": str(f)}


def test_killed_background_not_in_flight(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_proc_cmdlines", lambda: ["python -m pytest other/test_zzz.py", "node claude"])
    assert ct._in_flight(_run(tmp_path), time.time()) is False


def test_live_process_with_target_in_flight(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_proc_cmdlines",
                        lambda: ["C:/py/python.exe -m pytest -q .claude/scripts/tests/test_foo_bar.py"])
    assert ct._in_flight(_run(tmp_path), time.time()) is True


def test_relative_cd_command_matches_by_name(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_proc_cmdlines", lambda: ["python -m pytest tests/test_foo_bar.py"])
    assert ct._in_flight(_run(tmp_path), time.time()) is True


def test_process_list_unknown_keeps_old_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_proc_cmdlines", lambda: None)
    assert ct._in_flight(_run(tmp_path), time.time()) is True


def test_finished_output_never_in_flight_even_if_process(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_proc_cmdlines", lambda: ["pytest test_foo_bar.py"])
    assert ct._in_flight(_run(tmp_path, "============ 3 passed in 1.00s ============\n"), time.time()) is False


def test_real_process_list_readable():
    cls = ct._proc_cmdlines()
    assert cls is None or any("pytest" in c for c in cls)      # 실측: 이 시험을 돌리는 pytest 자신


def test_recent_output_without_process_still_in_flight(tmp_path, monkeypatch):
    """막 시작했거나 프로세스 목록이 순간 누락돼도 출력이 최근이면 종전대로 실행 중 (기존 계약 보존)."""
    monkeypatch.setattr(ct, "_proc_cmdlines", lambda: [])
    assert ct._in_flight(_run(tmp_path, idle=5), time.time()) is True
