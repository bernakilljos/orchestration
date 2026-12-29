"""trace.py hook-failure: 비밀값은 자르기 전에 가린다 (12-26 R375 B14 · 설계 검증 범위 밖 후보).

예전 판은 오류를 1000자·입력을 300자로 먼저 자른 뒤 emit 이 가렸다 → 경계에 걸친 토큰은 20자 미만 조각만 남아
가림 패턴(ghp_ + 20자 이상)에 안 걸리고 원문 앞부분이 기록됐다. 임시 프로젝트 폴더에만 쓴다.
"""
import pytest
import json
import os
import subprocess
import sys
from pathlib import Path

TRACE = Path(__file__).resolve().parents[1] / "lib" / "trace.py"
FAKE = "ghp_" + "Q1w2E3r4T5y6U7i8O9p0A1s2"  # 합성 값 (실제 토큰 아님)


def _run(tmp_path, payload):
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "current-trace.json").write_text(json.dumps({"trace_id": "t-test"}), encoding="utf-8")
    (tmp_path / ".claude" / "logs").mkdir(parents=True)
    env = {k: v for k, v in os.environ.items() if k not in ("ORCH_RUN_CONTEXT", "ORCH_PROTECTED_STATE_DB")}
    env["CLAUDE_PROJECT_DIR"] = str(tmp_path)
    r = subprocess.run([sys.executable, "-X", "utf8", str(TRACE), "hook-failure"], input=json.dumps(payload).encode("utf-8"),
                       capture_output=True, env=env, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    texts = [p.read_bytes().decode("utf-8", "replace") for p in tmp_path.rglob("*") if p.is_file() and p.suffix in (".jsonl", ".json")]
    body = "\n".join(t for t in texts if '"status": "fail"' in t)
    assert body, "실패 이벤트 기록 없음"
    return body


def test_error_token_on_1000_boundary_not_partially_left(tmp_path):
    body = _run(tmp_path, {"tool_name": "Bash", "tool_input": {"command": "x"},
                           "error": "e" * 990 + " " + FAKE, "tool_use_id": "u1"})
    assert "ghp_" not in body


def test_input_token_on_300_boundary_not_partially_left(tmp_path):
    body = _run(tmp_path, {"tool_name": "Bash", "tool_input": {"command": "c" * 290 + " " + FAKE},
                           "error": "boom", "tool_use_id": "u2"})
    assert "ghp_" not in body


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_huge_error_masked_within_hook_budget(tmp_path):
    """12-26 설계 검증 4차 D6: 가림을 본문 전체에 돌리면 20MB 오류에 20초 안팎(실측 5MB 4.9초) → 64KB 까지만 가린다."""
    import time
    t0 = time.time()
    body = _run(tmp_path, {"tool_name": "Bash", "tool_input": {"command": "x"},
                           "error": FAKE + " " + "e" * 20_000_000, "tool_use_id": "u3"})
    assert time.time() - t0 < 10, "큰 오류 본문 가림이 훅 시간 안에 끝나지 않음"
    assert "ghp_" not in body


@pytest.mark.timing   # 벽시계 상한 시험 — 게이트의 병렬 부하 뒤 단독 단계에서 실행 (상한은 그대로)
def test_slow_mask_pattern_within_hook_budget(tmp_path):
    """12-26 설계 검증 5차 D7: 64KB 상한으로도 가림 정규식 최악 꼴(scheme://user:pass@ 반복)이 15초+ → 자를 길이 + 여유만 가린다."""
    import time
    t0 = time.time()
    _run(tmp_path, {"tool_name": "Bash", "tool_input": {"command": ("a" * 30 + "://c:d") * 3000},
                    "error": ("a" * 30 + "://c:d") * 30000, "tool_use_id": "u4"})
    assert time.time() - t0 < 10, "느린 가림 본문이 훅 시간 안에 끝나지 않음"
