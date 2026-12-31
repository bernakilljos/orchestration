"""2026-11-30 — 대상 고정 목록(kit-merge-pin.txt) 이 있는 파일은 kit 소유로 잡혀도 덮지 않는다.

사고: lottoclaude 가 kit 판 시험 2개를 HEAD 판으로 되돌려도, 그 HEAD 판이 kit 옛 커밋과 같아 kit 소유로 판정돼
전파마다 다시 덮였다 (11-29 20:48 · 11-30 01:42·02:02·03:22). 격리: kit·대상 모두 tmp_path.
"""
import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "merge-to-target.py"
REL = ".claude/rules/a.md"


def _load():
    spec = importlib.util.spec_from_file_location("merge_to_target_pin", _P)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def env(tmp_path, monkeypatch):
    m = _load()
    kit, tgt = tmp_path / "kit", tmp_path / "tgt"
    (kit / ".claude" / "rules").mkdir(parents=True)
    (kit / REL).write_text("kit 새 판\n", encoding="utf-8")
    (tgt / ".claude" / "rules").mkdir(parents=True)
    (tgt / ".claude" / "state").mkdir(parents=True)
    (tgt / REL).write_text("kit 옛 판 (대상이 되돌림)\n", encoding="utf-8")
    # 대상 내용을 이 도구가 쓴 것으로 기록 = kit 소유 판정 (사고 조건)
    (tgt / ".claude" / "state" / "kit-merge-manifest.json").write_text(
        json.dumps({REL: m.md5(m.norm((tgt / REL).read_bytes()))}), encoding="utf-8")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setenv("KIT_MERGE_WORKTREE", "1")          # 45차: 가짜 kit 은 git 저장소 아님 = 비Git 배포 명시
    monkeypatch.setattr(m, "TREES", [".claude/rules"])
    monkeypatch.setattr(m, "three_way", lambda rel, db: None)
    monkeypatch.setattr(m, "_record_apply", lambda *a, **k: None)
    monkeypatch.setattr(m, "_retired_names", lambda: set(), raising=False)
    monkeypatch.setattr(m, "kit_newer", lambda rel, target: False)

    def run(*extra):
        monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, *extra])
        return m.main()
    return m, tgt, run


def test_without_pin_owned_file_is_overwritten(env):
    """기준선: 고정이 없으면 kit 소유 파일은 kit 판으로 바뀐다 (사고 재현)."""
    m, tgt, run = env
    assert run("--apply") == 0
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_pinned_file_is_kept_and_reported(env, capsys):
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(
        "# 대상 고정\n" + REL.replace("/", "\\") + "   # 백슬래시도 같은 경로\n\n", encoding="utf-8-sig")
    assert run("--apply") == 1                       # 불일치를 성공으로 숨기지 않음
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert "pinned" in capsys.readouterr().out


def test_pin_missing_file_not_recreated(env):
    """R375 39차 검토: 고정 = 대상이 경로를 소유 (내용·존재) — 대상이 지운 고정 파일을 전파가 되살리지 않는다 (삭제 의도 보존)."""
    m, tgt, run = env
    (tgt / REL).unlink()
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
    assert run("--apply") == 1
    assert not (tgt / REL).exists()


def test_read_pins_missing_is_empty(tmp_path):
    m = _load()
    assert m._read_pins(tmp_path) == set()


def test_read_pins_bad_encoding_or_unreadable_is_error(tmp_path):
    """R375 39차 검토 P0: 종전 시험은 손상 파일을 만들지 않았다 — 실제 잘못된 인코딩·읽을 수 없는 경로(디렉터리)는 None."""
    m = _load()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    (st / "kit-merge-pin.txt").write_bytes(b"\xff\xfe\x00broken \x80\n")
    assert m._read_pins(tmp_path) is None
    (st / "kit-merge-pin.txt").unlink()
    (st / "kit-merge-pin.txt").mkdir()
    assert m._read_pins(tmp_path) is None


def test_bad_pin_file_holds_all_writes(env, capsys):
    """고정 목록을 못 읽으면 보호 파일을 덮지 않고 전파 전체를 명시적 실패(2)로 보류."""
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_bytes(REL.encode() + b"\n\xff\x80\n")
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert "고정 목록을 읽지 못함" in capsys.readouterr().err


def test_pin_added_after_start_is_respected(env, monkeypatch):
    """R375 39차 검토 P0: 고정 확인(전파 시작) 뒤 쓰기 직전에 대상이 고정을 추가하는 경합 → 쓰기 직전 재확인으로 덮지 않음."""
    m, tgt, run = env
    real = m.shutil.copy2

    def copy_then_pin(a, b, *k, **kw):             # 백업 복사(쓰기 직전 단계) 중 대상이 고정을 추가
        r = real(a, b, *k, **kw)
        (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
        return r
    monkeypatch.setattr(m.shutil, "copy2", copy_then_pin)
    # R375 40차 검토 P0: 전파 중 고정 목록 변경 = 버전 계약 위반 → «고정 성공» 이 아니라 pin-error · 명시적 실패(2)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_pin_key_normalizes_case_on_windows_and_dot_prefix(env):
    m, tgt, run = env
    assert m._pin_key(" ./" + REL.replace("/", "\\") + " ") == m._pin_key(REL)
    if m.os.name == "nt":
        assert m._pin_key(REL.upper()) == m._pin_key(REL)
        (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL.upper() + "\n", encoding="utf-8")
        assert run("--apply") == 1
        assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_force_does_not_override_pin(env):
    """--force 경로도 고정을 넘지 않는다."""
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
    assert run("--apply", "--force") == 1
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"




# ---- R375 40차 검토 P0 ----


def test_pin_added_between_guard_and_replace_is_held(env, monkeypatch):
    """R375 40차 검토 P0: 쓰기 직전 확인(_pin_guard) 뒤 교체(os.replace) 전에 고정이 추가되는 경합 → 교체 직전 재확인으로 보류."""
    m, tgt, run = env
    _rw = m._write_tmp

    def tmp_copy_then_pin(a, b, *k, **kw):          # 임시 파일 쓰기(교체 바로 앞 단계) 중에 고정 추가 (45차: copy2 → _write_tmp)
        r = _rw(a, b)
        (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
        return r
    monkeypatch.setattr(m, "_write_tmp", tmp_copy_then_pin)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert not list((tgt / ".claude" / "rules").glob(".*kit-merge*.tmp"))     # 임시 파일 정리


def test_new_file_created_by_target_during_write_is_not_clobbered(env, monkeypatch):
    """새 파일 경로 = 확인 때 없던 대상 파일이 교체 전에 생기면 덮지 않음 (no-clobber · changed-held)."""
    m, tgt, run = env
    (tgt / REL).unlink()
    _rw = m._write_tmp

    def tmp_copy_then_create(a, b, *k, **kw):
        r = _rw(a, b)
        if True:
            (tgt / REL).write_text("대상이 방금 만든 판\n", encoding="utf-8")
        return r
    monkeypatch.setattr(m, "_write_tmp", tmp_copy_then_create)
    assert run("--apply") != 0
    assert (tgt / REL).read_text(encoding="utf-8") == "대상이 방금 만든 판\n"


def test_pin_read_error_mid_run_is_not_reported_as_pinned(env, monkeypatch, capsys):
    """중간 읽기 오류를 «고정 성공» 으로 숨기지 않음 — pin-error · rc 2 · 대상 그대로."""
    m, tgt, run = env
    real_raw = m._pin_raw
    calls = {"n": 0}

    def flaky(target):
        calls["n"] += 1
        return real_raw(target) if calls["n"] <= 2 else None   # 시작(판 기록·목록 읽기)은 읽히고 쓰기 직전부터 읽기 실패
    monkeypatch.setattr(m, "_pin_raw", flaky)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    out = capsys.readouterr()
    assert "pin-error" in out.out and "고정 목록 확인 실패" in out.err


def test_read_pins_parent_path_error_is_error_not_absent(tmp_path):
    """부모 경로 오류(state 가 폴더가 아니라 파일)를 «고정 파일 없음» 으로 보지 않는다."""
    m = _load()
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "state").write_text("파일", encoding="utf-8")
    assert m._read_pins(tmp_path) is None


def test_read_pins_dangling_link_is_error(tmp_path):
    m = _load()
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    try:
        (st / "kit-merge-pin.txt").symlink_to(tmp_path / "없는 파일")
    except (OSError, NotImplementedError):
        pytest.skip("이 환경은 심볼릭 링크 생성 권한 없음 (Windows 개발자 모드 꺼짐)")
    assert m._read_pins(tmp_path) is None


def test_root_doc_pin_respected(env, monkeypatch):
    """루트 문서(guide.txt) 경로도 고정 존중 — 대상에 없어도 새로 만들지 않음."""
    m, tgt, run = env
    (m.KIT / "guide.txt").write_text("kit 안내\n", encoding="utf-8")
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text("guide.txt\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", "guide.txt", "--apply"])
    assert m.main() != 0
    assert not (tgt / "guide.txt").exists()


# ---- R375 41차 검토 P0 ----


def test_no_clobber_unsupported_holds_and_preserves_user_file(env, monkeypatch, capsys):
    """R375 41차 검토 P0: 하드 링크(no-clobber) 실패 시 종전은 존재 확인 뒤 os.replace 로 넘어가 그 사이 생긴 사용자 파일을 덮었다 →
    보장할 수 없으면 쓰지 않고 보류(unsafe-held · rc 2) · 경합으로 생긴 사용자 파일 보존."""
    m, tgt, run = env
    (tgt / REL).unlink()

    def link_unsupported(a, b):
        Path(b).write_text("링크 실패 순간 사용자가 만든 판\n", encoding="utf-8")   # 확인 직후 생성 경합
        raise OSError(95, "이 파일 시스템은 하드 링크를 지원하지 않음")
    monkeypatch.setattr(m.os, "link", link_unsupported)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "링크 실패 순간 사용자가 만든 판\n"
    assert "unsafe-held" in capsys.readouterr().out


def test_no_clobber_unsupported_without_race_still_holds(env, monkeypatch):
    m, tgt, run = env
    (tgt / REL).unlink()
    monkeypatch.setattr(m.os, "link", lambda a, b: (_ for _ in ()).throw(OSError(95, "지원 안 함")))
    assert run("--apply") == 2
    assert not (tgt / REL).exists()                     # 보장 못 하면 만들지 않음 (성공으로 숨기지 않음)


def test_existing_file_deleted_before_replace_is_not_recreated(env, monkeypatch):
    """기존 파일(expect 지정)이 확인 뒤 삭제되면 종전은 exists 조건이 거짓이 돼 다시 만들었다 → changed-held · 삭제 의도 보존."""
    m, tgt, run = env
    _rw = m._write_tmp

    def tmp_copy_then_delete(a, b, *k, **kw):
        r = _rw(a, b)
        if True:
            (tgt / REL).unlink()
        return r
    monkeypatch.setattr(m, "_write_tmp", tmp_copy_then_delete)
    assert run("--apply") == 1
    assert not (tgt / REL).exists()


def test_unreadable_target_before_replace_is_unsafe_hold(env, monkeypatch):
    """교체 직전 대상을 읽을 수 없으면(권한) 변경과 구분해 unsafe-held · rc 2 · 대상 그대로."""
    m, tgt, run = env
    _rw, real_read = m._write_tmp, Path.read_bytes
    flag = {"on": False}

    def tmp_copy_then_lock(a, b, *k, **kw):
        r = _rw(a, b)
        if True:
            flag["on"] = True
        return r

    def read_bytes(self):
        if flag["on"] and self == tgt / REL:
            raise PermissionError(13, "접근 거부")
        return real_read(self)
    monkeypatch.setattr(m, "_write_tmp", tmp_copy_then_lock)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    assert run("--apply") == 2
    flag["on"] = False
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


# ---- 2026-11-30 전파 때 상태줄 점검 (사용자 «push·전파·pull 할 때 11줄 같은지 체크») · 43차: 대상 코드 실행 X ----


def _sl_root(base, name, body, settings_cmd='python -X utf8 "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline_context.py"'):
    r = base / name
    (r / ".claude" / "scripts").mkdir(parents=True)
    (r / ".claude" / "scripts" / "statusline_context.py").write_text(body, encoding="utf-8")
    if settings_cmd is not None:
        (r / ".claude" / "settings.json").write_text(json.dumps({"statusLine": {"command": settings_cmd}}), encoding="utf-8")
    return r


def test_statusline_check_uses_hash_and_trusted_kit_verdict_without_running_target(tmp_path, monkeypatch):
    """R375 43차 검토 P0/P1: 대상 상태줄 스크립트는 실행하지 않는다 (실행되면 표지 파일이 생김) · 해시 일치 + 설정 연결 + kit 판정."""
    m = _load()
    marker = tmp_path / "대상코드실행됨.txt"
    body = "open(%r, 'w').write('x')\n" % str(marker)
    kit = _sl_root(tmp_path, "kit", body)
    same = _sl_root(tmp_path, "same", body)
    diff = _sl_root(tmp_path, "diff", body + "# 대상에서 바꿈\n")
    unlinked = _sl_root(tmp_path, "unlinked", body, settings_cmd="echo 다른상태줄")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (True, "kit 렌더 11줄 = 승인 기준선"))
    ok = m._statusline_check(same)
    assert "해시 일치" in ok and "11줄" in ok and not ok.startswith("⚠")
    assert m._statusline_check(diff).startswith("⚠") and "다름" in m._statusline_check(diff)
    assert m._statusline_check(unlinked).startswith("⚠")
    assert m._statusline_check(tmp_path / "없는대상").startswith("⚠")
    assert not marker.exists(), "대상 상태줄 코드가 실행됨 (신뢰 안 된 코드 실행 금지)"


def test_statusline_check_flags_direct_form_when_kit_uses_wrapper(tmp_path, monkeypatch):
    """2026-12-05 주차 실측: 상태줄 스크립트 둘(wrapper·context)의 해시가 kit 과 같아도 대상 settings 가 statusline_context.py 직접 호출(옛 형태)
    이면 옛 한 줄 패널이 나온다 — 종전 사후 점검은 이 형태를 정상으로 통과시켰다 → kit 이 래퍼 경유면 ⚠ · 래퍼 경유 대상은 통과."""
    m = _load()
    wrapper_cmd = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"'
    kit = _sl_root(tmp_path, "kit", "x = 1\n", settings_cmd=wrapper_cmd)
    (kit / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("#!/bin/bash\npython x\n", encoding="utf-8")
    direct = _sl_root(tmp_path, "direct", "x = 1\n")                               # 기본값 = 직접 호출 형태
    (direct / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("#!/bin/bash\npython x\n", encoding="utf-8")
    good = _sl_root(tmp_path, "good", "x = 1\n", settings_cmd=wrapper_cmd)
    (good / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("#!/bin/bash\npython x\n", encoding="utf-8")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (True, "kit 렌더 11줄 = 승인 기준선"))
    bad = m._statusline_check(direct)
    assert bad.startswith("⚠") and "직접 호출" in bad and "포인터 교체" in bad
    assert not m._statusline_check(good).startswith("⚠") and "해시 일치" in m._statusline_check(good)
    assert m._statusline_cmd_form(wrapper_cmd) == "wrapper" and m._statusline_cmd_form("echo x") == ""


def test_statusline_check_unknown_or_bad_kit_is_not_success(tmp_path, monkeypatch):
    """kit 렌더 실패 = UNKNOWN (같음으로 표시 X) · kit 가 기준선과 다르면 ⚠ (kit·대상이 같이 틀려도 성공 X)."""
    m = _load()
    kit = _sl_root(tmp_path, "kit", "x = 1\n")
    tgt = _sl_root(tmp_path, "t", "x = 1\n")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (None, "kit 렌더 실패 (UNKNOWN)"))
    assert "UNKNOWN" in m._statusline_check(tgt) and "기준선(" not in m._statusline_check(tgt)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (False, "kit 렌더가 승인 기준선과 다름: 줄 수 11 → 10"))
    assert m._statusline_check(tgt).startswith("⚠")


def test_kit_statusline_verdict_cached_and_missing_baseline_unknown(tmp_path, monkeypatch):
    m = _load()
    monkeypatch.setattr(m, "KIT", tmp_path / "기준선없는kit")
    m._SL_KIT.clear()
    v1 = m._kit_statusline_verdict()
    assert v1[0] is None and "UNKNOWN" in v1[1]
    assert m._kit_statusline_verdict() is v1                                   # 같은 실행 안에서는 재사용
    m._SL_KIT.clear()


# ---- R375 42차 검토 P0: 기존 파일 교체 경합 (옆으로 옮기기 → 대조 → 덮지 않는 연결) ----


def test_swap_modified_just_before_move_is_restored_and_held(env, monkeypatch):
    """확인·guard 뒤 교체 직전에 대상이 수정되면 종전 os.replace 는 덮었다 → 옮긴 내용 대조로 감지 · 사용자 수정 보존 · changed-held."""
    m, tgt, run = env
    real_replace = m.os.replace
    state = {"done": False}

    def replace(a, b):
        if not state["done"] and str(a) == str(tgt / REL):
            state["done"] = True
            Path(a).write_text("사용자가 방금 고친 판\n", encoding="utf-8")
        return real_replace(a, b)
    monkeypatch.setattr(m.os, "replace", replace)
    assert run("--apply") == 1
    assert (tgt / REL).read_text(encoding="utf-8") == "사용자가 방금 고친 판\n"
    assert not list((tgt / ".claude" / "rules").glob(".*kit-merge-aside*"))     # 되돌린 뒤 옮긴 사본 정리


def test_swap_new_file_created_after_move_is_not_clobbered(env, monkeypatch):
    """옮긴 뒤 연결 전에 그 자리에 새 파일이 생기면 덮지 않음 · 원본은 옆에 보존 · unsafe-held (rc 2)."""
    m, tgt, run = env
    real_link = m.os.link

    def link(a, b):
        if ".kit-merge." in str(a) and str(b) == str(tgt / REL):
            Path(b).write_text("그 사이 생긴 사용자 파일\n", encoding="utf-8")
        return real_link(a, b)
    monkeypatch.setattr(m.os, "link", link)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "그 사이 생긴 사용자 파일\n"
    asides = list((tgt / ".claude" / "rules").glob(".*kit-merge-aside*"))
    assert len(asides) == 1 and asides[0].read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_swap_target_in_use_cannot_move_is_unsafe_held(env, monkeypatch):
    m, tgt, run = env
    real_replace = m.os.replace

    def replace(a, b):
        if str(a) == str(tgt / REL):
            raise PermissionError(13, "다른 프로세스가 사용 중")
        return real_replace(a, b)
    monkeypatch.setattr(m.os, "replace", replace)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


# ---- R375 44차 검토 P0 ----


def _git_kit(m, kit):
    import subprocess as sp
    for a in (["init", "-q"], ["config", "user.email", "t@t"], ["config", "user.name", "t"], ["add", "-A"],
              ["commit", "-q", "-m", "기준"]):
        sp.run(["git", "-C", str(kit), *a], check=True, capture_output=True)


def test_uncommitted_kit_file_is_not_propagated(env, monkeypatch, capsys):
    """44차 P0: 전파 입력이 kit 작업 트리라 다른 세션의 미커밋 변경도 복사됐다 → 커밋된 판과 다른 파일은 보류."""
    m, tgt, run = env
    _git_kit(m, m.KIT)
    (m.KIT / REL).write_text("커밋 안 한 다른 세션 수정\n", encoding="utf-8")       # 작업 트리만 바뀜
    rc = run("--apply")
    # 45차: 작업 트리가 아니라 커밋 스냅샷 blob 을 전파 → 커밋된 «kit 새 판» 이 들어가고 미커밋 수정은 절대 안 감
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"
    assert rc != 2
    prov = json.loads((tgt / ".claude" / "state" / "kit-merge-provenance.json").read_text(encoding="utf-8"))
    assert prov["files"][REL]["match"] is True and prov["files"][REL]["blob"]


def test_restore_without_noclobber_keeps_original_and_records_recovery(env, monkeypatch, capsys):
    """44차 P0: 대조 불일치 뒤 되돌릴 때 하드 링크가 안 되면 종전은 «자리가 비었으면 os.replace» 로 사용자 파일을 덮을 수 있었다 →
    덮지 않는 복구 불가 = 원본을 옆에 그대로 두고 복구 기록(manifest) · unsafe-held · 다음 실행에서 «복구 필요» 다시 알림."""
    m, tgt, run = env
    real_replace = m.os.replace
    state = {"moved": False}

    def replace(a, b):
        if not state["moved"] and str(a) == str(tgt / REL):
            state["moved"] = True
            Path(a).write_text("이동 직전 사용자 수정\n", encoding="utf-8")
        return real_replace(a, b)

    real_link = m.os.link

    def link(a, b):
        if ".kit-merge-aside" in str(a):                  # 사전 확인은 통과 · 되돌리기 단계에서만 실패
            raise OSError(95, "하드 링크 미지원")
        return real_link(a, b)
    monkeypatch.setattr(m.os, "replace", replace)
    monkeypatch.setattr(m.os, "link", link)
    assert run("--apply") == 2
    asides = list((tgt / ".claude" / "rules").glob(".*kit-merge-aside*"))
    assert len(asides) == 1 and asides[0].read_text(encoding="utf-8") == "이동 직전 사용자 수정\n"   # 원본 보존
    log = (tgt / ".claude" / "state" / "kit-merge-recovery.jsonl").read_text(encoding="utf-8")
    assert any(json.loads(ln)["aside"] == str(asides[0]) for ln in log.splitlines())
    monkeypatch.setattr(m.os, "replace", real_replace)
    run("--apply")
    assert "복구 필요" in capsys.readouterr().out                                      # 중단 뒤 재개 계약: 다시 알림


def test_aside_names_unique_so_old_evidence_is_not_overwritten(env, monkeypatch):
    m, tgt, run = env
    old = tgt / ".claude" / "rules" / f".a.md.kit-merge-aside.{os.getpid()}"
    old.write_text("이전 복구 증거\n", encoding="utf-8")
    assert run("--apply") == 1                       # 46차: 남아 있는 aside = «복구 필요» → 성공(0)과 구분 (rc 1)
    assert old.read_text(encoding="utf-8") == "이전 복구 증거\n"


def test_statusline_command_substring_trick_is_rejected(tmp_path, monkeypatch):
    """44차: 부분 문자열 검사라 «echo statusline_context.py» 같은 명령·주석도 통과했다 → 토큰 구조 정확 대조."""
    m = _load()
    kit = _sl_root(tmp_path, "kit", "x = 1\n")
    trick = _sl_root(tmp_path, "trick", "x = 1\n", settings_cmd="echo .claude/scripts/statusline_context.py # 연결된 척")
    other = _sl_root(tmp_path, "other", "x = 1\n", settings_cmd='python -X utf8 "C:/다른곳/.claude/scripts/statusline_context.py"')
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (True, "kit 렌더 11줄 = 승인 기준선"))
    assert m._statusline_check(trick).startswith("⚠")
    assert m._statusline_check(other).startswith("⚠")


def test_statusline_wrapper_hash_must_match(tmp_path, monkeypatch):
    m = _load()
    wcmd = 'bash "$CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"'
    kit = _sl_root(tmp_path, "kit", "x = 1\n", settings_cmd=wcmd)
    tgt = _sl_root(tmp_path, "t", "x = 1\n", settings_cmd=wcmd)
    (kit / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("정본 래퍼\n", encoding="utf-8")
    (tgt / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("바뀐 래퍼\n", encoding="utf-8")
    monkeypatch.setattr(m, "KIT", kit)
    monkeypatch.setattr(m, "_kit_statusline_verdict", lambda: (True, "kit 렌더 11줄 = 승인 기준선"))
    assert m._statusline_check(tgt).startswith("⚠") and "래퍼" in m._statusline_check(tgt)
    (tgt / ".claude" / "scripts" / "statusline-wrapper.sh").write_text("정본 래퍼\n", encoding="utf-8")
    assert not m._statusline_check(tgt).startswith("⚠")


def test_target_side_common_lock_busy_skips_without_changes(env, monkeypatch, capsys):
    """44차: 대상 쪽 공통 잠금(<대상>/.claude/state/kit-merge.lock)을 다른 도구가 쥐고 있으면 전파하지 않음."""
    import subprocess as sp
    m, tgt, run = env
    lock = tgt / ".claude" / "state" / "kit-merge.lock"
    holder = sp.Popen([sys.executable, "-c", (
        "import sys, time, importlib.util\n"
        "s = importlib.util.spec_from_file_location('pl', sys.argv[1]); pl = importlib.util.module_from_spec(s)\n"
        "s.loader.exec_module(pl)\n"
        "st, fd = pl.lock_state(sys.argv[2]); print(st, flush=True); time.sleep(30)\n"),
        str(_P.parent / "lib" / "proc_lock.py"), str(lock)], stdout=sp.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "acquired"
        assert run("--apply") == 2
        assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
        assert "공통 잠금" in capsys.readouterr().out
    finally:
        holder.kill()
        holder.wait()


# ---- R375 45차 검토 P0: 커밋 스냅샷 전파 · 복구 원장 단계 기록 ----


def test_non_git_kit_without_explicit_contract_holds_all_writes(env, monkeypatch, capsys):
    m, tgt, run = env
    monkeypatch.delenv("KIT_MERGE_WORKTREE", raising=False)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert "스냅샷" in capsys.readouterr().err


def test_concurrent_worktree_edit_with_same_head_still_propagates_committed_blob(env, monkeypatch):
    """45차 P0: HEAD 가 그대로인 동시 편집을 종전(작업 트리 읽기)은 놓쳤다 → 스냅샷 고정 뒤 작업 트리가 바뀌어도 커밋 판만."""
    m, tgt, run = env
    _git_kit(m, m.KIT)
    real_load = m._Snap.load

    def load_then_edit():
        s = real_load()
        (m.KIT / REL).write_text("스냅샷 뒤 동시 편집\n", encoding="utf-8")
        return s
    monkeypatch.setattr(m._Snap, "load", staticmethod(load_then_edit))
    run("--apply")
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_crash_right_after_move_is_found_next_run(env, monkeypatch, capsys):
    """이동 직후 중단(기록 전 crash) → 이동 전 intent 기록 덕에 다음 실행이 «복구 필요» 로 발견 · 원본 보존 · 자동 복구 X."""
    m, tgt, run = env
    real_read = Path.read_bytes

    class Crash(BaseException):
        pass

    def read_bytes(self):
        if ".kit-merge-aside" in self.name:
            raise Crash()
        return real_read(self)
    monkeypatch.setattr(Path, "read_bytes", read_bytes)
    import pytest as _pt
    with _pt.raises(Crash):
        run("--apply")
    monkeypatch.setattr(Path, "read_bytes", real_read)
    asides = list((tgt / ".claude" / "rules").glob(".*kit-merge-aside*"))
    assert len(asides) == 1 and asides[0].read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    capsys.readouterr()
    run("--apply")
    out = capsys.readouterr().out
    assert "복구 필요" in out and str(asides[0]) in out
    assert asides[0].exists()                                      # 자동 삭제·복구 X


def test_recovery_log_write_failure_holds_before_move(env, monkeypatch):
    m, tgt, run = env
    monkeypatch.setattr(m, "_recovery_append", lambda lp, rec: False)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"
    assert not list((tgt / ".claude" / "rules").glob(".*kit-merge-aside*"))


def test_hardlink_unsupported_checked_before_move(env, monkeypatch):
    """하드 링크 미지원이면 이동 전에 보류 — 대상 파일이 잠시라도 사라지지 않음."""
    m, tgt, run = env
    monkeypatch.setattr(m, "_hardlink_ok", lambda folder: False)
    moved = []
    real_replace = m.os.replace
    monkeypatch.setattr(m.os, "replace", lambda a, b: moved.append(a) or real_replace(a, b))
    assert run("--apply") == 2
    assert not [a for a in moved if str(a) == str(tgt / REL)]
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_corrupt_recovery_log_and_orphan_aside_are_reported(env, capsys):
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-recovery.jsonl").write_text('{"stage": "intent"\n깨진 줄\n', encoding="utf-8")
    orphan = tgt / ".claude" / "rules" / ".a.md.kit-merge-aside.123.abcdef012345"
    orphan.write_text("원장에 없는 원본\n", encoding="utf-8")
    run("--apply")
    out = capsys.readouterr().out
    assert "손상 줄" in out and "잔존 aside" in out and orphan.exists()


# ---- R375 46차 검토 P0: 스냅샷 일관성 · 설정류 공통 원인 · provenance/복구 · blob 읽기 상한 ----


def _settings_env(m, tgt, kit_hooks, tgt_cfg=None):
    (m.KIT / ".claude").mkdir(parents=True, exist_ok=True)
    (m.KIT / ".claude" / "settings.json").write_text(json.dumps({"hooks": kit_hooks}), encoding="utf-8")
    (tgt / ".claude" / "settings.json").write_text(json.dumps(tgt_cfg or {"hooks": {}}), encoding="utf-8")


def _run_args(m, monkeypatch, tgt, *args):
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), *args])
    return m.main()


def _hook(cmd):
    return [{"matcher": "", "hooks": [{"type": "command", "command": cmd}]}]


def test_snapshot_tree_read_with_fixed_sha_even_if_head_moves(env, monkeypatch):
    """46차 P0: rev-parse HEAD 와 ls-tree HEAD 사이 HEAD 이동 → 종전은 기록 SHA(A) 와 다른 커밋(B) 의 트리를 전파."""
    import subprocess as sp
    m, tgt, run = env
    _git_kit(m, m.KIT)
    sha_a = sp.run(["git", "-C", str(m.KIT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    real = sp.run
    moved = {"done": False}

    def hooked(args, *a, **k):
        r = real(args, *a, **k)
        if (not moved["done"] and isinstance(args, list) and "rev-parse" in args
                and any(x.startswith("HEAD") for x in args) and "--show-toplevel" not in args and "--git-dir" not in args):
            moved["done"] = True                                   # HEAD 조회 직후 다른 세션이 커밋
            (m.KIT / REL).write_text("그 사이 커밋된 B 판\n", encoding="utf-8")
            real(["git", "-C", str(m.KIT), "commit", "-qam", "B"], capture_output=True)
        return r
    monkeypatch.setattr(m.subprocess, "run", hooked)
    run("--apply")
    monkeypatch.setattr(m.subprocess, "run", real)
    assert moved["done"]
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"          # 기록한 SHA(A) 의 판
    prov = json.loads((tgt / ".claude" / "state" / "kit-merge-provenance.json").read_text(encoding="utf-8"))
    assert prov["head"] == sha_a


def test_locally_deleted_committed_file_still_propagates(env):
    """46차 P0: 열거가 작업 트리 rglob 이라 커밋된 파일을 로컬에서 지우면 전파에서 빠졌다 → 커밋 트리 목록 기준."""
    m, tgt, run = env
    _git_kit(m, m.KIT)
    (m.KIT / REL).unlink()
    assert run("--apply") == 0
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_symlink_blob_is_held_not_copied(env, monkeypatch, capsys):
    """46차 정책: 링크 blob(120000) 은 core.symlinks=false 체크아웃에서 링크 대상 문자열 파일로 보여 종전엔 그 문자열을 복사."""
    import subprocess as sp
    m, tgt, run = env
    _git_kit(m, m.KIT)
    lrel = ".claude/rules/l.md"
    blob = sp.run(["git", "-C", str(m.KIT), "hash-object", "-w", "--stdin"], input=b"a.md",
                  capture_output=True).stdout.decode().strip()
    sp.run(["git", "-C", str(m.KIT), "update-index", "--add", "--cacheinfo", f"120000,{blob},{lrel}"], check=True)
    sp.run(["git", "-C", str(m.KIT), "commit", "-qm", "링크"], check=True, capture_output=True)
    (m.KIT / lrel).write_text("a.md", encoding="utf-8")         # 링크 미지원 체크아웃 모양
    rc = _run_args(m, monkeypatch, tgt, "--only", lrel, "--apply")
    assert not (tgt / lrel).exists()
    assert rc != 0


def test_corrupt_git_dir_is_not_treated_as_non_repo(env, capsys):
    """46차 P0: rev-parse 실패 = 비저장소로 보던 것 → .git 이 있는데 실패(손상·권한) 면 KIT_MERGE_WORKTREE=1 이어도 보류."""
    m, tgt, run = env
    (m.KIT / ".git").write_text("gitdir: 없는-경로\n", encoding="utf-8")
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_settings_only_pinned_is_not_reported_as_success(env, monkeypatch):
    """46차 P0: --only settings 단독은 무조건 return 0 이었고 고정 목록도 보지 않고 write_text 로 덮었다."""
    m, tgt, run = env
    _settings_env(m, tgt, {"Stop": _hook("python a.py")})
    before = (tgt / ".claude" / "settings.json").read_bytes()
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(".claude/settings.json\n", encoding="utf-8")
    rc = _run_args(m, monkeypatch, tgt, "--only", ".claude/settings.json", "--apply")
    assert rc == 1
    assert (tgt / ".claude" / "settings.json").read_bytes() == before


def test_settings_concurrent_edit_is_not_clobbered(env, monkeypatch):
    """46차 P0: settings 병합 결과를 읽은 판 확인 없이 write_text → 그 사이 사용자 편집을 덮었다."""
    m, tgt, run = env
    _settings_env(m, tgt, {"Stop": _hook("python a.py")})
    sp_ = tgt / ".claude" / "settings.json"
    real = m.merge_settings

    def merge_then_user_edits(kit, t, report):
        out = real(kit, t, report)
        sp_.write_text(json.dumps({"hooks": {}, "사용자": "그 사이 편집"}), encoding="utf-8")
        return out
    monkeypatch.setattr(m, "merge_settings", merge_then_user_edits)
    rc = _run_args(m, monkeypatch, tgt, "--only", ".claude/settings.json", "--apply")
    assert json.loads(sp_.read_text(encoding="utf-8")).get("사용자") == "그 사이 편집"
    assert rc != 0


def test_uncommitted_kit_settings_change_is_not_propagated(env, monkeypatch):
    """46차 P0 공통 원인: settings 는 KIT 작업 트리를 직접 읽어 미커밋 hook 이 대상에 들어갔다 → 같은 스냅샷."""
    m, tgt, run = env
    _settings_env(m, tgt, {"Stop": _hook("python committed.py")})
    _git_kit(m, m.KIT)
    (m.KIT / ".claude" / "settings.json").write_text(
        json.dumps({"hooks": {"Stop": _hook("python committed.py") + _hook("python uncommitted.py")}}), encoding="utf-8")
    _run_args(m, monkeypatch, tgt, "--apply")
    txt = (tgt / ".claude" / "settings.json").read_text(encoding="utf-8")
    assert "committed.py" in txt and "uncommitted.py" not in txt


def test_provenance_write_failure_is_rc2(env, monkeypatch):
    m, tgt, run = env
    monkeypatch.setattr(m, "_atomic_json", lambda path, obj, **k: False, raising=False)
    real_wt = Path.write_text

    def wt(self, *a, **k):
        if self.name == "kit-merge-provenance.json":
            raise OSError(28, "디스크 공간 없음")
        return real_wt(self, *a, **k)
    monkeypatch.setattr(Path, "write_text", wt)
    assert run("--apply") == 2


def test_root_level_aside_and_ledger_access_failure_reported(env, monkeypatch, capsys):
    """46차 P0: TREES 밖(루트 문서·settings) aside 를 못 찾았고 원장 접근 실패를 «없음» 으로 보았다."""
    m, tgt, run = env
    orphan = tgt / ".CLAUDE.md.kit-merge-aside.77.abcdef012345"
    orphan.write_text("루트 문서 원본\n", encoding="utf-8")
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    lp.write_text("", encoding="utf-8")
    real_lstat = m.os.lstat

    def lstat(p, *a, **k):
        if str(p) == str(lp):
            raise PermissionError(13, "접근 거부")
        return real_lstat(p, *a, **k)
    monkeypatch.setattr(m.os, "lstat", lstat)
    rc = run("--apply")
    out = capsys.readouterr().out
    assert str(orphan) in out and "UNKNOWN" in out
    # 49차: 원장에 접근할 수 없으면 이동 전 의도를 기록할 수 없어 이동 자체를 보류 (rc 2 · 원본 그대로)
    assert rc == 2 and orphan.exists()
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_blob_size_cap_holds_file(env, monkeypatch):
    m, tgt, run = env
    _git_kit(m, m.KIT)
    monkeypatch.setattr(m, "_BLOB_MAX", 3, raising=False)
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def _fake_catfile(monkeypatch, m, code):
    real_popen = m.subprocess.Popen

    def fake(args, *a, **k):
        if "cat-file" in args:
            return real_popen([sys.executable, "-c", code], *a, **k)
        return real_popen(args, *a, **k)
    monkeypatch.setattr(m.subprocess, "Popen", fake)


def test_blob_read_timeout_does_not_hang(env, monkeypatch):
    """46차 P0: cat-file 응답 대기 시간 제한 없음 → git 이 멈추면 전파 전체가 멈춤. 시간 초과 = 자식 종료·보류."""
    import threading
    m, tgt, run = env
    _git_kit(m, m.KIT)
    monkeypatch.setattr(m, "_BLOB_TIMEOUT", 1.0, raising=False)
    _fake_catfile(monkeypatch, m, "import sys,time; sys.stdin.readline(); time.sleep(120)")
    box = {}
    th = threading.Thread(target=lambda: box.setdefault("rc", run("--apply")), daemon=True)
    th.start()
    th.join(40)
    assert not th.is_alive(), "blob 응답 대기에서 멈춤"
    assert box["rc"] == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_blob_response_with_wrong_sha_is_rejected(env, monkeypatch):
    m, tgt, run = env
    _git_kit(m, m.KIT)
    _fake_catfile(monkeypatch, m,
                  "import sys; sys.stdin.readline(); sys.stdout.buffer.write(b'0'*40 + b' blob 5\\nevil!\\n'); sys.stdout.flush(); sys.stdin.readline()")
    assert run("--apply") == 2
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


def test_done_record_failure_is_reported_not_success(env, monkeypatch, capsys):
    m, tgt, run = env
    real = m._recovery_append
    monkeypatch.setattr(m, "_recovery_append", lambda lp, rec: False if rec.get("stage") == "done" else real(lp, rec))
    rc = run("--apply")
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"            # 교체는 끝남
    assert rc == 1 and "기록 실패" in capsys.readouterr().out


def test_write_through_junction_outside_target_is_held(env, monkeypatch):
    """46차 경로 경계: 대상 안 폴더가 정션·링크로 대상 밖을 가리키면 그 밖에 쓰지 않음."""
    import shutil as sh
    import subprocess as sp
    m, tgt, run = env
    outside = tgt.parent / "outside_rules"
    sh.move(str(tgt / ".claude" / "rules"), str(outside))
    try:
        os.symlink(outside, tgt / ".claude" / "rules", target_is_directory=True)
    except (OSError, NotImplementedError):
        r = sp.run(["cmd", "/c", "mklink", "/J", str(tgt / ".claude" / "rules"), str(outside)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("링크·정션 생성 불가")
    assert run("--apply") == 2
    assert (outside / "a.md").read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"


@pytest.fixture
def sl_kit(tmp_path, monkeypatch):
    """R375 48차 P1: 실제 렌더 fixture — 렌더 의존 파일(_render_deps · 동적 탐색)을 실제 kit 커밋 판으로 격리 저장소에 복사·커밋.
    종전 시험은 가짜 JSON 을 .py 에 쓰고 design-gate 가 없는 상태라 «특정 오류 문구가 없다» 만 확인해 성공 렌더를 검증하지 못했다."""
    import io
    import subprocess as sp
    import tarfile
    real = _load()
    kit = tmp_path / "slkit"
    # 판과 무관한 고정 자료: 추적 중인 .claude/scripts·design-baseline 의 현재 판 (이번 변경까지 포함 · 줄끝 LF 로 정규화)
    ls = sp.run(["git", "-C", str(real.KIT), "ls-files", "-z", ".claude/scripts", ".claude/design-baseline"],
                capture_output=True).stdout
    if not ls:
        pytest.skip("kit 추적 파일 목록 불가")
    for rel in ls.decode("utf-8").split("\0"):
        src = real.KIT / rel
        if rel and src.is_file():
            dst = kit / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(src.read_bytes().replace(b"\r\n", b"\n"))
    _git_kit(real, kit)
    m = _load()
    monkeypatch.setattr(m, "KIT", kit)
    m._SL_KIT.clear()
    getattr(m, "_SL_DEPS", {}).clear()
    m._SNAP_CUR = m._Snap.load()
    yield m, kit
    m._SNAP_CUR.close()
    m._SNAP_CUR = None


def _crlf(p: Path):
    p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))


def test_statusline_real_render_lf_and_crlf_checkout_both_pass(sl_kit):
    """46차 후속·48차 P1: LF blob 과 CRLF 체크아웃(줄끝만 다름)은 같은 판 — 실제 렌더가 승인 기준선 11줄과 같아야 성공."""
    m, kit = sl_kit
    ok, msg = m._kit_statusline_verdict()
    assert ok is True and "11줄" in msg, msg
    for r in (".claude/scripts/statusline_context.py", ".claude/design-baseline/statusline.json", ".claude/scripts/design-gate.py"):
        _crlf(kit / r)
    m._SL_KIT.clear()
    ok, msg = m._kit_statusline_verdict()
    assert ok is True, msg


def test_statusline_worktree_code_is_never_executed(sl_kit):
    """48·49차 P0: 작업 트리 design-gate.py·statusline_context.py 를 실행했다 → 승인 커밋 스냅샷을 격리 폴더에 풀어 그곳에서만 렌더.
    작업 트리를 깨뜨려도(커밋 안 됨) 판정은 커밋 판 기준 그대로 · 크기·수정 시각을 되돌려도 영향 없음."""
    m, kit = sl_kit
    for n in ("design-gate.py", "statusline_context.py"):
        f = kit / ".claude" / "scripts" / n
        st = f.stat()
        f.write_bytes(b"raise SystemExit(9)\n" + b"#" * max(0, st.st_size - 20))
        os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns))             # 같은 크기·수정 시각으로 복원한 바이트 변경
    ok, msg = m._kit_statusline_verdict()
    assert ok is True and "격리 렌더" in msg, msg


def test_statusline_new_snapshot_rerenders_committed_change(sl_kit):
    """49차 P0: 캐시는 스냅샷 SHA 별 — 새 커밋(내용 변경)이 오면 다시 렌더해 그 커밋 판으로 판정."""
    import subprocess as sp
    m, kit = sl_kit
    assert m._kit_statusline_verdict()[0] is True
    bl = kit / ".claude" / "design-baseline" / "statusline.json"
    d = json.loads(bl.read_text(encoding="utf-8"))
    d["rows"] = int(d.get("rows", 11)) + 1                            # 승인 기준선을 바꾼 커밋
    bl.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    sp.run(["git", "-C", str(kit), "commit", "-qam", "기준선 변경"], check=True, capture_output=True)
    m._SNAP_CUR.close()
    m._SNAP_CUR = m._Snap.load()
    ok, msg = m._kit_statusline_verdict()
    assert ok is False and "줄 수" in msg, msg


def test_statusline_snapshot_extract_failure_is_unknown(sl_kit, monkeypatch):
    m, kit = sl_kit
    real = m.subprocess.Popen

    def fail_archive(args, *a, **k):
        if isinstance(args, list) and "archive" in args:
            return real(["git", "-C", str(kit), "archive", "--format=tar", "없는-ref"], *a, **k)
        return real(args, *a, **k)
    monkeypatch.setattr(m.subprocess, "Popen", fail_archive)
    ok, msg = m._kit_statusline_verdict()
    assert ok is None and "UNKNOWN" in msg


def test_statusline_render_isolates_project_dir_env(sl_kit, monkeypatch, tmp_path):
    """49차 P0: design-gate 는 CLAUDE_PROJECT_DIR 를 먼저 봐 실제 kit 작업 트리를 렌더할 수 있었다 → 렌더 중 격리 폴더로 · 끝나면 복원."""
    m, kit = sl_kit
    bad = tmp_path / "bad-root"
    (bad / ".claude" / "scripts").mkdir(parents=True)
    (bad / ".claude" / "scripts" / "statusline_context.py").write_text("raise SystemExit(7)\n", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(bad))
    ok, msg = m._kit_statusline_verdict()
    assert ok is True, msg
    assert os.environ["CLAUDE_PROJECT_DIR"] == str(bad)


def test_statusline_wrapper_compare_crlf_same_changed_differs(sl_kit, tmp_path):
    """48차 P1: 대상 래퍼 비교 — 줄끝만 다르면 같음 · 내용이 다르면 «다름» · 읽기 실패면 UNKNOWN."""
    m, kit = sl_kit
    tgt = tmp_path / "sltgt"
    sd = tgt / ".claude" / "scripts"
    sd.mkdir(parents=True)
    for n in ("statusline_context.py", "statusline-wrapper.sh"):
        (sd / n).write_bytes((kit / ".claude" / "scripts" / n).read_bytes())
    (tgt / ".claude" / "settings.json").write_text(json.dumps(
        {"statusLine": {"type": "command", "command": "bash $CLAUDE_PROJECT_DIR/.claude/scripts/statusline-wrapper.sh"}}),
        encoding="utf-8")
    _crlf(sd / "statusline-wrapper.sh")
    assert "래퍼가 kit 정본과 다름" not in m._statusline_check(tgt)
    (sd / "statusline-wrapper.sh").write_bytes(b"echo other\n")
    assert "래퍼가 kit 정본과 다름" in m._statusline_check(tgt)


def test_statusline_cache_hit_spawns_no_git(sl_kit, monkeypatch):
    """48차 P1 비용: 종전은 캐시 확인 전마다 git rev-parse(최대 30초)·전체 해시 → 키 = 스냅샷 SHA + 크기·수정 시각 (프로세스 호출 0)."""
    m, kit = sl_kit
    first = m._kit_statusline_verdict()
    calls = []
    real = m.subprocess.run
    monkeypatch.setattr(m.subprocess, "run", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert m._kit_statusline_verdict() == first and calls == []


# ---- R375 47차 검토 P0: 경로 경계 공통 계약 · 증거 정확성 ----


def _junction(link: Path, real: Path):
    import subprocess as sp
    try:
        os.symlink(real, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        r = sp.run(["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True)
        if r.returncode != 0:
            pytest.skip("링크·정션 생성 불가")


def _prov(tgt):
    return json.loads((tgt / ".claude" / "state" / "kit-merge-provenance.json").read_text(encoding="utf-8"))


def test_parent_swapped_to_junction_after_first_check_is_held(env, monkeypatch):
    """47차 P0: 경로 검사를 캐시한 뒤 교체 직전 재검증이 없어, 첫 검사 뒤 부모 폴더가 대상 밖 정션으로 바뀌면 밖에 썼다."""
    import shutil as sh
    m, tgt, run = env
    outside = tgt.parent / "outside47"
    real_guard = m._pin_guard
    state = {"n": 0}

    def guard_then_swap(target, rel):
        state["n"] += 1
        if state["n"] == 2:                                      # 교체 직전 guard 때 다른 프로세스가 부모를 바꿈
            sh.copytree(tgt / ".claude" / "rules", outside)
            sh.rmtree(tgt / ".claude" / "rules")
            _junction(tgt / ".claude" / "rules", outside)
        return real_guard(target, rel)
    monkeypatch.setattr(m, "_pin_guard", guard_then_swap)
    rc = run("--apply")
    assert state["n"] >= 2
    assert rc == 2
    assert [p.name for p in outside.iterdir() if "kit-merge-aside" in p.name] == []
    assert (outside / "a.md").read_text(encoding="utf-8") == "kit 옛 판 (대상이 되돌림)\n"   # 밖의 파일은 그대로


def test_settings_only_through_claude_junction_is_held(env, monkeypatch):
    """47차 P0: derived(설정류) 쓰기에는 경로 경계 검사 자체가 없어 .claude 가 정션이면 밖의 settings 를 고쳤다."""
    import shutil as sh
    m, tgt, run = env
    _settings_env(m, tgt, {"Stop": _hook("python a.py")})
    outside = tgt.parent / "outside_claude"
    sh.copytree(tgt / ".claude", outside)
    sh.rmtree(tgt / ".claude")
    _junction(tgt / ".claude", outside)
    before = (outside / "settings.json").read_bytes()
    rc = _run_args(m, monkeypatch, tgt, "--only", ".claude/settings.json", "--apply")
    assert (outside / "settings.json").read_bytes() == before
    assert rc == 2


def test_state_junction_gets_no_provenance_or_recovery_outside(env):
    """47차 P0: provenance·복구 원장 경로도 승인된 루트 안이어야 — state 가 정션이면 밖에 쓰지 않음."""
    import shutil as sh
    m, tgt, run = env
    outside = tgt.parent / "outside_state"
    sh.copytree(tgt / ".claude" / "state", outside)
    sh.rmtree(tgt / ".claude" / "state")
    _junction(tgt / ".claude" / "state", outside)
    rc = run("--apply")
    assert rc == 2
    assert not (outside / "kit-merge-provenance.json").exists()
    assert not (outside / "kit-merge-recovery.jsonl").exists()


def test_memory_profile_uses_separate_approved_root(env, monkeypatch, tmp_path):
    """47차: 메모리 프로필은 대상 밖(프로젝트 메모리 폴더) = 별도 승인 루트로 검사 — 대상 루트 기준이면 늘 보류됐을 것."""
    m, tgt, run = env
    prof = m.KIT / "setup" / "templates" / "user_style_profile.md"
    prof.parent.mkdir(parents=True, exist_ok=True)
    prof.write_text("스타일\n", encoding="utf-8")
    mem = tmp_path / "home-mem" / "memory"
    monkeypatch.setattr(m, "proj_memory_dir", lambda t: mem)
    _run_args(m, monkeypatch, tgt, "--apply")
    assert (mem / "user_style_profile.md").read_text(encoding="utf-8") == "스타일\n"
    assert _prov(tgt)["files"]["memory:user_style_profile.md"]["match"] is True


def test_record_all_pinned_is_all_held_not_complete(env):
    m, tgt, run = env
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
    assert run("--apply") == 1
    pv = _prov(tgt)
    assert pv["status"] == "all-held" and pv["complete"] is False and pv["rc"] == 1


def test_record_mismatch_is_failed_not_complete(env, monkeypatch):
    m, tgt, run = env
    real = m._write_atomic

    def corrupt(dst, data=None, **k):
        return real(dst, data=(data + b"!") if data is not None else None, **k)
    monkeypatch.setattr(m, "_write_atomic", corrupt)
    assert run("--apply") == 2
    pv = _prov(tgt)
    assert pv["status"] == "failed" and pv["complete"] is False and pv["verification"]["mismatch"] == [REL]


def test_record_recovery_unknown_is_partial(env):
    m, tgt, run = env
    (tgt / ".claude" / "rules" / ".x.md.kit-merge-aside.9.abcdef012345").write_text("남은 원본\n", encoding="utf-8")
    assert run("--apply") == 1
    pv = _prov(tgt)
    assert pv["status"] == "partial" and pv["complete"] is False and pv["verification"]["recovery_pending"] == 1


def test_rerun_with_nothing_written_replaces_previous_success_record(env):
    """47차 P0: provenance 가 비면 기록을 안 써 이전 실행의 성공 기록이 «현재» 로 남았다."""
    m, tgt, run = env
    assert run("--apply") == 0
    first = _prov(tgt)
    assert first["status"] == "complete"
    (tgt / ".claude" / "state" / "kit-merge-pin.txt").write_text(REL + "\n", encoding="utf-8")
    run("--apply")
    second = _prov(tgt)
    assert second["run_id"] != first["run_id"] and second["status"] == "all-held"


def test_provenance_temp_name_is_exclusive(env):
    """47차 P0: PID 고정 임시 이름 → 같은 PID 의 남은 임시 파일·동시 실행 파일을 덮어 provenance 로 바꿨다."""
    m, tgt, run = env
    stale = tgt / ".claude" / "state" / f".kit-merge-provenance.json.{os.getpid()}.tmp"
    stale.write_text("다른 실행의 임시 파일\n", encoding="utf-8")
    assert run("--apply") == 0
    assert stale.read_text(encoding="utf-8") == "다른 실행의 임시 파일\n"



# ---- R375 49차 P0: 원장 leaf 링크 · 승인 루트 교체 · 임시 이름 충돌 · 부모 교체 · fsync 실패 ----


def test_recovery_ledger_leaf_link_is_not_followed(env, tmp_path):
    m, tgt, run = env
    outside = tmp_path / "outside-ledger.jsonl"
    outside.write_text("", encoding="utf-8")
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    try:
        os.symlink(outside, lp)
    except (OSError, NotImplementedError):
        pytest.skip("파일 링크 생성 불가")
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    assert outside.read_text(encoding="utf-8") == ""


def test_approved_root_swapped_during_run_is_rejected(env, tmp_path):
    import shutil as sh
    m, tgt, run = env
    m._ROOT_FIX.clear()
    assert m._within(tgt / ".claude" / "rules", tgt) is True          # 처음 본 루트 신원 고정
    moved = tmp_path / "tgt-real"
    sh.move(str(tgt), str(moved))
    _junction(tgt, moved)                                             # 같은 이름 루트를 다른 위치로 교체
    assert m._within(tgt / ".claude" / "rules", tgt) is False


def test_atomic_json_name_collision_keeps_foreign_temp(tmp_path, monkeypatch):
    """49차 P0: 배타 생성 실패 뒤 tmp.unlink 가 다른 실행의 임시 파일을 지울 수 있었다 → 내가 만든 임시 파일만 정리."""
    import uuid as _u
    m = _load()
    target = tmp_path / "rec.json"

    class Fixed:
        hex = "c" * 32
    monkeypatch.setattr(_u, "uuid4", lambda: Fixed())
    foreign = target.with_name(f".{target.name}.{os.getpid()}.{'c' * 12}.tmp")
    foreign.write_text("다른 실행\n", encoding="utf-8")
    assert m._atomic_json(target, {"a": 1}) is False
    assert foreign.read_text(encoding="utf-8") == "다른 실행\n"


def test_atomic_json_parent_swapped_before_replace_is_rejected(tmp_path, monkeypatch):
    import shutil as sh
    m = _load()
    state = tmp_path / "t" / ".claude" / "state"
    state.mkdir(parents=True)
    outside = tmp_path / "outside-state"
    real_stat = m.os.stat
    seen = {"n": 0}

    def stat_swap(p, *a, **k):
        if os.path.normcase(str(p)) == os.path.normcase(str(state)):
            seen["n"] += 1
            if seen["n"] == 2:                                   # 임시 파일을 닫은 뒤 · 교체 직전 확인 순간에 부모를 정션으로 교체
                sh.move(str(state), str(outside))
                _junction(state, outside)
        return real_stat(p, *a, **k)
    monkeypatch.setattr(m.os, "stat", stat_swap)
    assert m._atomic_json(state / "p.json", {"a": 1}, root=tmp_path / "t") is False
    assert not (outside / "p.json").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX 폴더 fsync 계약 (Windows 는 폴더 fsync 미지원)")
def test_atomic_json_dir_fsync_failure_is_not_durable_success(tmp_path, monkeypatch):
    m = _load()
    real_open = m.os.open

    def open_dir_fail(path, flags, *a):
        if os.path.isdir(path):
            raise OSError(5, "폴더 fsync 불가")
        return real_open(path, flags, *a)
    monkeypatch.setattr(m.os, "open", open_dir_fail)
    assert m._atomic_json(tmp_path / "p.json", {"a": 1}) is False


def test_record_kit_uncommitted_only_is_no_change_not_all_held(env, monkeypatch):
    """49차: kit 쪽 미커밋 보류만 있으면 대상 기준 «변경 없음» — 종전엔 4곳 모두 all-held 로 기록됐다(실측)."""
    m, tgt, run = env
    _git_kit(m, m.KIT)
    (tgt / REL).write_text("kit 새 판\n", encoding="utf-8")            # 대상 = 커밋 판 (쓸 것 없음)
    (m.KIT / ".claude" / "rules" / "new.md").write_text("미추적\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["merge-to-target.py", str(tgt), "--only", REL, "--only", ".claude/rules/new.md", "--apply"])
    m.main()
    pv = _prov(tgt)
    assert pv["status"] == "no-change" and pv["kit_uncommitted"] == 1


def test_gitignored_kit_files_are_not_listed_as_uncommitted(env, monkeypatch, capsys):
    """01-01: .gitignore 로 제외한 파일(실측 19개)이 전파마다 «kit 미커밋» 으로 떠 진짜 미커밋 파일이 묻혔다."""
    m, tgt, _ = env
    _git_kit(m, m.KIT)
    (m.KIT / ".gitignore").write_text(".claude/rules/제외/\n", encoding="utf-8")
    (m.KIT / ".claude/rules/제외").mkdir()
    (m.KIT / ".claude/rules/제외/a.md").write_text("받은 것\n", encoding="utf-8")
    (m.KIT / ".claude/rules/new.md").write_text("미추적\n", encoding="utf-8")
    _run_args(m, monkeypatch, tgt)
    held = [ln for ln in capsys.readouterr().out.splitlines() if "보류(kit 미커밋" in ln]
    assert len(held) == 1 and "1개: .claude/rules/new.md" in held[0] and "제외" not in held[0], held



# ---- R375 50차 P0: 공통 임시 파일 소유권 · 복구 원장 하드 링크·짧은 쓰기 · 상태줄 추출 상한·자식 격리 ----


def test_own_unlink_keeps_replacement_file(tmp_path):
    """50차 P0: 정리 때 그 경로의 파일이 내가 만든 것과 다르면(부모 교체·다른 실행이 같은 이름 생성) 지우지 않음."""
    m = _load()
    f = tmp_path / ".x.tmp"
    m._own_create(f, b"mine")
    f.unlink()
    f.write_bytes(b"other")                                       # 같은 이름의 다른 파일
    m._own_unlink(f)
    assert f.read_bytes() == b"other"


def test_write_atomic_does_not_touch_old_fixed_pid_temp(env):
    """50차 P0: 종전 임시 이름이 PID 고정이라 같은 PID 의 다른 실행 임시 파일을 덮고 지웠다."""
    m, tgt, run = env
    fixed = tgt / ".claude" / "rules" / f".a.md.kit-merge.{os.getpid()}.tmp"
    fixed.write_text("다른 실행의 임시 파일\n", encoding="utf-8")
    assert run("--apply") == 0
    assert fixed.read_text(encoding="utf-8") == "다른 실행의 임시 파일\n"
    assert (tgt / REL).read_text(encoding="utf-8") == "kit 새 판\n"


def test_recovery_ledger_hardlink_is_rejected(env, tmp_path):
    """50차 P0: 일반 파일 하드 링크는 lstat·fstat 신원이 같아 통과해 대상 밖 같은 inode 파일에 이어 썼다 → 링크 수 > 1 = 거부."""
    m, tgt, run = env
    outside = tmp_path / "outside-ledger.jsonl"
    outside.write_text("", encoding="utf-8")
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    try:
        os.link(outside, lp)
    except OSError:
        pytest.skip("하드 링크 미지원")
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    assert outside.read_text(encoding="utf-8") == ""


def test_recovery_ledger_short_write_is_failure(env, monkeypatch):
    m, tgt, run = env
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    monkeypatch.setattr(m.os, "write", lambda fd, b: 0)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False


def test_design_gate_compare_detects_item_count_difference():
    """50차: design-gate compare 의 zip 이 짧은 쪽에서 멈춰 항목 수 차이를 놓쳤다."""
    spec = importlib.util.spec_from_file_location("dg50", Path(_P).parent / "design-gate.py")
    dg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dg)
    item = {"label": "a", "bar": 1, "cha": 1, "right": "b", "rbar": 1}
    assert any("항목 수" in d for d in dg.compare({"rows": 2, "items": [item, item]}, {"rows": 2, "items": [item]}))


def test_statusline_extract_file_cap_is_unknown(sl_kit, monkeypatch):
    m, kit = sl_kit
    monkeypatch.setenv("KIT_SL_MAX_FILES", "3")
    ok, msg = m._kit_statusline_verdict()
    assert ok is None and "상한" in msg


def test_statusline_deadline_is_shared_and_unknown(sl_kit, monkeypatch):
    m, kit = sl_kit
    monkeypatch.setenv("KIT_SL_DEADLINE", "0.001")
    ok, msg = m._kit_statusline_verdict()
    assert ok is None and "UNKNOWN" in msg


def test_statusline_child_ignores_pythonpath_injection(sl_kit, monkeypatch, tmp_path):
    """50차 P0: 부모 exec_module 은 진정한 격리가 아님 → 자식(-E)·명시 환경 — 바깥 PYTHONPATH 의 가짜 모듈이 끼어들지 않음."""
    m, kit = sl_kit
    evil = tmp_path / "evil"
    evil.mkdir()
    (evil / "json.py").write_text("raise SystemExit(13)\n", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(evil))
    ok, msg = m._kit_statusline_verdict()
    assert ok is True, msg


def test_statusline_corrupt_committed_baseline_is_unknown(sl_kit):
    import subprocess as sp
    m, kit = sl_kit
    (kit / ".claude" / "design-baseline" / "statusline.json").write_text("{깨진", encoding="utf-8")
    sp.run(["git", "-C", str(kit), "commit", "-qam", "손상 기준선"], check=True, capture_output=True)
    m._SNAP_CUR.close()
    m._SNAP_CUR = m._Snap.load()
    ok, msg = m._kit_statusline_verdict()
    assert ok is None and "UNKNOWN" in msg


def test_statusline_concurrent_runs_isolated(sl_kit, tmp_path, monkeypatch):
    """동시 실행 — 서로 다른 격리 폴더 · 둘 다 같은 판정 · 임시 폴더 남지 않음."""
    import tempfile
    import threading
    m, kit = sl_kit
    m2 = _load()
    m2.KIT = kit
    m2._SNAP_CUR = m2._Snap.load()
    own = tmp_path / "t"                 # 이 시험만의 임시 폴더 — 공용 폴더를 세면 같은 순간 다른 일꾼이 만든 kit-sl-* 까지 셈 (12-28 게이트 27eb5374)
    own.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(own))
    made, real = [], tempfile.mkdtemp
    monkeypatch.setattr(tempfile, "mkdtemp", lambda *a, **k: made.append(real(*a, **k)) or made[-1])
    res = {}
    ths = [threading.Thread(target=lambda k=k, mm=mm: res.__setitem__(k, mm._kit_statusline_verdict()[0]))
           for k, mm in (("a", m), ("b", m2))]
    for th in ths:
        th.start()
    for th in ths:
        th.join(180)
    m2._SNAP_CUR.close()
    assert res == {"a": True, "b": True}
    mine = {d for d in made if Path(d).name.startswith("kit-sl-")}
    assert (len(mine), {str(Path(d).parent) for d in mine}, list(own.glob("kit-sl-*"))) == (2, {str(own)}, [])     # 서로 다른 폴더 2개를 실제로 쓰고 다 지움



# ---- R375 51차 P0/P1: 정리 경합 · 교체 직전 임시 파일 소유 · 원장 잠금·부분 행 · 상태줄 상한·손자 회수 ----


def test_own_unlink_swap_after_check_keeps_foreign_file(tmp_path, monkeypatch):
    """51차 P0: lstat 확인 직후 경로가 남의 파일로 바뀌면 종전 unlink 는 그 파일을 지웠다 → 격리 이름 이동 후 신원 재확인 · 되돌림."""
    m = _load()
    f = tmp_path / ".x.tmp"
    m._own_create(f, b"mine")
    real_lstat = os.lstat
    done = {"v": False}

    def racing_lstat(p, *a, **k):
        st = real_lstat(p, *a, **k)
        if not done["v"] and str(p) == str(f):
            done["v"] = True
            os.unlink(f)
            f.write_bytes(b"foreign")                     # 확인과 삭제 사이에 바뀜
        return st
    monkeypatch.setattr(m.os, "lstat", racing_lstat)
    m._own_unlink(f)
    monkeypatch.setattr(m.os, "lstat", real_lstat)
    assert f.read_bytes() == b"foreign"
    assert not list(tmp_path.glob("*kit-drop*"))


def test_write_atomic_tmp_swapped_before_replace_is_held(tmp_path):
    """51차 P0: 임시 파일을 만든 뒤 교체 직전에 다른 파일로 바꾸면 종전은 그 내용을 대상에 넣었다."""
    m = _load()
    dst = tmp_path / "a.txt"
    dst.write_bytes(b"old")

    def swap():
        for t in tmp_path.glob(".a.txt.kit-merge.*.tmp"):
            t.unlink()
            t.write_bytes(b"EVIL")
    with pytest.raises(m._TargetChanged):
        m._write_atomic(dst, data=b"new", guard=swap)
    assert dst.read_bytes() == b"old"


def test_atomic_json_tmp_swapped_is_not_installed(tmp_path, monkeypatch):
    m = _load()
    path = tmp_path / "rec.json"
    orig = m._own_create

    def create_then_swap(p, *a, **k):
        r = orig(p, *a, **k)
        Path(p).unlink()
        Path(p).write_text('{"evil": 1}', encoding="utf-8")
        return r
    monkeypatch.setattr(m, "_own_create", create_then_swap)
    assert m._atomic_json(path, {"ok": 1}) is False
    assert not path.exists()


def test_write_atomic_streams_src_without_read_bytes(tmp_path, monkeypatch):
    """51차 P1: 원본 전체 적재(src.read_bytes) 대신 청크 복사."""
    m = _load()
    src, dst = tmp_path / "src.bin", tmp_path / "dst.bin"
    payload = os.urandom(3 * 1024 * 1024 + 7)
    src.write_bytes(payload)
    real = Path.read_bytes

    def no_full_read(self):
        if self == src:
            raise AssertionError("원본 전체 적재")
        return real(self)
    monkeypatch.setattr(Path, "read_bytes", no_full_read)
    m._write_atomic(dst, src=src)
    monkeypatch.setattr(Path, "read_bytes", real)
    assert dst.read_bytes() == payload


@pytest.mark.skipif(os.name == "nt", reason="POSIX 권한 비트 전용")
def test_write_atomic_preserves_posix_mode(tmp_path):
    m = _load()
    dst = tmp_path / "run.sh"
    dst.write_bytes(b"old")
    os.chmod(dst, 0o755)
    m._write_atomic(dst, data=b"new")
    assert os.stat(dst).st_mode & 0o777 == 0o755


def _ledger(env):
    m, tgt, run = env
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    lp.write_text('{"stage": "intent", "dst": "a", "aside": "b"}\n', encoding="utf-8")
    return m, lp


def test_recovery_short_write_keeps_evidence_and_closes_partial_line(env, monkeypatch):
    """51차 → 53차 계약: 짧은 쓰기 뒤 실패해도 자동 절단하지 않는다(비협조 writer 증거 보존) · 부분 행은 줄바꿈으로 닫아
    다음 기록이 붙지 않게 · 기존 행 그대로 · 읽기 쪽은 손상 줄로 표시 · 다음 기록은 온전한 별도 행."""
    m, lp = _ledger(env)
    m._REC_WARN.clear()
    before = lp.read_bytes()
    real = os.write
    calls = {"n": 0}

    def half_then_stall(fd, b):
        calls["n"] += 1
        if calls["n"] == 1:
            return real(fd, bytes(b[: max(1, len(b) // 2)]))
        if calls["n"] == 2:
            return 0
        return real(fd, b)                                   # 닫는 줄바꿈
    monkeypatch.setattr(m.os, "write", half_then_stall)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    monkeypatch.setattr(m.os, "write", real)
    after = lp.read_bytes()
    assert after.startswith(before) and after.endswith(b"\n") and len(after) > len(before)
    assert any("자동 절단 안 함" in w and "줄바꿈으로 닫음" in w for w in m._REC_WARN)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "z", "aside": "w"}) is True
    lines = lp.read_bytes().decode("utf-8").splitlines()
    assert json.loads(lines[0]) and json.loads(lines[-1])["dst"] == "z"
    with pytest.raises(ValueError):
        json.loads(lines[1])                                  # 손상 행은 보존 (삭제 X)


def test_recovery_fsync_failure_keeps_complete_line(env, monkeypatch):
    """fsync 실패 = 내구성 불확실이라 False(호출부 보류) · 이미 쓴 완전한 행은 절단하지 않음."""
    m, lp = _ledger(env)
    before = lp.read_bytes()
    real = os.fsync
    calls = {"n": 0}

    def fail_first(fd):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(5, "fsync 실패 주입")
        return real(fd)
    monkeypatch.setattr(m.os, "fsync", fail_first)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    monkeypatch.setattr(m.os, "fsync", real)
    tail = lp.read_bytes()[len(before):].decode("utf-8")
    assert json.loads(tail)["dst"] == "x"


def test_recovery_fsync_failure_original_lines_intact(env, monkeypatch):
    """fsync 실패 뒤에도 원장의 기존 행은 한 바이트도 바뀌지 않음 (앞부분 보존 · 53차 자동 절단 금지 계약)."""
    m, lp = _ledger(env)
    before = lp.read_bytes()
    real = os.fsync
    calls = {"n": 0}

    def fail_first(fd):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError(5, "fsync 실패 주입")
        return real(fd)
    monkeypatch.setattr(m.os, "fsync", fail_first)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    monkeypatch.setattr(m.os, "fsync", real)
    assert lp.read_bytes()[:len(before)] == before


def test_recovery_lock_held_by_other_writer_refuses(env, monkeypatch):
    """51차 P0: 원장 공통 잠금을 다른 writer 가 쥐고 있으면 대기 상한 뒤 False (섞어 쓰지 않음)."""
    m, lp = _ledger(env)
    before = lp.read_bytes()
    pl = m._proc_lock()
    st, fd = pl.lock_state(Path(str(lp) + ".lock"))
    assert st == "acquired"
    monkeypatch.setenv("KIT_LEDGER_LOCK_WAIT", "0.2")
    try:
        assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    finally:
        pl.release(fd)
    assert lp.read_bytes() == before


def test_recovery_concurrent_appends_all_lines_valid(env):
    """동시 append 8 writer × 25 — 모든 줄이 완전한 JSON · 개수 정확."""
    import threading
    m, lp = _ledger(env)
    res = []

    def w(i):
        for j in range(25):
            res.append(m._recovery_append(lp, {"stage": "intent", "dst": f"d{i}-{j}", "aside": "y" * 200}))
    ths = [threading.Thread(target=w, args=(i,)) for i in range(8)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(120)
    lines = lp.read_text(encoding="utf-8").splitlines()
    assert all(res) and len(res) == 200
    assert len(lines) == 201 and all(json.loads(x) for x in lines)


def test_sl_limit_rejects_inf_nan_and_caps(monkeypatch):
    """51차 P1: «inf» 가 통과해 int 변환 예외·무한 deadline 이 가능했다."""
    m = _load()
    for bad in ("inf", "-inf", "nan", "1e400"):
        monkeypatch.setenv("KIT_SL_DEADLINE", bad)
        assert m._sl_limit("KIT_SL_DEADLINE", 120) == 120
    monkeypatch.setenv("KIT_SL_DEADLINE", "99999")
    assert m._sl_limit("KIT_SL_DEADLINE", 120, 3600) == 3600


def test_statusline_max_files_inf_is_not_crash(sl_kit, monkeypatch):
    m, kit = sl_kit
    monkeypatch.setenv("KIT_SL_MAX_FILES", "inf")
    ok, msg = m._kit_statusline_verdict()
    assert ok is True, msg


def test_statusline_entry_cap_counts_directories(sl_kit, monkeypatch):
    m, kit = sl_kit
    monkeypatch.setenv("KIT_SL_MAX_ENTRIES", "3")
    ok, msg = m._kit_statusline_verdict()
    assert ok is None and "항목 수" in msg


def test_run_tree_timeout_reaps_grandchild(tmp_path):
    """51차 P1: 시간 초과 때 직계 자식만 끝내면 손자(상태줄이 띄운 subprocess 등)가 남았다."""
    pytest.importorskip("psutil")
    import psutil
    import subprocess
    import time
    m = _load()
    pidf = tmp_path / "gc.pid"
    child = ("import subprocess,sys,time;"
             "p=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
             f"open(r'{pidf}','w').write(str(p.pid));time.sleep(60)")
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}
    with pytest.raises(subprocess.TimeoutExpired):
        m._run_tree([sys.executable, "-c", child], str(tmp_path), env, 3)
    gc = int(pidf.read_text())

    def alive():
        try:
            return psutil.Process(gc).status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False
    for _ in range(50):
        if not alive():
            break
        time.sleep(0.1)
    assert not alive()



# ---- R375 52차 P0/P1: 핸들 기반 삭제 · 원본 불변 · 외부 append 미절단 · 무출력 정지 deadline · 손자 회수 UNKNOWN ----


def _swap_on_first_lstat(m, monkeypatch, f, body=b"foreign"):
    real = os.lstat
    done = {"v": False}

    def racing(p, *a, **k):
        st = real(p, *a, **k)
        if not done["v"] and str(p) == str(f):
            done["v"] = True
            os.unlink(f)
            f.write_bytes(body)
        return st
    monkeypatch.setattr(m.os, "lstat", racing)
    return real


@pytest.mark.skipif(os.name != "nt", reason="Windows 핸들 기반 삭제")
def test_own_unlink_windows_never_moves_foreign_file(tmp_path, monkeypatch):
    """52차 P0: 격리 이름 이동 방식은 남의 파일을 잠시 옮겼다 → Windows 는 핸들 신원 확인 삭제라 이동 자체가 없음."""
    m = _load()
    f = tmp_path / ".x.tmp"
    m._own_create(f, b"mine")
    real = _swap_on_first_lstat(m, monkeypatch, f)
    monkeypatch.setattr(m.os, "rename", lambda *a, **k: (_ for _ in ()).throw(AssertionError("이동 발생")))
    m._own_unlink(f)
    monkeypatch.setattr(m.os, "lstat", real)
    assert f.read_bytes() == b"foreign" and not list(tmp_path.glob("*kit-drop*"))


@pytest.mark.skipif(os.name != "nt", reason="Windows 핸들 기반 삭제")
def test_win_delete_if_ident_matches_python_stat(tmp_path):
    """실측 결함 회귀: 32비트 볼륨 일련번호로 비교하면 내 파일도 불일치로 보여 임시 파일이 남았다 → FileIdInfo."""
    m = _load()
    f = tmp_path / ".y.tmp"
    ident = m._own_create(f, b"x")
    strong = m._OWNED_FID.get(str(f))
    assert strong is not None                                                       # 만들 때 핸들의 강한 신원을 기록
    assert m._win_delete_if_ident(f, (ident[0], ident[1] + 1)) is False and f.exists()
    assert m._win_delete_if_ident(f, ident, (strong[0] ^ (1 << 40), strong[1])) is False and f.exists()   # 강한 신원 상위 비트 다름
    assert m._win_delete_if_ident(f, ident, strong) is True and not f.exists()
    # 12-05 2d347bf2 리뷰: Python 3.11 은 st_dev = 하위 32비트 — 강한 신원이 있으면 그것으로 지우고, 없으면 «모호» = 보존
    g = tmp_path / ".w.tmp"
    gi = m._own_create(g, b"x")
    low = (gi[0] & 0xFFFFFFFF, gi[1])
    assert m._win_delete_if_ident(g, low, None) in (None, True)                    # 3.12+ 는 gi[0] 가 64비트라 low≠gi → 모호(None)
    if g.exists():
        assert m._win_delete_if_ident(g, low, m._OWNED_FID[str(g)]) is True and not g.exists()


def test_fid_match_low32_collision_is_ambiguous_not_mine():
    """2d347bf2 반례: 상위 32비트 다름·하위 32비트 같음 + 같은 파일 ID → 같은 파일이라 단정 금지(None = 삭제 안 함)."""
    m = _load()
    vol = 0xF646949846945B67
    other = 0x1111111146945B67                         # 하위 32비트만 같은 다른 볼륨
    fid = 0x1234
    assert m._fid_match(other, fid, (vol & 0xFFFFFFFF, fid), None) is None          # 3.11 형태 신원 · 강한 신원 없음 = 모호
    assert m._fid_match(other, fid, (vol, fid), None) is None                       # 3.12+ 형태도 볼륨 다르면 모호
    assert m._fid_match(other, fid, (vol & 0xFFFFFFFF, fid), (vol, fid)) is False   # 강한 신원이 있으면 정확히 «다른 파일»
    assert m._fid_match(vol, fid, (vol & 0xFFFFFFFF, fid), (vol, fid)) is True
    assert m._fid_match(vol, fid, (vol, fid), None) is True                         # 3.12+ 정확히 같음
    assert m._fid_match(vol, fid + 1, (vol, fid), None) is False                    # 파일 ID 다름


@pytest.mark.skipif(os.name != "nt", reason="Windows 핸들 기반 삭제")
def test_own_unlink_without_strong_ident_keeps_file_with_warning(tmp_path):
    """2d347bf2: 강한 신원 없이 st_dev 하위 32비트만으로는 지우지 않는다 — 보존 + 경고 (Python 3.11 형태 재현)."""
    m = _load()
    m._REC_WARN.clear()
    f = tmp_path / ".v.tmp"
    ident = m._own_create(f, b"x")
    m._OWNED_FID.pop(str(f), None)
    if ident[0] <= 0xFFFFFFFF:                         # 3.11: st_dev 가 이미 하위 32비트 → 그대로 «모호»
        m._own_unlink(f)
    else:                                              # 3.12+: 3.11 형태로 바꿔 재현
        m._OWNED[str(f)] = (ident[0] & 0xFFFFFFFF, ident[1])
        sig = getattr(m, "_OWNED_SIG", {}).get(str(f))
        if sig is not None:                            # 크기·수정 시각 서명도 같은 3.11 형태로
            m._OWNED_SIG[str(f)] = (ident[0] & 0xFFFFFFFF, *sig[1:])
        real = m.os.lstat
        class _Low:                                    # 진짜 stat 그대로 · st_dev 만 3.11 형태(하위 32비트)
            def __init__(self, st):
                self._st = st

            def __getattr__(self, name):
                return ident[0] & 0xFFFFFFFF if name == "st_dev" else getattr(self._st, name)
        m.os.lstat = lambda p, *a, **k: _Low(real(p, *a, **k)) if str(p) == str(f) else real(p, *a, **k)
        try:
            m._own_unlink(f)
        finally:
            m.os.lstat = real
    assert f.exists() and any("정리 보류" in w for w in m._REC_WARN)


@pytest.mark.skipif(os.name != "nt", reason="Windows 핸들 기반 삭제")
def test_own_unlink_with_strong_ident_deletes_own_temp(tmp_path):
    """3.11 에서 376개가 남던 원래 결함은 강한 신원으로 계속 지워진다 (회귀 없음)."""
    m = _load()
    f = tmp_path / ".u.tmp"
    m._own_create(f, b"x")
    assert str(f) in m._OWNED_FID
    m._own_unlink(f)
    assert not f.exists()


def test_own_unlink_fallback_kept_with_warning_when_restore_fails(tmp_path, monkeypatch):
    """대체 경로: Windows 에서 핸들 판정 불가 = 53차부터 이동하지 않고 정리 보류(남의 파일 이동 위험) · POSIX = 격리 이동 뒤
    되돌리기 실패 시 격리 이름으로 보존 + 경고 (삭제 X)."""
    m = _load()
    m._REC_WARN.clear()
    f = tmp_path / ".z.tmp"
    m._own_create(f, b"mine")
    monkeypatch.setattr(m, "_win_delete_if_ident", lambda *a: None)
    real = _swap_on_first_lstat(m, monkeypatch, f)
    monkeypatch.setattr(m.os, "link", lambda *a, **k: (_ for _ in ()).throw(OSError(1, "링크 불가 주입")))
    if os.name == "nt":
        monkeypatch.setattr(m.os, "rename", lambda *a, **k: (_ for _ in ()).throw(AssertionError("이동 발생")))
    m._own_unlink(f)
    monkeypatch.setattr(m.os, "lstat", real)
    if os.name == "nt":
        assert f.read_bytes() == b"foreign" and not list(tmp_path.glob("*kit-drop*"))
        assert any("정리 보류" in w for w in m._REC_WARN)
    else:
        kept = list(tmp_path.glob("*kit-drop*"))
        assert len(kept) == 1 and kept[0].read_bytes() == b"foreign"
        assert any("보존" in w for w in m._REC_WARN)


def test_own_create_src_changed_during_copy_fails(tmp_path, monkeypatch):
    """52차 P0: 청크 복사 중 원본이 바뀌면 섞인 내용 — 불변 스냅샷 아님 = 실패."""
    m = _load()
    src = tmp_path / "src.bin"
    src.write_bytes(b"A" * (3 * 1024 * 1024))
    real = m._write_all
    n = {"v": 0}

    def write_and_mutate(fd, data):
        n["v"] += 1
        if n["v"] == 1:
            with open(src, "ab") as g:
                g.write(b"B" * 10)
        return real(fd, data)
    monkeypatch.setattr(m, "_write_all", write_and_mutate)
    with pytest.raises(OSError):
        m._own_create(tmp_path / ".t.tmp", src=src)


def test_recovery_external_append_is_never_truncated(env, monkeypatch):
    """52차 P0: 잠금을 따르지 않는 외부 writer 가 그 사이 이어 쓰면 잘라내기가 남의 증거를 지운다 → 길이가 안 맞으면 잘라내지 않음."""
    m, tgt, run = env
    m._REC_WARN.clear()
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    lp.write_text('{"stage": "intent", "dst": "a", "aside": "b"}\n', encoding="utf-8")
    real = os.write
    calls = {"n": 0}

    def half_then_external(fd, b):
        calls["n"] += 1
        if calls["n"] == 1:
            w = real(fd, bytes(b[: len(b) // 2]))
            with open(lp, "ab") as g:
                g.write(b'{"external": 1}\n')
            return w
        return 0
    monkeypatch.setattr(m.os, "write", half_then_external)
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    monkeypatch.setattr(m.os, "write", real)
    assert b'{"external": 1}' in lp.read_bytes()
    assert any("자동 절단 안 함" in w for w in m._REC_WARN)


def test_extract_silent_hung_child_respects_deadline(env, monkeypatch, tmp_path):
    """52차 P1: 출력 없이 멈춘 자식 — blocking read 뒤 deadline 검사만으로는 상한을 넘길 수 있다 → 감시 스레드가 종료·회수."""
    import subprocess
    import time
    m, tgt, run = env
    real_popen = subprocess.Popen

    def hung(cmd, *a, **k):
        return real_popen([sys.executable, "-c", "import time; time.sleep(60)"], *a, **k)
    monkeypatch.setattr(m.subprocess, "Popen", hung)
    t0 = time.monotonic()
    why = m._extract_snapshot("HEAD", tmp_path / "out", time.monotonic() + 1.5)
    assert time.monotonic() - t0 < 15 and why and "시간 초과" in why


def test_run_tree_reap_unknown_without_psutil(tmp_path, monkeypatch):
    import subprocess
    m = _load()
    monkeypatch.setitem(sys.modules, "psutil", None)                 # import psutil → ImportError
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "PATH", "TEMP", "TMP") if k in os.environ}
    with pytest.raises(subprocess.TimeoutExpired) as ei:
        m._run_tree([sys.executable, "-c", "import time; time.sleep(30)"], str(tmp_path), env, 1)
    assert ei.value.reap == "psutil 없음"


@pytest.mark.skipif(os.name != "nt", reason="Windows 정션 (관리자 권한 불필요)")
def test_i28_recovery_ledger_junction_leaf_is_refused(env, tmp_path):
    """개선 28: 원장 파일 심볼릭 링크 시험은 이 PC 권한으로 늘 건너뛰었다 → 관리자 권한 없이 만들 수 있는 정션을 원장 자리에 두고
    재분석 지점(대상 밖)으로 쓰지 않는지 확인 (같은 lstat·재분석 지점 판정 경로)."""
    import subprocess
    m, tgt, run = env
    outside = tmp_path / "outside-dir"
    outside.mkdir()
    lp = tgt / ".claude" / "state" / "kit-merge-recovery.jsonl"
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(lp), str(outside)], capture_output=True)
    if r.returncode != 0:
        pytest.skip("정션 생성 불가")
    assert m._recovery_append(lp, {"stage": "intent", "dst": "x", "aside": "y"}) is False
    assert list(outside.iterdir()) == []


def test_recovery_concurrent_appends_survive_slow_fsync(env, monkeypatch):
    """f49df0aa 검토(필수 Windows CI 실패 · test_recovery_concurrent_appends_all_lines_valid): 기본 잠금 대기 5초면 fsync 가 느린 러너에서
    8×25 순차 기록 일부가 대기 초과로 거부돼 줄이 빠졌다 (느린 fsync 모사 200건 중 2건 재현) → 기본 30초 · 같은 모사에서 전부 기록."""
    import threading
    import time as _t
    m, lp = _ledger(env)
    monkeypatch.delenv("KIT_LEDGER_LOCK_WAIT", raising=False)
    real = os.fsync
    monkeypatch.setattr(os, "fsync", lambda fd: (_t.sleep(0.03), real(fd))[1])
    res = []

    def w(i):
        for j in range(25):
            res.append(m._recovery_append(lp, {"stage": "intent", "dst": f"d{i}-{j}", "aside": "y" * 200}))
    ths = [threading.Thread(target=w, args=(i,)) for i in range(8)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(300)
    lines = lp.read_text(encoding="utf-8").splitlines()
    assert all(res) and len(res) == 200
    assert len(lines) == 201 and all(json.loads(x) for x in lines)


def test_e9b5_inode_reuse_swap_detected_by_size_mtime_signature(tmp_path):
    """e9b5a5b8 (Linux CI 원문): 지우고 바로 다시 만든 파일이 같은 inode 번호를 받으면 (장치·inode) 만으로는 교체를 못 가렸다 →
    크기·수정 시각 서명으로 감지 · inode 재사용을 모든 플랫폼에서 흉내(신원을 새 파일 것으로 덮어씀) · 정리는 남의 파일 보존."""
    import os
    import time
    m = _load()
    p = tmp_path / ".x.tmp"
    m._own_create(p, b"mine")
    assert m._own_check(p)
    p.unlink()
    time.sleep(0.01)
    p.write_bytes(b"EVIL-other")
    st = os.lstat(p)
    m._OWNED[str(p)] = (st.st_dev, st.st_ino)                       # inode 재사용 흉내 (Linux 실측 상황)
    assert not m._own_check(p)                                        # 서명(크기·수정 시각) 불일치 = 내 파일 아님
    m._own_unlink(p)
    assert p.read_bytes() == b"EVIL-other"                            # 남의 파일 보존
    q = tmp_path / ".y.tmp"
    m._own_create(q, b"mine")
    m._own_unlink(q)
    assert not q.exists()                                             # 내 파일은 정상 정리 (POSIX 이동 후 재확인도 서명 일치)
