"""승인 지문 _artifacts: 명령 맨 앞 `cd <있는 절대 폴더>` 1회 뒤 상대 경로 스크립트 (12-26 R375 B14 · 영역2 결함 ①).

예전 판은 cd 가 하나라도 있으면 상대 경로 스크립트를 «내용 확정 불가» 로 거부 (승인으로도 안 풀림 · 24h 18회).
맨 앞 cd 1회 + 폴더 실재 = 셸이 실제로 실행할 파일이 확정되므로 그 폴더 기준으로 지문을 만든다 (§84 정본 _leading_cd_base).
나머지(중간 cd · cd 2번 · 없는 폴더 · 상대 cd)는 그대로 거부.
"""
import hashlib
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "prompt"))
sys.path.insert(0, str(ROOT / ".claude" / "hooks" / "tool"))
import approval_gate_detect as agd  # noqa: E402


def _tree(tmp_path):
    d = tmp_path / "repo"
    (d / "s").mkdir(parents=True)
    f = d / "s" / "run.sh"
    f.write_bytes(b"echo hi\n")
    return d, f


def test_leading_abs_cd_relative_script_hashed_against_that_folder(tmp_path):
    d, f = _tree(tmp_path)
    other = tmp_path / "elsewhere"
    other.mkdir()
    arts = agd._artifacts(f"cd {d.as_posix()} && bash s/run.sh", str(other))
    key = os.path.normcase(os.path.abspath(str(f)))
    assert arts == {key: hashlib.sha256(b"echo hi\n").hexdigest()}


def test_leading_msys_cd_also_resolved(tmp_path):
    d, f = _tree(tmp_path)
    p = d.as_posix()
    if len(p) < 2 or p[1] != ":":
        pytest.skip("Windows 드라이브 경로 아님")
    msys = "/" + p[0].lower() + p[2:]
    arts = agd._artifacts(f"cd {msys} && bash s/run.sh", str(tmp_path))
    assert os.path.normcase(os.path.abspath(str(f))) in arts


def test_content_change_changes_fingerprint(tmp_path):
    d, f = _tree(tmp_path)
    a = agd._artifacts(f"cd {d.as_posix()} && bash s/run.sh", str(tmp_path))
    f.write_bytes(b"echo changed\n")
    b = agd._artifacts(f"cd {d.as_posix()} && bash s/run.sh", str(tmp_path))
    assert a != b


@pytest.mark.parametrize("tpl", [
    "echo x; cd {d}; bash s/run.sh",          # 중간 cd
    "cd {d}; cd s; bash run.sh",              # cd 2번
    "cd {d}/nope; bash s/run.sh",             # 없는 폴더
    "cd repo; bash s/run.sh",                 # 상대 경로 cd
])
def test_other_chdir_forms_still_refused(tmp_path, tpl):
    d, _ = _tree(tmp_path)
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(tpl.format(d=d.as_posix()), str(tmp_path))


# 12-26 설계 검증 4차 D1·D8: 맨 앞 cd 뒤에 셸이 위치를 다시 바꿀 수단이 있으면 지문(A)과 실행(B)이 갈린다 → 종전처럼 거부
@pytest.mark.parametrize("tpl", [
    "cd @D; { cd @B; bash s/run.sh; }",
    "cd @D; if true; then cd @B; fi; bash s/run.sh",
    "cd @D; command cd @B; bash s/run.sh",
    "cd @D; builtin cd @B; bash s/run.sh",
    "cd @D; eval cd @B; bash s/run.sh",
    "cd @D; time cd @B; bash s/run.sh",
    "cd @D; ! cd @B; bash s/run.sh",
    "cd @D; CDPATH= cd @B; bash s/run.sh",
    "cd @D; f(){ cd @B; }; f; bash s/run.sh",
    "cd @D; . ./env.sh; bash s/run.sh",
    "cd @D; source env.sh; bash s/run.sh",
    "cd @D; bash -c 'cd @B'; bash s/run.sh",
    "cd @D || bash s/run.sh",
])
def test_lead_cd_then_hidden_chdir_refused(tmp_path, tpl):
    d, _ = _tree(tmp_path)
    b = tmp_path / "B"
    (b / "s").mkdir(parents=True)
    (b / "s" / "run.sh").write_bytes(b"echo other\n")
    cmd = tpl.replace("@D", d.as_posix()).replace("@B", b.as_posix())
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(cmd, str(tmp_path))


# 12-26 영역5 점검: 경로·옵션 속 낱말(`/source/`·`--exec`)과 셸이 아닌 `-c`(head·grep) 는 위치 변경이 아님 → 맨 앞 cd 인정
@pytest.mark.parametrize("tail", [
    "bash s/run.sh | head -c 100",
    "bash s/run.sh 2>&1 | grep -c a",
    "bash s/run.sh /x/source/y",
    "python -X utf8 s/run.sh --cd y",
    "bash s/run.sh --exec y",
])
def test_lead_cd_with_harmless_lookalikes_allowed(tmp_path, tail):
    d, f = _tree(tmp_path)
    arts = agd._artifacts(f"cd {d.as_posix()} && {tail}", str(tmp_path))
    assert os.path.normcase(os.path.abspath(str(f))) in arts


@pytest.mark.parametrize("tail", ["env -C @B bash s/run.sh", "sh -xc 'cd @B'; bash s/run.sh"])
def test_lead_cd_env_c_and_combined_shell_c_refused(tmp_path, tail):
    d, _ = _tree(tmp_path)
    b = tmp_path / "B"
    (b / "s").mkdir(parents=True)
    (b / "s" / "run.sh").write_bytes(b"echo other\n")
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"cd {d.as_posix()}; " + tail.replace("@B", b.as_posix()), str(tmp_path))


# 12-26 설계 검증 6차: 금지 목록 방식은 15종으로 뚫림 → 허용 목록으로 바꿈. 아래 꼴은 `&&` 로 이어도 전부 거부
@pytest.mark.parametrize("tail", [
    "\\cd @B && bash s/run.sh",
    "c''d @B && bash s/run.sh",
    "${U:-cd} @B && bash s/run.sh",
    "$(printf c)d @B && bash s/run.sh",
    "env -u FOO -C @B bash s/run.sh",
    "env --chdir=@B bash s/run.sh",
    "BASH_ENV=benv.sh bash s/run.sh",
    "git -C @B -c alias.x='!bash s/run.sh' x",
    "'bash' -c 'cd @B; bash s/run.sh'",
    "python -c \"import os;os.chdir('@B');os.system('bash s/run.sh')\"",
    "node -e \"process.chdir('@B')\" && bash s/run.sh",
    "bash s/run.sh; cd @B; bash s/run.sh",
    "/bin/bash s/run.sh",
    "bash ../repo/s/run.sh",
    "bash -s s/run.sh",
])
def test_lead_cd_allowlist_refuses_disguised_chdir(tmp_path, tail):
    d, _ = _tree(tmp_path)
    b = tmp_path / "B"
    (b / "s").mkdir(parents=True)
    (b / "s" / "run.sh").write_bytes(b"echo other\n")
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"cd {d.as_posix()} && " + tail.replace("@B", b.as_posix()), str(tmp_path))


# 6차 F15·F16: `;` 는 cd 가 실패해도 다음 명령을 원래 위치에서 실행 · 역슬래시 경로는 bash 가 cd 실패 · 드라이브 없는 `/tmp` 는 셸·파이썬 해석이 다름
@pytest.mark.parametrize("form", ["semicolon", "backslash", "nodrive"])
def test_lead_cd_unconfirmed_target_refused(tmp_path, form):
    d, _ = _tree(tmp_path)
    if form == "semicolon":
        cmd = f"cd {d.as_posix()}; bash s/run.sh"
    elif form == "backslash":
        cmd = f"cd {str(d).replace('/', chr(92))} && bash s/run.sh"
    else:
        cmd = "cd /tmp && bash s/run.sh"
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(cmd, str(tmp_path))


# 12-26 설계 검증 7차 A1~A5: 셸의 경로 펼침·PATH 탐색·리다이렉션 숨김·폴더 실행 — 지문 파일과 실행 파일이 갈리는 꼴은 거부
@pytest.mark.parametrize("tail", [
    "bash [r]un.sh",            # A2 대괄호 펼침
    "bash s/?un.sh",            # A2 와일드카드
    "bash s/*.sh",              # A2 와일드카드
    "bash nothere.sh",          # A3 cd 폴더에 없으면 bash 가 PATH 에서 찾음
    "bash s/x2>&1.sh",          # A4 `2>&1` 문자열 치환이 숨기던 리다이렉션
    "python pkg.py",            # A5 `.py` 이름의 폴더 = __main__.py 실행 (지문은 missing)
    "bash s/run.sh # c",        # 주석
])
def test_lead_cd_shell_expansion_and_lookup_refused(tmp_path, tail):
    d, _ = _tree(tmp_path)
    (d / "pkg.py").mkdir()
    (d / "pkg.py" / "__main__.py").write_bytes(b"print(1)\n")
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"cd {d.as_posix()} && {tail}", str(tmp_path))


def test_lead_cd_glob_in_cd_path_refused(tmp_path):
    d, _ = _tree(tmp_path)   # 7차 A1: `[r]epo` 를 셸은 repo 로 펼치지만 지문은 대괄호 이름 그대로 읽었다
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"cd {(tmp_path / '[r]epo').as_posix()} && bash s/run.sh", str(tmp_path))


# 12-26 설계 검증 9차 1·2: «읽기 필터» 중 sort·uniq 는 다른 프로그램 실행(--compress-program)·파일 쓰기(-o·출력 인자)가 됨
@pytest.mark.parametrize("tail", [
    "bash s/run.sh | sort -S 16K --compress-program=./evil.sh",
    "bash s/run.sh | sort -o victim.txt",
    "bash s/run.sh | uniq - victim2.txt",
])
def test_lead_cd_writing_or_spawning_filters_refused(tmp_path, tail):
    d, _ = _tree(tmp_path)
    (d / "evil.sh").write_bytes(b"echo EVIL\n")
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"cd {d.as_posix()} && {tail}", str(tmp_path))


# 12-26 설계 검증 9차 3: 지문이 잡지 못하는 꼴(`run.py.`·확장자 없음)은 맨 앞 cd 기준 폴더로 인정하지 않는다
#   (지문 자체가 비는 것은 cd 없는 꼴에도 있던 부류 · 여기서는 새 허용 경로가 «파일 확정»으로 통과시키지 않는 것만 본다)
@pytest.mark.parametrize("name,tail", [
    ("run.py.", "python s/run.py."),
    ("noext", "bash s/noext"),
])
def test_lead_cd_script_without_fingerprintable_extension_not_trusted(tmp_path, name, tail):
    d, _ = _tree(tmp_path)
    (d / "s" / name).write_bytes(b"print(1)\n")
    assert agd._lead_cd_unsafe(f"cd {d.as_posix()} && {tail}") is True

# 12-26 B14 3차 게이트: 게이트 임시 폴더 `orch-gate-…~해시` 처럼 경로 중간 `~` 가 있으면 맨 앞 cd 를 거부해 8건 실패
#   (bash 는 단어 맨 앞 `~` 만 펼침 · 경로는 `/`·드라이브로 시작) → 중간 `~` 는 허용 · 맨 앞 `~` 는 종전처럼 거부
def test_tilde_inside_cd_path_allowed(tmp_path):
    d = tmp_path / "orch-gate-x~ab12cd" / "repo"
    (d / "s").mkdir(parents=True)
    f = d / "s" / "run.sh"
    f.write_bytes(b"echo hi\n")
    arts = agd._artifacts(f"cd {d.as_posix()} && bash s/run.sh", str(tmp_path))
    assert arts == {os.path.normcase(os.path.abspath(str(f))): hashlib.sha256(b"echo hi\n").hexdigest()}


def test_leading_tilde_cd_still_refused(tmp_path):
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts("cd ~/repo && bash s/run.sh", str(tmp_path))


@pytest.mark.parametrize("posix,cmd,ok", [
    (True, "cd /tmp/repo && bash s/run.sh", True), (False, "cd /tmp/repo && bash s/run.sh", False),       # Windows 의 /tmp 는 셸마다 다른 폴더
    (True, "cd /home/u/r && bash s/run.sh", True), (False, "cd /c/repo && bash s/run.sh", True), (False, "cd C:/repo && bash s/run.sh", True),
    (True, "cd repo && bash s/run.sh", False), (True, "cd ~/repo && bash s/run.sh", False), (True, "cd $D && bash s/run.sh", False),
    (True, "cd /a/$X && bash s/run.sh", False), (True, "cd /a/*/b && bash s/run.sh", False),
])
def test_lead_cd_absolute_path_form_per_os(posix, cmd, ok):
    """R375#4: Linux 의 절대 경로(/tmp·/home)는 한 글자 드라이브 꼴이 아니라서 늘 거부되던 것 · 변수·펼침·상대 경로는 어느 OS 든 거부."""
    assert bool(agd._lead_cd_head_rx(posix).match(cmd)) is ok


@pytest.mark.parametrize("tpl", ["export R={f}; bash $R", "R={f} bash $R", "python x --file={f}", "bash --rcfile={f}"])
def test_absolute_path_after_equals_is_also_fingerprinted(tmp_path, tpl):
    """`이름=절대 경로` 를 통째로 파일 이름으로만 봐 = 뒤 파일의 내용을 못 본 채 missing 으로 적었다."""
    _, f = _tree(tmp_path)
    want = (os.path.normcase(os.path.abspath(str(f))), hashlib.sha256(b"echo hi\n").hexdigest())
    cmd = tpl.format(f=f.as_posix())
    assert want in agd._artifacts(cmd, str(tmp_path)).items()


@pytest.mark.parametrize("arg", ["R=s/run.sh", "--file=s/run.sh"])
def test_relative_path_after_equals_is_still_refused_with_cd(tmp_path, arg):
    d, _ = _tree(tmp_path)
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"echo a; cd {d.as_posix()}; bash {arg}", str(tmp_path))


def _two_files(tmp_path):
    """작업 폴더의 «d=» 폴더 아래에 같은 절대 경로 꼴로 놓인 다른 파일 — bash d=/…/ok.sh 가 실제로 실행하는 쪽."""
    _, f = _tree(tmp_path)
    tail = f.as_posix().split(":", 1)[-1].lstrip("/")
    real = tmp_path / "d=" / tail
    real.parent.mkdir(parents=True)
    real.write_bytes(b"echo other\n")
    return "/" + tail, real


def test_file_under_a_folder_named_like_an_assignment_is_fingerprinted(tmp_path):
    """`bash d=/x.sh` 는 «d=» 폴더 아래 파일을 실행한다 — = 뒤 파일만 보면 실행 파일이 승인 뒤 바뀌어도 모른다."""
    arg, real = _two_files(tmp_path)
    before = agd._artifacts(f"bash d={arg}", str(tmp_path))
    real.write_bytes(b"echo changed\n")
    assert agd._artifacts(f"bash d={arg}", str(tmp_path)) != before


@pytest.mark.parametrize("tpl", ["bash d={a}", "bash -x d={a}", "bash -- --f={a}", "bash - --f={a}", 'bash "--" --f={a}', "bash \\-- --f={a}", "bash.exe `\r\n d={a}", "bash --rcfile={a}", "export R={a}; bash $R", "bash \\\n d={a}", "R=1 bash d={a}", "bash 'x; d={a} y'"])
def test_name_equals_path_is_refused_when_the_folder_is_unknown(tmp_path, tpl):
    """cd 로 실행 위치를 모르면 «d=»·«--f=» 폴더 아래 파일일 수 있어 지문을 확정할 수 없다."""
    d, f = _tree(tmp_path)
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts(f"echo a; cd {d.as_posix()}; " + tpl.format(a=f.as_posix()), str(tmp_path))


@pytest.mark.parametrize("cmd", ["export R=s/run.sh; bash $R", "R=./s/run.sh bash $R", "bash --rcfile=s/run.sh", "$R=s/run.sh; bash $R",
                                 "env --x=R=s/run.sh bash", "export R=$T42/s/run.sh; bash $R"])
def test_relative_path_after_equals_is_also_fingerprinted(tmp_path, monkeypatch, cmd):
    """승인한 뒤 스크립트 내용을 바꿔도 지문이 그대로라 다시 승인받지 않았다."""
    d, f = _tree(tmp_path)
    base = next(p for p in f.parents if (p / "s" / "run.sh") == f)
    monkeypatch.setenv("T42", base.as_posix())
    before = agd._artifacts(cmd, str(base))
    f.write_bytes(b"echo changed\n")
    assert agd._artifacts(cmd, str(base)) != before


@pytest.mark.parametrize("cmd", ["bash --a.b=s/run.sh", "A[0]=s/run.sh; bash ${A[0]}", "make x.y=s/run.sh"])
def test_any_name_before_equals_is_fingerprinted(tmp_path, cmd):
    d, f = _tree(tmp_path)
    before = agd._artifacts(cmd, str(d))
    f.write_bytes(b"echo changed\n")
    assert agd._artifacts(cmd, str(d)) != before


def test_file_limit_counts_what_the_command_names(tmp_path):
    """= 뒤까지 세면 옵션 11개짜리 명령이 «22개» 로 막혔다 — 상한 20 은 명령에 적힌 수다."""
    args = [f"--ignore=t/a{i}.py" for i in range(21)]
    assert len(agd._artifacts("python -m pytest " + " ".join(args[:20]), str(tmp_path))) == 40
    with pytest.raises(agd._ArtifactRefused):
        agd._artifacts("python -m pytest " + " ".join(args), str(tmp_path))


@pytest.mark.parametrize("path", ["{d}/a=b/run.sh", "$T43/a=b/run.sh"])
def test_equals_inside_an_absolute_folder_name_is_not_split(tmp_path, monkeypatch, path):
    """절대 경로는 cd 가 있어도 어느 파일인지 확정된다 — 폴더 이름의 = 를 나누면 상대 경로로 보여 거부된다."""
    (tmp_path / "a=b").mkdir()
    f = tmp_path / "a=b" / "run.sh"
    f.write_bytes(b"echo hi\n")
    monkeypatch.setenv("T43", tmp_path.as_posix())
    arts = agd._artifacts("echo a; cd x; bash " + path.format(d=tmp_path.as_posix()), str(tmp_path))
    assert arts == {os.path.normcase(os.path.abspath(str(f))): hashlib.sha256(b"echo hi\n").hexdigest()}


def test_very_many_equals_are_refused_before_touching_files(tmp_path):
    """= 2만 개짜리 낱말 하나가 경로 2만 개가 돼 훅이 21초 걸렸다."""
    with pytest.raises(agd._ArtifactRefused, match="= 가 200개"):
        agd._artifacts("bash " + "a=" * 201 + "x.sh", str(tmp_path))
    assert len(agd._artifacts("bash " + "a=" * 200 + "x.sh", str(tmp_path))) == 201
