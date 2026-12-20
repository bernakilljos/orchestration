"""R375 ce9fa9bd (12-20): 상태줄 비용 캐시 로드 — orjson 있으면 orjson · 없으면 표준 json (같은 결과) · 손상·비dict = 빈 캐시."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import statusline_context as sc  # noqa: E402

DATA = {"k|m|v2": {"size": 10, "off": 10, "ids": {"a": [0.1, 1, 2, 3, "2026-12-20"]}, "mtime": 1, "ino": 2, "head": "h",
                   "seen": 3}, "한글키": {"size": 0, "off": 0, "ids": {}}}


@pytest.fixture
def cache(tmp_path, monkeypatch):
    p = tmp_path / "jsonl-scan-cache.json"
    monkeypatch.setattr(sc, "_SCAN_PATH", str(p))
    monkeypatch.setattr(sc, "_SCAN", None)
    return p


def test_loads_same_dict_with_orjson_if_present(cache):
    cache.write_text(json.dumps(DATA, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    assert sc._scan_load() == DATA


def test_fallback_without_orjson_same_result(cache, monkeypatch):
    cache.write_text(json.dumps(DATA, separators=(",", ":")), encoding="utf-8")
    monkeypatch.setitem(sys.modules, "orjson", None)            # import orjson → ImportError
    assert sc._scan_load() == DATA


@pytest.mark.parametrize("body", ["{깨진", "[1,2,3]", "null", ""])
def test_broken_or_non_dict_cache_is_empty(cache, body):
    cache.write_text(body, encoding="utf-8")
    assert sc._scan_load() == {}


def test_missing_cache_is_empty(cache):
    assert sc._scan_load() == {}


def test_roundtrip_save_then_load(cache, monkeypatch):
    monkeypatch.setattr(sc, "_SCAN", dict(DATA))
    monkeypatch.setattr(sc, "_SCAN_DIRTY", True)
    sc._scan_save()
    monkeypatch.setattr(sc, "_SCAN", None)
    assert sc._scan_load() == DATA
