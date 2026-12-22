"""12-22 r824_t05 — 상태줄 대화 기록 스캔 캐시 저장(_scan_save)은 같은 바이트를 한 번의 write 로 쓴다 (json.dump 는 작은 write 수십만 회)."""
import importlib.util
import json
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


def _load(monkeypatch, tmp_path):
    sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("_slc_t05", SCRIPTS / "statusline_context.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m, "_SCAN_PATH", str(tmp_path / "jsonl-scan-cache.json"))
    return m


def test_scan_save_writes_same_bytes_in_one_call(monkeypatch, tmp_path):
    m = _load(monkeypatch, tmp_path)
    data = {"files": {f"k{i}": {"off": i, "n": [i, i + 1], "s": "가" * 3} for i in range(3000)}}
    monkeypatch.setattr(m, "_SCAN", data)
    monkeypatch.setattr(m, "_SCAN_DIRTY", True)
    writes = []
    real_open = open

    def spy_open(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        if "w" in mode and str(path).endswith(".tmp"):
            orig = fh.write
            fh.write = lambda b: (writes.append(len(b)), orig(b))[1]
        return fh
    monkeypatch.setattr("builtins.open", spy_open)
    m._scan_save()
    out = Path(m._SCAN_PATH).read_text(encoding="utf-8")
    assert out == json.dumps(data, separators=(",", ":"))          # 바이트 동일
    assert len(writes) == 1                                          # 한 번의 write
    assert not list(tmp_path.glob("*.tmp"))                          # 임시 파일 남지 않음
