"""Q06(R796 Durable Execution) 잔여 ②: session-snapshot-save 백업 이름이 초 단위라 같은 초 두 번 저장하면 앞 백업이 덮인다.

재현(2026-12-23 · 시간 조작 없음): 실제 프로세스 2개(세션 A·B 가정)를 동시에 띄우면 5회 중 3회 백업이 1개만 남고
남은 백업에는 한쪽 세션 내용만 있었다 (다른 세션의 스냅샷 유실). 호출 경로 2곳: stop-snapshot.sh · periodic_snapshot.py.
고친 뒤: 백업 이름 = 초 + 마이크로초 + pid → 같은 초 저장도 둘 다 남고, 7개 상한·이름 순서(최신 우선)는 그대로.
"""
import importlib.util
import subprocess
import sys
import threading
from datetime import datetime as _real_dt
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
SCRIPT = SCRIPTS / "session-snapshot-save.py"


def _load(cache: Path, tag: str):
    spec = importlib.util.spec_from_file_location(f"snap_{tag}", SCRIPT)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    m.CACHE = cache
    m.SNAPSHOT = cache / "session-snapshot.md"
    m._run = lambda cmd: "SESSION-" + tag
    m._other_status = lambda: "SESSION-" + tag
    return m


class _FrozenSecond(_real_dt):
    """초는 고정 · 마이크로초만 실제 시계 (같은 초 안의 두 저장)."""
    @classmethod
    def now(cls, tz=None):
        r = _real_dt.now(tz)
        return r.replace(year=2026, month=12, day=23, hour=13, minute=0, second=0)


def test_two_saves_in_same_second_keep_both_backups(tmp_path):
    cache = tmp_path / "context-cache"
    cache.mkdir()
    for tag in ("A", "B"):
        m = _load(cache, tag)
        m.datetime = _FrozenSecond
        m.main()
    backups = sorted(cache.glob("session-snapshot-*.md"))
    texts = [b.read_text(encoding="utf-8") for b in backups]
    assert len(backups) == 2, [b.name for b in backups]                    # 수정 전: 같은 이름 → 1개
    assert any("SESSION-A" in t for t in texts) and any("SESSION-B" in t for t in texts)
    assert "SESSION-B" in (cache / "session-snapshot.md").read_text(encoding="utf-8")   # 정본 = 마지막 저장 (종전 그대로)


def test_name_order_newest_first_and_prune_seven_with_old_format(tmp_path):
    """옛 형식(초 단위) 백업과 섞여도 이름 정렬 = 시간 순 · 상한 7 유지 (기존 계약)."""
    cache = tmp_path / "context-cache"
    cache.mkdir()
    for i in range(9):
        (cache / f"session-snapshot-20260101_00000{i}.md").write_text("old", encoding="utf-8")
    (cache / "session-snapshot-20261223_130000.md").write_text("old-same-second", encoding="utf-8")
    m = _load(cache, "N")
    m.datetime = _FrozenSecond
    m.main()
    backups = sorted(cache.glob("session-snapshot-*.md"), reverse=True)
    assert len(backups) == 7
    assert "SESSION-N" in backups[0].read_text(encoding="utf-8")             # 새 저장이 가장 최신으로 정렬
    assert backups[1].name == "session-snapshot-20261223_130000.md"          # 같은 초 옛 형식은 그 다음
    assert not (cache / "session-snapshot-20260101_000000.md").exists()      # 가장 오래된 것부터 정리


_CHILD = (
    "import importlib.util, sys\n"
    "from pathlib import Path\n"
    "spec = importlib.util.spec_from_file_location('snap', sys.argv[1])\n"
    "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
    "m.CACHE = Path(sys.argv[2]); m.SNAPSHOT = m.CACHE / 'session-snapshot.md'\n"
    "m._run = lambda cmd: 'SESSION-' + sys.argv[3]\n"
    "m._other_status = lambda: 'SESSION-' + sys.argv[3]\n"
    "m.main()\n"
)


def test_two_real_processes_concurrently_never_lose_a_backup(tmp_path):
    """시간 조작 없는 실제 동시 실행 (두 세션) — 매 회 백업 2개 · 두 세션 내용 모두 보존."""
    for i in range(3):
        cache = tmp_path / f"c{i}"
        cache.mkdir()
        ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-c", _CHILD, str(SCRIPT), str(cache), t],
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) for t in ("A", "B")]
        for p in ps:
            _, err = p.communicate(timeout=120)
            assert p.returncode == 0, err
        texts = [b.read_text(encoding="utf-8") for b in cache.glob("session-snapshot-*.md")]
        assert len(texts) == 2
        assert any("SESSION-A" in t for t in texts) and any("SESSION-B" in t for t in texts)


def test_replace_access_denied_is_retried(tmp_path, monkeypatch):
    """12-25 CI(Windows 3.14) 12-24 5회 연속 실패 재현: 두 프로세스가 같은 정본에 동시에 os.replace 하면 Windows 는
    PermissionError(WinError 5)를 낸다 → 종전엔 그대로 예외 · 뒤따르는 백업 저장까지 못 함. 짧게 재시도해 저장한다."""
    import os as _os
    cache = tmp_path / "context-cache"
    cache.mkdir()
    m = _load(cache, "R")
    real = _os.replace
    calls = {"n": 0}

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] <= 2:
            raise PermissionError(13, "Access is denied", str(dst))
        return real(src, dst)

    monkeypatch.setattr(m.os, "replace", flaky)
    m.main()
    assert "SESSION-R" in (cache / "session-snapshot.md").read_text(encoding="utf-8")


def test_backup_kept_even_if_canonical_write_keeps_failing(tmp_path, monkeypatch):
    """정본 교체가 끝내 실패해도 이름이 겹치지 않는 백업은 먼저 남아 있어야 한다 (유실 0 · 예외는 그대로 올림)."""
    import pytest
    cache = tmp_path / "context-cache"
    cache.mkdir()
    m = _load(cache, "S")
    real = m.os.replace

    def deny_canonical(src, dst):
        if str(dst).endswith("session-snapshot.md"):
            raise PermissionError(13, "Access is denied", str(dst))
        return real(src, dst)

    monkeypatch.setattr(m.os, "replace", deny_canonical)
    monkeypatch.setattr(m.time, "sleep", lambda s: None)
    with pytest.raises(PermissionError):
        m.main()
    texts = [b.read_text(encoding="utf-8") for b in cache.glob("session-snapshot-*.md")]
    assert [("SESSION-S" in t) for t in texts] == [True]


def test_dir_target_fails_fast_without_retry(tmp_path, monkeypatch):
    """설계 검증 반례(ef8dbc6f 와 같은 기준): 정본 자리에 폴더가 있으면 재시도 없이 바로 실패 · 백업은 먼저 남음."""
    import pytest
    cache = tmp_path / "context-cache"
    cache.mkdir()
    (cache / "session-snapshot.md").mkdir()
    m = _load(cache, "D")
    slept = []
    me, real_sleep = threading.get_ident(), m.time.sleep      # 이 시험 스레드의 sleep 만 — 앞 시험이 남긴 배경 스레드(web-control 5초 주기)까지 가로채면 기록이 섞인다
    monkeypatch.setattr(m.time, "sleep", lambda s: slept.append(s) if threading.get_ident() == me else real_sleep(s))
    with pytest.raises(OSError):
        m.main()
    assert slept == []
    assert len(list(cache.glob("session-snapshot-*.md"))) == 1
