"""propagate-rule-change.sh 이식 - 룰/CLAUDE.md/guide.txt 편집 시 확산 후보 알림 (additionalContext).

대상 파일이 아니면 즉시 통과.
R375 41차 추가 지시 (속도/CPU · 2026-11-30 실측): 종전은 대상 파일일 때 원본 bash 스크립트를 동기로 띄워
grep 6회 이상(setup/templates 재귀 포함)을 돌렸다 → guide.txt 편집 1회 post 전체 2.2초 중 이 훅 spawn 1.67초.
같은 검색·같은 출력 형식을 프로세스 안에서 한다 (원본 스크립트는 보존 · 직접 실행 호환).
  · 원본과 다른 점 2가지 (결함 수정): ① 편집한 파일 자신은 후보에서 뺀다 (guide.txt 를 고치면 guide.txt 가 «참조 위치» 로
    나오던 것 · 원본도 rules 끼리는 자기 제외였음) ② 경로 구분자를 / 로 맞춰 비교 (Windows 경로의 .claude\\rules\\*.md 가
    원본 글롭에 안 맞아 룰 편집 알림이 한 번도 안 나던 것)
"""
from __future__ import annotations

import os
import re
import time
from datetime import datetime

from _common import Result, bash_cat, glob_any, project_guard

_RX = re.compile(r'"file_path"\s*:\s*"([^"]+)')
_FILE_MAX_BYTES = 2_000_000       # 파일 하나에서 읽는 상한 (넘으면 그 파일은 «미확인» — 대형·바이너리 전체 적재 방지)
_TOTAL_BUDGET_SEC = 1.5           # 검색 전체 시간 예산 (넘으면 남은 위치는 «미확인» 으로 표시 · 편집 응답을 붙잡지 않음)
_CHUNK = 65536


def _contains(path: str, needle: bytes, deadline: float):
    """경계에 걸친 일치를 보존하는 제한 읽기 — True·False · None = 판정 불가(상한·예산 초과·읽기 실패·링크).
    R375 42차 검토 P1: 종전 fh.read() 전체 적재 · 크기 사전 검사(TOCTOU) · 규칙·메모리 상한 없음 · 전체 시간 제한 없음."""
    try:
        if os.path.islink(path):
            return None                   # 링크는 따라가지 않음 (대상 밖·순환)
        with open(path, "rb") as fh:
            keep = max(0, len(needle) - 1)
            tail, total = b"", 0
            while True:
                if time.monotonic() > deadline:
                    return None
                chunk = fh.read(_CHUNK)
                if not chunk:
                    return False
                total += len(chunk)
                if needle in tail + chunk:
                    return True
                if total >= _FILE_MAX_BYTES:
                    return None           # 읽는 도중 커져도(TOCTOU) 실제 읽은 양 기준으로 멈춤
                tail = (tail + chunk)[-keep:] if keep else b""
    except OSError:
        return None


def _same(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError):
        return False


def _matches(root: str, fpath: str, name: str, budget: float = None):
    """원본 스크립트와 같은 순서·같은 위치에서 name 을 참조하는 파일 목록 → (목록, 미확인 위치 수)."""
    needle = name.encode("utf-8")
    deadline = time.monotonic() + (_TOTAL_BUDGET_SEC if budget is None else budget)
    out, unknown = [], 0
    for rel in ("CLAUDE.md", "guide.txt"):
        p = os.path.join(root, rel)
        if os.path.isfile(p) and not _same(p, fpath):
            r = _contains(p, needle, deadline)
            if r:
                out.append(f"  - {rel}")
            elif r is None:
                unknown += 1
    rules = os.path.join(root, ".claude", "rules")
    try:
        names = sorted(n for n in os.listdir(rules) if n.endswith(".md"))
    except OSError:
        names = []
    hits = 0
    for n in names:
        p = os.path.join(rules, n)
        if hits >= 5:
            break
        if not _same(p, fpath):
            r = _contains(p, needle, deadline)
            if r:
                out.append(f"  - {p}")
                hits += 1
            elif r is None:
                unknown += 1
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(root))          # 프로젝트 위치로 동적 계산 (원본과 같은 규칙)
    mem = os.path.join(os.path.expanduser("~"), ".claude", "projects", slug, "memory")
    try:
        mnames = sorted(n for n in os.listdir(mem) if n.endswith(".md"))
    except OSError:
        mnames = []
    mh = 0
    for n in mnames:
        if mh >= 3:
            break
        r = _contains(os.path.join(mem, n), needle, deadline)
        if r:
            out.append(f"  - {os.path.join(mem, n)} (memory)")
            mh += 1
        elif r is None:
            unknown += 1
    tpl = os.path.join(root, "setup", "templates")
    found = False
    for dp, dns, fns in os.walk(tpl):                       # followlinks 기본 False
        dns[:] = [d for d in dns if not os.path.islink(os.path.join(dp, d))]
        for fn in fns:
            r = _contains(os.path.join(dp, fn), needle, deadline)
            if r:
                found = True
                break
            if r is None:
                unknown += 1
        if found or time.monotonic() > deadline:
            break
    if found:
        out.append("  - setup/templates/ (install 배포)")
    return out, unknown


def run(ctx):
    if not project_guard(ctx):
        return None
    tool_input = os.environ.get("TOOL_INPUT", "")
    if not tool_input:
        tool_input = bash_cat(ctx.raw)
    f = ""
    for line in tool_input.split("\n"):
        m = _RX.search(line)
        if m:
            f = m.group(1)
            break
    # 실제 경로는 파싱된 JSON 값 우선 (정규식 추출은 \\uXXXX·\\\\ 이스케이프가 남아 한글·Windows 경로 비교가 틀림)
    ti = (ctx.payload or {}).get("tool_input") if isinstance(getattr(ctx, "payload", None), dict) else None
    real = ti.get("file_path") if isinstance(ti, dict) and isinstance(ti.get("file_path"), str) else ""
    fpath = real or (f.replace("\\\\", "\\") if os.name == "nt" else f)
    fn = fpath.replace("\\", "/")
    if not glob_any(fn, "*.claude/rules/*.md", "*CLAUDE.md", "*guide.txt"):
        return None
    base = fn.rsplit("/", 1)[-1]
    name = base[:-3] if base.endswith(".md") else base                 # basename "$FILE" .md 와 같음
    root = ctx.project_dir
    hits, unknown = _matches(root, fpath, name)
    try:
        logd = os.path.join(root, ".claude", "logs")
        os.makedirs(logd, exist_ok=True)
        with open(os.path.join(logd, "propagate.log"), "a", encoding="utf-8") as fh:
            fh.write(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {f} -> matches={len(hits) + 1}\n")
    except OSError:
        pass
    if unknown:                                  # 예산·상한·읽기 실패로 못 본 위치 = 미확인 (없음으로 단정 X)
        hits = hits + [f"  - (미확인 {unknown}곳 — 읽기 상한·시간 예산 초과·읽기 실패 · UNKNOWN)"]
    if not hits:
        return None
    body = "\\n".join(hits)
    msg = (f"[참조 그래프] [{name}] 변경 — 다음 위치가 이 룰을 참조:\\n{body}\\n\\n※ **SoT 통합 검토** (중복 본문 발견 시 "
           f"1곳만 남기고 다른 곳은 `[[{name}]]` 참조로 축약 · CLAUDE.md § 0 역할 분리).")
    import json
    return Result(0, json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                        "additionalContext": msg.replace("\\n", "\n")}},
                                ensure_ascii=False), "")
