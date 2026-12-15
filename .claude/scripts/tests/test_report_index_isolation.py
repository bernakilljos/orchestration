"""R375 641ed5fa: 보고서 전용 별도 인덱스 게시 — 기본 인덱스의 무관한 코드·만료 게이트에 막히지 않되,
코드 혼입·변수/없는 경로·비밀값은 그대로 차단 (임시 저장소에서만 · 실제 저장소 커밋 X)."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tests._gitkit
from tests._gitkit import init_repo  # noqa: E402 — R824 공통 git 저장소(복사) · 12-15 적용 확대

KIT = Path(__file__).resolve().parents[3]
VERB = "git " + "commit"


def _repo(tmp_path):
    r = tmp_path / "repo"
    (r / ".claude" / "hooks").mkdir(parents=True)
    (r / ".claude" / "scripts" / "lib").mkdir(parents=True)
    (r / ".claude" / "state").mkdir(parents=True)
    (r / ".ai-collab" / "reports").mkdir(parents=True)
    (r / "plugins").mkdir()                                                # kit 프로젝트 표시 (훅 가드)
    for h in ("pre-commit-full-check.sh", "secret-scan.sh"):
        shutil.copy(KIT / ".claude" / "hooks" / h, r / ".claude" / "hooks" / h)
    # 12-12 ChatGPT BATCH11 c72f «검사기 3종»: 셋째 검사기(sec_scan gitleaks 쪽)도 같은 반례에 넣는다 (plugins 표식 = 그 훅의 프로젝트 가드)
    (r / "plugins" / "sec_scan" / "hooks").mkdir(parents=True)
    shutil.copy(KIT / "plugins" / "sec_scan" / "hooks" / "pre-commit-secrets.sh", r / ".claude" / "hooks" / "pre-commit-secrets.sh")
    (r / ".claude" / "scripts" / "lib" / "independent_verifier.py").write_text("# 게이트 대상 존재 표시\n", encoding="utf-8")
    g = lambda *a, env=None: subprocess.run(["git", *a], cwd=r, capture_output=True, text=True, env=env, check=True)
    g("init", "-q")
    g("config", "user.email", "t@t")
    g("config", "user.name", "t")
    (r / "a.md").write_text("ok\n", encoding="utf-8")
    g("add", "-A")
    g("commit", "-qm", "init")
    return r, g


def _idx(r, g, name, files):
    p = (r.parent / ("idx_" + name)).as_posix()
    env = dict(os.environ, GIT_INDEX_FILE=p)
    g("read-tree", "HEAD", env=env)
    g("add", *files, env=env)
    return p


def _bash():
    """Windows CI 의 PATH 첫 bash 는 Cygwin(경로·환경 해석 다름 → 훅 rc 1 · a29b2271 CI 실패 2건) — 기존 시험들과 같은 정본(find_bash · Git Bash) 재사용."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("orca_10min_loop_rix", KIT / ".claude" / "scripts" / "orca-10min-loop.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.find_bash() or "bash"


def _hook(r, hook, cmd):
    raw = json.dumps({"tool_input": {"command": cmd}}, ensure_ascii=False)
    bash = _bash()
    p = subprocess.run([bash, str(r / ".claude" / "hooks" / hook)], input=raw, capture_output=True, text=True,
                       encoding="utf-8", cwd=r, env=dict(os.environ, CLAUDE_PROJECT_DIR=str(r)))
    rc = 2 if (p.returncode == 2 or '"deny"' in p.stdout) else p.returncode
    if rc not in (0, 2):                                   # 37211dd4: 예상 밖 rc(종전 CI 의 1) = 원인 출력을 잃지 않게 그대로 드러냄
        raise AssertionError(f"훅 {hook} rc={p.returncode} bash={bash}\nstdout={p.stdout[-800:]}\nstderr={p.stderr[-1500:]}")
    return rc


def test_report_only_index_passes_while_main_index_has_ungated_code(tmp_path):
    r, g = _repo(tmp_path)
    (r / "tool.py").write_text("x = 1\n", encoding="utf-8")
    g("add", "tool.py")                                                    # 기본 인덱스 = 게이트 기록 없는 코드
    (r / ".ai-collab" / "reports" / "R1.md").write_text("보고\n", encoding="utf-8")
    (r / ".ai-collab" / "state.json").write_text("{}\n", encoding="utf-8")
    rep = _idx(r, g, "rep", [".ai-collab/reports/R1.md", ".ai-collab/state.json"])
    mix = _idx(r, g, "mix", [".ai-collab/reports/R1.md", "tool.py"])
    H = "pre-commit-full-check.sh"
    assert _hook(r, H, f"GIT_INDEX_FILE={rep} {VERB} -m r") == 0          # 보고서만 = 통과 (state.json 은 코드 아님)
    assert _hook(r, H, f"{VERB} -m r") == 2                                # 기본 인덱스 코드 = 종전대로 게이트 필수
    assert _hook(r, H, f"GIT_INDEX_FILE={mix} {VERB} -m r") == 2          # 별도 인덱스에 코드 혼입 = 차단
    assert _hook(r, H, f"GIT_INDEX_FILE=$X {VERB} -m r") == 2             # 변수 경로 = 인정 안 함
    assert _hook(r, H, f"GIT_INDEX_FILE={rep}.none {VERB} -m r") == 2     # 없는 파일 = 인정 안 함
    st = subprocess.run(["git", "diff", "--cached", "--name-only"], cwd=r, capture_output=True, text=True).stdout.split()
    assert st == ["tool.py"]                                               # 기본 인덱스 불변


def test_secret_in_report_only_index_is_still_blocked(tmp_path):
    r, g = _repo(tmp_path)
    (r / ".ai-collab" / "reports" / "R1.md").write_text("token ghp_" + "A" * 36 + "\n", encoding="utf-8")
    (r / ".ai-collab" / "reports" / "R2.md").write_text("깨끗\n", encoding="utf-8")
    leak = _idx(r, g, "leak", [".ai-collab/reports/R1.md"])
    clean = _idx(r, g, "clean", [".ai-collab/reports/R2.md"])
    assert _hook(r, "secret-scan.sh", f"GIT_INDEX_FILE={leak} {VERB} -m r") == 2   # 수정 전엔 접두사 때문에 검사 0 (통과)
    assert _hook(r, "secret-scan.sh", f"GIT_INDEX_FILE={clean} {VERB} -m r") == 0


def test_de63_all_checkers_refuse_ambiguous_index_forms(tmp_path):
    """de635b7d P0: 커밋 훅·비밀값 검사(secret-scan.sh) 같은 형식만 인정 — 따옴표·공백·변수 든 GIT_INDEX_FILE 은
    기본 인덱스로 대신 검사하지 않고 둘 다 차단 (검사기마다 다른 인덱스를 보는 불일치 제거) · 정상 형식은 둘 다 통과."""
    r, g = _repo(tmp_path)
    (r / ".ai-collab" / "reports" / "R1.md").write_text("보고\n", encoding="utf-8")
    ok_idx = _idx(r, g, "ok", [".ai-collab/reports/R1.md"])
    sp_dir = r.parent / "공백 폴더"
    sp_dir.mkdir()
    sp_idx = (sp_dir / "idx").as_posix()
    shutil.copy(ok_idx, sp_idx)
    forms = [f'GIT_INDEX_FILE="{ok_idx}" {VERB} -m r',      # 따옴표
             f"GIT_INDEX_FILE='{ok_idx}' {VERB} -m r",      # 작은따옴표
             f"GIT_INDEX_FILE={sp_idx} {VERB} -m r",        # 공백 경로(따옴표 없이 = 잘림)
             f'GIT_INDEX_FILE="{sp_idx}" {VERB} -m r',      # 공백 경로 따옴표
             f"GIT_INDEX_FILE=$I {VERB} -m r"]              # 변수
    for cmd in forms:
        assert _hook(r, "pre-commit-full-check.sh", cmd) == 2, cmd
        assert _hook(r, "secret-scan.sh", cmd) == 2, cmd
        assert _hook(r, "pre-commit-secrets.sh", cmd) == 2, cmd
    good = f"GIT_INDEX_FILE={ok_idx} {VERB} -m r"
    assert _hook(r, "pre-commit-full-check.sh", good) == 0 and _hook(r, "secret-scan.sh", good) == 0


def test_c72f_secret_scan_covers_every_publish_form(tmp_path, monkeypatch):
    """R375 c72fa645 (12-10): 입구(tool/secret_scan.py)와 본체(secret-scan.sh)가 함께 — 명령 모양이 달라도 비밀값은 막고 깨끗하면 통과.
    수정 전: cd·add 접두사, git -C, 환경 변수, 따옴표 든 별도 인덱스에서 검사 0."""
    import sys
    from types import SimpleNamespace
    monkeypatch.syspath_prepend(str(KIT / ".claude" / "hooks" / "prompt"))
    monkeypatch.syspath_prepend(str(KIT / ".claude" / "hooks" / "tool"))
    sys.modules.pop("secret_scan", None)
    import secret_scan
    r, g = _repo(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    init_repo(other, user=None)
    key = "token gh" + "p_" + "A" * 36 + "\n"

    def both(cmd):
        ctx = SimpleNamespace(raw=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}}, ensure_ascii=False))
        return _hook(r, "secret-scan.sh", cmd) if secret_scan.run(ctx) is not None else 0

    R, O = r.as_posix(), other.as_posix()
    forms = [f"{VERB} -m x", f"cd {R} && {VERB} -m x", f'cd "{R}" && {VERB} -m "y z"', f"git -C {R} " + "commit -m x",
             "git -c user.name=a " + "commit -m x", f"GIT_AUTHOR_NAME=a {VERB} -m x", "git status\n" + f"{VERB} -m x",
             "git status && git " + "push origin main"]
    for cmd in forms:
        assert both(cmd) == 0, cmd                         # 깨끗한 저장소 = 통과
    (r / "leak.txt").write_text(key, encoding="utf-8")
    adds = [f"git add leak.txt && {VERB} -m x", f"git add -A; {VERB} -m x", f'git add "leak.txt" && {VERB} -m x']
    for cmd in adds:
        assert both(cmd) == 2, cmd                         # 같은 명령 안에서 add 한 비밀값
    assert both(f"git add a.md && {VERB} -m x") == 0       # 추가하지 않은 파일 때문에 막지 않음
    g("add", "leak.txt")
    for cmd in forms:
        assert both(cmd) == 2, cmd
    assert both(f"git -C {O} " + "commit -m x") == 2       # 검토 f48ff9d4: 시작 위치 저장소에 비밀값이 스테이징돼 있으면 함께 막음(보수적)
    for cmd in (f'echo "{VERB}"', f"grep '{VERB}' a.md", "git log --oneline"):
        assert both(cmd) == 0, cmd                         # 실행이 아닌 언급
    g("commit", "-qm", "seed")
    (r / "a.md").write_text(key, encoding="utf-8")
    assert both(f"{VERB} -am x") == 2 and both(f"{VERB} --amend -m x") == 0


def test_f48f_scan_reads_staged_blob_and_every_repo(tmp_path):
    """검토 f48ff9d4 (c72fa645): 커밋될 내용 = 스테이징 blob — 작업 폴더와 다를 때 양방향 · 여러 저장소 · 위치 확정 불가 = 차단."""
    r, g = _repo(tmp_path)
    H, key = "secret-scan.sh", "token gh" + "p_" + "A" * 36 + "\n"
    (r / "a.md").write_text(key, encoding="utf-8")
    g("add", "a.md")
    (r / "a.md").write_text("지움\n", encoding="utf-8")                      # 작업 폴더에서만 제거 — 커밋에는 남아 있음
    assert _hook(r, H, f"{VERB} -m x") == 2
    g("add", "a.md")
    (r / "a.md").write_text(key, encoding="utf-8")                          # 커밋에는 없고 작업 폴더에만 있음
    assert _hook(r, H, f"{VERB} -m x") == 0
    assert _hook(r, H, f"git add a.md && {VERB} -m x") == 2
    g("checkout", "--", "a.md")
    (r / "한글 파일.md").write_text(key, encoding="utf-8")
    g("add", "한글 파일.md")
    assert _hook(r, H, f"{VERB} -m x") == 2                                  # 한글·공백 이름도 blob 으로 검사
    g("rm", "-q", "--cached", "한글 파일.md")
    (r / "한글 파일.md").unlink()
    two = tmp_path / "two"
    two.mkdir()
    q = lambda *a: subprocess.run(["git", *a], cwd=two, check=True, capture_output=True)
    q("init", "-q")
    (two / "k.txt").write_text(key, encoding="utf-8")
    q("add", "k.txt")
    R, T = r.as_posix(), two.as_posix()
    for cmd in (f"git -C {T} " + "commit -m x && " + f"git -C {R} " + "commit -m y", f"cd {T} && {VERB} -m x && cd {R} && {VERB} -m y"):
        assert _hook(r, H, cmd) == 2, cmd                                    # 마지막 저장소만 보던 빈틈
    assert _hook(r, H, f"cd {R} && {VERB} -m x") == 0
    for cmd in (f'cd "$DIR" && {VERB} -m x', f"cd {R}/none && {VERB} -m x"):
        assert _hook(r, H, cmd) == 2, cmd


def test_c72f_compound_command_cannot_hide_second_index(tmp_path):
    """c72fa645 (검토 ac9357d0 «복합 명령 동일 인덱스»): 한 명령에 별도 인덱스 커밋과 다른 커밋이 함께 있으면 검사기는 첫 인덱스만 보았다 —
    둘째 커밋의 비밀값·미검증 코드가 검사 없이 들어감 → 세 검사기 모두 차단 · 별도 인덱스 커밋 하나만이면 종전대로 통과."""
    r, g = _repo(tmp_path)
    (r / ".ai-collab" / "reports" / "R1.md").write_text("보고\n", encoding="utf-8")
    clean = _idx(r, g, "clean", [".ai-collab/reports/R1.md"])
    (r / "leak.md").write_text("token gh" + "p_" + "A" * 36 + "\n", encoding="utf-8")
    leak = _idx(r, g, "leak", ["leak.md"])
    one, two = f"GIT_INDEX_FILE={clean} {VERB} -m a", f"GIT_INDEX_FILE={leak} {VERB} -m b"
    g("add", "leak.md")                                                        # 기본 인덱스에도 비밀값
    hooks = ["secret-scan.sh", "pre-commit-full-check.sh"]
    for h in hooks + ["pre-commit-secrets.sh"]:
        if h in hooks:
            assert _hook(r, h, one) == 0, h
        for cmd in (f"{one} && {two}", f"{two} && {one}", f"{one}; {VERB} -m c", f"{one} && git -c user.name=a " + "commit -m c",
                    f"{one}\n{VERB} -m c"):
            assert _hook(r, h, cmd) == 2, (h, cmd)
