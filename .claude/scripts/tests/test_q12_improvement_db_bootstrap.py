"""Q12: improvement.db 첫 호출 경로 wiring — bootstrap 테스트.

[확인] baseline: improvement_db.py 모듈 완성 · record_measure 호출 → DB 자동 생성 O
[미확인] learning-report.py 에 improvement.db 조회 기능 없음 (G축 미구현)

이 테스트는 improvement.db 첫 사용 경로를 close 함.
"""
import importlib.util
import os
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LIB = ROOT / ".claude" / "scripts" / "lib"


def _m():
    spec = importlib.util.spec_from_file_location("improvement_db_q12", LIB / "improvement_db.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_q12_improvement_db_first_use_bootstrap(tmp_path, monkeypatch):
    """Q12: improvement.db 첫 호출 → 폴더·DB·테이블 자동 생성 확인.

    [확인] record_measure 호출 경로가 improvement.db 를 초기화 ✓
    """
    m = _m()
    db_path = tmp_path / "state" / "improvement" / "improvement.db"
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(db_path))

    # [확인] 초기 상태: 폴더·DB 미생성
    assert not db_path.parent.exists(), f"폴더 미생성 전제 위반: {db_path.parent}"
    assert not db_path.exists(), f"DB 미생성 전제 위반: {db_path}"

    # record_measure 호출 → 자동 생성 경로 테스트
    result = m.record_measure(
        kind="test_bootstrap",
        value=42.0,
        unit="ms",
        task_type="q12_test",
        env="test",
        version_sha="1234567",
        wall_sec=1.5,
        task_sec=0.9,
        path=db_path
    )

    # [확인] 호출 성공
    assert result.startswith("ok") or result == "spooled", f"record_measure 실패: {result}"

    # [확인] DB 파일 생성
    assert db_path.exists(), f"DB 파일 미생성: {db_path}"

    # [확인] 테이블 존재
    conn = sqlite3.connect(str(db_path))
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name").fetchall()
    table_names = [t[0] for t in tables]
    assert "measurements" in table_names, f"measurements 테이블 미생성. 테이블 목록: {table_names}"
    assert "improvements" in table_names, f"improvements 테이블 미생성. 테이블 목록: {table_names}"

    # [확인] measurements 행 저장
    rows = conn.execute("SELECT kind, value, unit, task_type, env, version_sha FROM measurements ORDER BY id").fetchall()
    assert len(rows) >= 1, f"측정 행 미저장. 행 개수: {len(rows)}"

    row = rows[0]
    assert row[0] == "test_bootstrap", f"kind 불일치: {row[0]}"
    assert row[1] == 42.0, f"value 불일치: {row[1]}"

    # [확인] 스키마 버전 일치
    ver_row = conn.execute("SELECT v FROM meta WHERE k='schema_version'").fetchone()
    assert ver_row and int(ver_row[0]) == m.SCHEMA_VERSION, f"스키마 버전 불일치: {ver_row}"

    conn.close()


def test_q12_learning_report_improvement_db_integration(tmp_path, monkeypatch):
    """Q12: learning-report.py 가 improvement.db 조회하여 G_improvement_db 축 반환.

    [gap] learning-report.py._collect() 에 improvement.db 조회 로직 없음 (G축 미구현)
    [fix] learning-report.py._collect() 에서 improvement.db 를 열어 metrics 수집
    """
    # 1. 환경 설정
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))

    # 2. improvement.db 준비
    m = _m()
    db_path = tmp_path / ".claude" / "state" / "improvement" / "improvement.db"
    monkeypatch.setenv("ORCH_IMPROVEMENT_DB", str(db_path))

    c = m.connect(db_path)
    # 측정 2건 저장
    m.record_measure("test", 10.0, path=db_path, budget=2.0)
    m.record_measure("test", 20.0, path=db_path, budget=2.0)
    # 개선 2건 등록: 1개 verified, 1개 proposed
    iid_v, _ = m.add_improvement(c, "테스트 개선 1", "가설", "방법", "조건")
    m.set_result(c, iid_v, "verified", after_ref="test_ref", evidence_sha="abcdef1")
    iid_p, _ = m.add_improvement(c, "테스트 개선 2", "", "", "")
    c.close()

    # 3. learning-report.py._collect() 호출
    spec = importlib.util.spec_from_file_location(
        "learning_report_q12",
        Path(__file__).parents[3] / ".claude" / "scripts" / "learning-report.py"
    )
    lr_m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lr_m)

    data = lr_m._collect()

    # [확인] G_improvement_db 축이 있는지 (신설 축)
    # [gap] 현재는 없으므로 이 assertion 은 FAIL (fix 대상)
    assert "G_improvement_db" in data, "gap: G_improvement_db 축 미구현 (learning-report.py 개선 필요)"

    # [확인] 메트릭 값 (fix 후 활성화)
    if "G_improvement_db" in data:
        g_data = data["G_improvement_db"]
        assert g_data.get("measurements_count") == 2, f"측정 행 개수 불일치"
        assert g_data.get("improvements_count") == 2, f"개선 개수 불일치"
        assert g_data.get("verified_count") == 1, f"검증 개선 개수 불일치"
