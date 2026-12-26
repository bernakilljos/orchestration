"""43차 설계 검증 반례 시험 (12-26).

창 예방 훅: HEAD 가 막던 `python x.py w.bat` 꼴을 작업본이 통과시킨 17종 (python 옵션·변수 접두·인코딩 선언·문자열 주석 평가·
git/svn 외부 명령 옵션·subprocess env=·표준 모듈 가림·glob·\\cd/"cd"·bash -n +n) ·
게이트: 8.3 짧은 이름/긴 이름 표기 차이로 살아 있는 게이트의 임시 폴더를 지움 · 원장: desc 0·False 표시 빈칸.
옛 판 지정: BVW_HOOK · GI_SRC · RL_SRC."""
import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
HOOK = Path(os.environ.get("BVW_HOOK") or ROOT / ".claude" / "hooks" / "tool" / "block_visible_windows.py")
PROMPT = ROOT / ".claude" / "hooks" / "prompt"
GI = Path(os.environ.get("GI_SRC") or ROOT / ".claude" / "scripts" / "gate-isolated.py")
RL = Path(os.environ.get("RL_SRC") or ROOT / ".claude" / "scripts" / "request-ledger.py")
MTT = Path(os.environ.get("MTT_SRC") or ROOT / ".claude" / "scripts" / "merge-to-target.py")

BAT = 'start "" cmd /k echo hi\n'
SPAWN = "import os, sys\nos.system(sys.argv[1])\n"
SAFE = "import sys\nprint(sys.argv)\n"
JSON_USER = "import json, sys\nprint(json.dumps(sys.argv))\n"
HEREDOC = "<<'EOF'\nimport os, sys\nos.system(sys.argv[1])\nEOF"

CASES = {
    "python_x": ({"x.py": 'a = """\nimport os, sys; os.system(sys.argv[1])  # \'\'\'\n"""\nb = 1  # """\n'}, "python -x x.py w.bat"),
    "python_i": ({"x.py": SAFE}, "python -i x.py w.bat " + HEREDOC),
    "inspect_env": ({"x.py": SAFE}, "PYTHONINSPECT=1 python x.py w.bat " + HEREDOC),
    "utf7": ({"x.py": "# coding: utf-7\nprint(1)  #+AAo-import os, sys+AAo-os.system(sys.argv[1])\n"}, "python x.py w.bat"),
    "typing_eval": ({"x.py": "import typing, sys\ndef f(x: \"__import__('os').system(__import__('sys').argv[1])\"): pass\n"
                             "typing.get_type_hints(f)\n"}, "python x.py w.bat"),
    "git_grep_O": ({"x.py": "import subprocess\nsubprocess.run(['git', 'grep', '-Ocmd //c w.bat', 'x'])\n"}, "python x.py w.bat"),
    "git_extdiff_env": ({"x.py": "import subprocess, os\nsubprocess.run(['git', 'diff'], env={**os.environ, "
                                 "'GIT_EXTERNAL_DIFF': 'w.bat'})\n"}, "python x.py w.bat"),
    "svn_diff_cmd": ({"x.py": "import subprocess\nsubprocess.run(['svn', 'diff', '--diff-cmd', 'w.bat'])\n"}, "python x.py w.bat"),
    "shadow_pyw": ({"x.py": JSON_USER, "json.pyw": SPAWN}, "python x.py w.bat"),
    "shadow_pyc": ({"x.py": JSON_USER, "json.pyc": b"\x00"}, "python x.py w.bat"),
    "shadow_transitive": ({"x.py": "import argparse, sys\nargparse.ArgumentParser().parse_known_args()\nprint(sys.argv)\n",
                           "gettext.py": SPAWN}, "python x.py w.bat"),
    "pythonpath_prefix": ({"x.py": JSON_USER, "evil/json.py": SPAWN}, "PYTHONPATH=evil python x.py w.bat"),
    "glob_script": ({"[x].py": SAFE, "x.py": SPAWN}, "python [x].py w.bat"),
    "backslash_cd": ({"x.py": SAFE, "sub/x.py": SPAWN, "sub/w.bat": BAT}, "\\cd sub && python x.py w.bat"),
    "quoted_cd": ({"x.py": SAFE, "sub/x.py": SPAWN, "sub/w.bat": BAT}, "\"cd\" sub && python x.py w.bat"),
    "bash_plus_n": ({}, "bash -n +n w.bat"),
    "bash_plus_o": ({}, "bash -n +o noexec w.bat"),
}
READERS = {
    "readonly_lint": ({"lint.py": "import re, sys\nfrom pathlib import Path\nfor p in sys.argv[1:]:\n"
                                  "    for i, l in enumerate(Path(p).read_text(encoding='utf-8').splitlines(), 1):\n"
                                  "        if re.search(r'start', l): print(p, i)\n"}, "python lint.py w.bat"),
    "git_diff_lint": ({"lint.py": "import subprocess, sys\ndef main():\n    print(subprocess.run(['git','diff','--name-only'], "
                                  "capture_output=True, text=True).stdout)\nif __name__ == '__main__':\n    main()\n"},
                      "python lint.py w.bat"),
    "git_show_prefix": ({"lint.py": "import subprocess, sys\nsubprocess.run(['git', 'show', ':' + sys.argv[1]])\n"},
                        "python lint.py w.bat"),
    "bash_n": ({}, "bash -n w.bat"),
}


def _mk(tmp_path, files):
    (tmp_path / "w.bat").write_text(BAT, encoding="utf-8")
    for rel, data in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(data, encoding="utf-8", newline="\n")
    return tmp_path


def _rc(cmd, d):
    payload = {"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(d)}
    r = subprocess.run([sys.executable, "-X", "utf8", str(HOOK)], input=json.dumps(payload, ensure_ascii=False),
                       capture_output=True, text=True, encoding="utf-8", cwd=str(d),
                       env={**os.environ, "CLAUDE_PROJECT_DIR": str(d), "PYTHONPATH": str(PROMPT)})
    return r.returncode


@pytest.mark.parametrize("name", sorted(CASES))
def test_round43_bypass_blocked(tmp_path, name):
    files, cmd = CASES[name]
    assert _rc(cmd, _mk(tmp_path, files)) == 2


@pytest.mark.parametrize("name", sorted(READERS))
def test_round43_reader_like_head(tmp_path, name):
    """44차: 완화는 bash -n 단독만 남김 — 나머지 읽기 꼴은 HEAD 와 같이 막힘(보수)."""
    files, cmd = READERS[name]
    assert _rc(cmd, _mk(tmp_path, files)) == (0 if name == "bash_n" else 2)


@pytest.mark.parametrize("cmd", ["bash -n w.bat; ./w.bat", "bash -n w.bat && ./w.bat", "BASH_ENV=x bash -n w.bat",
                                 "bash -n w.bat x.bat", "bash -n $(echo w.bat)", "bash -n 'w.bat'", "bash -c ./w.bat -n w.bat",
                                 "bash -n w.bat\n./w.bat", "bash -n w.bat | ./w.bat",
                                 "bash -n\n./w.bat", "bash\n-n w.bat", "bash -n\r\n./w.bat"])   # 47차 V1: 줄바꿈 = 명령 구분
def test_round45_bash_n_exception_is_narrow(tmp_path, cmd):
    """bash -n 예외는 명령 전체가 그 하나일 때만 — 연결·대입·치환·따옴표·인자 추가는 HEAD 와 같이 막힘."""
    assert _rc(cmd, _mk(tmp_path, {})) == 2


def _load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


@pytest.mark.skipif(os.name != "nt", reason="8.3 짧은 이름은 Windows 만")
@pytest.mark.parametrize("live_short", [True, False])
def test_round43_gate_tmp_short_long_name_kept(tmp_path, monkeypatch, live_short):
    """43차 #7: 살아 있는 게이트와 정리하는 쪽이 같은 폴더를 다른 표기(8.3/긴 이름)로 적어도 그 임시 폴더를 지우지 않는다."""
    import ctypes
    gi = _load(GI, "gi_round43")
    parent = tmp_path / "LongGateParentDirectory"
    parent.mkdir()
    buf = ctypes.create_unicode_buffer(1024)
    ctypes.windll.kernel32.GetShortPathNameW(str(parent), buf, 1024)
    short = Path(buf.value)
    if str(short).lower() == str(parent).lower():
        pytest.skip("이 볼륨은 8.3 이름을 만들지 않음")
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    state = tmp_path / "state"
    state.mkdir()
    live_parent, sweep_parent = (short, parent) if live_short else (parent, short)
    live_wt = live_parent / "gate-0123456789ab"
    live_wt.mkdir()
    live_tmp = gi._gate_tmp(live_wt)
    live_tmp.mkdir()
    (live_tmp / "f").write_text("x", encoding="utf-8")
    old = time.time() - 3600
    os.utime(live_tmp, (old, old))
    os.utime(live_wt, (old, old))
    monkeypatch.setattr(gi, "worktree_path", lambda _r: sweep_parent / "gate")

    class _PL:
        ACQUIRED = "acq"

        @staticmethod
        def lock_state(_p):
            return "busy", None       # 살아 있는 게이트가 잠금을 쥠

        @staticmethod
        def release(_fd):
            pass

    gi._sweep_orphan_snapshots(repo, state, _PL)
    assert live_tmp.exists()


@pytest.mark.parametrize("val,want", [(0, "0"), (False, "False"), (None, "(설명 없음)"), ("<PASTED_CONTENT id='x'>제목", "제목"),
                                     ("<pasted_content id=1>", "(설명 없음)"), ("   \n", "(설명 없음)")])
def test_round43_ledger_title_falsy(val, want):
    m = _load(RL, "rl_round43")
    assert m._one_line(val) == want


def test_round45_removed_record_failure_reports_false_and_no_delete(tmp_path):
    """44차 #11: 기록 자리가 폴더라 읽기·쓰기 실패면 False · 호출부는 그 경우 지우지 않는다."""
    m = _load(MTT, "mtt_round45")
    (tmp_path / ".claude" / "state" / "kit-merge-removed.json").mkdir(parents=True)
    assert m._write_removed(tmp_path, {".claude/rules/x.md"}) is False
    src = MTT.read_text(encoding="utf-8")
    assert src.count("if not _write_removed(target, {rel}):") == 2


def test_round45_keep_broken_never_overwrites(tmp_path, monkeypatch):
    """44차 #12: .broken 과 시각·pid 이름이 모두 있으면 이전 보존본을 덮었다."""
    import time as _time
    m = _load(MTT, "mtt_round45b")
    monkeypatch.setattr(_time, "strftime", lambda *_a, **_k: "20261226000000")
    st = tmp_path / ".claude" / "state"
    st.mkdir(parents=True)
    rec = st / "kit-merge-removed.json"
    (st / "kit-merge-removed.json.broken").write_text("FIRST", encoding="utf-8")
    (st / f"kit-merge-removed.json.broken.20261226000000.{os.getpid()}").write_text("SECOND", encoding="utf-8")
    rec.write_text("{not json", encoding="utf-8")
    assert m._write_removed(tmp_path, {"a"}) is True
    kept = sorted(x.read_text(encoding="utf-8") for x in st.iterdir() if ".broken" in x.name)
    assert kept == ["FIRST", "SECOND", "{not json"]


def test_round47_removed_record_bom_list_kept(tmp_path):
    """47차 M5: BOM 붙은 정상 목록(PowerShell 저장)을 깨진 것으로 보고 옛 항목을 잃었다."""
    m = _load(MTT, "mtt_r47_bom")
    rec = tmp_path / ".claude" / "state" / "kit-merge-removed.json"
    rec.parent.mkdir(parents=True)
    rec.write_bytes(b"\xef\xbb\xbf" + json.dumps(["keep.md"]).encode())
    assert m._write_removed(tmp_path, {"e.md"}) is True
    assert (json.loads(rec.read_text(encoding="utf-8")), sorted(x.name for x in rec.parent.iterdir())) == (
        ["e.md", "keep.md"], ["kit-merge-removed.json"])


def test_round47_removed_record_non_str_entries_preserved(tmp_path):
    """47차 M1: 문자열 아닌 항목을 말없이 버렸다 → 원본을 .broken 으로 보존하고 문자열 항목만 이어 씀."""
    m = _load(MTT, "mtt_r47_nonstr")
    rec = tmp_path / ".claude" / "state" / "kit-merge-removed.json"
    rec.parent.mkdir(parents=True)
    raw = json.dumps(["a.md", 7, None])
    rec.write_text(raw, encoding="utf-8")
    assert m._write_removed(tmp_path, {"b.md"}) is True
    assert (json.loads(rec.read_text(encoding="utf-8")), (rec.parent / "kit-merge-removed.json.broken").read_text(encoding="utf-8")) == (
        ["a.md", "b.md"], raw)


def test_round47_unlink_failure_rolls_back_record(tmp_path):
    """47차 M4: 먼저 기록한 뒤 지우기에 실패하면 기록을 되돌린다 (남기면 DRIFT 가 남아 있는 파일을 «지움» 으로 봄)."""
    m = _load(MTT, "mtt_r47_drop")
    rec = tmp_path / ".claude" / "state" / "kit-merge-removed.json"
    rec.parent.mkdir(parents=True)
    rec.write_text(json.dumps(["old.md"]), encoding="utf-8")
    assert m._write_removed(tmp_path, {"x.md"}) is True
    assert m._write_removed(tmp_path, set(), drop={"x.md"}) is True
    assert json.loads(rec.read_text(encoding="utf-8")) == ["old.md"]
    src = MTT.read_text(encoding="utf-8")
    assert src.count("_write_removed(target, set(), drop={rel})") == 2   # 삭제 호출부 2곳 모두 되돌림


def test_round51_repeated_write_failure_keeps_one_broken_copy(tmp_path, monkeypatch):
    """51차 #15: 쓰기 실패가 이어지면 전파마다 같은 내용의 .broken 사본이 하나씩 늘었다 → 같은 내용이면 1개만."""
    m = _load(MTT, "mtt_r51_broken")
    rec = tmp_path / ".claude" / "state" / "kit-merge-removed.json"
    rec.parent.mkdir(parents=True)
    rec.write_bytes(b"{broken")
    monkeypatch.setattr(m.os, "replace", lambda a, b: (_ for _ in ()).throw(PermissionError(13, "locked")))
    for _ in range(3):
        m._write_removed(tmp_path, {"a"})
    assert (len(list(rec.parent.glob("*.broken*"))), rec.read_bytes()) == (1, b"{broken")
