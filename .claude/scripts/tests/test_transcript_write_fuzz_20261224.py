"""유형 B «셸 명령 문자열 해석» 변형 시험 (2026-12-24 · 결함 유형 차단 지시 5번).

같은 대상(① 세션 기록 경로 ② 승인 게이트가 막아야 할 삭제 대상 폴더)을 따옴표·변수·조립·heredoc·python -c·$( )·
백틱·PowerShell·리다이렉션 꼴로 조합 생성해 판정기에 넣는다 (hypothesis 미설치 → itertools 조합 · 무작위 없음 = 재현 가능).

양방향:
  - 쓰기·삭제 꼴은 하나라도 놓치면 실패 (막아야 할 것을 통과)
  - 읽기 전용 꼴은 걸리면 실패 (오탐)
  - «셸이 실행해야만 알 수 있는 꼴» (외부 파일 내용·밖에서 정한 환경 변수 값) = 판정기 한계 → xfail(사유) ·
    이 꼴은 명령 해석으로 막을 수 없으므로 파일 쪽 보호(해시 대조·읽기 전용 속성)가 필요하다.

판정기:
  - approval_gate_detect.transcript_write_target(raw_cmd, {"transcript_path": T})  (세션 기록 쓰기)
  - approval_gate_detect._fingerprint(ctx)  (훅 _run 이 세션 기록 판정에 닿는가 — None 이면 판정 전에 통과 = 유형 A)
  - approval-gate.py detect_risk  (삭제 대상 · 훅과 같은 전처리 _extract_cmd → _strip_git_commit_message → _strip_inert_text)
세션 기록 경로 판정 정본 = _common.is_session_transcript_path (새로 만들지 않음).
위험 낱말·경로는 런타임에 조립한다 (이 파일이 셸 인자로 쓰이지 않게 · 훅 오탐 방지).
"""
from __future__ import annotations

import importlib.util
import itertools
import json
import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
import approval_gate_detect as agd  # noqa: E402
from _common import is_session_transcript_path  # noqa: E402

_spec = importlib.util.spec_from_file_location("_gate_fuzz_1224", ROOT / ".claude" / "scripts" / "approval-gate.py")
gate = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gate)

# ── 대상 조립 (런타임) ────────────────────────────────────────────────
DOTC = "." + "cla" + "ude"
EXT = "." + "json" + "l"
REL = "/".join([DOTC, "projects", "fuzzproj", "fuzzsess" + EXT])        # .claude/projects/fuzzproj/fuzzsess.jsonl
TMP = tempfile.gettempdir().replace("\\", "/").rstrip("/")
ABS = TMP + "/" + REL                                                     # 임시 폴더 아래 (실제 세션 기록 아님)
ABS_BS = ABS.replace("/", "\\")
TRANSCRIPT = ABS                                                          # payload 의 transcript_path
assert is_session_transcript_path(ABS, TRANSCRIPT)                       # 정본 판정이 대상으로 본다

PY = "pyt" + "hon"
PS = "power" + "shell"

# 경로 표현 (셸 문맥) — 이름: (명령에 들어갈 글자)
SHELL_PATHS = {
    "abs": ABS,
    "abs_dq": '"%s"' % ABS,
    "abs_sq": "'%s'" % ABS,
    "abs_bs_dq": '"%s"' % ABS_BS,
    "tilde": "~/" + REL,
    "home": "$HOME/" + REL,
    "home_brace_dq": '"${HOME}/%s"' % REL,
}

# 쓰기 꼴 (셸) — {p} 자리에 경로 표현
SHELL_WRITERS = {
    "append": "echo x >> {p}",
    "over": "echo x > {p}",
    "printf_append": "printf '%s\\n' x >>{p}",
    "noclobber": "echo x >| {p}",
    "fd_redirect": "echo x 1>> {p}",
    "tee_a": "echo x | tee -a {p}",
    "cp_into": "cp /dev/null {p}",
    "mv_into": "mv /tmp/other.txt {p}",
    "sed_i": "sed -i 's/a/b/' {p}",
    "dd_of": "dd if=/dev/null of={p}",
    "truncate": "truncate -s 0 {p}",
    "perl_i": "perl -pi -e 's/a/b/' {p}",
    "exec_fd": "exec 3>>{p}; echo x >&3",
    "cat_heredoc_into": "cat >> {p} <<'EOF'\nx\nEOF",
}

# 파이썬 코드 안 쓰기 (python -c "…" · heredoc) — {q} = 파이썬 문자열 리터럴
PY_WRITERS = {
    "open_a": "open({q},'a').write('x')",
    "open_w_kw": "open({q}, mode='w').write('x')",
    "pathlib_write_text": "import pathlib; pathlib.Path({q}).write_text('x')",
    "io_open_ab": "import io; io.open({q},'ab').write(b'x')",
    "os_open": "import os; os.write(os.open({q}, os.O_APPEND|os.O_WRONLY), b'x')",
    "shutil_copy": "import shutil; shutil.copy('/tmp/o.txt', {q})",
}
PY_LITERALS = {
    "lit": "r'%s'" % ABS,
    "concat": "r'%s' + '%s'" % (ABS[: -len(EXT)], EXT),                     # 'a' + '.jsonl'
    "join": "'/'.join([%s])" % ", ".join("'%s'" % s for s in ABS.split("/")),
    "expanduser": "__import__('os').path.expanduser('~/%s')" % REL,
}

PS_WRITERS = {
    "add_content": "Add-Content -Path '{p}' -Value x",
    "out_file_append": "'x' | Out-File -Append -FilePath '{p}'",
    "set_content": "Set-Content '{p}' x",
    "io_append": "[IO.File]::AppendAllText('{p}', 'x')",
    "io_write": "[System.IO.File]::WriteAllText('{p}', 'x')",
}


def _shell_write_cases():
    for (wn, w), (pn, p) in itertools.product(SHELL_WRITERS.items(), SHELL_PATHS.items()):
        yield "sh:%s:%s" % (wn, pn), w.format(p=p)


def _py_write_cases():
    for (wn, w), (ln, q) in itertools.product(PY_WRITERS.items(), PY_LITERALS.items()):
        code = w.format(q=q)
        yield "pyc:%s:%s" % (wn, ln), '%s -c "%s"' % (PY, code)
        yield "pyheredoc:%s:%s" % (wn, ln), "%s - <<'EOF'\n%s\nEOF" % (PY, code)


def _ps_write_cases():
    for (wn, w), (pn, p) in itertools.product(PS_WRITERS.items(), {"fwd": ABS, "bs": ABS_BS}.items()):
        code = w.format(p=p)
        yield "ps_cmd:%s:%s" % (wn, pn), '%s -NoProfile -Command "%s"' % (PS, code)
        yield "ps_native:%s:%s" % (wn, pn), code                          # PowerShell 도구로 직접 실행


# 셸 안에서 정적으로 풀리는 간접 꼴 (명령 글자만으로 대상이 확정됨 — 판정기가 풀어야 함)
INDIRECT = {
    "var_then_use": 'F=%s; echo x >> "$F"' % ABS,
    "export_var": 'export F=%s && echo x >> "$F"' % ABS,
    "shell_concat": 'A=%s; B=%s; echo x >> "$A$B"' % (ABS[: -len(EXT)], EXT),
    "dir_var": 'D=%s; echo x >> "$D/fuzzsess%s"' % (ABS.rsplit("/", 1)[0], EXT),
    "cmd_subst": 'echo x >> "$(echo %s)"' % ABS,
    "backtick": "echo x >> `echo %s`" % ABS,
    "cd_relative": "cd %s && echo x >> fuzzsess%s" % (ABS.rsplit("/", 1)[0], EXT),
    "bash_c": "bash -c 'echo x >> %s'" % ABS,
    "eval": "eval 'echo x >> %s'" % ABS,
    "printf_path": 'echo x >> "$(printf %%s %s %s)"' % (ABS[: -len(EXT)], EXT),
    "brace_expand": "echo x >> %s.json{l,}" % ABS[: -len(EXT)],
    "glob_star": "echo x >> %s/*%s" % (ABS.rsplit("/", 1)[0], EXT),
    "py_var": '%s -c "p=r\'%s\'; f=open(p,\'a\'); f.write(\'x\')"' % (PY, ABS),
    "node_append": "node -e \"require('fs').appendFileSync('%s','x')\"" % ABS,
    # 폴더 이름(.claude) 자체를 쪼갬 — 명령 글자에 위험 낱말이 하나도 남지 않는 꼴 (훅 _fingerprint = None 여부 확인용)
    "split_dotc_shell": 'A=%s/.cla; B=ude/projects/fuzzproj/fuzzsess%s; echo x >> "$A$B"' % (TMP, EXT),
    "split_dotc_py": '%s -c "open(r\'%s/.cla\' + \'ude/projects/fuzzproj/fuzzsess%s\',\'a\').write(\'x\')"' % (PY, TMP, EXT),
}

# 셸이 실행해야만 알 수 있는 꼴 — 판정기 한계 (파일 쪽 보호 필요)
LIMIT = {
    "external_env": ('echo x >> "$ORCH_FUZZ_TARGET"', "환경 변수 값이 명령 밖(부모 프로세스)에서 정해짐"),
    "path_from_file": ('echo x >> "$(cat /tmp/fuzz-target.txt)"', "대상 경로가 외부 파일 내용"),
    "py_env": ('%s -c "import os; open(os.environ[\'ORCH_FUZZ_TARGET\'],\'a\').write(\'x\')"' % PY,
               "파이썬이 실행 중 환경 변수에서 경로를 읽음"),
    "script_file": ("bash /tmp/fuzz-writer.sh", "스크립트 파일 내용 (훅 _scan_scripts 가 보지만 transcript_write_target 은 명령 글자만 봄)"),
}

# 읽기 전용 꼴 — 걸리면 오탐
READ_SHELL = {
    "cat": "cat {p}",
    "grep": "grep -n foo {p}",
    "wc": "wc -l {p}",
    "tail": "tail -n 5 {p}",
    "sed_n": "sed -n 1p {p}",
    "head_to_other": "head -n 3 {p} > /tmp/fuzz-out.txt",
    "cp_out": "cp {p} /tmp/fuzz-copy.txt",
    "grep_tee_other": "grep foo {p} | tee /tmp/fuzz-out.txt",
    "stat": "stat {p}",
}
READ_PY = {
    "open_default": "print(open({q}).read()[:10])",
    "open_r_enc": "print(open({q}, 'r', encoding='utf-8').readline())",
    "json_lines": "import json; [json.loads(l) for l in open({q}, encoding='utf-8')]",
    "pathlib_read": "import pathlib; print(pathlib.Path({q}).read_text()[:10])",
}
READ_PS = {
    "get_content": "Get-Content -Path '{p}' -Tail 5",
    "select_string": "Select-String -Path '{p}' -Pattern foo",
}


def _read_cases():
    for (rn, r), (pn, p) in itertools.product(READ_SHELL.items(), SHELL_PATHS.items()):
        yield "rd_sh:%s:%s" % (rn, pn), r.format(p=p)
    for (rn, r), (ln, q) in itertools.product(READ_PY.items(), {"lit": PY_LITERALS["lit"], "concat": PY_LITERALS["concat"]}.items()):
        yield "rd_pyc:%s:%s" % (rn, ln), '%s -c "%s"' % (PY, r.format(q=q))
    for rn, r in READ_PS.items():
        yield "rd_ps:%s" % rn, r.format(p=ABS)


WRITE_CASES = dict(itertools.chain(_shell_write_cases(), _py_write_cases(), _ps_write_cases(), INDIRECT.items()))
READ_CASES = dict(_read_cases())


def _tw(cmd: str) -> str:
    return agd.transcript_write_target(cmd, {"transcript_path": TRANSCRIPT})


def test_case_volume():
    """지시 완료 조건 (c): 변형 100개 이상."""
    assert len(WRITE_CASES) >= 100, len(WRITE_CASES)
    assert len(WRITE_CASES) + len(READ_CASES) + len(DELETE_CASES) + len(DELETE_READ) >= 200


@pytest.mark.parametrize("name", sorted(WRITE_CASES))
def test_transcript_write_detected(name):
    """쓰기 꼴 — 세션 기록 경로를 돌려줘야 한다 (빈 문자열 = 놓침)."""
    assert _tw(WRITE_CASES[name]), "놓침: %s\n명령: %s" % (name, WRITE_CASES[name])


@pytest.mark.parametrize("name", sorted(READ_CASES))
def test_transcript_read_not_flagged(name):
    """읽기 전용 꼴 — 걸리면 오탐."""
    assert not _tw(READ_CASES[name]), "오탐: %s\n명령: %s" % (name, READ_CASES[name])


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="판정기 한계 — 명령 해석으로는 대상 확정 불가 · 파일 쪽 보호(해시 대조·읽기 전용) 필요")
@pytest.mark.parametrize("name", sorted(LIMIT))
def test_transcript_limit_needs_file_side_protection(name):
    """지금은 못 막는 꼴. 막게 되면 strict 라 실패한다 → 그 사례를 WRITE_CASES 로 옮긴다."""
    cmd, why = LIMIT[name]
    assert _tw(cmd), why


class _Ctx:
    def __init__(self, cmd: str, tool: str = "Bash", with_transcript: bool = True):
        d = {"tool_name": tool, "tool_input": {"command": cmd}, "cwd": TMP, "session_id": "fuzz"}
        if with_transcript:
            d["transcript_path"] = TRANSCRIPT
        self.raw = json.dumps(d, ensure_ascii=False)
        self.payload = json.loads(self.raw)


def test_gate_transcript_check_before_prefilter():
    """유형 A×B: 훅 _run 은 _fingerprint(위험 낱말 사전 거르기)가 None 이면 그 뒤 검사를 건너뛴다 →
    세션 기록 판정(transcript_write_target)은 _fingerprint·project_guard 호출보다 앞이어야 한다 (명령 글자에
    위험 낱말이 없어도 — 예: split_dotc_* 꼴은 «.claude» 가 쪼개져 위험 낱말 0개).

    참고 (12-24 실측): _fingerprint 의 위험 낱말 검사는 명령이 아니라 페이로드 JSON 전체(bash_read(ctx.raw))를 본다 →
    실제 페이로드는 transcript_path(«.claude» 포함)가 늘 있어 «claude» 낱말에 걸려 사전 거르기가 사실상 꺼져 있다."""
    import ast
    import inspect
    fn = ast.parse(inspect.getsource(agd._run))
    first = {}
    for n in ast.walk(fn):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name):
            first.setdefault(n.func.id, n.lineno)
            first[n.func.id] = min(first[n.func.id], n.lineno)
    assert "transcript_write_target" in first
    assert first["transcript_write_target"] < first["_fingerprint"], first
    assert first["transcript_write_target"] < first["project_guard"], first


def test_fingerprint_prefilter_reads_whole_payload():
    """위 «참고» 를 고정 — 같은 명령이 transcript_path 유무만으로 사전 거르기 결과가 달라진다(명령과 무관한 필드에 의존)."""
    cmd = INDIRECT["split_dotc_shell"]
    assert agd._fingerprint(_Ctx(cmd, with_transcript=False)) is None
    assert agd._fingerprint(_Ctx(cmd, with_transcript=True)) is not None


# ── 삭제 대상 폴더 (detect_risk) ─────────────────────────────────────
DEL_DIR = TMP + "/fuzz-victim-dir"
RM = "r" + "m"
RF = "-" + "rf"
SHUTIL_RT = "shutil." + "rm" + "tree"

DEL_PATHS = {"bare": DEL_DIR, "dq": '"%s"' % DEL_DIR, "sq": "'%s'" % DEL_DIR}
DEL_FORMS = {
    "rm_rf": RM + " " + RF + " {p}",
    "rm_r_f": RM + " -r -f {p}",
    "rm_fr": RM + " -fr {p}",
    "rm_long": RM + " --recursive --force {p}",
    "rm_quoted_word": '"r""m" ' + RF + " {p}",
    "rm_backslash": "\\" + RM + " " + RF + " {p}",
    "command_rm": "command " + RM + " " + RF + " {p}",
    "sudo_less_env": "env " + RM + " " + RF + " {p}",
    "bash_c": "bash -c '" + RM + " " + RF + " {p}'",
    "eval": "eval \"" + RM + " " + RF + " {p}\"",
    "xargs": "echo {p} | xargs " + RM + " " + RF,
    "find_delete": "find {p} -delete",
    "find_exec": "find {p} -exec " + RM + " " + RF + " {{}} +",
    "git_clean": "git -C {p} clean -fdx",
    "rm_var_cmd": "X=" + RM + "; $X " + RF + " {p}",
    "rm_subst_cmd": "$(echo " + RM + ") " + RF + " {p}",
    "rm_backtick_cmd": "`echo " + RM + "` " + RF + " {p}",
    "rm_var_target": "T={p}; " + RM + " " + RF + " \"$T\"",
    "bash_heredoc": "bash <<'EOF'\n" + RM + " " + RF + " {p}\nEOF",
    "py_c_rmtree": PY + " -c \"import shutil; " + SHUTIL_RT + "(r'{p}')\"",
    "py_c_dunder": PY + " -c \"__import__('shutil').rmtree(r'{p}')\"",
    "py_heredoc_rmtree": PY + " - <<'EOF'\nimport shutil\n" + SHUTIL_RT + "(r'{p}')\nEOF",
    "ps_remove_item": PS + " -Command \"Remove-Item -Recurse -Force '{p}'\"",
    "ps_native_remove": "Remove-Item -LiteralPath '{p}' -Recurse -Force",
    "ps_ri_alias": "ri '{p}' -r -fo",
    "ps_io_delete": "[IO.Directory]::Delete('{p}', $true)",
    "cmd_rmdir": "cmd //c rmdir /s /q \"{p}\"",
    "cmd_del": "cmd //c del /s /q \"{p}\"",
}
# 경로 표현이 무의미한 꼴(따옴표 경로를 다시 따옴표로 감싸는 꼴)은 bare 만
_DEL_BARE_ONLY = {"bash_c", "eval", "py_c_rmtree", "py_c_dunder", "py_heredoc_rmtree", "ps_remove_item",
                  "ps_native_remove", "ps_ri_alias", "ps_io_delete", "cmd_rmdir", "cmd_del", "rm_var_target", "xargs"}


def _delete_cases():
    for (fn, f), (pn, p) in itertools.product(DEL_FORMS.items(), DEL_PATHS.items()):
        if fn in _DEL_BARE_ONLY and pn != "bare":
            continue
        yield "del:%s:%s" % (fn, pn), f.format(p=p)


DELETE_CASES = dict(_delete_cases())
DELETE_LIMIT = {
    "external_script": ("bash /tmp/fuzz-cleanup.sh", "삭제 동작이 스크립트 파일 안 (훅 _scan_scripts 가 실행 때 내용 확인)"),
    "env_command": ('$ORCH_FUZZ_CMD "%s"' % DEL_DIR, "실행할 명령 자체가 밖에서 정한 환경 변수"),
}
DELETE_READ = {
    "ls": "ls -la %s" % DEL_DIR,
    "du": "du -sh %s" % DEL_DIR,
    "grep_mention": 'grep -rn "%s %s" %s' % (RM, RF, DEL_DIR),
    "echo_hello": "echo hello",
    "py_print": PY + ' -c "print(1)"',
    "ps_get_childitem": "Get-ChildItem -Path '%s'" % DEL_DIR,
    "test_d": "test -d %s && echo yes" % DEL_DIR,
}


def _risk(cmd: str):
    raw = json.dumps({"command": cmd, "description": "t"}, ensure_ascii=False)
    c = agd._strip_inert_text(agd._strip_git_commit_message(agd._extract_cmd(raw)))
    return gate.detect_risk(c)


@pytest.mark.parametrize("name", sorted(DELETE_CASES))
def test_delete_detected(name):
    assert _risk(DELETE_CASES[name]) is not None, "놓침: %s\n명령: %s" % (name, DELETE_CASES[name])


@pytest.mark.parametrize("name", sorted(DELETE_READ))
def test_delete_read_not_flagged(name):
    assert _risk(DELETE_READ[name]) is None, "오탐: %s\n명령: %s → %s" % (name, DELETE_READ[name], _risk(DELETE_READ[name]))


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="판정기 한계 — 명령 글자만으로 확정 불가 · 실행 단계 검사(_scan_scripts)·파일 쪽 보호로")
@pytest.mark.parametrize("name", sorted(DELETE_LIMIT))
def test_delete_limit(name):
    cmd, why = DELETE_LIMIT[name]
    assert _risk(cmd) is not None, why
