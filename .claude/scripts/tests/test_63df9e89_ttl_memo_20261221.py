"""R375 63df9e89: 상태줄 _ttl_value 가 키마다 같은 캐시 JSON 을 다시 열어 파싱하던 것(실측 렌더 1회 4회) →
같은 프로세스에서 크기·수정 시각이 같으면 재사용 · 다른 프로세스가 바꾸면 다시 읽음 · 값·저장 계약 그대로."""
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _load():
    p = ROOT / ".claude/scripts/statusline_context.py"
    spec = importlib.util.spec_from_file_location("slc_63df", str(p))
    m = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(p.parent))
    spec.loader.exec_module(m)
    return m


def _proj(tmp):
    (tmp / ".claude" / "state").mkdir(parents=True)
    return str(tmp)


def test_same_process_parses_cache_once_for_many_keys(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setenv("STATUSLINE_HEAVY_TTL", "30")
    cwd = _proj(tmp_path)
    for k in ("a", "b", "c"):
        assert m._ttl_value(cwd, k, lambda k=k: k.upper()) == k.upper()   # 처음엔 계산·저장
    n = {"load": 0}
    real = json.load
    monkeypatch.setattr(m.json, "load", lambda *a, **kw: (n.__setitem__("load", n["load"] + 1), real(*a, **kw))[1])
    for k in ("a", "b", "c", "a"):
        assert m._ttl_value(cwd, k, lambda: "다시 계산하면 안 됨") == k.upper()
    assert n["load"] == 0                                                  # 쓴 뒤 같은 파일 = 재파싱 0


def test_other_process_change_is_reread(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setenv("STATUSLINE_HEAVY_TTL", "30")
    cwd = _proj(tmp_path)
    assert m._ttl_value(cwd, "a", lambda: 1) == 1
    f = Path(cwd) / ".claude/state" / m._HEAVY_TTL_FILE
    import time
    d = json.loads(f.read_text(encoding="utf-8"))
    d["a"] = {"ts": time.time(), "v": 22}                                   # 다른 렌더 프로세스가 갱신
    f.write_text(json.dumps(d), encoding="utf-8")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))           # 같은 크기여도 시각이 다르면
    assert m._ttl_value(cwd, "a", lambda: 1) == 22


def test_expired_and_none_contract_kept(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setenv("STATUSLINE_HEAVY_TTL", "30")
    cwd = _proj(tmp_path)
    assert m._ttl_value(cwd, "n", lambda: None) is None
    assert m._ttl_value(cwd, "n", lambda: 5) == 5                           # None 은 저장 안 됨
    m._TTL_MEMO.clear()
    f = Path(cwd) / ".claude/state" / m._HEAVY_TTL_FILE
    d = json.loads(f.read_text(encoding="utf-8"))
    d["n"]["ts"] = 0
    f.write_text(json.dumps(d), encoding="utf-8")
    assert m._ttl_value(cwd, "n", lambda: 6) == 6                           # 만료 = 재계산
