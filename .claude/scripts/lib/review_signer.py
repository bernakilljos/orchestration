"""R375@e94a469f: 검토 커밋의 서명 확인 (시험용 키로 만든 판정 기능 · 승인 경로에는 아직 연결하지 않음).

지금은 ChatGPT 검토 커밋과 이 PC 의 커밋이 같은 GitHub 계정·무서명이라 서로 구분되지 않는다. 사용자가 검토 전용 키를 정하면 이 함수로 거른다.
  - 허용 서명자 목록과 ssh-keygen 경로는 부르는 쪽이 준다. 저장소 설정(gpg.ssh.program 등)은 쓰지 않는다 — 저장소를 고칠 수 있는 쪽이 검사를 바꿀 수 있다.
  - 확인하는 것: 서명 유효 + 허용 목록의 지정 발신자 / 그 커밋이 판정 줄을 처음 넣었는지 / 이미 쓴 커밋이 아닌지.
한계: 목록 파일을 고칠 수 있는 쪽은 막지 못한다 — 목록은 저장소 밖, 실행 담당이 쓸 수 없는 위치에 두어야 한다.
"""
from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from typing import Container, Tuple

_GOOD = re.compile(r'^Good "git" signature for (\S+) with ', re.M)


def _git(repo, *args) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}      # GIT_CONFIG_* 로 검사 설정을 바꾸지 못하게
    return subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
                          stdin=subprocess.DEVNULL, env=env, creationflags=0x08000000 if os.name == "nt" else 0)


def check(repo, commit: str, path: str, line: str, signer: str, allowed_signers, ssh_keygen, used: Container[str] = ()) -> Tuple[bool, str]:
    """(통과, 사유) — 확인하지 못한 것은 모두 거부."""
    allowed, tool = Path(allowed_signers), Path(ssh_keygen)
    if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", commit or ""):
        return False, "커밋 전체 번호가 아님"
    if not line.strip() or "\n" in line:
        return False, "판정 줄이 비었거나 여러 줄"
    if not allowed.is_file() or not tool.is_file():
        return False, "허용 서명자 목록 또는 ssh-keygen 없음"
    try:
        if allowed.resolve().is_relative_to(Path(repo).resolve()):
            return False, "허용 서명자 목록이 저장소 안에 있음"
        if commit in used:
            return False, "이미 사용한 승인 커밋"
        head = _git(repo, "cat-file", "commit", commit).stdout.split("\n\n", 1)[0].split("\n")
        sigs = [x for x in head if x.startswith("gpgsig")]
        if not sigs:
            return False, "서명 없음"
        if sigs != ["gpgsig -----BEGIN SSH SIGNATURE-----"]:      # PGP·X.509 는 git 이 저장소 설정의 다른 검사 프로그램(gpg.program)을 실행한다
            return False, "SSH 서명이 아님"
        r = _git(repo, "-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={allowed}", "-c", f"gpg.ssh.program={tool}",
                 "-c", "gpg.ssh.revocationFile=", "verify-commit", "--raw", commit)
        m = _GOOD.search(r.stdout + r.stderr)
        if r.returncode != 0 or not m:
            return False, "서명 불일치 또는 허용되지 않은 키"
        if m.group(1) != signer:
            return False, "다른 발신자의 서명"
        now = _git(repo, "cat-file", "blob", f"{commit}:{path}")      # show 는 저장소 설정의 변환기(textconv)를 거친다
        if now.returncode != 0 or line not in now.stdout.replace("\r\n", "\n").split("\n"):
            return False, "그 커밋의 검토 파일에 판정 줄이 없음"
        parents = [x.split()[1] for x in head if x.startswith("parent ")]      # 커밋 원문 (rev-list 는 .git/info/grafts 로 바뀔 수 있음)
        if len(parents) != 1:
            return False, "부모 커밋이 하나가 아님"
        old = _git(repo, "cat-file", "blob", f"{parents[0]}:{path}")
        if old.returncode == 0 and line in old.stdout.replace("\r\n", "\n").split("\n"):
            return False, "판정 줄이 앞 커밋에 이미 있음"
        if old.returncode != 0 and _git(repo, "cat-file", "-e", parents[0]).returncode != 0:
            return False, "앞 커밋을 확인할 수 없음"
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return False, f"확인 실패 ({type(e).__name__})"
    return True, "통과"
