"""R375 e6cefb03 (12-27 사용자 결정 «백업만 예외»): NO-SCHTASKS 킬스위치가 있으면 야간 작업(Orca_NightlyOptimize)이
아무것도 안 하고 exit 0 으로 끝나 12-17 이후 백업이 0개였다 → 킬스위치가 있어도 DB 백업 단계만 돈다
(대화 본문 정리·VACUUM·이미지 캐시 정리는 그대로 꺼짐 · 백업 경로·30일 보존·권한·예약 그대로 · 새 예약 없음)."""
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]


def _load(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("nightly_ks", SCRIPTS / "nightly-optimize.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    monkeypatch.setattr(m, "ROOT", tmp_path)
    monkeypatch.setattr(m, "DB", st / "orca.db")
    monkeypatch.setattr(m, "LOG", tmp_path / "n.log")
    return m, st


def test_backup_only_runs_backup_and_nothing_else(tmp_path, monkeypatch):
    m, st = _load(tmp_path, monkeypatch)
    import sqlite3
    with sqlite3.connect(st / "orca.db") as c:
        c.execute("create table t(x)")
        c.execute("insert into t values (1)")
    calls = []
    for fn in ("compress_conversations", "vacuum_db", "cleanup_image_cache"):
        monkeypatch.setattr(m, fn, lambda fn=fn: calls.append(fn))
    rc = m.main(["--backup-only"])
    baks = sorted(p.name for p in st.glob("orca.db.bak.*") if p.name[-8:].isdigit())
    assert (rc, calls, len(baks)) == (0, [], 1)


def test_full_run_unchanged_without_flag(tmp_path, monkeypatch):
    m, st = _load(tmp_path, monkeypatch)
    calls = []
    for fn in ("backup_db", "compress_conversations", "vacuum_db", "cleanup_image_cache"):
        monkeypatch.setattr(m, fn, lambda fn=fn: calls.append(fn))
    assert (m.main([]), calls) == (0, ["backup_db", "compress_conversations", "vacuum_db", "cleanup_image_cache"])


def test_bat_killswitch_runs_backup_only_not_exit():
    """실행기 정적 확인 — 실제 bat 실행은 시험 환경에서 cp65001 재실행 줄이 끝없이 자기를 다시 띄워(12-27 실측 · HEAD 판도 같음)
    프로세스가 불어나므로 하지 않는다. 실제 동작은 예약 작업 1회 실행으로 확인(증거 문서)."""
    raw = (SCRIPTS / "nightly-optimize.bat").read_bytes()
    # 12-27 실측: LF 로만 끝나는 bat 은 cp65001 재실행 줄이 매번 자기를 다시 띄워 예약 작업이 cmd 1,500개로 불어남 → 줄 끝은 CRLF 만
    assert (raw.count(b"\n"), raw.count(b"\r\n")) == (raw.count(b"\r\n"), raw.count(b"\n"))
    lines = raw.decode("utf-8").splitlines()
    ks = [i for i, l in enumerate(lines) if "NO-SCHTASKS" in l and not l.lstrip().upper().startswith("REM")]
    block = " ".join(lines[ks[0]:ks[-1] + 1]) if ks else ""
    call = [l for l in lines if "nightly-optimize.py" in l and "%PY_CMD%" in l and not l.lstrip().lower().startswith("echo")]
    added = [l for l in lines if "e6cefb03" in l or "NIGHTLY_ARGS" in l or "ASCII only" in l]
    assert (bool(ks), "exit /b" in block.lower(), "--backup-only" in block, len(call), "%NIGHTLY_ARGS%" in (call[0] if call else ""),
            all(l.isascii() for l in added)) == (True, False, True, 1, True, True)
