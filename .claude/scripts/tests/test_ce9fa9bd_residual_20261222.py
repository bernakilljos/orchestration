"""R375 ce9fa9bd 잔여(12-22): «orjson fallback 소스 확인, CPU 기능 탐지/동등성 시험 확인».
기존 test_ce9fa9bd_scan_load_orjson_20261220 이 못 덮은 반례만 — orjson 있을 때/없을 때(import 실패 주입)의 동등성:
 유니코드·한글·이모지·큰 수·NaN/Infinity (표준 json 은 받고 orjson 은 거부 → 조용히 빈 캐시가 되면 안 됨).
CPU 기능 탐지: 킷 코드에는 없음(orjson 내부 몫) → 이 시험은 «어느 경로든 같은 결과» 만 확인 (mock 아님: 실제 orjson·실제 json)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import statusline_context as sc  # noqa: E402

try:
    import orjson  # noqa: F401
    HAVE_ORJSON = True
except ImportError:
    HAVE_ORJSON = False


@pytest.fixture
def cache(tmp_path, monkeypatch):
    p = tmp_path / "jsonl-scan-cache.json"
    monkeypatch.setattr(sc, "_SCAN_PATH", str(p))
    monkeypatch.setattr(sc, "_SCAN", None)
    return p


def _load(cache_path, body: bytes, use_orjson: bool, monkeypatch):
    cache_path.write_bytes(body)
    sc._SCAN = None
    if not use_orjson:
        monkeypatch.setitem(sys.modules, "orjson", None)     # import orjson → ImportError (없는 PC 재현)
    else:
        monkeypatch.delitem(sys.modules, "orjson", raising=False)
    return sc._scan_load()


EQUIV = {
    "한글·이모지": '{"한글키|모델":{"ids":{"세션":[0.1,1,2,3,"2026-12-22 😀"]}}}'.encode("utf-8"),
    "이스케이프 한글": b'{"\\ud55c\\uae00":"\\uc548\\ub155","e":"\\ud83d\\ude00"}',
    "64비트 이내 큰 수": b'{"a":9223372036854775807,"b":-9223372036854775808,"c":1.5e300}',
    "음수 0·소수": b'{"a":-0.0,"b":1.0,"c":0.1}',
    "중복 키(뒤가 이김)": b'{"a":1,"a":2}',
    "빈 dict": b"{}",
}


@pytest.mark.skipif(not HAVE_ORJSON, reason="orjson 미설치 PC")
@pytest.mark.parametrize("name", list(EQUIV))
def test_orjson_and_stdlib_paths_give_identical_objects(cache, monkeypatch, name):
    body = EQUIV[name]
    with_oj = _load(cache, body, True, monkeypatch)
    without = _load(cache, body, False, monkeypatch)
    assert with_oj == without == json.loads(body.decode("utf-8"))
    assert json.dumps(with_oj, sort_keys=True) == json.dumps(without, sort_keys=True)     # 바이트 동등(직렬화 비교)


@pytest.mark.parametrize("use_orjson", [True, False])
@pytest.mark.parametrize("body", [b'{"k":{"v":NaN}}', b'{"k":{"v":Infinity}}', b'{"k":{"v":-Infinity}}', b'{"k":{"v":1e400}}'])
def test_stdlib_accepted_nonfinite_is_not_silently_emptied(cache, monkeypatch, use_orjson, body):
    """표준 json 이 쓴(_scan_save = json.dump 기본 allow_nan) NaN·Infinity 캐시를 orjson 이 거부해 조용히 {} 로 버리면 안 됨."""
    if use_orjson and not HAVE_ORJSON:
        pytest.skip("orjson 미설치")
    got = _load(cache, body, use_orjson, monkeypatch)
    assert "k" in got and repr(got) == repr(json.loads(body.decode("utf-8")))      # nan != nan 이라 repr 로 비교


def test_lone_surrogate_escape_same_on_both_paths(cache, monkeypatch):
    body = b'{"k":"\\ud83d"}'                                  # 표준 json 은 받음 · orjson 은 거부(UTF-8 아님)
    want = json.loads(body.decode("utf-8"))
    if HAVE_ORJSON:
        assert _load(cache, body, True, monkeypatch) == want
    assert _load(cache, body, False, monkeypatch) == want


@pytest.mark.parametrize("use_orjson", [True, False])
@pytest.mark.parametrize("body", [b"\xef\xbb\xbf{}", b"\xff\xfe{}", b"{'a':1}", b"[]", b"1", b'"x"'])
def test_genuinely_invalid_or_non_dict_still_empty_on_both_paths(cache, monkeypatch, use_orjson, body):
    if use_orjson and not HAVE_ORJSON:
        pytest.skip("orjson 미설치")
    assert _load(cache, body, use_orjson, monkeypatch) == {}


def test_oversized_int_divergence_is_documented_not_hidden(cache, monkeypatch):
    """[확인] 64비트 초과 정수: orjson = float · 표준 json = int. 캐시 필드(size·off·건수)는 64비트 이내라 영향 없음 — 차이를 기록해 둔다."""
    if not HAVE_ORJSON:
        pytest.skip("orjson 미설치")
    body = b'{"a":18446744073709551616}'
    assert isinstance(_load(cache, body, True, monkeypatch)["a"], float)
    assert _load(cache, body, False, monkeypatch)["a"] == 18446744073709551616


def test_no_kit_side_cpu_feature_probe_exists():
    """[확인] statusline_context 에는 CPU 기능 탐지(avx·simd·cpuid) 분기가 없다 — 가속 선택은 orjson 내부 몫. 분기가 생기면 이 시험이 알려 새 동등성 시험을 요구."""
    src = Path(sc.__file__).read_text(encoding="utf-8")
    start = src.index("def _scan_load")
    end = src.index("def _scan_save")
    body = src[start:end].lower()
    for w in ("avx", "simd", "cpuid", "cpu_count", "platform.processor"):
        assert w not in body
