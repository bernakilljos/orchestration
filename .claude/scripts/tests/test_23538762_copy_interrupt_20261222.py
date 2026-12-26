"""R375 23538762 잔여 «복사 도중 중단 복구 · symlink» 증명 시험 (12-22 · 생산 코드 무변경).

merge-to-target.py 의 실제 쓰기 경로 `_write_atomic_raw` 는 이미 «임시 파일(배타 생성) → os.replace» 원자 교체다.
여기서는 그 계약을 실제 호출로 고정한다:
  1. 원본 흘려 복사(src=) 도중 쓰기 실패 → 대상은 옛 내용 그대로 · 임시 파일 정리
  2. 바이트 쓰기(data=) 도중 실패 → 같음
  3. 교체(os.replace) 실패 → 옛 내용 그대로 · 임시 파일 정리
  4. 복사 도중 프로세스 강제 종료(실제 kill) → 대상은 옛 내용 그대로 (반쯤 쓴 대상 없음) · 남은 임시 파일은 [한계 고정]
  5. 실제 main() --apply 경로에서 쓰기 실패 → 대상 보존
  6. symlink: 이 PC 에서 만들 수 있는지 먼저 검사 → 못 만들면 사유를 남기고 skip · 만들 수 있으면 원본 링크 거부 확인
  7. git 모드 링크 blob(120000) 은 파일시스템 링크 없이 index 로 만들어 «전파 보류(special-held)» 정책을 실제 확인
MTT_OVERRIDE 환경 변수로 다른 판(예: HEAD 사본)을 같은 시험에 돌릴 수 있다 (역검증용).
"""
import importlib.util
import json
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

_P = Path(os.environ.get("MTT_OVERRIDE") or Path(__file__).resolve().parents[1] / "merge-to-target.py")
OLD = "대상 옛 내용 — 보존되어야 함\n".encode("utf-8")


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_23538762", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _leftovers(d: Path):
    return sorted(x.name for x in d.iterdir() if ".kit-merge." in x.name and x.name.endswith(".tmp"))


@pytest.fixture
def m():
    return _load()


def _big_src(tmp_path, m, chunks=3):
    src = tmp_path / "src.bin"
    src.write_bytes(b"N" * (m._COPY_CHUNK * chunks + 17))
    return src


def test_stream_copy_interrupted_keeps_old_content(m, tmp_path, monkeypatch):
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)
    src = _big_src(tmp_path, m)
    real, n = m._write_all, []

    def fail_after_first(fd, data):
        if n:
            raise OSError(28, "디스크 공간 부족(주입)")
        n.append(1)
        real(fd, data)
    monkeypatch.setattr(m, "_write_all", fail_after_first)
    with pytest.raises(OSError):
        m._write_atomic_raw(dst, src=src)
    assert n == [1]                                   # 실제로 한 청크는 쓴 뒤 끊김
    assert dst.read_bytes() == OLD
    assert _leftovers(tmp_path) == []


def test_bytes_write_interrupted_keeps_old_content(m, tmp_path, monkeypatch):
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)
    monkeypatch.setattr(m, "_write_all", lambda fd, data: (os.write(fd, bytes(data)[:5]), (_ for _ in ()).throw(OSError(5, "주입")))[1])
    with pytest.raises(OSError):
        m._write_atomic_raw(dst, data=b"new content " * 1000)
    assert dst.read_bytes() == OLD
    assert _leftovers(tmp_path) == []


def test_replace_failure_keeps_old_content(m, tmp_path, monkeypatch):
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)

    def deny(a, b):
        raise PermissionError(13, "다른 프로세스가 사용 중(주입)")
    monkeypatch.setattr(m.os, "replace", deny)
    with pytest.raises(PermissionError):
        m._write_atomic_raw(dst, data=b"new")
    assert dst.read_bytes() == OLD
    assert _leftovers(tmp_path) == []


def test_success_replaces_whole_content(m, tmp_path):
    """대조: 정상이면 새 내용 전체로 교체 · 임시 파일 없음."""
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)
    src = _big_src(tmp_path, m)
    m._write_atomic_raw(dst, src=src)
    assert dst.read_bytes() == src.read_bytes()
    assert _leftovers(tmp_path) == []


def test_process_killed_mid_copy_never_half_written_target(tmp_path):
    """실제 강제 종료: 자식이 한 청크를 임시 파일에 쓴 뒤 멈춘 상태에서 kill → 대상은 옛 내용 그대로.
    [한계 고정] 강제 종료는 finally 를 못 돌려 임시 파일 1개가 남는다 (같은 이름 재사용 없음 · 50차 무작위 이름) ·
    대상 이름과 다르므로 대상 내용에는 영향 없음."""
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)
    src = tmp_path / "src.bin"
    src.write_bytes(b"N" * (3 * 1024 * 1024 + 17))
    ready = tmp_path / "ready"
    code = textwrap.dedent(f"""
        import importlib.util, sys, time, os
        from pathlib import Path
        spec = importlib.util.spec_from_file_location("mtt_child", r"{_P}")
        m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
        real, n = m._write_all, []
        def slow(fd, data):
            real(fd, data)
            n.append(1)
            if len(n) == 1:
                Path(r"{ready}").write_text("1")
                time.sleep(60)
        m._write_all = slow
        m._write_atomic_raw(Path(r"{dst}"), src=Path(r"{src}"))
    """)
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-c", code])
    try:
        t0 = time.monotonic()
        while not ready.exists():
            assert proc.poll() is None, "자식이 준비 전에 끝남"
            assert time.monotonic() - t0 < 60, "자식 준비 시간 초과"
            time.sleep(0.05)
        left = _leftovers(tmp_path)
        assert len(left) == 1 and (tmp_path / left[0]).stat().st_size > 0   # 반쯤 쓴 것은 임시 파일 쪽
        assert dst.read_bytes() == OLD
    finally:
        proc.kill()
        proc.wait(timeout=30)
    assert dst.read_bytes() == OLD                       # 종료 뒤에도 대상은 옛 내용
    assert len(_leftovers(tmp_path)) == 1                # [한계 고정] 강제 종료 잔여 임시 파일


def test_main_apply_write_failure_keeps_target(m, tmp_path, monkeypatch, capsys):
    """실제 main() --apply 경로: kit 소유 파일 덮어쓰기 도중 임시 파일 쓰기 실패 → 대상 옛 내용 보존 · 성공(0)으로 숨기지 않음."""
    rel = ".claude/rules/a.md"
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / rel).write_text("kit 새 판\n", encoding="utf-8")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    (tgt / rel).write_bytes(OLD)
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text(
        json.dumps({rel: m.md5(m.norm(OLD))}), encoding="utf-8")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda r, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda r, t: False)
    real, hit = m._write_tmp, []

    def broken(tmp, data):
        if Path(tmp).name.startswith(".a.md."):
            hit.append(1)
            raise OSError(28, "디스크 공간 부족(주입)")
        return real(tmp, data)
    monkeypatch.setattr(m, "_write_tmp", broken)
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", rel, "--apply"])
    try:
        rc = m.main()
    except OSError:
        rc = "raised"
    assert hit == [1], "쓰기 경로까지 가지 않음 (잠금·환경 문제로 건너뜀 = 이 시험의 증거 아님)"
    assert rc != 0
    assert (tgt / rel).read_bytes() == OLD
    assert _leftovers(tgt / ".claude" / "rules") == []


def _can_symlink(tmp_path):
    a = tmp_path / "probe-target.txt"
    a.write_text("x", encoding="utf-8")
    try:
        os.symlink(a, tmp_path / "probe-link.txt")
        return True, ""
    except (OSError, NotImplementedError) as e:
        return False, f"{type(e).__name__} winerror={getattr(e, 'winerror', None)} {e}"


def test_symlink_source_refused_or_skip_reason(m, tmp_path):
    """symlink 원본 = 흘려 복사가 거부(OSError «원본이 일반 파일이 아님») · 링크를 못 만드는 PC 는 사유를 남기고 skip (관리자 권한 시도 X)."""
    ok, why = _can_symlink(tmp_path)
    if not ok:
        pytest.skip(f"이 PC 는 symlink 생성 불가 — {why} (관리자·개발자 모드 변경은 금지 범위)")
    real = tmp_path / "real.txt"
    real.write_bytes(b"real")
    link = tmp_path / "link.txt"
    os.symlink(real, link)
    dst = tmp_path / "dst.txt"
    dst.write_bytes(OLD)
    with pytest.raises(OSError):
        m._write_atomic_raw(dst, src=link)
    assert dst.read_bytes() == OLD
    assert _leftovers(tmp_path) == []


def _git(repo, *a):
    r = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.autocrlf=false", *a],
                       capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr.decode("utf-8", "replace")
    return r.stdout.decode("utf-8", "replace").strip()


def test_git_symlink_blob_is_held_not_followed(m, tmp_path, monkeypatch):
    """git 모드: 커밋 트리의 링크 blob(120000) 은 따라가지 않고 special-held 로 보류 — 대상에 파일·링크 모두 만들지 않음.
    파일시스템 symlink 없이 index 로 링크 항목을 만들어 이 PC(WinError 1314)에서도 실제로 확인."""
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / ".claude" / "rules" / "a.md").write_text("kit 판\n", encoding="utf-8")
    _git(kit, "init", "-q")
    _git(kit, "add", ".claude/rules/a.md")
    blob = subprocess.run(["git", "-C", str(kit), "hash-object", "-w", "--stdin"], input=b"a.md",
                          capture_output=True, timeout=60).stdout.decode().strip()
    _git(kit, "update-index", "--add", "--cacheinfo", f"120000,{blob},.claude/rules/l.md")
    _git(kit, "commit", "-q", "-m", "fixture")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.delenv("KIT_MERGE_WORKTREE", raising=False)
    snap = m._Snap.load()
    assert snap.mode == "git", snap.err
    assert snap.special.get(".claude/rules/l.md") == "120000"
    assert ".claude/rules/l.md" not in snap.tree
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda r, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda r, t: False)
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--apply"])
    m.main()
    assert not os.path.lexists(tgt / ".claude" / "rules" / "l.md")
    assert (tgt / ".claude" / "rules" / "a.md").read_text(encoding="utf-8") == "kit 판\n"


@pytest.mark.skipif(os.name != "nt", reason="tasklist 경로는 Windows 전용")
def test_pid_alive_dead_pid_under_utf8_mode():
    """87차 #1: 한글 Windows 에서 -X utf8 로 돌면 tasklist 안내문(OEM 코드페이지) 디코딩 실패로
    stdout 이 None 이 돼 _pid_alive 가 TypeError 를 냈다 (_retry_pending 등 호출부가 실패).
    끝난 프로세스의 pid 는 예외 없이 False 여야 한다."""
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    code = ("import importlib.util as u,sys;s=u.spec_from_file_location('m',sys.argv[1]);"
            "m=u.module_from_spec(s);s.loader.exec_module(m);print(repr(m._pid_alive(int(sys.argv[2]))))")
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(_P), str(dead.pid)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
    assert r.stdout.strip().splitlines()[-1:] == ["False"], r.stdout + r.stderr


@pytest.mark.parametrize("state,expect", [("unknown", True), ("alive", True), ("dead", False)])
def test_pid_alive_uses_canonical_pid_state(m, monkeypatch, state, expect):
    """88차 #6 · 89차 #1·#2: 정본 proc_lock.pid_state 를 쓰고, 확인 불가(UNKNOWN)는 죽음이 아니라 살아 있음(겹침 방지)."""
    pl = m._proc_lock()
    monkeypatch.setattr(pl, "pid_state", lambda pid: state)
    assert m._pid_alive(424242) is expect


def test_pid_alive_without_canonical_module_is_unknown(m, monkeypatch):
    """정본을 못 불러오면 확인 불가 = True (죽음으로 보고 전파를 겹쳐 띄우지 않음)."""
    monkeypatch.setattr(m, "_proc_lock", lambda: None)
    assert m._pid_alive(424242) is True

def test_retry_marker_pid_reuse_is_not_alive(m, tmp_path, monkeypatch):
    """89차 #3: 재시도 실행 표식의 pid 를 다른 프로세스가 다시 쓰면(시작 시각 다름) 끝난 실행이다 — 살아 있다고 보면
    재시도가 최대 4시간 막힌다. 시작 시각이 같으면 그대로 살아 있음."""
    import json as _j, time as _t
    mk = tmp_path / "running.json"
    now = _t.time()
    mk.write_text(_j.dumps({"pid": 4242, "at": now - 60, "pin": "x", "pstart": "OLD"}), encoding="utf-8")
    monkeypatch.setattr(m, "_pid_start", lambda pid: "NEW")
    assert m._retry_running_alive(mk, now, lambda pid: True) is False
    mk.write_text(_j.dumps({"pid": 4242, "at": now - 60, "pin": "x", "pstart": "NEW"}), encoding="utf-8")
    assert m._retry_running_alive(mk, now, lambda pid: True) is True
