#!/usr/bin/env python3
"""배치 파일 검사기 (R1128 · 12-24 사용자 «심각한 버그 · 유형 전체»).

잡는 것 (정규식 · 괄호 깊이 추적):
  B1 괄호 블록 안 %errorlevel%           블록을 읽을 때 미리 치환 → 실패해도 0 (!errorlevel! 또는 || 로)
  B2 블록 안 set X=… 뒤 같은 블록의 %X%   같은 이유로 옛 값 (지연 확장 없으면)
  B3 if errorlevel 0                     «0 이상» = 항상 참
  B4 «명령 | tee …» 뒤 errorlevel 판정    rc 가 tee 의 것 (실패가 가려짐)
  B5 set X=값 뒤 공백 + &                 공백까지 값에 들어감 (if "%X%"=="값" 이 영영 거짓) · set "X=값" 으로
  B6 블록 안 따옴표 없는 set 값에 «)»      블록이 일찍 닫힘 (문법 오류·뒷줄이 블록 밖에서 실행)
  B7 같은 줄 shift 뒤 %1·%~1               줄을 읽을 때 이미 치환 → shift 전 값 (%~2 로)
사용: python -X utf8 .claude/scripts/bat-lint.py [--staged] [파일...]   (인자 없음 = git 추적 .bat/.cmd 전부 · --staged = 인덱스 내용)
종료: 0 위반 없음 · 1 위반 있음 (한 줄에 «파일:줄: 코드 설명») · 2 검사 못 함 (git 목록 실패 · 작업본 모드에서 못 읽은 파일)
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_SET_RX = re.compile(r"(?i)\bset\s+(?:/a\s+)?\"?([A-Za-z_][A-Za-z0-9_]*)\s*[+\-*/]?=")
_IFERR_RX = re.compile(r"(?i)^\s*if\s+(not\s+)?errorlevel\s+(\d+)")


_OPEN_RX = re.compile(r"(?:^|(?<=[\s)]))\((?=\s|$)")     # 블록을 여는 «(» = 뒤가 공백·줄 끝 (echo 글자 속 «(interactive» 제외)
_CLOSE_RX = re.compile(r"(?:^|(?<=\s))\)")                 # 닫는 «)» = 줄 머리·공백 뒤 (^) 이스케이프 제외)


def _paren_delta(ln: str) -> int:
    s = re.sub(r'"[^"]*"', '""', ln).replace("^(", "").replace("^)", "")
    return len(_OPEN_RX.findall(s)) - len(_CLOSE_RX.findall(s))


def lint_text(text: str) -> list:
    lines = text.splitlines()
    delayed = "enabledelayedexpansion" in text.lower()
    out, depth, block_sets = [], 0, set()
    prev_cmd = ""
    for n, ln in enumerate(lines, 1):
        s = ln.strip()
        if not s or s.lower().startswith("rem") or s.startswith("::"):
            continue
        if depth > 0 and re.search(r"(?i)%errorlevel%", ln):
            out.append((n, "B1", "괄호 블록 안 %errorlevel% — 블록 진입 전 값 · !errorlevel! 또는 «명령 || (실패)»"))
        if depth > 0 and not delayed:
            for v in block_sets:
                if re.search(rf"(?i)(?<!%)%{re.escape(v)}%(?!%)", ln):   # %%X%% = call 로 실행 때 다시 풂 (정상)
                    out.append((n, "B2", f"같은 블록에서 set 한 %{v}% 사용 — 옛 값 (지연 확장 없음)"))
        m = _IFERR_RX.match(ln)
        if m and m.group(2) == "0":
            out.append((n, "B3", "if errorlevel 0 = 항상 참 («0 이상»)"))
        if (m or re.search(r"(?i)[%!]errorlevel[%!]", ln)) and re.search(r"\|\s*tee\b", prev_cmd):
            out.append((n, "B4", "앞 명령이 «| tee» — rc 는 tee 의 것 (실패가 가려짐)"))
        if re.search(r'(?i)\bset\s+(?!/a\b|/p\b|")[A-Za-z_][A-Za-z0-9_]*=[^&\r\n]*?[^\s&]\s+&', ln):
            out.append((n, "B5", "set 값 뒤 공백이 값에 들어감 (& 앞) — set \"X=값\" 으로"))
        if depth > 0 and re.search(r'(?i)^\s*set\s+(?!/a\b|")[A-Za-z_][A-Za-z0-9_]*=.*\)', ln) and not re.search(r"\^\)", ln):
            out.append((n, "B6", "블록 안 따옴표 없는 set 값의 «)» 가 블록을 닫음 — set \"X=값\" 으로"))
        if re.search(r"(?i)\bshift\b.*%~?[1-9]", ln):
            out.append((n, "B7", "같은 줄 shift 뒤 %1 — 줄을 읽을 때 이미 치환된 shift 전 값"))
        if depth > 0:
            for v in _SET_RX.findall(ln):
                block_sets.add(v)
        d = _paren_delta(ln)
        depth = max(0, depth + d)
        if depth == 0:
            block_sets = set()
        prev_cmd = s
    return out


def _read(f: str, staged: bool):
    """staged = 커밋될 내용(인덱스 «:경로») · 아니면 작업 폴더 파일 — 스테이징 뒤 작업본만 고친 경우 커밋 내용이 검사되게."""
    if staged:
        # 52차 #14: 절대 경로를 주면 «git show :C:/…» 가 실패해 검사 0건으로 통과하던 것 → 저장소 기준 상대 경로로
        if Path(f).is_absolute():
            try:
                f = Path(f).resolve().relative_to(ROOT.resolve()).as_posix()
            except ValueError:
                return None
        r = subprocess.run(["git", "-C", str(ROOT), "show", f":{f}"], capture_output=True)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    p = Path(f) if Path(f).is_absolute() else ROOT / f
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def main(argv: list) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__ or "")
        return 0
    staged = "--staged" in argv
    argv = [a for a in argv if a != "--staged"]
    if argv:
        files = argv
    else:
        # 12-26 영역3 #4: 목록을 못 얻으면 «파일 0 · 위반 0» 통과 X · 공백 든 경로가 잘리지 않게 NUL 구분
        r = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "*.bat", "*.cmd"], capture_output=True)
        if r.returncode != 0:
            print(f"[bat-lint] git ls-files 실패 rc={r.returncode} — 검사 못 함")
            return 2
        files = [x for x in r.stdout.decode("utf-8", "replace").split("\0") if x]
    bad = 0
    checked = 0
    unread = []
    for f in files:
        text = _read(f, staged)
        if text is None:
            unread.append(f)   # --staged 에서는 인덱스에 없는(삭제된) 파일 · 아니면 없는·못 읽는 파일
            continue
        checked += 1
        for n, code, msg in lint_text(text):
            bad += 1
            print(f"{f}:{n}: {code} {msg}")
    print(f"[bat-lint] 검사 {checked} · 못 읽음 {len(unread)} · 위반 {bad}")
    for f in unread[:10]:
        print(f"  못 읽음: {f}")
    if bad:
        return 1
    # 12-26 영역3 #4: 읽지 못한 파일을 검사한 것으로 세어 «위반 0» 통과하던 것 (B1 검사 0건 = 통과 X)
    if unread and not staged:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
