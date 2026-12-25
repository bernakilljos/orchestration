"""block-file-deletion.sh 이식 — plugins/ · .claude/scripts/ 파일 삭제 명령 차단 (exit 2 · 메시지는 stdout)."""
from __future__ import annotations

import posixpath
import re
import shlex

from _common import Result, bash_cat, sed_json_value, tool_command, tool_name

MSG_PLUGINS = """
[X] [BLOCK] plugins/ 파일 삭제 명령 감지!

  규칙: "명분 없이는 지우지 마" (feedback_no_delete_without_justification.md)

  orchestration_v1 은 template kit. 기존 파일은 명분 없이 삭제 금지.

  허용하는 명분 (3가지 중 하나):
  1. 사용자 명시:        "X 파일 지워줘"
  2. 분석-검증:         md5sum-diff-grep 결과로 확정
  3. git deprecated:    commit message + replacement merged

  우회 방법 (명분 확인 뒤): 명령 끝에 주석 «# --force-delete <명분>» (rm 옵션 자리에 넣으면 rm 이 모르는 옵션으로 거부)

  상세: feedback_no_delete_without_justification.md

"""

MSG_SCRIPTS = """
[X] [BLOCK] .claude/scripts/ 파일 삭제 명령 감지!

  규칙: .claude 체계 파일은 명분 없이 삭제 금지

  허용하는 명분 (3가지 중 하나):
  1. 사용자 명시
  2. 분석-검증 (md5sum-diff)
  3. git deprecated + replacement merged

  우회 방법 (명분 확인 뒤): 명령 끝에 주석 «# --force-delete <명분>» (rm 옵션 자리에 넣으면 rm 이 모르는 옵션으로 거부)

  상세: .claude/rules/cleanup-policy.md

"""

_RM_PLUGINS = re.compile(r"rm\s+.*(-r|-f|--recursive|--force).*plugins/|rm\s+.*plugins/.*(-r|-f|--recursive|--force)")
_RM_SCRIPTS = re.compile(
    r"rm\s+.*(-r|-f|--recursive|--force).*\.claude/scripts/|rm\s+.*\.claude/scripts/.*(-r|-f|--recursive|--force)")

# 2026-11-05 PowerShell: Remove-Item 별칭은 -r/-f 없이도 삭제한다 · 경로 구분자 \ 포함
_PS_RM = r"(?:^|[;|&({]\s*)(?:Remove-Item|ri|rm|rmdir|rd|del|erase)\s[^;|]*"
_RM_PS_PLUGINS = re.compile(_PS_RM + r"plugins[\\/]", re.I)
_RM_PS_SCRIPTS = re.compile(_PS_RM + r"\.claude[\\/]+scripts[\\/]", re.I)


# 12-24 임시 검토자 «설계 100개 점검» 4번: 옵션 없는 rm·따옴표 경로·./ 경로·unlink·cd 뒤 상대 경로가 통과하던 구멍 →
#   명령 하나하나(;·&&·||·|·줄바꿈으로 나뉜 각 명령)를 따로 읽어 «삭제 명령 + 보호 경로» 인지 판정.
_DEL_WORDS = {"rm", "unlink"}
_PREFIX_WORDS = {"sudo", "command", "builtin", "env", "nohup", "time"}
_RX_VAR = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")
_RX_ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)


def _canon(path: str) -> str:
    """비교용 경로: 역슬래시 → / · Git Bash /c/… → c:/… · 소문자 · 정규화."""
    p = path.replace("\\", "/")
    m = re.match(r"^/([A-Za-z])(/|$)", p)
    if m:
        p = m.group(1) + ":/" + p[3:]
    return posixpath.normpath(p).lower() if p else p


def _is_abs(p: str) -> bool:
    return p.startswith("/") or bool(re.match(r"^[A-Za-z]:[\\/]", p))


def _expand(arg: str, vars_: dict):
    """같은 명령 안의 대입·환경 변수로 $VAR 를 푼다 · 못 풀면 None (판정 불가 = 보호 경로로 보지 않음 · 기존 정규식 판정은 유지)."""
    import os
    miss = []

    def sub(m):
        k = m.group(1) or m.group(2)
        v = vars_.get(k, os.environ.get(k))
        if v is None:
            miss.append(k)
            return ""
        return v
    out = _RX_VAR.sub(sub, arg)
    return None if miss else out


def _protected_rel(path: str, root: str):
    """프로젝트 폴더 안 plugins/·.claude/scripts/ 면 해당 안내문."""
    cp, cr = _canon(path), _canon(root).rstrip("/")
    if not cr or not (cp == cr or cp.startswith(cr + "/")):
        return None
    rel = cp[len(cr):].lstrip("/")
    if rel == "plugins" or rel.startswith("plugins/"):
        return MSG_PLUGINS
    if rel == ".claude/scripts" or rel.startswith(".claude/scripts/"):
        return MSG_SCRIPTS
    return None


_RX_HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1([^\n]*)\n(.*?)(?:\n[ \t]*\2[ \t]*(?=\n|$)|\Z)", re.S)
_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
_RX_TO_SHELL = re.compile(r"\|\s*(?:bash|sh|zsh|dash|ksh)\b")


def _strip_heredocs(cmd: str) -> str:
    """<<WORD 본문 처리 — 받는 쪽이 셸(bash <<EOF · cat <<EOF | bash)이면 본문 = 명령으로 남기고, 아니면(파일·다른 프로그램) 지운다.
    여는 줄의 나머지 명령(«| bash»·«&& rm …»)은 늘 남긴다 (12-24 검토자 보완)."""
    def sub(m):
        line_start = cmd.rfind("\n", 0, m.start()) + 1
        head = cmd[line_start:m.start()].strip().split()
        first = posixpath.basename(head[0].replace("\\", "/")) if head else ""
        rest = m.group(3)
        fed = first in _SHELLS or bool(_RX_TO_SHELL.search(rest))
        return "<<" + m.group(2) + rest + ("\n" + m.group(4) + "\n" if fed else "\n")
    return _RX_HEREDOC.sub(sub, cmd)


def _segments(cmd: str):
    """명령을 각 명령의 낱말 목록으로 · 따옴표는 셸 규칙대로 벗김 · 파싱 실패 = None (호출부가 기존 정규식 판정으로)."""
    cmd = _strip_heredocs(cmd)       # heredoc 본문 = 다른 프로그램의 입력 글 (셸 명령 아님 · 예: python - <<'EOF' 본문)
    try:
        lx = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=";&|")
        lx.whitespace_split = True
        toks = list(lx)
    except ValueError:
        return None
    seg, out = [], []
    for t in toks:
        if t and set(t) <= set(";&|"):
            if seg:
                out.append(seg)
            seg = []
        else:
            seg.append(t)
    if seg:
        out.append(seg)
    return out


_RX_DEL_WORD = re.compile(r"(?:^|[\s;&|(`'\"])(?:rm|unlink)(?=\s)")
_RX_TOKENISH = re.compile(r"[^\s;&|()<>'\"`]+")


def _mentions_protected(text: str, cwd: str, root: str):
    """글 안 낱말 중 보호 경로(프로젝트 안 plugins/·.claude/scripts/)를 가리키는 것이 있으면 안내문."""
    for t in _RX_TOKENISH.findall(text):
        if t.startswith("-") or "$" in t:
            continue
        p = t if _is_abs(t) else posixpath.join((cwd or root).replace("\\", "/"), t)
        hit = _protected_rel(p, root)
        if hit:
            return hit
    return None


def _bash_protected_delete(cmd: str, cwd: str, root: str):
    """보호 경로 삭제면 해당 안내문 · 아니면 None (명령을 못 읽어도 삭제 낱말 + 보호 경로 언급이면 차단)."""
    segs = _segments(cmd)
    cwd = cwd or root
    if segs is None:                     # 12-24 검토자: 못 읽음 + 삭제 낱말 + 보호 경로 언급 = 차단 (5줄 «파싱 실패 = 막음»)
        if _RX_DEL_WORD.search(cmd):
            hit = _mentions_protected(cmd, cwd, root)
            if hit:
                return hit
        return None
    vars_: dict = {}
    for words in segs:
        i = 0
        while i < len(words) and (words[i] in _PREFIX_WORDS or _RX_ASSIGN.match(words[i])):
            m = _RX_ASSIGN.match(words[i])
            if m:
                val = _expand(m.group(2), vars_)
                if val is not None:
                    vars_[m.group(1)] = val
            i += 1
        if i >= len(words):
            continue
        head = posixpath.basename(words[i].replace("\\", "/"))
        if head == "cd":
            if i + 1 < len(words):
                d = _expand(words[i + 1], vars_)
                cwd = (d if _is_abs(d) else posixpath.join(cwd.replace("\\", "/"), d)) if d else ""
            continue
        if head in _SHELLS and "-c" in words[i + 1:]:           # bash -c "rm …" = 넘긴 글도 명령으로 판정
            k = words.index("-c", i + 1)
            if k + 1 < len(words):
                hit = _bash_protected_delete(words[k + 1], cwd, root)
                if hit:
                    return hit
            continue
        if head == "xargs" and any(posixpath.basename(w) in _DEL_WORDS for w in words[i + 1:]):
            hit = _mentions_protected(cmd, cwd, root)             # 지울 대상은 앞 명령 출력 → 명령 전체에서 보호 경로 언급을 본다
            if hit:
                return hit
            continue
        if head not in _DEL_WORDS:
            continue
        for a in words[i + 1:]:
            if a.startswith("-"):
                continue
            p = _expand(a, vars_)
            if p is None:            # 값을 모르는 변수 = 판정 불가 → 보호 경로 모양이면 막는 쪽 (5줄 계획 «파싱 실패 = 막음»)
                tail = _RX_VAR.sub("", a).replace("\\", "/")
                if re.search(r"(?:^|/)\.claude/scripts(?:/|$)", tail):
                    return MSG_SCRIPTS
                if re.search(r"(?:^|/)plugins(?:/|$)", tail):
                    return MSG_PLUGINS
                continue
            if not p:
                continue
            if not _is_abs(p):
                if not cwd:
                    continue
                p = posixpath.join(cwd.replace("\\", "/"), p)
            hit = _protected_rel(p, root)
            if hit:
                return hit
    return None


def run(ctx):
    cmd = tool_command(ctx) or sed_json_value(bash_cat(ctx.raw), "command")
    if not cmd:
        return None
    has_force = "--force-delete" in cmd
    if tool_name(ctx) != "PowerShell" and not has_force:
        cwd = ctx.payload.get("cwd") if isinstance(ctx.payload.get("cwd"), str) else ""
        hit = _bash_protected_delete(cmd, cwd, ctx.project_dir)
        if hit:
            return Result(2, hit, "")
        return None                  # 명령 단위 판정이 정본 (못 읽음도 위에서 판정 · 글자 전체를 보는 옛 정규식은 Bash 에 쓰지 않음)
    if tool_name(ctx) == "PowerShell" and not has_force:
        if _RM_PS_PLUGINS.search(cmd):
            return Result(2, MSG_PLUGINS, "")
        if _RM_PS_SCRIPTS.search(cmd):
            return Result(2, MSG_SCRIPTS, "")
    if _RM_PLUGINS.search(cmd) and not has_force:
        return Result(2, MSG_PLUGINS, "")
    if _RM_SCRIPTS.search(cmd) and not has_force:
        return Result(2, MSG_SCRIPTS, "")
    return None
