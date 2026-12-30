"""R375@e94a469f: 검토 커밋 서명 확인 — 매번 새로 만든 시험용 키로 무서명·다른 발신자·재사용·검사 바꿔치기를 거부하는지 본다."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import review_signer as rs  # noqa: E402

NOWIN = {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
PATH, LINE = ".ai-collab/reviews/R1.md", '{"key":"abc","verdict":"approved"}'


def _keygen():
    cand = [shutil.which("ssh-keygen")]
    git = shutil.which("git")
    if git:
        cand += [str(p / "usr" / "bin" / "ssh-keygen.exe") for p in Path(git).resolve().parents]
    return next((c for c in cand if c and Path(c).is_file()), None)


KEYGEN = _keygen()
pytestmark = pytest.mark.skipif(not KEYGEN, reason="ssh-keygen 없음")


def _g(repo, *a):
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "gpg.format=ssh",
                           "-c", f"gpg.ssh.program={KEYGEN}", *a], capture_output=True, text=True, encoding="utf-8", timeout=60,
                          stdin=subprocess.DEVNULL, check=True, **NOWIN).stdout.strip()


@pytest.fixture
def box(tmp_path):
    keys = tmp_path / "keys"
    keys.mkdir()
    for n in ("reviewer", "other"):
        subprocess.run([KEYGEN, "-q", "-t", "ed25519", "-N", "", "-C", n, "-f", str(keys / n)], check=True, timeout=60, stdin=subprocess.DEVNULL, **NOWIN)
    pub = {n: (keys / f"{n}.pub").read_text(encoding="utf-8").strip() for n in ("reviewer", "other")}
    allowed = tmp_path / "allowed_signers"
    allowed.write_text(f"reviewer@test {pub['reviewer']}\n", encoding="utf-8", newline="\n")
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, timeout=60, **NOWIN)
    f = repo / PATH
    f.parent.mkdir(parents=True)
    f.write_text("시작\n", encoding="utf-8", newline="\n")
    _g(repo, "add", ".")
    _g(repo, "commit", "-qm", "0")

    class Box:
        pass
    b = Box()
    b.repo, b.file, b.allowed, b.pub, b.keys = repo, f, allowed, pub, keys

    def commit(text, key=None):
        f.write_text(f.read_text(encoding="utf-8") + text + "\n", encoding="utf-8", newline="\n")
        _g(repo, "add", ".")
        _g(repo, *(["-c", f"user.signingkey={keys / key}"] if key else []), "commit", "-qm", "r", *(["-S"] if key else ["--no-gpg-sign"]))
        return _g(repo, "rev-parse", "HEAD")
    b.commit = commit
    b.check = lambda c, line=LINE, used=(): rs.check(repo, c, PATH, line, "reviewer@test", allowed, KEYGEN, used)
    return b


def test_signed_by_reviewer_passes(box):
    assert box.check(box.commit(LINE, "reviewer")) == (True, "통과")


def test_unsigned_rejected(box):
    assert box.check(box.commit(LINE)) == (False, "서명 없음")


def test_unknown_key_rejected(box):
    assert box.check(box.commit(LINE, "other")) == (False, "서명 불일치 또는 허용되지 않은 키")


def test_allowed_but_different_sender_rejected(box):
    box.allowed.write_text(box.allowed.read_text(encoding="utf-8") + f"other@test {box.pub['other']}\n", encoding="utf-8", newline="\n")
    assert box.check(box.commit(LINE, "other")) == (False, "다른 발신자의 서명")


def test_removed_key_is_revoked(box):
    c = box.commit(LINE, "reviewer")
    box.allowed.write_text(f"reviewer@test {box.pub['other']}\n", encoding="utf-8", newline="\n")
    assert box.check(c) == (False, "서명 불일치 또는 허용되지 않은 키")


def test_same_commit_cannot_be_used_twice(box):
    c = box.commit(LINE, "reviewer")
    assert box.check(c, used={c}) == (False, "이미 사용한 승인 커밋")


def test_line_added_earlier_by_someone_else_rejected(box):
    box.commit(LINE)
    assert box.check(box.commit("다른 검토 글", "reviewer")) == (False, "판정 줄이 앞 커밋에 이미 있음")


def test_signed_commit_without_the_line_rejected(box):
    assert box.check(box.commit("다른 key 승인", "reviewer")) == (False, "그 커밋의 검토 파일에 판정 줄이 없음")


def test_copied_signature_on_changed_commit_rejected(box):
    c = box.commit(LINE, "reviewer")
    raw = _g(box.repo, "cat-file", "commit", c) + "\n"
    forged = subprocess.run(["git", "-C", str(box.repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=raw.replace("\n\nr", "\n\nr2").encode("utf-8"),
                            capture_output=True, timeout=60, check=True, **NOWIN).stdout.decode().strip()
    assert forged != c
    assert box.check(forged) == (False, "서명 불일치 또는 허용되지 않은 키")


def test_repo_config_cannot_replace_checker_or_signer_list(box, tmp_path):
    fake = tmp_path / "fake_signers"
    fake.write_text(f"reviewer@test {box.pub['other']}\n", encoding="utf-8", newline="\n")
    _g(box.repo, "config", "gpg.ssh.allowedSignersFile", str(fake))
    _g(box.repo, "config", "gpg.ssh.program", str(tmp_path / "none.exe"))
    assert box.check(box.commit(LINE, "other")) == (False, "서명 불일치 또는 허용되지 않은 키")
    assert box.check(box.commit("둘째 " + LINE, "reviewer"), line="둘째 " + LINE) == (True, "통과")


def test_signer_list_inside_repo_rejected(box):
    c = box.commit(LINE, "reviewer")
    inside = box.repo / "allowed"
    shutil.copy(box.allowed, inside)
    assert rs.check(box.repo, c, PATH, LINE, "reviewer@test", inside, KEYGEN) == (False, "허용 서명자 목록이 저장소 안에 있음")


def _raw_commit(repo, text):
    return subprocess.run(["git", "-C", str(repo), "hash-object", "-t", "commit", "-w", "--stdin"], input=text.encode("utf-8"),
                          capture_output=True, timeout=60, check=True, **NOWIN).stdout.decode().strip()


def test_pgp_block_cannot_run_the_checker_from_repo_config(box, tmp_path):
    """PGP 서명 블록을 붙이면 git 은 저장소 설정의 gpg.program 을 실행한다 — 가짜 검사기가 «정상» 이라고 답해도 거부."""
    fake, ran = tmp_path / "fake.sh", tmp_path / "ran"
    fake.write_text(f"#!/bin/sh\necho x > '{ran.as_posix()}'\necho 'Good \"git\" signature for reviewer@test with ED25519 key' >&2\n"
                    "echo '[GNUPG:] GOODSIG 0123456789ABCDEF t'\n", encoding="utf-8", newline="\n")
    fake.chmod(0o755)
    _g(box.repo, "config", "gpg.program", fake.as_posix())
    raw = _g(box.repo, "cat-file", "commit", box.commit(LINE))
    top, body = raw.split("\n\n", 1)
    c = _raw_commit(box.repo, top + "\ngpgsig -----BEGIN PGP SIGNATURE-----\n \n AAAA\n -----END PGP SIGNATURE-----\n\n" + body + "\n")
    assert box.check(c) == (False, "SSH 서명이 아님")
    assert not ran.exists()


def test_replace_ref_cannot_reuse_a_signed_commit(box):
    signed = box.commit(LINE, "reviewer")
    unsigned = box.commit("다른 글")
    _g(box.repo, "replace", unsigned, signed)
    assert box.check(unsigned, used={signed}) == (False, "서명 없음")
