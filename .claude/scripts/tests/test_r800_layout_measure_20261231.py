"""12-31 R800 결함 주입 — 화면에 넣은 결함을 capture-browser-errors.py --layout 이 숫자로 찾는지.

같은 화면을 uiux 역할이 이미지로만 평가했을 때는 6개 중 3개(버튼 겹침·카드 어긋남·숫자 정렬)를 놓쳤다.
정상 화면에서 0건이어야 하고, 결함마다 그 종류 하나만 나와야 한다.
"""
import asyncio
import importlib.util
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

pytest.importorskip("playwright")
S = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cbe1231", S / "capture-browser-errors.py")
cbe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cbe)

ROWS = "".join(f"<tr><td>PO-{i}</td><td class=nm>시험 품목 이름이 조금 긴 경우 {i}</td><td class=num>{q}</td></tr>" for i, q in enumerate(("1,200", "35", "18,400", "7")))
PAGE = """<!doctype html><meta charset=utf-8><style>
*{box-sizing:border-box}body{margin:0;font:15px/1.5 sans-serif;background:#f4f6f9;color:#1f2933}.bar{display:flex;gap:12px;padding:12px}
.bar input{flex:1;min-width:0}button{padding:9px 18px;border:0;background:#1f5fbf;color:#fff}.cards{display:grid;grid-template-columns:repeat(3,1fr);gap:8px;padding:12px}
.card{background:#fff;padding:12px}.lbl{color:#52606d}table{width:100%;table-layout:fixed;border-collapse:collapse;background:#fff}.num{text-align:right}</style>
<div class=bar><input value=찾기><button id=find>조회</button><button id=add>등록</button></div>
<div class=cards><div class=card><span class=lbl>전체</span></div><div class=card><span class=lbl>완료</span></div><div class=card><span class=lbl>반려</span></div></div>
<table>""" + ROWS + "</table>"
DEFECTS = {
    "overlap": "#add{margin-left:-58px}",
    "text_clipped": ".nm{white-space:nowrap;overflow:hidden;width:90px}",
    "text_ellipsis": ".nm{white-space:nowrap;overflow:hidden;width:90px;text-overflow:ellipsis}",
    "low_contrast": ".lbl{color:#e3e7ec}",
    "misaligned": ".card:nth-child(2){margin-top:26px;margin-bottom:-26px}",
    "mixed_number_align": "tr:nth-child(odd) .num{text-align:left}",
    "page_overflow": "table{width:900px}",
}


def _measure(tmp_path, html, size="420x900", url=None):
    f = tmp_path / "p.html"
    f.write_text(html, encoding="utf-8")
    try:
        # 다른 스레드에서 — probe 의 동기 playwright 가 이 스레드의 이벤트 루프를 쓰고 있다
        with ThreadPoolExecutor(1) as ex:
            return ex.submit(lambda: asyncio.run(cbe.BrowserErrorCapture(url or f.as_uri(), layout=cbe._viewports(size)).capture())).result()
    except Exception as e:  # noqa: BLE001
        if "Executable doesn't exist" in str(e) or "playwright install" in str(e):
            pytest.skip("브라우저 없음")
        raise


@pytest.fixture(scope="module")
def probe():
    """브라우저 하나로 여러 화면을 잰다 (화면마다 새로 띄우면 시험이 50초 걸렸다)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        try:
            b = pw.chromium.launch(headless=True)
        except Exception as e:  # noqa: BLE001
            pytest.skip(f"브라우저 없음: {type(e).__name__}")
        page = b.new_page(viewport={"width": 420, "height": 900})

        def run(css):
            page.set_content(PAGE.replace("</style>", css + "</style>"))
            return page.evaluate(cbe.LAYOUT_JS)
        yield run
        b.close()


def test_clean_page_has_no_findings(tmp_path):
    r = _measure(tmp_path, PAGE, "1280x720,420x900")["layout"]
    assert [(x["viewport"], x["status"], x["findings"]) for x in r] == [("1280x720", "MEASURED", []), ("420x900", "MEASURED", [])]
    assert r[0]["elements"] > 20


@pytest.mark.parametrize("kind", DEFECTS)
def test_each_injected_defect_is_found_alone(probe, kind):
    assert {f["type"] for f in probe(DEFECTS[kind])["findings"]} == {kind}


def test_no_page_text_in_result(probe):
    """화면 글자(실제 개인정보일 수 있음)를 기록에 남기지 않는다."""
    r = probe(DEFECTS["text_clipped"])
    assert r["findings"] and "시험 품목" not in str(r)


def test_unopened_or_empty_page_is_unknown_not_clean(tmp_path):
    assert _measure(tmp_path, "<!doctype html><title>x</title>")["layout"][0]["status"] == "UNKNOWN"
    assert _measure(tmp_path, PAGE, url=(tmp_path / "없음.html").as_uri())["layout"][0]["status"] == "UNKNOWN"


def test_unmeasurable_contrast_is_counted(probe):
    r = probe(".card{background:linear-gradient(#fff,#eee)}.lbl{color:#e3e7ec}")
    assert r["contrast_unmeasured"] == 3 and not r["findings"]


def test_without_layout_result_shape_is_unchanged():
    assert set(cbe.BrowserErrorCapture("http://x")._compile_results()) == {"url", "timestamp", "summary", "errors", "warnings", "network_failures", "http_errors"}


@pytest.mark.parametrize("raw", ["1280", "0x10", "axb", ""])
def test_bad_viewport_rejected(raw):
    with pytest.raises(ValueError):
        cbe._viewports(raw)
