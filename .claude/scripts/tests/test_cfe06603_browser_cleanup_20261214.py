"""R375 cfe06603 (12-14): capture-browser-errors 의 요청 실패 처리 — 브라우저 없이 실행.
Playwright Python `Request.failure` 는 Optional[str] (dict 아님) → 종전 `.get("errorText")` 는 실패 요청이 하나만 있어도
AttributeError 로 수집이 중단됐다 (실측 재현: file:// 페이지 --timeout 2 · 증거 cfe06603_browser_termination_measure_20261214.md)."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "capture-browser-errors.py"


def _cap():
    spec = importlib.util.spec_from_file_location("cbe_cfe0", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(m)
    except ImportError as e:  # 모듈 수준 의존성이 없는 환경
        pytest.skip(f"capture-browser-errors 로드 불가: {e}")
    return m.BrowserErrorCapture("file:///x", timeout_sec=1)


@pytest.mark.parametrize("failure,expect", [("net::ERR_FILE_NOT_FOUND", "net::ERR_FILE_NOT_FOUND"),
                                            (None, "unknown"),
                                            ({"errorText": "net::ERR_ABORTED"}, "net::ERR_ABORTED")])
def test_request_failed_handles_str_none_dict(failure, expect):
    c = _cap()
    c._on_request_failed(SimpleNamespace(url="file:///a.js", method="GET", failure=failure))
    assert c.network_fails[-1]["reason"] == expect and c.network_fails[-1]["url"] == "file:///a.js"
