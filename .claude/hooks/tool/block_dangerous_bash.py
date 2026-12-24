"""block_dangerous_bash.py 이식 — 파괴적 Bash 명령 deny (permissionDecision: deny JSON · exit 0).

stdin 은 UTF-8 로 읽는다 (_common.py_stdin_text).
원본은 deny JSON 을 stdout(시스템 기본 인코딩 · strict) 으로 쓰다가 명령에 깨진 글자가 섞이면 UnicodeEncodeError 로
죽는다 (exit 1 · deny 미전달). 같은 결과를 재현한다.
"""
from __future__ import annotations

import binascii
import json
import re
import sys

from _common import Result, py_stdin_text

UNIVERSAL = [r"\bdd\s+if=", r"\bshutdown\b", r"\breboot\b", r"\bpoweroff\b"]
UNIX_LIKE = [r"\brm\s+-rf\b", r"\brm\s+-fr\b", r"\brm\s+-r\s+-f\b", r"\bmkfs\."]
WINDOWS = [r"\bdel\s+/s\s+/q\b", r"\brmdir\s+/s\s+/q\b", r"\bformat\s+[a-zA-Z]:(?!\w)",   # 12-25: 콜론 뒤 \b 는 명령 끝 «format c:» 를 못 잡았다
           r"\bRemove-Item\b.*\s-Recurse\b.*\s-Force\b"]

# 2026-11-05 PowerShell 어휘 — Remove-Item 별칭 6종·-Recurse 축약·파이프 삭제 (Microsoft Remove-Item 문서)
_RM = r"(?:Remove-Item|ri|rm|rmdir|rd|del|erase)"
_CMD_POS = r"(?:^|[;|&({\n'\"]\s*)(?:&\s*)?"
POWERSHELL = [
    _CMD_POS + _RM + r"\b[^;|\n]*\s-r[a-z]*\b",
    r"\s-r[a-z]*\b[^;\n]*\|\s*(?:(?:%|ForEach-Object)\s*\{\s*)?" + _RM + r"\b",
    r"\[(?:System\.)?IO\.Directory\]::Delete\(",
    r"\brd\s+/s\b",
    r"\b(?:Format-Volume|Clear-Disk|Remove-Partition|Initialize-Disk|Stop-Computer|Restart-Computer)\b",
]
_PS_HOST = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b", re.I)
# -ExecutionPolicy(-ex·-ep) 와 구분 · 값은 UTF-16LE Base64 (about_Pwsh · about_PowerShell_exe)
_PS_ENCODED = re.compile(r"\b(?:powershell|pwsh)(?:\.exe)?\b[^;|\n]*?\s[-/]e(?:c|n[a-z]*)?\s+['\"]?([^\s'\"]+)", re.I)
# 문자열을 코드로 실행하는 경로 — 이때는 따옴표 안도 검사한다
_INDIRECT = re.compile(r"\b(?:iex|Invoke-Expression|Invoke-Command|icm|Start-Process|saps|powershell|pwsh|cmd|bash|sh)\b"
                       r"|\[scriptblock\]::Create", re.I)

_HEREDOC = re.compile(r"<<-?\s*['\"]?([A-Za-z_][A-Za-z0-9_]*)['\"]?[^\n]*\n.*?\n[ \t]*\1\b", re.DOTALL)
_DQ = re.compile(r'"(?:[^"\\]|\\.)*"')
_SQ = re.compile(r"'[^']*'")


def _patterns():
    if sys.platform == "win32":  # platform.system() 은 이 PC 에서 첫 호출이 느리다 (uname 조회) - 같은 판정
        return UNIVERSAL + WINDOWS + UNIX_LIKE
    return UNIVERSAL + UNIX_LIKE


def _strip_quoted(cmd: str) -> str:
    cmd = _HEREDOC.sub(r"<<\1>>", cmd)
    cmd = _DQ.sub('""', cmd)
    cmd = _SQ.sub("''", cmd)
    return cmd


def _ps_danger(cmd: str, depth: int = 0) -> bool:
    """PowerShell 명령 판정 — 별칭·축약·백틱·인코딩·간접 실행까지. 문자열 조립 등 정적 분석 밖은 잡지 못한다."""
    text = re.sub(r"`(?=[A-Za-z-])", "", cmd)
    patterns = _patterns() + POWERSHELL
    targets = [_strip_quoted(text)] + ([text] if _INDIRECT.search(text) else [])
    if any(re.search(p, t, re.I) for p in patterns for t in targets):
        return True
    if depth < 3:
        for m in _PS_ENCODED.finditer(text):
            import base64  # L6 12-15: 인코딩 명령이 있을 때만 적재 (매 Bash 호출 import 비용 제거)
            try:
                decoded = base64.b64decode(m.group(1), validate=True).decode("utf-16-le")
            except (binascii.Error, UnicodeDecodeError, ValueError):
                return True     # 해독 불가 인코딩 명령 = 내용 확인 불가 → 차단
            if _ps_danger(decoded, depth + 1):
                return True
    return False


# R370 (2026-11-23): C:\Windows\System32\powershell (확장자 없는 0바이트 · 2026-04-08 생성 · 생성 주체 UNKNOWN) 같은
#   «시스템 폴더에 생긴 잔여 파일» 재발 방지 — 작업 폴더가 Windows 폴더이거나 대상이 Windows 폴더인 출력 리디렉션·파일 쓰기를
#   실행 전에 막는다. 읽기·실행·버림(>nul·$null·/dev/null·&1)은 그대로 통과 (정상 시스템 명령 차단 X).
_SYSROOT = (__import__("os").environ.get("SystemRoot") or r"C:\Windows").replace("/", "\\").rstrip("\\").lower()
_CD = re.compile(r"(?:^|[;&|]\s*)(?:cd|chdir|Set-Location|sl|pushd)\s+(?:/d\s+)?['\"]?([^'\";&|\s]+)", re.I)
_REDIR = re.compile(r"(?<![<>&\w-])(?:[12*]?>>?)\s*['\"]?([^\s'\";|&)]+)")
_SEGMENT = re.compile(r"\s*(?:;|&&|\|\||\||\n)\s*")
_REDIR_Q = re.compile(r"(?<![<>&\w-])[12*]?>>?\s*(['\"])([^'\"]+)\1")
_WRITE_HEAD = re.compile(r"\b(?:Out-File|Set-Content|Add-Content|New-Item|Tee-Object)\b", re.I)
_NAMED_PATH = re.compile(r"(?i)-(?:FilePath|Path|LiteralPath)\s+['\"]?([^\s'\";|]+)")
_DISCARD = {"nul", "$null", "/dev/null", "null", "&1", "&2"}


def _norm_win(p: str) -> str:
    p = p.strip().strip("'\"")
    m = re.match(r"^/([a-zA-Z])/(.*)$", p)               # Git Bash /c/Windows → C:\Windows
    if m:
        p = m.group(1) + ":\\" + m.group(2)
    p = re.sub(r"(?i)%SystemRoot%|%windir%|\$\{env:SystemRoot\}|\$\{env:windir\}|\$env:SystemRoot|\$env:windir|\$SYSTEMROOT|\$WINDIR", lambda _m: _SYSROOT, p)   # 치환 문자열의 \ 를 정규식 이스케이프로 읽지 않게
    return p.replace("/", "\\").lower()


def _in_sysroot(p: str) -> bool:
    p = _norm_win(p)
    return p == _SYSROOT or p.startswith(_SYSROOT + "\\")


def _system_dir_write(cmd: str, cwd: str) -> str | None:
    """작업 폴더(또는 명령 안 cd 대상)가 Windows 폴더인데 상대 경로로 쓰거나, 쓰기 대상이 Windows 폴더면 그 대상.
    R371 #6: 구간(; & | 줄바꿈)마다 그 시점의 작업 폴더로 판정 (이동→쓰기→되돌아오기 누락 수정) ·
    -Path/-FilePath/-LiteralPath 는 위치와 무관하게 실제 대상 · 따옴표로 감싼 리디렉션 대상 · ${env:SystemRoot} 표기."""
    if sys.platform != "win32":
        return None
    eff = cwd or ""
    for seg in _SEGMENT.split(_HEREDOC.sub(r"<<\1>>", cmd)):   # heredoc 본문은 명령이 아니라 입력 데이터
        if not seg.strip():
            continue
        m = _CD.match(seg.strip()) if re.match(r"(?i)\s*(?:cd|chdir|Set-Location|sl|pushd)\b", seg) else None
        if m:
            eff = m.group(1)
            continue
        in_sys = bool(eff) and _in_sysroot(eff)
        targets = [x.group(1) for x in _REDIR.finditer(_strip_quoted(seg))]   # 따옴표 안의 > 는 리디렉션 아님
        targets += [x.group(2) for x in _REDIR_Q.finditer(seg)]               # > "대상" (따옴표로 감싼 대상)
        for w in _WRITE_HEAD.finditer(seg):
            rest = seg[w.end():]
            named = _NAMED_PATH.search(rest)
            if named:
                targets.append(named.group(1))
            else:
                pos = re.match(r"\s+(?:-\w+\s+\S+\s+)*?['\"]?([^\s'\";|-][^\s'\";|]*)", rest)
                if pos:
                    targets.append(pos.group(1))
        for t in targets:
            tl = t.strip("'\"").lower()
            if not tl or tl in _DISCARD or tl.startswith("&"):
                continue
            absolute = bool(re.match(r"^(?:[a-z]:[\\/]|/[a-z]/|\\\\|%systemroot%|%windir%|\$\{?env:)", tl))
            if absolute and _in_sysroot(t):
                return t
            if not absolute and in_sys:
                return t
    return None


# 2026-11-28 L001 LC-L001-05: 08:57:58 grep -o '"prompt": *"[^"]\{0,2500\}' 한 줄이 가상 메모리 22.7GB(이벤트 2004)·commit 98.5%·
#   여유 RAM 22MB 를 만들어 대화형 claude 세션이 09:00:29 응답 도중 끊겼다. GNU grep 은 반복 상한 {m,n} 을 상태표(DFA)로 펼쳐
#   상한에 따라 메모리가 제곱보다 빠르게 는다 (실측 200→22MB · 400→68MB · 800→325MB). 상한은 설정 GREP_REPEAT_MAX(기본 255).
_GREP_CMD = re.compile(r"(?:^|[;&|(\n]\s*|\bxargs\s+(?:-\S+\s+)*)(?:[ze]?grep)\b", re.I)
_REPEAT = re.compile(r"(?<!\\[xpPN])\\?\{\s*(\d*)\s*(?:,\s*(\d*))?\s*\\?\}")   # \x{2600}·\p{..}·\N{..} 는 문자 표기


def _grep_repeat_too_big(cmd: str) -> int:
    """grep 계열 구간 안 정규식 반복 상한 중 설정값을 넘는 가장 큰 수 (없으면 0). heredoc 본문은 명령이 아니라 데이터."""
    import os as _os
    try:
        limit = int(_os.environ.get("GREP_REPEAT_MAX") or 255)
    except ValueError:
        limit = 255
    body = _HEREDOC.sub(r"<<\1>>", cmd)
    worst = 0
    for m in _GREP_CMD.finditer(body):
        seg = re.split(r"\s*(?:\|\||&&|;|\||\n)\s*", body[m.end():], maxsplit=1)[0]
        for r in _REPEAT.finditer(seg):
            nums = [int(x) for x in r.groups() if x]
            if nums and max(nums) > limit:
                worst = max(worst, max(nums))
    return worst


def _deny_unjudgeable(why: str):
    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                  "permissionDecisionReason": "[BLOCK] block-dangerous-bash: %s - 판정할 수 없어 차단" % why}}
    return Result(0, json.dumps(out), "")


def run(ctx):
    # 12-25 유형 A (판정 불가 = 차단): 필수 검사(REQUIRED_PRE)인데 입력 해석 실패·객체 아님을 None(할 말 없음)으로 통과시키던 것
    text = py_stdin_text(ctx)
    if not text.strip():
        return None                     # 빈 입력 = 도구 호출 아님
    try:
        payload = json.loads(text)
    except Exception as e:  # noqa: BLE001
        return _deny_unjudgeable("input parse failed (%s)" % type(e).__name__)
    if not isinstance(payload, dict):
        return _deny_unjudgeable("input is not an object")
    ti = payload.get("tool_input", {}) or {}
    cmd = ti.get("command") or ""
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    # 02e1b556 (12-11 퍼징): 긴 공백·빈 줄에서 아래 식들이 길이 제곱으로 느려져(3.2만 자 20~30초) 훅 시간 초과 = 검사 없이 실행될 수 있음 → 40개까지만
    cmd = re.sub(r"(?:\r?\n){40,}", "\n" * 40, re.sub(r"[ \t]{40,}", " " * 40, cmd))
    sysw = _system_dir_write(cmd, str(payload.get("cwd") or ""))
    if sysw:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": "[BLOCK] Windows 시스템 폴더에 파일을 만드는 쓰기/리디렉션 차단 (R370 · 대상: %s) — "
                                                                  "작업 폴더를 프로젝트·임시 폴더로 바꾸거나 출력 경로를 절대 경로로 지정" % sysw[:120]}}
        return Result(0, json.dumps(out, ensure_ascii=False), "")
    big = _grep_repeat_too_big(cmd)
    if big:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                      "permissionDecisionReason": "[BLOCK] grep 정규식 반복 상한 {..,%d} — GNU grep 이 상태표로 펼쳐 수 GB~수십 GB 를 먹는다 "
                                                                  "(11-28 09:00 22.7GB·commit 98.5%%·세션 끊김) · 상한을 255 이하로 줄이거나 "
                                                                  "python 으로 읽고 잘라 쓸 것 (cut -c 로 자르기 등)" % big}}
        return Result(0, json.dumps(out, ensure_ascii=False), "")
    target = _strip_quoted(cmd)
    is_ps = payload.get("tool_name") == "PowerShell" or _PS_HOST.search(cmd)
    for pat in _patterns():
        if (is_ps and _ps_danger(cmd)) or re.search(pat, target, re.IGNORECASE):
            out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                          "permissionDecisionReason": "[BLOCK] 위험 명령 차단: %s" % cmd[:200]}}
            # 차단문은 ASCII 로 — 짝 잃은 글자(surrogate)가 섞여도 내보내다 죽어 통과시키지 않게 (2026-12-11)
            return Result(0, json.dumps(out), "")
    return None
