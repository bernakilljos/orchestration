"""Git Bash 경로 변환 사전 차단 (PreToolUse Bash · 고친 명령 전문을 알려 주고 1회 차단).

12-23 재현 [확인]: Git Bash(MSYS)는 Windows 프로그램에 넘기는 인자 중 «/ 가 든 X : / 가 든 Y» 를 경로 목록으로 보고 바꾼다 →
  `git show origin/main:.claude/scripts/lib/pricing.py` 가 `origin\\main;.claude\\scripts\\lib\\pricing.py` 로 바뀌어
  «ambiguous argument» 로 실패 (HEAD:경로 · origin/main:파일 은 그대로 · 반복 사례: 세션마다 손으로 MSYS_NO_PATHCONV=1 을 붙임).
처리: 그런 인자가 있는 git 구간 바로 앞에만 `MSYS_NO_PATHCONV=1 ` 을 붙인 명령 전문을 차단 사유로 준다 (그대로 다시 실행).
  입력을 몰래 바꾸지(updatedInput) 않는 이유 [확인 12월 실기록 31건]: 자동 모드는 분류기가 본 뒤 훅이 입력을 바꾸면
  «a hook changed this call's input» 으로 거부한다 → 어차피 1회 재시도가 들고 원인이 안 보임. 차단 사유로 주면 원인·고친 명령이 보인다.
제외: 이미 MSYS_NO_PATHCONV 가 있음 · git push 구간 (승인 판정 형태를 바꾸지 않는다 · `git -C x push`·`git -c k=v push`·
  `git --no-pager push` 처럼 전역 옵션 뒤 push 포함) · 같은 git 구간에 /c/… 같은 MSYS 절대 경로 인자가
  있음 (그 인자는 변환이 필요) · 따옴표·변수·명령 치환이 섞인 인자는 판정하지 않음 (보수적) ·
  heredoc 본문 (`<<'EOF'`·`<<EOF`·`<<-EOF` 뒤 종료 표지까지 · 실행 명령이 아니라 글자 · 12-23 review1052 M1).
끄기: ORCH_MSYS_PATHCONV_FIX=0
"""
from __future__ import annotations

import os
import re

from _common import Result, tool_input, tool_name

# git 구간: 줄 시작 또는 ; & | ( 뒤 · `then`/`do` 뒤의 git … (다음 ; & | ) 전까지)
_SEG = re.compile(r"(?P<lead>(?:^|[;&|(\n]|\bthen\b|\bdo\b)\s*)(?P<seg>git\s[^;&|)\n]*)")
# 경로 목록으로 오인되는 인자: 맨 앞이 / 가 아니고 · 콜론 앞뒤 모두 / 포함 · URL(://) 아님
_PATHLIST = re.compile(r"^(?!/)[^\s:'\"$`]*/[^\s:'\"$`]*:(?!//)[^\s'\"$`]*/[^\s'\"$`]*$")
_MSYS_ABS = re.compile(r"^/[a-zA-Z](/|$)")
# heredoc 연산자 (<<< here-string 제외): <<WORD · <<-WORD · <<'WORD' · <<"WORD"
_HEREDOC = re.compile(r"(?<!<)<<(?P<dash>-?)[ \t]*(?P<q>['\"]?)(?P<word>[A-Za-z_][A-Za-z0-9_]*)(?P=q)")
# 값을 받는 git 전역 옵션 (다음 인자가 값) · 그 밖의 - 로 시작하는 전역 옵션은 값 없음 또는 --opt=값
_GIT_OPT_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env", "--super-prefix",
                     "--exec-path", "--list-cmds"}


def _in_quotes(cmd: str, idx: int) -> bool:
    """cmd[idx] 가 따옴표 안인가 (셸 규칙 근사 · 작은따옴표 안 이스케이프 없음 · 큰따옴표 안 \\ 이스케이프).
    12-23 오탐 [확인]: python -c "... '... && git show origin/main:a/b ...' ..." 의 문자열 글자를 git 구간으로 보고 차단."""
    q, i = "", 0
    while i < idx:
        c = cmd[i]
        if q == "'":
            if c == "'":
                q = ""
        elif q == '"':
            if c == "\\":
                i += 1
            elif c == '"':
                q = ""
        elif c == "\\":
            i += 1
        elif c in "'\"":
            q = c
        i += 1
    return bool(q)


def _mask_heredocs(cmd: str) -> str:
    """heredoc 본문(+종료 표지 줄)의 글자를 공백으로 가린 같은 길이 문자열 (줄바꿈은 유지 → 위치 그대로).
    종료 표지가 없으면 끝까지 가린다 (판정 불가 = 보정 안 함 · 보수적)."""
    masked = list(cmd)
    search = 0
    while True:
        m = _HEREDOC.search(cmd, search)
        if not m:
            break
        if _in_quotes(cmd, m.start()):
            search = m.end()
            continue
        nl = cmd.find("\n", m.end())
        if nl < 0:
            break
        word, strip_tabs = m.group("word"), bool(m.group("dash"))
        i, end = nl + 1, len(cmd)
        while i < len(cmd):
            j = cmd.find("\n", i)
            line_end = len(cmd) if j < 0 else j
            line = cmd[i:line_end]
            if (line.lstrip("\t") if strip_tabs else line) == word:
                end = line_end
                break
            i = line_end + 1
        for k in range(nl + 1, end):
            if masked[k] != "\n":
                masked[k] = " "
        search = end
    return "".join(masked)


def _git_subcommand(args: list[str]) -> str:
    """git 전역 옵션(-C x · -c k=v · --no-pager · --git-dir=…)을 건너뛴 첫 하위 명령 (없으면 "")."""
    i = 1
    while i < len(args):
        a = args[i]
        if a in _GIT_OPT_WITH_ARG:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        return a
    return ""


def fix_command(cmd: str) -> str | None:
    """보정한 명령 · 바꿀 것 없으면 None."""
    if not cmd or "MSYS_NO_PATHCONV" in cmd or "git" not in cmd:
        return None
    scan = _mask_heredocs(cmd) if "<<" in cmd else cmd
    out, pos, changed = [], 0, False
    for m in _SEG.finditer(scan):
        seg = m.group("seg")
        args = seg.split()
        if len(args) < 2 or _git_subcommand(args) == "push" or _in_quotes(scan, m.start("seg")):
            continue
        if not any(_PATHLIST.match(a) for a in args[1:]):
            continue
        if any(_MSYS_ABS.match(a) for a in args[1:]):
            continue
        start = m.start("seg")
        out.append(cmd[pos:start])
        out.append("MSYS_NO_PATHCONV=1 ")
        pos = start
        changed = True
    if not changed:
        return None
    out.append(cmd[pos:])
    return "".join(out)


def run(ctx):
    if os.environ.get("ORCH_MSYS_PATHCONV_FIX", "1") == "0" or os.name != "nt":
        return None
    if tool_name(ctx) != "Bash":
        return None
    ti = tool_input(ctx)
    new_cmd = fix_command(str(ti.get("command") or ""))
    if new_cmd is None:
        return None
    return Result(2, "", "[Git Bash 경로 변환] `rev/x:경로/y` 인자는 Git Bash 가 경로 목록으로 바꿔 git 이 실패한다 "
                        "(origin/main:a/b → origin\\main;a\\b). 아래 명령 그대로 다시 실행:\n" + new_cmd + "\n")
