"""pre-commit-full-check.sh 이식 — git commit 시 문서/설정 동반 갱신 누락 검사 (exit 2).

git commit 명령이 아니면 즉시 통과. 해당될 때만 (git 조회 포함) 원본 스크립트에 위임한다.
"""
from __future__ import annotations

import re

from _common import Result, Spawn, bash_cat, grep_o_first, project_guard, tool_command


def run(ctx):
    if not project_guard(ctx):
        return None
    cmd = tool_command(ctx)
    if is_git_commit_invocation(cmd):
        return Spawn(".claude/hooks/pre-commit-full-check.sh")
    if is_svn_commit_invocation(cmd):
        warn = []
        r = _svn_syntax_gate(ctx, warn)
        if r is None and warn:   # 용량 경고·미측정은 막지 않고 알림 (R375 68f8924b: 경고 msg 가 출력되지 않던 것)
            import json
            return Result(0, json.dumps({"systemMessage": "\n".join(warn)}, ensure_ascii=False) + "\n", "")
        return r
    return None


# 2026-11-15 (R256): 커밋 훅이 git commit 에만 반응해 실제 개발 프로젝트(IFRS = SVN)의 svn commit 은 변경 소스 문법 검사를
#   한 번도 거치지 않았다. git 과 같은 방식 — 무거운 검사는 `independent_verifier.py syntax-gate` 가 하고 수정 파일 내용 해시와
#   함께 기록 · 이 훅(5초 제한)은 지금 수정 파일 해시가 기록과 같고 상태가 pass/skip 인지만 본다. 다르면·없으면 차단.
#   커밋 대상 경로를 지정해도 작업본 전체 수정 파일을 본다 (보수적).
_RX_SVN_COMMIT_AT_CMD = re.compile(
    r"(?:^|[;&|(\n{]|\$\()\s*(?:\w+=\S*\s+)*(?:command\s+|exec\s+|&\s*)?svn(?:\.exe)?"
    r"(?:\s+-[^\s;&|]+(?:\s+[^\s;&|-][^\s;&|]*)?)*\s+(?:commit|ci)(?![\w.-])",
    re.I,
)


def is_svn_commit_invocation(cmd: str) -> bool:
    if not cmd or not re.search(r"svn", cmd, re.I):
        return False
    cmd = cmd.replace("\\n", "\n").replace('\\"', '"')
    cmd = _RX_HEREDOC.sub("<<DOC", cmd)
    cmd = _RX_QUOTED.sub("''", cmd)
    return bool(_RX_SVN_COMMIT_AT_CMD.search(cmd))


def _secret_patterns(root):
    """비밀값 패턴 정본 = .claude/hooks/secret-scan.sh 의 SECRET_PATTERNS (복제하지 않고 실행 때 읽는다)."""
    import os
    try:
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))     # 이 훅이 설치된 .claude/hooks (대상에 전파 전이어도)
        src = open(os.path.join(here, "secret-scan.sh"), encoding="utf-8").read()
        block = src.split("SECRET_PATTERNS=(", 1)[1].split("\n)", 1)[0]
        return [re.compile(p) for p in re.findall(r"^\s*'([^']+)'", block, re.M)]
    except (OSError, IndexError, re.error):
        return None


_NAME_RULE_EXEMPT = {".claude/hooks/secret-scan.sh", ".claude/hooks/tool/secret_scan.py", "plugins/sec_scan/hooks/pre-commit-secrets.sh",
                     ".claude/hooks/tool/pre_commit_secrets.py", ".claude/scripts/tests/test_pre_commit_secrets_no_idle_spawn_20261211.py"}


def _svn_secret_scan(root, changed):
    """R375 88차: svn commit 에 비밀값 검사가 0 이었다(secret_scan·pre-commit-secrets 가 git 문자열에만 반응 · svn commit 은 곧 중앙 반영) →
    작업본 수정·추가 파일을 git 경로와 같은 규칙(위험 파일명 · 패턴)으로 검사. 확인 불가 = 차단 (fail-closed)."""
    from pathlib import Path
    def _block(msg):
        return Result(2, "", "\n[X] [BLOCK] svn commit 전 비밀값 검사\n  - %s\n" % msg)
    if changed is None:
        return _block("svn status 로 수정 파일을 확인하지 못함 — 비밀값 검사 여부를 확정할 수 없어 차단")
    pats = _secret_patterns(root)
    if not pats:                                       # 읽었는데 패턴이 0개여도 내용 검사를 못 한 것이다
        return _block("비밀값 패턴 정본(secret-scan.sh) 을 읽지 못함 — 차단")
    found = []
    for rel in changed:
        low = rel.lower()
        if low.startswith("docs/ini/"):
            continue                                   # git 경로와 같은 허용 목록
        name = low.rsplit("/", 1)[-1]
        # git 쪽(secret-scan.sh check_one)과 같은 이름 규칙 — 폴더 이름도 보고, 검사기 자신 5개만 이름 규칙에서 뺀다 (내용 검사는 그대로)
        if low not in _NAME_RULE_EXEMPT and (name.endswith((".env", ".env.local")) or name.startswith(".env")
                                             or "secret" in low or "credentials" in low):
            found.append("%s (위험 파일명)" % rel)
            continue
        if (Path(root) / rel).is_dir():
            continue                                   # 수정 목록에는 새 폴더도 한 줄로 들어온다 (안의 파일은 따로 나온다)
        try:
            text = (Path(root) / rel).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            return _block("%s 을 읽지 못함(%s) — 비밀값 검사 여부를 확정할 수 없어 차단 | 파일을 연 프로그램을 닫고 재시도" % (rel, type(e).__name__))
        if any(p.search(text) for p in pats):
            found.append("%s (secret 패턴 감지)" % rel)
    if found:
        return _block("Secret 감지 — commit 차단: " + " / ".join(found[:10]) + " | 값 제거 후 svn:ignore 처리하고 재시도")
    return None


def _svn_size_check(root, changed, warn=None):
    """2026-12-14: svn commit 전 파일 크기 한도 (정본 lib/vcs_size_limits · 한도 = .claude/config/vcs-limits.json 의 svn 항목·
    .local.json·ORCH_VCS_FILE_BLOCK_MB) · 한도 미확인이면 경고만 · 검사기를 못 읽으면 통과 (서버가 최종 판정 · 크기는 보안 불변식 아님)."""
    import importlib.util
    import os
    try:
        spec = importlib.util.spec_from_file_location(
            "_vcs_size", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                      "scripts", "lib", "vcs_size_limits.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        rc, msg = m.check_files(root, changed or [])   # url 생략 = 작업본 실제 서버 URL (svn info) 로 서버별 규칙
    except Exception as e:  # noqa: BLE001 — 크기는 보안 불변식 아님: 막지 않되 조용히 넘기지 않고 미측정으로 알림
        if warn is not None:
            warn.append("[용량 검사] svn 크기 검사기 실행 실패 (%s) — 크기 미측정 · 서버가 최종 판정" % type(e).__name__)
        return None
    if rc == 1:
        return Result(2, "", "\n[X] [BLOCK] svn commit 전 파일 크기 한도\n" + msg + "\n")
    if msg and warn is not None:
        warn.append(msg)
    return None   # 경고만이면 막지 않고 다음 검사(문법 게이트)로 — 여기서 결과를 돌려주면 문법 게이트를 건너뜀


def _svn_syntax_gate(ctx, warn=None):
    import importlib.util
    import json
    import os
    from pathlib import Path
    root = Path(ctx.project_dir)
    run_cmd = "python -X utf8 .claude/scripts/lib/independent_verifier.py syntax-gate"

    def _block(msg):
        return Result(2, "", "\n[X] [BLOCK] svn commit 전 변경 소스 문법 게이트\n  - %s\n  - 실행: %s (수정 파일이 바뀌면 다시)\n"
                      % (msg, run_cmd))
    # R375 88차: 종전 «루트에 .svn 이 없으면 해당 없음» = 프로젝트가 작업본 하위 폴더면 검사 없이 통과 →
    #   형상관리 capability 정본으로 위쪽까지 탐지 · 작업본 아님 = 해당 없음 · 도구 실행 불가·하위 폴더 = 사유 표시 후 차단
    try:
        spec = importlib.util.spec_from_file_location(
            "_vcs_cap", os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                     "scripts", "lib", "vcs_capability.py"))   # 이 훅과 함께 설치된 kit 판
        vcap = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vcap)
        det = vcap.detect(root)
    except Exception as e:  # noqa: BLE001
        return _block("형상관리 탐지 실패 (%s) — svn commit 검사 여부를 확정할 수 없어 차단" % type(e).__name__)
    svn_root = det.get("roots", {}).get("svn")
    if not svn_root:
        return None   # SVN 작업본이 아닌 프로젝트 — 해당 없음
    if not det.get("tool_ok", {}).get("svn"):
        return _block("svn 도구를 실행할 수 없어 수정 파일을 확인 못 함 (설치·PATH 확인)")
    if Path(svn_root).resolve() != root.resolve():
        return _block("프로젝트 폴더가 SVN 작업본(%s)의 하위 폴더 — 작업본 전체 변경을 이 프로젝트 기록으로 검사할 수 없어 차단"
                      " (작업본 루트에서 커밋하거나 범위를 확인)" % svn_root)
    modified = vcap.svn_modified(det)
    sec = _svn_secret_scan(root, modified)
    if sec:
        return sec
    size = _svn_size_check(root, modified, warn)
    if size:
        return size
    try:
        spec = importlib.util.spec_from_file_location(
            "_iv_svn_gate", os.path.join(str(root), ".claude", "scripts", "lib", "independent_verifier.py"))
        iv = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(iv)
        changed = iv._svn_changed(root, timeout=4)
        if changed is None:
            return _block("svn status 로 수정 파일을 확인하지 못함 — 검사 여부를 확정할 수 없어 차단")
        code = [p for p in changed if p.lower().endswith(iv._CODE_EXT)]
        if not code:
            return None
        stamp = json.loads((root / iv.SYNTAX_STAMP).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _block("문법 게이트 기록 없음")
    except Exception as e:  # noqa: BLE001 — 확인 실패 = 차단 (fail-closed)
        return _block("문법 게이트 확인 실패 (%s)" % type(e).__name__)
    if stamp.get("files") != iv.file_hashes(root, code):
        return _block("문법 게이트 기록이 지금 수정 파일과 다름 (검사 뒤 파일이 바뀌었거나 새 파일)")
    st = stamp.get("status")
    if st in ("pass", "skip"):
        return None
    if st == "syntax_error":
        return _block("변경 소스 문법 오류: " + (stamp.get("reason") or "") + " — 고친 뒤 다시")
    if st == "unverified":
        return _block("문법 검사기가 없어 확인 못 한 변경 파일 — 검증 완료로 보지 않아 자동 커밋하지 않음: "
                      + ", ".join(stamp.get("syntax_unchecked") or []))
    return _block("문법 게이트 상태 %s: %s" % (st, stamp.get("reason") or ""))


# 2026-11-09: 명령 본문(echo·grep 검색어·커밋 메시지·heredoc)에 'git commit' 글자만 있어도
# 커밋으로 오인해 회귀 게이트가 막던 결함. 실행 위치(명령 시작)에 있는 git commit 만 인정한다.
_RX_HEREDOC = re.compile(r"<<-?\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\1(?=\s*(?:\n|$))", re.S)
_RX_QUOTED = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
# 11-15(사이클 1038): 'timeout 590 git commit' 처럼 감싸는 명령이 앞에 붙으면 못 봐 회귀 게이트를 건너뛰었다 → 흔한 감싸개 허용.
_WRAP = (r"(?:(?:timeout(?:\s+-{1,2}[\w-]+(?:[=\s]\S+)?)*\s+\d+\S*|time(?:\s+-p)?|nice(?:\s+-n\s*-?\d+)?"
         r"|nohup|env(?:\s+\w+=\S*)*|stdbuf(?:\s+-\S+)*|command|exec)\s+(?:\w+=\S*\s+)*)*")
_RX_COMMIT_AT_CMD = re.compile(
    r"(?:^|[;&|(\n{]|\$\()\s*(?:\w+=\S*\s+)*" + _WRAP + r"git(?:\.exe)?"
    r"(?:\s+(?:-[Cc]\s+\S+|--[\w-]+(?:=\S+)?))*\s+commit(?![\w-])",
    re.I,
)


def is_git_commit_invocation(cmd: str) -> bool:
    if not cmd or not re.search(r"git", cmd, re.I):
        return False
    cmd = cmd.replace("\\n", "\n").replace('\\"', '"')
    cmd = _RX_HEREDOC.sub("<<DOC", cmd)
    cmd = _RX_QUOTED.sub("''", cmd)
    return bool(_RX_COMMIT_AT_CMD.search(cmd))
