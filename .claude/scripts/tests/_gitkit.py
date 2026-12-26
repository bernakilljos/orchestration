"""시험용 git 저장소 공통 생성 (R824 · 2026-12-14).

왜: 시험 49개 파일이 저장소마다 `git init` + `config` 2회 = 프로세스 3개(+ 첫 commit 2개)를 띄웠다.
실측(게이트 부하 중 p50): 새로 만들기 1051ms · 미리 만든 원본 복사 119ms. Defender·프로세스 생성 비용이 큰 Windows 에서 특히 크다.
방식: 같은 인자의 저장소는 프로세스(=xdist 일꾼)당 한 번만 진짜 git 으로 만들고, 그다음부터는 폴더째 복사한다.
       복사본은 시험마다 독립 (공유 상태 없음) · 원본은 일꾼 종료 때 지운다.
       선례: test_r325_ai_collab._repo (2026-12-01 · 같은 방식으로 49개 시험 단축).

쓰지 말 것: `git init` 자체·`.git` 생성 시점·훅 샘플·기본 브랜치 결정 등 «초기화 동작» 을 검증하는 시험
(예: test_r375_a56d_vcs_axes2 의 init → rm .git → init 시나리오) — 그런 시험은 진짜 git init 을 그대로 부른다.
"""
from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
from pathlib import Path

_TPL: dict[tuple, Path] = {}
_BASE: list[Path] = []


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def _base() -> Path:
    if not _BASE:
        # 12-15: 템플릿을 회귀 전용 폴더(<TEMP>\pytest-of-<사용자>) 아래에 둔다 — defender-test-exclusion.ps1 의 승인된
        #   검사 제외 범위 안이라 템플릿 생성·복사 때 실시간 검사 비용이 없음 (TEMP 바로 아래 gitkit-tpl-* 는 제외 밖) ·
        #   폴더를 못 만들면 종전 위치 (시험은 그대로 동작)
        parent = None
        try:
            import getpass
            parent = Path(tempfile.gettempdir()) / f"pytest-of-{getpass.getuser()}"
            parent.mkdir(exist_ok=True)
        except Exception:  # noqa: BLE001
            parent = None
        b = Path(tempfile.mkdtemp(prefix="gitkit-tpl-", dir=str(parent) if parent else None))
        _BASE.append(b)
        atexit.register(shutil.rmtree, str(b), True)
    return _BASE[0]


def _build(dst: Path, bare: bool, branch: str | None, user: tuple[str, str] | None, commit: bool) -> None:
    dst.mkdir(parents=True)
    args = ["init", "-q"] + (["--bare"] if bare else []) + (["-b", branch] if branch else [])
    _git(dst, *args)
    if user:
        _git(dst, "config", "user.name", user[0])
        _git(dst, "config", "user.email", user[1])
    if commit and not bare:
        (dst / "README.txt").write_text("init\n", encoding="utf-8")
        _git(dst, "add", "-A")
        _git(dst, "commit", "-q", "-m", "init")


def init_repo(dst: Path | str, *, bare: bool = False, branch: str | None = None,
              user: tuple[str, str] | None = ("t", "t@t"), commit: bool = False) -> Path:
    """`dst` 에 git 저장소를 만든다 (`git init [-b branch]` + user 설정 [+ README 첫 commit] 과 같은 결과).

    dst 가 이미 있으면 그 안의 기존 파일은 그대로 두고 `.git`(bare 면 저장소 내용)만 채운다 — `git init` 과 같은 동작.
    이미 저장소이거나(commit=True 일 때) README.txt 가 있으면 FileExistsError (덮어쓰기 대신 거부).
    """
    dst = Path(dst)
    # R375 리뷰 bd1da889: 템플릿 복사는 기존 저장소·기존 파일을 덮어쓸 수 있다 → 그런 대상은 거부 (조용한 덮어쓰기 X)
    #   ① 이미 저장소(.git · bare 면 HEAD) — git init 은 기존 저장소를 «재초기화» 할 뿐 설정·참조를 바꾸지 않는데 복사는 덮어씀
    #   ② commit=True 이고 README.txt 가 이미 있음 — 템플릿의 첫 커밋 파일이 사용자 파일을 바꿈
    if dst.exists():
        if (dst / ".git").exists() or (bare and (dst / "HEAD").exists()):
            raise FileExistsError(f"init_repo: 이미 git 저장소 — 템플릿으로 덮어쓰지 않음 (진짜 git init 을 쓰세요): {dst}")
        if commit and not bare and (dst / "README.txt").exists():
            raise FileExistsError(f"init_repo: 기존 README.txt 와 템플릿 첫 커밋 파일 충돌: {dst}")
    key = (bare, branch, user, commit)
    tpl = _TPL.get(key)
    if tpl is None or not tpl.exists():
        tpl = _base() / f"t{len(_TPL)}"
        _build(tpl, bare, branch, user, commit)
        _TPL[key] = tpl
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copytree(tpl, dst, dirs_exist_ok=True)
    return dst


def git_bash() -> str:
    """시험에서 부를 Git bash 절대 경로 (12-27 R375#4 CI 실측).

    왜: `subprocess.run(["bash", …])` 는 Windows CreateProcess 가 PATH 보다 System32 를 먼저 찾아,
    CI 러너의 WSL 안내용 `System32\\bash.exe` 껍데기를 실행했을 것으로 추정 [추정 · CI 원문 로그 미열람 · 회복은 push 뒤 확인]
    → 이 PC 는 통과·CI 만 실패 (12-25~26 Test Matrix 10회 [확인]).
    규칙은 `run-official-features-check.bat` 의 bash 판정과 같다: Windows 폴더·WindowsApps 의 bash.exe 는 제외.
    못 찾으면 «bash» 그대로 (POSIX 는 PATH 의 bash 가 정상)."""
    import os
    import sys
    if sys.platform != "win32":
        return shutil.which("bash") or "bash"
    root = os.path.normcase(os.environ.get("SystemRoot", r"C:\Windows"))
    apps = os.path.normcase(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps"))
    for d in os.environ.get("PATH", "").split(os.pathsep):
        nd = os.path.normcase(os.path.normpath(d.strip('"'))) if d else ""
        if not nd or nd.startswith(root) or (apps and nd.startswith(apps)):
            continue
        cand = os.path.join(d.strip('"'), "bash.exe")
        if os.path.isfile(cand):
            return cand
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs")):
        cand = os.path.join(base or "", "Git", "bin", "bash.exe")
        if base and os.path.isfile(cand):
            return cand
    return "bash"
