"""verify-fresh-clone 생성기 판정 — 원자 교체·직접 경로·여러 줄·문자열·재할당·이름 언급만 (2026-12-04 · 85차 검토)."""
import importlib.util
import json
from pathlib import Path

import pytest

_P = Path(__file__).resolve().parents[1] / "verify-fresh-clone.py"
_spec = importlib.util.spec_from_file_location("verify_fresh_clone", _P)
vfc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vfc)

F = "band-lines.json"


def st(src: str) -> str:
    return vfc._py_write_status(src, F)


# ---- 기존 band-lines 사례 (statusline_context.py 와 같은 형식) ----
ATOMIC = '''
_bl = os.path.join(cwd, ".claude", "state", "band-lines.json")
_tmp = "%s.%d.tmp" % (_bl, os.getpid())
with open(_tmp, "w") as f:
    f.write("x")
os.replace(_tmp, _bl)
'''


def test_atomic_replace_counts_as_write():
    assert st(ATOMIC) == vfc.YES
    assert vfc._writes_itself(ATOMIC, F) is True


def test_real_statusline_context_writes_band_lines():
    src = (_P.parent / "statusline_context.py").read_text(encoding="utf-8")
    assert st(src) == vfc.YES


def test_tmp_write_alone_is_not_target_write():
    # 대상 경로 + 접미사(임시 파일)만 쓰고 교체하지 않으면 대상 생성이 아님
    src = '_bl = os.path.join(d, "band-lines.json")\n_tmp = _bl + ".tmp"\nopen(_tmp, "w").write("x")\n'
    assert st(src) == vfc.NO


# ---- 직접 경로 식 · 여러 줄 호출 ----
def test_direct_path_expression_destination():
    assert st('os.replace(tmp, os.path.join(root, ".claude", "state", "band-lines.json"))\n') == vfc.YES


def test_multiline_replace_call():
    src = 'os.replace(\n    tmp,\n    Path(root) / ".claude" / "state" / "band-lines.json",\n)\n'
    assert st(src) == vfc.YES


def test_multiline_open_write():
    src = 'json.dump(d, open(\n    os.path.join(root, ".claude", "state",\n                 "band-lines.json"), "w", encoding="utf-8"))\n'
    assert st(src) == vfc.YES


def test_path_write_text_and_module_constant_defined_later():
    src = 'def save(cwd):\n    p = cwd / STAMP\n    p.write_text("x")\n\nSTAMP = ".claude/state/band-lines.json"\n'
    assert st(src) == vfc.YES


# ---- 원본 쪽 · 문자열 · 주석 · 실행 안 되는 코드 · 재할당 ----
def test_replace_away_from_target_is_not_write():
    assert st('_bl = os.path.join(d, "band-lines.json")\nos.replace(_bl, os.path.join(d, "archive.json"))\n') == vfc.NO


def test_call_inside_string_literal_is_not_write():
    src = 'DOC = "os.replace(tmp, \'band-lines.json\') 처럼 쓴다"\nprint(DOC)\n'
    assert st(src) == vfc.NO


def test_commented_replace_ignored():
    assert st('_bl = os.path.join(d, "band-lines.json")\n# os.replace(_tmp, _bl)\n') == vfc.NO


def test_dead_code_ignored():
    assert st('if False:\n    open("band-lines.json", "w").write("x")\n') == vfc.NO


def test_reassigned_name_not_counted():
    src = '_bl = os.path.join(d, "band-lines.json")\ndata = read(_bl)\n_bl = os.path.join(d, "other.json")\nos.replace(tmp, _bl)\n'
    assert st(src) == vfc.NO


def test_read_only_open_not_write():
    assert st('_bl = os.path.join(d, "band-lines.json")\ndata = open(_bl, encoding="utf-8").read()\n') == vfc.NO


def test_str_replace_two_args_not_write():
    assert st('s = name.replace("band-lines.json", "")\n') == vfc.NO


# ---- 함수 인자로 경로를 넘겨 쓰는 사슬 (track_agent_dispatch 형식) ----
def test_written_param_chain():
    src = ('def _save(path, data):\n    open(path, "w").write(data)\n\n'
           'def _run(ctx, state_file):\n    _save(state_file, "x")\n\n'
           'def main(d):\n    sf = os.path.join(d, "band-lines.json")\n    _run(None, sf)\n')
    assert st(src) == vfc.YES


def test_dynamic_target_is_unknown():
    src = 'NAME = "band-lines.json"\ndef save(path):\n    open(path, "w").write("x")\n'
    assert st(src) == vfc.UNKNOWN


# ---- 셸 ----
def test_sh_variable_mv_destination():
    sh = 'OUT="${X:-$ROOT/.claude/state/band-lines.json}"   # 주석\ntmp="$OUT.tmp"\necho x > "$tmp"\nmv -f "$tmp" "$OUT"\n'
    assert vfc._sh_write_status(sh, F) == vfc.YES


def test_sh_heredoc_python_write():
    sh = ('"$PY" - <<\'EOF\'\nimport os, json\njson.dump({}, open(os.path.join(root, ".claude", "state",\n'
          '    "band-lines.json"), "w"))\nEOF\n')
    assert vfc._sh_write_status(sh, F) == vfc.YES


def test_sh_mention_only_is_unknown_and_comment_ignored():
    assert vfc._sh_write_status('# writes band-lines.json\nrun_tool "$ROOT/.claude/state/band-lines.json"\n', F) == vfc.UNKNOWN
    assert vfc._sh_write_status('# > band-lines.json\n', F) == vfc.NO


# ---- main: 이름 언급만 있는 hook 은 PASS 근거가 아님 ----
def _repo(tmp_path, hook_body: str, hook_name: str = "h.py"):
    (tmp_path / ".claude" / "scripts").mkdir(parents=True)
    (tmp_path / ".claude" / "hooks").mkdir(parents=True)
    (tmp_path / "plugins").mkdir()
    (tmp_path / ".claude" / "scripts" / "reader.py").write_text(
        'import json, os\nd = json.load(open(os.path.join(r, ".claude", "state", "band-lines.json")))\n', encoding="utf-8")
    (tmp_path / ".claude" / "hooks" / hook_name).write_text(hook_body, encoding="utf-8")
    (tmp_path / ".claude" / "settings.json").write_text(json.dumps({"hooks": {"Stop": [{"hooks": [
        {"command": "python .claude/hooks/%s" % hook_name}]}]}}), encoding="utf-8")
    return tmp_path


def _run_main(monkeypatch, root, capsys):
    monkeypatch.setattr(vfc, "ROOT", root)
    monkeypatch.setattr(vfc, "SCAN_DIRS", [root / ".claude" / "scripts", root / ".claude" / "hooks", root / "plugins"])
    rc = vfc.main()
    return rc, capsys.readouterr().out


def test_main_mention_only_hook_fails(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, '# band-lines.json 은 상태줄이 쓴다\nprint("band-lines.json")\n')
    rc, out = _run_main(monkeypatch, root, capsys)
    assert rc == 1 and "이름 언급만" in out and "[FAIL] state/band-lines.json" in out


def test_main_confirmed_writer_hook_passes(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, 'import os\nos.replace(t, os.path.join(r, ".claude", "state", "band-lines.json"))\n')
    rc, out = _run_main(monkeypatch, root, capsys)
    assert rc == 0 and "PASS" in out


def test_main_dynamic_writer_hook_is_unknown_not_pass(tmp_path, monkeypatch, capsys):
    root = _repo(tmp_path, 'N = "band-lines.json"\ndef save(p):\n    open(p, "w").write("x")\n')
    rc, out = _run_main(monkeypatch, root, capsys)
    assert rc == 2 and "[UNKNOWN] state/band-lines.json" in out and "PASS" not in out


# ---- 88차: 부분 문자열이 아니라 정확한 파일명·위치 비교 ----
@pytest.mark.parametrize("src,want", [
    ('open(os.path.join(d, "old-band-lines.json"), "w").write("x")\n', "no"),          # 접두사
    ('open(os.path.join(d, "band-lines.json.bak"), "w").write("x")\n', "no"),         # 접미사
    ('open(".claude/logs/band-lines.json", "w").write("x")\n', "no"),                # 같은 이름 다른 폴더
    ('open(".claude/state/band-lines.json", "w").write("x")\n', "yes"),              # 정상 위치
    ('open(f"{d}/band-lines.json", "w").write("x")\n', "yes"),                       # 끝 조각 상수
    ('p = "band-lines.json"\nopen(f"{p}.tmp", "w").write("x")\n', "no"),             # 뒤에 접미사 = 다른 파일
    ('open(f"{d}/band-lines.json{sfx}", "w").write("x")\n', "unknown"),              # 끝 조각이 변수 = 미확인
    ('open("%s/band-lines.json" % d, "w").write("x")\n', "yes"),                     # 서식 문자열 경로
])
def test_exact_filename_and_location(src, want):
    assert vfc._py_write_status(src, F) == want


# ---- 2026-12-13: 훑는 사이 사라진 폴더 (state/process-outbox.lock 잠금 폴더 · ensure-state.log 10:46 FAIL) ----
def test_walk_survives_directory_vanishing_mid_scan(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x.py").write_text("x", encoding="utf-8")
    lock = tmp_path / "z.lock"
    lock.mkdir()
    (lock / "owner").write_text("1", encoding="utf-8")
    seen = []
    for p in vfc._walk(tmp_path):
        seen.append(p.name)
        if lock.exists():          # 첫 파일을 본 뒤 잠금 폴더가 풀려 사라진다
            (lock / "owner").unlink()
            lock.rmdir()
    assert "x.py" in seen          # 예외 없이 끝나고 남은 파일은 본다


def test_walk_does_not_descend_into_skipped_dirs(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "h.py").write_text("x", encoding="utf-8")
    (tmp_path / "k.py").write_text("x", encoding="utf-8")
    assert [p.name for p in vfc._walk(tmp_path, {".git"})] == ["k.py"]
