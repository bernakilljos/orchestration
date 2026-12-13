"""R375 cfe06603 잔여 (54dc28f8 판정 «종료·취소·재시작 기존 시험 대조»): capture() 의 종료 경로 — 실제 브라우저 없이 가짜 Playwright 로.
대조 결과: 기존 시험(test_cfe06603_browser_cleanup_20261214)은 요청 실패 파싱만 봄 · 종료 경로 시험은 없었다 → 이 파일.
경로: 정상 · 이동 timeout(예외 수집 후 계속) · 컨텍스트 생성 예외 · 작업 취소(CancelledError) · 재시작(같은 객체 2회)
→ 모든 경로에서 자기가 띄운 browser.close() 정확히 1회 · 남의 프로세스 종료 없음(가짜 객체만)."""
import asyncio
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "capture-browser-errors.py"


def _mod():
    spec = importlib.util.spec_from_file_location("cbe_term", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(m)
    except ImportError as e:
        pytest.skip(f"capture-browser-errors 로드 불가: {e}")
    return m


class _Page:
    def __init__(self, mode):
        self.mode = mode

    def on(self, *_a):
        pass

    async def goto(self, *_a, **_k):
        if self.mode == "timeout":
            raise TimeoutError("Timeout 1000ms exceeded")
        if self.mode == "cancel":
            raise asyncio.CancelledError()


class _Ctx:
    def __init__(self, mode, log):
        self.mode, self.log = mode, log

    async def new_page(self):
        return _Page(self.mode)

    async def close(self):
        self.log.append("ctx.close")


class _Browser:
    def __init__(self, mode, log):
        self.mode, self.log = mode, log

    async def new_context(self):
        if self.mode == "ctx_error":
            raise RuntimeError("context 생성 실패")
        return _Ctx(self.mode, self.log)

    async def close(self):
        self.log.append("browser.close")


class _PW:
    def __init__(self, mode, log):
        self.chromium = self
        self.mode, self.log = mode, log

    async def launch(self, **_k):
        self.log.append("launch")
        return _Browser(self.mode, self.log)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        self.log.append("pw.exit")
        return False


def _run(mode, monkeypatch, times=1):
    m = _mod()
    log = []
    monkeypatch.setattr(m, "async_playwright", lambda: _PW(mode, log))

    async def _nosleep(_s):
        return None
    monkeypatch.setattr(m.asyncio, "sleep", _nosleep)
    c = m.BrowserErrorCapture("file:///x", timeout_sec=1)
    outs = []
    for _ in range(times):
        try:
            outs.append(asyncio.run(c.capture()))
        except (RuntimeError, asyncio.CancelledError) as e:
            outs.append(type(e).__name__)
    return log, outs, c


def test_normal_closes_once(monkeypatch):
    log, outs, _ = _run("ok", monkeypatch)
    assert log.count("launch") == 1 and log.count("browser.close") == 1 and log[-1] == "pw.exit"


def test_navigation_timeout_recorded_and_closed(monkeypatch):
    log, outs, c = _run("timeout", monkeypatch)
    assert log.count("browser.close") == 1
    assert any(e["type"] == "navigation_error" and "Timeout" in e["message"] for e in c.errors)


def test_context_error_still_closes_browser(monkeypatch):
    log, outs, _ = _run("ctx_error", monkeypatch)
    assert outs == ["RuntimeError"] and log.count("browser.close") == 1


def test_cancel_still_closes_browser(monkeypatch):
    log, outs, _ = _run("cancel", monkeypatch)
    assert outs == ["CancelledError"] and log.count("browser.close") == 1


def test_restart_same_object_launches_and_closes_each_time(monkeypatch):
    log, outs, _ = _run("ok", monkeypatch, times=2)
    assert log.count("launch") == 2 and log.count("browser.close") == 2
