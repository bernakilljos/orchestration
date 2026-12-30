"""손으로 실행하는 점검 스크립트(test-*.py)를 운영 상태와 떼어 놓는다.

12-30 결함 50건 50번 조사: test-state-db.py 는 운영 상태 DB 를 지우고 test-metrics.py 는 운영 비용 기록을 모두 지웠다
(둘 다 get_db_path() 가 운영 폴더를 가리킴 · 자동 시험 밖이라 아무도 몰랐다).
쓰는 법: state_db 를 import 하기 **전에** isolate() — 이미 ORCHESTRATION_ROOT 가 있어도 새 임시 폴더로 바꾼다.

| 만드는 시점 | 정상 종료 | 예외 | 강제 종료·정전 | 다음 실행이 보는 것 |
| isolate() 가 임시 폴더 생성 | atexit 가 삭제 | atexit 가 삭제 | TEMP 에 남음 (시스템 임시 폴더 정리 몫) | 새 폴더 — 옛것을 읽지 않음 |
"""
from __future__ import annotations

import atexit
import gc
import os
import shutil
import sys
import tempfile
from pathlib import Path


def isolate() -> Path:
    """임시 루트로 바꾸고 그 경로를 돌려준다. state_db 가 먼저 불렸으면 멈춘다 (운영 경로를 이미 잡았을 수 있음)."""
    if "state_db" in sys.modules:
        raise RuntimeError("smoke_env.isolate() 는 state_db 를 import 하기 전에 불러야 한다")
    root = Path(tempfile.mkdtemp(prefix="orch-smoke-"))
    (root / ".claude" / "state").mkdir(parents=True)
    os.environ["ORCHESTRATION_ROOT"] = str(root)

    def _clean() -> None:
        gc.collect()                                   # 닫지 않은 sqlite 연결이 Windows 에서 삭제를 막는다
        shutil.rmtree(root, ignore_errors=True)
    atexit.register(_clean)
    return root
