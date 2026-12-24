"""R375 0489578f 잔여 «force_full 독립 반례» (12-23).

사용자 명시 전체 회귀(--full · REGRESSION_GATE_FULL=1 · force_full=True)는 R336 주석대로 «예외 없이 전체» 여야 한다.
반례: 스테이징에 게이트 입력(코드·설정)이 하나도 없고 문서만 있으면 `elif not gate_in: skip` 이 force_full 보다 먼저 판정돼
시험 0개로 skip 됐다 (12-23 23:25 재현: status=skip · full=None · tests=[]).
기존 계약(force_full 없는 문서만 스테이징 = skip)은 그대로 유지한다.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_phase20_v10_safety import _git, _regress_repo  # noqa: E402  기존 도우미 재사용


def _docs_only(tmp_path):
    r = _regress_repo(tmp_path)
    (r / "README.md").write_text("doc\n", encoding="utf-8")
    _git(r, "add", "README.md")
    return r


def test_force_full_runs_full_even_with_docs_only_staging(tmp_path):
    import independent_verifier as iv
    res = iv.regression_gate(_docs_only(tmp_path), force_full=True)
    assert res["status"] == "pass", res
    assert res["full"] and "사용자 명시" in res["full"], res
    assert res["tests"] == ["tests"], res


def test_docs_only_without_force_full_still_skips(tmp_path):
    import independent_verifier as iv
    res = iv.regression_gate(_docs_only(tmp_path))
    assert res["status"] == "skip", res
