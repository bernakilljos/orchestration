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
    """경계에 걸친 일치를 보존하는 제한 읽기 — True·False · None = 판정 불가(상한·예산 초과·읽기 실패·링크·특수 파일).
    R375 42차 검토 P1: 종전 fh.read() 전체 적재 · 크기 사전 검사(TOCTOU) · 규칙·메모리 상한 없음 · 전체 시간 제한 없음.
    R375 44차 검토 P1: ⓐ 상한을 넘는 조각을 먼저 검사하던 것 → 실제로 읽는 양 자체를 상한까지만 ⓑ 링크 검사와 열기 사이 경합 →
    열기 전 lstat(일반 파일만) 과 연 뒤 fstat 의 파일 식별자(장치·inode)가 같을 때만 ⓒ 특수 파일(장치·파이프)은 열지 않음 (막힘 방지)."""
    import stat as _st
    try:
        st0 = os.lstat(path)
        if not _st.S_ISREG(st0.st_mode):
            return None                   # 링크·장치·파이프·폴더 = 읽지 않음
        if getattr(st0, "st_file_attributes", 0) & 0x400:
            return None                   # 45차: Windows 재분석 지점(junction·클라우드 자리표시 등) = 읽지 않음
        # 45차: lstat 뒤 열기 전에 FIFO 로 바뀌어도 막히지 않게 비차단 열기 (POSIX · Windows 는 일반 경로에 FIFO 없음)
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError:
        return None
    try:
        st1 = os.fstat(fd)
        if not _st.S_ISREG(st1.st_mode) or (st1.st_dev, st1.st_ino) != (st0.st_dev, st0.st_ino):
            return None                   # 확인과 열기 사이 바뀜
        keep = max(0, len(needle) - 1)
        tail, total = b"", 0
        while True:
            if time.monotonic() >= deadline:  # 예산 0 = 즉시 소진 (Windows 시계 해상도 ~15.6ms 에서 > 는 같은 틱이면 거짓)
                return None
            want = min(_CHUNK, _FILE_MAX_BYTES - total)
            if want <= 0:
                return None               # 상한까지 읽고도 못 찾음 = 나머지는 미확인
            chunk = os.read(fd, want)
            if not chunk:
                return False
            total += len(chunk)
            if needle in tail + chunk:
                return True
            tail = (tail + chunk)[-keep:] if keep else b""
    except OSError:
        return None
    finally:
        os.close(fd)


def _same(a: str, b: str) -> bool:
    try:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))
    except (OSError, ValueError):
        return False


def _reparse(e):
    """링크·Windows 재분석 지점(정션 등) — 따라가지도 읽지도 않음 → True/False · 판정 실패 = None.
    47차 P1: 종전은 stat 실패를 True(정상 제외)로 돌려 «못 본 항목» 이 조용히 빠졌다 → None 으로 구분해 호출부가 미확인으로 셈."""
    try:
        if e.is_symlink():
            return True
        return bool(getattr(e.stat(follow_symlinks=False), "st_file_attributes", 0) & 0x400)
    except OSError:
        return None


def _plain_file(e):
    """일반 파일 True · 아님 False · 판정 실패 None (미확인)."""
    rp = _reparse(e)
    if rp is None:
        return None
    if rp:
        return False
    try:
        return e.is_file(follow_symlinks=False)
    except OSError:
        return None


def _env_int(name: str, default: int) -> int:
    """49차 P1: 잘못된 환경값(숫자 아님·0 이하) = 기본값 (예외로 검색 전체가 죽거나 상한이 꺼지지 않게)."""
    try:
        v = int(os.environ.get(name, str(default)))
        return v if v > 0 else default
    except ValueError:
        return default


_MAX_ENTRIES = _env_int("PROPAGATE_SCAN_MAX_ENTRIES", 5000)   # 폴더 1개에서 읽을 항목 상한 (넘으면 개수 모름 · 메모리 상한)
_SCAN_ROOT = [None]   # 49차: 승인 검색 루트 (프로젝트 루트) — 그 아래 모든 조상 경계를 검사


def _root_ok(d: str):
    """47차 P1: 시작 폴더 자체가 정션·링크면 들어가지 않음 → True(들어감)/False(없음)/None(재분석 지점·판정 실패 = 미확인).
    49차 P1: 마지막 요소만 lstat 하면 상위 setup·.claude 가 정션일 때 통과했다 → 승인 검색 루트부터 d 까지 모든 조상을 검사."""
    import stat as _st
    root = _SCAN_ROOT[0]
    chain = [d]
    if root:
        try:
            rel = os.path.relpath(d, root)
        except ValueError:
            rel = ".."                                   # 다른 드라이브
        # 50차 P1: ⓐ rel.startswith("..") 는 정상 이름 «..name» 도 바깥으로 봤다 → 정확히 ".." 또는 "../" 로 시작할 때만 바깥
        #   ⓑ chain 에 루트 자체를 넣지 않아 루트가 정션이면 놓쳤다 → 루트부터 포함
        outside = rel == os.pardir or rel.startswith(os.pardir + os.sep)
        if not outside:                                  # 루트 아래 = 루트부터 모든 조상 · 루트 밖(메모리 폴더 등) = 그 폴더 자체만
            cur = root
            chain = [root]
            for part in ([] if rel == "." else rel.split(os.sep)):
                cur = os.path.join(cur, part)
                chain.append(cur)
    for c in chain:
        try:
            st = os.lstat(c)
        except FileNotFoundError:
            return False
        except OSError:
            return None
        if _st.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & 0x400:
            return None
    try:
        return True if _st.S_ISDIR(os.lstat(d).st_mode) else False
    except FileNotFoundError:
        return False
    except OSError:
        return None


def _scan(d: str, over):
    """46차 P1 제한 순회 — 항목 하나마다 예산 확인 → (항목 목록 | None = 있는데 못 읽음, 예산·상한으로 중단 여부).
    없는 폴더 = ([], False) · 중단되면 그때까지 읽은 항목만 (나머지는 개수 모름).
    47차: 시작 폴더가 정션·링크면 진입 X(None) · 항목 상한 _MAX_ENTRIES."""
    ok = _root_ok(d)
    if ok is False:
        return [], False
    if ok is None:
        return None, False
    try:
        it = os.scandir(d)
    except FileNotFoundError:
        return [], False
    except OSError:
        return None, False
    out = []
    try:
        with it:
            for e in it:
                if over() or len(out) >= _MAX_ENTRIES:
                    return out, True
                out.append(e)
    except OSError:
        return (out or None), True
    return out, False


def _matches(root: str, fpath: str, name: str, budget: float = None):
    """원본 스크립트와 같은 순서·같은 위치에서 name 을 참조하는 파일 목록 → (목록, 미확인 파일 수, 개수 모르는 미확인 범위 여부).
    44차: 폴더 목록 실패·시간 예산 초과로 순회를 멈춘 범위는 개수를 모르므로 «개수 모름» 으로 따로 (숨기거나 0 으로 쓰지 않음)."""
    needle = name.encode("utf-8")
    deadline = time.monotonic() + (_TOTAL_BUDGET_SEC if budget is None else budget)
    out, unknown, unbounded = [], 0, False
    bad = [0]                             # 47차: 거르기 단계 판정 실패 (미확인 개수에 더함)
    _SCAN_ROOT[0] = os.path.abspath(root)  # 49차: 프로젝트 루트 아래 조상 경계 검사 기준

    def over():
        return time.monotonic() >= deadline   # 같은 틱(Windows ~15.6ms)에도 예산 0 은 소진으로

    for rel in ("CLAUDE.md", "guide.txt"):
        if over():
            unbounded = True
            break
        p = os.path.join(root, rel)
        if os.path.isfile(p) and not _same(p, fpath):
            r = _contains(p, needle, deadline)
            if r:
                out.append(f"  - {rel}")
            elif r is None:
                unknown += 1

    def listed(d):
        nonlocal unbounded
        if over():                        # 45차: 예산이 끝났으면 목록 읽기·정렬도 하지 않음
            unbounded = True
            return []
        # 46차 P1: os.listdir 은 폴더 전체를 한 번에 열거해 예산을 넘길 수 있었다 → 항목마다 예산 확인하는 제한 순회
        ents, cut = _scan(d, over)
        if ents is None or cut:
            unbounded = True              # 있는데 못 읽음·예산 중단 = 범위 전체 미확인 (개수 모름)
        # 47차 P1: 정렬 전 거르기(항목마다 stat)에도 예산 확인 · 판정 실패 = 미확인으로 셈 (조용히 제외 X)
        names = []
        for e in (ents or []):
            if over():
                unbounded = True
                break
            if not e.name.endswith(".md"):
                continue
            pf = _plain_file(e)
            if pf is None:
                bad[0] += 1
            elif pf:
                names.append(e.name)
        return sorted(names)

    hits = 0
    for n in listed(os.path.join(root, ".claude", "rules")):
        if hits >= 5:
            break
        if over():
            unbounded = True
            break
        p = os.path.join(root, ".claude", "rules", n)
        if not _same(p, fpath):
            r = _contains(p, needle, deadline)
            if r:
                out.append(f"  - {p}")
                hits += 1
            elif r is None:
                unknown += 1
    slug = re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(root))          # 프로젝트 위치로 동적 계산 (원본과 같은 규칙)
    mem = os.path.join(os.path.expanduser("~"), ".claude", "projects", slug, "memory")
    mh = 0
    for n in listed(mem):
        if mh >= 3:
            break
        if over():
            unbounded = True
            break
        r = _contains(os.path.join(mem, n), needle, deadline)
        if r:
            out.append(f"  - {os.path.join(mem, n)} (memory)")
            mh += 1
        elif r is None:
            unknown += 1
    tpl = os.path.join(root, "setup", "templates")
    found = False

    def walk_err(e):
        nonlocal unbounded
        unbounded = True

    if over():                            # 45차: 예산 끝 = 순회 진입 X
        unbounded = True
    # 46차 P1: os.walk 는 폴더마다 내부에서 전체 열거를 끝낸 뒤에야 돌려줘 예산을 넘길 수 있었다 →
    #   직접 스택 순회 · 항목마다 예산 확인 · 링크·Windows 정션(재분석 지점) 폴더는 따라가지 않음 (경계 밖 순회 X)
    stack = [] if over() else [tpl]
    while stack and not found:
        if over():
            unbounded = True
            break
        dp = stack.pop()
        ents, cut = _scan(dp, over)
        if ents is None:                  # 있는데 못 읽음 = 그 아래 개수 모름
            walk_err(None)
            continue
        if cut:
            unbounded = True
        ents.sort(key=lambda e: e.name)
        subdirs = []
        for e in ents:
            if over():
                unbounded = True
                break
            rp = _reparse(e)
            if rp is None:                # 47차: 판정 실패 = 미확인 (정상 제외로 숨기지 않음)
                unknown += 1
                continue
            if rp:
                continue
            try:
                isdir = e.is_dir(follow_symlinks=False)
            except OSError:
                unknown += 1
                continue
            if isdir:
                subdirs.append(e.path)
                continue
            r = _contains(e.path, needle, deadline)
            if r:
                found = True
                break
            if r is None:
                unknown += 1
        stack.extend(reversed(subdirs))   # 위에서 아래 · 이름 순 (os.walk 와 같은 순서)
    if found:
        out.append("  - setup/templates/ (install 배포)")
    return out, unknown + bad[0], unbounded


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
    hits, unknown, unbounded = _matches(root, fpath, name)
    try:
        logd = os.path.join(root, ".claude", "logs")
        os.makedirs(logd, exist_ok=True)
        with open(os.path.join(logd, "propagate.log"), "a", encoding="utf-8") as fh:
            fh.write(f"[{datetime.now().astimezone().isoformat(timespec='seconds')}] {f} -> matches={len(hits) + 1}\n")
    except OSError:
        pass
    if unknown or unbounded:                     # 예산·상한·읽기 실패로 못 본 위치 = 미확인 (없음으로 단정 X)
        part = f"미확인 {unknown}곳" if unknown else "미확인"
        if unbounded:
            part += " + 개수 모르는 범위(시간 예산 초과로 순회 중단·폴더 목록 실패)"
        hits = hits + [f"  - ({part} · UNKNOWN)"]
    if not hits:
        return None
    body = "\\n".join(hits)
    msg = (f"[참조 그래프] [{name}] 변경 — 다음 위치가 이 룰을 참조:\\n{body}\\n\\n※ **SoT 통합 검토** (중복 본문 발견 시 "
           f"1곳만 남기고 다른 곳은 `[[{name}]]` 참조로 축약 · CLAUDE.md § 0 역할 분리).")
    import json
    return Result(0, json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                        "additionalContext": msg.replace("\\n", "\n")}},
                                ensure_ascii=False), "")
